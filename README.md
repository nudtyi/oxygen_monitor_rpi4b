# Oxygen Monitor V1.0（树莓派 4B 64-bit 完整工程版）
## PreSens OXYBase® WR-RS485M 工业级光学溶解氧在线监测系统

**中文** | [English](README_EN.md)

本文档面向**零基础新人与后续维护工程师**，完整涵盖本系统的**硬件选型与成本、实物接线图、PreSens Modbus RTU 通讯协议、软件分层架构、逐文件程序说明、REST API、一键部署与故障排查**。照本文档即可从零搭出整套系统并完成二次开发。

---

## 一、系统简介与核心功能

本系统以 **Raspberry Pi 4B（Raspberry Pi OS 64-bit / ARM64）** 为主控，通过隔离型 **USB-RS485** 读取德国 **PreSens OXYBase® WR-RS485M** 光学溶解氧探头数据，并可通过 **GPIO17 继电器** 物理控制探头 12V 供电，提供本地 **7 寸触摸屏全屏显示** 与 **局域网手机/电脑远程浏览器访问**。

### 核心功能清单
1. **真实探头 1 秒/点实时采集**：完整实现 PreSens 官方 Modbus RTU 协议（CDAB 浮点编解码、低字节优先 ASCII 解码、Read-Before-Write Flash 寿命保护）。
2. **溶解氧五单位同屏显示**：以 **`mg/L`** 为基础主测量值，实时换算并同步显示 **`% vol`（氧体积百分比）**、**`ppm`**（淡水近似值）、**`mmol/L`**、**`%SAT`**（Benson-Krause 国际标准方程，依据水温、气压、盐度计算；任一参数缺失严格显示 **`不可用`**，绝不虚构）。
3. **水体温度与光学诊断**：独立显示探头内置 NTC 水体温度（`℃ / ℉`）、荧光相位角（`°`）与信号幅值（`µV`）。
4. **独立双实时趋势曲线（ECharts + 离线兜底引擎）**：DO 浓度曲线（带高低报警线）与水体温度曲线分离绘制，支持 **暂停/继续**、**1 分钟 ~ 1 小时窗口切换**、**清除当前显示曲线（仅清画布不删库）**。
5. **GPIO17 继电器探头供电控制**：顶部一键 **`⚡ 探头已通电 / ⚡ 探头已断电`**，断电自动释放串口、通电自动等待官方 **5 秒预热时间** 后自动重连。
6. **SQLite 持久化、历史分析与 CSV 导出**：WAL 并发模式落库，支持时间范围查询、NumPy 统计（均值/最值/标准差）、历史双曲线回放与 UTF-8 BOM CSV 导出（Excel 打开无乱码）。
7. **六类智能报警**：DO 低/高限、水温低/高限、通信中断、数据超时，支持在线改阈值与回差防抖。
8. **7 寸工业触摸屏与移动端自适应**：针对 `1024×600` / `1280×800` 7 寸横屏实现一屏零滚动双栏显示，支持一键 **`⏻ 退出`** 返回桌面，竖屏手机自动折叠为单列。

---

## 界面实机截图与功能演示

> 🎬 **15 秒全功能演示视频**：[figure/oxygen_monitor_demo_15s.mp4](figure/oxygen_monitor_demo_15s.mp4)

| 实时监测首页 | 历史数据与统计分析 |
|---|---|
| ![实时监测首页](figure/01_realtime_monitor.jpg) | ![历史数据页面](figure/02_history_data.jpg) |

| 六类报警与阈值配置 | 设备通信与真机握手诊断 |
|---|---|
| ![报警与阈值页面](figure/03_alarms_settings.jpg) | ![设备通信页面](figure/04_device_comm.jpg) |

---

## 二、硬件选型清单（BOM）、功耗与参考价格

### 2.1 完整硬件清单

