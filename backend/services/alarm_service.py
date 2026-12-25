"""
六类智能报警管理服务模块 (backend/services/alarm_service.py)
严格遵循任务书第 三.7 节要求，完整实现以下 6 类报警并持久化至 SQLite：
  1. DO_LOW           - DO 低值报警
  2. DO_HIGH          - DO 高值报警
  3. WATER_TEMP_HIGH  - 水温高值报警
  4. WATER_TEMP_LOW   - 水温低值报警
  5. COMM_INTERRUPTED - 通信中断报警
  6. DATA_TIMEOUT     - 数据超时报警
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.database.db_manager import DatabaseManager
from config import AlarmThresholdsConfig

logger = logging.getLogger(__name__)


class AlarmService:
    """支持回差恢复与 SQLite 事件记录的工业报警服务。"""

    TYPE_DO_LOW = "DO_LOW"
    TYPE_DO_HIGH = "DO_HIGH"
    TYPE_WATER_TEMP_HIGH = "WATER_TEMP_HIGH"
    TYPE_WATER_TEMP_LOW = "WATER_TEMP_LOW"
    TYPE_COMM_INTERRUPTED = "COMM_INTERRUPTED"
    TYPE_DATA_TIMEOUT = "DATA_TIMEOUT"

    ALL_TYPES = (
        TYPE_DO_LOW,
        TYPE_DO_HIGH,
        TYPE_WATER_TEMP_HIGH,
        TYPE_WATER_TEMP_LOW,
        TYPE_COMM_INTERRUPTED,
        TYPE_DATA_TIMEOUT,
    )

    def __init__(self, thresholds: AlarmThresholdsConfig, db: DatabaseManager) -> None:
        self.thresholds = thresholds
        self.db = db
        self._lock = threading.RLock()
        self._active: Dict[str, Dict[str, Any]] = {}
        self._last_valid_data_mono: float = time.monotonic()
        self._restore_active_from_db()

    def _restore_active_from_db(self) -> None:
        try:
            rows = self.db.query_alarm_events(status="ACTIVE", limit=100)
            for row in rows:
                atype = row["alarm_type"]
                if atype in self.ALL_TYPES and atype not in self._active:
                    self._active[atype] = dict(row)
        except Exception as exc:
            logger.warning("恢复历史活跃报警状态异常: %s", exc)

    def update_thresholds(self, patch: Dict[str, Any]) -> AlarmThresholdsConfig:
        with self._lock:
            do_low = float(patch.get("do_low_mg_l", self.thresholds.do_low_mg_l))
            do_high = float(patch.get("do_high_mg_l", self.thresholds.do_high_mg_l))
            wt_low = float(patch.get("water_temp_low_c", self.thresholds.water_temp_low_c))
            wt_high = float(patch.get("water_temp_high_c", self.thresholds.water_temp_high_c))
            timeout_s = float(patch.get("data_timeout_sec", self.thresholds.data_timeout_sec))

            if do_low >= do_high:
                raise ValueError("DO 低值报警阈值必须小于 DO 高值报警阈值")
            if wt_low >= wt_high:
                raise ValueError("水温低值报警阈值必须小于水温高值报警阈值")
            if timeout_s < 1.0:
                raise ValueError("数据超时阈值不能小于 1 秒")

            self.thresholds.do_low_mg_l = do_low
            self.thresholds.do_high_mg_l = do_high
            self.thresholds.water_temp_low_c = wt_low
            self.thresholds.water_temp_high_c = wt_high
            self.thresholds.data_timeout_sec = timeout_s

            if "hysteresis_do_mg_l" in patch:
                self.thresholds.hysteresis_do_mg_l = max(0.0, float(patch["hysteresis_do_mg_l"]))
            if "hysteresis_temp_c" in patch:
                self.thresholds.hysteresis_temp_c = max(0.0, float(patch["hysteresis_temp_c"]))

            self.db.save_setting("alarm_thresholds", asdict(self.thresholds))
            logger.info("报警阈值已更新并持久化: %s", asdict(self.thresholds))
            return self.thresholds

    def mark_valid_data_received(self) -> None:
        with self._lock:
            self._last_valid_data_mono = time.monotonic()

    def get_active_alarms(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._active.values())

    def evaluate(
        self,
        timestamp: str,
        do_mg_l: Optional[float],
        water_temp_c: Optional[float],
        comm_ok: bool,
        data_source: str,
        has_fresh_measurement: bool,
    ) -> List[Dict[str, Any]]:
        """对当前周期测量值与通信/超时状态进行完整报警判定。"""
        triggered_or_resolved: List[Dict[str, Any]] = []

        with self._lock:
            thr = self.thresholds
            now_mono = time.monotonic()

            if has_fresh_measurement:
                self._last_valid_data_mono = now_mono

            # 1. 通信中断报警 (COMM_INTERRUPTED)
            if not comm_ok:
                ev = self._trigger(
                    alarm_type=self.TYPE_COMM_INTERRUPTED,
                    severity="CRITICAL",
                    measured_value=None,
                    threshold_value=None,
                    data_source=data_source,
                    timestamp=timestamp,
                    message="设备通信中断：无法建立连接或读取响应失败",
                )
                if ev:
                    triggered_or_resolved.append(ev)
            else:
                ev = self._resolve(self.TYPE_COMM_INTERRUPTED, timestamp, "设备通信已恢复正常")
                if ev:
                    triggered_or_resolved.append(ev)

            # 2. 数据超时报警 (DATA_TIMEOUT)
            elapsed_since_valid = now_mono - self._last_valid_data_mono
            if elapsed_since_valid > thr.data_timeout_sec:
                ev = self._trigger(
                    alarm_type=self.TYPE_DATA_TIMEOUT,
                    severity="WARNING",
                    measured_value=round(elapsed_since_valid, 1),
                    threshold_value=thr.data_timeout_sec,
                    data_source=data_source,
                    timestamp=timestamp,
                    message=f"数据更新超时：已超过 {elapsed_since_valid:.1f}s 未收到有效测量数据 (阈值 {thr.data_timeout_sec:.1f}s)",
                )
                if ev:
                    triggered_or_resolved.append(ev)
            elif has_fresh_measurement:
                ev = self._resolve(self.TYPE_DATA_TIMEOUT, timestamp, "有效测量数据已恢复更新")
                if ev:
                    triggered_or_resolved.append(ev)

            # 3. DO 低值与高值报警 (DO_LOW / DO_HIGH)
            if do_mg_l is not None:
                if do_mg_l < thr.do_low_mg_l:
                    ev = self._trigger(
                        alarm_type=self.TYPE_DO_LOW,
                        severity="CRITICAL",
                        measured_value=round(do_mg_l, 3),
                        threshold_value=thr.do_low_mg_l,
                        data_source=data_source,
                        timestamp=timestamp,
                        message=f"溶解氧过低：{do_mg_l:.2f} mg/L < 低限阈值 {thr.do_low_mg_l:.2f} mg/L",
                    )
                    if ev:
                        triggered_or_resolved.append(ev)
                elif do_mg_l >= thr.do_low_mg_l + thr.hysteresis_do_mg_l:
                    ev = self._resolve(
                        self.TYPE_DO_LOW, timestamp, f"DO 回升至 {do_mg_l:.2f} mg/L"
                    )
                    if ev:
                        triggered_or_resolved.append(ev)

                if do_mg_l > thr.do_high_mg_l:
                    ev = self._trigger(
                        alarm_type=self.TYPE_DO_HIGH,
                        severity="WARNING",
                        measured_value=round(do_mg_l, 3),
                        threshold_value=thr.do_high_mg_l,
                        data_source=data_source,
                        timestamp=timestamp,
                        message=f"溶解氧过高：{do_mg_l:.2f} mg/L > 高限阈值 {thr.do_high_mg_l:.2f} mg/L",
                    )
                    if ev:
                        triggered_or_resolved.append(ev)
                elif do_mg_l <= thr.do_high_mg_l - thr.hysteresis_do_mg_l:
                    ev = self._resolve(
                        self.TYPE_DO_HIGH, timestamp, f"DO 回落至 {do_mg_l:.2f} mg/L"
                    )
                    if ev:
                        triggered_or_resolved.append(ev)

            # 4. 水体温度高值与低值报警 (WATER_TEMP_HIGH / WATER_TEMP_LOW)
            if water_temp_c is not None:
                if water_temp_c > thr.water_temp_high_c:
                    ev = self._trigger(
                        alarm_type=self.TYPE_WATER_TEMP_HIGH,
                        severity="WARNING",
                        measured_value=round(water_temp_c, 2),
                        threshold_value=thr.water_temp_high_c,
                        data_source=data_source,
                        timestamp=timestamp,
                        message=f"水体温度过高：{water_temp_c:.2f} ℃ > 高限阈值 {thr.water_temp_high_c:.2f} ℃",
                    )
                    if ev:
                        triggered_or_resolved.append(ev)
                elif water_temp_c <= thr.water_temp_high_c - thr.hysteresis_temp_c:
                    ev = self._resolve(
                        self.TYPE_WATER_TEMP_HIGH, timestamp, f"水温回落至 {water_temp_c:.2f} ℃"
                    )
                    if ev:
                        triggered_or_resolved.append(ev)

                if water_temp_c < thr.water_temp_low_c:
                    ev = self._trigger(
                        alarm_type=self.TYPE_WATER_TEMP_LOW,
                        severity="WARNING",
                        measured_value=round(water_temp_c, 2),
                        threshold_value=thr.water_temp_low_c,
                        data_source=data_source,
                        timestamp=timestamp,
                        message=f"水体温度过低：{water_temp_c:.2f} ℃ < 低限阈值 {thr.water_temp_low_c:.2f} ℃",
                    )
                    if ev:
                        triggered_or_resolved.append(ev)
                elif water_temp_c >= thr.water_temp_low_c + thr.hysteresis_temp_c:
                    ev = self._resolve(
                        self.TYPE_WATER_TEMP_LOW, timestamp, f"水温回升至 {water_temp_c:.2f} ℃"
                    )
                    if ev:
                        triggered_or_resolved.append(ev)

        return triggered_or_resolved

    def _trigger(
        self,
        alarm_type: str,
        severity: str,
        measured_value: Optional[float],
        threshold_value: Optional[float],
        data_source: str,
        timestamp: str,
        message: str,
    ) -> Optional[Dict[str, Any]]:
        if alarm_type in self._active:
            return None

        event = {
            "timestamp": timestamp,
            "resolved_at": None,
            "alarm_type": alarm_type,
            "severity": severity,
            "status": "ACTIVE",
            "measured_value": measured_value,
            "threshold_value": threshold_value,
            "data_source": data_source,
            "message": message,
        }
        row_id = self.db.insert_alarm_event(event)
        event["id"] = row_id
        self._active[alarm_type] = event
        logger.warning("[ALARM TRIGGERED] [%s] (%s) %s", alarm_type, data_source, message)
        return event

    def _resolve(self, alarm_type: str, resolved_at: str, note: str) -> Optional[Dict[str, Any]]:
        if alarm_type not in self._active:
            return None
        prev = self._active.pop(alarm_type)
        self.db.resolve_alarm_event(alarm_type=alarm_type, resolved_at=resolved_at, note=note)
        resolved_event = {
            **prev,
            "status": "RESOLVED",
            "resolved_at": resolved_at,
            "resolution_note": note,
        }
        logger.info("[ALARM RESOLVED] [%s] %s", alarm_type, note)
        return resolved_event
