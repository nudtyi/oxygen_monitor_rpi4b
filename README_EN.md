# Oxygen Monitor V1.0 (Raspberry Pi 4B 64-bit Edition)
## Industrial Optical Dissolved Oxygen Monitoring System for PreSens OXYBase® WR-RS485M

[中文](README.md) | **English**

This documentation is written for **newcomers and hardware/software engineers**. It covers the complete **Bill of Materials (BOM), wiring schematics, PreSens Modbus RTU communication protocol, software architecture, file-by-file guide, REST API reference, one-click deployment, and troubleshooting**, enabling anyone to build, understand, and extend this system from scratch.

---

## 1. System Overview & Key Features

Built on **Raspberry Pi 4B (Raspberry Pi OS 64-bit / ARM64)**, this system communicates with a **PreSens OXYBase® WR-RS485M** optical dissolved oxygen probe over an isolated **USB-RS485** interface and physically controls the probe's 12V power supply via a **GPIO17 optocoupler relay**. It supports both **local 7-inch touchscreen kiosk display** and **LAN browser access from smartphones and PCs**.

### Core Capabilities
1. **Real-Time 1 s/point Hardware Acquisition**: Implements the official PreSens Modbus RTU protocol (CDAB 32-bit float/int codecs, low-byte-first ASCII string decoder, and Read-Before-Write Flash wear protection).
2. **Simultaneous 5-Unit Dissolved Oxygen Display**: Uses **`mg/L`** as the primary unit and computes **`% vol`** (oxygen volume percentage), **`ppm`** (freshwater approximation), **`mmol/L`**, and **`%SAT`** (Benson & Krause 1984 equation using water temperature, absolute pressure, and salinity; strictly displays **"Unavailable"** whenever any required parameter is missing—never fabricates data).
3. **Water Temperature & Optical Diagnostics**: Displays internal NTC water temperature (`°C / °F`), fluorescence phase angle (`°`), and signal amplitude (`µV`).
4. **Dual Real-Time Trend Charts (ECharts + Offline Canvas Fallback)**: Separate DO concentration (with high/low alarm threshold lines) and water temperature curves supporting **Pause/Resume**, **1 min – 1 hr time windows**, and **Clear Current Curve** (clears display only without deleting SQLite history).
5. **GPIO17 Relay Probe Power Control**: One-tap **`⚡ Probe Powered / Off`** button in the top bar—turning OFF releases the serial port cleanly; turning ON waits the official **5-second probe warmup time** before automatically reconnecting.
6. **SQLite Persistence, Analytics & CSV Export**: WAL-mode local database with time-range queries, **NumPy** summary statistics (mean / min / max / std), historical dual-curve playback, and UTF-8 BOM CSV export (Excel-ready).
7. **Six-Channel Smart Alarming**: DO Low, DO High, Water Temp Low, Water Temp High, Communication Interrupted, and Data Timeout with configurable thresholds and hysteresis recovery.
8. **7-Inch Touchscreen & Mobile Responsive UI**: Zero-scroll dual-column layout tailored for `1024×600` / `1280×800` 7-inch displays with one-tap **`⏻ Exit`**, plus automatic single-column folding on portrait smartphones.

---

## UI Screenshots & Feature Demo

> 🎬 **15-Second Full-Feature Demo Video**: [figure/oxygen_monitor_demo_15s.mp4](figure/oxygen_monitor_demo_15s.mp4)

| Real-Time Monitoring Dashboard | Historical Data & NumPy Analytics |
|---|---|
| ![Real-Time Monitor](figure/01_realtime_monitor.jpg) | ![History Data](figure/02_history_data.jpg) |

| Six-Channel Alarms & Threshold Settings | Device Communication & Live Handshake Log |
|---|---|
| ![Alarms & Settings](figure/03_alarms_settings.jpg) | ![Device Communication](figure/04_device_comm.jpg) |

---

## 2. Bill of Materials (BOM), Power Consumption & Cost

### 2.1 Hardware Selection Table