| 类别 | 硬件名称 | 推荐型号 / 关键规格 | 数量 | 参考单价 | 选型关键说明 |
|---|---|---|---|---|---|
| **主控** | **树莓派 4B** | Raspberry Pi 4B（2GB/4GB/8GB，装 Raspberry Pi OS 64-bit） | 1 | / | 推荐配铝合金无风扇被动散热壳 + 32G/64G 高耐久 TF 卡（如闪迪 High Endurance） |
| **传感器** | **光学溶解氧探头** | **PreSens OXYBase® WR-RS485M**（Modbus RTU 版） | 1 | / | 宽压 `5–30 VDC`，功耗 `< 0.5W`，内置水体 NTC 温度通道 |
| **通信** | **USB转RS485串口转换器** | 绿联pl2303芯片工业级 | 1 | ¥39.9 | **严禁**用杜邦线直连树莓派 UART 接 RS485，会烧主板！ |
| **总电源** | **外置 12V 电源适配器** | **12V DC / 4A（48W）**（3C 认证，如明纬 `GST60A12` / `GST40A12`） | 1 | ¥45~110 | 机箱内无 220V 强电，安全且低纹波 |
| **分电** | **二拖六快速接线端子** | 2 进 6 出按压式分线端子（左 3 红孔 `12V+` 互通，右 3 蓝孔 `GND` 互通） | 1 | ¥3~8 | 替代缠胶布，一进三出并联分给降压模块与探头 |
| **降压** | **12V 转 5V 降压模块** | 直流DC降压模块输入 `8-22V` → 输出 **`5V / 5A`（自带 Type-C 公头线）** | 1 | ¥11 | 专供树莓派 4B，必须 `≥ 3A`，防欠压重启 |
| **通断控制** | **5V 光耦隔离继电器** | **5V 1 路光耦隔离继电器模块** | 1 | ¥4.5 | 控制端接树莓派 5V/GND/GPIO17，触点 `COM/NO` 串接探头 12V 正极 |
| **显示(选配)** | **7 寸电容触摸屏** | LOBOROBOT 7 寸 IPS HDMI 电容屏（`1024×600` ,Linux USB HID 免驱） | 1 | ¥155.8 | 需配 15~30cm 短 `Micro-HDMI 转 HDMI 软排线 |
| **结构(选配)** | **外壳与防水航插** | 7 寸桌面斜坡壳 或 IP65 防水盒 + DC-099 母座 + **M12 5 芯防水航插** | 1 套 | ¥70~150 | 探头走 M12 航插方便拆装校准 |

### 2.2 整机运行功耗（1 秒/点连续采集）
- **无屏纯主机版**（仅手机/电脑局域网访问）：约 **`4.5 ~ 6.0 W`**（约 `0.12 度电/天`）。
- **带 7 寸触摸屏常亮版**：约 **`10 ~ 14 W`**（约 `0.28 度电/天`）。
- 12V/4A（48W）电源适配器具备 3 倍以上安全裕量，支持 7×24 小时连续运行。

---

## 三、手把手硬件接线指南（照图直连）

### 3.1 整机连线总图

```text
AC 220V ──► [外置 12V/4A 电源适配器]
                  │
                  ▼ (确认正负极后接入二拖六上方进线口)
            ┌──────────────────────────────┐
            │   【二拖六快速接线端子】      │
            │ 上方: 左红(12V+)  右蓝(GND)   │
            │ 下方: 红1 红2 红3  蓝1 蓝2 蓝3 │
            └────┬───┬──────────┬───┬──────┘
                 │   │          │   │
        ┌────────┘   │          │   └──────────────────────────────┐
        ▼            │          ▼                                  │
   [白色 12V→5V 降压模块]        │                                  │
   红线(IN+)  黑线(IN-)          │                                  │
        │ (Type-C 5V/5A)        │ (红2引线)                         │ (蓝2)
        ▼                       ▼                                  │
  ┌─────────────────┐     ┌────────────────────┐                   │
  │ Raspberry Pi 4B │     │ 5V 光耦隔离继电器   │                   │
  │  Pin2  (5V)  ───┼────►│ DC+          NC    │ (空着不接)         │
  │  Pin6  (GND) ───┼────►│ DC-          COM   │◄── 红2 (12V+)     │
  │  Pin11 (GPIO17)─┼────►│ IN           NO    │──┐                │
  │                 │     └────────────────────┘  │                │
  │  USB 口 ────────┼──► [隔离型 USB-RS485]        │                │
  └─────────────────┘      │A(+)      │B(-)       │                │
                           ▼          ▼           ▼                ▼
                    ┌──────────────────────────────────────────────────┐
                    │   绿色(A)    黄色(B)    棕色(+VDC)    白色(GND)   │
                    │         PreSens OXYBase WR-RS485M 探头           │
                    │               透明线 (Shield 屏蔽层)              │
                    └─────────────────────────┬────────────────────────┘
                                              ▼
                                 接保护地 PE（或套绝缘管/接蓝3）
