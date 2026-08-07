"""
camera.py - OPT相机硬触发取流模块 v2.0
========================================
新增功能：
  1. 硬触发模式（Line1/Line2 + 上升沿/下降沿）
  2. 软触发（Software）
  3. 连续采集模式
  4. USB摄像头兜底
  
核心改动（相对原版）：
  - IndustrialCamera 新增 setup_trigger() / set_trigger_mode()
  - grab() 内部自动处理 payload → numpy
  - 新增 grab_timeout / grab_strategy 配置
"""

import sys
import os
import ctypes
import time
import logging
import numpy as np

logger = logging.getLogger("Camera")

# ============================================================
#  尝试导入 OPT SDK
# ============================================================
OPT_AVAILABLE = False
try:
    from SciCam_class import *
    OPT_AVAILABLE = True
    logger.info("OPT SDK 加载成功")
except ImportError:
    logger.warning("OPT SDK 未找到，将使用USB摄像头模式")

try:
    import cv2
except ImportError:
    pass


# ╔══════════════════════════════════════════════════════════════╗
# ║  OPT工业相机（支持硬触发/软触发/连续采集）                       ║
# ╚══════════════════════════════════════════════════════════════╝

class IndustrialCamera:
    """
    OPT工业相机封装
    
    支持三种取图模式：
      - continuous : 连续采集（TriggerMode=Off）
      - hardware   : 硬触发（Line1/Line2 外部IO信号）
      - software   : 软触发（程序发送TriggerSoftware命令）
    """

    # 触发模式常量
    MODE_CONTINUOUS = "continuous"
    MODE_HARDWARE   = "hardware"
    MODE_SOFTWARE   = "software"

    def __init__(self, device_index=0, tl_type=None):
        """
        参数:
            device_index: 设备索引（多相机时选择）
            tl_type: 传输层类型，None则自动检测GigE
        """
        if not OPT_AVAILABLE:
            raise RuntimeError("OPT SDK 未加载，无法使用工业相机")
        
        self.cam = SciCamera()
        self.device_index = device_index
        self.tl_type = tl_type or SciCamTLType.SciCam_TLType_Gige
        
        self.is_open = False
        self.is_grabbing = False
        self.trigger_mode = self.MODE_CONTINUOUS
        
        # 默认配置
        self.grab_timeout_ms = 5000      # 连续模式超时
        self.hw_trigger_timeout_ms = 30000  # 硬触发超时（更长）

    # ----------------------------------------------------------
    #  打开 / 关闭
    # ----------------------------------------------------------
    def open(self) -> bool:
        """枚举并打开相机"""
        self.device_info = {}  # 保存连接的设备信息
        
        devInfos = SCI_DEVICE_INFO_LIST()
        nRet = SciCamera.SciCam_DiscoveryDevices(devInfos, self.tl_type)
        if nRet != SCI_CAMERA_OK:
            logger.error(f"枚举设备失败: {nRet}")
            return False
        
        if devInfos.count == 0:
            logger.error("未找到OPT相机")
            return False
        
        if self.device_index >= devInfos.count:
            logger.error(f"设备索引 {self.device_index} 超出范围 (共{devInfos.count}台)")
            return False
        
        # 打印并保存设备信息
        for i in range(devInfos.count):
            info = devInfos.pDevInfo[i]
            ip = self._parse_ip(info)
            sn = self._parse_string(info.info.gigeInfo.serialNumber)
            model = self._parse_string(info.info.gigeInfo.modelName)
            logger.info(f"  设备[{i}]: IP={ip}, SN={sn}, Model={model}")
            if i == self.device_index:
                self.device_info = {"ip": ip, "sn": sn, "model": model}
        
        # 创建设备
        nRet = self.cam.SciCam_CreateDevice(devInfos.pDevInfo[self.device_index])
        if nRet != SCI_CAMERA_OK:
            logger.error(f"创建设备失败: {nRet}")
            return False
        
        # 打开设备
        nRet = self.cam.SciCam_OpenDevice()
        if nRet != SCI_CAMERA_OK:
            logger.error(f"打开设备失败: {nRet}")
            return False
        
        self.is_open = True
        logger.info(f"相机已打开 (设备[{self.device_index}])")
        return True

    def close(self):
        """关闭相机并释放资源"""
        self.stop_grabbing()
        if self.is_open:
            self.cam.SciCam_CloseDevice()
            self.cam.SciCam_DeleteDevice()
            self.is_open = False
            logger.info("相机已关闭")

    # ----------------------------------------------------------
    #  触发模式配置（核心！）
    # ----------------------------------------------------------
    def set_trigger_mode(self, mode: str, **kwargs):
        """
        设置触发模式
        
        参数:
            mode: "continuous" / "hardware" / "software"
            kwargs:
                trigger_source:     "Line1" / "Line2" (硬触发时)
                trigger_activation: "RisingEdge" / "FallingEdge"
                exposure_time:      曝光时间(μs)
                gain:               增益(dB)
                timeout:            取图超时(ms)
        """
        if not self.is_open:
            logger.error("设备未打开")
            return False
        
        xml_type = SciCamDeviceXmlType.SciCam_DeviceXml_Camera
        self.trigger_mode = mode
        
        if mode == self.MODE_CONTINUOUS:
            # 连续采集：关闭触发模式
            nRet = self.cam.SciCam_SetEnumValueByStringEx(
                xml_type, "TriggerMode", "Off")
            if nRet != SCI_CAMERA_OK:
                logger.error(f"设置连续模式失败: {nRet}")
                return False
            
            timeout = kwargs.get("timeout", self.grab_timeout_ms)
            self.cam.SciCam_SetGrabTimeout(timeout)
            logger.info("触发模式: 连续采集")
        
        elif mode == self.MODE_HARDWARE:
            # 硬触发
            source = kwargs.get("trigger_source", "Line1")
            activation = kwargs.get("trigger_activation", "RisingEdge")
            timeout = kwargs.get("timeout", self.hw_trigger_timeout_ms)
            
            # ① TriggerMode = On
            nRet = self.cam.SciCam_SetEnumValueByStringEx(
                xml_type, "TriggerMode", "On")
            if nRet != SCI_CAMERA_OK:
                logger.error(f"设置TriggerMode=On失败: {nRet}")
                return False
            
            # ② TriggerSource = Line1/Line2
            nRet = self.cam.SciCam_SetEnumValueByStringEx(
                xml_type, "TriggerSource", source)
            if nRet != SCI_CAMERA_OK:
                logger.error(f"设置TriggerSource={source}失败: {nRet}")
                return False
            
            # ③ TriggerActivation = RisingEdge/FallingEdge
            nRet = self.cam.SciCam_SetEnumValueByStringEx(
                xml_type, "TriggerActivation", activation)
            if nRet != SCI_CAMERA_OK:
                logger.warning(f"设置TriggerActivation失败(部分型号不支持): {nRet}")
            
            # ④ 超时
            self.cam.SciCam_SetGrabTimeout(timeout)
            
            logger.info(f"触发模式: 硬触发 ({source}, {activation}, timeout={timeout}ms)")
        
        elif mode == self.MODE_SOFTWARE:
            # 软触发
            nRet = self.cam.SciCam_SetEnumValueByStringEx(
                xml_type, "TriggerMode", "On")
            if nRet != SCI_CAMERA_OK:
                logger.error(f"设置TriggerMode=On失败: {nRet}")
                return False
            
            nRet = self.cam.SciCam_SetEnumValueByStringEx(
                xml_type, "TriggerSource", "Software")
            if nRet != SCI_CAMERA_OK:
                logger.error(f"设置TriggerSource=Software失败: {nRet}")
                return False
            
            timeout = kwargs.get("timeout", self.grab_timeout_ms)
            self.cam.SciCam_SetGrabTimeout(timeout)
            logger.info("触发模式: 软触发")
        
        # 设置曝光和增益（可选）
        exposure = kwargs.get("exposure_time")
        if exposure is not None:
            self.cam.SciCam_SetFloatValue("ExposureTime", float(exposure))
            logger.info(f"曝光: {exposure} μs")
        
        gain = kwargs.get("gain")
        if gain is not None:
            self.cam.SciCam_SetFloatValue("Gain", float(gain))
            logger.info(f"增益: {gain} dB")
        
        return True

    # ----------------------------------------------------------
    #  取流控制
    # ----------------------------------------------------------
    def start_grabbing(self):
        """开始取流"""
        if not self.is_open:
            return False
        self.cam.SciCam_ClearPayloadBuffer()
        nRet = self.cam.SciCam_StartGrabbing()
        if nRet != SCI_CAMERA_OK:
            logger.error(f"开始取流失败: {nRet}")
            return False
        self.is_grabbing = True
        logger.info("取流已启动")
        return True

    def stop_grabbing(self):
        """停止取流"""
        if self.is_grabbing:
            self.cam.SciCam_StopGrabbing()
            self.is_grabbing = False
            logger.info("取流已停止")

    # ----------------------------------------------------------
    #  取图（核心）
    # ----------------------------------------------------------
    def grab(self) -> np.ndarray:
        """
        获取一帧图像（阻塞等待）
        
        - 连续模式：直接取
        - 硬触发模式：阻塞等待外部信号
        - 软触发模式：先发TriggerSoftware命令再取
        
        返回:
            numpy BGR图像，失败返回 None
        """
        if not self.is_grabbing:
            return None
        
        # 软触发模式：先发触发命令
        if self.trigger_mode == self.MODE_SOFTWARE:
            xml_type = SciCamDeviceXmlType.SciCam_DeviceXml_Camera
            self.cam.SciCam_SetCommandValueEx(xml_type, "TriggerSoftware")
        
        ppayload = ctypes.c_void_p()
        nRet = self.cam.SciCam_Grab(ppayload)
        if nRet != SCI_CAMERA_OK:
            return None
        
        # 获取属性
        attr = SCI_CAM_PAYLOAD_ATTRIBUTE()
        nRet = SciCam_Payload_GetAttribute(ppayload, attr)
        if nRet != SCI_CAMERA_OK:
            self.cam.SciCam_FreePayload(ppayload)
            return None
        
        w = attr.imgAttr.width
        h = attr.imgAttr.height
        pixel_type = attr.imgAttr.pixelType
        
        # 获取图像数据指针
        pImg = ctypes.c_void_p()
        nRet = SciCam_Payload_GetImage(ppayload, pImg)
        if nRet != SCI_CAMERA_OK or pImg.value is None:
            self.cam.SciCam_FreePayload(ppayload)
            return None
        
        # 转numpy
        image = self._to_numpy(pImg, w, h, pixel_type)
        
        # 释放payload
        self.cam.SciCam_FreePayload(ppayload)
        
        return image

    def trigger_software(self):
        """手动发送一次软触发命令"""
        if self.is_grabbing and self.trigger_mode == self.MODE_SOFTWARE:
            xml_type = SciCamDeviceXmlType.SciCam_DeviceXml_Camera
            self.cam.SciCam_SetCommandValueEx(xml_type, "TriggerSoftware")

    # ----------------------------------------------------------
    #  内部：payload → numpy
    # ----------------------------------------------------------
    def _to_numpy(self, pImg, w, h, pixel_type) -> np.ndarray:
        """将SDK图像数据转为numpy BGR"""
        try:
            # Mono8 / Bayer8
            if pixel_type in [0x01080001, 0x01080002,  # Mono8, Mono8s
                              0x01080008, 0x01080009,   # BayerGR8, BayerRG8
                              0x0108000A, 0x0108000B]:  # BayerGB8, BayerBG8
                buf = (ctypes.c_ubyte * (w * h)).from_address(pImg.value)
                img = np.frombuffer(buf, dtype=np.uint8).reshape(h, w).copy()
                
                # Bayer → BGR
                bayer_map = {
                    0x01080008: cv2.COLOR_BayerGR2BGR,
                    0x01080009: cv2.COLOR_BayerRG2BGR,
                    0x0108000A: cv2.COLOR_BayerGB2BGR,
                    0x0108000B: cv2.COLOR_BayerBG2BGR,
                }
                if pixel_type in bayer_map:
                    img = cv2.cvtColor(img, bayer_map[pixel_type])
                else:
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
                return img
            
            # RGB8
            elif pixel_type == 0x02180014:
                buf = (ctypes.c_ubyte * (w * h * 3)).from_address(pImg.value)
                img = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 3).copy()
                return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            
            # BGR8
            elif pixel_type == 0x02180015:
                buf = (ctypes.c_ubyte * (w * h * 3)).from_address(pImg.value)
                return np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 3).copy()
            
            # Mono10/12/16
            elif pixel_type in [0x01100003, 0x01100005, 0x01100007, 0x01100025]:
                buf = (ctypes.c_ubyte * (w * h * 2)).from_address(pImg.value)
                img16 = np.frombuffer(buf, dtype=np.uint16).reshape(h, w).copy()
                img8 = (img16 >> 4).astype(np.uint8)  # 12bit→8bit
                return cv2.cvtColor(img8, cv2.COLOR_GRAY2BGR)
            
            else:
                # 尝试按Mono8处理
                buf = (ctypes.c_ubyte * (w * h)).from_address(pImg.value)
                img = np.frombuffer(buf, dtype=np.uint8).reshape(h, w).copy()
                return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        
        except Exception as e:
            logger.error(f"图像转换失败: {e}")
            return None

    # ----------------------------------------------------------
    #  辅助
    # ----------------------------------------------------------
    def _parse_ip(self, info):
        ip = info.info.gigeInfo.ip
        return f"{ip & 0xFF}.{(ip >> 8) & 0xFF}.{(ip >> 16) & 0xFF}.{(ip >> 24) & 0xFF}"

    def _parse_string(self, arr):
        s = ''
        for c in arr:
            if c == 0: break
            s += chr(c)
        return s

    def __del__(self):
        self.close()


# ╔══════════════════════════════════════════════════════════════╗
# ║  USB摄像头（兜底方案）                                         ║
# ╚══════════════════════════════════════════════════════════════╝

class USBCamera:
    """USB摄像头，当OPT SDK不可用时的兜底方案"""

    def __init__(self, index=0):
        self.index = index
        self.cap = None

    def open(self) -> bool:
        self.cap = cv2.VideoCapture(self.index)
        if not self.cap.isOpened():
            return False
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        return True

    def close(self):
        if self.cap:
            self.cap.release()
            self.cap = None

    def grab(self) -> np.ndarray:
        if self.cap is None:
            return None
        ret, frame = self.cap.read()
        return frame if ret else None

    def start_grabbing(self):
        pass

    def stop_grabbing(self):
        pass
