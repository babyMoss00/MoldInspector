"""
plc_io.py - PLC通讯模块
========================
功能：
  - NG时发送停机信号给冲床PLC
  - OK时发送允许继续信号
  - 支持 Modbus TCP（工厂最常见）
  - 预留扩展接口

依赖：
  pip install pymodbus    (实际部署时安装)
"""

import logging
import time
import threading

logger = logging.getLogger("PLC_IO")

# 尝试导入pymodbus
MODBUS_AVAILABLE = False
ModbusTcpClient = None

try:
    from pymodbus.client import ModbusTcpClient
    MODBUS_AVAILABLE = True
except ImportError:
    logger.warning("pymodbus 未安装或版本不兼容，PLC通讯将使用模拟模式")
    MODBUS_AVAILABLE = False


class PLCController:
    """
    PLC通讯控制器

    用法：
        plc = PLCController(ip="192.168.1.10", port=502)
        plc.connect()
        plc.send_ok()      # 检测OK → 允许冲床继续
        plc.send_ng()      # 检测NG → 冲床停机
        plc.disconnect()

    Modbus寄存器约定（需与PLC侧确认）：
        线圈地址 0: OK信号 (True=OK)
        线圈地址 1: NG信号 (True=NG/停机)
        线圈地址 2: 系统就绪 (True=视觉系统运行中)
    """

    def __init__(self, ip: str = "192.168.1.10", port: int = 502,
                 ok_addr: int = 0, ng_addr: int = 1, ready_addr: int = 2,
                 log_func=None, enabled: bool = True):
        self.ip = ip
        self.port = port
        self.ok_addr = ok_addr
        self.ng_addr = ng_addr
        self.ready_addr = ready_addr
        self.log_func = log_func
        self.enabled = enabled

        self.client = None
        self.is_connected = False
        self._lock = threading.Lock()

    def log(self, msg):
        if self.log_func:
            self.log_func(msg)
        else:
            logger.info(msg)

    def connect(self) -> bool:
        """连接PLC"""
        if not self.enabled:
            self.log("PLC通讯已禁用")
            return True

        if not MODBUS_AVAILABLE:
            self.log("pymodbus未安装，使用模拟模式")
            self.is_connected = True
            return True

        try:
            self.client = ModbusTcpClient(self.ip, port=self.port, timeout=3)
            result = self.client.connect()
            if result:
                self.is_connected = True
                self.log(f"PLC已连接: {self.ip}:{self.port}")
                # 发送系统就绪信号
                self._write_coil(self.ready_addr, True)
                return True
            else:
                self.log(f"PLC连接失败: {self.ip}:{self.port}")
                return False
        except Exception as e:
            self.log(f"PLC连接异常: {e}")
            return False

    def disconnect(self):
        """断开PLC"""
        if self.client and self.is_connected:
            try:
                self._write_coil(self.ready_addr, False)
                self.client.close()
            except Exception:
                pass
        self.is_connected = False
        self.log("PLC已断开")

    def send_ok(self):
        """发送OK信号 → 冲床允许继续"""
        if not self.enabled:
            return
        with self._lock:
            self._write_coil(self.ok_addr, True)
            self._write_coil(self.ng_addr, False)

    def send_ng(self):
        """发送NG信号 → 冲床停机"""
        if not self.enabled:
            return
        with self._lock:
            self._write_coil(self.ok_addr, False)
            self._write_coil(self.ng_addr, True)
        self.log("⚠ NG信号已发送 → 冲床停机")

    def reset_signals(self):
        """复位所有信号"""
        if not self.enabled:
            return
        with self._lock:
            self._write_coil(self.ok_addr, False)
            self._write_coil(self.ng_addr, False)

    def _write_coil(self, addr: int, value: bool):
        """写单个线圈"""
        if not MODBUS_AVAILABLE or not self.client:
            return
        try:
            self.client.write_coil(addr, value)
        except Exception as e:
            self.log(f"PLC写入失败 addr={addr}: {e}")

    def test_connection(self) -> bool:
        """测试PLC连接"""
        if not MODBUS_AVAILABLE:
            return True  # 模拟模式下始终返回True
        try:
            if self.client and self.is_connected:
                result = self.client.read_coils(0, 1)
                return not result.isError()
        except Exception:
            pass
        return False
