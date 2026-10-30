const lightTheme = {
    chart: { backgroundColor: "#ffffff", style: { color: "#000000" } },
    title: { style: { color: "#000000" } },
    xAxis: {
        labels: { style: { color: "#000000" } },
        title: { style: { color: "#000000" } },
    },
    yAxis: {
        labels: { style: { color: "#000000" } },
        title: { style: { color: "#000000" } },
    },
    legend: { itemStyle: { color: "#000000" } },
    tooltip: { style: { color: "#000000" } },
};

const darkTheme = {
    chart: { backgroundColor: "#222738", style: { color: "#ffffff" } },
    title: { style: { color: "#ffffff" } },
    xAxis: {
        labels: { style: { color: "#ffffff" } },
        title: { style: { color: "#ffffff" } },
    },
    yAxis: {
        labels: { style: { color: "#ffffff" } },
        title: { style: { color: "#ffffff" } },
    },
    legend: { itemStyle: { color: "#ffffff" } },
    tooltip: { style: { color: "#ffffff" } },
};

$(document).ready(function () {
    const configEl = document.getElementById("dashboard-config");
    const config = {
        selected_project: (configEl && configEl.dataset.selectedProject) || "",
        selected_cell: (configEl && configEl.dataset.selectedCell) || "",
        selected_machine: (configEl && configEl.dataset.selectedMachine) || "",
        plant_code: (configEl && configEl.dataset.plantCode) || "",
    };
    const baseUrl = "/machine_dashboard/api";

    const savedTheme = localStorage.getItem("selectedTheme") || "light";
    Highcharts.setOptions(savedTheme === "dark" ? darkTheme : lightTheme);

    document.querySelectorAll('[data-setting="color-mode"]').forEach((btn) => {
        btn.addEventListener("click", function () {
            const selected = this.getAttribute("data-value");
            localStorage.setItem("selectedTheme", selected);
            location.reload();
        });
    });

    $("#Unplanneddowntime").DataTable({
        paging: true,
        searching: true,
        ordering: true,
        info: true,
        responsive: true,
    });

    const toggleButton = document.getElementById("toggle-filters-btn");
    const filtersSection = document.getElementById("date-filters");
    const buttonText = document.getElementById("filter-btn-text");
    if (toggleButton && filtersSection && buttonText) {
        buttonText.textContent = filtersSection.classList.contains("hidden")
            ? "Show Filters"
            : "Hide Filters";
        toggleButton.addEventListener("click", function () {
            filtersSection.classList.toggle("hidden");
            buttonText.textContent = filtersSection.classList.contains("hidden")
                ? "Show Filters"
                : "Hide Filters";
        });
    }

    if (!document.getElementById("machine-oee-chart")) {
        return;
    }

    function syncSummaryProgressBars() {
        const keys = ["overall_oee", "availability", "performance", "quality"];
        keys.forEach((key) => {
            const valEl = document.getElementById(`${key}_value`);
            const progEl = document.getElementById(`${key}_progress`);
            if (!valEl || !progEl) return;
            let pct = parseFloat(
                String(valEl.textContent).replace("%", "").trim(),
            );
            if (Number.isNaN(pct)) pct = 0;
            pct = Math.min(100, Math.max(0, pct));
            progEl.style.width = `${pct}%`;
        });
    }

    function getQueryParams() {
        const params = {};
        const searchParams = new URLSearchParams(window.location.search);
        if (config.selected_project) params.project = config.selected_project;
        if (config.selected_cell) params.cell = config.selected_cell;
        if (config.selected_machine) params.machine = config.selected_machine;
        return params;
    }

    function buildApiUrl(endpoint) {
        const params = new URLSearchParams();
        if (config.selected_project)
            params.set("project", config.selected_project);
        if (config.selected_cell) params.set("cell", config.selected_cell);
        if (config.selected_machine)
            params.set("machine", config.selected_machine);
        return `${baseUrl}/${endpoint}/?${params.toString()}`;
    }

    function updateSummaryCards(summary) {
        const safe = summary || {
            availability: 0,
            performance: 0,
            quality: 0,
            overall_oee: 0,
        };
        const fields = [
            "availability",
            "performance",
            "quality",
            "overall_oee",
        ];
        fields.forEach((key) => {
            const valEl = document.getElementById(`${key}_value`);
            const progEl = document.getElementById(`${key}_progress`);
            if (valEl) {
                const val = Number(safe[key]) || 0;
                valEl.textContent = `${val.toFixed(2)}%`;
            }
            if (progEl) {
                const val = Number(safe[key]) || 0;
                const pct = Math.min(100, Math.max(0, val));
                progEl.style.width = `${pct}%`;
            }
        });
    }

    function showChartError(chartId, msg) {
        const el = document.getElementById(chartId);
        if (el) {
            el.innerHTML = `<div class="text-danger text-center py-3">${msg}</div>`;
        }
    }

    function showError(msg) {
        const containers = [
            "oee-loading",
            "count-loading",
            "runtime-loading",
            "reasons-loading",
            "planned-loading",
            "stroke-loading",
            "machine-cards-loading",
        ];
        containers.forEach((id) => {
            const el = document.getElementById(id);
            if (el) {
                el.innerHTML = `<div class="text-danger text-center">${msg}</div>`;
            }
        });
    }

    function renderMachineCards(oeeResults) {
        const container = document.getElementById("machine-cards-container");
        if (!container) return;

        let html = "";
        (oeeResults || []).forEach((result) => {
            const badgeClass = result.has_data ? "bg-success" : "bg-secondary";
            const badgeText = result.has_data ? "ON" : "No Data";
            const availColor =
                result.availability >= 90
                    ? "text-success"
                    : result.availability >= 80
                      ? "text-warning"
                      : "text-danger";
            const perfColor =
                result.performance >= 95
                    ? "text-success"
                    : result.performance >= 85
                      ? "text-warning"
                      : "text-danger";
            const qualColor =
                result.quality >= 99
                    ? "text-success"
                    : result.quality >= 95
                      ? "text-warning"
                      : "text-danger";

            html += `
        <div class="col-6 col-sm-4 col-md-3 col-lg-2">
          <div class="card machine-card shadow-sm border-0 h-100 position-relative" data-machine="${result.machine}" role="button" tabindex="0">
            <div class="card-header bg-white border-0 pb-1 px-2 pt-2 d-flex justify-content-between align-items-center">
              <h6 class="card-title mb-0 text-primary small">${result.machine}</h6>
              <span class="badge ${badgeClass} small-badge">
                <i class="fas fa-power-off me-1"></i>
                ${badgeText}
              </span>
            </div>
            <div class="hover-metrics p-2">
              <div class="metric small d-flex justify-content-between">
                <span>Availability</span>
                <span class="${availColor}">${result.availability}%</span>
              </div>
              <div class="metric small d-flex justify-content-between">
                <span>Performance</span>
                <span class="${perfColor}">${result.performance}%</span>
              </div>
              <div class="metric small d-flex justify-content-between">
                <span>Quality</span>
                <span class="${qualColor}">${result.quality}%</span>
              </div>
            </div>
          </div>
        </div>
      `;
        });

        if (!oeeResults || oeeResults.length === 0) {
            html = `
        <div class="col-12">
          <div class="card text-center py-5">
            <div class="card-body">
              <i class="fas fa-industry fa-3x text-muted mb-3"></i>
              <h5 class="text-muted">No machines found for this filter</h5>
            </div>
          </div>
        </div>
      `;
        }

        container.innerHTML = html;
        attachCardClickHandlers();
    }

    function attachCardClickHandlers() {
        document
            .querySelectorAll(".machine-card[data-machine]")
            .forEach((card) => {
                if (card._handlerAttached) return;
                card._handlerAttached = true;

                card.addEventListener("click", function () {
                    const machine = this.getAttribute("data-machine");
                    if (!machine) return;
                    const select = document.getElementById("machine-select");
                    if (select) select.value = machine;
                    config.selected_machine = machine;

                    document
                        .querySelectorAll(".machine-card.selected")
                        .forEach((c) => c.classList.remove("selected"));
                    this.classList.add("selected");

                    refreshCharts();
                });

                card.addEventListener("keydown", function (e) {
                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        this.click();
                    }
                });
            });
    }

    function machineHasData(d) {
        if (!d) return false;
        if (d.has_data === false) return false;
        if (d.data_source === "No Data") return false;
        return true;
    }

    function formatMinutesAsHours(mins) {
        const m = Number(mins) || 0;
        if (m >= 60) {
            const hours = Math.floor(m / 60);
            const minutes = Math.round(m % 60);
            return minutes > 0 ? `${hours}hr ${minutes}min` : `${hours}hr`;
        }
        return `${Math.round(m)}min`;
    }

    const colors = [
        "#7cb5ec",
        "#434348",
        "#90ed7d",
        "#f7a35c",
        "#8085e9",
        "#f15c80",
        "#e4d354",
        "#2b908f",
        "#f45b5b",
        "#91e8e1",
    ];
    const NO_DATA_COLOR = "#c5c8ce";

    function oeeBarColor(d, i) {
        if (!machineHasData(d)) return NO_DATA_COLOR;
        return colors[i % colors.length];
    }

    function renderOeeChart(chartData, machineCellMap) {
        const chartEl = document.getElementById("oee-loading");
        if (chartEl) chartEl.remove();

        const coloredChartData = (chartData || []).map((d, i) => ({
            ...d,
            y: Number(d.y) || 0,
            color: oeeBarColor(d, i),
            has_data: machineHasData(d),
        }));

        Highcharts.chart("machine-oee-chart", {
            chart: {
                type: "column",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
            },
            title: {
                text: "Machine Overall Equipment Effectiveness (OEE)",
                style: {
                    color: savedTheme === "dark" ? "#ffffff" : "#007bff",
                    fontWeight: "bold",
                    fontSize: "16px",
                },
            },
            xAxis: {
                categories: coloredChartData.map((d) => d.name),
                title: {
                    text: "Machine Names",
                    style: { fontWeight: "bold" },
                },
                labels: {
                    style: {
                        fontSize: "12px",
                        fontWeight: "bold",
                    },
                },
            },
            yAxis: {
                min: 0,
                max: 110,
                title: {
                    text: "OEE Percentage (%)",
                    style: { fontWeight: "bold" },
                },
                plotLines: [
                    {
                        color: savedTheme === "dark" ? "#ff6b6b" : "#dc3545",
                        width: 2,
                        value: 100,
                        dashStyle: "shortdash",
                        label: {
                            text: "Good-Class (100%)",
                            align: "right",
                            style: {
                                color:
                                    savedTheme === "dark"
                                        ? "#ff6b6b"
                                        : "#dc3545",
                            },
                        },
                    },
                    {
                        color: savedTheme === "dark" ? "#51cf66" : "#28a745",
                        width: 2,
                        value: 65,
                        dashStyle: "shortdash",
                        label: {
                            text: "Average (65%)",
                            align: "right",
                            style: {
                                color:
                                    savedTheme === "dark"
                                        ? "#51cf66"
                                        : "#28a745",
                            },
                        },
                    },
                ],
            },
            tooltip: {
                useHTML: true,
                formatter: function () {
                    const d = this.point.options;
                    const hasData = machineHasData(d);
                    if (!hasData) {
                        return `
              <div style="padding: 10px; min-width: 180px;">
                <div style="font-size: 14px; font-weight: bold; margin-bottom: 8px; color: #6c757d;">
                  ${d.name}
                </div>
                <div style="background: #e9ecef; padding: 8px; border-radius: 4px;">
                  <strong>No data today</strong><br/>
                  <small>OEE / counts = 0 until production starts</small>
                </div>
              </div>
            `;
                    }
                    const getStatus = (value) => {
                        if (value >= 100) return "Good-Class";
                        if (value >= 65) return "Good";
                        if (value >= 20) return "Average";
                        return "Poor";
                    };

                    return `
            <div style="padding: 10px; min-width: 200px;">
              <div style="font-size: 14px; font-weight: bold; margin-bottom: 10px; color: ${this.color}">
                ${d.name}
              </div>
              <div style="background: ${d.y >= 65 ? "#d4edda" : "#f8d7da"}; padding: 8px; border-radius: 4px; margin-bottom: 8px;">
                <strong>OEE: ${d.y}%</strong><br/>
                <small>Status: ${getStatus(d.y)}</small>
              </div>
              <table style="width: 100%; font-size: 12px;">
                <tr><td>Availability:</td><td style="text-align: right"><strong>${d.availability}%</strong></td></tr>
                <tr><td>Performance:</td><td style="text-align: right"><strong>${d.performance}%</strong></td></tr>
                <tr><td>Quality:</td><td style="text-align: right"><strong>${d.quality}%</strong></td></tr>
              </table>
            </div>
          `;
                },
            },
            plotOptions: {
                column: {
                    borderRadius: 4,
                    cursor: "pointer",
                    minPointLength: 4,
                    dataLabels: {
                        enabled: true,
                        formatter: function () {
                            if (!machineHasData(this.point.options))
                                return "No Data";
                            return `${this.y}%`;
                        },
                        style: {
                            fontSize: "11px",
                            fontWeight: "bold",
                            textOutline: "none",
                        },
                    },
                    point: {
                        events: {
                            click: function () {
                                const select =
                                    document.getElementById("machine-select");
                                if (select) select.value = this.name;
                                config.selected_machine = this.name;

                                document
                                    .querySelectorAll(".machine-card.selected")
                                    .forEach((c) =>
                                        c.classList.remove("selected"),
                                    );
                                try {
                                    const sel = document.querySelector(
                                        `.machine-card[data-machine="${this.name.replace(/"/g, '\\"')}"]`,
                                    );
                                    if (sel) sel.classList.add("selected");
                                } catch (err) {
                                    /* ignore selector issues */
                                }

                                refreshCharts();
                            },
                        },
                    },
                },
            },
            legend: {
                enabled: false,
            },
            credits: { enabled: false },
            series: [
                {
                    name: "Overall OEE",
                    data: coloredChartData,
                    colorByPoint: true,
                },
            ],
        });
    }

    function renderCountChart(countData) {
        const chartEl = document.getElementById("count-loading");
        if (chartEl) chartEl.remove();

        Highcharts.chart("count-pie-chart", {
            chart: {
                type: "pie",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
                spacingBottom: 10,
            },
            title: {
                text: "Production Analysis",
                style: {
                    color: savedTheme === "dark" ? "#ffffff" : "#28a745",
                    fontWeight: "bold",
                    fontSize: "16px",
                },
            },
            tooltip: {
                useHTML: true,
                formatter: function () {
                    const total = this.series.data.reduce(
                        (sum, point) => sum + point.y,
                        0,
                    );
                    const percentage = ((this.point.y / total) * 100).toFixed(
                        1,
                    );
                    return `
            <div style="padding: 8px; min-width: 180px;">
              <div style="font-weight: bold; color: ${this.point.color}; margin-bottom: 5px;">
                ${this.point.name}
              </div>
              <div>Count: <strong>${Highcharts.numberFormat(this.point.y, 0)}</strong></div>
            </div>
          `;
                },
            },
            plotOptions: {
                pie: {
                    innerSize: "30%",
                    center: ["50%", "45%"],
                    dataLabels: { enabled: false },
                    showInLegend: true,
                },
            },
            legend: {
                layout: "horizontal",
                align: "center",
                verticalAlign: "bottom",
                y: -20,
                itemDistance: 20,
                itemStyle: {
                    color: savedTheme === "dark" ? "#ffffff" : "#333333",
                    fontSize: "11px",
                    fontWeight: "normal",
                },
                labelFormatter: function () {
                    const total = this.series.data.reduce(
                        (sum, point) => sum + point.y,
                        0,
                    );
                    const percentage = ((this.y / total) * 100).toFixed(1);
                    return `<span style="color:${this.color}">●</span> ${this.name}: <b>${Highcharts.numberFormat(this.y, 0)}</b>`;
                },
            },
            credits: { enabled: false },
            series: [
                {
                    name: "Production Count",
                    colorByPoint: true,
                    data: (countData || []).map((item) => {
                        if (item.name.toLowerCase().includes("reject")) {
                            return { ...item, color: "#ff0000" };
                        }
                        return item;
                    }),
                },
            ],
        });
    }

    function renderRuntimeDowntimeChart(data) {
        const chartEl = document.getElementById("runtime-loading");
        if (chartEl) chartEl.remove();

        // Convert hours → minutes for display
        function fmtDowntimeVal(hours) {
            const mins = Number(hours || 0) * 60;
            if (mins < 60) return `${Math.round(mins)}min`;
            const h = Math.floor(mins / 60);
            const m = Math.round(mins % 60);
            return m > 0 ? `${h}hr ${m}min` : `${h}hr`;
        }

        Highcharts.chart("unplanned-downtime-chart", {
            chart: {
                type: "column",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
            },
            title: {
                text: "Downtime (Hours)",
                style: {
                    color: savedTheme === "dark" ? "#ffffff" : "#007bff",
                    fontWeight: "bold",
                    fontSize: "16px",
                },
            },
            xAxis: {
                categories: (data || []).map((d) => d.machine),
                title: { text: "Machine" },
            },
            yAxis: {
                min: 0,
                title: { text: "Hours" },
                labels: {
                    formatter: function () {
                        return fmtDowntimeVal(this.value);
                    },
                },
            },
            tooltip: {
                useHTML: true,
                formatter: function () {
                    const row = (data || [])[this.point.index] || {};
                    return `<b>${this.x}</b><br/>Downtime: <b>${fmtDowntimeVal(row.downtime || 0)}</b>`;
                },
            },
            plotOptions: {
                column: {
                    borderRadius: 4,
                    minPointLength: 4,
                    dataLabels: {
                        enabled: true,
                        formatter: function () {
                            return fmtDowntimeVal(this.y);
                        },
                    },
                },
            },
            series: [
                {
                    name: "Downtime",
                    data: (data || []).map((d) => ({
                        name: d.machine,
                        y: Number(d.downtime || 0),
                        color: "#f2994a",
                    })),
                },
            ],
            credits: { enabled: false },
        });
    }

    function renderDowntimeChart(downtimeHoursData) {
        const chartEl = document.getElementById("runtime-loading");
        if (chartEl) chartEl.remove();

        Highcharts.chart("unplanned-downtime-chart", {
            chart: {
                type: "column",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
            },
            title: {
                text: "Total Downtime (Minute and Hrs)",
                style: {
                    color: savedTheme === "dark" ? "#ffffff" : "#ffc107",
                    fontWeight: "bold",
                    fontSize: "16px",
                },
            },
            xAxis: {
                categories: (downtimeHoursData || []).map((d) => d.name),
                title: { text: "Machine" },
            },
            yAxis: {
                min: 0,
                title: { text: "Minutes" },
                labels: {
                    formatter: function () {
                        return formatMinutesAsHours(this.value);
                    },
                },
            },
            tooltip: {
                useHTML: true,
                formatter: function () {
                    const d = (downtimeHoursData || [])[this.point.index] || {};
                    const m = this.point ? this.point.y : this.y;
                    if (!machineHasData(d) && !(Number(m) > 0)) {
                        return `<b>${this.x}</b><br/>No data today`;
                    }
                    return `<b>${this.x}</b><br/>Unplanned: <b>${formatMinutesAsHours(m)}</b>`;
                },
            },
            plotOptions: {
                column: {
                    borderRadius: 4,
                    minPointLength: 4,
                    dataLabels: {
                        enabled: true,
                        formatter: function () {
                            const d =
                                (downtimeHoursData || [])[this.point.index] ||
                                {};
                            if (!machineHasData(d) && !(Number(this.y) > 0))
                                return "No Data";
                            return formatMinutesAsHours(this.y);
                        },
                    },
                },
            },
            series: [
                {
                    name: "Unplanned Minutes",
                    colorByPoint: true,
                    data: (downtimeHoursData || []).map((d) => ({
                        name: d.name,
                        y: d.unplanned || 0,
                        status: d.status,
                        color: machineHasData(d) ? "#ff7f0e" : NO_DATA_COLOR,
                    })),
                },
            ],
            credits: { enabled: false },
        });
    }

    function renderRejectionChart(rejectionLossData) {
        const chartEl = document.getElementById("rejection-loading");
        if (chartEl) chartEl.remove();

        Highcharts.chart("rejection-loss-chart", {
            chart: {
                type: "bar",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
            },
            title: {
                text: "Rejection Loss",
                style: {
                    color: savedTheme === "dark" ? "#ffffff" : "#d63384",
                    fontWeight: "bold",
                    fontSize: "16px",
                },
            },
            xAxis: {
                categories: (rejectionLossData || []).map((d) => d.machine),
                title: { text: "Machine" },
            },
            yAxis: {
                min: 0,
                title: { text: "Loss Amount" },
            },
            tooltip: {
                useHTML: true,
                formatter: function () {
                    return `<b>${this.x}</b><br/>Rejected: <b>${Highcharts.numberFormat(this.point.y || 0, 0)}</b>`;
                },
            },
            series: [
                {
                    name: "Revenue Loss",
                    data: (rejectionLossData || []).map((d) => ({
                        name: d.machine,
                        y: Number(d.revenue_loss_rejection || 0),
                        color: machineHasData(d) ? "#d63384" : NO_DATA_COLOR,
                    })),
                },
            ],
            credits: { enabled: false },
        });
    }

    function renderReasonsChart(unplannedReasonsData) {
        const chartEl = document.getElementById("reasons-loading");
        if (chartEl) chartEl.remove();

        Highcharts.chart("unplanned-reasons-chart", {
            chart: {
                type: "pie",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
                spacingBottom: 10,
                events: {
                    render: function () {
                        const chart = this;
                        const series = chart.series[0];
                        if (!series || !series.center) return;
                        const totalMinutes = series.data.reduce(
                            (sum, p) => sum + (p.y || 0),
                            0,
                        );
                        const totalText = formatMinutesAsHours(totalMinutes);
                        const centerX = series.center[0] + chart.plotLeft;
                        const centerY = series.center[1] + chart.plotTop;
                        const labelHTML = `
              <span style="font-size:14px;color:${savedTheme === "dark" ? "#aaa" : "#666"}">
                Total
              </span><br/>
              <span style="font-size:18px;font-weight:bold;color:${savedTheme === "dark" ? "#fff" : "#000"}">
                ${totalText}
              </span>
            `;
                        if (!chart.centerLabel) {
                            chart.centerLabel = chart.renderer
                                .label(labelHTML, centerX, centerY)
                                .css({ textAlign: "center" })
                                .attr({ align: "center", zIndex: 5 })
                                .add();
                        } else {
                            chart.centerLabel.attr({
                                text: labelHTML,
                                x: centerX,
                                y: centerY,
                            });
                        }
                    },
                },
            },
            title: {
                text: "Downtime Reasons",
                style: {
                    color: savedTheme === "dark" ? "#ffffff" : "#dc3545",
                    fontWeight: "bold",
                    fontSize: "16px",
                },
            },
            tooltip: {
                useHTML: true,
                formatter: function () {
                    return `<b>${this.point.name}</b><br/>${formatMinutesAsHours(this.point.y)}`;
                },
            },
            legend: {
                align: "right",
                verticalAlign: "middle",
                layout: "vertical",
                maxHeight: 220,
                navigation: {
                    enabled: true,
                    arrowSize: 12,
                    style: { color: savedTheme === "dark" ? "#fff" : "#000" },
                },
                itemStyle: { fontSize: "12px", fontWeight: "500" },
                labelFormatter: function () {
                    return `
            <span style="color:${this.color};font-weight:bold">●</span>
            ${this.name} : ${formatMinutesAsHours(this.y)}
          `;
                },
                useHTML: true,
            },
            plotOptions: {
                pie: {
                    innerSize: "60%",
                    center: ["38%", "50%"],
                    allowPointSelect: true,
                    cursor: "pointer",
                    dataLabels: { enabled: false },
                    showInLegend: true,
                },
            },
            series: [
                {
                    name: "Unplanned Minutes",
                    colorByPoint: true,
                    data:
                        unplannedReasonsData && unplannedReasonsData.length
                            ? unplannedReasonsData
                            : [{ name: "No Data", y: 0 }],
                },
            ],
            credits: { enabled: false },
        });
    }

    function renderStrokeChart(strokeData) {
        const chartEl = document.getElementById("stroke-loading");
        if (chartEl) chartEl.remove();

        const hasStrokeData = strokeData && strokeData.length > 0;
        const strokeCategories = hasStrokeData
            ? strokeData.map((d) => d.machine)
            : ["No Data"];
        const strokeSeriesData = hasStrokeData
            ? strokeData.map((d) => d.total_stroke || d.stroke || 0)
            : [null];

        const strokeChartEl = document.getElementById("stroke-count-chart");
        if (strokeChartEl) {
            Highcharts.chart("stroke-count-chart", {
                chart: {
                    type: "column",
                    backgroundColor:
                        savedTheme === "dark" ? "#222738" : "#ffffff",
                },
                title: {
                    text: hasStrokeData
                        ? "Stroke Count (by Machine)"
                        : "Stroke Count (No Data Today)",
                    style: { color: "#ffc107", fontWeight: "bold" },
                },
                xAxis: {
                    categories: strokeCategories,
                    title: { text: "Machine", style: { fontWeight: "bold" } },
                },
                yAxis: {
                    min: 0,
                    title: {
                        text: "Stroke Count",
                        style: { fontWeight: "bold" },
                    },
                },
                tooltip: { enabled: hasStrokeData },
                plotOptions: {
                    column: {
                        borderRadius: 4,
                        dataLabels: {
                            enabled: true,
                            inside: false,
                            style: {
                                fontWeight: "bold",
                                color:
                                    savedTheme === "dark"
                                        ? "#ffffff"
                                        : "#000000",
                                textOutline: "none",
                            },
                        },
                    },
                },
                series: [
                    {
                        name: "Stroke Count",
                        data: strokeSeriesData,
                        color: "#2ca02c",
                    },
                ],
                credits: { enabled: false },
            });
        }
    }

    function renderPlannedVsActual(plannedActualData) {
        const chartEl = document.getElementById("planned-loading");
        if (chartEl) chartEl.remove();

        const planMap = {};
        const list = Array.isArray(plannedActualData)
            ? plannedActualData
            : Object.entries(plannedActualData || {}).map(
                  ([machine, value]) => ({
                      machine,
                      planned:
                          value && (value.planned ?? value.planned_qty ?? 0),
                      actual: value && (value.actual ?? value.actual_qty ?? 0),
                  }),
              );

        list.forEach((item) => {
            const machine = item && item.machine;
            if (!machine) return;
            const planned = Number(item.planned ?? item.planned_qty ?? 0) || 0;
            const actual = Number(item.actual ?? item.actual_qty ?? 0) || 0;
            const effectivePlanned = planned > 0 ? planned : actual;
            planMap[machine] = {
                planned: effectivePlanned,
                actual: actual,
            };
        });

        const categories = Object.keys(planMap).length
            ? Object.keys(planMap)
            : ["No Data"];
        const plannedData = categories.map((m) => {
            if (m === "No Data") {
                return { y: 0, color: NO_DATA_COLOR };
            }
            const hasAny =
                (planMap[m].planned || 0) > 0 || (planMap[m].actual || 0) > 0;
            return {
                y: planMap[m].planned,
                color: hasAny ? "#c9157e" : NO_DATA_COLOR,
            };
        });
        const actualData = categories.map((m) => {
            if (m === "No Data") {
                return { y: 0, color: NO_DATA_COLOR };
            }
            const hasAny =
                (planMap[m].planned || 0) > 0 || (planMap[m].actual || 0) > 0;
            return {
                y: planMap[m].actual,
                color: hasAny ? "#3fb328" : NO_DATA_COLOR,
            };
        });

        const plannedVsActualEl = document.getElementById(
            "planned-vs-actual-chart",
        );
        if (plannedVsActualEl) {
            Highcharts.chart("planned-vs-actual-chart", {
                chart: { type: "column" },
                title: {
                    text: "Planned vs Actual (QTY)",
                    style: { color: "#17a2b8", fontWeight: "bold" },
                },
                xAxis: {
                    categories,
                    title: { text: "Machine" },
                    crosshair: true,
                },
                yAxis: { min: 0, title: { text: "Quantity (QTY)" } },
                tooltip: {
                    shared: true,
                    useHTML: true,
                    headerFormat: "<b>{point.key}</b><table>",
                    pointFormat:
                        '<tr><td style="color:{series.color}">●</td><td>{series.name}: </td><td style="text-align:right"><b>{point.y}</b></td></tr>',
                    footerFormat: "</table>",
                },
                plotOptions: {
                    column: {
                        pointPadding: 0.2,
                        borderWidth: 0,
                        minPointLength: 4,
                        dataLabels: {
                            enabled: true,
                            formatter: function () {
                                return Highcharts.numberFormat(
                                    this.y,
                                    0,
                                    ".",
                                    ",",
                                );
                            },
                            style: {
                                fontSize: "11px",
                                fontWeight: "bold",
                                textOutline: "none",
                                color:
                                    savedTheme === "dark"
                                        ? "#ffffff"
                                        : "#000000",
                            },
                        },
                    },
                },
                series: [
                    { name: "Planned", data: plannedData, color: "#c9157e" },
                    { name: "Actual", data: actualData, color: "#3fb328" },
                ],
                credits: { enabled: false },
            });
        }
    }

    function updateMachineSelect(machineCellMap) {
        const machineSelect = document.getElementById("machine-select");
        const cellSelect = document.getElementById("cell-select");
        if (!machineSelect || !cellSelect) return;

        const prevSelection = machineSelect.value;
        machineSelect.innerHTML = '<option value="">All Machines</option>';

        const filtered = cellSelect.value
            ? machineCellMap.filter(
                  (m) => String(m.cell_id) === String(cellSelect.value),
              )
            : machineCellMap;

        filtered.forEach((m) => {
            const opt = document.createElement("option");
            opt.value = m.machine_name;
            opt.textContent = m.machine_name;
            machineSelect.appendChild(opt);
        });

        if (
            prevSelection &&
            [...machineSelect.options].some((o) => o.value === prevSelection)
        ) {
            machineSelect.value = prevSelection;
        } else {
            machineSelect.value = "";
        }
    }

    const API_TIMEOUT = 120000;
    const CHART_ENDPOINTS = [
        { name: "chart/oee", loadingId: "oee-loading" },
        { name: "chart/runtime-downtime", loadingId: "runtime-loading" },
        { name: "chart/counts", loadingId: "count-loading" },
        { name: "unplanned-reasons", loadingId: "reasons-loading" },
        { name: "planned-actual", loadingId: "planned-loading" },
        { name: "stroke", loadingId: "stroke-loading" },
    ];

    let inFlight = {};
    let dashboardLoadToken = 0;

    function apiGet(endpoint) {
        if (inFlight[endpoint]) {
            return inFlight[endpoint];
        }
        const req = $.ajax({
            url: buildApiUrl(endpoint),
            method: "GET",
            dataType: "json",
            timeout: API_TIMEOUT,
            headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        inFlight[endpoint] = req;
        req.always(function () {
            delete inFlight[endpoint];
        });
        return req;
    }

    function loadEndpoint(ep) {
        return apiGet(ep.name)
            .then(function (data) {
                return { status: "fulfilled", endpoint: ep, data };
            })
            .catch(function (jqXHR) {
                return { status: "rejected", endpoint: ep, error: jqXHR };
            });
    }

    function renderResult(result) {
        const ep = result.endpoint;

        if (result.status === "rejected") {
            const xhr = result.error;
            if (xhr && xhr.status === 401) {
                showError("Session expired. Please sign in again.");
            } else if (ep && ep.loadingId) {
                showChartError(
                    ep.loadingId,
                    "Failed to load data. Try refreshing.",
                );
                console.error(
                    "API error:",
                    ep.name,
                    xhr ? xhr.status : "unknown",
                );
            }
            return;
        }

        const data = result.data || {};

        switch (ep.name) {
            case "kpi":
                updateSummaryCards(data.overall_summary || {});
                renderMachineCards(data.oee_results || []);
                break;

            case "chart/oee":
                renderOeeChart(data.chart_data, data.machine_cell_map);
                if (data.machine_cell_map) {
                    updateMachineSelect(data.machine_cell_map);
                }
                break;

            case "chart/runtime-downtime":
                if (typeof renderRuntimeDowntimeChart === "function") {
                    renderRuntimeDowntimeChart(
                        data.runtime_downtime_data || [],
                    );
                }
                break;

            case "chart/counts":
                renderCountChart(data.count_data || []);
                break;

            case "chart/downtime-hours":
                renderDowntimeChart(data.downtime_hours_data || []);
                break;

            case "unplanned-reasons":
                renderReasonsChart(data.unplanned_reasons_data || []);
                break;

            case "planned-actual":
                renderPlannedVsActual(data.planned_actual_data || []);
                break;

            case "stroke":
                renderStrokeChart(data.stroke_data || []);
                break;
        }
    }

    function loadAllData() {
        const currentToken = ++dashboardLoadToken;
        const kpiEp = { name: "kpi", loadingId: "machine-cards-loading" };

        loadEndpoint(kpiEp).then(function (result) {
            if (currentToken !== dashboardLoadToken) return;
            renderResult(result);
        });

        CHART_ENDPOINTS.forEach(function (ep) {
            loadEndpoint(ep).then(function (result) {
                if (currentToken !== dashboardLoadToken) return;
                renderResult(result);
            });
        });
    }

    const cellSelect = document.getElementById("cell-select");
    if (cellSelect) {
        cellSelect.addEventListener("change", function () {
            config.selected_cell = this.value;
            loadAllData();
        });
    }

    const machineSelectEl = document.getElementById("machine-select");
    if (machineSelectEl) {
        machineSelectEl.addEventListener("change", function () {
            config.selected_machine = this.value;
            loadAllData();
        });
    }

    function refreshCharts() {
        loadAllData();
    }

    const toggleMachinesBtn = document.getElementById("toggle-machines-btn");
    const machineCardsContainer = document.getElementById(
        "machine-cards-container",
    );
    const machinesBtnText = document.getElementById("machines-btn-text");
    if (toggleMachinesBtn && machineCardsContainer && machinesBtnText) {
        toggleMachinesBtn.addEventListener("click", function () {
            machineCardsContainer.classList.toggle("hidden");
            machinesBtnText.textContent =
                machineCardsContainer.classList.contains("hidden")
                    ? "Show Machines"
                    : "Hide Machines";
        });
    }

    const refreshBtn = document.getElementById("refresh-chart");
    if (refreshBtn) {
        refreshBtn.addEventListener("click", function () {
            // Refresh should always show all machines' data in the charts.
            config.selected_machine = "";
            const machineSelect = document.getElementById("machine-select");
            if (machineSelect) machineSelect.value = "";
            document
                .querySelectorAll(".machine-card.selected")
                .forEach((c) => c.classList.remove("selected"));
            loadAllData();
        });
    }

    loadAllData();

    setInterval(loadAllData, 30000);
});
