(function () {
    "use strict";

    var meta = document.getElementById("psd-meta");
    if (!meta) return;

    var API = meta.dataset.apiUrl;
    var DEFAULT_DATE = meta.dataset.defaultDate || "";
    var REPORTS_URL = meta.dataset.reportsUrl || "";

    var PAGE_SIZE = 8;
    var POLL_MS = 30000;

    var state = {
        machines: [],
        machineMap: new Map(),
        machineOrder: [],
        totalPlanned: 0,
        totalActual: 0,
        page: 1,
        filters: {
            date: "this_month",
            machineGroup: "default",
        },
        lastPayload: null,
    };

    var chart = null;
    var timer = null;
    var requestInProgress = false;

    var els = {};

    function qs() {
        var p = new URLSearchParams();
        p.set("date", state.filters.date);
        p.set("machine_group", state.filters.machineGroup);
        return p.toString();
    }

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtHHMM(decimalHours) {
        var h = Math.floor(decimalHours);
        var m = Math.round((decimalHours - h) * 60);
        if (m >= 60) {
            m -= 60;
            h += 1;
        }
        return String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0");
    }

    function fmtHuman(decimalHours) {
        var h = Math.floor(decimalHours);
        var m = Math.round((decimalHours - h) * 60);
        if (m >= 60) {
            m -= 60;
            h += 1;
        }
        var parts = [];
        if (h > 0) parts.push(h + " hour" + (h === 1 ? "" : "s"));
        if (m > 0 || parts.length === 0)
            parts.push(m + " minute" + (m === 1 ? "" : "s"));
        return parts.join(" ");
    }

    function showView(name) {
        if (!els.chartWrap) return;
        if (els.loading) els.loading.hidden = name !== "loading";
        if (els.empty) els.empty.hidden = name !== "empty";
        if (els.chartEl) els.chartEl.hidden = name !== "data";
    }

    function setStatus(stateKey, text) {
        if (!els.statusDot || !els.statusText) return;
        els.statusDot.className = "psd-live-dot " + stateKey;
        els.statusText.textContent = text;
    }

    function buildChartOptions(machines, totalPlanned, totalActual) {
        if (!machines || !machines.length) return null;

        var categories = machines.map(function (m) {
            return m.machine_name || m.machine_id;
        });
        var actualData = machines.map(function (m) {
            return Math.round(m.actual_hours * 100) / 100;
        });
        var plannedData = machines.map(function (m) {
            return Math.round(m.planned_hours * 100) / 100;
        });

        var tooltipFormatter = function () {
            var idx = this.point.index;
            var m = machines[idx];
            if (!m) return false;
            var actualStr = fmtHHMM(m.actual_hours);
            var actualHuman = fmtHuman(m.actual_hours);
            var plannedStr = fmtHHMM(m.planned_hours);
            var plannedHuman = fmtHuman(m.planned_hours);
            return (
                '<div style="padding:4px 2px;">' +
                '<div style="font-weight:700;font-size:0.85rem;margin-bottom:6px;color:#0f172a;">' +
                esc(m.machine_name || m.machine_id) +
                "</div>" +
                '<div style="display:flex;align-items:center;gap:6px;font-size:0.78rem;color:#92400e;">' +
                '<span style="width:10px;height:10px;border-radius:50%;background:#f59e0b;display:inline-block;flex-shrink:0;"></span>' +
                "Actual: " +
                actualHuman +
                " (" +
                actualStr +
                ")" +
                "</div>" +
                (plannedData[idx] > 0
                    ? '<div style="display:flex;align-items:center;gap:6px;font-size:0.78rem;color:#166534;margin-top:3px;">' +
                      '<span style="width:10px;height:10px;border-radius:50%;background:#10b981;display:inline-block;flex-shrink:0;"></span>' +
                      "Planned: " +
                      plannedHuman +
                      " (" +
                      plannedStr +
                      ")" +
                      "</div>"
                    : "") +
                "</div>"
            );
        };

        return {
            chart: {
                backgroundColor: "transparent",
                style: { fontFamily: "inherit" },
                type: "column",
                borderRadius: 4,
            },
            title: { text: null },
            credits: { enabled: false },
            legend: { enabled: false },
            tooltip: {
                useHTML: true,
                formatter: tooltipFormatter,
                backgroundColor: "#ffffff",
                borderColor: "#e2e8f0",
                borderRadius: 8,
                shadow: {
                    color: "rgba(0,0,0,0.08)",
                    offsetX: 0,
                    offsetY: 2,
                    width: 6,
                },
                style: { color: "#0f172a", fontSize: "0.78rem" },
            },
            xAxis: {
                categories: categories,
                labels: {
                    style: { fontSize: "10px", color: "#64748b" },
                    rotation: 0,
                },
                lineColor: "#e2e8f0",
                tickColor: "#e2e8f0",
            },
            yAxis: {
                title: {
                    text: "Production hours",
                    style: { fontSize: "10px", color: "#64748b" },
                },
                min: 0,
                gridLineColor: "#f1f5f9",
                labels: { style: { fontSize: "10px", color: "#64748b" } },
            },
            plotOptions: {
                column: {
                    borderRadius: 4,
                    dataLabels: {
                        enabled: true,
                        useHTML: true,
                        formatter: function () {
                            return (
                                '<span style="font-size:0.65rem;font-weight:700;color:#0f172a;">' +
                                fmtHHMM(this.y) +
                                "</span>"
                            );
                        },
                        y: -18,
                    },
                },
            },
            series: [
                {
                    name: "Actual Hours",
                    color: "#f59e0b",
                    data: actualData,
                },
                {
                    name: "Planned Hours",
                    color: "#10b981",
                    data: plannedData,
                },
            ],
        };
    }

    function renderPagination(total) {
        if (!els.pagination || !els.pageNumbers) return;
        var totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
        if (state.page > totalPages) state.page = totalPages;
        if (state.page < 1) state.page = 1;

        els.pagination.hidden = total <= PAGE_SIZE;
        els.pageNumbers.innerHTML = "";

        for (var i = 1; i <= totalPages; i++) {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className =
                "psd-page-btn" + (i === state.page ? " active" : "");
            btn.textContent = i;
            btn.setAttribute("aria-label", "Page " + i);
            btn.addEventListener("click", function () {
                state.page = parseInt(this.textContent, 10);
                renderCurrentPage();
            });
            els.pageNumbers.appendChild(btn);
        }
    }

    function renderMachineTable(machines) {
        if (!els.machineTableBody) return;
        els.machineTableBody.innerHTML = "";

        if (!machines.length) {
            els.machineTableBody.innerHTML =
                '<tr><td colspan="8" class="psd-empty">No machine data available</td></tr>';
            return;
        }

        var statusClass = {
            Running: "psd-status-running",
            Idle: "psd-status-idle",
            Interlock: "psd-status-interlock",
            Offline: "psd-status-offline",
            Setup: "psd-status-setup",
            Down: "psd-status-down",
        };

        machines.forEach(function (m) {
            var tr = document.createElement("tr");
            var sc = statusClass[m.status] || "psd-status-idle";
            var achievement = m.achievement_pct || 0;
            var achievementColor =
                achievement >= 100
                    ? "#166534"
                    : achievement > 0
                      ? "#92400e"
                      : "#991b1b";

            tr.innerHTML =
                "<td>" +
                esc(m.machine_name || m.machine_id || "—") +
                "</td>" +
                '<td><span class="psd-badge ' +
                sc +
                '">' +
                esc(m.status || "—") +
                "</span></td>" +
                "<td>" +
                (m.production_count || 0).toLocaleString() +
                "</td>" +
                "<td>" +
                (m.target_qty || 0).toLocaleString() +
                "</td>" +
                '<td style="font-weight:700;color:' +
                achievementColor +
                '">' +
                achievement.toFixed(1) +
                "%</td>" +
                "<td>" +
                fmtHHMM(m.actual_hours || 0) +
                "</td>" +
                "<td>" +
                fmtHHMM(m.planned_hours || 0) +
                "</td>" +
                "<td>" +
                esc(m.last_update || "—") +
                "</td>";

            els.machineTableBody.appendChild(tr);
        });
    }

    function renderCurrentPage() {
        var start = (state.page - 1) * PAGE_SIZE;
        var pageMachines = state.machineOrder.slice(start, start + PAGE_SIZE);
        var pageData = pageMachines
            .map(function (id) {
                return state.machineMap.get(id);
            })
            .filter(Boolean);

        if (!pageData.length) {
            showView("empty");
            if (els.chart) {
                els.chart.destroy();
                chart = null;
            }
            return;
        }

        var opts = buildChartOptions(
            pageData,
            state.totalPlanned,
            state.totalActual,
        );
        if (!opts) {
            showView("empty");
            return;
        }

        showView("data");
        if (chart) {
            chart.destroy();
            chart = null;
        }
        chart = Highcharts.chart("psd-chart", opts);

        if (els.plannedEl)
            els.plannedEl.textContent = state.totalPlanned.toFixed(2);
        if (els.actualEl)
            els.actualEl.textContent = state.totalActual.toFixed(2);
        renderPagination(state.machineOrder.length);
    }

    function processPayload(data) {
        if (!data || !data.ok) {
            showView("error");
            setStatus("off", "Data unavailable");
            return;
        }

        state.lastPayload = data;
        state.totalPlanned = data.total_planned_hours || 0;
        state.totalActual = data.total_actual_hours || 0;

        var newMap = new Map();
        var newOrder = [];
        (data.machines || []).forEach(function (m) {
            var id = m.machine_id || m.machine_name || Math.random().toString();
            newMap.set(id, m);
            if (!state.machineMap.has(id)) {
                newOrder.push(id);
            }
        });

        var changed = false;
        if (newMap.size !== state.machineMap.size) {
            changed = true;
        } else {
            newMap.forEach(function (m, id) {
                var prev = state.machineMap.get(id);
                if (
                    !prev ||
                    Math.abs((prev.actual_hours || 0) - (m.actual_hours || 0)) >
                        0.001
                ) {
                    changed = true;
                }
            });
        }

        state.machineMap = newMap;
        if (changed) {
            state.machineOrder = Array.from(newMap.keys());
            state.page = 1;
        }

        showView("data");
        setStatus("live", "Live");
        renderMachineTable(data.machines || []);
        renderCurrentPage();
    }

    function fetchData() {
        if (requestInProgress) return;
        requestInProgress = true;
        setStatus("updating", "Updating…");

        fetch(API + "?" + qs(), { credentials: "same-origin" })
            .then(function (res) {
                return res.json().then(function (d) {
                    return { ok: res.ok, data: d };
                });
            })
            .then(function (result) {
                if (!result.ok || !result.data || !result.data.ok) {
                    throw new Error(
                        result.data && result.data.error
                            ? result.data.error
                            : "Load failed",
                    );
                }
                processPayload(result.data);
            })
            .catch(function (err) {
                setStatus("off", "Data temporarily unavailable");
                if (!state.lastPayload) showView("error");
            })
            .finally(function () {
                requestInProgress = false;
                timer = setTimeout(poll, POLL_MS);
            });
    }

    function poll() {
        fetchData();
    }

    function stopPolling() {
        if (timer) {
            clearTimeout(timer);
            timer = null;
        }
        if (chart) {
            chart.destroy();
            chart = null;
        }
        requestInProgress = false;
    }

    function resetAndFetch() {
        state.page = 1;
        fetchData();
    }

    function escHtml(s) {
        var d = document.createElement("div");
        d.textContent = s == null ? "" : String(s);
        return d.innerHTML;
    }

    function downloadCSV() {
        var machines =
            state.lastPayload && state.lastPayload.machines
                ? state.lastPayload.machines
                : [];
        if (!machines.length) return;

        var now = new Date();
        var dateStr =
            now.getFullYear() +
            "-" +
            String(now.getMonth() + 1).padStart(2, "0") +
            "-" +
            String(now.getDate()).padStart(2, "0");
        var filename = "production_status_" + dateStr + ".csv";

        var headers = [
            "Machine ID",
            "Machine Name",
            "Planned Hours",
            "Actual Hours",
            "Date From",
            "Date To",
            "Machine Group",
        ];
        var rows = [headers];
        var from = "";
        var to = "";
        if (state.lastPayload && state.lastPayload.filters) {
            from = state.lastPayload.filters.from || "";
            to = state.lastPayload.filters.to || "";
        }
        machines.forEach(function (m) {
            rows.push([
                escHtml(m.machine_id || ""),
                escHtml(m.machine_name || ""),
                (m.planned_hours || 0).toFixed(2),
                (m.actual_hours || 0).toFixed(2),
                escHtml(from),
                escHtml(to),
                escHtml(state.filters.machineGroup),
            ]);
        });

        var csvContent = rows
            .map(function (r) {
                return r.join(",");
            })
            .join("\n");
        var blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
        var url = URL.createObjectURL(blob);
        var a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    }

    function downloadPNG() {
        if (!chart) return;
        try {
            var svg = chart.getSVGForExport({ type: "image/png" });
            var svgBlob = new Blob([svg], {
                type: "image/svg+xml;charset=utf-8",
            });
            var url = URL.createObjectURL(svgBlob);
            var img = new Image();
            img.onload = function () {
                var canvas = document.createElement("canvas");
                canvas.width = img.width || 800;
                canvas.height = img.height || 400;
                var ctx = canvas.getContext("2d");
                ctx.fillStyle = "#ffffff";
                ctx.fillRect(0, 0, canvas.width, canvas.height);
                ctx.drawImage(img, 0, 0);
                URL.revokeObjectURL(url);
                var pngUrl = canvas.toDataURL("image/png");
                var now = new Date();
                var dateStr =
                    now.getFullYear() +
                    "-" +
                    String(now.getMonth() + 1).padStart(2, "0") +
                    "-" +
                    String(now.getDate()).padStart(2, "0");
                var a = document.createElement("a");
                a.href = pngUrl;
                a.download = "production_status_" + dateStr + ".png";
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
            };
            img.onerror = function () {
                URL.revokeObjectURL(url);
            };
            img.src = url;
        } catch (e) {
            console.error("PNG export failed:", e);
        }
    }

    function toggleExportMenu() {
        if (!els.exportDropdown) return;
        var isOpen = els.exportDropdown.classList.contains("show");
        els.exportDropdown.classList.toggle("show", !isOpen);
        els.hamburger.setAttribute("aria-expanded", String(!isOpen));
    }

    function closeExportMenu() {
        if (!els.exportDropdown) return;
        els.exportDropdown.classList.remove("show");
        els.hamburger.setAttribute("aria-expanded", "false");
    }

    function init() {
        els = {
            date: document.getElementById("psd-date"),
            group: document.getElementById("psd-group"),
            reports: document.getElementById("psd-reports"),
            hamburger: document.getElementById("psd-hamburger"),
            exportDropdown: document.getElementById("psd-export-dropdown"),
            csvBtn: document.getElementById("psd-download-csv"),
            pngBtn: document.getElementById("psd-download-png"),
            error: document.getElementById("psd-error"),
            errorText: document.getElementById("psd-error-text"),
            retry: document.getElementById("psd-retry"),
            loading: document.getElementById("psd-loading"),
            empty: document.getElementById("psd-empty"),
            chartEl: document.getElementById("psd-chart"),
            chartWrap: document.getElementById("psd-chart-wrap"),
            plannedEl: document.getElementById("psd-planned"),
            actualEl: document.getElementById("psd-actual"),
            pagination: document.getElementById("psd-pagination"),
            pageNumbers: document.getElementById("psd-page-numbers"),
            prevBtn: document.getElementById("psd-prev"),
            nextBtn: document.getElementById("psd-next"),
            statusDot: document.querySelector(".psd-live-dot"),
            statusText: document.getElementById("psd-status-text"),
            machineTableBody: document.getElementById("psd-machine-table-body"),
        };

        if (els.date) els.date.value = state.filters.date;

        if (els.date) {
            els.date.addEventListener("change", function () {
                state.filters.date = els.date.value;
                resetAndFetch();
            });
        }
        if (els.group) {
            els.group.addEventListener("change", function () {
                state.filters.machineGroup = els.group.value;
                resetAndFetch();
            });
        }
        if (els.reports) {
            els.reports.addEventListener("click", function () {
                window.open(REPORTS_URL, "_blank");
            });
        }
        if (els.hamburger) {
            els.hamburger.addEventListener("click", function (e) {
                e.stopPropagation();
                toggleExportMenu();
            });
        }
        if (els.csvBtn) {
            els.csvBtn.addEventListener("click", function () {
                downloadCSV();
                closeExportMenu();
            });
        }
        if (els.pngBtn) {
            els.pngBtn.addEventListener("click", function () {
                downloadPNG();
                closeExportMenu();
            });
        }
        if (els.retry) {
            els.retry.addEventListener("click", function () {
                resetAndFetch();
            });
        }
        if (els.prevBtn) {
            els.prevBtn.addEventListener("click", function () {
                if (state.page > 1) {
                    state.page -= 1;
                    renderCurrentPage();
                }
            });
        }
        if (els.nextBtn) {
            els.nextBtn.addEventListener("click", function () {
                var totalPages = Math.max(
                    1,
                    Math.ceil(state.machineOrder.length / PAGE_SIZE),
                );
                if (state.page < totalPages) {
                    state.page += 1;
                    renderCurrentPage();
                }
            });
        }

        document.addEventListener("click", function (e) {
            if (
                els.exportDropdown &&
                !els.exportDropdown.contains(e.target) &&
                e.target !== els.hamburger
            ) {
                closeExportMenu();
            }
        });
        document.addEventListener("keydown", function (e) {
            if (e.key === "Escape") closeExportMenu();
        });

        resetAndFetch();
        timer = setTimeout(poll, POLL_MS);
    }

    window.addEventListener("beforeunload", stopPolling);
    window.addEventListener("pagehide", stopPolling);

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