```

### 3.2 PreSens 探头 5 芯尾线颜色对照表（官方手册 `IM_OXYBase_dv7` p.19）

| 探头线颜色 | 信号定义 | 接到哪里 | 注意事项 |
|---|---|---|---|
| **棕色 (Brown)** | `+VDC`（`5–30 VDC` 供电正极） | 接 **继电器 `NO`（常开）口**<br>*(不装继电器时直插二拖六 **红 2**)* | 严禁接反，严禁低于 5.0V |
| **白色 (White)** | `GND`（直流负极 `0V`） | 直插二拖六 **蓝 2** | 必须接牢，否则探头无回路不上电 |
| **绿色 (Green)** | `RS485 A (+)` | 接 **USB-RS485 的 `A`（或 `D+`）** | 差分信号正端 |
| **黄色 (Yellow)** | `RS485 B (-)` | 接 **USB-RS485 的 `B`（或 `D-`）** | 差分信号负端 |
| **透明 (Transparent)** | `Shield`（316L 外壳屏蔽） | 接保护地 `PE`（无 PE 时接蓝 3 或绝缘包好） | 切勿悬空裸露碰触主板造成短路 |

### 3.3 树莓派 4B 40-pin 排针三套编号对照（防接错！）

树莓派有 **物理针脚（BOARD）**、**Python 标准（BCM）**、**旧版 WiringPi（wPi）** 三套编号，请务必按**物理位置**数针（USB/网口朝下、排针在右上角时）：

```text
    （靠近 SD 卡槽 / Type-C 电源口这一端为第 1/2 脚）
         左排（奇数）                     右排（偶数）
   3.3V          (Pin 1)  ●  ●  (Pin 2)  5V          ◄── 继电器 DC+ (红线)
   GPIO2  (wPi8) (Pin 3)  ●  ●  (Pin 4)  5V
   GPIO3  (wPi9) (Pin 5)  ●  ●  (Pin 6)  GND         ◄── 继电器 DC- (灰/黑线)
   GPIO4  (wPi7) (Pin 7)  ●  ●  (Pin 8)  GPIO14(TX)
   GND           (Pin 9)  ●  ●  (Pin 10) GPIO15(RX)
   GPIO17 (wPi0) (Pin 11) ●  ●  (Pin 12) GPIO18(wPi1)
     ▲
     └── 继电器 IN 控制线接这里（左排从上往下第 6 根针）
