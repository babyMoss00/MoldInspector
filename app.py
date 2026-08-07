"""
Mold Inspector v4.0 — 产线交付版
==================================
主屏（生产看板）：大图像区(80%) + 超大OK/NG + 计数器 + 周期时间
设定页（密码保护）：相机/触发/检测参数/模板/PLC/存储
NG历史（弹窗）：缩略图翻页，带时间戳
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import os
import json
import time
import csv
from datetime import datetime
from PIL import Image, ImageTk
import cv2
import numpy as np
from queue import Queue, Empty

from detector import ForeignObjectDetector, InspectionReport, safe_imread
from camera import OPT_AVAILABLE, USBCamera
if OPT_AVAILABLE:
    from camera import IndustrialCamera as CameraWrapper
from storage import RingImageStorage
from plc_io import PLCController

CONFIG_FILE = "inspector_config.json"
DEFAULT_PASSWORD = "888888"


def cv2_to_pil(img):
    return Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))

def fit_image(img, max_w, max_h):
    ratio = min(max_w / img.width, max_h / img.height, 1.0)
    if ratio < 1.0:
        img = img.resize((int(img.width * ratio), int(img.height * ratio)), Image.LANCZOS)
    return img


class MoldInspectorApp:
    """产线交付版主程序"""

    VERSION = "4.0"
    C = {
        "bg": "#F2F2F7", "card": "#FFFFFF", "accent": "#007AFF",
        "text": "#1C1C1E", "sub": "#8E8E93", "ok": "#34C759",
        "ng": "#FF3B30", "warn": "#FF9500", "border": "#D1D1D6",
    }

    def __init__(self, root):
        self.root = root
        self.root.title("模具监视器")
        self.root.geometry("1280x800")
        self.root.minsize(1024, 600)
        self.root.configure(bg=self.C["bg"])

        # 核心对象
        self.detector = ForeignObjectDetector()
        self.storage = RingImageStorage(max_count=2000)
        self.plc = PLCController(enabled=False)
        self.camera = None
        self.camera_active = False
        self.detection_active = False

        # 统计
        self.count_total = 0
        self.count_ok = 0
        self.count_ng = 0
        self.last_cycle_ms = 0

        # 处理队列
        self._proc_queue = Queue(maxsize=1)
        self._proc_stop = True

        # 加载配置
        self._config = self._load_config()

        # 首次使用强制修改默认密码
        self._ensure_password_not_default()

        # 构建UI
        self._build_main_screen()

    # ═══════════════════════════════════════════════════════════
    #  主屏幕
    # ═══════════════════════════════════════════════════════════
    def _build_main_screen(self):
        # ── 顶栏 ──
        top = tk.Frame(self.root, bg=self.C["card"], height=48)
        top.pack(fill="x")
        top.pack_propagate(False)

        tk.Label(top, text="模具监视器", bg=self.C["card"], fg=self.C["text"],
                 font=("Segoe UI", 16, "bold")).pack(side="left", padx=20)

        # 状态指示
        self.status_dot = tk.Label(top, text="●", bg=self.C["card"],
                                    fg=self.C["sub"], font=("Segoe UI", 14))
        self.status_dot.pack(side="left", padx=(0, 5))
        self.status_label = tk.Label(top, text="待机", bg=self.C["card"],
                                      fg=self.C["sub"], font=("Segoe UI", 11))
        self.status_label.pack(side="left")

        # 周期时间
        self.cycle_label = tk.Label(top, text="周期: --ms", bg=self.C["card"],
                                     fg=self.C["sub"], font=("Segoe UI", 11))
        self.cycle_label.pack(side="right", padx=20)

        # 时间
        self.time_label = tk.Label(top, text="", bg=self.C["card"],
                                    fg=self.C["sub"], font=("Segoe UI", 10))
        self.time_label.pack(side="right", padx=10)
        self._tick_clock()

        # ── 中间区域：图像(左) + 信息面板(右) ──
        mid = tk.Frame(self.root, bg=self.C["bg"])
        mid.pack(fill="both", expand=True, padx=12, pady=8)
        mid.columnconfigure(0, weight=4)  # 图像区占4份
        mid.columnconfigure(1, weight=1)  # 信息面板占1份
        mid.rowconfigure(0, weight=1)

        # 图像区
        img_frame = tk.Frame(mid, bg="#000000", bd=0)
        img_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        img_frame.columnconfigure(0, weight=1)
        img_frame.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(img_frame, bg="#1C1C1E", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._render_canvas())
        self._canvas_img = None
        self._pil_cache = None

        # OK/NG 大字叠加层
        self.verdict_label = tk.Label(img_frame, text="", font=("Segoe UI", 72, "bold"),
                                       fg="white", bg="#1C1C1E", padx=30, pady=10)

        # 右侧信息面板
        info = tk.Frame(mid, bg=self.C["bg"])
        info.grid(row=0, column=1, sticky="nsew")
        info.columnconfigure(0, weight=1)

        row = 0

        # 计数卡片
        counter_card = tk.Frame(info, bg=self.C["card"], bd=0, relief="flat")
        counter_card.grid(row=row, column=0, sticky="ew", pady=(0, 8)); row += 1
        counter_card.columnconfigure((0, 1, 2), weight=1)

        for col, (label, color, attr) in enumerate([
            ("总数", self.C["text"], "lbl_total"),
            ("OK", self.C["ok"], "lbl_ok"),
            ("NG", self.C["ng"], "lbl_ng"),
        ]):
            f = tk.Frame(counter_card, bg=self.C["card"])
            f.grid(row=0, column=col, padx=8, pady=12)
            lbl = tk.Label(f, text="0", bg=self.C["card"], fg=color,
                           font=("Segoe UI", 28, "bold"))
            lbl.pack()
            tk.Label(f, text=label, bg=self.C["card"], fg=self.C["sub"],
                     font=("Segoe UI", 10)).pack()
            setattr(self, attr, lbl)

        # 良率
        self.yield_label = tk.Label(info, text="良率: --", bg=self.C["bg"],
                                     fg=self.C["text"], font=("Segoe UI", 14, "bold"))
        self.yield_label.grid(row=row, column=0, sticky="ew", pady=(0, 12)); row += 1

        # 缺陷信息
        self.defect_label = tk.Label(info, text="", bg=self.C["bg"],
                                      fg=self.C["sub"], font=("Segoe UI", 10),
                                      wraplength=200, justify="left")
        self.defect_label.grid(row=row, column=0, sticky="ew", pady=(0, 12)); row += 1

        # NG历史缩略图区
        tk.Label(info, text="最近NG", bg=self.C["bg"], fg=self.C["sub"],
                 font=("Segoe UI", 10)).grid(row=row, column=0, sticky="w"); row += 1

        self.ng_thumb_frame = tk.Frame(info, bg=self.C["bg"])
        self.ng_thumb_frame.grid(row=row, column=0, sticky="ew", pady=(4, 8)); row += 1
        self._ng_thumbs = []  # 保存PhotoImage引用

        # 按钮区
        btn_frame = tk.Frame(info, bg=self.C["bg"])
        btn_frame.grid(row=row, column=0, sticky="sew", pady=(8, 0)); row += 1
        btn_frame.columnconfigure((0, 1), weight=1)

        self._make_btn(btn_frame, "查看NG记录", self._show_ng_viewer, 0, 0)
        self._make_btn(btn_frame, "导出CSV", self._export_csv, 0, 1)
        self._make_btn(btn_frame, "重置统计", self._reset_counters, 1, 0)
        self._make_btn(btn_frame, "打开图片", self._open_local_image, 1, 1)

        # ── 底栏 ──
        bot = tk.Frame(self.root, bg=self.C["card"], height=56)
        bot.pack(fill="x", side="bottom")
        bot.pack_propagate(False)

        # 底栏按钮
        btn_style = {"font": ("Segoe UI", 12, "bold"), "bd": 0, "relief": "flat",
                     "padx": 20, "pady": 8, "cursor": "hand2"}

        self.btn_connect = tk.Button(bot, text="连接相机", bg=self.C["accent"],
                                      fg="white", command=self._toggle_camera, **btn_style)
        self.btn_connect.pack(side="left", padx=(16, 6), pady=8)

        self.btn_detect = tk.Button(bot, text="开始检测", bg=self.C["ok"],
                                     fg="white", command=self._toggle_detection,
                                     state="disabled", **btn_style)
        self.btn_detect.pack(side="left", padx=6, pady=8)

        self.btn_recheck = tk.Button(bot, text="复检", bg=self.C["warn"],
                                      fg="white", command=self._recheck,
                                      state="disabled", **btn_style)
        self.btn_recheck.pack(side="left", padx=6, pady=8)

        self.btn_detect_local = tk.Button(bot, text="检测当前图片", bg="#5856D6",
                                           fg="white", command=self._detect_local_image,
                                           **btn_style)
        self.btn_detect_local.pack(side="left", padx=6, pady=8)

        # 设定按钮（右侧）
        self.btn_settings = tk.Button(bot, text="⚙ 设定", bg="#E5E5EA",
                                       fg=self.C["text"], command=self._open_settings,
                                       **btn_style)
        self.btn_settings.pack(side="right", padx=(6, 16), pady=8)

        tk.Label(bot, text=f"v{self.VERSION}", bg=self.C["card"],
                 fg=self.C["sub"], font=("Segoe UI", 9)).pack(side="right", padx=10)

    # ═══════════════════════════════════════════════════════════
    #  图像显示
    # ═══════════════════════════════════════════════════════════
    def _show_image(self, img, verdict=None):
        if isinstance(img, np.ndarray):
            pil = cv2_to_pil(img)
        elif isinstance(img, Image.Image):
            pil = img
        else:
            return
        self._pil_cache = pil
        self._render_canvas()

        if verdict == "PASS":
            self.verdict_label.config(text="OK", bg=self.C["ok"])
            self.verdict_label.place(x=20, y=20)
        elif verdict == "FAIL":
            self.verdict_label.config(text="NG", bg=self.C["ng"])
            self.verdict_label.place(x=20, y=20)
        else:
            self.verdict_label.place_forget()

    def _render_canvas(self):
        if self._pil_cache is None:
            return
        cw = max(self.canvas.winfo_width(), 400)
        ch = max(self.canvas.winfo_height(), 300)
        fitted = fit_image(self._pil_cache, cw, ch)
        tk_img = ImageTk.PhotoImage(fitted)
        self.canvas.delete("all")
        self.canvas.create_image(cw // 2, ch // 2, anchor="center", image=tk_img)
        self._canvas_img = tk_img

    def _tick_clock(self):
        self.time_label.config(text=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.root.after(1000, self._tick_clock)

    def _update_counters(self):
        self.lbl_total.config(text=str(self.count_total))
        self.lbl_ok.config(text=str(self.count_ok))
        self.lbl_ng.config(text=str(self.count_ng))
        if self.count_total > 0:
            rate = self.count_ok / self.count_total * 100
            self.yield_label.config(text=f"良率: {rate:.1f}%")
        self.cycle_label.config(text=f"周期: {self.last_cycle_ms:.0f}ms")

    def _set_status(self, text, color=None):
        self.status_label.config(text=text)
        if color:
            self.status_dot.config(fg=color)

    def _make_btn(self, parent, text, cmd, r, c):
        b = tk.Button(parent, text=text, command=cmd, bg="#E5E5EA",
                      fg=self.C["text"], font=("Segoe UI", 9), bd=0,
                      relief="flat", padx=8, pady=4, cursor="hand2")
        b.grid(row=r, column=c, sticky="ew", padx=3, pady=3)

    # ═══════════════════════════════════════════════════════════
    #  相机控制
    # ═══════════════════════════════════════════════════════════
    def _toggle_camera(self):
        if self.camera_active:
            self._stop_camera()
        else:
            self._start_camera()

    def _start_camera(self):
        if self.camera is not None:
            self._stop_camera()

        mode = self._config.get("trigger_mode", "continuous")

        if OPT_AVAILABLE:
            self.camera = CameraWrapper()
        else:
            self.camera = USBCamera()

        try:
            # 自动搜索并连接相机
            if not self.camera.open():
                raise Exception("未找到相机，请检查网线连接")

            # 获取相机信息显示在状态栏
            info = getattr(self.camera, 'device_info', {})
            cam_ip = info.get('ip', '未知')
            cam_model = info.get('model', '')

            # 连接后先用连续模式预览（不管最终要用什么触发模式）
            if hasattr(self.camera, 'set_trigger_mode'):
                exposure = self._config.get("exposure_time")
                kwargs = {}
                if exposure:
                    kwargs["exposure_time"] = float(exposure) * 1000  # ms→μs
                # 先用连续模式让用户能看到画面
                self.camera.set_trigger_mode(mode="continuous", **kwargs)

            self.camera.start_grabbing()
        except Exception as e:
            messagebox.showerror("连接失败", f"{e}")
            if self.camera:
                try: self.camera.close()
                except: pass
            self.camera = None
            return

        self.camera_active = True
        self._preview_mode = True  # 标记当前是预览模式
        self._final_trigger_mode = mode  # 记住用户选的触发模式，开始检测时切换
        self.btn_connect.config(text="断开相机", bg=self.C["ng"])
        self.btn_detect.config(state="normal")
        self._set_status(f"已连接 {cam_ip} ({cam_model}) - 实时预览中", self.C["ok"])

        # 启动预览循环
        self._start_preview()

    def _stop_camera(self):
        self._stop_detection()
        self._preview_mode = False
        self.camera_active = False
        if self.camera:
            self.camera.stop_grabbing()
            self.camera.close()
            self.camera = None
        self.btn_connect.config(text="连接相机", bg=self.C["accent"])
        self.btn_detect.config(text="开始检测", state="disabled", bg=self.C["ok"])
        self.btn_recheck.config(state="disabled")
        self._set_status("待机", self.C["sub"])

    # ═══════════════════════════════════════════════════════════
    #  实时预览（连接后自动运行）
    # ═══════════════════════════════════════════════════════════
    def _start_preview(self):
        """启动实时预览循环"""
        self._preview_mode = True
        self._poll_preview()

    def _poll_preview(self):
        """预览轮询：从相机取图 → 直接显示（不做检测）"""
        if not self._preview_mode or not self.camera_active:
            return
        try:
            img = self.camera.grab()
            if img is not None and img.size > 0:
                self._show_image(img)
        except Exception:
            pass
        if self._preview_mode and self.camera_active:
            self.root.after(33, self._poll_preview)  # ~30fps

    # ═══════════════════════════════════════════════════════════
    #  检测控制（Timer轮询 + 处理线程，产线架构）
    # ═══════════════════════════════════════════════════════════
    def _toggle_detection(self):
        if self.detection_active:
            self._stop_detection()
        else:
            self._start_detection()

    def _start_detection(self):
        if not self.camera_active:
            return
        if self.detector.get_template_count() == 0:
            messagebox.showwarning("提示", "请先在「设定」中添加OK模板")
            return

        # 停止预览模式
        self._preview_mode = False

        # 切换到用户选择的触发模式
        final_mode = getattr(self, '_final_trigger_mode', 'continuous')
        if hasattr(self.camera, 'set_trigger_mode') and final_mode != "continuous":
            self.camera.stop_grabbing()
            exposure = self._config.get("exposure_time")
            kwargs = {}
            if exposure:
                kwargs["exposure_time"] = float(exposure) * 1000
            self.camera.set_trigger_mode(mode=final_mode, **kwargs)
            self.camera.start_grabbing()

        self.detection_active = True
        self._proc_stop = False
        self.btn_detect.config(text="停止检测", bg=self.C["ng"])
        self.btn_recheck.config(state="normal")
        self._set_status(f"检测中 ({final_mode}) - 等待触发", self.C["ok"])

        # PLC: 发送就绪信号
        if self.plc.enabled:
            self.plc.connect()

        # 启动处理线程
        threading.Thread(target=self._processing_worker, daemon=True).start()

        # 启动Timer轮询（10ms）
        self._poll_camera()

    def _stop_detection(self):
        self.detection_active = False
        self._proc_stop = True
        self.btn_detect.config(text="开始检测", bg=self.C["ok"])
        self.btn_recheck.config(state="disabled")
        if not self.camera_active:
            return

        # 恢复连续预览模式
        if hasattr(self.camera, 'set_trigger_mode'):
            try:
                self.camera.stop_grabbing()
                self.camera.set_trigger_mode(mode="continuous")
                self.camera.start_grabbing()
                self._start_preview()
                self._set_status("已停止检测 - 实时预览中", self.C["warn"])
                return
            except Exception:
                pass
        self._set_status("已停止", self.C["warn"])

    def _poll_camera(self):
        """10ms Timer轮询：从相机队列取图 → 送入处理队列"""
        if not self.detection_active:
            return
        try:
            img = self.camera.grab()
            if img is not None and img.size > 0:
                if self._proc_queue.full():
                    try: self._proc_queue.get_nowait()
                    except Empty: pass
                self._proc_queue.put(img)
        except Exception:
            pass
        if self.detection_active:
            self.root.after(10, self._poll_camera)

    def _processing_worker(self):
        """处理线程：取图 → 检测 → PLC → 存储 → UI回调"""
        while not self._proc_stop:
            try:
                frame = self._proc_queue.get(timeout=0.1)
            except Empty:
                continue

            try:
                t0 = time.time()
                self.detector.config = self._get_detector_config()
                report = self.detector.detect(frame)
                cost_ms = (time.time() - t0) * 1000

                # 统计
                self.count_total += 1
                is_ok = report.verdict == "PASS"
                if is_ok:
                    self.count_ok += 1
                else:
                    self.count_ng += 1
                self.last_cycle_ms = cost_ms

                # PLC输出
                if self.plc.enabled:
                    if is_ok:
                        self.plc.send_ok()
                    else:
                        self.plc.send_ng()

                # 存储
                self.storage.save(
                    annotated_img=report.annotated_image,
                    verdict=report.verdict,
                    defect_count=report.total_defects,
                    raw_img=frame,
                    template_name=report.matched_template,
                    cycle_ms=cost_ms,
                )

                # UI回调
                def update(r=report, ms=cost_ms, f=frame):
                    display = r.annotated_image if r.annotated_image is not None else f
                    self._show_image(display, verdict=r.verdict)
                    self._update_counters()
                    tmpl = f" [{r.matched_template}]" if r.matched_template else ""
                    self.defect_label.config(
                        text=f"缺陷:{r.total_defects}  耗时:{ms:.0f}ms{tmpl}")
                    if r.verdict != "PASS":
                        self._update_ng_thumbs()
                self.root.after(0, update)

            except Exception as e:
                print(f"Processing error: {e}")

    # ═══════════════════════════════════════════════════════════
    #  复检
    # ═══════════════════════════════════════════════════════════
    def _recheck(self):
        """复检：立即取一帧重新检测"""
        if not self.camera_active:
            return
        img = self.camera.grab()
        if img is None:
            self._set_status("复检：未取到图像", self.C["warn"])
            return

        self.detector.config = self._get_detector_config()
        report = self.detector.detect(img)

        if report.annotated_image is not None:
            self._show_image(report.annotated_image, verdict=report.verdict)
        self._set_status(f"复检结果: {report.verdict} (缺陷:{report.total_defects})",
                         self.C["ok"] if report.verdict == "PASS" else self.C["ng"])

    # ═══════════════════════════════════════════════════════════
    #  本地图片检测
    # ═══════════════════════════════════════════════════════════
    def _open_local_image(self):
        path = filedialog.askopenfilename(
            title="选择图像",
            filetypes=[("图像文件", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff"),
                       ("所有文件", "*.*")])
        if not path:
            return
        img = safe_imread(path)
        if img is None:
            messagebox.showerror("错误", f"无法读取: {path}")
            return
        self._local_image = img
        self._show_image(img)
        self._set_status(f"已加载: {os.path.basename(path)}", self.C["accent"])

    def _detect_local_image(self):
        if not hasattr(self, '_local_image') or self._local_image is None:
            messagebox.showinfo("提示", "请先点「打开图片」加载图像")
            return
        if self.detector.get_template_count() == 0:
            messagebox.showwarning("提示", "请先在「设定」中添加OK模板")
            return

        self.detector.config = self._get_detector_config()
        t0 = time.time()
        report = self.detector.detect(self._local_image)
        cost = (time.time() - t0) * 1000

        if report.annotated_image is not None:
            self._show_image(report.annotated_image, verdict=report.verdict)

        self.count_total += 1
        if report.verdict == "PASS":
            self.count_ok += 1
        else:
            self.count_ng += 1
        self.last_cycle_ms = cost
        self._update_counters()

        # 保存到存储（和相机检测一致）
        self.storage.save(
            annotated_img=report.annotated_image,
            verdict=report.verdict,
            defect_count=report.total_defects,
            raw_img=self._local_image,
            template_name=report.matched_template,
            cycle_ms=cost,
        )
        if report.verdict != "PASS":
            self._update_ng_thumbs()

        self._set_status(f"检测完成: {report.verdict}  缺陷:{report.total_defects}  {cost:.0f}ms",
                         self.C["ok"] if report.verdict == "PASS" else self.C["ng"])

    # ═══════════════════════════════════════════════════════════
    #  NG缩略图
    # ═══════════════════════════════════════════════════════════
    def _update_ng_thumbs(self):
        for w in self.ng_thumb_frame.winfo_children():
            w.destroy()
        self._ng_thumbs.clear()

        records = self.storage.get_records(verdict_filter="FAIL", limit=4)
        for i, rec in enumerate(records):
            path = self.storage.get_image_path(rec)
            if not os.path.exists(path):
                continue
            try:
                pil = Image.open(path)
                pil = pil.resize((60, 45), Image.LANCZOS)
                tk_img = ImageTk.PhotoImage(pil)
                lbl = tk.Label(self.ng_thumb_frame, image=tk_img, bg=self.C["bg"])
                lbl.grid(row=0, column=i, padx=2)
                self._ng_thumbs.append(tk_img)
            except Exception:
                pass

    # ═══════════════════════════════════════════════════════════
    #  NG查看器
    # ═══════════════════════════════════════════════════════════
    def _show_ng_viewer(self):
        win = tk.Toplevel(self.root)
        win.title("NG记录查看")
        win.geometry("800x600")
        win.configure(bg=self.C["bg"])

        records = self.storage.get_records(verdict_filter="FAIL", limit=100)
        if not records:
            tk.Label(win, text="暂无NG记录", bg=self.C["bg"], fg=self.C["sub"],
                     font=("Segoe UI", 14)).pack(expand=True)
            return

        # 图片显示区
        canvas = tk.Canvas(win, bg="#1C1C1E", highlightthickness=0)
        canvas.pack(fill="both", expand=True, padx=10, pady=(10, 0))

        info_label = tk.Label(win, text="", bg=self.C["bg"], fg=self.C["text"],
                               font=("Segoe UI", 10))
        info_label.pack(pady=5)

        nav = tk.Frame(win, bg=self.C["bg"])
        nav.pack(pady=(0, 10))

        idx = [0]
        tk_ref = [None]

        def show(i):
            if 0 <= i < len(records):
                idx[0] = i
                rec = records[i]
                path = self.storage.get_image_path(rec)
                if os.path.exists(path):
                    pil = Image.open(path)
                    cw, ch = canvas.winfo_width() or 700, canvas.winfo_height() or 400
                    pil = fit_image(pil, cw, ch)
                    tk_img = ImageTk.PhotoImage(pil)
                    canvas.delete("all")
                    canvas.create_image(cw // 2, ch // 2, anchor="center", image=tk_img)
                    tk_ref[0] = tk_img
                info_label.config(text=f"[{i+1}/{len(records)}]  {rec['time']}  "
                                       f"缺陷:{rec['defects']}  {rec['cycle_ms']}ms  "
                                       f"模板:{rec.get('template','')}")

        tk.Button(nav, text="◀ 上一张", command=lambda: show(idx[0] - 1),
                  bg="#E5E5EA", fg=self.C["text"], bd=0, padx=16, pady=6).pack(side="left", padx=5)
        tk.Button(nav, text="下一张 ▶", command=lambda: show(idx[0] + 1),
                  bg="#E5E5EA", fg=self.C["text"], bd=0, padx=16, pady=6).pack(side="left", padx=5)

        win.after(100, lambda: show(0))

    # ═══════════════════════════════════════════════════════════
    #  设定页面（密码保护）
    # ═══════════════════════════════════════════════════════════
    def _open_settings(self):
        pwd = self._config.get("password", DEFAULT_PASSWORD)
        dlg = tk.Toplevel(self.root)
        dlg.title("密码验证")
        dlg.geometry("300x150")
        dlg.resizable(False, False)
        dlg.grab_set()
        dlg.configure(bg=self.C["bg"])

        tk.Label(dlg, text="请输入设定密码", bg=self.C["bg"], fg=self.C["text"],
                 font=("Segoe UI", 12)).pack(pady=(20, 10))
        entry = tk.Entry(dlg, show="*", font=("Segoe UI", 14), justify="center")
        entry.pack(pady=5)
        entry.focus()

        def check(event=None):
            if entry.get() == pwd:
                dlg.destroy()
                self._show_settings_dialog()
            else:
                messagebox.showerror("错误", "密码不正确", parent=dlg)
                entry.delete(0, tk.END)

        entry.bind("<Return>", check)
        tk.Button(dlg, text="确认", command=check, bg=self.C["accent"],
                  fg="white", bd=0, padx=20, pady=6).pack(pady=10)

    def _show_settings_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("系统设定")
        win.geometry("650x700")
        win.configure(bg=self.C["bg"])
        win.grab_set()

        # 用Notebook做分页
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=10, pady=10)

        # ── Tab1: 相机设定 ──
        tab1 = tk.Frame(nb, bg=self.C["bg"])
        nb.add(tab1, text="  相机  ")
        r = 0

        tk.Label(tab1, text="相机IP:", bg=self.C["bg"]).grid(row=r, column=0, sticky="w", padx=10, pady=5)
        self._cfg_ip = tk.StringVar(value=self._config.get("camera_ip", "169.254.119.149"))
        tk.Entry(tab1, textvariable=self._cfg_ip, width=20).grid(row=r, column=1, sticky="w", pady=5); r+=1

        tk.Label(tab1, text="触发模式:", bg=self.C["bg"]).grid(row=r, column=0, sticky="w", padx=10, pady=5)
        self._cfg_trigger = tk.StringVar(value=self._config.get("trigger_mode", "hardware"))
        f_trig = tk.Frame(tab1, bg=self.C["bg"])
        f_trig.grid(row=r, column=1, sticky="w", pady=5); r+=1
        for txt, val in [("硬触发", "hardware"), ("软触发", "software"), ("连续", "continuous")]:
            tk.Radiobutton(f_trig, text=txt, variable=self._cfg_trigger, value=val,
                          bg=self.C["bg"]).pack(side="left", padx=5)

        tk.Label(tab1, text="曝光时间(ms):", bg=self.C["bg"]).grid(row=r, column=0, sticky="w", padx=10, pady=5)
        self._cfg_exposure = tk.DoubleVar(value=self._config.get("exposure_time", 20.0))
        tk.Entry(tab1, textvariable=self._cfg_exposure, width=10).grid(row=r, column=1, sticky="w", pady=5); r+=1

        # ── Tab2: 检测参数 ──
        tab2 = tk.Frame(nb, bg=self.C["bg"])
        nb.add(tab2, text="  检测参数  ")
        params = [
            ("最小面积", "min_area", 250, 50, 5000),
            ("最大面积", "max_area", 15000, 1000, 50000),
            ("差分阈值", "diff_threshold", 20, 5, 80),
            ("蓝色H最小", "blue_h_min", 75, 0, 180),
            ("蓝色H最大", "blue_h_max", 135, 0, 180),
            ("蓝色S最小", "blue_s_min", 40, 0, 255),
            ("蓝色V最小", "blue_v_min", 40, 0, 255),
            ("ROI Y起始%", "roi_y1", 0.10, 0.0, 1.0),
            ("ROI Y结束%", "roi_y2", 0.38, 0.0, 1.0),
            ("ROI X起始%", "roi_x1", 0.38, 0.0, 1.0),
            ("ROI X结束%", "roi_x2", 0.98, 0.0, 1.0),
            ("归一化均值", "normalize_target_mean", 120, 50, 200),
            ("归一化标准差", "normalize_target_std", 40, 10, 80),
        ]
        self._cfg_params = {}
        for i, (label, key, default, lo, hi) in enumerate(params):
            tk.Label(tab2, text=label, bg=self.C["bg"], font=("Segoe UI", 9)).grid(
                row=i, column=0, sticky="w", padx=10, pady=2)
            val = self._config.get(key, default)
            if isinstance(default, float):
                var = tk.DoubleVar(value=val)
            else:
                var = tk.IntVar(value=val)
            tk.Entry(tab2, textvariable=var, width=8).grid(row=i, column=1, sticky="w", padx=5, pady=2)
            self._cfg_params[key] = var

        # ── Tab3: OK模板 ──
        tab3 = tk.Frame(nb, bg=self.C["bg"])
        nb.add(tab3, text="  OK模板  ")

        self._tmpl_listbox = tk.Listbox(tab3, height=8, font=("Segoe UI", 10))
        self._tmpl_listbox.pack(fill="x", padx=10, pady=10)
        for name in self.detector.get_template_names():
            self._tmpl_listbox.insert(tk.END, name)

        tk.Label(tab3, text=f"共 {self.detector.get_template_count()} 个模板",
                 bg=self.C["bg"], fg=self.C["sub"]).pack(anchor="w", padx=10)

        bf = tk.Frame(tab3, bg=self.C["bg"])
        bf.pack(fill="x", padx=10, pady=5)
        tk.Button(bf, text="添加模板", command=lambda: self._add_template_in_settings(tab3),
                  bg="#E5E5EA", bd=0, padx=12, pady=4).pack(side="left", padx=3)
        tk.Button(bf, text="删除选中", command=lambda: self._remove_template_in_settings(),
                  bg=self.C["ng"], fg="white", bd=0, padx=12, pady=4).pack(side="left", padx=3)
        tk.Button(bf, text="清空全部", command=lambda: self._clear_templates_in_settings(),
                  bg=self.C["warn"], fg="white", bd=0, padx=12, pady=4).pack(side="left", padx=3)

        # ── Tab4: PLC设定 ──
        tab4 = tk.Frame(nb, bg=self.C["bg"])
        nb.add(tab4, text="  PLC  ")

        self._cfg_plc_enabled = tk.BooleanVar(value=self._config.get("plc_enabled", False))
        tk.Checkbutton(tab4, text="启用PLC通讯", variable=self._cfg_plc_enabled,
                       bg=self.C["bg"]).grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=10)

        tk.Label(tab4, text="PLC IP:", bg=self.C["bg"]).grid(row=1, column=0, sticky="w", padx=10, pady=5)
        self._cfg_plc_ip = tk.StringVar(value=self._config.get("plc_ip", "192.168.1.10"))
        tk.Entry(tab4, textvariable=self._cfg_plc_ip, width=20).grid(row=1, column=1, sticky="w", pady=5)

        tk.Label(tab4, text="端口:", bg=self.C["bg"]).grid(row=2, column=0, sticky="w", padx=10, pady=5)
        self._cfg_plc_port = tk.IntVar(value=self._config.get("plc_port", 502))
        tk.Entry(tab4, textvariable=self._cfg_plc_port, width=8).grid(row=2, column=1, sticky="w", pady=5)

        # ── Tab5: 系统 ──
        tab5 = tk.Frame(nb, bg=self.C["bg"])
        nb.add(tab5, text="  系统  ")

        tk.Label(tab5, text="设定密码:", bg=self.C["bg"]).grid(row=0, column=0, sticky="w", padx=10, pady=10)
        self._cfg_password = tk.StringVar(value=self._config.get("password", DEFAULT_PASSWORD))
        tk.Entry(tab5, textvariable=self._cfg_password, width=16).grid(row=0, column=1, sticky="w", pady=10)

        tk.Label(tab5, text="图片存储上限:", bg=self.C["bg"]).grid(row=1, column=0, sticky="w", padx=10, pady=5)
        self._cfg_max_images = tk.IntVar(value=self._config.get("max_images", 2000))
        tk.Entry(tab5, textvariable=self._cfg_max_images, width=8).grid(row=1, column=1, sticky="w", pady=5)

        # 保存按钮
        tk.Button(win, text="保存设定", bg=self.C["accent"], fg="white",
                  font=("Segoe UI", 12, "bold"), bd=0, padx=30, pady=8,
                  command=lambda: self._save_settings(win)).pack(pady=10)

    def _add_template_in_settings(self, parent):
        paths = filedialog.askopenfilenames(
            title="选择OK模板（可多选）",
            filetypes=[("图像文件", "*.jpg *.jpeg *.png *.bmp *.tif"), ("所有文件", "*.*")])
        for p in paths:
            img = safe_imread(p)
            if img is None:
                continue
            name = os.path.splitext(os.path.basename(p))[0]
            self.detector.add_template(name, img)
            self._tmpl_listbox.insert(tk.END, name)

    def _remove_template_in_settings(self):
        sel = self._tmpl_listbox.curselection()
        if not sel:
            return
        self.detector.remove_template(sel[0])
        self._tmpl_listbox.delete(sel[0])

    def _clear_templates_in_settings(self):
        if messagebox.askyesno("确认", "清空所有OK模板？"):
            self.detector.clear_templates()
            self._tmpl_listbox.delete(0, tk.END)

    def _save_settings(self, win):
        cfg = {
            "camera_ip": self._cfg_ip.get(),
            "trigger_mode": self._cfg_trigger.get(),
            "exposure_time": self._cfg_exposure.get(),
            "plc_enabled": self._cfg_plc_enabled.get(),
            "plc_ip": self._cfg_plc_ip.get(),
            "plc_port": self._cfg_plc_port.get(),
            "password": self._cfg_password.get(),
            "max_images": self._cfg_max_images.get(),
        }
        for key, var in self._cfg_params.items():
            cfg[key] = var.get()

        self._config = cfg
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

        self.storage.max_count = cfg.get("max_images", 2000)
        self.plc.enabled = cfg.get("plc_enabled", False)
        self.plc.ip = cfg.get("plc_ip", "192.168.1.10")
        self.plc.port = cfg.get("plc_port", 502)

        messagebox.showinfo("成功", "设定已保存")
        win.destroy()

    # ═══════════════════════════════════════════════════════════
    #  配置
    # ═══════════════════════════════════════════════════════════
    def _ensure_password_not_default(self):
        """首次运行时强制修改默认密码"""
        current_pwd = self._config.get("password", DEFAULT_PASSWORD)
        if current_pwd != DEFAULT_PASSWORD:
            return

        dlg = tk.Toplevel(self.root)
        dlg.title("首次使用 - 请修改密码")
        dlg.geometry("360x220")
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.configure(bg=self.C["bg"])

        tk.Label(dlg, text="系统检测到您正在使用默认密码，\n请立即修改为安全密码。",
                 bg=self.C["bg"], fg=self.C["text"], font=("Segoe UI", 11),
                 justify="center").pack(pady=(20, 10))

        tk.Label(dlg, text="新密码", bg=self.C["bg"], fg=self.C["text"],
                 font=("Segoe UI", 10)).pack(anchor="w", padx=40)
        entry1 = tk.Entry(dlg, show="*", font=("Segoe UI", 12), width=24)
        entry1.pack(pady=(0, 8))

        tk.Label(dlg, text="确认密码", bg=self.C["bg"], fg=self.C["text"],
                 font=("Segoe UI", 10)).pack(anchor="w", padx=40)
        entry2 = tk.Entry(dlg, show="*", font=("Segoe UI", 12), width=24)
        entry2.pack(pady=(0, 12))
        entry1.focus()

        def save_new_password():
            p1 = entry1.get().strip()
            p2 = entry2.get().strip()
            if not p1:
                messagebox.showerror("错误", "密码不能为空", parent=dlg)
                return
            if p1 != p2:
                messagebox.showerror("错误", "两次输入的密码不一致", parent=dlg)
                entry2.delete(0, tk.END)
                return
            if p1 == DEFAULT_PASSWORD:
                messagebox.showerror("错误", "新密码不能与默认密码相同", parent=dlg)
                return
            self._config["password"] = p1
            self._save_config()
            messagebox.showinfo("成功", "密码已修改，请妥善保管", parent=dlg)
            dlg.destroy()

        tk.Button(dlg, text="确认修改", command=save_new_password,
                  bg=self.C["accent"], fg="white", bd=0,
                  font=("Segoe UI", 11, "bold"), padx=30, pady=6).pack(pady=5)

        # 强制等待用户修改，禁用关闭按钮取消
        def on_close():
            messagebox.showwarning("提示", "首次使用必须修改默认密码", parent=dlg)

        dlg.protocol("WM_DELETE_WINDOW", on_close)
        self.root.wait_window(dlg)

    def _save_config(self):
        """保存配置到文件"""
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self._config, f, indent=2, ensure_ascii=False)
        except Exception as e:
            messagebox.showerror("错误", f"保存配置失败: {e}")

    def _load_config(self) -> dict:
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _get_detector_config(self) -> dict:
        c = self._config
        return {
            "min_area": c.get("min_area", 250),
            "max_area": c.get("max_area", 15000),
            "diff_threshold": c.get("diff_threshold", 20),
            "blue_h_min": c.get("blue_h_min", 75),
            "blue_h_max": c.get("blue_h_max", 135),
            "blue_s_min": c.get("blue_s_min", 40),
            "blue_s_max": 255,
            "blue_v_min": c.get("blue_v_min", 40),
            "blue_v_max": 255,
            "roi_y1": c.get("roi_y1", 0.10),
            "roi_y2": c.get("roi_y2", 0.38),
            "roi_x1": c.get("roi_x1", 0.38),
            "roi_x2": c.get("roi_x2", 0.98),
            "normalize_target_mean": c.get("normalize_target_mean", 120),
            "normalize_target_std": c.get("normalize_target_std", 40),
        }

    # ═══════════════════════════════════════════════════════════
    #  导出 & 重置
    # ═══════════════════════════════════════════════════════════
    def _export_csv(self):
        records = self.storage.get_records(limit=99999)
        if not records:
            messagebox.showinfo("提示", "暂无记录")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv", filetypes=[("CSV", "*.csv")],
            initialfile=f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=["id", "time", "verdict", "defects", "cycle_ms", "template"])
            writer.writeheader()
            writer.writerows(records)
        messagebox.showinfo("完成", f"已导出 {len(records)} 条记录")

    def _reset_counters(self):
        if messagebox.askyesno("确认", "重置统计计数？"):
            self.count_total = self.count_ok = self.count_ng = 0
            self.last_cycle_ms = 0
            self._update_counters()
            self.yield_label.config(text="良率: --")


def main():
    root = tk.Tk()
    app = MoldInspectorApp(root)

    def on_close():
        if app.camera_active:
            app._stop_camera()
        app.storage.flush()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
