"""
DO 五单位换算与氧饱和度 (%SAT) 独立算法单元测试 (tests/test_do_converter.py)
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.do_converter import (
    UNAVAILABLE_TEXT,
    calculate_do_saturation_mg_l,
    calculate_percent_saturation,
    convert_do_all_units,
)


def test_five_do_units_exact_formulas() -> None:
    """验证 mg/L -> μg/L、ppm、mmol/L、%SAT 五种单位换算公式精确性。"""
    res = convert_do_all_units(
        do_mg_l=8.263,
        water_temp_c=25.0,
        ambient_pressure_hpa=1013.25,
        salinity_psu=0.0,
    )
    assert res.mg_l == pytest.approx(8.263, rel=1e-5)
    assert res.ug_l == pytest.approx(8.263 * 1000.0, rel=1e-5)
    assert res.ppm == pytest.approx(8.263, rel=1e-5)
    assert res.mmol_l == pytest.approx(8.263 / 31.998, rel=1e-4)
    # 25℃、1013.25 hPa、0 PSU 淡水标准饱和溶氧约 8.263 mg/L -> %SAT ≈ 100%
    assert res.sat_percent is not None
    assert res.sat_percent == pytest.approx(100.0, abs=0.4)


def test_benson_krause_solubility_physics_relationships() -> None:
    """验证饱和溶解氧随水温升高下降、随盐度升高下降、随气压降低下降的物理规律。"""
    c_20c_fresh = calculate_do_saturation_mg_l(20.0, 1013.25, 0.0)
    c_25c_fresh = calculate_do_saturation_mg_l(25.0, 1013.25, 0.0)
    c_25c_marine = calculate_do_saturation_mg_l(25.0, 1013.25, 35.0)
    c_25c_high_alt = calculate_do_saturation_mg_l(25.0, 850.0, 0.0)

    assert c_20c_fresh is not None and c_20c_fresh == pytest.approx(9.09, abs=0.05)
    assert c_25c_fresh is not None and c_25c_fresh == pytest.approx(8.26, abs=0.05)
    assert c_20c_fresh > c_25c_fresh
    assert c_25c_marine is not None and c_25c_marine < c_25c_fresh
    assert c_25c_high_alt is not None and c_25c_high_alt < c_25c_fresh


@pytest.mark.parametrize(
    "water_temp,pressure,salinity",
    [
        (None, 1013.25, 0.0),      # 缺失水温
        (25.0, None, 0.0),         # 缺失气压
        (25.0, 1013.25, None),     # 缺失盐度
        (float("nan"), 1013.25, 0.0),
        (25.0, 200.0, 0.0),        # 气压越界无效
        (25.0, 1013.25, -2.0),     # 负盐度无效
    ],
)
def test_missing_or_invalid_environment_never_fabricates_percent_sat(
    water_temp, pressure, salinity
) -> None:
    """核心规范测试：环境参数缺失或无效时，绝不输出虚构的 %SAT（必须为 None / '不可用'），而其余四单位照常计算。"""
    assert calculate_percent_saturation(8.0, water_temp, pressure, salinity) is None

    res = convert_do_all_units(
        do_mg_l=8.0,
        water_temp_c=water_temp,
        ambient_pressure_hpa=pressure,
        salinity_psu=salinity,
    )
    assert res.mg_l == pytest.approx(8.0)
    assert res.ug_l == pytest.approx(8000.0)
    assert res.ppm == pytest.approx(8.0)
    assert res.mmol_l == pytest.approx(8.0 / 31.998, rel=1e-4)
    assert res.sat_percent is None
    assert res.to_display_dict()["display"]["sat_percent"] == UNAVAILABLE_TEXT


def test_missing_or_out_of_range_do_marks_all_five_units_unavailable() -> None:
    """当基础 DO 值缺失或负值越界时，五种单位全部显示'不可用'。"""
    for invalid_do in [None, -1.5, 99.0, math.nan]:
        res = convert_do_all_units(invalid_do, 25.0, 1013.25, 0.0)
        disp = res.to_display_dict()["display"]
        for key in ("mg_l", "ug_l", "ppm", "mmol_l", "sat_percent"):
            assert disp[key] == UNAVAILABLE_TEXT