```

### 3.4 继电器控制原理（新人必读）
1. **继电器不发电，只当开关**：左半边吃树莓派 5V 电驱动线圈（“按开关的手”），右半边 `COM / NO` 是完全绝缘的纯铜触点，负责通断探头的 12V 电源。
2. **5V 低电平光耦继电器 + 树莓派 3.3V GPIO 关键技巧**：
   - 当 `DC+ = 5V` 且继电器为低电平触发（`active_low`）时，树莓派输出 `3.3V`（`dh`）与 `5V` 仍有 `1.7V` 压差，可能仍足以点亮光耦导致无法断开！
   - 本程序在 `relay_controller.py` 中专门采用 Raspberry Pi 原生 `pinctrl`：
     - **通电（ON）**：`pinctrl set 17 op dl`（输出低电平 0V，继电器吸合）
     - **断电（OFF）**：`pinctrl set 17 ip pn`（切为无上拉高阻输入态，漏电流为 `0 mA`，继电器干脆断开！）

### 3.5 首次上电前 4 项安全检查
1. 用万用表确认接入二拖六**上方红孔**的是 `+12V`、**上方蓝孔**的是 `GND`（接反会烧降压模块和探头）。
2. 先不插树莓派 Type-C，通电测白色模块输出是否为 `5.0V ~ 5.2V`。
3. 确认继电器底部控制端 `DC+ / DC- / IN` 未接反，顶部触点只接了 **`COM`（来电 12V+）** 和 **`NO`（去探头棕线）**，`NC` 悬空。
4. 确认探头白色线（`GND`）已插进二拖六蓝色孔，透明屏蔽线已绝缘处理。

---

## 四、PreSens OXYBase® WR-RS485M 通讯协议速查

*(完整协议细节可参见同级目录 `PreSens_OXYBase_WR-RS485M_通讯协议文档.md`)*

### 4.1 串口默认参数与编码规则（真机实测核验）
- **物理接口 / 协议**：RS485 / Modbus RTU（主站：树莓派，从站：探头）
- **串口参数**：**`19200 bps, 8 数据位, 无校验 (N), 2 停止位 (8N2), 从站地址 ID = 1`**
- **地址寻址**：**PDU 直接寻址（无 `-1` 偏移）**，例如寄存器 `1031` = `0x0407`，`4895` = `0x131F`。
- **支持功能码**：`0x03`（读）、`0x04`（读）、`0x10`（写多寄存器，**不支持 `0x06`**）。
- **32 位 `Float` / `Integer` 字序**：**`CDAB`**（单寄存器内大端字节序，低 16 位字存在低地址寄存器，高 16 位字存在高地址寄存器）。
- **16 位 `Character` 字符串字节序**：每个寄存器存 2 个 ASCII 字符，**低字节为第 1 字符、高字节为第 2 字符**（如 `0x204C` → `"L "`）。
- **硬性时序与 Flash 寿命约束**：
  1. 探头上电需等待 **`≥ 4.5 秒`** 完成初始化才响应通信；
  2. 每次 `0x10` 写操作后强制等待 **`≥ 300 ms`**；
  3. 内部 Flash 最大擦写 **`10,000 次`**，严禁在循环中重复写非易失寄存器！驱动必须执行 **Read-Before-Write（先读后写）**。

### 4.2 核心寄存器一览表

| 寄存器地址 (Dec / Hex) | 长度(字) | 类型 | 读写 | 含义与常用值 |
|---|---|---|---|---|
| `1031` (`0x0407`) | 8 | ASCII | RO | 固件版本（如 `AAL 1.3.0.23`） |
| `1063` (`0x0427`) | 8 | ASCII | RO | 探头唯一序列号（如 `SAFT0001002503`） |
| `2089` (`0x0829`) | 2 | uint32 | RW(Flash) | 氧浓度输出单位：`0x10`=%vol、`0x20`=%a.s.、`0x40`=ppb、`0x80`=**mg/L(当前)**、`0x04000000`=µmol/L、`0x20000000`=hPa、`0x80000000`=Torr |
| `2409` (`0x0969`) | 2 | uint32 | RW(Flash) | 温度单位：`0x02`=K、**`0x04`=°C(当前)**、`0x08`=°F |
| `3115` (`0x0C2B`) | 2 | Float | RW(Flash) | 盐度补偿值（PSU，淡水为 `0.0`） |
| `3147` (`0x0C4B`) | 2 | Float | RW(易失) | 实时环境气压（hPa/mbar，写不耗 Flash） |
| `3499` (`0x0DAB`) | 2 | uint32 | RW(Flash) | 自动采样周期（秒）：`0`=关闭测量待机，**`1`=1秒/点(当前)** |
| **`4895 ~ 4908` (`0x131F`)** | **14** | 混合 | **RO** | **14 字原子综合测量块**（一次读取全部实测值，最推荐）：<br>`4895`=气压、`4897`=参考幅值、`4899`=信号幅值、`4901`=相位角、`4903`=水温、`4905`=溶解氧、`4907`=错误码(`0`=无故障) |
| `5611` (`0x15EB`) | 2 | uint32 | RW(易失) | 自动温度补偿开关：`1`=开启内置 NTC 自动温补 |
| `5703` (`0x1647`) | 2 | uint32 | RW(Flash) | 测量模式：**`0`=Humid(水体模式)**、`1`=Dry(干气模式) |

### 4.3 常用 HEX 调试报文（`ID=1`，已含 CRC-16）
- 读固件版本 (`1031`, 8 字)：`01 03 04 07 00 08 F4 FD`
- 一次读全部综合测量块 (`4895`, 14 字)：`01 03 13 1F 00 0E F1 4C`
- 单独读溶解氧值 (`2091`, 2 字)：`01 03 08 2B 00 02 B6 63`

---

## 五、软件架构与程序说明

### 5.1 系统分层架构图

```text
┌───────────────────────────────────────────────────────────────────────┐
│ 前端展示层 (frontend/)                                                  │
│  index.html + instrument.css + monitor.js + ECharts (含离线 Canvas 引擎) │
│  实时监测(1s刷新) | 历史查询/CSV | 6类报警设置 | 设备通信 | 继电器开关/退出  │
└─────────────────────────────────┬─────────────────────────────────────┘
                                  │ HTTP REST API (JSON, 端口 5050)
