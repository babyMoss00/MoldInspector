"""
storage.py - 环形图片存储管理
==============================
功能：
  - 保存每次检测的图片（原图+标注图）
  - 最多保留N张（默认2000），满了自动删最早的
  - 提供历史查询：按时间、按OK/NG筛选
  - 记录元数据到 index.json
"""

import os
import json
import time
import glob
import shutil
import logging
from datetime import datetime
from typing import List, Optional, Tuple

logger = logging.getLogger("Storage")

try:
    import cv2
except ImportError:
    cv2 = None


class RingImageStorage:
    """
    环形图片存储

    目录结构：
      storage_dir/
        index.json          <- 元数据索引
        img_000001_OK.jpg
        img_000002_NG.jpg
        img_000002_NG_raw.jpg
        ...
    """

    def __init__(self, storage_dir: str = "inspection_images", max_count: int = 2000):
        self.storage_dir = storage_dir
        self.max_count = max_count
        self.index_file = os.path.join(storage_dir, "index.json")
        self.records: List[dict] = []
        self._counter = 0

        os.makedirs(storage_dir, exist_ok=True)
        self._load_index()

    def _load_index(self):
        """加载索引文件"""
        if os.path.exists(self.index_file):
            try:
                with open(self.index_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.records = data.get("records", [])
                self._counter = data.get("counter", 0)
            except Exception:
                self.records = []
                self._counter = 0
        # 从现有文件恢复计数器
        if self._counter == 0 and self.records:
            self._counter = len(self.records)

    def _save_index(self):
        """保存索引文件"""
        try:
            data = {"counter": self._counter, "records": self.records}
            with open(self.index_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except Exception as e:
            logger.error(f"保存索引失败: {e}")

    def save(self, annotated_img, verdict: str, defect_count: int = 0,
             raw_img=None, template_name: str = "", cycle_ms: float = 0) -> Optional[str]:
        """
        保存一次检测结果

        参数:
            annotated_img: 标注后的图像(numpy BGR)
            verdict: "PASS" 或 "FAIL"
            defect_count: 缺陷数量
            raw_img: 原图(可选)
            template_name: 匹配的模板名
            cycle_ms: 检测耗时(ms)
        返回:
            保存的文件名，失败返回None
        """
        if cv2 is None or annotated_img is None:
            return None

        self._counter += 1
        tag = "OK" if verdict == "PASS" else "NG"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name = f"img_{self._counter:06d}_{tag}_{ts}"

        # 保存标注图
        ann_path = os.path.join(self.storage_dir, f"{base_name}.jpg")
        try:
            cv2.imwrite(ann_path, annotated_img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        except Exception as e:
            logger.error(f"保存图片失败: {e}")
            return None

        # 保存原图（仅NG时保存，节省空间）
        raw_path = ""
        if raw_img is not None and verdict != "PASS":
            raw_path = os.path.join(self.storage_dir, f"{base_name}_raw.jpg")
            try:
                cv2.imwrite(raw_path, raw_img, [cv2.IMWRITE_JPEG_QUALITY, 90])
            except Exception:
                raw_path = ""

        # 记录元数据
        record = {
            "id": self._counter,
            "file": f"{base_name}.jpg",
            "raw_file": os.path.basename(raw_path) if raw_path else "",
            "verdict": verdict,
            "defects": defect_count,
            "template": template_name,
            "cycle_ms": round(cycle_ms, 1),
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.records.append(record)

        # 环形清理：超过上限则删除最早的
        self._cleanup()

        # 定期保存索引（每10帧保存一次，减少IO）
        if self._counter % 10 == 0:
            self._save_index()

        return ann_path

    def _cleanup(self):
        """超出容量时删除最早的记录和文件"""
        while len(self.records) > self.max_count:
            oldest = self.records.pop(0)
            # 删除文件
            for key in ["file", "raw_file"]:
                fname = oldest.get(key, "")
                if fname:
                    fpath = os.path.join(self.storage_dir, fname)
                    try:
                        if os.path.exists(fpath):
                            os.remove(fpath)
                    except Exception:
                        pass

    def get_records(self, verdict_filter: str = None, limit: int = 50,
                    offset: int = 0) -> List[dict]:
        """
        获取历史记录

        参数:
            verdict_filter: "PASS"/"FAIL"/None(全部)
            limit: 返回数量
            offset: 偏移（从最新往前）
        """
        filtered = self.records
        if verdict_filter:
            filtered = [r for r in filtered if r["verdict"] == verdict_filter]

        # 最新的在前
        filtered = list(reversed(filtered))
        return filtered[offset:offset + limit]

    def get_record_count(self) -> Tuple[int, int, int]:
        """返回 (总数, OK数, NG数)"""
        total = len(self.records)
        ok = sum(1 for r in self.records if r["verdict"] == "PASS")
        ng = total - ok
        return total, ok, ng

    def get_image_path(self, record: dict) -> str:
        """获取记录对应的图片完整路径"""
        return os.path.join(self.storage_dir, record.get("file", ""))

    def clear_all(self):
        """清空所有记录和图片"""
        for r in self.records:
            for key in ["file", "raw_file"]:
                fname = r.get(key, "")
                if fname:
                    fpath = os.path.join(self.storage_dir, fname)
                    try:
                        if os.path.exists(fpath):
                            os.remove(fpath)
                    except Exception:
                        pass
        self.records.clear()
        self._counter = 0
        self._save_index()

    def flush(self):
        """强制保存索引"""
        self._save_index()
