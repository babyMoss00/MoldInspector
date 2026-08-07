"""
冲压模具异物检测 v14
核心改进（相对v13）：
  1. 多OK模板支持 - 可设置多张参考图，自动选最佳匹配
  2. 参数外部可配置 - 所有阈值均可通过config字典传入
  3. 保持原有：灰度归一化 + 蓝色直接检测 + 边缘差分
"""

import cv2
import numpy as np
from dataclasses import dataclass, field
from typing import List, Tuple, Optional
import os
import json
import logging

logger = logging.getLogger("Detector")


def safe_imread(path: str) -> Optional[np.ndarray]:
    try:
        with open(path, "rb") as f:
            data = np.frombuffer(f.read(), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return cv2.imread(path)


@dataclass
class DetectionResult:
    id: int
    bbox: Tuple[int, int, int, int]
    center: Tuple[int, int]
    area: float
    confidence: float
    label: str
    color_hint: str
    contour: np.ndarray = field(default=None, repr=False)


@dataclass
class InspectionReport:
    image_path: str
    total_defects: int
    results: List[DetectionResult]
    annotated_image: Optional[np.ndarray] = field(default=None, repr=False)
    verdict: str = "PASS"
    matched_template: str = ""  # 匹配到的模板名称


class ForeignObjectDetector:
    """v14: 多OK模板 + 参数可配置"""

    DEFAULT_CONFIG = {
        # 面积阈值
        "min_area": 250,
        "max_area": 15000,
        
        # 蓝色 HSV
        "blue_h_min": 75,
        "blue_h_max": 135,
        "blue_s_min": 40,
        "blue_s_max": 255,
        "blue_v_min": 40,
        "blue_v_max": 255,
        
        # 差分阈值
        "diff_threshold": 20,
        
        # 归一化目标
        "normalize_target_mean": 120,
        "normalize_target_std": 40,
        
        # 键盘ROI (y1%, y2%, x1%, x2%)
        "roi_y1": 0.10,
        "roi_y2": 0.38,
        "roi_x1": 0.38,
        "roi_x2": 0.98,
        
        # 尺寸过滤
        "min_wh": 15,
        "max_wh": 150,
        
        # 圆形过滤
        "circularity_threshold": 0.8,
        "circularity_max_area": 800,
        
        # 显示金属检测结果
        "show_metal_detection": False,
    }

    def __init__(self, config: dict = None):
        self.config = self.DEFAULT_CONFIG.copy()
        if config:
            self.config.update(config)
        
        # ---- 多OK模板支持 ----
        self.templates: List[dict] = []
        # 每个模板: {"name": str, "image": ndarray, "gray": ndarray, "normalized": ndarray}
        
        # 兼容旧接口的单模板
        self.reference = None
        self.ref_gray = None
        self.ref_normalized = None

    # ==========================================================
    #  多OK模板管理
    # ==========================================================
    def add_template(self, name: str, img: np.ndarray) -> int:
        """
        添加一个OK模板
        
        参数:
            name: 模板名称（如"模板1-正常位"、"模板2-偏移位"）
            img:  BGR图像
        返回:
            模板索引
        """
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        normalized = self._normalize_gray(gray)
        
        template = {
            "name": name,
            "image": img.copy(),
            "gray": gray,
            "normalized": normalized,
        }
        self.templates.append(template)
        
        # 同时设置为当前参考图（兼容旧逻辑）
        if len(self.templates) == 1:
            self.reference = img.copy()
            self.ref_gray = gray
            self.ref_normalized = normalized
        
        logger.info(f"添加OK模板[{len(self.templates)-1}]: {name}, shape={img.shape}")
        return len(self.templates) - 1

    def remove_template(self, index: int):
        """删除指定索引的模板"""
        if 0 <= index < len(self.templates):
            name = self.templates[index]["name"]
            self.templates.pop(index)
            logger.info(f"删除OK模板[{index}]: {name}")
            
            # 更新当前参考图
            if len(self.templates) > 0:
                self.reference = self.templates[0]["image"]
                self.ref_gray = self.templates[0]["gray"]
                self.ref_normalized = self.templates[0]["normalized"]
            else:
                self.reference = None
                self.ref_gray = None
                self.ref_normalized = None

    def clear_templates(self):
        """清除所有模板"""
        self.templates.clear()
        self.reference = None
        self.ref_gray = None
        self.ref_normalized = None
        logger.info("所有OK模板已清除")

    def get_template_count(self) -> int:
        return len(self.templates)

    def get_template_names(self) -> List[str]:
        return [t["name"] for t in self.templates]

    def set_reference(self, ref_img: np.ndarray):
        """
        兼容旧接口：设置单个参考图
        内部转为添加模板（如果已有模板则替换第一个）
        """
        if len(self.templates) == 0:
            self.add_template("默认模板", ref_img)
        else:
            # 替换第一个模板
            gray = cv2.cvtColor(ref_img, cv2.COLOR_BGR2GRAY)
            normalized = self._normalize_gray(gray)
            self.templates[0] = {
                "name": self.templates[0]["name"],
                "image": ref_img.copy(),
                "gray": gray,
                "normalized": normalized,
            }
            self.reference = ref_img.copy()
            self.ref_gray = gray
            self.ref_normalized = normalized

    # ==========================================================
    #  自动选择最佳模板
    # ==========================================================
    def _select_best_template(self, img_gray: np.ndarray) -> Optional[dict]:
        """
        从多个OK模板中选择与当前图像最匹配的一个
        
        匹配策略：ORB特征匹配数量最多的模板
        """
        if len(self.templates) == 0:
            return None
        
        if len(self.templates) == 1:
            return self.templates[0]
        
        orb = cv2.ORB_create(3000)
        kp_test, des_test = orb.detectAndCompute(img_gray, None)
        
        if des_test is None:
            return self.templates[0]  # fallback
        
        bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        
        best_idx = 0
        best_score = -1
        
        for i, tmpl in enumerate(self.templates):
            kp_ref, des_ref = orb.detectAndCompute(tmpl["gray"], None)
            if des_ref is None:
                continue
            
            matches = bf.match(des_ref, des_test)
            # 用好匹配的数量作为评分
            good = [m for m in matches if m.distance < 60]
            score = len(good)
            
            if score > best_score:
                best_score = score
                best_idx = i
        
        logger.debug(f"最佳模板: [{best_idx}] {self.templates[best_idx]['name']} (score={best_score})")
        return self.templates[best_idx]

    # ==========================================================
    #  灰度归一化
    # ==========================================================
    def _normalize_gray(self, gray: np.ndarray) -> np.ndarray:
        target_mean = self.config.get("normalize_target_mean", 120)
        target_std = self.config.get("normalize_target_std", 40)
        
        current_mean = np.mean(gray)
        current_std = max(np.std(gray), 1)
        
        normalized = (gray.astype(np.float32) - current_mean) / current_std
        normalized = normalized * target_std + target_mean
        return np.clip(normalized, 0, 255).astype(np.uint8)

    # ==========================================================
    #  图像配准
    # ==========================================================
    def _align_images(self, ref_gray: np.ndarray, img_gray: np.ndarray) -> Optional[np.ndarray]:
        orb = cv2.ORB_create(5000)
        kp1, des1 = orb.detectAndCompute(ref_gray, None)
        kp2, des2 = orb.detectAndCompute(img_gray, None)
        
        if des1 is None or des2 is None:
            return None
        
        bf = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
        matches = sorted(bf.match(des1, des2), key=lambda x: x.distance)
        
        if len(matches) < 10:
            return None
        
        src_pts = np.float32([kp1[m.queryIdx].pt for m in matches[:100]]).reshape(-1, 1, 2)
        dst_pts = np.float32([kp2[m.trainIdx].pt for m in matches[:100]]).reshape(-1, 1, 2)
        
        M, _ = cv2.estimateAffinePartial2D(dst_pts, src_pts)
        return M

    # ==========================================================
    #  主检测
    # ==========================================================
    def detect(self, img: np.ndarray, image_path: str = "") -> InspectionReport:
        h, w = img.shape[:2]
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # ---- 自动选择最佳OK模板 ----
        best_template = self._select_best_template(gray)
        matched_name = best_template["name"] if best_template else ""
        
        # 如果选到了模板，更新当前参考
        if best_template is not None:
            self.ref_gray = best_template["gray"]
            self.ref_normalized = best_template["normalized"]
        
        # 配准
        aligned_img = img.copy()
        aligned_gray = gray.copy()
        
        if self.ref_gray is not None:
            M = self._align_images(self.ref_gray, gray)
            if M is not None:
                aligned_img = cv2.warpAffine(img, M, (w, h))
                aligned_gray = cv2.warpAffine(gray, M, (w, h))
        
        # 灰度归一化
        aligned_normalized = self._normalize_gray(aligned_gray)
        aligned_hsv = cv2.cvtColor(aligned_img, cv2.COLOR_BGR2HSV)
        
        # 键盘ROI
        roi_y1 = self.config.get("roi_y1", 0.10)
        roi_y2 = self.config.get("roi_y2", 0.38)
        roi_x1 = self.config.get("roi_x1", 0.38)
        roi_x2 = self.config.get("roi_x2", 0.98)
        
        kb_y1, kb_y2 = int(h * roi_y1), int(h * roi_y2)
        kb_x1, kb_x2 = int(w * roi_x1), int(w * roi_x2)
        
        ng_kb = aligned_normalized[kb_y1:kb_y2, kb_x1:kb_x2]
        ng_kb_hsv = aligned_hsv[kb_y1:kb_y2, kb_x1:kb_x2]
        
        results = []
        
        # 策略1：蓝色检测
        blue_results = self._detect_blue(ng_kb_hsv, kb_x1, kb_y1)
        results.extend(blue_results)
        
        # 策略2：归一化差分
        if self.ref_normalized is not None:
            ok_kb = self.ref_normalized[kb_y1:kb_y2, kb_x1:kb_x2]
            diff_results = self._detect_by_normalized_diff(
                ok_kb, ng_kb, ng_kb_hsv, kb_x1, kb_y1)
            for dr in diff_results:
                is_dup = any(self._is_overlap(dr.bbox, r.bbox) for r in results)
                if not is_dup:
                    results.append(dr)
        
        for i, r in enumerate(results):
            r.id = i
        
        annotated = self._draw_results(
            aligned_img.copy(), results, (kb_x1, kb_y1, kb_x2, kb_y2),
            matched_name)
        verdict = "FAIL" if len(results) > 0 else "PASS"
        
        return InspectionReport(
            image_path=image_path,
            total_defects=len(results),
            results=results,
            annotated_image=annotated,
            verdict=verdict,
            matched_template=matched_name,
        )

    # ==========================================================
    #  蓝色检测
    # ==========================================================
    def _detect_blue(self, hsv_roi, offset_x, offset_y) -> List[DetectionResult]:
        lo = np.array([
            self.config.get("blue_h_min", 75),
            self.config.get("blue_s_min", 40),
            self.config.get("blue_v_min", 40),
        ])
        hi = np.array([
            self.config.get("blue_h_max", 135),
            self.config.get("blue_s_max", 255),
            self.config.get("blue_v_max", 255),
        ])
        
        blue_mask = cv2.inRange(hsv_roi, lo, hi)
        
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        blue_mask = cv2.morphologyEx(blue_mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        blue_mask = cv2.morphologyEx(blue_mask, cv2.MORPH_OPEN, kernel, iterations=1)
        
        contours, _ = cv2.findContours(blue_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        results = []
        min_area = self.config.get("min_area", 250)
        
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_area:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            cnt_shifted = cnt + np.array([offset_x, offset_y])
            results.append(DetectionResult(
                id=len(results),
                bbox=(x + offset_x, y + offset_y, w, h),
                center=(x + offset_x + w//2, y + offset_y + h//2),
                area=area, confidence=0.95,
                label="film", color_hint="blue",
                contour=cnt_shifted,
            ))
        return results

    # ==========================================================
    #  归一化差分检测
    # ==========================================================
    def _detect_by_normalized_diff(self, ok_roi, ng_roi, ng_hsv, offset_x, offset_y) -> List[DetectionResult]:
        diff = cv2.absdiff(ng_roi, ok_roi)
        
        thresh = self.config.get("diff_threshold", 20)
        _, mask = cv2.threshold(diff, thresh, 255, cv2.THRESH_BINARY)
        
        kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open, iterations=1)
        
        kernel_close = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel_close, iterations=2)
        
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        results = []
        min_area = self.config.get("min_area", 250)
        max_area = self.config.get("max_area", 15000)
        min_wh = self.config.get("min_wh", 15)
        max_wh = self.config.get("max_wh", 150)
        circ_thresh = self.config.get("circularity_threshold", 0.8)
        circ_max_area = self.config.get("circularity_max_area", 800)
        
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_area or area > max_area:
                continue
            
            x, y, w, h = cv2.boundingRect(cnt)
            if w < min_wh or h < min_wh or w > max_wh or h > max_wh:
                continue
            
            perimeter = cv2.arcLength(cnt, True)
            if perimeter > 0:
                circ = 4 * 3.14159 * area / (perimeter * perimeter)
                if circ > circ_thresh and area < circ_max_area:
                    continue
            
            # 排除蓝色
            roi_hsv = ng_hsv[y:y+h, x:x+w]
            if roi_hsv.size > 0:
                mean_h = np.mean(roi_hsv[:, :, 0])
                mean_s = np.mean(roi_hsv[:, :, 1])
                if (self.config.get("blue_h_min", 75) <= mean_h <= self.config.get("blue_h_max", 135)
                        and mean_s > 35):
                    continue
            
            cnt_shifted = cnt + np.array([offset_x, offset_y])
            results.append(DetectionResult(
                id=len(results),
                bbox=(x + offset_x, y + offset_y, w, h),
                center=(x + offset_x + w//2, y + offset_y + h//2),
                area=area, confidence=0.8,
                label="frame", color_hint="metal",
                contour=cnt_shifted,
            ))
        return results

    @staticmethod
    def _is_overlap(box1, box2, threshold=0.3):
        x1, y1, w1, h1 = box1
        x2, y2, w2, h2 = box2
        xi1, yi1 = max(x1, x2), max(y1, y2)
        xi2, yi2 = min(x1+w1, x2+w2), min(y1+h1, y2+h2)
        inter = max(0, xi2-xi1) * max(0, yi2-yi1)
        iou = inter / max(min(w1*h1, w2*h2), 1)
        return iou > threshold

    # ==========================================================
    #  绘制结果
    # ==========================================================
    def _draw_results(self, img, results, roi_box, matched_name=""):
        colors = {"blue": (0, 165, 255), "metal": (0, 255, 255)}
        show_metal = self.config.get("show_metal_detection", False)
        
        displayed = 0
        for res in results:
            if res.color_hint == "metal" and not show_metal:
                continue
            color = colors.get(res.color_hint, (0, 255, 0))
            x, y, w, h = res.bbox
            cv2.rectangle(img, (x, y), (x+w, y+h), color, 3)
            text = f"#{displayed} {res.label}"
            displayed += 1
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)
            cv2.rectangle(img, (x, y-th-6), (x+tw+4, y), color, -1)
            cv2.putText(img, text, (x+2, y-3), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255,255,255), 2)
        
        # ROI框
        kb_x1, kb_y1, kb_x2, kb_y2 = roi_box
        cv2.rectangle(img, (kb_x1, kb_y1), (kb_x2, kb_y2), (128, 128, 128), 1)
        
        # 状态栏
        total = len(results)
        cv2.rectangle(img, (0, 0), (280, 60), (30, 30, 30), -1)
        if total > 0:
            cv2.putText(img, "NG", (15, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 255), 3)
            cv2.putText(img, str(total), (100, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (200, 200, 200), 2)
        else:
            cv2.putText(img, "OK", (15, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 200, 0), 3)
        
        # 显示匹配的模板名
        if matched_name:
            cv2.putText(img, f"T:{matched_name}", (140, 45),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 180), 1)
        
        return img

    # ==========================================================
    #  配置持久化
    # ==========================================================
    def save_config(self, path: str):
        """保存配置到JSON文件"""
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(self.config, f, indent=2, ensure_ascii=False)
        logger.info(f"配置已保存: {path}")

    def load_config(self, path: str):
        """从JSON文件加载配置"""
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
            self.config.update(loaded)
            logger.info(f"配置已加载: {path}")


def detect_file(image_path: str, reference_path: str = None, config: dict = None) -> InspectionReport:
    img = safe_imread(image_path)
    if img is None:
        raise FileNotFoundError(f"Cannot read: {image_path}")
    
    detector = ForeignObjectDetector(config=config)
    if reference_path:
        ref = safe_imread(reference_path)
        if ref is not None:
            detector.set_reference(ref)
    
    return detector.detect(img, image_path=image_path)
