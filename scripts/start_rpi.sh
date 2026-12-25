#!/usr/bin/env bash
# ============================================================================
# Oxygen Monitor V1.0 - Raspberry Pi 4B (64-bit) 启动脚本
# 用法：
#   ./scripts/start_rpi.sh             # 前台启动并最大化打开 Chromium 应用窗口
#   ./scripts/start_rpi.sh --kiosk     # 本地 LCD 全屏无边框 Kiosk 模式启动
#   ./scripts/start_rpi.sh --no-browser # 仅后台运行 Web/采集服务（供手机/电脑访问）
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${APP_DIR}"

if [[ ! -x "${APP_DIR}/.venv/bin/python" ]]; then
    echo "[提示] 未检测到 .venv 虚拟环境，请先运行: bash scripts/install_rpi.sh"
    exit 1
fi

# 如果 systemd 后台服务已在运行，则直接打开 Chromium 全屏窗口访问本机 5050 端口，避免端口与串口冲突
if systemctl is-active --quiet oxygen-monitor.service 2>/dev/null; then
    echo "[INFO] 检测到 oxygen-monitor.service 后台服务已在运行 (http://127.0.0.1:5050)"
    for arg in "$@"; do
        if [[ "${arg}" == "--no-browser" ]]; then
            exit 0
        fi
    done
    KIOSK_MODE=0
    for arg in "$@"; do
        if [[ "${arg}" == "--kiosk" ]]; then
            KIOSK_MODE=1
        fi
    done
    for browser in chromium-browser chromium google-chrome; do
        if command -v "${browser}" >/dev/null 2>&1; then
            if [[ "${KIOSK_MODE}" -eq 1 ]]; then
                exec "${browser}" --noerrdialogs --disable-infobars --check-for-update-interval=31536000 --kiosk "http://127.0.0.1:5050"
            else
                exec "${browser}" --noerrdialogs --disable-infobars --check-for-update-interval=31536000 --app="http://127.0.0.1:5050" --start-maximized
            fi
        fi
    done
    echo "[INFO] 请在浏览器中打开 http://127.0.0.1:5050"
    exit 0
fi

exec "${APP_DIR}/.venv/bin/python" "${APP_DIR}/app.py" "$@"
