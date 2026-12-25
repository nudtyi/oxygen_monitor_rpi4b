"""
设备通信管理与 Modbus RTU 通信框架模块 (backend/communication/comm_manager.py)
严格遵循任务书第 三.8 节与第 五 节开发规范：
1. 业务代码绝不硬编码任何串口名称（如 COM3 等）。
2. 本阶段不编造未经确认的 Modbus 寄存器地址、设备默认波特率、默认从站地址或数据格式。
3. 提供完整的串口自动搜索、手动参数设置、串口物理连接测试、PyModbus RTU 客户端适配骨架与实时通信日志缓冲。
4. 定义统一的 BaseDeviceDriver 接口，供第一阶段模拟设备驱动与下一阶段真实 PreSens 寄存器驱动无缝对接。
"""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Deque, Dict, List, Optional

import serial
from serial.tools import list_ports

from config import SerialConfig

logger = logging.getLogger(__name__)


@dataclass
class RawDeviceSample:
    """设备驱动层采集返回的原始物理量结构（统一基础单位）。"""

    timestamp: str
    do_mg_l: Optional[float]
    water_temp_c: Optional[float]
    device_temp_c: Optional[float]
    ambient_pressure_hpa: Optional[float]
    salinity_psu: Optional[float]
    device_connected: bool
    comm_ok: bool
    device_status: str
    data_source: str          # "SIMULATED" 或 "REAL_DEVICE"
    error_message: str = ""


class BaseDeviceDriver(ABC):
    """设备采集驱动统一抽象基类（兼容 Windows 与未来 ARM64 Linux）。"""

    @abstractmethod
    def connect(self) -> bool:
        """建立设备连接。"""

    @abstractmethod
    def disconnect(self) -> None:
        """断开设备连接。"""

    @abstractmethod
    def is_connected(self) -> bool:
        """返回当前连接状态。"""

    @abstractmethod
    def read_sample(self) -> RawDeviceSample:
        """读取单次测量样本。"""


class RealModbusFrameworkDriver(BaseDeviceDriver):
    """
    真实 PreSens OXYBase WR-RS485M Modbus RTU 通信框架驱动（第一阶段骨架）。
    注意：严格遵守任务书要求，不编造任何寄存器地址或虚构真实设备测量值；
    负责管理真实串口/Modbus 会话连接状态，待第二阶段导入确认的官方寄存器表后填充寄存器读取逻辑。
    """

    def __init__(self, comm_manager: "CommunicationManager") -> None:
        self._comm = comm_manager
        self._serial: Optional[serial.Serial] = None
        self._connected = False
        self._lock = threading.RLock()

    def connect(self) -> bool:
        with self._lock:
            cfg = self._comm.serial_config
            ok, msg = self._comm.validate_serial_params(cfg)
            if not ok:
                self._connected = False
                self._comm.append_log("ERROR", f"真实设备模式连接被拒绝: {msg}")
                return False

            try:
                self.disconnect()
                self._serial = self._comm.open_pyserial_instance(cfg)
                self._connected = True
                self._comm.append_log(
                    "INFO",
                    f"串口 {cfg.port} 已打开 ({cfg.baudrate} bps, {cfg.bytesize}{cfg.parity}{cfg.stopbits}, 从站地址={cfg.slave_id})",
                )
                self._comm.append_log(
                    "WARN",
                    "当前为第一阶段通信框架：尚未绑定官方寄存器地址表，不发送虚构寄存器读指令，亦不生成虚假实测值。",
                )
                return True
            except Exception as exc:
                self._connected = False
                logger.error("打开真实串口失败: %s", exc)
                self._comm.append_log("ERROR", f"打开串口失败: {exc}")
                return False

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
            if self._serial is not None:
                try:
                    if self._serial.is_open:
                        port_name = self._serial.port
                        self._serial.close()
                        self._comm.append_log("INFO", f"已关闭串口连接 ({port_name})")
                except Exception as exc:
                    logger.warning("关闭串口异常: %s", exc)
                finally:
                    self._serial = None

    def is_connected(self) -> bool:
        return bool(self._connected and self._serial is not None and self._serial.is_open)

    def read_sample(self) -> RawDeviceSample:
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        if not self.is_connected():
            return RawDeviceSample(
                timestamp=now_iso,
                do_mg_l=None,
                water_temp_c=None,
                device_temp_c=None,
                ambient_pressure_hpa=None,
                salinity_psu=None,
                device_connected=False,
                comm_ok=False,
                device_status="DISCONNECTED",
                data_source="REAL_DEVICE",
                error_message="真实设备串口未连接或已断开",
            )

        # 第一阶段严禁编造真实设备寄存器与真实测量数据，所有测量通道如实返回 None（前端显示“不可用”）
        return RawDeviceSample(
            timestamp=now_iso,
            do_mg_l=None,
            water_temp_c=None,
            device_temp_c=None,
            ambient_pressure_hpa=None,
            salinity_psu=None,
            device_connected=True,
            comm_ok=True,
            device_status="AWAITING_PROTOCOL_MAP",
            data_source="REAL_DEVICE",
            error_message="串口物理连接正常；真实寄存器映射待第二阶段依据官方手册启用",
        )