| Category | Component | Recommended Spec / Model | Qty | Est. Price (CNY) | Engineering Notes |
|---|---|---|---|---|---|
| **Controller** | **Raspberry Pi 4B** | 2GB/4GB/8GB running **Raspberry Pi OS 64-bit** | 1 | Existing | Pair with fanless aluminum passive heatsink case + High Endurance 32GB/64GB microSD |
| **Sensor** | **Optical DO Probe** | **PreSens OXYBase® WR-RS485M** (Modbus RTU) | 1 | Existing | `5–30 VDC` input, `< 0.5W` avg power, built-in NTC water temp sensor |
| **Comm** | **Isolated USB-RS485** | Industrial isolated USB-RS485 (FTDI FT232RL / Prolific PL2303 + TVS) | 1 | ¥75–110 | **NEVER** connect RS485 A/B directly to Raspberry Pi 3.3V UART pins! |
| **Main PSU** | **External 12V Adapter** | **12V DC / 4A (48W)** (e.g., Mean Well `GST60A12` / `GST40A12`) | 1 | ¥45–110 | Keeps 220V AC outside the enclosure for safety and low ripple |
| **Splitter** | **2-to-6 Quick Terminal** | 2-in 6-out lever terminal block (3 Red `12V+` + 3 Blue `GND`) | 1 | ¥3–8 | Clean parallel distribution to buck converter and probe |
| **Buck** | **12V-to-5V Converter** | `8–35V` in → **`5V / 5A` out with integrated USB-C plug** | 1 | ¥25–45 | Must supply `≥ 3A` (5A recommended) to prevent Pi under-voltage reboots |
| **Relay** | **5V Optocoupler Relay** | **5V 1-Channel Opto-Isolated Relay** (`SRD-05VDC-SL-C`, H/L trigger) | 1 | ¥5–8 | Control side on Pi `5V/GND/GPIO17`; `COM/NO` switches probe `12V+` |
| **Display (Opt.)** | **7" Capacitive Touch** | Generic 7" IPS HDMI touch (`1024×600` or `1280×800`, Linux USB HID) | 1 | ¥140–280 | Use a 15–30 cm flexible `Micro-HDMI to HDMI/Mini-HDMI` FPC cable |
| **Enclosure (Opt.)** | **Case & Connectors** | 7" sloped desktop case or IP65 box + DC-099 jack + **M12 5-pin plug** | 1 set | ¥70–150 | M12 waterproof connector allows easy probe removal and calibration |

### 2.2 Power Consumption (1 s/point continuous acquisition)
- **Headless Mode** (LAN phone/PC access only): **`~4.5 – 6.0 W`** (`~0.12 kWh/day`).
- **With 7" Touchscreen Always-On**: **`~10 – 14 W`** (`~0.28 kWh/day`).
- A 12V/4A (48W) power adapter provides >3× headroom for continuous 24/7 operation.

---

## 3. Step-by-Step Hardware Wiring Guide

### 3.1 Master Wiring Schematic

```text
AC 220V ──► [External 12V/4A Power Adapter]
                  │
                  ▼ (Verify +12V / GND polarity with multimeter first!)
            ┌──────────────────────────────┐
            │   [2-to-6 Lever Terminal]    │
            │ Top:    Red(12V+)  Blue(GND) │
            │ Bottom: R1 R2 R3   B1 B2 B3  │
            └────┬───┬──────────┬───┬──────┘
                 │   │          │   │
        ┌────────┘   │          │   └──────────────────────────────┐
        ▼            │          ▼                                  │
   [12V→5V/5A Buck]  │          │                                  │
   Red(IN+) Blk(IN-) │          │                                  │
        │ (USB-C 5V) │ (R2)     │                                  │ (B2)
        ▼            ▼          │                                  │
  ┌─────────────────┐     ┌────────────────────┐                   │
  │ Raspberry Pi 4B │     │ 5V Opto Relay      │                   │
  │  Pin2  (5V)  ───┼────►│ DC+          NC    │ (Leave open)      │
  │  Pin6  (GND) ───┼────►│ DC-          COM   │◄── R2 (12V+)      │
  │  Pin11 (GPIO17)─┼────►│ IN           NO    │──┐                │
  │                 │     └────────────────────┘  │                │
  │  USB Port ──────┼──► [Isolated USB-RS485]     │                │
  └─────────────────┘      │A(+)      │B(-)       │                │
                           ▼          ▼           ▼                ▼
                    ┌──────────────────────────────────────────────────┐
                    │   Green(A)  Yellow(B)   Brown(+VDC)   White(GND) │
                    │         PreSens OXYBase WR-RS485M Probe          │
                    │               Transparent (Shield)               │
                    └─────────────────────────┬────────────────────────┘
                                              ▼
                                 Connect to PE (or insulate / B3)
```

