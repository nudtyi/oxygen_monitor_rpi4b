"""
纯真实传感器模式 Flask 后端、SQLite 数据库、6类报警与通信管理集成测试 (tests/test_app_and_services.py)
"""

from __future__ import annotations

import csv
import io
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from backend.database.db_manager import DatabaseManager
from backend.services.alarm_service import AlarmService
from config import AlarmThresholdsConfig, AppConfig, PreSensProtocolConfig
from tests.test_presens_modbus import VirtualOXYBaseProbe


def test_alarm_service_all_six_alarm_types_and_sqlite_persistence(tmp_path: Path) -> None:
    """验证 DO 低/高、水温高/低、通信中断、数据超时全部 6 类报警触发、回差恢复及写入 SQLite。"""
    db = DatabaseManager(tmp_path / "alarms_test.db")
    thr = AlarmThresholdsConfig(
        do_low_mg_l=5.0,
        do_high_mg_l=12.0,
        water_temp_low_c=15.0,
        water_temp_high_c=30.0,
        data_timeout_sec=1.0,
        hysteresis_do_mg_l=0.2,
        hysteresis_temp_c=0.5,
    )
    svc = AlarmService(thr, db)

    evs = svc.evaluate("2026-12-23T10:00:00+08:00", do_mg_l=4.1, water_temp_c=12.5, comm_ok=True, data_source="REAL_DEVICE", has_fresh_measurement=True)
    assert {"DO_LOW", "WATER_TEMP_LOW"} == {e["alarm_type"] for e in evs}

    evs_rec = svc.evaluate("2026-12-23T10:00:05+08:00", do_mg_l=7.5, water_temp_c=23.0, comm_ok=True, data_source="REAL_DEVICE", has_fresh_measurement=True)
    assert len(evs_rec) == 2 and all(e["status"] == "RESOLVED" for e in evs_rec)

    evs_hi = svc.evaluate("2026-12-23T10:00:10+08:00", do_mg_l=14.2, water_temp_c=33.8, comm_ok=True, data_source="REAL_DEVICE", has_fresh_measurement=True)
    assert {"DO_HIGH", "WATER_TEMP_HIGH"} == {e["alarm_type"] for e in evs_hi}

    time.sleep(1.15)
    evs_comm = svc.evaluate("2026-12-23T10:00:15+08:00", do_mg_l=None, water_temp_c=None, comm_ok=False, data_source="REAL_DEVICE", has_fresh_measurement=False)
    assert "COMM_INTERRUPTED" in {e["alarm_type"] for e in evs_comm}
    assert "DATA_TIMEOUT" in {e["alarm_type"] for e in evs_comm}

    stored = db.query_alarm_events(limit=50)
    assert {r["alarm_type"] for r in stored} == set(AlarmService.ALL_TYPES)


def test_real_sensor_only_flask_api_end_to_end(tmp_path: Path) -> None:
    """验证纯真实传感器模式：未选串口时绝不虚构数据；连接真实探头后完整输出五单位、实测水温、历史与 CSV。"""
    probe = VirtualOXYBaseProbe(slave_id=1)
    probe.set_live_values(do_val=8.18, water_temp_c=24.5, pressure_hpa=1010.0)

    cfg = AppConfig()
    cfg.protocol = PreSensProtocolConfig(post_write_delay_ms=1, target_interval_sec=3)
    assert cfg.run_mode == "real_device"
    assert cfg.serial.port == ""

    app = create_app(
        app_config=cfg,
        db_path=tmp_path / "real_only.db",
        start_collector=False,
        virtual_exchange=probe.exchange,
    )
    client = app.test_client()

    # 1. 未选择串口前：首页正常打开，所有测量值严格显示“不可用”，绝不产生模拟数据
    assert client.get("/").status_code == 200
    rt0 = client.get("/api/realtime").get_json()
    assert rt0["is_simulated"] is False
    assert rt0["device_connected"] is False
    assert rt0["do_units"]["display"]["mg_l"] == "不可用"
    assert rt0["temperatures"]["water"]["display_c"] == "不可用"
    assert client.get("/api/history").get_json()["statistics"]["count"] == 0

    # 2. 通过 /api/comm/config 配置串口并连接真实探头
    conn_resp = client.post(
        "/api/comm/config",
        json={
            "port": "VIRTUAL_RS485",
            "baudrate": 19200,
            "bytesize": 8,
            "parity": "N",
            "stopbits": 2,
            "slave_id": 1,
            "connect_now": True,
        },
    ).get_json()
    assert conn_resp["success"] is True
    assert conn_resp["connected"] is True

    # 3. 实时监测接口返回真实探头的五种 DO 单位、真实水体温度，而无寄存器的设备温度严格为“不可用”
    rt1 = client.get("/api/realtime").get_json()
    assert rt1["data_source"] == "REAL_DEVICE"
    assert rt1["device_connected"] is True
    assert rt1["do_units"]["display"]["mg_l"] == "8.18"
    assert rt1["do_units"]["display"]["sat_percent"] != "不可用"
    assert rt1["temperatures"]["water"]["display_c"] == "24.50"
    assert rt1["temperatures"]["device"]["display_c"] == "不可用"
    assert rt1["probe_diagnostics"]["serial_number"] == "SAFT0001002503"

    # 4. 历史记录与 CSV 导出均只含真实设备记录
    hist = client.get("/api/history").get_json()
    assert hist["statistics"]["count"] == 1
    csv_resp = client.get("/api/history/export")
    assert csv_resp.status_code == 200
    rows = list(csv.DictReader(io.StringIO(csv_resp.get_data(as_text=True).lstrip("\ufeff"))))
    assert len(rows) == 1 and rows[0]["data_source"] == "REAL_DEVICE"