┌─────────────────────────────────▼─────────────────────────────────────┐
│ Web 接口层 (backend/api/routes.py + app.py Flask 应用工厂)              │
├──────────────────────────┬──────────────────────┬─────────────────────┤
│ 采集协调层                │ 硬件控制层            │ 领域算法与报警层     │
│ acquisition/collector.py │ hardware/            │ services/           │
│ - 1s 后台轮询线程         │  relay_controller.py │ - do_converter.py   │
│ - 持锁只读测试让出串口    │  (pinctrl GPIO17     │   (5单位 + %SAT)    │
│ - 手动断开防重连标志      │   通断 + 5s预热重连) │ - temperature_      │
├──────────────────────────┴──────────────────────┤   service.py        │
│ 通信驱动层 (backend/communication/)              │ - alarm_service.py  │
│ - presens_modbus.py (Modbus RTU/CDAB/Flash保护) │   (6类报警+回差)    │
│ - comm_manager.py   (串口自动扫描/置顶/日志缓冲) ├─────────────────────┤
│                                                 │ 持久化层 (database/) │
│                                                 │ - db_manager.py     │
│                                                 │   (SQLite WAL+NumPy)│
└──────────────────────────┬──────────────────────┴─────────────────────┘
                           ▼
       [USB-RS485 (/dev/ttyUSB0)] + [GPIO17 继电器] ──► PreSens 探头
