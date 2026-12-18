/**
 * Daily Dashboard — work_order_entry AJAX + Highcharts (single page)
 */
(function () {
    "use strict";

    const meta = document.getElementById("dd-meta");
    if (!meta) return;

    const API = meta.dataset.apiUrl;
    const dateInput = document.getElementById("dd-date");
    const machineSel = document.getElementById("dd-machine");
    const shiftSel = document.getElementById("dd-shift");
    const errorEl = document.getElementById("dd-error");
    const charts = {};

    let cachedMachineOptions = [];

    function fillShiftSelect(shiftOptions, selected) {
        if (!shiftSel || !shiftOptions || !shiftOptions.length) return;
        const cur = selected != null ? selected : shiftSel.value;
        shiftSel.innerHTML = "";
        shiftOptions.forEach(function (s) {
            const o = document.createElement("option");
            o.value = s.name;
            o.textContent = s.label || s.name;
            if (s.name === cur) o.selected = true;
            shiftSel.appendChild(o);
        });
        if (!shiftSel.value) shiftSel.value = "ALL";
    }

    function fillMachineSelect(options, selected) {
        if (!machineSel) return;
        const incoming = (options || []).filter(Boolean);
        if (incoming.length >= cachedMachineOptions.length) {
            cachedMachineOptions = incoming;
        }
        const list = cachedMachineOptions.length
            ? cachedMachineOptions
            : incoming;
        const cur =
            selected != null && selected !== undefined
                ? selected
                : machineSel.value;
        machineSel.innerHTML = '<option value="">All</option>';
        list.forEach(function (v) {
            const o = document.createElement("option");
            o.value = v;
            o.textContent = v;
            if (v === cur) o.selected = true;
            machineSel.appendChild(o);
        });
    }

    const HC = {
        chart: {
            backgroundColor: "transparent",
            style: { fontFamily: "inherit" },
        },
        title: { text: null },
        credits: { enabled: false },
        exporting: {
            enabled: true,
            buttons: {
                contextButton: {
                    menuItems: [
                        "downloadPNG",
                        "downloadJPEG",
                        "downloadPDF",
                        "downloadCSV",
                    ],
                },
            },
        },
    };

    function minsToLabel(m) {
        const n = Math.max(0, Math.round(Number(m) || 0));
        const h = Math.floor(n / 60);
        const mm = n % 60;
        return h + "h " + mm + "m";
    }

    function showError(msg) {
        if (!msg) {
            errorEl.classList.add("d-none");
            errorEl.textContent = "";
            return;
        }
        errorEl.textContent = msg;
        errorEl.classList.remove("d-none");
    }

    function setDateLabels(displayDate) {
        document.querySelectorAll(".dd-date-label").forEach(function (el) {
            el.textContent = displayDate;
        });
    }

    function showChartLoading() {
        document.querySelectorAll(".dd-chart").forEach(function (el) {
            el.classList.add("is-loading");
            if (!el.querySelector(".dd-chart-loading")) {
                el.insertAdjacentHTML(
                    "beforeend",
                    '<div class="dd-chart-loading" aria-hidden="true"><div class="dd-spinner"></div><span>Loading…</span></div>',
                );
            }
        });
    }

    function hideChartLoading() {
        document.querySelectorAll(".dd-chart").forEach(function (el) {
            el.classList.remove("is-loading");
            const ld = el.querySelector(".dd-chart-loading");
            if (ld) ld.remove();
        });
    }

    function destroyChart(key) {
        if (charts[key]) {
            charts[key].destroy();
            charts[key] = null;
        }
    }

    function emptyChart(containerId, message) {
        const el = document.getElementById(containerId);
        if (!el) return;
        el.innerHTML =
            '<div class="dd-empty-chart">' + (message || "No data") + "</div>";
    }

    function renderActivity(activity) {
        const map = {
            total_machines: activity.total_machines,
            missed_checkins: activity.missed_checkins,
            no_workorder: activity.no_workorder,
            run_time: activity.run_time,
            idle_time: activity.idle_time,
            downtime: activity.downtime,
        };
        Object.keys(map).forEach(function (key) {
            const card = document.querySelector(
                '[data-kpi="' + key + '"] strong',
            );
            if (card) card.textContent = map[key] == null ? "—" : map[key];
        });
        const detailEl = document.getElementById("dd-total-machines-detail");
        const detail = activity.total_machines_detail || {};
        if (detailEl) {
            if (detail.run_time || detail.idle_time || detail.downtime) {
                detailEl.textContent =
                    "Run " +
                    (detail.run_time || "00:00 hrs") +
                    " · Idle " +
                    (detail.idle_time || "00:00 hrs") +
                    " · Down " +
                    (detail.downtime || "00:00 hrs");
            } else {
                detailEl.textContent = "";
            }
        }
    }

    function renderMachinePerf(data) {
        destroyChart("perf");
        const machineEl = document.getElementById("dd-perf-machine");
        if (machineEl) machineEl.textContent = data.machine || "—";

        const series = [
            { name: "Run", y: Number(data.run_minutes) || 0, color: "#22c55e" },
            {
                name: "Idle",
                y: Number(data.idle_minutes) || 0,
                color: "#eab308",
            },
            {
                name: "Off Time",
                y: Number(data.off_minutes) || 0,
                color: "#1e3a8a",
            },
        ];
        const total = series.reduce(function (s, d) {
            return s + d.y;
        }, 0);
        if (total <= 0) {
            emptyChart("chart-machine-perf", "No machine time data");
            document.getElementById("dd-perf-legend").innerHTML = "";
            return;
        }

        charts.perf = Highcharts.chart(
            "chart-machine-perf",
            Highcharts.merge(HC, {
                chart: { type: "pie", height: 260 },
                plotOptions: {
                    pie: {
                        innerSize: "62%",
                        dataLabels: { enabled: false },
                        borderWidth: 0,
                    },
                },
                series: [{ name: "Time", data: series }],
                tooltip: {
                    pointFormatter: function () {
                        return "<b>" + minsToLabel(this.y) + "</b>";
                    },
                },
            }),
        );

        const labels = data.labels || {};
        const legendEl = document.getElementById("dd-perf-legend");
        if (legendEl) {
            legendEl.innerHTML = "";
            [
                ["#22c55e", labels.run || "Run"],
                ["#eab308", labels.idle || "Idle"],
                ["#1e3a8a", labels.off || "Off Time"],
            ].forEach(function (row) {
                const item = document.createElement("span");
                item.className = "dd-legend-item";

                const swatch = document.createElement("span");
                swatch.className = "dd-legend-swatch";
                swatch.style.backgroundColor = row[0];

                const text = document.createElement("span");
                text.textContent = row[1];

                item.appendChild(swatch);
                item.appendChild(text);
                legendEl.appendChild(item);
            });
        }
    }

    function renderBar(containerId, key, categories, values, options) {
        destroyChart(key);
        options = options || {};
        categories = categories || [];
        values = values || [];

        if (!categories.length) {
            emptyChart(
                containerId,
                options.emptyMsg || "No data for this date",
            );
            return;
        }

        const yAxis = {
            min: 0,
            title: { text: options.yTitle || "COUNT" },
            labels: { style: { fontSize: "10px" } },
        };
        if (options.yFormatter) {
            yAxis.labels.formatter = options.yFormatter;
        }

        const xAxis = {
            categories: categories,
            title: { text: options.xTitle || "Machines" },
            labels: {
                style: { fontSize: "10px" },
                rotation: options.xRotation || 0,
            },
        };

        charts[key] = Highcharts.chart(
            containerId,
            Highcharts.merge(HC, {
                chart: {
                    type: "column",
                    height: options.height || 280,
                },
                xAxis: xAxis,
                yAxis: yAxis,
                legend: { enabled: false },
                plotOptions: {
                    column: {
                        color: options.color || "#3b82f6",
                        borderRadius: 3,
                        borderWidth: 0,
                        pointPadding: 0.06,
                        groupPadding: 0.1,
                        maxPointWidth: 46,
                        minPointLength:
                            options.minPointLength == null
                                ? 3
                                : options.minPointLength,
                        dataLabels: {
                            enabled: true,
                            style: {
                                fontSize: "10px",
                                fontWeight: "600",
                                textOutline: "none",
                            },
                            formatter:
                                options.labelFormatter ||
                                function () {
                                    return this.y;
                                },
                        },
                    },
                },
                series: [{ name: options.seriesName || "Value", data: values }],
                tooltip: options.tooltip || { pointFormat: "<b>{point.y}</b>" },
            }),
        );
    }

    function renderProductionDay(data) {
        const totalEl = document.getElementById("dd-prod-day-total");
        console.log("renderProductionDay data:", data);
        if (totalEl) {
            totalEl.textContent = Number(data.total || 0).toLocaleString();
        }
        renderBar("chart-prod-day", "prodDay", data.categories, data.values, {
            seriesName: "Production Count",
            color: "#0ea5e9",
            xTitle: "Machines",
            yTitle: "PRODUCTION COUNT",
            emptyMsg: "No work_order_count in work_order_entry",
            minPointLength: 0,
        });
    }

    function renderStrokeDay(data) {
        document.getElementById("dd-stroke-day-total").textContent = Number(
            data.total || 0,
        ).toLocaleString();
        renderBar(
            "chart-stroke-day",
            "strokeDay",
            data.categories,
            data.values,
            {
                seriesName: "Stroke Count",
                color: "#0ea5e9",
                xTitle: "Machines",
                yTitle: "STROKE COUNT",
                emptyMsg: "No stroke_count in work_order_entry",
                minPointLength: 0,
            },
        );
    }

    function renderStrokeHour(data) {
        document.getElementById("dd-stroke-hour-total").textContent = Number(
            data.total || 0,
        ).toLocaleString();
        renderBar(
            "chart-stroke-hour",
            "strokeHour",
            data.categories,
            data.values,
            {
                seriesName: "Stroke Count",
                color: "#0ea5e9",
                xTitle: "HOURS",
                yTitle: "STROKE COUNT",
                emptyMsg: "No hourly stroke data",
                minPointLength: 0,
            },
        );
    }

    function renderStrokeMinute(data) {
        document.getElementById("dd-stroke-minute-total").textContent = Number(
            data.total || 0,
        ).toFixed(2);
        renderBar(
            "chart-stroke-minute",
            "strokeMinute",
            data.categories,
            data.values,
            {
                seriesName: "SPM",
                color: "#0ea5e9",
                xTitle: "Machines",
                yTitle: "SPM (strokes / run min)",
                emptyMsg: "No run time / stroke data",
                minPointLength: 0,
                labelFormatter: function () {
                    return this.y > 0 ? this.y : "0";
                },
                tooltip: {
                    pointFormatter: function () {
                        return (
                            "<b>" +
                            this.y +
                            " SPM</b><br/><span style='font-size:11px'>stroke_count ÷ running minutes</span>"
                        );
                    },
                },
            },
        );
    }

    function renderMachineDowntime(data) {
        document.getElementById("dd-mdt-total").textContent =
            data.total_label || "—";
        const labels = data.labels || [];
        renderBar(
            "chart-machine-dt",
            "machineDt",
            data.categories,
            data.values_minutes,
            {
                seriesName: "Downtime",
                color: "#0ea5e9",
                xTitle: "Machines",
                yTitle: "Duration (Hrs:min)",
                emptyMsg: "No machines registered",
                minPointLength: 0,
                yFormatter: function () {
                    return minsToLabel(this.value);
                },
                labelFormatter: function () {
                    return labels[this.point.index] || minsToLabel(this.y);
                },
                tooltip: {
                    pointFormatter: function () {
                        return (
                            "<b>" +
                            (labels[this.index] || minsToLabel(this.y)) +
                            "</b>"
                        );
                    },
                },
            },
        );
    }

    function renderPerDayMachine(data) {
        destroyChart("perDay");
        document.getElementById("dd-pdm-sub").textContent =
            data.subtitle || "All Machine";
        const categories = data.categories || [];
        const rawSeries = data.series || [];
        if (!categories.length) {
            emptyChart("chart-per-day-machine", "No machines registered");
            return;
        }
        if (!rawSeries.length) {
            rawSeries.push(
                {
                    name: "Run Time",
                    color: "#22c55e",
                    data: categories.map(function () {
                        return 0;
                    }),
                    labels: [],
                },
                {
                    name: "Idle Time",
                    color: "#eab308",
                    data: categories.map(function () {
                        return 0;
                    }),
                    labels: [],
                },
                {
                    name: "Off Time",
                    color: "#ef4444",
                    data: categories.map(function () {
                        return 0;
                    }),
                    labels: [],
                },
            );
        }
        const series = rawSeries.map(function (s) {
            return {
                name: s.name,
                color: s.color,
                data: s.data || [],
                dataLabels: {
                    enabled: true,
                    style: {
                        fontSize: "9px",
                        textOutline: "none",
                        color: "#fff",
                    },
                    formatter: function () {
                        if (!this.y) return "";
                        const lbls = s.labels || [];
                        return lbls[this.point.index] || minsToLabel(this.y);
                    },
                },
            };
        });
        charts.perDay = Highcharts.chart(
            "chart-per-day-machine",
            Highcharts.merge(HC, {
                chart: { type: "column", height: 300 },
                xAxis: {
                    categories: categories,
                    title: { text: "Machines" },
                    labels: { style: { fontSize: "9px" }, rotation: -25 },
                },
                yAxis: {
                    min: 0,
                    title: { text: "Total Duration (hrs:min)" },
                    labels: {
                        formatter: function () {
                            return minsToLabel(this.value);
                        },
                    },
                },
                legend: { align: "center", verticalAlign: "bottom" },
                plotOptions: {
                    column: {
                        stacking: "normal",
                        borderWidth: 0,
                        borderRadius: 2,
                        pointPadding: 0.06,
                        groupPadding: 0.1,
                        maxPointWidth: 46,
                    },
                },
                series: series,
                tooltip: {
                    shared: true,
                    formatter: function () {
                        let s = "<b>" + this.x + "</b>";
                        (this.points || []).forEach(function (p) {
                            if (p.y)
                                s +=
                                    "<br/>" +
                                    p.series.name +
                                    ": " +
                                    minsToLabel(p.y);
                        });
                        return s;
                    },
                },
            }),
        );
    }

    function renderDtEmployee(data) {
        destroyChart("emp");
        document.getElementById("dd-emp-total").textContent =
            data.total_label || "—";
        const categories = data.categories || [];
        const series = data.series || [];
        if (!categories.length || !series.length) {
            emptyChart("chart-dt-employee", "No employee downtime");
            return;
        }
        charts.emp = Highcharts.chart(
            "chart-dt-employee",
            Highcharts.merge(HC, {
                chart: { type: "column", height: 320 },
                xAxis: {
                    categories: categories,
                    labels: { style: { fontSize: "9px" }, rotation: -20 },
                },
                yAxis: {
                    min: 0,
                    title: { text: "Duration (hrs:min)" },
                    labels: {
                        formatter: function () {
                            return minsToLabel(this.value);
                        },
                    },
                },
                legend: {
                    align: "center",
                    verticalAlign: "bottom",
                    itemStyle: { fontSize: "10px" },
                },
                plotOptions: {
                    column: {
                        stacking: "normal",
                        borderWidth: 0,
                        borderRadius: 2,
                        pointPadding: 0.06,
                        groupPadding: 0.1,
                        maxPointWidth: 46,
                    },
                },
                series: series,
                tooltip: {
                    shared: true,
                    formatter: function () {
                        let s = "<b>" + this.x + "</b>";
                        (this.points || []).forEach(function (p) {
                            if (p.y)
                                s +=
                                    "<br/>" +
                                    p.series.name +
                                    ": " +
                                    minsToLabel(p.y);
                        });
                        return s;
                    },
                },
            }),
        );
    }

    function renderDtReason(data) {
        document.getElementById("dd-reason-total").textContent =
            data.total_label || "—";
        const labels = data.labels || [];
        renderBar(
            "chart-dt-reason",
            "reason",
            data.categories,
            data.values_minutes,
            {
                seriesName: "Duration",
                color: "#0ea5e9",
                xTitle: "Work Orders",
                yTitle: "Duration (Hrs:min)",
                height: 300,
                xRotation: -25,
                emptyMsg: "No downtime reasons",
                yFormatter: function () {
                    return minsToLabel(this.value);
                },
                labelFormatter: function () {
                    return labels[this.point.index] || minsToLabel(this.y);
                },
                tooltip: {
                    pointFormatter: function () {
                        return (
                            "<b>" +
                            (labels[this.index] || minsToLabel(this.y)) +
                            "</b>"
                        );
                    },
                },
            },
        );
    }

    function apply(data) {
        setDateLabels(data.date || meta.dataset.displayDate);
        fillShiftSelect(data.shift_options, data.selected_shift);
        const machineOpts =
            (data.machine_options && data.machine_options.length
                ? data.machine_options
                : null) ||
            (data.stroke_day && data.stroke_day.categories) ||
            (data.strokes_per_day && data.strokes_per_day.categories) ||
            [];
        fillMachineSelect(machineOpts, data.selected_machine);
        renderActivity(data.activity || {});
        renderMachinePerf(data.machine_performance || {});
        renderProductionDay(data.stroke_day || {});
        renderStrokeDay(data.strokes_per_day || {});
        renderStrokeHour(data.stroke_per_hour || {});
        renderStrokeMinute(data.stroke_per_minute || {});
        renderMachineDowntime(data.machine_downtime || {});
        renderPerDayMachine(data.per_day_machine || {});
        renderDtEmployee(data.downtime_employee || {});
        renderDtReason(data.downtime_reason || {});
    }

    function load() {
        const date = dateInput.value || meta.dataset.defaultDate;
        const machine = machineSel && machineSel.value ? machineSel.value : "";
        const shift = shiftSel && shiftSel.value ? shiftSel.value : "ALL";
        showError("");
        showChartLoading();
        let url = API + "?date=" + encodeURIComponent(date);
        if (machine) url += "&machine=" + encodeURIComponent(machine);
        url += "&shift=" + encodeURIComponent(shift);
        fetch(url, {
            credentials: "same-origin",
            headers: { Accept: "application/json" },
        })
            .then(function (res) {
                if (!res.ok) {
                    return res.json().then(function (body) {
                        throw new Error(
                            (body && body.error) ||
                                "Failed to load (" + res.status + ")",
                        );
                    });
                }
                return res.json();
            })
            .then(function (data) {
                hideChartLoading();
                apply(data);
            })
            .catch(function (err) {
                hideChartLoading();
                showError(err.message || "Load failed");
            });
    }

    document.getElementById("dd-refresh").addEventListener("click", load);
    dateInput.addEventListener("change", load);
    if (machineSel) machineSel.addEventListener("change", load);
    if (shiftSel) shiftSel.addEventListener("change", load);
    load();
})();