### 3.2 PreSens Probe 5-Wire Color Pinout (`IM_OXYBase_dv7`, p. 19)

| Wire Color | Signal | Connects To | Notes |
|---|---|---|---|
| **Brown** | `+VDC` (`5–30 VDC`) | **Relay `NO` terminal** *(or directly to Red 2 if no relay)* | Do not reverse polarity; never `< 5.0V` |
| **White** | `GND` (`0V`) | **2-to-6 Terminal Blue 2** | Required power return path |
| **Green** | `RS485 A (+)` | **USB-RS485 `A` / `D+`** | Differential positive |
| **Yellow** | `RS485 B (-)` | **USB-RS485 `B` / `D-`** | Differential negative |
| **Transparent** | `Shield` (316L housing) | **Protective Earth `PE`** (or insulate / Blue 3) | Prevents stray-current interference |

### 3.3 Raspberry Pi 4B 40-Pin Header Reference (BOARD / BCM / WiringPi)

Oriented with **USB/Ethernet ports at the bottom** and **SD card / USB-C at the top**:

```text
         Left Row (Odd)                   Right Row (Even)
   3.3V          (Pin 1)  ●  ●  (Pin 2)  5V          ◄── Relay DC+
   GPIO2  (wPi8) (Pin 3)  ●  ●  (Pin 4)  5V
   GPIO3  (wPi9) (Pin 5)  ●  ●  (Pin 6)  GND         ◄── Relay DC-
   GPIO4  (wPi7) (Pin 7)  ●  ●  (Pin 8)  GPIO14(TX)
   GND           (Pin 9)  ●  ●  (Pin 10) GPIO15(RX)
   GPIO17 (wPi0) (Pin 11) ●  ●  (Pin 12) GPIO18(wPi1)
     ▲
     └── Relay IN (6th pin down on the left row)
```

### 3.4 Crucial 5V Optocoupler Relay Detail (High-Z Off Trick)
On 5V active-low optocoupler relay boards (`DC+ = 5V`), driving a Raspberry Pi GPIO to `3.3V` (`op dh`) still leaves a `1.7V` drop (`5V - 3.3V`), which can keep the optocoupler LED latched ON.
`backend/hardware/relay_controller.py` solves this cleanly using Raspberry Pi's native `pinctrl`:
- **Power ON (`active_low`)**: `pinctrl set 17 op dl` (drives 0V → relay energizes)
- **Power OFF (`active_low`)**: `pinctrl set 17 ip pn` (switches to High-Z input with no pull → `0 mA` leakage → relay cleanly disconnects 12V!)

### 3.5 Pre-Power-On Safety Checklist
1. Verify with a multimeter that the top **Red** input of the 2-to-6 block is `+12V` and top **Blue** input is `GND`.
2. Verify the buck converter outputs `5.0V – 5.2V` before plugging USB-C into the Raspberry Pi.
3. Confirm relay `DC+ / DC- / IN` polarity and that only `COM` and `NO` are wired on the output side (`NC` empty).
4. Confirm the probe's **White (`GND`)** wire is firmly seated in a Blue terminal hole and the transparent shield wire cannot touch any PCB.

---

## 4. PreSens OXYBase® WR-RS485M Modbus RTU Protocol Reference

- **Serial Settings**: **`19200 bps, 8N2, Slave ID = 1`** (2 stop bits mandatory when parity = None).
- **Addressing**: **Direct PDU register addressing** (no `-1` offset; e.g., `1031` = `0x0407`, `4895` = `0x131F`).
- **Function Codes**: `0x03` / `0x04` (Read), `0x10` (Write Multiple; **`0x06` is NOT supported**).
- **32-bit Float / Integer Byte Order**: **`CDAB`** (Big-Endian bytes within each 16-bit word, Little-Endian word order across 2 registers).
- **ASCII String Order**: Low byte first, high byte second within each 16-bit register (`0x204C` → `"L "`).
- **Timing & Flash Wear Constraints**:
  - Wait **`≥ 4.5 s`** after power-on before polling;
  - Wait **`≥ 300 ms`** after any `0x10` write;
  - Internal Flash is rated for **`10,000` write cycles max** — always use **Read-Before-Write** and use volatile registers (`3147`, `5611`) for frequent updates.