```

### 5.2 目录结构与逐文件职责说明

```text
oxygen_monitor_rpi4b/
├── app.py                                # 程序入口与 Flask 应用工厂（初始化 DB/串口/继电器/采集线程，支持 --host/--port/--no-browser/--kiosk，开启 TEMPLATES_AUTO_RELOAD）
├── config.py                             # 全局集中配置（串口默认 19200 8N2 ID=1、寄存器地址、1.0s 采样周期、报警阈值、量程边界、跨平台路径）
├── requirements.txt                      # Python 依赖（Flask, pymodbus, pyserial, numpy, pytest）
├── README.md                             # 本说明文档
├── backend/
│   ├── communication/
│   │   ├── presens_modbus.py             # PreSens OXYBase 真实 Modbus RTU 驱动：CRC-16、CDAB 浮点/整数编解码、低字节优先 ASCII 解码、Read-Before-Write 初始化、14字原子块读取、只读握手测试
│   │   └── comm_manager.py               # 串口自动搜索（Linux 优先置顶 /dev/ttyPRESENS 与 /dev/ttyUSB*）、参数合法性校验、PySerial 实例构造、通信日志环形缓冲
│   ├── hardware/
│   │   └── relay_controller.py           # 树莓派 GPIO17 继电器驱动：封装 pinctrl，支持 active_low (op dl / ip pn) 与 active_high，断电释放串口、通电 5s 预热自动重连
│   ├── acquisition/
│   │   └── collector.py                  # 后台定时采集协调器：1s 循环采数 -> 温度校验 -> DO 五单位换算 -> SQLite 落库 -> 6类报警判定；提供 connect_device / disconnect_device / run_readonly_test
│   ├── services/
│   │   ├── do_converter.py               # 独立 DO 转换算法：mg/L -> ppm / mmol/L / μg/L，按 Benson-Krause(1984) 算 %SAT，% vol = %SAT × 20.95%；缺参严格返回 None ("不可用")
│   │   ├── temperature_service.py        # 温度有效性范围校验与 ℃/℉ 双向换算（不虚构缺失通道）
│   │   └── alarm_service.py              # 6 类报警（DO低/高、水温低/高、通信中断、数据超时）判定、回差恢复防抖与 SQLite alarm_events 持久化
│   ├── database/
│   │   └── db_manager.py                 # SQLite 初始化（WAL 模式）、measurement_data / alarm_events / app_settings 三表读写、NumPy 区间统计（均值/最值/标准差）与 UTF-8 BOM CSV 导出
│   └── api/
│       └── routes.py                     # Flask Blueprint 全部 14 个 REST API 路由
├── frontend/
│   ├── templates/index.html              # 深色工业仪器单页多视图 HTML5 模板（实时监测/历史数据/报警设置/设备通信 + 继电器开关/安全退出）
│   └── static/
│       ├── css/instrument.css            # 深色精密工业样式，含大屏流式缩放、全屏零滚动与 7 寸触摸屏 (1024×600/1280×800) 专属响应式断点
│       └── js/
│           ├── echarts-offline.js        # 无外网环境下的 Canvas 轻量级 ECharts 兼容兜底渲染引擎
│           └── monitor.js                # 前端 1s 轮询、ECharts 双曲线、本地时区清除曲线、历史查询/导出、串口测试、继电器开关与退出交互
├── scripts/
│   ├── install_rpi.sh                    # Raspberry Pi OS 64-bit 一键安装脚本（apt + venv + dialout + udev + systemd + 桌面图标）
│   ├── start_rpi.sh                      # 启动脚本（支持 --kiosk 全屏与自动避让运行中的 systemd 服务）
│   ├── oxygen-monitor.service            # systemd 开机自启守护服务模板（含 SupplementaryGroups=dialout gpio）
│   └── 99-presens-rs485.rules            # USB-RS485 固定设备名 udev 规则（/dev/ttyPRESENS）
├── tests/                                # 15 项单元测试与全链路集成测试（无需真实硬件即可跑通）
├── database/                             # 运行期自动生成 oxygen_monitor.db
└── logs/                                 # 运行期自动生成滚动日志 oxygen_monitor.log
```

### 5.3 核心算法与数据表说明

#### 1. DO 五单位换算（`do_converter.py`）
以探头直接输出的 `mg/L` 为基础单位：
- `ppm = mg_l`（淡水条件近似值）
- `mmol/L = mg_l / 31.998`
- `理论饱和浓度 C* (mg/L)`：按 **Benson & Krause (1984)** 方程，综合实时水体温度 `T (℃)`、环境气压 `P (hPa)`、盐度 `S (PSU)` 计算
- `%SAT = (mg_l / C*) × 100`
- `% vol = (%SAT / 100) × 20.95`
- **防虚构原则**：若 DO 或任一环境参数缺失/越界，`%SAT` 与 `% vol` 严格返回 `None`，前端显示 **`不可用`**。

#### 2. SQLite 数据表（`database/oxygen_monitor.db`）
- **`measurement_data`**：`id, timestamp, do_mg_l, water_temp_c, device_temp_c, ambient_pressure_hpa, salinity_psu, do_sat_percent, device_status, data_source, data_quality`
- **`alarm_events`**：`id, timestamp, alarm_type, severity, status, measured_value, threshold_value, message, data_source, resolved_at`
- **`app_settings`**：键值持久化 `serial_config`、`alarm_thresholds`、`acquisition_config`、`relay_config`

---

## 六、REST API 接口一览表（便于二次开发）

| 方法与路径 | 功能说明 |
|---|---|
| `GET /` | 渲染深色工业仪器主页面 |
| `GET /api/realtime` | 获取最新实时快照（DO 五单位、水温、光学诊断、环境参数、连接状态、活跃报警） |
| `GET /api/trend?window_sec=300&after_ts=...` | 获取实时趋势曲线点集（支持清除曲线后的起点过滤，自动归一化时区） |
| `GET /api/history?start_time=...&end_time=...` | 按时间范围查询历史记录 + NumPy 统计摘要 |
| `GET /api/history/export?...` | 导出 UTF-8 BOM 格式 CSV 报表 |
| `GET /api/alarms` | 查询活跃报警与历史报警流水 |
| `GET / POST /api/settings` | 读取 / 保存 6 类报警阈值与采集周期 |
| `GET /api/comm/ports` | 自动扫描操作系统串口列表（Linux 置顶 `/dev/ttyPRESENS`、`/dev/ttyUSB*`） |
| `GET / POST /api/comm/config` | 读取 / 保存串口参数并立即连接探头 |
| `POST /api/comm/disconnect` | 手动断开串口连接并暂停后台自动重连 |
| `POST /api/comm/test` | 持锁执行只读握手测试（已连接时自动临时让出串口，测试完自动恢复） |
| `GET /api/comm/logs` & `POST /api/comm/logs/clear` | 读取 / 清空通信日志终端 |
| `GET /api/relay/status` & `POST /api/relay/power` | 查询 / 控制 GPIO17 继电器通断电（`{"on": true/false, "trigger_mode": "active_low"|"active_high"}`） |
| `POST /api/system/exit` | 安全停止采集、释放串口并关闭本地全屏窗口 |

---

## 七、从零部署与日常运维手册

### 7.1 新树莓派一键部署（仅需 2 步）
1. 将整个 `oxygen_monitor_rpi4b` 文件夹拷贝到树莓派用户目录（如 `/home/brelor/oxygen_monitor_rpi4b`）。
2. 在树莓派终端运行：
   ```bash
   cd ~/oxygen_monitor_rpi4b
   bash scripts/install_rpi.sh
   sudo reboot
   ```
   安装脚本会自动完成：安装 ARM64 预编译 `numpy`/`pyserial` → 创建 `.venv` 安装 `Flask`/`pymodbus` → 添加 `dialout` 与 `gpio` 组权限 → 安装 udev 规则 → 注册并启用 `oxygen-monitor.service` 开机自启 → 创建桌面快捷方式 `OxygenMonitor.desktop`。

### 7.2 日常访问方式
- **树莓派 7 寸触摸屏**：双击桌面 **`OxygenMonitor.desktop`**（或终端执行 `bash scripts/start_rpi.sh --kiosk`），即以无边框全屏打开；点顶部 **`⏻ 退出`** 返回桌面。
- **同 Wi-Fi 手机 / 电脑浏览器**：打开 `http://<树莓派IP>:5050`（或 `http://<主机名>.local:5050`）；手机浏览器可点击“添加到主屏幕”像 App 一样使用。
- **外网 5G 远程查看**：可在树莓派和手机同时安装免费虚拟组网工具 **Tailscale**。

