(function () {
    "use strict";

    const root = document.getElementById("plcDashboard");
    if (!root) return;

    const form = document.getElementById("plcFilters");
    const dashboardContent = document.getElementById("plcDashboardContent");
    const statusNode = document.getElementById("plcRefreshStatus");
    const machineSelect = document.getElementById("plcMachine");
    const shiftSelect = document.getElementById("plcShift");
    const shiftField = document.getElementById("plcShiftField");
    const dateFields = document.getElementById("plcCustomDateRange");
    const startDate = document.getElementById("plcStartDate");
    const endDate = document.getElementById("plcEndDate");
    const chartCanvas = document.getElementById("plcProductionChart");
    const chartEmpty = document.getElementById("plcChartEmpty");
    const extraDetails = document.querySelector(".plc-extra-details");

    const shellDashboard = readDashboard();
    let dashboard = JSON.parse(JSON.stringify(shellDashboard || {}));
    let productionChart = null;
    let shiftBarChart = null;
    let shiftDonutChart = null;
    let activePeriod = root.dataset.period || dashboard.period || "current";

    function readDashboard() {
        const node = document.getElementById("plc-dashboard-data");
        if (!node) {
            return {};
        }
        return JSON.parse(node.textContent || "{}");
    }

    function byId(id) {
        return document.getElementById(id);
    }

    function setText(id, value, fallback) {
        const node = byId(id);
        if (!node) return;
        node.textContent =
            value == null || value === "" ? fallback || "N/A" : String(value);
    }

    function escapeHtml(value) {
        const node = document.createElement("span");
        node.textContent = value == null ? "" : String(value);
        return node.innerHTML;
    }

    function formatCount(value) {
        if (value == null || value === "") return "N/A";

        const number = Number(value);
        if (!Number.isFinite(number)) return "N/A";

        return new Intl.NumberFormat("en-IN", {
            maximumFractionDigits: 2,
        }).format(number);
    }

    function formatDuration(seconds) {
        if (seconds == null || seconds === "" || Number(seconds) === 0) {
            return "";
        }

        const value = Number(seconds);
        if (!Number.isFinite(value) || value < 0) return "";

        if (value < 60) {
            return value.toFixed(value % 1 ? 2 : 0) + " sec";
        }

        const wholeSeconds = Math.floor(value);
        const hours = Math.floor(wholeSeconds / 3600);
        const minutes = Math.floor((wholeSeconds % 3600) / 60);
        const remainder = wholeSeconds % 60;

        if (hours) return hours + "h " + minutes + "m";
        return minutes + "m " + remainder + "s";
    }

    function formatTimer(seconds, raw) {
        if (seconds != null) return formatDuration(seconds);
        if (raw != null && String(raw).trim() !== "") {
            return String(raw);
        }
        return "N/A";
    }

    function formatDate(date) {
        const year = date.getFullYear();
        const month = String(date.getMonth() + 1).padStart(2, "0");
        const day = String(date.getDate()).padStart(2, "0");
        return year + "-" + month + "-" + day;
    }

    function plantToday() {
        const parts = new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Kolkata",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
        }).formatToParts(new Date());
        const values = {};
        parts.forEach(function (part) {
            if (part.type !== "literal") values[part.type] = part.value;
        });
        return new Date(
            Number(values.year),
            Number(values.month) - 1,
            Number(values.day),
            12,
        );
    }

    function periodRange(period) {
        const today = plantToday();
        let start = new Date(today);
        const end = new Date(today);

        switch (period) {
            case "yesterday":
                start.setDate(start.getDate() - 1);
                end.setTime(start.getTime());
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
                return {
                    start: startDate.value,
                    end: endDate.value,
                };
            case "current":
            case "today":
            default:
                break;
        }
        return { start: formatDate(start), end: formatDate(end) };
    }

    function setPeriod(period) {
        const previousPeriod = activePeriod;
        activePeriod = period;
        root.dataset.period = period;
        shiftField.hidden = period === "current";
        dateFields.hidden = period !== "custom";
        if (previousPeriod === "current" && period !== "current") {
            shiftSelect.value = "all";
        }

        document
            .querySelectorAll(".plc-periods button")
            .forEach(function (button) {
                const active = button.dataset.period === period;
                button.classList.toggle("active", active);
                button.setAttribute("aria-pressed", active ? "true" : "false");
            });

        if (period !== "custom") {
            const range = periodRange(period);
            startDate.value = range.start;
            endDate.value = range.end;
        }
        endDate.min = startDate.value;
    }
    function setConnectionState(status, detail) {
        const node = byId("plcConnectionState");
        const textNode = byId("plcConnectionText");

        const normalizedStatus = String(status || "")
            .trim()
            .toLowerCase();

        const statusRatio = normalizedStatus.match(/^(\d+)\/(\d+)$/);
        const isConnected = statusRatio
            ? Number(statusRatio[1]) > 0
            : ["online", "connected", "true", "1"].includes(normalizedStatus);

        if (node) {
            node.classList.remove(
                "is-online",
                "is-disconnected",
                "is-stale",
                "is-error",
                "is-unknown",
            );

            node.classList.add(isConnected ? "is-online" : "is-disconnected");
        }

        if (textNode) {
            textNode.textContent = isConnected ? "Connected" : "Disconnected";
        }

        setText(
            "plcConnectionValue",
            isConnected ? "Connected" : "Disconnected",
        );

        setText("plcConnectionDetail", detail || "");
    }

    function setStatusTone(id, tone) {
        const node = byId(id);
        if (!node) return;
        node.classList.remove(
            "status-green",
            "status-red",
            "status-neutral",
            "status-blue",
            "status-purple",
        );
        node.classList.add("status-" + tone);
    }

    function signalValue(value) {
        if (value === true) return "ON";
        if (value === false) return "OFF";
        return "N/A";
    }

    function signalPill(label, value, kind) {
        const activeClass =
            value === true ? (kind === "error" ? "is-error" : "is-on") : "";
        const text = value === true ? "ON" : value === false ? "OFF" : "N/A";
        return (
            '<span class="plc-pill ' +
            activeClass +
            '"><span>' +
            escapeHtml(label) +
            "</span> " +
            text +
            "</span>"
        );
    }

    function machineStateClass(statusClass) {
        const allowed = [
            "busy",
            "running",
            "idle",
            "offline",
            "error",
            "estop",
            "completed",
        ];
        return allowed.indexOf(statusClass) >= 0 ? "is-" + statusClass : "";
    }

    function renderMachines() {
        const grid = byId("plcMachineGrid");
        const cards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
        if (!grid) return;
        grid.replaceChildren();
        setText(
            "plcMachineCount",
            cards.length + (cards.length === 1 ? " machine" : " machines"),
        );

        cards.forEach(function (card) {
            const article = document.createElement("article");
            article.className = "plc-machine-card";
            article.innerHTML =
                '<div class="plc-machine-head">' +
                '<span class="plc-machine-icon"><i class="bi bi-cpu"></i></span>' +
                "<div>" +
                '<h3 class="plc-machine-name">' +
                escapeHtml(card.machine_name) +
                "</h3>" +
                '<span class="plc-machine-state ' +
                machineStateClass(card.status_class) +
                '"><i></i>' +
                escapeHtml(card.state || "Unavailable") +
                "</span></div></div>" +
                '<div class="plc-pill-list">' +
                signalPill("BUSY", card.busy, "busy") +
                signalPill("ERROR", card.error, "error") +
                signalPill("ESTOP", card.estop, "error") +
                signalPill("JOB COMPLETED", card.job_completed, "completed") +
                "</div>" +
                '<div class="plc-machine-timers">' +
                '<div class="plc-machine-timer"><span>Running time</span><strong>' +
                escapeHtml(
                    formatTimer(card.running_seconds, card.running_timer),
                ) +
                "</strong></div>" +
                '<div class="plc-machine-timer"><span>Loading / unloading</span><strong>' +
                escapeHtml(
                    formatTimer(
                        card.loading_unloading_seconds,
                        card.loading_unloading_duration,
                    ),
                ) +
                "</strong></div></div>";
            grid.appendChild(article);
        });

        if (!cards.length) {
            const empty = document.createElement("p");
            empty.className = "plc-empty";
            empty.textContent = "No CNC machine status is available.";
            // grid.appendChild(empty);
        }
    }

    function renderMachineSummary() {
        const body = byId("plcMachineSummary");
        const cards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
        if (!body) return;
        body.replaceChildren();

        cards.forEach(function (machine) {
            const row = document.createElement("tr");
            const stateClass =
                machine.status_class === "error" ||
                machine.status_class === "estop"
                    ? "is-error"
                    : machine.status_class === "busy" ||
                        machine.status_class === "running"
                      ? "is-running"
                      : "";
            row.innerHTML =
                "<td>" +
                escapeHtml(machine.machine_name || "N/A") +
                "</td><td>" +
                escapeHtml(machine.work_order || "N/A") +
                "</td><td>" +
                escapeHtml(formatCount(machine.production_count)) +
                '</td><td><span class="plc-running-state ' +
                stateClass +
                '">' +
                escapeHtml(machine.state || "Unavailable") +
                "</span></td>";
            body.appendChild(row);
        });

        if (!cards.length) {
            const row = document.createElement("tr");
            row.innerHTML =
                '<td class="plc-empty-row" colspan="4">No machine data available.</td>';
            body.appendChild(row);
        }
    }

    function renderStatusCards() {
        const machine = dashboard.machine || {};
        const machineCards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
        const daimlerStatus = dashboard.daimler_status || {};
        const daimlerTotal = Number(daimlerStatus.total || 0);
        const daimlerOffline = Number(daimlerStatus.offline || 0);
        const daimlerRunning = Number(daimlerStatus.running || 0);
        const selectedLine = String(dashboard.selected_line_name || "")
            .trim()
            .replace(/[^a-z0-9]+/gi, " ")
            .trim()
            .toLowerCase();
        const isDaimler = selectedLine === "daimler";

        let totalStatus = "0/0";
        let detailStatus = "No machine status available";
        if (isDaimler) {
            totalStatus = daimlerRunning + "/" + daimlerTotal;
            detailStatus = daimlerTotal
                ? "Active: " + daimlerRunning + " | Offline: " + daimlerOffline
                : "No Daimler machines configured";
        } else {
            const reportingCount = machineCards.filter(function (card) {
                return (
                    card.online === true ||
                    (card.online == null &&
                        card.status_class !== "unknown" &&
                        card.status_class !== "offline")
                );
            }).length;
            const runningCount = machineCards.filter(function (card) {
                return (
                    card.busy === true ||
                    card.status_class === "running" ||
                    card.status_class === "busy"
                );
            }).length;
            totalStatus = machineCards.length
                ? runningCount + "/" + machineCards.length
                : "0/0";
            detailStatus = reportingCount
                ? reportingCount +
                  "/" +
                  machineCards.length +
                  " machines reporting"
                : "No machine status available";
        }

        setText("plcOperatingStatus", totalStatus, "N/A");
        setText("plcOperatingDetail", detailStatus);
        setStatusTone(
            "plcOperatingCard",
            machine.status_class === "alarm"
                ? "red"
                : machine.status_class === "running" ||
                    machine.status_class === "idle"
                  ? "green"
                  : "neutral",
        );

        const age = Number(dashboard.snapshot_age_seconds);
        const ageDetail =
            Number.isFinite(age) && age >= -30
                ? "Latest snapshot " + formatDuration(Math.max(age, 0)) + " ago"
                : "Latest PLC snapshot age unavailable";
        setConnectionState(
            dashboard.connection_status || "Unavailable",
            ageDetail,
        );
        setText("plcConnectionValue", dashboard.connection_status || "0/0");
        setText(
            "plcConnectionDetail",
            Number(dashboard.fresh_machines_count || 0) ===
                Number(dashboard.configured_machines_total || 0) &&
                Number(dashboard.configured_machines_total || 0) > 0
                ? "All configured PLC connections reporting"
                : Number(dashboard.fresh_machines_count || 0) +
                      " of " +
                      Number(dashboard.configured_machines_total || 0) +
                      " configured PLC connections reporting",
        );

        const cobotSignals = dashboard.plc_signals || {};
        const cobotTotal = Number(dashboard.configured_machines_total || 0);
        const cobotReady = Number(dashboard.cobo_active_count || 0);
        setText(
            "plcCobotStatus",
            cobotTotal ? cobotReady + "/" + cobotTotal : "0/0",
        );
        setText(
            "plcCobotDetail",
            cobotTotal
                ? Number(dashboard.cobo_offline_count || 0) +
                      " offline | " +
                      cobotReady +
                      " active"
                : "No configured cobot machines",
        );

        const currentShift = dashboard.current_shift || {};
        setText(
            "plcCurrentShift",
            currentShift.name ||
                (activePeriod === "current" ? "Unavailable" : "N/A"),
        );
        const selectedShiftOption =
            shiftSelect.options[shiftSelect.selectedIndex];
        setText(
            "plcCurrentShiftDetail",
            activePeriod === "current"
                ? currentShift.label || "No configured active shift"
                : selectedShiftOption
                  ? selectedShiftOption.text
                  : "Selected shift unavailable",
        );
    }

    function renderKpis() {
        const production = dashboard.production_summary || {};
        setText("plcProductionTarget", formatCount(production.target));
        setText("plcActualProduction", formatCount(production.total_output));
        setText("plcRemainingQuantity", formatCount(production.remaining));
        setText(
            "plcActualProductionHint",
            dashboard.selected_machine !== "__all__" &&
                dashboard.selected_machine != null
                ? "Per-machine counter not supplied by PLC"
                : activePeriod === "current"
                  ? "Selected current-shift output"
                  : "Selected-period output",
        );
        setText("plcRunningTime", formatDuration(dashboard.total_runtime));
        setText("plcCobotRunningTime", formatDuration(dashboard.total_runtime));
        setText(
            "plcCobotIdleTime",
            dashboard.total_idle === 0
                ? "0 sec"
                : formatDuration(dashboard.total_idle),
        );
        setText(
            "plcCobotLoadingTime",
            formatDuration(dashboard.cobot_cycle?.loading_unloading_seconds),
        );
        setText(
            "plcCycleTime",
            dashboard.actual_cycle_time != null
                ? formatDuration(dashboard.actual_cycle_time)
                : null,
        );
        setText(
            "plcCycleTimeDetail",
            dashboard.actual_cycle_time != null
                ? "Latest PLC cycle time"
                : "Waiting for machine cycle",
        );
        const machine = dashboard.machine || {};
        setText(
            "plcShiftCycleTime",
            dashboard.planned_cycle_time != null
                ? formatDuration(dashboard.planned_cycle_time)
                : null,
        );
        setText(
            "plcShiftCycleDetail",
            machine.completed_cycle_count != null
                ? "Completed cycles: " +
                      formatCount(machine.completed_cycle_count)
                : "Reported planned cycle",
        );
    }

    function renderTable(id, rows, columns) {
        const body = byId(id);
        body.replaceChildren();
        (rows || []).forEach(function (row) {
            const tr = document.createElement("tr");
            tr.innerHTML = columns
                .map(function (column) {
                    const value = row[column];
                    return (
                        "<td>" +
                        escapeHtml(value == null ? "N/A" : value) +
                        "</td>"
                    );
                })
                .join("");
            body.appendChild(tr);
        });
        if (!rows || !rows.length) {
            const row = document.createElement("tr");
            row.innerHTML =
                '<td class="plc-empty-row" colspan="' +
                columns.length +
                '">No shift counter readings available.</td>';
            body.appendChild(row);
        }
    }

    function renderSignals() {
        const host = byId("plcSignalGrid");
        const signals = dashboard.plc_signals || {};
        host.replaceChildren();
        [
            ["Tray Plan", signals.tray_plan, false],
            ["Shift Active", signals.shift_active, false],
            ["Cobot Auto Mode", signals.cobot_auto, false],
            ["Cobot Error Mode", signals.cobot_error, true],
        ].forEach(function (item) {
            const row = document.createElement("div");
            const valueClass =
                item[1] === true ? (item[2] ? "is-error" : "is-on") : "";
            row.className = "plc-signal-row";
            row.innerHTML =
                "<span>" +
                escapeHtml(item[0]) +
                '</span><strong class="plc-signal-value ' +
                valueClass +
                '">' +
                signalValue(item[1]) +
                "</strong>";
            host.appendChild(row);
        });
    }

    function renderProductionChart() {
        const labels = Array.isArray(dashboard.hourly_labels)
            ? dashboard.hourly_labels
            : [];
        const values = Array.isArray(dashboard.hourly_counts)
            ? dashboard.hourly_counts
            : [];
        const hasValues = values.some(function (value) {
            return value != null && Number.isFinite(Number(value));
        });

        chartEmpty.hidden = hasValues;
        chartCanvas.hidden = !hasValues;
        if (!hasValues) {
            if (productionChart) {
                productionChart.destroy();
                productionChart = null;
            }
            return;
        }
        if (typeof Chart === "undefined") {
            chartCanvas.hidden = false;
            chartEmpty.hidden = true;

            const ctx = chartCanvas.getContext("2d");
            ctx.clearRect(0, 0, chartCanvas.width, chartCanvas.height);

            return;
        }

        if (productionChart) {
            productionChart.data.labels = labels;
            productionChart.data.datasets[0].data = values;
            productionChart.update("none");
            return;
        }

        productionChart = new Chart(chartCanvas, {
            type: "line",
            data: {
                labels: labels,
                datasets: [
                    {
                        label: "Actual Production",
                        data: values,
                        borderColor: "#1764c6",
                        backgroundColor: "rgba(23, 100, 198, 0.13)",
                        borderWidth: 2,
                        pointRadius: 1.5,
                        pointHoverRadius: 4,
                        pointBackgroundColor: "#1764c6",
                        fill: true,
                        tension: 0.25,
                        spanGaps: false,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { intersect: false, mode: "index" },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: function (context) {
                                return (
                                    "Production: " + formatCount(context.raw)
                                );
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        title: {
                            display: true,
                            text: "Time",
                            color: "#718198",
                            font: { size: 10, weight: "600" },
                        },
                        grid: { display: false },
                        ticks: {
                            color: "#718198",
                            maxTicksLimit: 10,
                            maxRotation: 0,
                            autoSkip: true,
                            font: { size: 9 },
                        },
                    },
                    y: {
                        beginAtZero: true,
                        title: {
                            display: true,
                            text: "Production quantity",
                            color: "#718198",
                            font: { size: 10, weight: "600" },
                        },
                        grid: { color: "#e9eef4" },
                        ticks: {
                            color: "#718198",
                            precision: 0,
                            font: { size: 9 },
                        },
                    },
                },
            },
        });
    }

    function renderOee() {
        const oee = dashboard.oee || {};
        ["oee", "availability", "performance", "quality"].forEach(
            function (key) {
                const id =
                    key === "oee"
                        ? "plcOeeValue"
                        : "plc" + key.charAt(0).toUpperCase() + key.slice(1);
                const value = oee[key];
                setText(id, value == null ? null : formatCount(value) + "%");
            },
        );
    }

    function renderAdditionalAnalytics() {
        renderOee();

        const production = dashboard.production_summary || {};
        setText("plcSummaryOutput", formatCount(production.total_output));
        setText("plcFinishedTray", formatCount(production.finished_tray));
        setText("plcTrayQty", formatCount(production.tray_quantity));

        const cycleRows = Array.isArray(dashboard.machine_cycle_rows)
            ? dashboard.machine_cycle_rows
            : [];
        const cycleBody = byId("plcCycleTable");
        if (cycleBody) {
            cycleBody.replaceChildren();
            cycleRows.forEach(function (item) {
                const row = document.createElement("tr");
                row.innerHTML =
                    "<td>" +
                    escapeHtml(item.machine_name || "N/A") +
                    "</td><td>" +
                    escapeHtml(formatDuration(item.cycle_time)) +
                    "</td>";
                cycleBody.appendChild(row);
            });
            if (!cycleRows.length) {
                const row = document.createElement("tr");
                row.innerHTML =
                    '<td class="plc-empty-row" colspan="2">No machine cycle data available.</td>';
                cycleBody.appendChild(row);
            }
        }

        renderShiftAnalytics();
    }

    function renderShiftAnalytics() {
        if (!extraDetails || !extraDetails.open) {
            if (shiftBarChart) {
                shiftBarChart.destroy();
                shiftBarChart = null;
            }
            if (shiftDonutChart) {
                shiftDonutChart.destroy();
                shiftDonutChart = null;
            }
            return;
        }

        const shiftChart = dashboard.shift_chart || {};
        const labels = Array.isArray(shiftChart.labels)
            ? shiftChart.labels
            : [];
        const values = Array.isArray(shiftChart.values)
            ? shiftChart.values
            : [];
        const hasCompleteValues =
            labels.length > 0 &&
            labels.length === values.length &&
            values.every(function (value) {
                return value != null && Number.isFinite(Number(value));
            });
        const canvases = [
            {
                canvas: byId("plcShiftBarChart"),
                empty: byId("plcShiftBarEmpty"),
                chart: shiftBarChart,
                type: "bar",
            },
            {
                canvas: byId("plcShiftDonut"),
                empty: byId("plcShiftDonutEmpty"),
                chart: shiftDonutChart,
                type: "doughnut",
            },
        ];

        canvases.forEach(function (item, index) {
            const setChart =
                index === 0
                    ? function (chart) {
                          shiftBarChart = chart;
                      }
                    : function (chart) {
                          shiftDonutChart = chart;
                      };
            const canRender = hasCompleteValues && typeof Chart !== "undefined";
            if (!canRender) {
                if (item.chart) item.chart.destroy();
                setChart(null);
                item.canvas.hidden = true;
                item.empty.hidden = false;
                if (typeof Chart === "undefined") {
                    item.empty.textContent = "Chart.js could not be loaded.";
                }
                return;
            }

            item.canvas.hidden = false;
            item.empty.hidden = true;
            if (item.chart) {
                item.chart.data.labels = labels;
                item.chart.data.datasets[0].data = values;
                item.chart.update("none");
            } else {
                const chart = new Chart(item.canvas, {
                    type: item.type,
                    data: {
                        labels: labels,
                        datasets: [
                            {
                                label: "Production",
                                data: values,
                                backgroundColor:
                                    item.type === "doughnut"
                                        ? ["#1764c6", "#7b61b7", "#45a879"]
                                        : "rgba(23, 100, 198, 0.75)",
                                borderColor:
                                    item.type === "doughnut"
                                        ? "#ffffff"
                                        : "#1764c6",
                                borderWidth: item.type === "doughnut" ? 2 : 1,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: {
                                display: item.type === "doughnut",
                                position: "bottom",
                                labels: { boxWidth: 9, font: { size: 9 } },
                            },
                        },
                        scales:
                            item.type === "bar"
                                ? {
                                      x: {
                                          grid: { display: false },
                                          ticks: { font: { size: 9 } },
                                      },
                                      y: {
                                          beginAtZero: true,
                                          grid: { color: "#e9eef4" },
                                          ticks: { precision: 0 },
                                      },
                                  }
                                : {},
                    },
                });
                setChart(chart);
            }
        });
    }

    function updateSelectOptions() {
        const options = Array.isArray(dashboard.machine_options)
            ? dashboard.machine_options
            : [];
        const selectedMachine =
            machineSelect.value || dashboard.selected_machine;
        machineSelect.replaceChildren();

        const allOption = document.createElement("option");
        allOption.value = "__all__";
        allOption.textContent = "All CNC Machines";
        machineSelect.appendChild(allOption);
        options.forEach(function (machineName) {
            const option = document.createElement("option");
            option.value = machineName;
            option.textContent = machineName;
            machineSelect.appendChild(option);
        });
        machineSelect.value =
            options.indexOf(selectedMachine) >= 0 ? selectedMachine : "__all__";

        const shifts = Array.isArray(dashboard.shift_options)
            ? dashboard.shift_options
            : [];
        const selectedShift = shiftSelect.value || dashboard.selected_shift;
        shiftSelect.replaceChildren();
        shifts.forEach(function (shift) {
            const option = document.createElement("option");
            option.value = shift.value;
            option.textContent = shift.label;
            shiftSelect.appendChild(option);
        });
        shiftSelect.value = shifts.some(function (shift) {
            return String(shift.value) === String(selectedShift);
        })
            ? String(selectedShift)
            : "all";
    }

    const SECTION_DEFS = {
        status: {
            url: root.dataset.statusApiUrl,
            label: "status",
            timeout: 45000,
            critical: true,
        },
        kpis: {
            url: root.dataset.kpisApiUrl,
            label: "KPIs",
            timeout: 35000,
            critical: false,
        },
        hourly: {
            url: root.dataset.hourlyApiUrl,
            label: "hourly trend",
            timeout: 35000,
            critical: false,
        },
        shift: {
            url: root.dataset.shiftApiUrl,
            label: "shift totals",
            timeout: 35000,
            critical: false,
        },
        extra: {
            url: root.dataset.extraApiUrl,
            label: "additional analytics",
            timeout: 35000,
            critical: false,
        },
    };

    const SECTION_ORDER = ["status", "kpis", "hourly", "shift", "extra"];
    const sectionStates = {};
    const busyRetries = {};
    const inFlight = new Map();
    let generation = 0;
    let dateDebounceTimer = null;

    function sectionHost(section) {
        const node = document.querySelector(
            '[data-plc-section="' + section + '"]',
        );
        return node && node.classList.contains("plc-live-content")
            ? node
            : null;
    }

    function setSectionStatus(section, state, message) {
        const host = sectionHost(section);
        if (!host) return;
        let badge = host.querySelector(".plc-section-status");
        if (!badge) {
            badge = document.createElement("span");
            badge.className = "plc-section-status";
            badge.setAttribute("role", "status");
            host.prepend(badge);
        }
        badge.classList.remove("is-loading", "is-error", "is-ready");
        if (state === "loading") {
            badge.classList.add("is-loading");
            badge.textContent = "Loading…";
        } else if (state === "error") {
            badge.classList.add("is-error");
            badge.textContent = message || "Could not load";
        } else {
            badge.hidden = true;
            badge.textContent = "";
        }
        sectionStates[section] = state;
    }

    function showSectionError(section, message) {
        const host = sectionHost(section);
        if (!host) return;
        let banner = host.querySelector(".plc-section-error");
        if (!banner) {
            banner = document.createElement("div");
            banner.className = "plc-section-error";
            const text = document.createElement("span");
            const retry = document.createElement("button");
            retry.type = "button";
            retry.textContent = "Retry";
            retry.addEventListener("click", function () {
                clearSectionError(section);
                setSectionStatus(section, "loading");
                loadSection(section);
            });
            banner.append(text, retry);
            host.prepend(banner);
        }
        const text = banner.querySelector("span");
        if (text) text.textContent = message || "Could not load this section.";
    }

    function clearSectionError(section) {
        const host = sectionHost(section);
        const banner = host && host.querySelector(".plc-section-error");
        if (banner) banner.remove();
    }

    function resetSectionState(section) {
        sectionStates[section] = "idle";
        clearSectionError(section);
        const badge = sectionHost(section);
        if (badge) {
            const existing = badge.querySelector(".plc-section-status");
            if (existing) existing.remove();
        }
    }

    function buildParams() {
        const range = periodRange(activePeriod);
        if (!range.start || !range.end) return null;
        if (range.start > range.end) return null;
        return new URLSearchParams({
            date: range.start,
            end_date: range.end,
            machine: machineSelect.value || "__all__",
            line: dashboard.selected_line_name || "",
            shift:
                activePeriod === "current"
                    ? "current"
                    : shiftSelect.value || "all",
            period: activePeriod,
        });
    }

    function applyPayload(section, payload) {
        if (!payload || typeof payload !== "object") return;
        if (payload.selected_line_name) {
            dashboard.selected_line_name = payload.selected_line_name;
        }
        if (payload.period) activePeriod = payload.period;
        if (payload.machine_options)
            dashboard.machine_options = payload.machine_options;
        if (payload.shift_options)
            dashboard.shift_options = payload.shift_options;
        if (payload.selected_machine)
            dashboard.selected_machine = payload.selected_machine;
        if (payload.selected_shift)
            dashboard.selected_shift = payload.selected_shift;
        Object.assign(dashboard, payload);
        root.dataset.period = activePeriod;
    }

    function renderSection(section, payload) {
        switch (section) {
            case "status":
                updateSelectOptions();
                renderStatusCards();
                renderSignals();
                setText("plcUpdatedAt", payload.last_update);
                break;
            case "kpis":
                renderKpis();
                break;
            case "hourly":
                renderProductionChart();
                renderOee();
                break;
            case "shift":
                renderTable("plcCurrentTable", payload.current_shift_table, [
                    "shift",
                    "tray",
                    "output",
                ]);
                renderTable("plcPreviousTable", payload.previous_shift_table, [
                    "shift",
                    "tray",
                    "output",
                ]);
                if (extraDetails && extraDetails.open) renderShiftAnalytics();
                break;
            case "extra":
                renderAdditionalAnalytics();
                break;
            default:
                break;
        }
    }

    function fetchSection(section) {
        const def = SECTION_DEFS[section];
        if (!def) return Promise.resolve(null);
        const params = buildParams();
        if (!params) {
            setSectionStatus(section, "error", "Invalid date range.");
            showSectionError(
                section,
                "Select both dates for the custom range.",
            );
            return Promise.resolve(null);
        }
        const requestKey = params.toString();
        const existing = inFlight.get(section);
        if (
            existing &&
            existing.requestKey === requestKey &&
            !existing.cancelled
        ) {
            return existing.promise;
        }
        if (existing) {
            existing.cancelled = true;
            existing.controller.__plcSuperseded = true;
            existing.controller.abort();
            inFlight.delete(section);
        }

        const controller = new AbortController();
        const currentGeneration = generation;
        let timedOut = false;
        const timeoutId = window.setTimeout(function () {
            timedOut = true;
            controller.abort();
        }, def.timeout);

        setSectionStatus(section, "loading");
        const csrfInput = form.querySelector(
            'input[name="csrfmiddlewaretoken"]',
        );
        const apiUrl = new URL(def.url, window.location.href);
        apiUrl.search = params.toString();
        const fetchStartedAt = performance.now();

        const promise = fetch(apiUrl.toString(), {
            method: "GET",
            credentials: "same-origin",
            cache: "no-store",
            signal: controller.signal,
            headers: {
                Accept: "application/json",
                ...(csrfInput ? { "X-CSRFToken": csrfInput.value } : {}),
            },
        })
            .then(function (response) {
                if (response.status === 401) {
                    window.location.reload();
                    throw new Error("Session expired. Reloading...");
                }
                return response
                    .json()
                    .catch(function () {
                        throw new Error("Invalid server response.");
                    })
                    .then(function (result) {
                        if (
                            !response.ok ||
                            !result.success ||
                            !result.dashboard
                        ) {
                            throw new Error(
                                (result && result.error) ||
                                    "Could not load " + def.label + ".",
                            );
                        }
                        if (result.busy) {
                            var busyError = new Error(
                                "Dashboard is still loading.",
                            );
                            busyError.busy = true;
                            throw busyError;
                        }
                        return result.dashboard;
                    });
            })
            .then(function (payload) {
                if (currentGeneration !== generation) return null;
                applyPayload(section, payload);
                renderSection(section, payload);
                clearSectionError(section);
                busyRetries[section] = 0;
                setSectionStatus(section, "ready");
                if (window.console && window.console.debug) {
                    window.console.debug(
                        "[PLC performance]",
                        JSON.stringify({
                            section: section,
                            client_seconds: (
                                (performance.now() - fetchStartedAt) /
                                1000
                            ).toFixed(3),
                            server: payload.performance || null,
                        }),
                    );
                }
                return payload;
            })
            .catch(function (error) {
                if (
                    currentGeneration !== generation ||
                    (error && (error.cancelled || controller.__plcSuperseded))
                ) {
                    return null;
                }
                if (error && error.busy && (busyRetries[section] || 0) < 15) {
                    busyRetries[section] = (busyRetries[section] || 0) + 1;
                    setSectionStatus(section, "loading");
                    window.setTimeout(function () {
                        if (currentGeneration === generation) {
                            loadSection(section);
                        }
                    }, 2000);
                    return null;
                }
                busyRetries[section] = 0;
                if (error && error.name === "AbortError") {
                    if (timedOut) {
                        const message =
                            "The " + def.label + " request timed out.";
                        setSectionStatus(section, "error", message);
                        showSectionError(section, message);
                    }
                    return null;
                }
                const message =
                    (error && error.message) ||
                    "Could not load " + def.label + ".";
                setSectionStatus(section, "error", message);
                showSectionError(section, message);
                return null;
            })
            .finally(function () {
                if (
                    inFlight.get(section) &&
                    inFlight.get(section).promise === promise
                ) {
                    inFlight.delete(section);
                }
                window.clearTimeout(timeoutId);
            });

        inFlight.set(section, {
            controller: controller,
            promise: promise,
            requestKey: requestKey,
            generation: currentGeneration,
        });
        return promise;
    }

    function loadSection(section) {
        return fetchSection(section);
    }

    function isAnyRequestInFlight() {
        return inFlight.size > 0;
    }

    function abortAllSections() {
        inFlight.forEach(function (entry) {
            entry.cancelled = true;
            entry.controller.__plcSuperseded = true;
            entry.controller.abort();
        });
        inFlight.clear();
    }

    function failedSections() {
        return SECTION_ORDER.filter(function (section) {
            return sectionStates[section] === "error";
        });
    }

    function setGlobalStatus(message, isError) {
        statusNode.classList.toggle("is-error", Boolean(isError));
        statusNode.textContent = message;
    }

    function loadSectionsParallel() {
        return Promise.all(
            SECTION_ORDER.filter(function (section) {
                return section !== "status";
            }).map(function (section) {
                return loadSection(section);
            }),
        );
    }

    function finishLoad() {
        const failed = failedSections();
        if (failed.length) {
            setGlobalStatus(
                "Some sections could not be loaded: " +
                    failed.join(", ") +
                    ". Use Retry in the affected section.",
                true,
            );
        } else {
            setGlobalStatus(
                "Dashboard loaded. Automatic updates every 15 seconds.",
                false,
            );
        }
    }

    function loadViaAggregate() {
        const params = buildParams();
        if (!params) {
            setGlobalStatus("Invalid date range.", true);
            return Promise.resolve(null);
        }
        const csrfInput = form.querySelector(
            'input[name="csrfmiddlewaretoken"]',
        );
        const apiUrl = new URL(root.dataset.apiUrl, window.location.href);
        apiUrl.search = params.toString();
        setGlobalStatus("Loading dashboard data...", false);
        return fetch(apiUrl.toString(), {
            method: "GET",
            credentials: "same-origin",
            cache: "no-store",
            headers: {
                Accept: "application/json",
                ...(csrfInput ? { "X-CSRFToken": csrfInput.value } : {}),
            },
        })
            .then(function (response) {
                return response
                    .json()
                    .catch(function () {
                        throw new Error("Invalid server response.");
                    })
                    .then(function (result) {
                        if (
                            !response.ok ||
                            !result.success ||
                            !result.dashboard
                        ) {
                            throw new Error(
                                (result && result.error) ||
                                    "Could not load PLC snapshot data.",
                            );
                        }
                        if (result.busy) {
                            var busyError = new Error(
                                "Dashboard is still loading.",
                            );
                            busyError.busy = true;
                            throw busyError;
                        }
                        return result.dashboard;
                    });
            })
            .then(function (payload) {
                generation += 1;
                loadViaAggregate.attempts = 0;
                dashboard = JSON.parse(JSON.stringify(payload));
                SECTION_ORDER.forEach(function (section) {
                    resetSectionState(section);
                    renderSection(section, payload);
                    setSectionStatus(section, "ready");
                });
                setGlobalStatus(
                    "Dashboard loaded. Automatic updates every 15 seconds.",
                    false,
                );
                return payload;
            })
            .catch(function (error) {
                if (error && error.busy && loadViaAggregate.attempts < 15) {
                    loadViaAggregate.attempts += 1;
                    setGlobalStatus("Dashboard is still loading...", false);
                    window.setTimeout(function () {
                        loadViaAggregate();
                    }, 2000);
                    return null;
                }
                loadViaAggregate.attempts = 0;
                const message =
                    (error && error.message) ||
                    "Could not load PLC snapshot data.";
                setGlobalStatus(message, true);
                SECTION_ORDER.forEach(function (section) {
                    setSectionStatus(section, "error", message);
                    showSectionError(section, message);
                });
                return null;
            });
    }
    loadViaAggregate.attempts = 0;

    function startInitialLoad() {
        dashboardContent.classList.add("is-loading");
        dashboardContent.setAttribute("aria-busy", "true");
        SECTION_ORDER.forEach(function (section) {
            resetSectionState(section);
            setSectionStatus(section, "loading");
        });
        const statusUrl = root.dataset.statusApiUrl;
        if (!statusUrl) {
            loadViaAggregate().then(function () {
                dashboardContent.classList.remove("is-loading");
                dashboardContent.setAttribute("aria-busy", "false");
            });
            return;
        }
        loadSection("status")
            .then(function () {
                dashboardContent.classList.remove("is-loading");
                dashboardContent.setAttribute("aria-busy", "false");
                if (sectionStates.status === "error" && !dashboard.machine) {
                    return loadViaAggregate().then(function () {
                        if (!dashboard.machine) {
                            loadSectionsParallel();
                        }
                    });
                }
                return loadSectionsParallel();
            })
            .then(finishLoad)
            .catch(function () {
                dashboardContent.classList.remove("is-loading");
                dashboardContent.setAttribute("aria-busy", "false");
                setGlobalStatus(
                    "Could not load dashboard data. Please try refreshing.",
                    true,
                );
            });
    }

    function resetAndLoad() {
        generation += 1;
        abortAllSections();
        dashboard = JSON.parse(JSON.stringify(shellDashboard || {}));
        SECTION_ORDER.forEach(function (section) {
            resetSectionState(section);
            setSectionStatus(section, "loading");
        });
        loadSection("status")
            .then(function () {
                dashboardContent.classList.remove("is-loading");
                dashboardContent.setAttribute("aria-busy", "false");
                if (sectionStates.status === "error" && !dashboard.machine) {
                    return loadViaAggregate();
                }
                return loadSectionsParallel();
            })
            .then(finishLoad)
            .catch(function () {
                setGlobalStatus(
                    "Could not load dashboard data. Please try refreshing.",
                    true,
                );
            });
    }

    function refreshAll() {
        if (isAnyRequestInFlight()) return;
        setGlobalStatus("Refreshing PLC data...", false);
        loadSection("status")
            .then(function () {
                if (sectionStates.status === "error" && !dashboard.machine) {
                    return loadViaAggregate();
                }
                return loadSectionsParallel();
            })
            .then(finishLoad)
            .catch(function () {
                setGlobalStatus(
                    "Could not refresh dashboard data. Please try again.",
                    true,
                );
            });
    }

    document.querySelectorAll(".plc-periods button").forEach(function (button) {
        button.addEventListener("click", function () {
            setPeriod(button.dataset.period);
            resetAndLoad();
        });
    });

    machineSelect.addEventListener("change", resetAndLoad);
    shiftSelect.addEventListener("change", resetAndLoad);

    function handleDateChange() {
        endDate.min = startDate.value;
        if (endDate.value && endDate.value < startDate.value) {
            endDate.value = startDate.value;
        }
        if (activePeriod !== "custom") return;
        if (dateDebounceTimer) window.clearTimeout(dateDebounceTimer);
        dateDebounceTimer = window.setTimeout(function () {
            dateDebounceTimer = null;
            if (!startDate.value || !endDate.value) return;
            resetAndLoad();
        }, 300);
    }

    startDate.addEventListener("change", handleDateChange);
    endDate.addEventListener("change", handleDateChange);
    form.addEventListener("submit", function (event) {
        event.preventDefault();
        if (dateDebounceTimer) {
            window.clearTimeout(dateDebounceTimer);
            dateDebounceTimer = null;
        }
        resetAndLoad();
    });
    extraDetails.addEventListener("toggle", function () {
        if (extraDetails.open) renderShiftAnalytics();
    });

    window.addEventListener("error", function (event) {
        if (window.console) {
            console.error(
                "[PLC dashboard] global error",
                event.message,
                event.error,
            );
        }
        if (statusNode && !statusNode.textContent) {
            statusNode.textContent =
                "Dashboard script error: " + (event.message || "unknown");
            statusNode.classList.add("is-error");
        }
    });

    setPeriod(activePeriod);
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", startInitialLoad, {
            once: true,
        });
    } else {
        startInitialLoad();
    }
    window.setInterval(
        function () {
            if (
                document.visibilityState === "visible" &&
                !isAnyRequestInFlight()
            ) {
                refreshAll();
            }
        },
        Math.max(5000, Number(root.dataset.refreshMs) || 15000),
    );
    document.addEventListener("visibilitychange", function () {
        if (document.visibilityState === "visible" && !isAnyRequestInFlight()) {
            refreshAll();
        }
    });
})();
