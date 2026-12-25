"""
溶解氧 (DO) 五单位转换与氧饱和度 (%SAT) 独立算法模块 (backend/services/do_converter.py)
严格遵循任务书第 三.3 节要求：
1. 以 mg/L 为统一基础单位：
     ug_l   = mg_l * 1000
     ppm    = mg_l             (仅作为淡水条件下的近似值)
     mmol_l = mg_l / 31.998
2. %SAT 必须同时依据【水体温度 (℃)、绝对大气压力 (hPa)、盐度 (PSU/‰)】计算理论氧饱和浓度 (Benson & Krause 1984 / APHA 标准方程)。
3. 严禁虚构数据：当基础 DO 值或任一必需环境参数（水温、气压、盐度）缺失或超出物理有效范围时，
   不得输出虚构的 %SAT（必须返回 None，前端显示“不可用”）。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

import numpy as np

O2_MOLAR_MASS_G_MOL: float = 31.998
STANDARD_AIR_O2_VOL_PCT: float = 20.95
UNAVAILABLE_TEXT: str = "不可用"


def _is_valid_number(val: Optional[float]) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return bool(np.isfinite(float(val)))
    except (TypeError, ValueError):
        return False


def calculate_do_saturation_mg_l(
    water_temp_c: Optional[float],
    ambient_pressure_hpa: Optional[float],
    salinity_psu: Optional[float],
) -> Optional[float]:
    """
    依据 Benson & Krause (1984) 国际标准水质方程计算给定水温、绝对气压与盐度下的理论饱和溶解氧浓度 C* (mg/L)。
    任一环境参数缺失或越界时返回 None，绝不使用隐藏默认值虚构结果。
    """
    if not (
        _is_valid_number(water_temp_c)
        and _is_valid_number(ambient_pressure_hpa)
        and _is_valid_number(salinity_psu)
    ):
        return None

    t_c = float(water_temp_c)  # type: ignore[arg-type]
    p_hpa = float(ambient_pressure_hpa)  # type: ignore[arg-type]
    sal = float(salinity_psu)  # type: ignore[arg-type]

    # 物理有效区间校验（液态水 0~60℃ 或过冷水 -5~65℃，绝对气压 500~1500 hPa，盐度 0~50 PSU）
    if not (-5.0 <= t_c <= 65.0) or not (500.0 <= p_hpa <= 1500.0) or not (0.0 <= sal <= 50.0):
        return None

    t_k = t_c + 273.15

    # 1. 标准大气压 (1013.25 hPa) 下淡水溶解氧饱和度 ln(C_fresh)
    ln_c_fresh = (
        -139.34411
        + (1.575701e5 / t_k)
        - (6.642308e7 / (t_k**2))
        + (1.243800e10 / (t_k**3))
        - (8.621949e11 / (t_k**4))
    )

    # 2. 盐度修正因子 Fs
    salinity_term = sal * (0.017674 - (10.754 / t_k) + (2140.7 / (t_k**2)))
    c_1atm = float(np.exp(ln_c_fresh - salinity_term))

    # 3. 绝对大气压与水蒸气饱和分压修正
    p_atm = p_hpa / 1013.25
    pwv_atm = float(np.exp(11.8571 - (3840.70 / t_k) - (216961.0 / (t_k**2))))
    if p_atm <= pwv_atm:
        return None

    theta = 0.000975 - (1.426e-5 * t_c) + (6.436e-8 * (t_c**2))
    pressure_correction = ((p_atm - pwv_atm) / (1.0 - pwv_atm)) * (
        (1.0 - theta * p_atm) / (1.0 - theta)
    )

    c_star = c_1atm * pressure_correction
    return c_star if c_star > 0.0 else None


def calculate_percent_saturation(
    do_mg_l: Optional[float],
    water_temp_c: Optional[float],
    ambient_pressure_hpa: Optional[float],
    salinity_psu: Optional[float],
) -> Optional[float]:
    """
    计算氧饱和度 %SAT = (DO_mg_l / C*_mg_l) * 100。
    若 DO 或任一环境参数缺失，严格返回 None。
    """
    if not _is_valid_number(do_mg_l) or float(do_mg_l) < 0.0:  # type: ignore[arg-type]
        return None

    c_star = calculate_do_saturation_mg_l(
        water_temp_c=water_temp_c,
        ambient_pressure_hpa=ambient_pressure_hpa,
        salinity_psu=salinity_psu,
    )
    if c_star is None or c_star <= 0.0:
        return None

    return (float(do_mg_l) / c_star) * 100.0  # type: ignore[arg-type]


@dataclass
class DOFiveUnitsResult:
    """溶解氧五种工程单位（含 % vol）同步转换结果。"""

    mg_l: Optional[float]
    ug_l: Optional[float]
    ppm: Optional[float]
    mmol_l: Optional[float]
    sat_percent: Optional[float]
    theoretical_sat_mg_l: Optional[float]
    vol_percent: Optional[float] = None
    ppm_note: str = "淡水条件近似值"

    def to_display_dict(self) -> Dict[str, Any]:
        """生成包含数值与前端规范化文本（缺失显示“不可用”）的字典。"""
        raw = asdict(self)
        raw["display"] = {
            "mg_l": f"{self.mg_l:.2f}" if self.mg_l is not None else UNAVAILABLE_TEXT,
            "ug_l": f"{self.ug_l:.1f}" if self.ug_l is not None else UNAVAILABLE_TEXT,
            "vol_percent": f"{self.vol_percent:.2f}" if self.vol_percent is not None else UNAVAILABLE_TEXT,
            "ppm": f"{self.ppm:.2f}" if self.ppm is not None else UNAVAILABLE_TEXT,
            "mmol_l": f"{self.mmol_l:.4f}" if self.mmol_l is not None else UNAVAILABLE_TEXT,
            "sat_percent": f"{self.sat_percent:.1f}" if self.sat_percent is not None else UNAVAILABLE_TEXT,
        }
        return raw


def convert_do_all_units(
    do_mg_l: Optional[float],
    water_temp_c: Optional[float] = None,
    ambient_pressure_hpa: Optional[float] = None,
    salinity_psu: Optional[float] = None,
    min_valid_mg_l: float = 0.0,
    max_valid_mg_l: float = 50.0,
) -> DOFiveUnitsResult:
    """
    以 mg/L 为基础单位一次性计算 mg/L、μg/L、% vol、ppm、mmol/L、%SAT 指标。
    """
    if not _is_valid_number(do_mg_l):
        return DOFiveUnitsResult(None, None, None, None, None, None, None)

    mg_val = float(do_mg_l)  # type: ignore[arg-type]
    if not (min_valid_mg_l <= mg_val <= max_valid_mg_l):
        return DOFiveUnitsResult(None, None, None, None, None, None, None)

    # 严格执行任务书公式:
    # ug_l = mg_l * 1000
    # ppm = mg_l
    # mmol_l = mg_l / 31.998
    ug_val = mg_val * 1000.0
    ppm_val = mg_val
    mmol_val = mg_val / O2_MOLAR_MASS_G_MOL

    c_star = calculate_do_saturation_mg_l(
        water_temp_c=water_temp_c,
        ambient_pressure_hpa=ambient_pressure_hpa,
        salinity_psu=salinity_psu,
    )
    sat_pct = (mg_val / c_star) * 100.0 if (c_star is not None and c_star > 0.0) else None
    vol_pct = (sat_pct / 100.0) * STANDARD_AIR_O2_VOL_PCT if sat_pct is not None else None

    return DOFiveUnitsResult(
        mg_l=round(mg_val, 4),
        ug_l=round(ug_val, 2),
        ppm=round(ppm_val, 4),
        mmol_l=round(mmol_val, 5),
        sat_percent=round(sat_pct, 2) if sat_pct is not None else None,
        theoretical_sat_mg_l=round(c_star, 4) if c_star is not None else None,
        vol_percent=round(vol_pct, 2) if vol_pct is not None else None,
    )
