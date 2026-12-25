"""
真实传感器后台实时数据采集协调器 (backend/acquisition/collector.py)
仅采集、转换、存储与展示真实 PreSens OXYBase WR-RS485M 探头数据，绝不生成任何模拟数据。
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from backend.communication.comm_manager import CommunicationManager, RawDeviceSample
from backend.communication.presens_modbus import PreSensModbusDeviceDriver
from backend.database.db_manager import DatabaseManager
from backend.services.alarm_service import AlarmService
from backend.services.do_converter import UNAVAILABLE_TEXT, convert_do_all_units
from backend.services.temperature_service import TemperatureManager
from config import AppConfig

logger = logging.getLogger(__name__)


class AcquisitionService:
    """Oxygen Monitor V1.0 纯真实传感器采集与状态协调服务。"""

    def __init__(
        self,
        app_config: AppConfig,
        db: DatabaseManager,
        comm_manager: CommunicationManager,
        alarm_service: AlarmService,
        temp_manager: TemperatureManager,
        virtual_exchange: Optional[Callable[[bytes], bytes]] = None,
    ) -> None:
        self.config = app_config
        self.db = db
        self.comm = comm_manager
        self.alarms = alarm_service
        self.temps = temp_manager

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._manual_disconnected: bool = False

        self.driver = PreSensModbusDeviceDriver(
            comm_manager=self.comm,
            protocol_cfg=self.config.protocol,
            virtual_exchange=virtual_exchange,
        )
        self._latest_snapshot: Optional[Dict[str, Any]] = None

    def connect_device(self) -> Dict[str, Any]:
        """主动连接探头并立即采集一次最新数据。"""
        with self._lock:
            self._manual_disconnected = False
            ok = self.driver.connect()
            if ok:
                snap = self.collect_once()
                return {
                    "success": True,
                    "connected": True,
                    "message": f"已成功连接探头 ({self.driver.firmware_version} / {self.driver.serial_number})",
                    "snapshot": snap,
                }
            snap = self._build_disconnected_snapshot("连接探头失败，请检查串口号、供电及是否被其他软件占用")
            self._latest_snapshot = snap
            return {
                "success": False,
                "connected": False,
                "message": snap["status_note"],
                "snapshot": snap,
            }

    def disconnect_device(self) -> Dict[str, Any]:
        """主动断开探头串口连接，并暂停后台自动重连直到用户再次手动连接。"""
        with self._lock:
            self._manual_disconnected = True
            self.driver.disconnect()
            self.driver.last_diagnostics.clear()
            self.comm.append_log("INFO", "用户手动断开探头串口连接（已停止后台采集，串口已释放）")
            snap = self._build_disconnected_snapshot("已手动断开串口连接")
            self._latest_snapshot = snap
            return {"success": True, "connected": False, "message": "已断开探头连接（串口已释放）"}

    def _build_disconnected_snapshot(self, note: str) -> Dict[str, Any]:
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        empty_do = convert_do_all_units(None).to_display_dict()
        empty_temps = self.temps.evaluate_dual_temperatures(None, None, data_source="REAL_DEVICE")
        return {
            "record_id": None,
            "server_time": now_iso,
            "data_updated_at": UNAVAILABLE_TEXT,
            "run_mode": "real_device",
            "data_source": "REAL_DEVICE",
            "is_simulated": False,
            "serial_port": self.config.serial.port or "未选择",
            "device_connected": False,
            "comm_status": "未连接",
            "comm_ok": False,
            "device_status": "DISCONNECTED",
            "status_note": note,
            "data_quality": "UNAVAILABLE",
            "do_units": empty_do,
            "temperatures": {
                "water": empty_temps["water"].to_dict(),
                "device": empty_temps["device"].to_dict(),
            },
            "environment": {
                "ambient_pressure_hpa": None,
                "ambient_pressure_display": UNAVAILABLE_TEXT,
                "salinity_psu": None,
                "salinity_display": UNAVAILABLE_TEXT,
            },
            "probe_diagnostics": dict(self.driver.last_diagnostics),
            "active_alarms": self.alarms.get_active_alarms(),
        }

    def collect_once(self) -> Dict[str, Any]:
        """执行单周期真实探头采集 -> 温度校验 -> DO 五单位换算 -> SQLite 存储 -> 6 类报警评估。"""
        with self._lock:
            if self._manual_disconnected:
                snap = self._build_disconnected_snapshot("已手动断开串口连接，请点击【保存并连接探头】重新连接")
                self._latest_snapshot = snap
                return snap
            if not self.config.serial.port:
                snap = self._build_disconnected_snapshot("尚未选择串口，请进入【设备通信】页面搜索并连接探头")
                self._latest_snapshot = snap
                return snap

            raw = self.driver.read_sample()
            return self._process_and_store(raw)

    def _process_and_store(self, raw: RawDeviceSample) -> Dict[str, Any]:
        dual_temps = self.temps.evaluate_dual_temperatures(
            water_temp_c=raw.water_temp_c,
            device_temp_c=raw.device_temp_c,
            data_source="REAL_DEVICE",
        )
        valid_water_c = dual_temps["water"].temp_c if dual_temps["water"].valid else None
        valid_device_c = dual_temps["device"].temp_c if dual_temps["device"].valid else None

        do_units = convert_do_all_units(
            do_mg_l=raw.do_mg_l,
            water_temp_c=valid_water_c,
            ambient_pressure_hpa=raw.ambient_pressure_hpa,
            salinity_psu=raw.salinity_psu,
            min_valid_mg_l=self.config.bounds.do_min_mg_l,
            max_valid_mg_l=self.config.bounds.do_max_mg_l,
        )

        has_valid_do = do_units.mg_l is not None
        if not raw.comm_ok:
            quality = "COMM_ERROR"
        elif not has_valid_do:
            quality = "UNAVAILABLE"
        else:
            quality = "GOOD" if (valid_water_c is not None) else "PARTIAL"

        # 仅将真实探头采集到的有效记录写入 SQLite measurement_data
        record_id: Optional[int] = None
        if has_valid_do:
            db_record = {
                "timestamp": raw.timestamp,
                "do_mg_l": do_units.mg_l,
                "water_temp_c": valid_water_c,
                "device_temp_c": valid_device_c,
                "ambient_pressure_hpa": raw.ambient_pressure_hpa,
                "salinity_psu": raw.salinity_psu,
                "do_sat_percent": do_units.sat_percent,
                "device_status": raw.device_status,
                "data_source": "REAL_DEVICE",
                "data_quality": quality,
            }
            try:
                record_id = self.db.insert_measurement(db_record)
            except Exception as exc:
                logger.error("真实数据写入 SQLite 异常: %s", exc)

        self.alarms.evaluate(
            timestamp=raw.timestamp,
            do_mg_l=do_units.mg_l,
            water_temp_c=valid_water_c,
            comm_ok=raw.comm_ok,
            data_source="REAL_DEVICE",
            has_fresh_measurement=has_valid_do,
        )

        snapshot = {
            "record_id": record_id,
            "server_time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "data_updated_at": raw.timestamp if has_valid_do else UNAVAILABLE_TEXT,
            "run_mode": "real_device",
            "data_source": "REAL_DEVICE",
            "is_simulated": False,
            "serial_port": self.config.serial.port or "未选择",
            "device_connected": raw.device_connected,
            "comm_status": "通信正常" if raw.comm_ok else "通信中断",
            "comm_ok": raw.comm_ok,
            "device_status": raw.device_status,
            "status_note": raw.error_message,
            "data_quality": quality,
            "do_units": do_units.to_display_dict(),
            "temperatures": {
                "water": dual_temps["water"].to_dict(),
                "device": dual_temps["device"].to_dict(),
            },
            "environment": {
                "ambient_pressure_hpa": raw.ambient_pressure_hpa,
                "ambient_pressure_display": f"{raw.ambient_pressure_hpa:.2f} hPa"
                if raw.ambient_pressure_hpa is not None
                else UNAVAILABLE_TEXT,
                "salinity_psu": raw.salinity_psu,
                "salinity_display": f"{raw.salinity_psu:.2f} PSU"
                if raw.salinity_psu is not None
                else UNAVAILABLE_TEXT,
            },
            "probe_diagnostics": dict(self.driver.last_diagnostics),
            "active_alarms": self.alarms.get_active_alarms(),
        }
        self._latest_snapshot = snapshot
        return snapshot

    def get_latest_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            if self._latest_snapshot is None:
                self._latest_snapshot = self._build_disconnected_snapshot(
                    "尚未选择串口，请进入【设备通信】页面搜索并连接探头"
                    if not self.config.serial.port
                    else "正在连接探头..."
                )
            snap = dict(self._latest_snapshot)
            snap["server_time"] = datetime.now().astimezone().isoformat(timespec="seconds")
            snap["active_alarms"] = self.alarms.get_active_alarms()
            return snap

    def run_readonly_test(self, override_params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """在持锁状态下安全执行只读握手测试；若后台采集已占用串口，先临时释放句柄测试完毕后自动恢复。"""
        with self._lock:
            was_connected = self.driver.is_connected()
            if was_connected:
                self.comm.append_log("INFO", "检测到后台采集已打开串口，临时释放端口执行只读握手测试...")
                self.driver.disconnect()
            try:
                return self.comm.test_connection(override_params=override_params)
            finally:
                if was_connected and self.config.serial.port:
                    self.driver.connect()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, name="RealOxygenCollector", daemon=True
        )
        self._thread.start()
        logger.info("真实传感器后台采集线程已启动")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=4.0)
        self.driver.disconnect()
        logger.info("真实传感器后台采集线程已停止")

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            t0 = time.monotonic()
            try:
                if self.config.serial.port:
                    self.collect_once()
            except Exception as exc:
                logger.exception("后台真实采集循环异常: %s", exc)
            interval = max(1.0, float(self.config.acquisition.sample_interval_sec))
            elapsed = time.monotonic() - t0
            self._stop_event.wait(max(0.2, interval - elapsed))
