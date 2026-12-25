"""
独立双通道温度管理模块 (backend/services/temperature_service.py)
严格遵循任务书第 三.4 节要求：
1. 水体温度 (water_temp) 与设备温度 (device_temp) 完全独立管理、独立校验、分开显示。
2. 支持摄氏度 (℃) 与华氏度 (℉) 双向精确换算。
3. 缺失或超出物理有效范围的温度数据标记为不可用（显示“不可用”），绝不用虚假数值或另一通道温度顶替填充。
4. 明确标记数据来源（SIMULATED 模拟数据 vs REAL_DEVICE 真实设备数据）。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

import numpy as np

from config import ValidityBoundsConfig

UNAVAILABLE_TEXT = "不可用"


def celsius_to_fahrenheit(temp_c: float) -> float:
    """摄氏度 (℃) 转华氏度 (℉): F = C * 9/5 + 32。"""
    if temp_c is None or isinstance(temp_c, bool) or not np.isfinite(float(temp_c)):
        raise ValueError(f"无效的摄氏温度输入: {temp_c}")
    return float(temp_c) * 9.0 / 5.0 + 32.0


def fahrenheit_to_celsius(temp_f: float) -> float:
    """华氏度 (℉) 转摄氏度 (℃): C = (F - 32) * 5/9。"""
    if temp_f is None or isinstance(temp_f, bool) or not np.isfinite(float(temp_f)):
        raise ValueError(f"无效的华氏温度输入: {temp_f}")
    return (float(temp_f) - 32.0) * 5.0 / 9.0


@dataclass
class TemperatureChannelState:
    """单个温度通道（水体温度 或 设备温度）标准化状态。"""

    channel_name: str
    available: bool
    valid: bool
    temp_c: Optional[float]
    temp_f: Optional[float]
    data_source: str          # "SIMULATED", "REAL_DEVICE", "UNAVAILABLE"
    is_simulated: bool
    display_c: str
    display_f: str
    invalid_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TemperatureManager:
    """独立管理水体温度与设备内部温度的业务服务类。"""

    def __init__(self, bounds: Optional[ValidityBoundsConfig] = None) -> None:
        self.bounds = bounds or ValidityBoundsConfig()

    def _evaluate_channel(
        self,
        channel_name: str,
        raw_temp_c: Optional[float],
        min_c: float,
        max_c: float,
        data_source: str,
    ) -> TemperatureChannelState:
        is_sim = data_source == "SIMULATED"

        if raw_temp_c is None or isinstance(raw_temp_c, bool):
            return TemperatureChannelState(
                channel_name=channel_name,
                available=False,
                valid=False,
                temp_c=None,
                temp_f=None,
                data_source="UNAVAILABLE",
                is_simulated=is_sim,
                display_c=UNAVAILABLE_TEXT,
                display_f=UNAVAILABLE_TEXT,
                invalid_reason="传感器未提供该通道温度数据",
            )

        try:
            val_c = float(raw_temp_c)
        except (TypeError, ValueError):
            return TemperatureChannelState(
                channel_name=channel_name,
                available=False,
                valid=False,
                temp_c=None,
                temp_f=None,
                data_source=data_source,
                is_simulated=is_sim,
                display_c=UNAVAILABLE_TEXT,
                display_f=UNAVAILABLE_TEXT,
                invalid_reason="温度数据格式非法",
            )

        if not np.isfinite(val_c) or not (min_c <= val_c <= max_c):
            return TemperatureChannelState(
                channel_name=channel_name,
                available=False,
                valid=False,
                temp_c=None,
                temp_f=None,
                data_source=data_source,
                is_simulated=is_sim,
                display_c=UNAVAILABLE_TEXT,
                display_f=UNAVAILABLE_TEXT,
                invalid_reason=f"温度超出有效量程 [{min_c}, {max_c}] ℃: {val_c}",
            )

        val_c_rounded = round(val_c, 2)
        val_f_rounded = round(celsius_to_fahrenheit(val_c), 2)
        return TemperatureChannelState(
            channel_name=channel_name,
            available=True,
            valid=True,
            temp_c=val_c_rounded,
            temp_f=val_f_rounded,
            data_source=data_source,
            is_simulated=is_sim,
            display_c=f"{val_c_rounded:.2f}",
            display_f=f"{val_f_rounded:.2f}",
            invalid_reason="",
        )

    def evaluate_dual_temperatures(
        self,
        water_temp_c: Optional[float],
        device_temp_c: Optional[float],
        data_source: str = "SIMULATED",
    ) -> Dict[str, TemperatureChannelState]:
        """同时独立评估水体温度与设备温度，绝不互相填充。"""
        water_state = self._evaluate_channel(
            channel_name="water_temperature",
            raw_temp_c=water_temp_c,
            min_c=self.bounds.water_temp_min_c,
            max_c=self.bounds.water_temp_max_c,
            data_source=data_source,
        )
        device_state = self._evaluate_channel(
            channel_name="device_temperature",
            raw_temp_c=device_temp_c,
            min_c=self.bounds.device_temp_min_c,
            max_c=self.bounds.device_temp_max_c,
            data_source=data_source,
        )
        return {
            "water": water_state,
            "device": device_state,
        }
