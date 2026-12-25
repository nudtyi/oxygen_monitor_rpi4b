"""
树莓派 4B GPIO 继电器电源控制模块 (backend/hardware/relay_controller.py)
通过 Raspberry Pi OS 原生 pinctrl 控制 GPIO17 (物理 Pin 11)，实现 PreSens 探头 12V 物理通断电。
支持：
- active_high (高电平触发: ON = op dh, OFF = op dl)
- active_low  (低电平触发: ON = op dl, OFF = ip pn 高阻输入，彻底避免 5V 光耦漏电吸合)
- 通电后自动等待 5.0 秒 (满足 PreSens 官方 4.5s 上电启动时间) 再自动重连采集。
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


class RelayPowerController:
    """控制 PreSens 溶氧仪探头 12V 供电继电器。"""

    def __init__(
        self,
        gpio_pin: int = 17,
        trigger_mode: str = "active_high",
        warmup_sec: float = 5.0,
        default_on: bool = True,
    ) -> None:
        self.gpio_pin = int(gpio_pin)
        self.trigger_mode = trigger_mode if trigger_mode in ("active_high", "active_low") else "active_high"
        self.warmup_sec = max(1.0, float(warmup_sec))
        self._pinctrl_path: Optional[str] = (
            shutil.which("pinctrl") if sys.platform.startswith("linux") else None
        )
        self.supported: bool = bool(self._pinctrl_path)
        self._lock = threading.RLock()
        self._powered: bool = bool(default_on)
        self._warming_up: bool = False
        self._last_error: str = ""
        self._warmup_seq: int = 0

        if self.supported:
            self._apply_hardware_state(self._powered)

    def _apply_hardware_state(self, power_on: bool) -> bool:
        if not self._pinctrl_path:
            return False
        if self.trigger_mode == "active_high":
            args = ["op", "dh"] if power_on else ["op", "dl"]
        else:
            # 低电平触发 5V 光耦继电器：吸合输出低电平 (op dl)，断开切换为无上拉高阻输入 (ip pn)
            args = ["op", "dl"] if power_on else ["ip", "pn"]

        cmd = [self._pinctrl_path, "set", str(self.gpio_pin)] + args
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0)
            if res.returncode != 0:
                self._last_error = (res.stderr or res.stdout or f"exit={res.returncode}").strip()
                logger.error("继电器 GPIO%d 控制失败 (%s): %s", self.gpio_pin, cmd, self._last_error)
                return False
            self._last_error = ""
            logger.info("继电器 GPIO%d -> %s (mode=%s, cmd=%s)", self.gpio_pin, "ON" if power_on else "OFF", self.trigger_mode, " ".join(args))
            return True
        except Exception as exc:
            self._last_error = str(exc)
            logger.exception("执行 pinctrl 异常: %s", exc)
            return False

    def set_trigger_mode(self, mode: str) -> None:
        if mode not in ("active_high", "active_low"):
            return
        with self._lock:
            self.trigger_mode = mode
            if self.supported:
                self._apply_hardware_state(self._powered)

    def set_power(
        self,
        power_on: bool,
        on_before_off: Optional[Callable[[], Any]] = None,
        on_after_warmup: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        """切换探头 12V 继电器通断状态。"""
        with self._lock:
            target = bool(power_on)
            self._warmup_seq += 1
            my_seq = self._warmup_seq

            if not target:
                self._warming_up = False
                if on_before_off:
                    try:
                        on_before_off()
                    except Exception as exc:
                        logger.warning("断电前释放串口回调异常: %s", exc)
                ok = self._apply_hardware_state(False) if self.supported else True
                if ok:
                    self._powered = False
                return {
                    "success": ok,
                    "message": "探头已断电（串口已同步释放）" if ok else f"继电器断电失败: {self._last_error}",
                    "status": self.get_status(),
                }

            # 通电：先吸合继电器，再异步等待 5s 预热后自动重连探头
            ok = self._apply_hardware_state(True) if self.supported else True
            if not ok:
                return {
                    "success": False,
                    "message": f"继电器通电失败: {self._last_error}",
                    "status": self.get_status(),
                }

            self._powered = True
            self._warming_up = True

            def _warmup_worker() -> None:
                time.sleep(self.warmup_sec)
                with self._lock:
                    if self._warmup_seq != my_seq or not self._powered:
                        return
                    self._warming_up = False
                if on_after_warmup:
                    try:
                        on_after_warmup()
                    except Exception as exc:
                        logger.warning("探头上电预热后自动重连失败: %s", exc)

            threading.Thread(target=_warmup_worker, name="ProbePowerWarmup", daemon=True).start()
            return {
                "success": True,
                "message": f"探头已通电，正在预热 {self.warmup_sec:.0f} 秒后自动重连...",
                "status": self.get_status(),
            }

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "supported": self.supported,
                "pin": self.gpio_pin,
                "trigger_mode": self.trigger_mode,
                "powered": self._powered,
                "warming_up": self._warming_up,
                "warmup_sec": self.warmup_sec,
                "last_error": self._last_error,
            }