| Register (Dec / Hex) | Words | Type | Access | Description |
|---|---|---|---|---|
| `1031` (`0x0407`) | 8 | ASCII | RO | Firmware Version (e.g., `AAL 1.3.0.23`) |
| `1063` (`0x0427`) | 8 | ASCII | RO | Serial Number (e.g., `SAFT0001002503`) |
| `2089` (`0x0829`) | 2 | uint32 | RW (Flash) | Oxygen Unit: `0x10`=%vol, `0x20`=%a.s., `0x40`=ppb, **`0x80`=mg/L**, `0x04000000`=µmol/L, `0x20000000`=hPa, `0x80000000`=Torr |
| `2409` (`0x0969`) | 2 | uint32 | RW (Flash) | Temp Unit: `0x02`=K, **`0x04`=°C**, `0x08`=°F |
| `3115` (`0x0C2B`) | 2 | Float | RW (Flash) | Salinity (PSU, `0.0` for freshwater) |
| `3147` (`0x0C4B`) | 2 | Float | RW (Volatile) | Ambient Pressure (hPa / mbar) |
| `3499` (`0x0DAB`) | 2 | uint32 | RW (Flash) | Auto Measurement Interval (s): `0`=OFF, **`1`=1 s/point** |
| **`4895–4908` (`0x131F`)** | **14** | Mixed | **RO** | **Atomic Measurement Block**: `4895` Pressure, `4897` Ref Amp, `4899` Sig Amp, `4901` Phase°, `4903` Water Temp, `4905` DO, `4907` Error (`0`=OK) |
| `5611` (`0x15EB`) | 2 | uint32 | RW (Volatile) | Auto Temperature Compensation (`1`=ON) |
| `5703` (`0x1647`) | 2 | uint32 | RW (Flash) | Mode: **`0`=Humid (water)**, `1`=Dry (gas) |

---

## 5. Software Architecture & File-by-File Guide

```text
oxygen_monitor_rpi4b/
├── app.py                                # Entry point & Flask app factory (CLI args, TEMPLATES_AUTO_RELOAD, Chromium kiosk launcher)
├── config.py                             # Centralized config (19200 8N2 ID=1, register map, 1.0s interval, alarm bounds, paths)
├── requirements.txt                      # Python dependencies (Flask, pymodbus, pyserial, numpy, pytest)
├── README.md / README_EN.md              # Chinese & English full documentation
├── figure/                               # 4 full-page screenshots + 15s MP4 demo video
├── backend/
│   ├── communication/
│   │   ├── presens_modbus.py             # PreSens Modbus RTU driver (CRC-16, CDAB codecs, ASCII decoder, Flash protection, read-only handshake)
│   │   └── comm_manager.py               # Serial port scanner (prioritizes /dev/ttyPRESENS & /dev/ttyUSB*), validation, log buffer
│   ├── hardware/
│   │   └── relay_controller.py           # Raspberry Pi GPIO17 relay controller via pinctrl (active_low High-Z OFF + 5s warmup auto-reconnect)
│   ├── acquisition/
│   │   └── collector.py                  # 1s background acquisition loop, manual-disconnect guard, thread-safe read-only test lock
│   ├── services/
│   │   ├── do_converter.py               # 5-unit DO conversion (mg/L, % vol, ppm, mmol/L, %SAT via Benson-Krause 1984)
│   │   ├── temperature_service.py        # Temperature bounds check & °C/°F conversion
│   │   └── alarm_service.py              # 6-channel alarm engine with hysteresis & SQLite persistence
│   ├── database/
│   │   └── db_manager.py                 # SQLite WAL manager (measurement_data, alarm_events, app_settings), NumPy stats, UTF-8 BOM CSV export
│   └── api/
│       └── routes.py                     # 14 REST API endpoints (realtime, trend, history, alarms, comm, relay, exit)
├── frontend/
│   ├── templates/index.html              # Dark industrial single-page multi-tab HTML5 template
│   └── static/
│       ├── css/instrument.css            # Responsive industrial dark theme (fullscreen + 7" touchscreen 1024×600/1280×800 breakpoints)
│       └── js/
│           ├── echarts-offline.js        # Offline Canvas fallback charting engine
│           └── monitor.js                # 1s live polling, ECharts dual plots, local-timezone clear curve, relay & exit controls
├── scripts/
│   ├── install_rpi.sh                    # One-click Raspberry Pi OS 64-bit installer (apt + venv + dialout/gpio + udev + systemd + desktop shortcut)
│   ├── start_rpi.sh                      # Launch script (--kiosk / --no-browser, avoids port conflict with running systemd service)
│   ├── oxygen-monitor.service            # systemd auto-start daemon unit (SupplementaryGroups=dialout gpio)
│   └── 99-presens-rs485.rules            # udev rule binding FTDI USB-RS485 to /dev/ttyPRESENS
└── tests/                                # 15 unit & end-to-end integration tests (pytest)
```

