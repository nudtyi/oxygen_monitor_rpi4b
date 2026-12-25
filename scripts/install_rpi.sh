#!/usr/bin/env bash
# ============================================================================
# Oxygen Monitor V1.0 - Raspberry Pi 4B (Raspberry Pi OS 64-bit) 一键安装脚本
# 功能：
#   1. 安装系统预编译依赖 (python3-venv / python3-numpy / python3-serial)
#   2. 创建 Python 虚拟环境并安装 Flask / PyModbus (内置清华镜像源加速)
#   3. 配置 dialout 串口权限与 FTDI USB-RS485 固定别名 (/dev/ttyPRESENS)
#   4. 注册 systemd 开机自启动服务 (oxygen-monitor.service) 与桌面快捷方式
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
RUN_USER="${SUDO_USER:-$(whoami)}"
RUN_HOME="$(eval echo "~${RUN_USER}")"

echo "================================================================"
echo " Oxygen Monitor V1.0 - Raspberry Pi 4B (64-bit) 安装程序"
echo " 项目目录: ${APP_DIR}"
echo " 运行用户: ${RUN_USER}"
echo " 系统架构: $(uname -m)"
echo "================================================================"

if [[ "$(uname -m)" != "aarch64" ]]; then
    echo "[提示] 当前架构为 $(uname -m)（目标推荐为 Raspberry Pi OS 64-bit aarch64），继续安装..."
fi

echo "[1/5] 安装系统级依赖包 (apt)..."
sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip python3-numpy python3-serial

echo "[2/5] 创建 Python 虚拟环境并安装依赖..."
cd "${APP_DIR}"
if [[ ! -d ".venv" ]]; then
    python3 -m venv --system-site-packages .venv
fi
./.venv/bin/python -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple || true
./.venv/bin/pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple \
    || ./.venv/bin/pip install -r requirements.txt

echo "[3/5] 配置串口访问权限 (dialout) 与 udev 固定设备名..."
sudo usermod -aG dialout,gpio "${RUN_USER}" || true
if [[ -f "${SCRIPT_DIR}/99-presens-rs485.rules" ]]; then
    sudo cp "${SCRIPT_DIR}/99-presens-rs485.rules" /etc/udev/rules.d/99-presens-rs485.rules
    sudo udevadm control --reload-rules || true
    sudo udevadm trigger || true
    echo "      已安装 udev 规则：FTDI USB-RS485 将自动映射为 /dev/ttyPRESENS"
fi

echo "[4/5] 配置 systemd 开机自启动后台服务..."
SERVICE_FILE="/etc/systemd/system/oxygen-monitor.service"
sed \
    -e "s|__RUN_USER__|${RUN_USER}|g" \
    -e "s|__APP_DIR__|${APP_DIR}|g" \
    "${SCRIPT_DIR}/oxygen-monitor.service" | sudo tee "${SERVICE_FILE}" >/dev/null

sudo systemctl daemon-reload
sudo systemctl enable oxygen-monitor.service
sudo systemctl restart oxygen-monitor.service

echo "[5/5] 赋予脚本可执行权限并创建桌面快捷方式..."
chmod +x "${SCRIPT_DIR}/start_rpi.sh" "${SCRIPT_DIR}/install_rpi.sh"

if [[ -d "${RUN_HOME}/Desktop" ]]; then
    DESKTOP_FILE="${RUN_HOME}/Desktop/OxygenMonitor.desktop"
    cat > "${DESKTOP_FILE}" <<EOF
[Desktop Entry]
Type=Application
Name=Oxygen Monitor V1.0
Comment=PreSens OXYBase WR-RS485M 溶解氧监测上位机
Exec=${SCRIPT_DIR}/start_rpi.sh --kiosk
Terminal=false
Categories=Utility;Science;
EOF
    chmod +x "${DESKTOP_FILE}"
    chown "${RUN_USER}:${RUN_USER}" "${DESKTOP_FILE}" || true
fi

LAN_IP="$(hostname -I | awk '{print $1}')"
echo "================================================================"
echo " 安装完成！后台服务已启动并设置为开机自启。"
echo " 本机访问地址: http://127.0.0.1:5050"
if [[ -n "${LAN_IP}" ]]; then
    echo " 局域网访问地址: http://${LAN_IP}:5050"
fi
echo " 查看服务状态: sudo systemctl status oxygen-monitor.service"
echo " 查看实时日志: journalctl -u oxygen-monitor.service -f"
echo " [重要] 首次添加 dialout 组权限需重新登录或执行 sudo reboot 生效。"
echo "================================================================"
