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

    let dashboard = readDashboard();
    let productionChart = null;
    let shiftBarChart = null;
    let shiftDonutChart = null;
    let activeController = null;
    let skeletonTimer = null;
    let activePeriod = root.dataset.period || dashboard.period || "current";

    function readDashboard() {
        const node = document.getElementById("plc-dashboard-data");
        if (!node) {
            throw new Error("PLC dashboard data is missing from the page.");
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
        if (value == null || value === "" || Number(value) === 0) {
            return "";
        }

        const number = Number(value);
        if (!Number.isFinite(number)) return "";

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
        if (node) {
            node.classList.remove(
                "is-online",
                "is-stale",
                "is-error",
                "is-unknown",
            );
            node.classList.add(
                status === "Online"
                    ? "is-online"
                    : status === "Stale"
                      ? "is-stale"
                      : status === "Error"
                        ? "is-error"
                        : "is-unknown",
            );
        }
        if (textNode) {
            textNode.textContent =
                status === "Online"
                    ? "Live connection"
                    : status === "Stale"
                      ? "Snapshot stale"
                      : status === "Error"
                        ? "Connection error"
                        : "Connection unavailable";
        }
        setText("plcConnectionValue", status);
        setText("plcConnectionDetail", detail);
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
        const allowed = ["busy", "running", "error", "estop", "completed"];
        return allowed.indexOf(statusClass) >= 0 ? "is-" + statusClass : "";
    }

    function renderMachines() {
        const grid = byId("plcMachineGrid");
        const cards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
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
            grid.appendChild(empty);
        }
    }

    function renderMachineSummary() {
        const body = byId("plcMachineSummary");
        const cards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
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
                '<td class="plc-empty-row" colspan="5">No machine data available.</td>';
            body.appendChild(row);
        }
    }

    function renderStatusCards() {
        const machine = dashboard.machine || {};
        const machineCards = Array.isArray(dashboard.machine_cards)
            ? dashboard.machine_cards
            : [];
        const errorCount = machineCards.filter(function (card) {
            return card.error === true || card.estop === true;
        }).length;
        const reportingCount = machineCards.filter(function (card) {
            return card.status_class !== "unknown";
        }).length;

        setText("plcOperatingStatus", machine.status, "N/A");
        setText(
            "plcOperatingDetail",
            reportingCount
                ? errorCount
                    ? errorCount + " alarm / emergency-stop signal(s)"
                    : reportingCount +
                      " of " +
                      machineCards.length +
                      " CNC machines reporting"
                : "No machine status available",
        );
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

        const signals = dashboard.plc_signals || {};
        let cobotStatus = "Unavailable";
        let cobotDetail = "Cobot PLC signal not available";
        if (signals.cobot_error === true) {
            cobotStatus = "Error";
            cobotDetail = "Cobot error signal is active";
            setStatusTone("plcCobotCard", "red");
        } else if (signals.cobot_auto === true) {
            cobotStatus = "Auto";
            cobotDetail = "Cobot is in automatic mode";
            setStatusTone("plcCobotCard", "green");
        } else if (signals.cobot_auto === false) {
            cobotStatus = "Not in Auto";
            cobotDetail = "Cobot automatic mode is inactive";
            setStatusTone("plcCobotCard", "neutral");
        } else {
            setStatusTone("plcCobotCard", "neutral");
        }
        setText("plcCobotStatus", cobotStatus);
        setText("plcCobotDetail", cobotDetail);
    }

    function renderKpis() {
        const production = dashboard.production_summary || {};
        const cobot = dashboard.cobot_performance || {};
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
        setText("plcCycleTime", formatDuration(dashboard.average_cycle_time));
        setText("plcLoadingTime", formatDuration(cobot.loading_seconds));
        setText("plcUnloadingTime", formatDuration(cobot.unloading_seconds));
        setText("plcCobotRunning", formatDuration(cobot.running_seconds));
        setText("plcCobotLoading", formatDuration(cobot.loading_seconds));
        setText("plcCobotUnloading", formatDuration(cobot.unloading_seconds));
        setText("plcCobotCycle", formatDuration(cobot.total_cycle_seconds));

        const combined = cobot.loading_unloading_seconds;
        const note = byId("plcCombinedLoadingNote");
        if (note) {
            note.textContent =
                combined == null
                    ? "Separate or combined cobot loading/unloading timers are not available."
                    : "Combined machine loading/unloading timer: " +
                      formatDuration(combined) +
                      ". Separate loading and unloading values are not reported.";
        }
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

    function renderCobotOperations() {
        const host = byId("plcCobotOperations");
        host.replaceChildren();
        const operations =
            dashboard.cobot_cycle && dashboard.cobot_cycle.operations
                ? dashboard.cobot_cycle.operations
                : {};
        const entries = Object.keys(operations);
        entries.forEach(function (key) {
            const operation = operations[key] || {};
            const row = document.createElement("div");
            row.className = "plc-operation";
            row.innerHTML =
                "<span>" +
                escapeHtml(operation.label || key) +
                "</span><strong>" +
                escapeHtml(formatDuration(operation.value)) +
                "</strong>";
            host.appendChild(row);
        });
        if (!entries.length) {
            const empty = document.createElement("p");
            empty.className = "plc-empty";
            empty.textContent = "No operation readings available.";
            host.appendChild(empty);
        }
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
            chartCanvas.hidden = true;
            chartEmpty.hidden = false;
            chartEmpty.textContent = "Chart.js could not be loaded.";
            return;
        }

        if (productionChart) productionChart.destroy();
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

    function renderAdditionalAnalytics() {
        const oee = dashboard.oee || {};
        ["oee", "availability", "performance", "quality"].forEach(
            function (key) {
                const value = oee[key];
                setText(
                    key === "oee"
                        ? "plcOeeValue"
                        : "plc" + key.charAt(0).toUpperCase() + key.slice(1),
                    value == null ? null : formatCount(value) + "%",
                );
            },
        );

        const production = dashboard.production_summary || {};
        setText("plcSummaryOutput", formatCount(production.total_output));
        setText("plcFinishedTray", formatCount(production.finished_tray));
        setText("plcTrayQty", formatCount(production.tray_quantity));

        const cycleRows = Array.isArray(dashboard.machine_cycle_rows)
            ? dashboard.machine_cycle_rows
            : [];
        const cycleBody = byId("plcCycleTable");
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
            if (item.chart) item.chart.destroy();
            item.canvas.hidden =
                !hasCompleteValues || typeof Chart === "undefined";
            item.empty.hidden =
                hasCompleteValues && typeof Chart !== "undefined";
            if (hasCompleteValues && typeof Chart !== "undefined") {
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
                if (index === 0) shiftBarChart = chart;
                else shiftDonutChart = chart;
            } else if (typeof Chart === "undefined") {
                item.empty.textContent = "Chart.js could not be loaded.";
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

    function renderAll() {
        updateSelectOptions();
        setPeriod(dashboard.period || activePeriod);
        renderStatusCards();
        renderKpis();
        renderMachines();
        renderMachineSummary();
        renderTable("plcCurrentTable", dashboard.current_shift_table, [
            "shift",
            "tray",
            "output",
        ]);
        renderTable("plcPreviousTable", dashboard.previous_shift_table, [
            "shift",
            "tray",
            "output",
        ]);
        renderSignals();
        renderCobotOperations();
        renderProductionChart();
        renderAdditionalAnalytics();
        setText("plcUpdatedAt", dashboard.last_update);
    }

    async function loadDashboard(options) {
        const range = periodRange(activePeriod);
        if (!range.start || !range.end) {
            if (activeController) {
                activeController.abort();
                activeController = null;
            }
            if (skeletonTimer) {
                window.clearTimeout(skeletonTimer);
                skeletonTimer = null;
            }
            dashboardContent.classList.remove("is-loading");
            dashboardContent.setAttribute("aria-busy", "false");
            statusNode.textContent = "Select both dates for the custom range.";
            statusNode.classList.add("is-error");
            return;
        }
        if (range.start > range.end) {
            if (activeController) {
                activeController.abort();
                activeController = null;
            }
            if (skeletonTimer) {
                window.clearTimeout(skeletonTimer);
                skeletonTimer = null;
            }
            dashboardContent.classList.remove("is-loading");
            dashboardContent.setAttribute("aria-busy", "false");
            statusNode.textContent =
                "End date cannot be earlier than start date.";
            statusNode.classList.add("is-error");
            return;
        }

        if (activeController) activeController.abort();
        const controller = new AbortController();
        activeController = controller;
        const showSkeleton = !options || options.showSkeleton !== false;
        if (skeletonTimer) {
            window.clearTimeout(skeletonTimer);
            skeletonTimer = null;
        }
        if (showSkeleton) {
            skeletonTimer = window.setTimeout(function () {
                if (activeController === controller) {
                    dashboardContent.classList.add("is-loading");
                    dashboardContent.setAttribute("aria-busy", "true");
                }
            }, 120);
        } else {
            dashboardContent.classList.remove("is-loading");
            dashboardContent.setAttribute("aria-busy", "false");
        }
        const params = new URLSearchParams({
            date: range.start,
            end_date: range.end,
            machine: machineSelect.value || "__all__",
            shift:
                activePeriod === "current"
                    ? "current"
                    : shiftSelect.value || "all",
            period: activePeriod,
        });
        const apiUrl = new URL(root.dataset.apiUrl, window.location.href);
        apiUrl.search = params.toString();
        const csrfInput = form.querySelector(
            'input[name="csrfmiddlewaretoken"]',
        );

        statusNode.classList.remove("is-error");
        statusNode.textContent = "Refreshing PLC data...";

        try {
            const response = await fetch(apiUrl.toString(), {
                method: "GET",
                credentials: "same-origin",
                cache: "no-store",
                signal: controller.signal,
                headers: {
                    Accept: "application/json",
                    ...(csrfInput ? { "X-CSRFToken": csrfInput.value } : {}),
                },
            });
            const result = await response.json();
            if (!response.ok || !result.success || !result.dashboard) {
                throw new Error(
                    result.error || "Could not load PLC snapshot data.",
                );
            }

            dashboard = result.dashboard;
            activePeriod = dashboard.period || activePeriod;
            root.dataset.period = activePeriod;
            renderAll();
            statusNode.classList.remove("is-error");
            statusNode.textContent =
                "Dashboard refreshed. Automatic updates every 15 seconds.";
        } catch (error) {
            if (error.name !== "AbortError") {
                statusNode.classList.add("is-error");
                statusNode.textContent =
                    error.message || "Could not load PLC snapshot data.";
                setConnectionState("Error", "The latest refresh failed.");
            }
        } finally {
            if (activeController === controller) {
                if (skeletonTimer) {
                    window.clearTimeout(skeletonTimer);
                    skeletonTimer = null;
                }
                dashboardContent.classList.remove("is-loading");
                dashboardContent.setAttribute("aria-busy", "false");
                activeController = null;
            }
        }
    }

    document.querySelectorAll(".plc-periods button").forEach(function (button) {
        button.addEventListener("click", function () {
            setPeriod(button.dataset.period);
            if (activePeriod !== "custom") loadDashboard();
        });
    });

    machineSelect.addEventListener("change", loadDashboard);
    shiftSelect.addEventListener("change", loadDashboard);
    startDate.addEventListener("change", function () {
        endDate.min = startDate.value;
        if (endDate.value && endDate.value < startDate.value) {
            endDate.value = startDate.value;
        }
        if (activePeriod === "custom" && endDate.value) loadDashboard();
    });
    endDate.addEventListener("change", function () {
        if (startDate.value && endDate.value < startDate.value) {
            endDate.value = startDate.value;
        }
        if (activePeriod === "custom" && startDate.value) loadDashboard();
    });
    form.addEventListener("submit", function (event) {
        event.preventDefault();
        loadDashboard();
    });
    extraDetails.addEventListener("toggle", renderShiftAnalytics);

    setPeriod(activePeriod);
    renderAll();
    window.setInterval(
        function () {
            if (
                document.visibilityState === "visible" &&
                activeController === null
            ) {
                loadDashboard({ showSkeleton: false });
            }
        },
        Math.max(5000, Number(root.dataset.refreshMs) || 15000),
    );
})();