### 7.3 常用运维与测试命令
```bash
# 查看后台采集服务状态 / 重启 / 停止
sudo systemctl status oxygen-monitor.service
sudo systemctl restart oxygen-monitor.service
sudo systemctl stop oxygen-monitor.service

# 查看实时运行日志
journalctl -u oxygen-monitor.service -f

# 查看树莓派当前串口与 GPIO17 状态
ls -l /dev/ttyPRESENS /dev/ttyUSB* 2>/dev/null
pinctrl get 17

# 运行全部 15 项单元测试
cd ~/oxygen_monitor_rpi4b && ./.venv/bin/python -m pytest tests/ -v
```

---

## 八、新人常见问题排查（FAQ）

1. **串口搜索不到或提示权限不足（`PermissionError`）**
   - 确认 USB-RS485 插牢，运行 `ls -l /dev/ttyUSB*`；
   - 确认用户已在 `dialout` 组（`groups`），首次加入组需 `sudo reboot`；
   - 确认没有其他程序（如串口助手）占用了 `/dev/ttyUSB0`。
2. **为什么选 `/dev/ttyPRESENS` 报错 `No such file or directory`？**
   - `/dev/ttyPRESENS` 规则默认匹配 FTDI（`0403:6001`）芯片；若使用 Prolific PL2303 / CH340 芯片，直接在【设备通信】中选择 **`/dev/ttyUSB0`** 即可。
3. **点击【⚡ 探头已通电】按钮切换后继电器不动作？**
   - 检查树莓派服务是否具备 `gpio` 组权限（`/etc/systemd/system/oxygen-monitor.service` 中需包含 `SupplementaryGroups=dialout gpio`）；
   - 核对继电器跳线帽与触发模式：5V 低电平触发模块需用 `active_low`（本系统默认通过 `pinctrl set 17 ip pn` 高阻断开），高电平触发模块可调接口切为 `active_high`。
4. **修改 `index.html` 或 `instrument.css` 后页面没变？**
   - 后端已开启 `TEMPLATES_AUTO_RELOAD = True`，修改 HTML/CSS/JS 后在浏览器按 **`Ctrl + F5`** 强制刷新即可，无需重启服务；修改 `.py` 后端代码后执行 `sudo systemctl restart oxygen-monitor.service` 生效。
