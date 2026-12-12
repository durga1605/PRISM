(function () {
    "use strict";

    const root = document.getElementById("plcDashboard");
    if (!root) return;

    const ns = "http://www.w3.org/2000/svg";
    const form = document.getElementById("plcFilters");
    const statusNode = document.getElementById("plcRefreshStatus");
    const loadingOverlay = document.getElementById("plcLoadingOverlay");

    function showDashboardLoader() {
        if (loadingOverlay) {
            loadingOverlay.hidden = false;
        }
    }

    function hideDashboardLoader() {
        if (loadingOverlay) {
            loadingOverlay.hidden = true;
        }
    }
    let dashboard = readDashboard();

    function readDashboard() {
        const node = document.getElementById("plc-dashboard-data");
        if (!node) return {};
        try {
            return JSON.parse(node.textContent);
        } catch (error) {
            return {};
        }
    }

    function text(id, value) {
        const node = document.getElementById(id);
        if (node)
            node.textContent =
                value == null || value === "" ? "0" : String(value);
    }

    function numberValue(value) {
        if (value == null || value === "") return null;
        const number = Number(value);
        return Number.isFinite(number) ? number : null;
    }

    function svg(name, attrs, parent, value) {
        const node = document.createElementNS(ns, name);
        Object.keys(attrs || {}).forEach(function (key) {
            node.setAttribute(key, String(attrs[key]));
        });
        if (value != null) node.textContent = String(value);
        if (parent) parent.appendChild(node);
        return node;
    }

    function clear(node) {
        while (node && node.firstChild) node.removeChild(node.firstChild);
    }

    function renderOee() {
        const oee = dashboard.oee || {};
        const value = numberValue(oee.oee);
        text("plcOeeValue", value == null ? "0%" : Math.round(value) + "%");
        text(
            "plcAvailability",
            oee.availability == null ? "0%" : oee.availability + "%",
        );
        text(
            "plcPerformance",
            oee.performance == null ? "0%" : oee.performance + "%",
        );
        text("plcQuality", oee.quality == null ? "0%" : oee.quality + "%");
    }

    function renderProduction() {
        const production = dashboard.production_summary || {};
        text("plcTotalOutput", production.total_output);
        text("plcFinishedTray", production.finished_tray);
        text("plcTrayQty", production.tray_quantity);
    }

    function renderMachines() {
        const grid = document.getElementById("plcMachineGrid");
        clear(grid);
        const cards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
        text(
            "plcMachineCount",
            cards.length + " machine" + (cards.length === 1 ? "" : "s"),
        );
        cards.forEach(function (card) {
            const article = document.createElement("article");
            article.className = "plc-card plc-machine-card";
            const stateClass = card.status_class || "idle";
            article.innerHTML =
                '<div class="plc-machine-head"><span class="plc-machine-icon"><i class="bi bi-gear-fill"></i></span>' +
                "<div><h3>" +
                escapeHtml(card.machine_name) +
                "</h3>" +
                '<span class="plc-state ' +
                escapeHtml(stateClass) +
                '"><i></i>' +
                escapeHtml(card.state || "Idle") +
                "</span></div></div>" +
                '<div class="plc-status-list">' +
                statusItem("Busy", card.busy, "busy") +
                statusItem("Error", card.error, "error") +
                statusItem("E-Stop", card.estop, "error") +
                statusItem("Job Completed", card.job_completed, "completed") +
                "</div>" +
                '<div class="plc-machine-time"><span>Running Timer</span><strong>' +
                timerText(card.running_seconds, card.running_timer) +
                "</strong></div>" +
                '<div class="plc-machine-time"><span>Loading / Unloading</span><strong>' +
                timerText(
                    card.loading_unloading_seconds,
                    card.loading_unloading_duration,
                ) +
                "</strong></div>";
            grid.appendChild(article);
        });
        if (!cards.length) {
            const empty = document.createElement("p");
            empty.className = "plc-empty";
            empty.textContent = "No PLC machines available.";
            grid.appendChild(empty);
        }
    }

    function escapeHtml(value) {
        const node = document.createElement("span");
        node.textContent = value == null ? "" : String(value);
        return node.innerHTML;
    }

    function statusItem(label, value, kind) {
        const active = value === true;
        return (
            "<div><span>" +
            escapeHtml(label) +
            '</span><strong class="' +
            kind +
            (active ? " active" : "") +
            '"><i></i>' +
            (value == null ? "NO" : active ? "ON" : "OFF") +
            "</strong></div>"
        );
    }

    function timerText(seconds, raw) {
        if (seconds == null || seconds === "") {
            if (raw != null && String(raw).trim() !== "")
                return escapeHtml(raw);
            return "0";
        }
        const number = Number(seconds);
        if (Number.isFinite(number) && number >= 0)
            return number.toFixed(number % 1 ? 2 : 0) + " sec";
        if (raw != null && String(raw).trim() !== "") return escapeHtml(raw);
        return "0";
    }

    function renderTable(id, rows) {
        const body = document.getElementById(id);
        clear(body);
        (rows || []).forEach(function (row) {
            const tr = document.createElement("tr");
            tr.innerHTML =
                "<td>" +
                escapeHtml(row.shift) +
                "</td><td>" +
                (row.tray == null ? "0" : escapeHtml(row.tray)) +
                "</td><td>" +
                (row.output == null ? "0" : escapeHtml(row.output)) +
                "</td>";
            body.appendChild(tr);
        });
        if (!rows || !rows.length) {
            const tr = document.createElement("tr");
            tr.innerHTML = '<td colspan="3">0</td>';
            body.appendChild(tr);
        }
    }

    function renderCobot() {
        const host = document.getElementById("plcCobotOperations");
        clear(host);
        const operations =
            (dashboard.cobot_cycle && dashboard.cobot_cycle.operations) || {};
        const values = Object.keys(operations)
            .map(function (key) {
                return numberValue(operations[key].value);
            })
            .filter(function (value) {
                return value != null;
            });
        const max = Math.max.apply(null, values.concat([1]));
        const average = numberValue(
            dashboard.cobot_cycle && dashboard.cobot_cycle.average,
        );
        text(
            "plcCobotAverage",
            average == null ? "0" : average.toFixed(2) + " sec",
        );
        Object.keys(operations).forEach(function (key) {
            const operation = operations[key];
            const value = numberValue(operation.value);
            const level = value == null ? 0 : Math.ceil((value / max) * 4) * 25;
            const row = document.createElement("div");
            row.className = "plc-operation";
            row.innerHTML =
                "<span>" +
                escapeHtml(operation.label) +
                "</span><strong>" +
                (value == null
                    ? "0"
                    : value.toFixed(value % 1 ? 2 : 0) + " sec") +
                '</strong><div><i class="plc-level-' +
                level +
                '"></i></div>';
            host.appendChild(row);
        });
    }

    function renderTimers() {
        const host = document.getElementById("plcTimersList");
        clear(host);
        const cards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
        cards.forEach(function (card) {
            const row = document.createElement("div");
            row.className = "plc-timer-row";
            row.innerHTML =
                '<span><i class="bi bi-hourglass-split"></i>' +
                escapeHtml(card.machine_name) +
                ' Running Timer</span><strong class="plc-timer-value">' +
                timerText(card.running_seconds, card.running_timer) +
                "</strong>";
            host.appendChild(row);
        });
        if (!cards.length) {
            const row = document.createElement("div");
            row.className = "plc-timer-row";
            row.textContent = "No machine timer data";
            host.appendChild(row);
        }
    }

    function renderKeyMetrics() {
        const host = document.getElementById("plcKeyMetrics");
        clear(host);
        const summary = dashboard.production_summary || {};
        [
            ["Total Output Qty (A+B+C)", summary.total_output],
            ["Finished Job on Output Tray", summary.finished_tray],
            ["Tray Qty (A+B+C)", summary.tray_quantity],
        ].forEach(function (metric) {
            const row = document.createElement("div");
            row.className = "plc-key-metric-row";
            row.innerHTML =
                '<i class="bi bi-check-circle-fill plc-key-metric-check"></i><span class="plc-key-metric-label">' +
                escapeHtml(metric[0]) +
                "</span><strong>" +
                (metric[1] == null ? "0" : escapeHtml(metric[1])) +
                "</strong>";
            host.appendChild(row);
        });
    }

    function renderCycleTable() {
        const body = document.getElementById("plcCycleTable");
        clear(body);
        const rows = dashboard.machine_cycle_rows || [];
        rows.forEach(function (row) {
            const tr = document.createElement("tr");
            tr.innerHTML =
                "<td>" + escapeHtml(row.machine_name) + "</td><td>0</td>";
            body.appendChild(tr);
        });
        if (!rows.length) {
            const tr = document.createElement("tr");
            tr.innerHTML = '<td colspan="2">0</td>';
            body.appendChild(tr);
        }
    }

    function renderSignals() {
        const host = document.getElementById("plcSignalGrid");
        clear(host);
        const signals = dashboard.plc_signals || {};
        [
            ["Tray Plan", signals.tray_plan],
            ["Shift Active", signals.shift_active],
            ["Cobot Auto Mode", signals.cobot_auto],
            ["Cobot Error Mode", signals.cobot_error],
        ].forEach(function (item) {
            const div = document.createElement("div");
            const value = item[1];
            div.innerHTML =
                "<span>" +
                escapeHtml(item[0]) +
                '</span><strong class="' +
                (value === true ? "on" : value === false ? "off" : "na") +
                '">' +
                (value == null ? "NO" : value ? "ON" : "OFF") +
                "</strong>";
            host.appendChild(div);
        });
    }

    function renderBarChart() {
        const svgNode = document.getElementById("plcShiftBarChart");
        clear(svgNode);
        const chart = dashboard.shift_chart || { labels: [], values: [] };
        const values = chart.values || [];
        const max = Math.max(
            1,
            ...values.map(function (value) {
                return Number(value) || 0;
            }),
        );
        const left = 55,
            right = 590,
            top = 20,
            bottom = 220;
        for (let tick = 0; tick <= 4; tick++) {
            const y = bottom - (tick / 4) * (bottom - top);
            svgNodeAppend(svgNode, "line", {
                x1: left,
                y1: y,
                x2: right,
                y2: y,
                class: "plc-grid",
            });
            svgNodeAppend(
                svgNode,
                "text",
                {
                    x: left - 8,
                    y: y + 4,
                    "text-anchor": "end",
                    class: "plc-axis",
                },
                Math.round((max * tick) / 4),
            );
        }
        const colors = ["#1764c6", "#12834b", "#7357c7"];
        values.forEach(function (value, index) {
            const width = 110,
                x = 105 + index * 170;
            const height = ((Number(value) || 0) / max) * (bottom - top);
            svgNodeAppend(svgNode, "rect", {
                x: x,
                y: bottom - height,
                width: width,
                height: height,
                rx: 4,
                fill: colors[index],
            });
            svgNodeAppend(
                svgNode,
                "text",
                {
                    x: x + width / 2,
                    y: bottom - height - 8,
                    "text-anchor": "middle",
                    class: "plc-chart-value",
                },
                value,
            );
            svgNodeAppend(
                svgNode,
                "text",
                {
                    x: x + width / 2,
                    y: 242,
                    "text-anchor": "middle",
                    class: "plc-axis",
                },
                (chart.labels || [])[index] || "",
            );
        });
    }

    function svgNodeAppend(parent, name, attrs, value) {
        return svg(name, attrs, parent, value);
    }

    function renderDonut() {
        const node = document.getElementById("plcShiftDonut");
        clear(node);
        const chart = dashboard.shift_chart || { values: [] };
        const values = (chart.values || []).map(function (value) {
            return Number(value) || 0;
        });
        const total = values.reduce(function (sum, value) {
            return sum + value;
        }, 0);
        const cx = 130,
            cy = 130,
            radius = 78,
            circumference = 2 * Math.PI * radius;
        const legend = document.getElementById("plcShiftLegend");
        clear(legend);
        svgNodeAppend(node, "circle", {
            cx: cx,
            cy: cy,
            r: radius,
            class: "plc-donut-track",
        });
        let offset = 0;
        const colors = ["#1764c6", "#12834b", "#7357c7"];
        const labels = chart.labels || ["Shift A", "Shift B", "Shift C"];
        values.forEach(function (value, index) {
            const portion = total ? value / total : 0;
            svgNodeAppend(node, "circle", {
                cx: cx,
                cy: cy,
                r: radius,
                class: "plc-donut-part",
                stroke: colors[index],
                "stroke-dasharray":
                    circumference * portion + " " + circumference,
                "stroke-dashoffset": -offset,
                transform: "rotate(-90 " + cx + " " + cy + ")",
                "stroke-width": 22,
            });
            offset += circumference * portion;
            const item = document.createElement("div");
            item.innerHTML =
                '<i class="plc-shift-color-' +
                index +
                '"></i><span>' +
                escapeHtml(labels[index] || "Shift " + (index + 1)) +
                "</span><strong>" +
                value +
                " (" +
                (total ? ((value / total) * 100).toFixed(1) : "0.0") +
                "%)</strong>";
            legend.appendChild(item);
        });
        svgNodeAppend(
            node,
            "text",
            {
                x: cx,
                y: 124,
                "text-anchor": "middle",
                class: "plc-donut-total",
            },
            total,
        );
        svgNodeAppend(
            node,
            "text",
            {
                x: cx,
                y: 146,
                "text-anchor": "middle",
                class: "plc-donut-label",
            },
            "TOTAL",
        );
    }

    function renderAll() {
        renderOee();
        renderProduction();
        renderMachines();
        renderCobot();
        renderTable("plcCurrentTable", dashboard.current_shift_table);
        renderTable("plcPreviousTable", dashboard.previous_shift_table);
        renderCycleTable();
        renderSignals();
        renderTimers();
        renderKeyMetrics();
        renderBarChart();
        renderDonut();
        text("plcUpdatedAt", dashboard.last_update);
    }

    function formatLocalDate(date) {
        const year = date.getFullYear();
        const month = String(date.getMonth() + 1).padStart(2, "0");
        const day = String(date.getDate()).padStart(2, "0");

        return `${year}-${month}-${day}`;
    }

    function setPeriod(period) {
        const dateInput = document.getElementById("plcBusinessDate");
        const startInput = document.getElementById("plcStartDate");
        const endInput = document.getElementById("plcEndDate");
        const singleDateField = document.getElementById("plcSingleDateField");
        const customDateRange = document.getElementById("plcCustomDateRange");

        const today = new Date();
        today.setHours(12, 0, 0, 0);

        let start = new Date(today);
        let end = new Date(today);

        switch (period) {
            case "shift":
            case "today":
                break;

            case "yesterday":
                start.setDate(start.getDate() - 1);
                end = new Date(start);
                break;

            case "7days":
                start.setDate(start.getDate() - 6);
                break;

            case "month":
                start = new Date(today.getFullYear(), today.getMonth(), 1, 12);
                break;

            case "year":
                start = new Date(today.getFullYear(), 0, 1, 12);
                break;

            case "custom":
                startInput.value = dateInput.value || formatLocalDate(today);
                endInput.value = endInput.value || startInput.value;
                endInput.min = startInput.value;
                singleDateField.hidden = true;
                customDateRange.hidden = false;
                document
                    .querySelectorAll(".plc-periods button")
                    .forEach((button) => {
                        button.classList.toggle(
                            "active",
                            button.dataset.period === period,
                        );
                    });
                return;
        }

        const startDate = formatLocalDate(start);
        const endDate = formatLocalDate(end);

        // Keep all date fields synchronized.
        dateInput.value = startDate;
        startInput.value = startDate;
        endInput.value = endDate;

        singleDateField.hidden = false;
        customDateRange.hidden = true;

        document.querySelectorAll(".plc-periods button").forEach((button) => {
            button.classList.toggle("active", button.dataset.period === period);
        });

        form.requestSubmit();
    }

    document.querySelectorAll(".plc-periods button").forEach(function (button) {
        button.addEventListener("click", function () {
            setPeriod(button.dataset.period);
        });
    });

    document
        .getElementById("plcBusinessDate")
        .addEventListener("change", function (event) {
            const date = event.currentTarget.value;
            document.getElementById("plcStartDate").value = date;
            document.getElementById("plcEndDate").value = date;
            document
                .querySelectorAll(".plc-periods button")
                .forEach((button) => button.classList.remove("active"));
        });

    document
        .getElementById("plcStartDate")
        .addEventListener("change", function () {
            document.getElementById("plcBusinessDate").value = this.value;
            const endInput = document.getElementById("plcEndDate");
            endInput.min = this.value;
            if (endInput.value && endInput.value < this.value) {
                endInput.value = this.value;
            }
        });

    document
        .getElementById("plcEndDate")
        .addEventListener("change", function () {
            const startDate = document.getElementById("plcStartDate").value;
            this.min = startDate;
            if (this.value && this.value < startDate) {
                this.value = startDate;
            }
        });

    form.addEventListener("submit", async function (event) {
        event.preventDefault();

        const dateInput = document.getElementById("plcBusinessDate");
        const startInput = document.getElementById("plcStartDate");
        const endInput = document.getElementById("plcEndDate");

        const isCustomRange =
            !document.getElementById("plcCustomDateRange").hidden;
        const startDate = isCustomRange ? startInput.value : dateInput.value;
        const endDate = isCustomRange ? endInput.value : startDate;

        if (!startDate || !endDate) {
            statusNode.textContent = "Please select a valid date.";
            return;
        }

        if (startDate > endDate) {
            statusNode.textContent =
                "End date cannot be earlier than start date.";
            return;
        }

        const params = new URLSearchParams();

        // Backend expects date as the beginning of the range.
        params.set("date", startDate);
        params.set("end_date", endDate);

        params.set(
            "machine",
            document.getElementById("plcMachine").value || "__all__",
        );

        params.set("shift", document.getElementById("plcShift").value || "all");

        showDashboardLoader();
        statusNode.textContent = "Loading PLC data...";

        try {
            const response = await fetch(
                root.dataset.apiUrl + "?" + params.toString(),
                {
                    headers: {
                        Accept: "application/json",
                    },
                    cache: "no-store",
                },
            );

            const payload = await response.json();

            if (!response.ok || !payload.success) {
                throw new Error(
                    payload.error || "Could not load PLC snapshot data.",
                );
            }

            dashboard = payload.dashboard;

            renderAll();

            statusNode.textContent = "Live updates every 15 seconds";
        } catch (error) {
            statusNode.textContent = error.message;
        } finally {
            // Hide loading animation
            hideDashboardLoader();
        }
    });
    renderAll();
    window.setInterval(
        function () {
            if (!document.hidden) form.requestSubmit();
        },
        Math.max(5000, Number(root.dataset.refreshMs) || 15000),
    );
})();
