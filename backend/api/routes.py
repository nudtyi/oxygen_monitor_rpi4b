"""
Flask REST API 路由实现模块 (backend/api/routes.py)
纯真实传感器模式：仅提供真实探头实时数据、历史查询/导出、报警与串口连接管理接口。
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
import logging
from typing import Any, Dict

from flask import Blueprint, Response, current_app, jsonify, render_template, request

from backend.services.do_converter import convert_do_all_units

logger = logging.getLogger(__name__)


def create_api_blueprint() -> Blueprint:
    bp = Blueprint("oxygen_api", __name__)

    @bp.route("/", methods=["GET"])
    def index_page() -> str:
        cfg = current_app.config["APP_CONFIG"]
        return render_template(
            "index.html",
            app_name=cfg.app_name,
            device_model=cfg.device_model,
        )

    # ------------------------------------------------------------------
    # 1. 实时监测与实时趋势曲线 API（仅真实传感器数据）
    # ------------------------------------------------------------------
    @bp.route("/api/realtime", methods=["GET"])
    def api_realtime() -> Response:
        collector = current_app.config["COLLECTOR"]
        return jsonify(collector.get_latest_snapshot())

    @bp.route("/api/trend", methods=["GET"])
    def api_trend() -> Response:
        db = current_app.config["DB"]
        cfg = current_app.config["APP_CONFIG"]
        window_sec = max(10, min(86400, int(request.args.get("window_sec", 300))))
        after_ts = (request.args.get("after_ts") or "").strip()

        cutoff_dt = datetime.now().astimezone() - timedelta(seconds=window_sec)
        cutoff_iso = cutoff_dt.isoformat(timespec="seconds")
        normalized_after = ""
        if after_ts:
            try:
                parsed = datetime.fromisoformat(after_ts.replace("Z", "+00:00"))
                if parsed.tzinfo is not None:
                    parsed = parsed.astimezone()
                normalized_after = parsed.isoformat(timespec="seconds")
            except ValueError:
                normalized_after = after_ts
        effective_start = max(cutoff_iso, normalized_after) if normalized_after else cutoff_iso

        rows = db.query_measurements(
            start_time=effective_start,
            data_source="REAL_DEVICE",
            limit=1800,
            order_desc=False,
        )
        return jsonify(
            {
                "window_sec": window_sec,
                "run_mode": "real_device",
                "data_source": "REAL_DEVICE",
                "thresholds": asdict(cfg.alarms),
                "count": len(rows),
                "points": rows,
            }
        )

    # ------------------------------------------------------------------
    # 2. 历史数据查询与 CSV 导出 API（仅真实传感器数据）
    # ------------------------------------------------------------------
    @bp.route("/api/history", methods=["GET"])
    def api_history() -> Response:
        db = current_app.config["DB"]
        start_time = (request.args.get("start_time") or "").strip() or None
        end_time = (request.args.get("end_time") or "").strip() or None
        limit = max(1, min(10000, int(request.args.get("limit", 1000))))

        records = db.query_measurements(
            start_time=start_time,
            end_time=end_time,
            data_source="REAL_DEVICE",
            limit=limit,
            order_desc=False,
        )

        enriched = []
        for r in records:
            units = convert_do_all_units(
                do_mg_l=r.get("do_mg_l"),
                water_temp_c=r.get("water_temp_c"),
                ambient_pressure_hpa=r.get("ambient_pressure_hpa"),
                salinity_psu=r.get("salinity_psu"),
            )
            item = dict(r)
            item["do_ug_l"] = units.ug_l
            item["do_vol_percent"] = units.vol_percent
            item["do_ppm"] = units.ppm
            item["do_mmol_l"] = units.mmol_l
            enriched.append(item)

        stats = db.compute_summary_statistics(records)
        return jsonify(
            {
                "start_time": start_time,
                "end_time": end_time,
                "data_source": "REAL_DEVICE",
                "statistics": stats,
                "records": enriched,
            }
        )

    @bp.route("/api/history/export", methods=["GET"])
    def api_history_export() -> Response:
        db = current_app.config["DB"]
        start_time = (request.args.get("start_time") or "").strip() or None
        end_time = (request.args.get("end_time") or "").strip() or None

        csv_body = db.export_measurements_csv(
            start_time=start_time,
            end_time=end_time,
            data_source="REAL_DEVICE",
        )
        filename = f"oxygen_monitor_real_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        encoded = ("\ufeff" + csv_body).encode("utf-8")
        return Response(
            encoded,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ------------------------------------------------------------------
    # 3. 报警记录与阈值设置 API
    # ------------------------------------------------------------------
    @bp.route("/api/alarms", methods=["GET"])
    def api_alarms() -> Response:
        db = current_app.config["DB"]
        alarm_svc = current_app.config["ALARMS"]
        status = (request.args.get("status") or "").strip() or None
        alarm_type = (request.args.get("alarm_type") or "").strip() or None
        limit = max(1, min(2000, int(request.args.get("limit", 200))))

        events = db.query_alarm_events(status=status, alarm_type=alarm_type, limit=limit)
        return jsonify(
            {
                "active_alarms": alarm_svc.get_active_alarms(),
                "events": events,
            }
        )

    @bp.route("/api/settings", methods=["GET"])
    def api_get_settings() -> Response:
        cfg = current_app.config["APP_CONFIG"]
        return jsonify(cfg.to_dict())

    @bp.route("/api/settings", methods=["POST"])
    def api_update_settings() -> tuple[Response, int] | Response:
        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        cfg = current_app.config["APP_CONFIG"]
        alarm_svc = current_app.config["ALARMS"]
        db = current_app.config["DB"]

        try:
            if "alarms" in payload and isinstance(payload["alarms"], dict):
                alarm_svc.update_thresholds(payload["alarms"])

            if "acquisition" in payload and isinstance(payload["acquisition"], dict):
                acq_patch = payload["acquisition"]
                if "sample_interval_sec" in acq_patch:
                    cfg.acquisition.sample_interval_sec = max(
                        1.0, min(300.0, float(acq_patch["sample_interval_sec"]))
                    )
                db.save_setting("acquisition_config", asdict(cfg.acquisition))

            return jsonify({"success": True, "message": "报警阈值与采集周期已保存并生效", "settings": cfg.to_dict()})
        except ValueError as exc:
            return jsonify({"success": False, "message": str(exc)}), 400
        except Exception as exc:
            logger.exception("保存系统设置异常: %s", exc)
            return jsonify({"success": False, "message": f"保存失败: {exc}"}), 500

    # ------------------------------------------------------------------
    # 4. 设备通信管理 API（串口扫描、参数配置、只读连接测试、连接/断开探头、日志）
    # ------------------------------------------------------------------
    @bp.route("/api/comm/ports", methods=["GET"])
    def api_comm_ports() -> Response:
        comm = current_app.config["COMM"]
        ports = comm.scan_serial_ports()
        return jsonify({"count": len(ports), "ports": ports})

    @bp.route("/api/comm/config", methods=["GET"])
    def api_get_comm_config() -> Response:
        comm = current_app.config["COMM"]
        collector = current_app.config["COLLECTOR"]
        return jsonify(
            {
                "run_mode": "real_device",
                "connected": collector.driver.is_connected(),
                "serial": asdict(comm.serial_config),
            }
        )

    @bp.route("/api/comm/config", methods=["POST"])
    def api_update_comm_config() -> tuple[Response, int] | Response:
        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        comm = current_app.config["COMM"]
        db = current_app.config["DB"]
        collector = current_app.config["COLLECTOR"]

        try:
            updated = comm.update_serial_config(payload)
            db.save_setting(
                "serial_config",
                {
                    "port": updated.port,
                    "baudrate": updated.baudrate,
                    "bytesize": updated.bytesize,
                    "parity": updated.parity,
                    "stopbits": updated.stopbits,
                    "slave_id": updated.slave_id,
                    "timeout_sec": updated.timeout_sec,
                },
            )
            if payload.get("connect_now", True) and updated.port:
                res = collector.connect_device()
                res["serial"] = asdict(updated)
                res["logs"] = comm.get_logs(limit=100)
                return jsonify(res)

            return jsonify({"success": True, "message": "通信参数已保存", "serial": asdict(updated)})
        except Exception as exc:
            logger.exception("更新通信参数失败: %s", exc)
            return jsonify({"success": False, "message": str(exc)}), 400

    @bp.route("/api/comm/disconnect", methods=["POST"])
    def api_comm_disconnect() -> Response:
        collector = current_app.config["COLLECTOR"]
        comm = current_app.config["COMM"]
        res = collector.disconnect_device()
        res["logs"] = comm.get_logs(limit=100)
        return jsonify(res)

    @bp.route("/api/comm/test", methods=["POST"])
    def api_comm_test() -> Response:
        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        comm = current_app.config["COMM"]
        collector = current_app.config["COLLECTOR"]
        result = collector.run_readonly_test(override_params=payload)
        result["logs"] = comm.get_logs(limit=100)
        return jsonify(result)

    @bp.route("/api/comm/logs", methods=["GET"])
    def api_comm_logs() -> Response:
        comm = current_app.config["COMM"]
        limit = max(1, min(500, int(request.args.get("limit", 150))))
        return jsonify({"logs": comm.get_logs(limit=limit)})

    @bp.route("/api/comm/logs/clear", methods=["POST"])
    def api_comm_logs_clear() -> Response:
        comm = current_app.config["COMM"]
        comm.clear_logs()
        return jsonify({"success": True, "logs": comm.get_logs(limit=50)})

    @bp.route("/api/relay/status", methods=["GET"])
    def api_relay_status() -> Response:
        relay = current_app.config.get("RELAY")
        if relay is None:
            return jsonify({"supported": False, "powered": True, "warming_up": False})
        return jsonify(relay.get_status())

    @bp.route("/api/relay/power", methods=["POST"])
    def api_relay_power() -> Response:
        relay = current_app.config.get("RELAY")
        collector = current_app.config["COLLECTOR"]
        db = current_app.config["DB"]
        if relay is None:
            return jsonify({"success": False, "message": "当前平台不支持 GPIO 继电器控制"})

        payload: Dict[str, Any] = request.get_json(silent=True) or {}
        if "trigger_mode" in payload and payload["trigger_mode"] in ("active_high", "active_low"):
            relay.set_trigger_mode(str(payload["trigger_mode"]))
            db.save_setting("relay_config", {"pin": relay.gpio_pin, "trigger_mode": relay.trigger_mode})

        if "on" not in payload:
            return jsonify({"success": True, "message": "继电器触发模式已更新", "status": relay.get_status()})

        res = relay.set_power(
            power_on=bool(payload["on"]),
            on_before_off=collector.disconnect_device,
            on_after_warmup=collector.connect_device,
        )
        return jsonify(res)

    @bp.route("/api/system/exit", methods=["POST"])
    def api_system_exit() -> Response:
        """安全停止后台采集线程、释放串口并退出上位机（Linux 同步关闭本地全屏窗口）。"""
        import os
        import subprocess
        import sys
        import threading
        import time

        collector = current_app.config["COLLECTOR"]

        def _delayed_shutdown() -> None:
            time.sleep(0.35)
            try:
                collector.stop()
            except Exception:
                pass
            if sys.platform.startswith("linux"):
                try:
                    subprocess.run(["pkill", "-f", "127.0.0.1:5050"], check=False)
                except Exception:
                    pass
            os._exit(0)

        threading.Thread(target=_delayed_shutdown, name="GracefulShutdown", daemon=True).start()
        return jsonify({"success": True, "message": "上位机正在安全退出，串口已释放"})

    return bp