---

## 6. REST API Quick Reference

| Method & Endpoint | Description |
|---|---|
| `GET /` | Render the dark industrial web UI |
| `GET /api/realtime` | Latest real-time snapshot (5 DO units, water temp, optical diagnostics, alarms) |
| `GET /api/trend?window_sec=300&after_ts=...` | Real-time trend points (with timezone-normalized `after_ts` clear filter) |
| `GET /api/history?start_time=...&end_time=...` | Historical records + NumPy summary statistics |
| `GET /api/history/export?...` | Download UTF-8 BOM CSV report |
| `GET /api/alarms` | Active alarms & historical alarm log |
| `GET / POST /api/settings` | Read / update 6 alarm thresholds & sampling interval |
| `GET /api/comm/ports` | Scan available serial ports (`/dev/ttyPRESENS` & `/dev/ttyUSB*` prioritized) |
| `GET / POST /api/comm/config` | Read / save serial parameters and connect |
| `POST /api/comm/disconnect` | Manually disconnect & pause background auto-reconnect |
| `POST /api/comm/test` | Thread-safe read-only probe handshake (temporarily releases active port if connected) |
| `GET /api/comm/logs` & `POST /api/comm/logs/clear` | Read / clear communication log console |
| `GET /api/relay/status` & `POST /api/relay/power` | Read / toggle GPIO17 relay (`{"on": true/false, "trigger_mode": "active_low"|"active_high"}`) |
| `POST /api/system/exit` | Gracefully stop acquisition, release serial port, and close local kiosk window |

---

## 7. One-Click Deployment & Operations

### 7.1 Install on a Fresh Raspberry Pi 4B (64-bit)
```bash
git clone https://github.com/nudtyi/oxygen_monitor_rpi4b.git
cd oxygen_monitor_rpi4b
bash scripts/install_rpi.sh
sudo reboot
```

### 7.2 Accessing the Interface
- **Local 7-inch Touchscreen**: Double-click `OxygenMonitor.desktop` on the desktop (or run `bash scripts/start_rpi.sh --kiosk`). Tap **`⏻ Exit`** to return to the desktop.
- **Smartphone / PC on the Same Wi-Fi**: Open `http://<RaspberryPi-IP>:5050` (or `http://<hostname>.local:5050`).
- **Remote 5G / Internet Access**: Install **Tailscale** on both the Raspberry Pi and your phone for zero-config encrypted access.

### 7.3 Useful Maintenance Commands
```bash
sudo systemctl status oxygen-monitor.service
sudo systemctl restart oxygen-monitor.service
journalctl -u oxygen-monitor.service -f
ls -l /dev/ttyPRESENS /dev/ttyUSB* 2>/dev/null
pinctrl get 17
cd ~/oxygen_monitor_rpi4b && ./.venv/bin/python -m pytest tests/ -v
```

---

## 8. Troubleshooting FAQ

1. **Serial `PermissionError` or port not found**: Verify `ls -l /dev/ttyUSB*`, check `groups` includes `dialout`, and reboot once after initial `install_rpi.sh`.
2. **`/dev/ttyPRESENS` not found**: The udev rule matches FTDI (`0403:6001`). If using Prolific PL2303 or CH340 adapters, simply select **`/dev/ttyUSB0`** in the Device Communication tab.
3. **Relay button does not click**: Ensure `/etc/systemd/system/oxygen-monitor.service` has `SupplementaryGroups=dialout gpio` and that `trigger_mode` matches your relay jumper (`active_low` uses `op dl` / `ip pn`).
4. **HTML/CSS edits not showing**: `TEMPLATES_AUTO_RELOAD = True` is enabled—just press **`Ctrl + F5`** in the browser; for `.py` backend edits, run `sudo systemctl restart oxygen-monitor.service`.
