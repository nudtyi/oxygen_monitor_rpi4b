"""
Oxygen Monitor V1.0 - Windows 溶解氧监测上位机主程序入口 (app.py)
纯真实传感器模式：直接通过 RS485 / Modbus RTU 接收并显示 PreSens OXYBase WR-RS485M 真实数据。
"""

from __future__ import annotations

import argparse
import atexit
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import threading
from typing import Callable, Optional
import webbrowser

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from flask import Flask

from backend.acquisition.collector import AcquisitionService
from backend.api.routes import create_api_blueprint
from backend.communication.comm_manager import CommunicationManager
from backend.database.db_manager import DatabaseManager
from backend.hardware.relay_controller import RelayPowerController
from backend.services.alarm_service import AlarmService
from backend.services.temperature_service import TemperatureManager
from config import (
    DATABASE_PATH,
    FRONTEND_STATIC_DIR,
    FRONTEND_TEMPLATES_DIR,
    LOG_FILE_PATH,
    LOGS_DIR,
    AppConfig,
)


def configure_logging() -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if root.handlers:
        return

    file_handler = RotatingFileHandler(
        str(LOG_FILE_PATH),
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)


def create_app(
    app_config: Optional[AppConfig] = None,
    db_path: Optional[Path] = None,
    start_collector: bool = True,
    virtual_exchange: Optional[Callable[[bytes], bytes]] = None,
) -> Flask:
    """Flask 应用工厂函数（纯真实传感器模式，不生成任何模拟数据）。"""
    configure_logging()
    cfg = app_config or AppConfig()
    db = DatabaseManager(db_path or DATABASE_PATH)

    # 恢复持久化的报警阈值、串口与采集配置
    saved_alarms = db.load_setting("alarm_thresholds")
    if isinstance(saved_alarms, dict):
        for k, v in saved_alarms.items():
            if hasattr(cfg.alarms, k) and v is not None:
                setattr(cfg.alarms, k, v)

    saved_serial = db.load_setting("serial_config")
    if isinstance(saved_serial, dict):
        for k, v in saved_serial.items():
            if hasattr(cfg.serial, k) and v not in (None, ""):
                setattr(cfg.serial, k, v)

    saved_acq = db.load_setting("acquisition_config")
    if isinstance(saved_acq, dict):
        for k, v in saved_acq.items():
            if hasattr(cfg.acquisition, k) and v is not None:
                setattr(cfg.acquisition, k, v)

    comm_manager = CommunicationManager(cfg.serial)
    alarm_service = AlarmService(cfg.alarms, db)
    temp_manager = TemperatureManager(cfg.bounds)
    collector = AcquisitionService(
        app_config=cfg,
        db=db,
        comm_manager=comm_manager,
        alarm_service=alarm_service,
        temp_manager=temp_manager,
        virtual_exchange=virtual_exchange,
    )

    if start_collector:
        collector.start()
        atexit.register(collector.stop)

    flask_app = Flask(
        __name__,
        template_folder=str(FRONTEND_TEMPLATES_DIR),
        static_folder=str(FRONTEND_STATIC_DIR),
        static_url_path="/static",
    )
    flask_app.json.ensure_ascii = False
    flask_app.config["TEMPLATES_AUTO_RELOAD"] = True
    flask_app.config["APP_CONFIG"] = cfg
    flask_app.config["DB"] = db
    flask_app.config["COMM"] = comm_manager
    flask_app.config["ALARMS"] = alarm_service
    flask_app.config["TEMPS"] = temp_manager
    saved_relay = db.load_setting("relay_config") or {}
    relay = RelayPowerController(
        gpio_pin=int(saved_relay.get("pin", 17)),
        trigger_mode=str(saved_relay.get("trigger_mode", "active_high")),
        warmup_sec=5.0,
        default_on=True,
    )
    flask_app.config["COLLECTOR"] = collector
    flask_app.config["RELAY"] = relay

    flask_app.register_blueprint(create_api_blueprint())
    return flask_app


def _get_lan_ip() -> str:
    """尝试获取树莓派当前局域网 IP 地址，便于手机/电脑浏览器远程访问。"""
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return str(s.getsockname()[0])
    except Exception:
        return "127.0.0.1"


def _open_maximized_app_window(url: str, kiosk: bool = False) -> None:
    """在 Raspberry Pi OS 64-bit 上优先以 Chromium 独立应用/Kiosk 全屏启动；无桌面环境则跳过。"""
    import os
    import shutil
    import subprocess
    import sys

    if sys.platform.startswith("linux"):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return
        for browser in ("chromium-browser", "chromium", "google-chrome"):
            exe = shutil.which(browser)
            if exe:
                flags = [
                    exe,
                    "--noerrdialogs",
                    "--disable-infobars",
                    "--check-for-update-interval=31536000",
                ]
                if kiosk:
                    flags.extend(["--kiosk", url])
                else:
                    flags.extend([f"--app={url}", "--start-maximized"])
                try:
                    subprocess.Popen(flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return
                except Exception:
                    continue
    elif sys.platform == "win32":
        candidates = [
            shutil.which("msedge"),
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            shutil.which("chrome"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ]
        for exe in candidates:
            if exe and os.path.exists(exe):
                try:
                    subprocess.Popen([exe, f"--app={url}", "--start-maximized"])
                    return
                except Exception:
                    continue
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="Oxygen Monitor V1.0 - Raspberry Pi 4B 64-bit 溶解氧监测上位机")
    parser.add_argument("--host", default=None, help="监听主机地址 (默认 0.0.0.0，支持局域网访问)")
    parser.add_argument("--port", type=int, default=None, help="监听端口 (默认 5050)")
    parser.add_argument("--no-browser", action="store_true", help="无头服务模式：启动时不自动打开浏览器")
    parser.add_argument("--kiosk", action="store_true", help="树莓派本地 LCD 全屏 Kiosk 模式启动 Chromium")
    args = parser.parse_args()

    cfg = AppConfig()
    if args.host:
        cfg.host = args.host
    if args.port:
        cfg.port = args.port

    app = create_app(app_config=cfg, start_collector=True)
    local_url = f"http://127.0.0.1:{cfg.port}"
    lan_ip = _get_lan_ip()

    logging.getLogger(__name__).info("======================================================")
    logging.getLogger(__name__).info(" %s 已启动 (Raspberry Pi 4B 64-bit)", cfg.app_name)
    logging.getLogger(__name__).info(" 本机浏览器访问: %s", local_url)
    if cfg.host == "0.0.0.0" and lan_ip != "127.0.0.1":
        logging.getLogger(__name__).info(" 局域网远程访问: http://%s:%s", lan_ip, cfg.port)
    logging.getLogger(__name__).info(" 当前配置串口: %s", cfg.serial.port or "未选择（请在【设备通信】页连接 /dev/ttyUSB0）")
    logging.getLogger(__name__).info("======================================================")

    if not args.no_browser:
        threading.Timer(1.5, lambda: _open_maximized_app_window(local_url, kiosk=args.kiosk)).start()

    app.run(host=cfg.host, port=cfg.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
