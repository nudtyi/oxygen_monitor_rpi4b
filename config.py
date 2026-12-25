"""
Oxygen Monitor V1.0 - 全局集中配置模块 (config.py)
纯真实传感器采集模式（仅接收、存储与显示 PreSens OXYBase WR-RS485M 真实探头数据）。
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

# 项目根目录与统一路径管理（兼容 Windows 10/11 与未来 ARM64 Linux）
BASE_DIR: Path = Path(__file__).resolve().parent
DATABASE_DIR: Path = BASE_DIR / "database"
DATABASE_PATH: Path = DATABASE_DIR / "oxygen_monitor.db"
LOGS_DIR: Path = BASE_DIR / "logs"
LOG_FILE_PATH: Path = LOGS_DIR / "oxygen_monitor.log"
FRONTEND_TEMPLATES_DIR: Path = BASE_DIR / "frontend" / "templates"
FRONTEND_STATIC_DIR: Path = BASE_DIR / "frontend" / "static"


@dataclass
class SerialConfig:
    """
    RS485 / Modbus RTU 串口连接配置。
    串口号 port 默认置空（由界面自动搜索或手动选择，并持久化至 SQLite，业务代码绝不硬编码 COMx）。
    """

    port: str = ""
    baudrate: Optional[int] = 19200        # PreSens 官方出厂默认 19200
    bytesize: Optional[int] = 8
    parity: Optional[str] = "N"
    stopbits: Optional[float] = 2          # 无校验时官方标准为 2 停止位
    slave_id: Optional[int] = 1            # 默认从站 ID = 1
    timeout_sec: float = 1.5

    SUPPORTED_BAUDRATES: List[int] = field(
        default_factory=lambda: [4800, 9600, 19200, 38400, 57600, 115200]
    )
    SUPPORTED_BYTESIZES: List[int] = field(default_factory=lambda: [7, 8])
    SUPPORTED_PARITIES: List[str] = field(default_factory=lambda: ["N", "E", "O"])
    SUPPORTED_STOPBITS: List[float] = field(default_factory=lambda: [1, 2])


@dataclass
class PreSensProtocolConfig:
    """PreSens OXYBase WR-RS485M 官方 Modbus RTU 寄存器映射配置（经真机实测核验）。"""

    reg_firmware_date: int = 1023
    reg_firmware_version: int = 1031
    reg_serial_number: int = 1063
    reg_oxygen_unit: int = 2089
    reg_oxygen_value: int = 2091
    reg_error_status: int = 2093
    reg_temp_unit: int = 2409
    reg_salinity: int = 3115
    reg_volatile_pressure: int = 3147
    reg_interval_rate: int = 3499
    reg_measurement_block: int = 4895      # 4895~4908 共 14 寄存器原子块
    reg_auto_temp_comp: int = 5611
    reg_measurement_mode: int = 5703
    target_interval_sec: int = 1           # 自动激活探头内部连续采样周期 (1秒/点)
    post_write_delay_ms: int = 300         # 官方写操作后强制等待 300ms
    max_retries: int = 3
    auto_configure_on_connect: bool = True # Read-Before-Write 保护 10,000 次 Flash 寿命


@dataclass
class AcquisitionConfig:
    """真实探头后台轮询采集参数。"""

    sample_interval_sec: float = 1.0       # 上位机轮询周期 (1秒/点)，与探头采样周期一致


@dataclass
class AlarmThresholdsConfig:
    """六类报警阈值与超时参数配置。"""

    do_low_mg_l: float = 5.0
    do_high_mg_l: float = 12.0
    water_temp_low_c: float = 15.0
    water_temp_high_c: float = 32.0
    data_timeout_sec: float = 15.0
    hysteresis_do_mg_l: float = 0.15
    hysteresis_temp_c: float = 0.3


@dataclass
class ValidityBoundsConfig:
    """物理有效量程边界定义。"""

    do_min_mg_l: float = 0.0
    do_max_mg_l: float = 50.0
    water_temp_min_c: float = -5.0
    water_temp_max_c: float = 65.0
    device_temp_min_c: float = -20.0
    device_temp_max_c: float = 85.0
    pressure_min_hpa: float = 500.0
    pressure_max_hpa: float = 1500.0
    salinity_min_psu: float = 0.0
    salinity_max_psu: float = 50.0


@dataclass
class AppConfig:
    """应用程序顶层配置聚合（Raspberry Pi 4B 64-bit 真实传感器版）。"""

    app_name: str = "Oxygen Monitor V1.0"
    device_model: str = "PreSens OXYBase WR-RS485M"
    run_mode: str = "real_device"
    host: str = os.environ.get("OXYGEN_MONITOR_HOST", "0.0.0.0")
    port: int = int(os.environ.get("OXYGEN_MONITOR_PORT", "5050"))
    debug: bool = False

    serial: SerialConfig = field(default_factory=SerialConfig)
    protocol: PreSensProtocolConfig = field(default_factory=PreSensProtocolConfig)
    acquisition: AcquisitionConfig = field(default_factory=AcquisitionConfig)
    alarms: AlarmThresholdsConfig = field(default_factory=AlarmThresholdsConfig)
    bounds: ValidityBoundsConfig = field(default_factory=ValidityBoundsConfig)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
