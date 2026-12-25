/**
 * Oxygen Monitor V1.0 - 前端监测、曲线控制、历史查询、报警与通信管理脚本 (monitor.js)
 */
(function () {
    const UNAVAILABLE = "不可用";
    let activeView = "realtime";
    let trendPaused = false;
    let trendWindowSec = 300;
    let clearedAfterTs = "";

    let rtDoChart = null;
    let rtTempChart = null;
    let histDoChart = null;
    let histTempChart = null;

    // ------------------------------------------------------------------
    // 顶部本地时钟每秒刷新
    // ------------------------------------------------------------------
    function startLocalClock() {
        const updateClock = () => {
            const now = new Date();
            const pad = n => String(n).padStart(2, "0");
            document.getElementById("topCurrentClock").textContent =
                `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
        };
        updateClock();
        setInterval(updateClock, 1000);
    }

    // ------------------------------------------------------------------
    // 页面切换
    // ------------------------------------------------------------------
    function switchView(viewName) {
        activeView = viewName;
        document.querySelectorAll(".nav-tab").forEach(btn => {
            btn.classList.toggle("active", btn.dataset.view === viewName);
        });
        document.querySelectorAll(".view-section").forEach(sec => {
            sec.classList.toggle("active", sec.id === `view-${viewName}`);
        });

        if (viewName === "realtime") {
            setTimeout(() => {
                rtDoChart && rtDoChart.resize();
                rtTempChart && rtTempChart.resize();
            }, 50);
            pollRealtime();
            if (!trendPaused) pollTrend();
        } else if (viewName === "history") {
            if (!document.getElementById("histStart").value) {
                applyHistoryHours(1);
            } else {
                queryHistory();
            }
            setTimeout(() => {
                histDoChart && histDoChart.resize();
                histTempChart && histTempChart.resize();
            }, 50);
        } else if (viewName === "alarms") {
            loadSettingsForm();
            loadAlarms();
        } else if (viewName === "comm") {
            loadCommConfig();
            scanSerialPorts();
            loadCommLogs();
        }
    }
    window.switchView = switchView;

    // ------------------------------------------------------------------
    // ECharts 图表构建与渲染（DO 与 温度 分离绘图）
    // ------------------------------------------------------------------
    function initAllCharts() {
        if (!window.echarts) return;
        rtDoChart = echarts.init(document.getElementById("rtDoChart"));
        rtTempChart = echarts.init(document.getElementById("rtTempChart"));
        histDoChart = echarts.init(document.getElementById("histDoChart"));
        histTempChart = echarts.init(document.getElementById("histTempChart"));

        window.addEventListener("resize", () => {
            rtDoChart && rtDoChart.resize();
            rtTempChart && rtTempChart.resize();
            histDoChart && histDoChart.resize();
            histTempChart && histTempChart.resize();
        });
    }

    function makeDoChartOption(points, thresholds) {
        const times = points.map(p => (p.timestamp || "").replace("T", " ").slice(11, 19));
        const doData = points.map(p => p.do_mg_l);
        const markLines = [];
        if (thresholds && thresholds.do_low_mg_l != null) {
            markLines.push({
                yAxis: thresholds.do_low_mg_l,
                label: { formatter: `低报 ${thresholds.do_low_mg_l}`, color: "#ff5252" },
                lineStyle: { color: "#ff5252", type: "dashed" }
            });
        }
        if (thresholds && thresholds.do_high_mg_l != null) {
            markLines.push({
                yAxis: thresholds.do_high_mg_l,
                label: { formatter: `高报 ${thresholds.do_high_mg_l}`, color: "#ffb300" },
                lineStyle: { color: "#ffb300", type: "dashed" }
            });
        }

        return {
            backgroundColor: "transparent",
            tooltip: { trigger: "axis", backgroundColor: "#0a1220", borderColor: "#00e5ff", textStyle: { color: "#ecf3ff" } },
            legend: { top: 2, textStyle: { color: "#7f97b8" } },
            grid: { left: 52, right: 26, top: 36, bottom: 32 },
            xAxis: {
                type: "category",
                data: times,
                axisLine: { lineStyle: { color: "#273b5c" } },
                axisLabel: { color: "#7f97b8", fontSize: 11 }
            },
            yAxis: {
                type: "value",
                name: "mg/L",
                scale: true,
                nameTextStyle: { color: "#7f97b8" },
                splitLine: { lineStyle: { color: "rgba(127,151,184,0.12)" } },
                axisLabel: { color: "#7f97b8" }
            },
            series: [
                {
                    name: "DO 浓度 (mg/L)",
                    type: "line",
                    data: doData,
                    showSymbol: false,
                    smooth: true,
                    itemStyle: { color: "#00e5ff" },
                    lineStyle: { width: 2.3 },
                    markLine: markLines.length ? { silent: true, symbol: "none", data: markLines } : undefined
                }
            ]
        };
    }

    function makeTempChartOption(points) {
        const times = points.map(p => (p.timestamp || "").replace("T", " ").slice(11, 19));
        const waterData = points.map(p => p.water_temp_c);

        return {
            backgroundColor: "transparent",
            tooltip: { trigger: "axis", backgroundColor: "#0a1220", borderColor: "#00e676", textStyle: { color: "#ecf3ff" } },
            legend: { top: 2, textStyle: { color: "#7f97b8" } },
            grid: { left: 52, right: 26, top: 36, bottom: 32 },
            xAxis: {
                type: "category",
                data: times,
                axisLine: { lineStyle: { color: "#273b5c" } },
                axisLabel: { color: "#7f97b8", fontSize: 11 }
            },
            yAxis: {
                type: "value",
                name: "温度 (℃)",
                scale: true,
                nameTextStyle: { color: "#7f97b8" },
                splitLine: { lineStyle: { color: "rgba(127,151,184,0.12)" } },
                axisLabel: { color: "#7f97b8" }
            },
            series: [
                {
                    name: "水体温度 (℃)",
                    type: "line",
                    data: waterData,
                    showSymbol: false,
                    smooth: true,
                    itemStyle: { color: "#00e676" },
                    lineStyle: { width: 2.2 }
                }
            ]
        };
    }

    // ------------------------------------------------------------------
    // 1. 实时监测面板轮询
    // ------------------------------------------------------------------
    function setDigitText(id, text) {
        const el = document.getElementById(id);
        if (!el) return;
        el.textContent = text;
        el.classList.toggle("unavailable", text === UNAVAILABLE);
    }

    async function pollRealtime() {
        try {
            const resp = await fetch("/api/realtime");
            if (!resp.ok) return;
            const d = await resp.json();

            // 顶部状态栏（纯真实传感器模式）
            const modeBadge = document.getElementById("topRunModeBadge");
            const diag = d.probe_diagnostics || {};
            modeBadge.textContent = diag.serial_number
                ? `探头: ${diag.serial_number} (${diag.firmware_version || ""})`
                : "Modbus RTU 在线监测";
            modeBadge.className = "mode-badge real";

            const connEl = document.getElementById("topConnState");
            connEl.textContent = d.device_connected
                ? `已连接 (${d.serial_port || ""})`
                : `未连接 (${d.serial_port || "未选串口"})`;
            connEl.className = `st-val ${d.device_connected ? "ok" : "err"}`;

            const commEl = document.getElementById("topCommState");
            commEl.textContent = d.comm_status || (d.comm_ok ? "通信正常" : "通信中断");
            commEl.className = `st-val ${d.comm_ok ? "ok" : "err"}`;

            const upd = d.data_updated_at && d.data_updated_at !== UNAVAILABLE
                ? d.data_updated_at.replace("T", " ").slice(0, 19)
                : UNAVAILABLE;
            document.getElementById("topUpdatedClock").textContent = upd;

            // DO 五单位同时更新 (mg/L, % vol, ppm, mmol/L, %SAT)
            const disp = (d.do_units && d.do_units.display) || {};
            setDigitText("valDoMgL", disp.mg_l || UNAVAILABLE);
            setDigitText("valDoVolPct", disp.vol_percent || UNAVAILABLE);
            document.getElementById("unitDoVolPct").textContent =
                disp.vol_percent === UNAVAILABLE ? "" : "% vol";
            setDigitText("valDoPpm", disp.ppm || UNAVAILABLE);
            setDigitText("valDoMmolL", disp.mmol_l || UNAVAILABLE);
            setDigitText("valDoSat", disp.sat_percent || UNAVAILABLE);
            document.getElementById("unitDoSat").textContent =
                disp.sat_percent === UNAVAILABLE ? "" : "%";
            document.getElementById("hintDoSat").textContent =
                disp.sat_percent === UNAVAILABLE
                    ? "等待有效DO与环境参数"
                    : `理论饱和C*: ${d.do_units.theoretical_sat_mg_l} mg/L`;

            const doSrcTag = document.getElementById("doSourceTag");
            if (disp.mg_l === UNAVAILABLE) {
                doSrcTag.textContent = d.status_note || "未连接探头，请前往【设备通信】连接";
                doSrcTag.className = "source-chip na";
            } else {
                const ampTxt = diag.signal_amplitude_uv != null ? ` · 幅值 ${diag.signal_amplitude_uv}µV` : "";
                doSrcTag.textContent = `探头实测${ampTxt}`;
                doSrcTag.className = "source-chip real";
            }

            // 环境参考值
            const env = d.environment || {};
            document.getElementById("valPressure").textContent = env.ambient_pressure_display || UNAVAILABLE;
            document.getElementById("valSalinity").textContent = env.salinity_display || UNAVAILABLE;

            // 水体温度与探头光学状态更新
            const wt = (d.temperatures && d.temperatures.water) || {};
            setDigitText("valWaterTempC", wt.display_c || UNAVAILABLE);
            document.getElementById("unitWaterTempC").textContent = wt.valid ? "℃" : "";
            document.getElementById("valWaterTempF").textContent = wt.display_f || UNAVAILABLE;
            document.getElementById("unitWaterTempF").textContent = wt.valid ? "℉" : "";
            const wtTag = document.getElementById("waterTempTag");
            wtTag.textContent = wt.valid ? "探头 NTC 实测" : UNAVAILABLE;
            wtTag.className = `source-chip ${wt.valid ? "real" : "na"}`;

            const phaseEl = document.getElementById("valProbePhase");
            const ivEl = document.getElementById("valProbeInterval");
            if (phaseEl) {
                phaseEl.textContent = diag.phase_deg != null ? `${diag.phase_deg}°` : UNAVAILABLE;
            }
            if (ivEl) {
                ivEl.textContent = diag.interval_sec != null ? `/ ${diag.interval_sec}s` : "";
            }

            // 活跃报警提示
            const alarms = d.active_alarms || [];
            const pill = document.getElementById("navAlarmCount");
            const bar = document.getElementById("activeAlarmBar");
            if (alarms.length > 0) {
                pill.textContent = String(alarms.length);
                pill.classList.remove("hidden");
                bar.classList.remove("hidden");
                document.getElementById("activeAlarmBarList").textContent =
                    alarms.map(a => `[${a.alarm_type}] ${a.message}`).join("  |  ");
            } else {
                pill.classList.add("hidden");
                bar.classList.add("hidden");
            }
        } catch (err) {
            console.warn("实时轮询异常:", err);
        }
    }

    async function pollTrend() {
        if (trendPaused || !rtDoChart || !rtTempChart) return;
        try {
            const q = new URLSearchParams({ window_sec: String(trendWindowSec) });
            if (clearedAfterTs) q.set("after_ts", clearedAfterTs);
            const resp = await fetch(`/api/trend?${q.toString()}`);
            if (!resp.ok) return;
            const d = await resp.json();
            const pts = d.points || [];
            rtDoChart.setOption(makeDoChartOption(pts, d.thresholds), true);
            rtTempChart.setOption(makeTempChartOption(pts), true);
        } catch (err) {
            console.warn("趋势曲线更新异常:", err);
        }
    }

    // ------------------------------------------------------------------
    // 2. 历史查询与 CSV 导出
    // ------------------------------------------------------------------
    function toDatetimeLocal(dt) {
        const pad = n => String(n).padStart(2, "0");
        return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
    }

    function applyHistoryHours(hours) {
        const end = new Date();
        const start = new Date(end.getTime() - hours * 3600 * 1000);
        document.getElementById("histStart").value = toDatetimeLocal(start);
        document.getElementById("histEnd").value = toDatetimeLocal(end);
        queryHistory();
    }
    window.applyHistoryHours = applyHistoryHours;

    function buildHistoryParams() {
        const s = document.getElementById("histStart").value;
        const e = document.getElementById("histEnd").value;
        const p = new URLSearchParams();
        if (s) p.set("start_time", s.length === 16 ? s + ":00" : s);
        if (e) p.set("end_time", e.length === 16 ? e + ":59" : e);
        return p;
    }

    async function queryHistory() {
        const p = buildHistoryParams();
        p.set("limit", "1000");
        const resp = await fetch(`/api/history?${p.toString()}`);
        if (!resp.ok) return;
        const d = await resp.json();
        const st = d.statistics || {};
        const doSt = st.do_mg_l || {};
        const wtSt = st.water_temp_c || {};

        document.getElementById("sumCount").textContent = st.count ?? 0;
        document.getElementById("sumDoMean").textContent = doSt.mean != null ? `${doSt.mean.toFixed(2)} mg/L` : UNAVAILABLE;
        document.getElementById("sumDoMinMax").textContent =
            doSt.min != null ? `${doSt.min.toFixed(2)} / ${doSt.max.toFixed(2)}` : UNAVAILABLE;
        document.getElementById("sumDoStd").textContent = doSt.std != null ? doSt.std.toFixed(4) : UNAVAILABLE;
        document.getElementById("sumWaterMean").textContent = wtSt.mean != null ? `${wtSt.mean.toFixed(2)} ℃` : UNAVAILABLE;

        const rows = d.records || [];
        histDoChart && histDoChart.setOption(makeDoChartOption(rows, null), true);
        histTempChart && histTempChart.setOption(makeTempChartOption(rows), true);

        const tbody = document.getElementById("histTableBody");
        if (!rows.length) {
            tbody.innerHTML = '<tr><td colspan="12" class="empty-td">当前筛选时间范围内无测量记录</td></tr>';
            return;
        }
        const fmt = (v, dec) => (v !== null && v !== undefined ? Number(v).toFixed(dec) : UNAVAILABLE);
        tbody.innerHTML = [...rows].reverse().slice(0, 200).map(r => `
            <tr>
                <td class="mono">${r.id}</td>
                <td class="mono">${(r.timestamp || "").replace("T", " ").slice(0, 19)}</td>
                <td class="mono"><strong>${fmt(r.do_mg_l, 2)}</strong></td>
                <td class="mono">${fmt(r.do_vol_percent, 2)}</td>
                <td class="mono">${fmt(r.do_ppm, 2)}</td>
                <td class="mono">${fmt(r.do_mmol_l, 4)}</td>
                <td class="mono">${fmt(r.do_sat_percent, 1)}</td>
                <td class="mono">${fmt(r.water_temp_c, 2)}</td>
                <td class="mono">${fmt(r.ambient_pressure_hpa, 1)}</td>
                <td class="mono">${fmt(r.salinity_psu, 1)}</td>
                <td><span class="source-chip real">实测</span></td>
                <td>${r.data_quality} / ${r.device_status}</td>
            </tr>
        `).join("");
    }

    // ------------------------------------------------------------------
    // 3. 报警矩阵、事件流水与阈值保存
    // ------------------------------------------------------------------
    async function loadSettingsForm() {
        const resp = await fetch("/api/settings");
        if (!resp.ok) return;
        const cfg = await resp.json();
        const a = cfg.alarms || {};
        const acq = cfg.acquisition || {};

        document.getElementById("setDoLow").value = a.do_low_mg_l ?? 5.0;
        document.getElementById("setDoHigh").value = a.do_high_mg_l ?? 12.0;
        document.getElementById("setWtLow").value = a.water_temp_low_c ?? 15.0;
        document.getElementById("setWtHigh").value = a.water_temp_high_c ?? 32.0;
        document.getElementById("setTimeoutSec").value = a.data_timeout_sec ?? 15.0;
        document.getElementById("setSampleInterval").value = acq.sample_interval_sec ?? 1.0;
    }

    async function saveSettingsForm(ev) {
        ev.preventDefault();
        const fb = document.getElementById("settingsFeedback");
        fb.textContent = "保存中...";

        const payload = {
            alarms: {
                do_low_mg_l: Number(document.getElementById("setDoLow").value),
                do_high_mg_l: Number(document.getElementById("setDoHigh").value),
                water_temp_low_c: Number(document.getElementById("setWtLow").value),
                water_temp_high_c: Number(document.getElementById("setWtHigh").value),
                data_timeout_sec: Number(document.getElementById("setTimeoutSec").value)
            },
            acquisition: {
                sample_interval_sec: Number(document.getElementById("setSampleInterval").value)
            }
        };

        const resp = await fetch("/api/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const res = await resp.json();
        fb.textContent = res.message || (res.success ? "保存成功" : "保存失败");
        fb.style.color = res.success ? "#00e676" : "#ff5252";
        pollRealtime();
        loadAlarms();
    }

    async function loadAlarms() {
        const resp = await fetch("/api/alarms");
        if (!resp.ok) return;
        const d = await resp.json();
        const activeTypes = new Set((d.active_alarms || []).map(a => a.alarm_type));

        document.querySelectorAll(".matrix-card").forEach(card => {
            const isTrig = activeTypes.has(card.dataset.atype);
            card.classList.toggle("triggered", isTrig);
            card.querySelector("span").textContent = isTrig ? "告警触发中" : "正常";
        });

        const tbody = document.getElementById("alarmEventsBody");
        const events = d.events || [];
        if (!events.length) {
            tbody.innerHTML = '<tr><td colspan="8" class="empty-td">暂无报警事件记录</td></tr>';
            return;
        }
        tbody.innerHTML = events.map(e => `
            <tr>
                <td class="mono">${e.id}</td>
                <td class="mono">${(e.timestamp || "").replace("T", " ").slice(0, 19)}</td>
                <td class="mono">${e.resolved_at ? e.resolved_at.replace("T", " ").slice(0, 19) : "--"}</td>
                <td class="mono"><strong>${e.alarm_type}</strong></td>
                <td>${e.severity}</td>
                <td>${e.status === "ACTIVE" ? '<span class="st-val err">活跃中</span>' : '<span class="st-val ok">已恢复</span>'}</td>
                <td>${e.data_source}</td>
                <td>${e.message}</td>
            </tr>
        `).join("");
    }

    // ------------------------------------------------------------------
    // 4. 设备通信管理与连接测试
    // ------------------------------------------------------------------
    async function scanSerialPorts() {
        const resp = await fetch("/api/comm/ports");
        if (!resp.ok) return;
        const d = await resp.json();
        const sel = document.getElementById("commPortSelect");
        const manualEl = document.getElementById("commPortManual");
        const ports = d.ports || [];
        if (!ports.length) {
            sel.innerHTML = '<option value="">未检测到串口设备</option>';
        } else {
            sel.innerHTML = '<option value="">-- 请选择搜索到的串口 --</option>' +
                ports.map(p => `<option value="${p.port}">${p.port} — ${p.description}</option>`).join("");
            // 若当前尚未填写串口，自动高亮预选发现的 USB Serial 转换器（如 COM7）
            if (!manualEl.value.trim()) {
                const usbPort = ports.find(p => /ttyPRESENS|ttyUSB|ttyACM|USB|FTDI|CH340|CP210/i.test(p.port + " " + p.description + " " + p.hwid));
                if (usbPort) {
                    sel.value = usbPort.port;
                    manualEl.value = usbPort.port;
                }
            }
        }
        loadCommLogs();
    }

    async function loadCommConfig() {
        const resp = await fetch("/api/comm/config");
        if (!resp.ok) return;
        const d = await resp.json();
        const s = d.serial || {};
        document.getElementById("commPortManual").value = s.port || "";
        document.getElementById("commBaudrate").value = s.baudrate != null ? String(s.baudrate) : "19200";
        document.getElementById("commBytesize").value = s.bytesize != null ? String(s.bytesize) : "8";
        document.getElementById("commParity").value = s.parity || "N";
        document.getElementById("commStopbits").value = s.stopbits != null ? String(Number(s.stopbits)) : "2";
        document.getElementById("commSlaveId").value = s.slave_id != null ? s.slave_id : 1;
        document.getElementById("commTimeout").value = s.timeout_sec ?? 1.5;
    }

    function collectCommFormPayload() {
        const selectedPort = document.getElementById("commPortSelect").value.trim();
        const manualPort = document.getElementById("commPortManual").value.trim();
        return {
            port: manualPort || selectedPort,
            baudrate: document.getElementById("commBaudrate").value,
            bytesize: document.getElementById("commBytesize").value,
            parity: document.getElementById("commParity").value,
            stopbits: document.getElementById("commStopbits").value,
            slave_id: document.getElementById("commSlaveId").value,
            timeout_sec: document.getElementById("commTimeout").value,
            connect_now: true
        };
    }

    function renderCommLogs(logs) {
        const box = document.getElementById("commLogConsole");
        if (!logs || !logs.length) {
            box.innerHTML = '<div class="log-line INFO">暂无通信日志</div>';
            return;
        }
        box.innerHTML = logs.map(l =>
            `<div class="log-line ${l.level}">[${l.timestamp}] [${l.level}] ${l.message}</div>`
        ).join("");
        box.scrollTop = box.scrollHeight;
    }

    async function loadCommLogs() {
        const resp = await fetch("/api/comm/logs");
        if (!resp.ok) return;
        const d = await resp.json();
        renderCommLogs(d.logs || []);
    }

    // ------------------------------------------------------------------
    // 初始化绑定
    // ------------------------------------------------------------------
    document.addEventListener("DOMContentLoaded", () => {
        startLocalClock();
        initAllCharts();

        document.querySelectorAll(".nav-tab[data-view]").forEach(btn => {
            btn.addEventListener("click", () => switchView(btn.dataset.view));
        });

        // 实时曲线：暂停/继续
        document.getElementById("btnPauseResume").addEventListener("click", function () {
            trendPaused = !trendPaused;
            const st = document.getElementById("trendStateText");
            if (trendPaused) {
                this.textContent = "▶ 继续刷新";
                st.textContent = "⏸ 已暂停曲线刷新（后台仍持续存储）";
                st.classList.add("paused");
            } else {
                this.textContent = "⏸ 暂停刷新";
                st.textContent = "● 实时更新中";
                st.classList.remove("paused");
                pollTrend();
            }
        });

        // 实时曲线：清除当前显示曲线 & 恢复完整窗口
        function toLocalIsoWithOffset(dt) {
            const pad = n => String(n).padStart(2, "0");
            const offsetMin = -dt.getTimezoneOffset();
            const sign = offsetMin >= 0 ? "+" : "-";
            const absMin = Math.abs(offsetMin);
            const offH = pad(Math.floor(absMin / 60));
            const offM = pad(absMin % 60);
            return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}${sign}${offH}:${offM}`;
        }

        document.getElementById("btnClearTrend").addEventListener("click", () => {
            clearedAfterTs = toLocalIsoWithOffset(new Date(Date.now() + 1000));
            rtDoChart && rtDoChart.setOption(makeDoChartOption([], null), true);
            rtTempChart && rtTempChart.setOption(makeTempChartOption([]), true);
            document.getElementById("btnRestoreTrend").classList.remove("hidden");
        });

        document.getElementById("btnRestoreTrend").addEventListener("click", function () {
            clearedAfterTs = "";
            this.classList.add("hidden");
            pollTrend();
        });

        // 时间窗口选择
        document.querySelectorAll(".win-btn").forEach(btn => {
            btn.addEventListener("click", () => {
                document.querySelectorAll(".win-btn").forEach(b => b.classList.remove("active"));
                btn.classList.add("active");
                trendWindowSec = Number(btn.dataset.sec || 300);
                pollTrend();
            });
        });

        // 历史查询日期快捷联动
        document.getElementById("histQuickDate").addEventListener("change", function () {
            if (!this.value) return;
            document.getElementById("histStart").value = `${this.value}T00:00`;
            document.getElementById("histEnd").value = `${this.value}T23:59`;
            queryHistory();
        });
        document.getElementById("btnSearchHistory").addEventListener("click", queryHistory);
        document.getElementById("btnExportHistoryCsv").addEventListener("click", () => {
            const p = buildHistoryParams();
            window.location.href = `/api/history/export?${p.toString()}`;
        });

        // 报警与设置
        document.getElementById("settingsForm").addEventListener("submit", saveSettingsForm);
        document.getElementById("btnRefreshAlarms").addEventListener("click", loadAlarms);

        // 通信管理
        document.getElementById("commPortSelect").addEventListener("change", function () {
            if (this.value) document.getElementById("commPortManual").value = this.value;
        });
        document.getElementById("btnScanPorts").addEventListener("click", scanSerialPorts);
        document.getElementById("btnDisconnectComm").addEventListener("click", async () => {
            const fb = document.getElementById("commTestResult");
            const resp = await fetch("/api/comm/disconnect", { method: "POST" });
            const res = await resp.json();
            fb.textContent = res.message || "已断开";
            fb.style.color = "#ffb300";
            if (res.logs) renderCommLogs(res.logs);
            pollRealtime();
        });
        document.getElementById("btnSaveComm").addEventListener("click", async () => {
            const fb = document.getElementById("commTestResult");
            fb.textContent = "正在连接探头...";
            fb.style.color = "#00e5ff";
            const resp = await fetch("/api/comm/config", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(collectCommFormPayload())
            });
            const res = await resp.json();
            fb.textContent = res.message || "";
            fb.style.color = res.success ? "#00e676" : "#ff5252";
            if (res.logs) renderCommLogs(res.logs);
            else loadCommLogs();
            pollRealtime();
            pollTrend();
        });
        document.getElementById("btnTestConn").addEventListener("click", async () => {
            const fb = document.getElementById("commTestResult");
            fb.textContent = "正在测试端口...";
            fb.style.color = "#00e5ff";
            const resp = await fetch("/api/comm/test", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(collectCommFormPayload())
            });
            const res = await resp.json();
            fb.textContent = res.message || "";
            fb.style.color = res.success ? "#00e676" : "#ff5252";
            if (res.logs) renderCommLogs(res.logs);
        });
        document.getElementById("btnRefreshCommLogs").addEventListener("click", loadCommLogs);
        document.getElementById("btnClearCommLogs").addEventListener("click", async () => {
            const resp = await fetch("/api/comm/logs/clear", { method: "POST" });
            const res = await resp.json();
            renderCommLogs(res.logs || []);
        });

        const btnFs = document.getElementById("btnFullscreen");
        const resizeAllCharts = () => {
            rtDoChart && rtDoChart.resize();
            rtTempChart && rtTempChart.resize();
            histDoChart && histDoChart.resize();
            histTempChart && histTempChart.resize();
        };
        let resizeTimer = null;
        window.addEventListener("resize", () => {
            clearTimeout(resizeTimer);
            resizeTimer = setTimeout(() => {
                const isBrowserFs = Boolean(document.fullscreenElement) || (window.innerHeight >= screen.height - 2);
                document.body.classList.toggle("is-fullscreen", isBrowserFs);
                resizeAllCharts();
            }, 100);
        });
        if (btnFs) {
            const syncFsBtn = () => {
                const isFs = Boolean(document.fullscreenElement);
                document.body.classList.toggle("is-fullscreen", isFs);
                btnFs.textContent = isFs ? "✕ 退出全屏" : "⛶ 全屏";
                setTimeout(resizeAllCharts, 120);
            };
            btnFs.addEventListener("click", () => {
                if (!document.fullscreenElement) {
                    document.documentElement.requestFullscreen?.().catch(() => {});
                } else {
                    document.exitFullscreen?.().catch(() => {});
                }
            });
            document.addEventListener("fullscreenchange", syncFsBtn);
        }


        const btnRelay = document.getElementById("btnRelayPower");
        let relayPowered = true;
        async function refreshRelayStatus() {
            if (!btnRelay) return;
            try {
                const resp = await fetch("/api/relay/status");
                if (!resp.ok) return;
                const st = await resp.json();
                if (!st.supported) {
                    btnRelay.classList.add("hidden");
                    return;
                }
                btnRelay.classList.remove("hidden");
                relayPowered = Boolean(st.powered);
                btnRelay.classList.remove("on", "off", "warming");
                if (st.warming_up) {
                    btnRelay.textContent = "⚡ 探头预热中...";
                    btnRelay.classList.add("warming");
                } else if (relayPowered) {
                    btnRelay.textContent = "⚡ 探头已通电";
                    btnRelay.classList.add("on");
                } else {
                    btnRelay.textContent = "⚡ 探头已断电";
                    btnRelay.classList.add("off");
                }
            } catch (_) {}
        }
        if (btnRelay) {
            refreshRelayStatus();
            setInterval(refreshRelayStatus, 2500);
            btnRelay.addEventListener("click", async () => {
                const targetOn = !relayPowered;
                if (!targetOn && !window.confirm("确认通过继电器切断探头 12V 供电吗？")) return;
                btnRelay.disabled = true;
                try {
                    const resp = await fetch("/api/relay/power", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ on: targetOn })
                    });
                    const res = await resp.json();
                    await refreshRelayStatus();
                    pollRealtime();
                    if (!res.success && res.message) window.alert(res.message);
                } catch (err) {
                    console.warn("继电器控制异常:", err);
                } finally {
                    btnRelay.disabled = false;
                }
            });
        }

        const btnExit = document.getElementById("btnExitApp");
        if (btnExit) {
            btnExit.addEventListener("click", async () => {
                if (!window.confirm("确认安全退出 Oxygen Monitor 上位机软件吗？")) return;
                try {
                    await fetch("/api/system/exit", { method: "POST" });
                } catch (_) {}
                if (document.fullscreenElement) {
                    document.exitFullscreen?.().catch(() => {});
                }
                window.close();
                document.body.innerHTML =
                    '<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:#070b12;color:#ecf3ff;font-family:sans-serif;flex-direction:column;gap:12px;">' +
                    '<h2 style="color:#00e5ff;margin:0;">Oxygen Monitor V1.0 已安全退出</h2>' +
                    '<p style="color:#7f97b8;margin:0;">串口与采集服务已安全释放，现在可直接关闭此窗口。</p></div>';
            });
        }

        pollRealtime();
        pollTrend();

        setInterval(() => {
            pollRealtime();
            if (activeView === "realtime" && !trendPaused) {
                pollTrend();
            } else if (activeView === "alarms") {
                loadAlarms();
            }
        }, 1000);
    });
})();
