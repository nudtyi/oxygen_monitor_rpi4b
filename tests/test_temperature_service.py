"""
双通道温度独立管理模块单元测试 (tests/test_temperature_service.py)
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.temperature_service import (
    UNAVAILABLE_TEXT,
    TemperatureManager,
    celsius_to_fahrenheit,
    fahrenheit_to_celsius,
)


def test_celsius_fahrenheit_bidirectional_conversion() -> None:
    """验证 ℃ 与 ℉ 换算精度与非法输入拦截。"""
    assert celsius_to_fahrenheit(0.0) == pytest.approx(32.0)
    assert celsius_to_fahrenheit(25.0) == pytest.approx(77.0)
    assert celsius_to_fahrenheit(100.0) == pytest.approx(212.0)

    assert fahrenheit_to_celsius(32.0) == pytest.approx(0.0)
    assert fahrenheit_to_celsius(77.0) == pytest.approx(25.0)
    assert fahrenheit_to_celsius(212.0) == pytest.approx(100.0)

    with pytest.raises(ValueError):
        celsius_to_fahrenheit(math.nan)


def test_water_and_device_temperatures_strictly_separated() -> None:
    """验证水体温度与设备温度严格分开，任一缺失时仅该通道显示'不可用'，绝不互相顶替填充。"""
    mgr = TemperatureManager()

    # 场景 1：水体温度缺失，设备温度正常
    res1 = mgr.evaluate_dual_temperatures(
        water_temp_c=None, device_temp_c=30.5, data_source="SIMULATED"
    )
    assert res1["water"].valid is False
    assert res1["water"].display_c == UNAVAILABLE_TEXT
    assert res1["water"].display_f == UNAVAILABLE_TEXT

    assert res1["device"].valid is True
    assert res1["device"].temp_c == pytest.approx(30.5)
    assert res1["device"].temp_f == pytest.approx(86.9)
    assert res1["device"].is_simulated is True

    # 场景 2：水体温度正常，设备温度超量程无效
    res2 = mgr.evaluate_dual_temperatures(
        water_temp_c=22.4, device_temp_c=135.0, data_source="REAL_DEVICE"
    )
    assert res2["water"].valid is True
    assert res2["water"].temp_c == pytest.approx(22.4)
    assert res2["water"].is_simulated is False

    assert res2["device"].valid is False
    assert res2["device"].display_c == UNAVAILABLE_TEXT