class CommunicationManager:
    """串口自动扫描、通信参数校验、连接测试与实时通信日志管理器。"""

    PARITY_MAP = {
        "N": serial.PARITY_NONE,
        "E": serial.PARITY_EVEN,
        "O": serial.PARITY_ODD,
    }
    STOPBITS_MAP = {
        1: serial.STOPBITS_ONE,
        1.0: serial.STOPBITS_ONE,
        1.5: serial.STOPBITS_ONE_POINT_FIVE,
        2: serial.STOPBITS_TWO,
        2.0: serial.STOPBITS_TWO,
    }
    BYTESIZE_MAP = {
        7: serial.SEVENBITS,
        8: serial.EIGHTBITS,
    }

    def __init__(self, serial_cfg: SerialConfig, max_logs: int = 300) -> None:
        self.serial_config = serial_cfg
        self._lock = threading.RLock()
        self._logs: Deque[Dict[str, str]] = deque(maxlen=max_logs)
        self.append_log("INFO", "通信管理模块已初始化（等待串口扫描或模拟模式运行）")

    def append_log(self, level: str, message: str) -> None:
        entry = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
            "level": level.upper(),
            "message": message,
        }
        with self._lock:
            self._logs.append(entry)
        level_map = {"WARN": logger.warning, "WARNING": logger.warning, "ERROR": logger.error}
        log_fn = level_map.get(level.upper(), logger.info)
        log_fn("[COMM] %s", message)

    def get_logs(self, limit: int = 150) -> List[Dict[str, str]]:
        with self._lock:
            items = list(self._logs)
        return items[-max(1, limit) :]

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()
        self.append_log("INFO", "通信日志已手动清空")

    def scan_serial_ports(self) -> List[Dict[str, str]]:
        """自动搜索当前操作系统所有可用串口设备（Linux 优先排列 /dev/ttyPRESENS 与 /dev/ttyUSB*）。"""
        import os

        ports_info: List[Dict[str, str]] = []
        seen: set[str] = set()
        try:
            # 若树莓派已配置 udev 固定别名 /dev/ttyPRESENS，优先置顶展示
            if os.path.exists("/dev/ttyPRESENS"):
                ports_info.append(
                    {
                        "port": "/dev/ttyPRESENS",
                        "description": "PreSens USB-RS485 固定别名 (udev)",
                        "hwid": "UDEV:PRESENS-RS485",
                        "manufacturer": "FTDI",
                    }
                )
                seen.add("/dev/ttyPRESENS")

            for p in list_ports.comports():
                if p.device in seen:
                    continue
                seen.add(p.device)
                ports_info.append(
                    {
                        "port": p.device,
                        "description": p.description or p.device,
                        "hwid": p.hwid or "",
                        "manufacturer": getattr(p, "manufacturer", "") or "",
                    }
                )

            def _port_priority(item: Dict[str, str]) -> int:
                dev = item["port"]
                if dev == "/dev/ttyPRESENS":
                    return 0
                if dev.startswith("/dev/ttyUSB") or dev.startswith("/dev/ttyACM"):
                    return 1
                if "USB" in (item["description"] + item["hwid"]).upper():
                    return 2
                return 3

            ports_info.sort(key=_port_priority)
            self.append_log(
                "INFO",
                f"完成串口自动搜索：共发现 {len(ports_info)} 个串口设备"
                + (f" ({', '.join(x['port'] for x in ports_info)})" if ports_info else ""),
            )
        except Exception as exc:
            logger.exception("扫描串口列表失败: %s", exc)
            self.append_log("ERROR", f"串口扫描异常: {exc}")
        return ports_info

    def update_serial_config(self, payload: Dict[str, Any]) -> SerialConfig:
        """更新串口与 Modbus RTU 参数配置。"""
        with self._lock:
            if "port" in payload:
                self.serial_config.port = str(payload["port"] or "").strip()
            if "baudrate" in payload:
                val = payload["baudrate"]
                self.serial_config.baudrate = int(val) if val not in (None, "") else None
            if "bytesize" in payload:
                val = payload["bytesize"]
                self.serial_config.bytesize = int(val) if val not in (None, "") else None
            if "parity" in payload:
                val = str(payload["parity"] or "").strip().upper()
                self.serial_config.parity = val if val else None
            if "stopbits" in payload:
                val = payload["stopbits"]
                self.serial_config.stopbits = float(val) if val not in (None, "") else None
            if "slave_id" in payload:
                val = payload["slave_id"]
                self.serial_config.slave_id = int(val) if val not in (None, "") else None
            if "timeout_sec" in payload and payload["timeout_sec"] not in (None, ""):
                self.serial_config.timeout_sec = max(0.2, float(payload["timeout_sec"]))

            self.append_log(
                "INFO",
                f"通信参数已更新: 端口={self.serial_config.port or '未选择'}, "
                f"波特率={self.serial_config.baudrate or '未设置'}, "
                f"数据位={self.serial_config.bytesize or '未设置'}, "
                f"校验位={self.serial_config.parity or '未设置'}, "
                f"停止位={self.serial_config.stopbits or '未设置'}, "
                f"从站地址={self.serial_config.slave_id or '未设置'}",
            )
            return self.serial_config

    @classmethod
    def validate_serial_params(cls, cfg: SerialConfig) -> tuple[bool, str]:
        """校验通信参数完整性（未确认的参数禁止使用隐式编造默认值）。"""
        if not cfg.port:
            return False, "请先选择串口名称"
        if cfg.baudrate is None:
            return False, "请显式设置波特率（不预设未经确认的设备默认值）"
        if cfg.bytesize not in cls.BYTESIZE_MAP:
            return False, "请显式设置有效的数据位 (7 或 8)"
        if cfg.parity not in cls.PARITY_MAP:
            return False, "请显式设置有效的校验位 (N / E / O)"
        if cfg.stopbits not in cls.STOPBITS_MAP:
            return False, "请显式设置有效的停止位 (1 或 2)"
        if cfg.slave_id is None or not (1 <= int(cfg.slave_id) <= 247):
            return False, "请显式设置有效的 Modbus 从站地址 (1 ~ 247)"
        return True, "参数校验通过"

    @classmethod
    def open_pyserial_instance(cls, cfg: SerialConfig) -> serial.Serial:
        stop_val = cls.STOPBITS_MAP[cfg.stopbits]  # type: ignore[index]
        return serial.Serial(
            port=cfg.port,
            baudrate=int(cfg.baudrate),  # type: ignore[arg-type]
            bytesize=cls.BYTESIZE_MAP[int(cfg.bytesize)],  # type: ignore[arg-type]
            parity=cls.PARITY_MAP[str(cfg.parity)],
            stopbits=stop_val,
            timeout=cfg.timeout_sec,
            write_timeout=cfg.timeout_sec,
        )

    def test_connection(self, override_params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        执行设备通信端口连接测试：
        验证用户指定的串口与通信参数是否可在物理层/Modbus客户端层正常打开与初始化，
        不向总线发送任何未经确认的编造寄存器指令。
        """
        temp_cfg = SerialConfig(**asdict(self.serial_config))
        if override_params:
            if override_params.get("port") is not None:
                temp_cfg.port = str(override_params["port"]).strip()
            if override_params.get("baudrate") not in (None, ""):
                temp_cfg.baudrate = int(override_params["baudrate"])
            if override_params.get("bytesize") not in (None, ""):
                temp_cfg.bytesize = int(override_params["bytesize"])
            if override_params.get("parity") not in (None, ""):
                temp_cfg.parity = str(override_params["parity"]).strip().upper()
            if override_params.get("stopbits") not in (None, ""):
                temp_cfg.stopbits = float(override_params["stopbits"])
            if override_params.get("slave_id") not in (None, ""):
                temp_cfg.slave_id = int(override_params["slave_id"])

        ok, msg = self.validate_serial_params(temp_cfg)
        if not ok:
            self.append_log("WARN", f"连接测试未通过参数校验: {msg}")
            return {"success": False, "message": msg}

        self.append_log(
            "INFO",
            f"开始 PreSens Modbus RTU 真机只读握手测试: {temp_cfg.port} @ {temp_cfg.baudrate} bps, "
            f"{temp_cfg.bytesize}{temp_cfg.parity}{temp_cfg.stopbits}, SlaveID={temp_cfg.slave_id}",
        )

        try:
            from backend.communication.presens_modbus import probe_presens_handshake_readonly

            probe_res = probe_presens_handshake_readonly(temp_cfg)
            ok_msg = (
                f"PreSens 真机握手成功 ({temp_cfg.port})！"
                f" 固件={probe_res['firmware_version']}, 序列号={probe_res['serial_number']}, "
                f"当前水温={probe_res['water_temp_c']}℃, 原始氧值={probe_res['raw_oxygen']} (单位 {probe_res['oxygen_unit_hex']}), "
                f"相位={probe_res['phase_deg']}°, 幅值={probe_res['signal_amplitude_uv']}µV, "
                f"采样周期={probe_res['interval_sec']}s, 错误码=0x{probe_res['error_code']:X}"
            )
            self.append_log("INFO", f"TX(读固件1031): {probe_res['tx_fw_hex']}")
            self.append_log("INFO", f"RX(固件响应): {probe_res['rx_fw_hex']}")
            self.append_log("INFO", ok_msg)
            return {"success": True, "message": ok_msg, "probe_info": probe_res}
        except Exception as exc:
            err_text = f"PreSens Modbus 真机握手失败 ({temp_cfg.port}): {exc}"
            self.append_log("ERROR", err_text)
            return {"success": False, "message": err_text}
