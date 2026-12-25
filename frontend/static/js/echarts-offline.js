/**
 * 离线 ECharts 兼容 Canvas 兜底引擎 (echarts-offline.js)
 * 当 Windows 主机处于完全离线内网且未缓存 echarts.min.js 时，
 * 自动提供 echarts.init / setOption / clear / resize 兼容绘图，保障曲线正常展示。
 */
(function () {
    if (window.echarts && typeof window.echarts.init === "function") {
        return;
    }

    class FallbackChart {
        constructor(dom) {
            this.dom = dom;
            this.canvas = document.createElement("canvas");
            this.dom.innerHTML = "";
            this.dom.appendChild(this.canvas);
            this.ctx = this.canvas.getContext("2d");
            this.option = null;
            this.resize();
        }

        clear() {
            this.option = null;
            this.ctx.clearRect(0, 0, this.width, this.height);
        }

        resize() {
            const rect = this.dom.getBoundingClientRect();
            const dpr = window.devicePixelRatio || 1;
            const w = Math.max(260, rect.width || 480);
            const h = Math.max(200, rect.height || 300);
            this.canvas.width = w * dpr;
            this.canvas.height = h * dpr;
            this.canvas.style.width = w + "px";
            this.canvas.style.height = h + "px";
            this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            this.width = w;
            this.height = h;
            if (this.option) this._draw();
        }

        setOption(opt) {
            this.option = opt;
            this._draw();
        }

        _draw() {
            const ctx = this.ctx;
            ctx.clearRect(0, 0, this.width, this.height);
            if (!this.option) return;

            const series = this.option.series || [];
            const xAxis = Array.isArray(this.option.xAxis) ? this.option.xAxis[0] : (this.option.xAxis || {});
            const xData = xAxis.data || [];
            const padL = 50, padR = 24, padT = 30, padB = 32;
            const pw = Math.max(60, this.width - padL - padR);
            const ph = Math.max(60, this.height - padT - padB);

            if (!xData.length) {
                ctx.fillStyle = "#7f97b8";
                ctx.font = "13px Segoe UI, sans-serif";
                ctx.textAlign = "center";
                ctx.fillText("等待趋势曲线数据...", this.width / 2, this.height / 2);
                return;
            }

            let vals = [];
            series.forEach(s => {
                (s.data || []).forEach(v => {
                    if (v !== null && v !== undefined && !isNaN(v)) vals.push(Number(v));
                });
            });
            let minY = vals.length ? Math.min(...vals) : 0;
            let maxY = vals.length ? Math.max(...vals) : 10;
            const span = Math.max(0.6, maxY - minY);
            minY -= span * 0.2;
            maxY += span * 0.2;

            ctx.strokeStyle = "rgba(127, 151, 184, 0.16)";
            ctx.fillStyle = "#7f97b8";
            ctx.font = "11px Consolas, monospace";
            for (let i = 0; i <= 4; i++) {
                const y = padT + (ph * i) / 4;
                const val = maxY - ((maxY - minY) * i) / 4;
                ctx.beginPath();
                ctx.moveTo(padL, y);
                ctx.lineTo(padL + pw, y);
                ctx.stroke();
                ctx.textAlign = "right";
                ctx.fillText(val.toFixed(2), padL - 6, y + 4);
            }

            const ticks = Math.min(5, xData.length);
            ctx.textAlign = "center";
            for (let i = 0; i < ticks; i++) {
                const idx = Math.floor((i * (xData.length - 1)) / Math.max(1, ticks - 1));
                const x = padL + (pw * idx) / Math.max(1, xData.length - 1);
                ctx.fillText(String(xData[idx]).slice(-8), x, padT + ph + 18);
            }

            const palette = ["#00e5ff", "#00e676", "#b388ff", "#ffb300"];
            series.forEach((s, idx) => {
                const color = (s.itemStyle && s.itemStyle.color) || palette[idx % palette.length];
                ctx.strokeStyle = color;
                ctx.lineWidth = 2;
                ctx.beginPath();
                let penDown = false;
                (s.data || []).forEach((v, i) => {
                    if (v === null || v === undefined || isNaN(v)) {
                        penDown = false;
                        return;
                    }
                    const x = padL + (pw * i) / Math.max(1, xData.length - 1);
                    const y = padT + ph * (1 - (Number(v) - minY) / (maxY - minY));
                    if (!penDown) {
                        ctx.moveTo(x, y);
                        penDown = true;
                    } else {
                        ctx.lineTo(x, y);
                    }
                });
                ctx.stroke();

                // 图例
                ctx.fillStyle = color;
                ctx.textAlign = "left";
                ctx.fillText(`● ${s.name || ""}`, padL + idx * 140, 16);
            });
        }
    }

    window.echarts = {
        init: function (dom) {
            return new FallbackChart(dom);
        }
    };
})();
