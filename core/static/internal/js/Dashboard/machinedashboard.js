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
document.addEventListener("DOMContentLoaded", function () {
    // Set Theme
    const savedTheme = localStorage.getItem("selectedTheme") || "light";
    Highcharts.setOptions(savedTheme === "dark" ? darkTheme : lightTheme);
    // Theme toggle
    document.querySelectorAll('[data-setting="color-mode"]').forEach((btn) => {
        btn.addEventListener("click", function () {
            const selected = this.getAttribute("data-value");
            localStorage.setItem("selectedTheme", selected);
            location.reload();
        });
    });

    // DataTable
    $("#Unplanneddowntime").DataTable({
        paging: true,
        searching: true,
        ordering: true,
        info: true,
        responsive: true,
    });

    // Filter toggle
    const toggleButton = document.getElementById("toggle-filters-btn");
    const filtersSection = document.getElementById("date-filters");
    const buttonText = document.getElementById("filter-btn-text");
    buttonText.textContent = filtersSection.classList.contains("hidden")
        ? "Show Filters"
        : "Hide Filters";
    toggleButton.addEventListener("click", function () {
        filtersSection.classList.toggle("hidden");
        buttonText.textContent = filtersSection.classList.contains("hidden")
            ? "Show Filters"
            : "Hide Filters";
    });

    // Attach the manual refresh handler once (avoid reattaching inside renderCharts)
    const refreshBtn = document.getElementById("refresh-chart");
    if (refreshBtn) {
        refreshBtn.addEventListener("click", function () {
            const params = new URLSearchParams(window.location.search);
            params.delete("machine");
            window.location.search = params.toString();
        });
    }

    // -------- RENDER FUNCTION --------
    function renderCharts(
        chartData,
        countData,
        downtimeHoursData,
        runtimeDowntimeData,
        plannedActualRawData,
        strokeData,
        unplannedReasonsData,
    ) {
        // Chart colors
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
        const coloredChartData = chartData.map((d, i) => ({
            ...d,
            color: colors[i % colors.length],
        }));

        // Helper to format minutes as "Xhr Ymin" when >= 60, else "Xmin"
        function formatMinutesAsHours(mins) {
            const m = Number(mins) || 0;
            if (m >= 60) {
                const hours = Math.floor(m / 60);
                const minutes = Math.round(m % 60);
                return minutes > 0 ? `${hours}hr ${minutes}min` : `${hours}hr`;
            }
            return `${Math.round(m)}min`;
        }

        // --- OEE Chart ---
        // --- Enhanced OEE Chart ---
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
                max: 100,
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
                    const getStatus = (value) => {
                        if (value >= 100) return "🏆 Good-Class";
                        if (value >= 65) return "✅ Good";
                        if (value >= 20) return "⚠️ Average";
                        return "❌ Poor";
                    };

                    return `
                        <div style="padding: 10px; min-width: 200px;">
                            <div style="font-size: 14px; font-weight: bold; margin-bottom: 10px; color: ${
                                this.color
                            }">
                                ${d.name}
                            </div>
                            <div style="background: ${
                                d.y >= 65 ? "#d4edda" : "#f8d7da"
                            }; padding: 8px; border-radius: 4px; margin-bottom: 8px;">
                                <strong>OEE: ${d.y}%</strong><br/>
                                <small>Status: ${getStatus(d.y)}</small>
                            </div>
                            <table style="width: 100%; font-size: 12px;">
                                <tr><td>Availability:</td><td style="text-align: right"><strong>${
                                    d.availability
                                }%</strong></td></tr>
                                <tr><td>Performance:</td><td style="text-align: right"><strong>${
                                    d.performance
                                }%</strong></td></tr>
                                <tr><td>Quality:</td><td style="text-align: right"><strong>${
                                    d.quality
                                }%</strong></td></tr>
                            </table>
                        </div>
                    `;
                },
            },
            plotOptions: {
                column: {
                    borderRadius: 4,
                    cursor: "pointer",
                    dataLabels: {
                        enabled: true,
                        format: "{y}%",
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

                                // Update visual selection on cards if present
                                document
                                    .querySelectorAll(".machine-card.selected")
                                    .forEach((c) =>
                                        c.classList.remove("selected"),
                                    );
                                try {
                                    const sel = document.querySelector(
                                        `.machine-card[data-machine="${this.name.replace(
                                            /"/g,
                                            '\\"',
                                        )}"]`,
                                    );
                                    if (sel) sel.classList.add("selected");
                                } catch (err) {
                                    /* ignore selector issues */
                                }

                                // Use AJAX refresh (keeps filters & url in sync)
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
                    colors: coloredChartData.map((d) => {
                        if (d.y >= 100) return "#28a745"; // Green for excellent
                        if (d.y >= 65) return "#ffc107"; // Yellow for good
                        if (d.y >= 30) return "#fd7e14"; // Orange for average
                        return "#dc3545"; // Red for poor
                    }),
                },
            ],
        });

        // --- Count Pie Chart ---
        // --- Enhanced Count Pie Chart ---
        Highcharts.chart("count-pie-chart", {
            chart: {
                type: "pie",
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
                spacingBottom: 10, // Add space for legend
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
                            <div style="font-weight: bold; color: ${
                                this.point.color
                            }; margin-bottom: 5px;">
                                ${this.point.name}
                            </div>
                            <div>Count: <strong>${Highcharts.numberFormat(
                                this.point.y,
                                0,
                            )}</strong></div>
                        </div>
                    `;
                },
            },
            plotOptions: {
                pie: {
                    innerSize: "30%",
                    center: ["50%", "45%"], // Center the pie
                    dataLabels: {
                        enabled: false,
                    },
                    showInLegend: true,
                },
            },
            legend: {
                layout: "horizontal",
                align: "center",
                verticalAlign: "bottom",
                y: -20, // Position above the bottom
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
                    return `<span style="color:${this.color}">●</span> ${
                        this.name
                    }: <b>${Highcharts.numberFormat(this.y, 0)}</b>`;
                },
            },
            credits: { enabled: false },
            series: [
                {
                    name: "Production Count",
                    colorByPoint: true,
                    data: countData.map((item) => {
                        // Make rejection count red, others will use default colors
                        if (
                            item.name.toLowerCase().includes("reject") ||
                            item.name === "Rejection"
                        ) {
                            return {
                                ...item,
                                color: "#ff0000", // Red color for rejection
                            };
                        }
                        return item;
                    }),
                },
            ],
        });

        // --- Unplanned Downtime Minutes/Hours Chart ---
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
                categories: downtimeHoursData.map((d) => d.name),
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
                    const m = this.point ? this.point.y : this.y;
                    return `<b>${
                        this.x
                    }</b><br/>Unplanned: <b>${formatMinutesAsHours(m)}</b>`;
                },
            },
            plotOptions: {
                column: {
                    borderRadius: 4,
                    dataLabels: {
                        enabled: true,
                        formatter: function () {
                            return formatMinutesAsHours(this.y);
                        },
                    },
                },
            },
            series: [
                {
                    name: "Unplanned Minutes",
                    data: downtimeHoursData.map((d) => ({
                        name: d.name,
                        y: d.unplanned || 0,
                        status: d.status,
                    })),
                    color: "#ff7f0e",
                },
            ],
            credits: { enabled: false },
        });

        // --- Unplanned Downtime Reasons Chart ---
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

                        // Total minutes
                        const totalMinutes = series.data.reduce(
                            (sum, p) => sum + (p.y || 0),
                            0,
                        );

                        const totalText = formatMinutesAsHours(totalMinutes);

                        // Exact donut center
                        const centerX = series.center[0] + chart.plotLeft;
                        const centerY = series.center[1] + chart.plotTop;

                        const labelHTML = `
                    <span style="font-size:14px;color:${
                        savedTheme === "dark" ? "#aaa" : "#666"
                    }">
                        Total
                    </span><br/>
                    <span style="font-size:18px;font-weight:bold;color:${
                        savedTheme === "dark" ? "#fff" : "#000"
                    }">
                        ${totalText}
                    </span>
                `;

                        if (!chart.centerLabel) {
                            chart.centerLabel = chart.renderer
                                .label(labelHTML, centerX, centerY)
                                .css({
                                    textAlign: "center",
                                })
                                .attr({
                                    align: "center",
                                    zIndex: 5,
                                })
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
                    return `<b>${
                        this.point.name
                    }</b><br/>${formatMinutesAsHours(this.point.y)}`;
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
                    style: {
                        color: savedTheme === "dark" ? "#fff" : "#000",
                    },
                },
                itemStyle: {
                    fontSize: "12px",
                    fontWeight: "500",
                },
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
                    center: ["38%", "50%"], // pie shifted left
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

        // --- Revenue Loss Chart ---
        Highcharts.chart("revenue-loss-column-chart", {
            chart: { type: "column" },
            title: {
                text: "Revenue Loss Due to Downtime",
                style: { color: "#6f42c1", fontWeight: "bold" },
            },
            xAxis: {
                categories: runtimeDowntimeData.map((d) => d.machine),
                title: { text: "Machine", style: { fontWeight: "bold" } },
            },
            yAxis: {
                min: 0,
                title: {
                    text: "Revenue Loss (₹)",
                    style: { fontWeight: "bold" },
                },
                labels: {
                    formatter: function () {
                        return "₹" + this.value.toFixed(2);
                    },
                },
            },
            tooltip: {
                headerFormat: "<b>{point.key}</b><br/>",
                pointFormat:
                    '<span style="color:{series.color}">●</span> Revenue Loss: <b>₹{point.y:.2f}</b>',
            },
            plotOptions: { column: { borderRadius: 5 } },
            series: [
                {
                    name: "Revenue Loss",
                    data: runtimeDowntimeData.map((d) => d.revenue_loss),
                    color: "#d9534f",
                },
            ],
        });

        console.log("strokeData:", strokeData);
        const hasStrokeData = strokeData && strokeData.length > 0;

        const strokeCategories = hasStrokeData
            ? strokeData.map((d) => d.machine)
            : ["No Data"];

        const strokeSeriesData = hasStrokeData
            ? strokeData.map((d) => d.stroke)
            : [null];

        // --- Stroke Count Chart (Today, per Machine) ---
        Highcharts.chart("stroke-count-chart", {
            chart: {
                type: "column", // ✅ COLUMN CHART
                backgroundColor: savedTheme === "dark" ? "#222738" : "#ffffff",
            },

            title: {
                text: hasStrokeData
                    ? "Stroke Count (by Machine)"
                    : "Stroke Count (No Data Today)",
                style: {
                    color: "#ffc107",
                    fontWeight: "bold",
                },
            },

            xAxis: {
                categories: strokeCategories,
                title: {
                    text: "Machine",
                    style: { fontWeight: "bold" },
                },
            },

            yAxis: {
                min: 0,
                title: {
                    text: "Stroke Count",
                    style: { fontWeight: "bold" },
                },
            },

            tooltip: {
                enabled: hasStrokeData,
            },

            plotOptions: {
                column: {
                    borderRadius: 4,
                    dataLabels: {
                        enabled: true, // ✅ VALUE ON TOP
                        inside: false,
                        style: {
                            fontWeight: "bold",
                            color:
                                savedTheme === "dark" ? "#ffffff" : "#000000",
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

        // --- Planned vs Actual Chart ---
        const planMap = {};
        if (!Array.isArray(plannedActualRawData)) {
            plannedActualRawData = [];
        }
        plannedActualRawData.forEach((item) => {
            const machine = item.machine;
            if (!machine) return;

            const plannedValue =
                item.planned != null
                    ? item.planned
                    : item.planned_qty != null
                      ? item.planned_qty
                      : 0;
            const actualValue =
                item.actual != null
                    ? item.actual
                    : item.actual_qty != null
                      ? item.actual_qty
                      : 0;

            planMap[machine] = {
                planned: Number(plannedValue) || 0,
                actual: Number(actualValue) || 0,
            };
        });

        const categories = Object.keys(planMap);
        const plannedData = categories.map((m) => planMap[m].planned);
        const actualData = categories.map((m) => {
            const item = chartData.find((d) => d.name === m);
            return item ? item.total_count : 0;
        });

        console.log("plannedActualRawData:", plannedActualRawData);
        console.log("planMap:", planMap);
        console.log("categories:", categories);
        console.log("plannedData:", plannedData);
        console.log("actualData:", actualData);

        Highcharts.chart("planned-vs-actual-chart", {
            chart: { type: "column" },
            title: {
                text: "Planned vs Actual Quantity (by Machine)",
                style: { color: "#17a2b8", fontWeight: "bold" },
            },
            xAxis: {
                categories,
                title: { text: "Machine" },
                crosshair: true,
            },
            yAxis: { min: 0, title: { text: "Quantity" } },
            tooltip: {
                shared: true,
                useHTML: true,
                headerFormat: "<b>{point.key}</b><table>",
                pointFormat:
                    '<tr><td style="color:{series.color}">●</td><td>{series.name}: </td><td style="text-align:right"><b>{point.y}</b></td></tr>',
                footerFormat: "</table>",
            },
            plotOptions: { column: { pointPadding: 0.2, borderWidth: 0 } },
            series: [
                { name: "Planned", data: plannedData, color: "#7cb5ec" },
                { name: "Actual", data: actualData, color: "#90ed7d" },
            ],
        });

        // --- Planned vs Actual Chart 2 (for plant_code 034) ---
        const chart2El = document.getElementById("planned-vs-actual-chart-2");
        if (chart2El) {
            Highcharts.chart("planned-vs-actual-chart-2", {
                chart: { type: "column" },
                title: {
                    text: "Planned vs Actual Quantity (by Machine)",
                    style: { color: "#17a2b8", fontWeight: "bold" },
                },
                xAxis: {
                    categories,
                    title: { text: "Machine" },
                    crosshair: true,
                },
                yAxis: { min: 0, title: { text: "Quantity" } },
                tooltip: {
                    shared: true,
                    useHTML: true,
                    headerFormat: "<b>{point.key}</b><table>",
                    pointFormat:
                        '<tr><td style="color:{series.color}">●</td><td>{series.name}: </td><td style="text-align:right"><b>{point.y}</b></td></tr>',
                    footerFormat: "</table>",
                },
                plotOptions: { column: { pointPadding: 0.2, borderWidth: 0 } },
                series: [
                    { name: "Planned", data: plannedData, color: "#7cb5ec" },
                    { name: "Actual", data: actualData, color: "#90ed7d" },
                ],
            });
        }
    }

    // helper to bind click/keyboard handlers to machine cards
    function attachCardClickHandlers() {
        document
            .querySelectorAll(".machine-card[data-machine]")
            .forEach((card) => {
                // avoid duplicate handlers
                if (card._handlerAttached) return;
                card._handlerAttached = true;

                card.addEventListener("click", function () {
                    const machine = this.getAttribute("data-machine");
                    if (!machine) return;
                    const select = document.getElementById("machine-select");
                    if (select) select.value = machine;

                    // update visual selection
                    document
                        .querySelectorAll(".machine-card.selected")
                        .forEach((c) => c.classList.remove("selected"));
                    this.classList.add("selected");

                    // apply filter via AJAX (keeps page state & URL)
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

    // trigger AJAX refresh when select changes (immediate UX)
    const machineSelectEl = document.getElementById("machine-select");
    if (machineSelectEl) {
        machineSelectEl.addEventListener("change", function () {
            // clear selected visual then highlight corresponding card after refresh
            document
                .querySelectorAll(".machine-card.selected")
                .forEach((c) => c.classList.remove("selected"));
            refreshCharts();
        });
    }

    // -------- AJAX REFRESH FUNCTION --------
    function refreshCharts() {
        // build query params using the current visible filter values (keeps selected filters)
        const params = new URLSearchParams();
        const machineSelect = document.getElementById("machine-select");
        const machineVal = machineSelect ? machineSelect.value : "";
        if (machineVal) params.set("machine", machineVal);

        // <-- ADDED: include cell filter so AJAX refresh keeps cell selection -->
        const cellSelectEl = document.getElementById("cell-select");
        const cellVal = cellSelectEl ? cellSelectEl.value : "";
        if (cellVal) params.set("cell", cellVal);

        // collect optional date inputs if present (template may later add these)
        const startDateInput = document.querySelector(
            'input[name="start_date"]',
        );
        const endDateInput = document.querySelector('input[name="end_date"]');
        if (startDateInput && startDateInput.value)
            params.set("start_date", startDateInput.value);
        if (endDateInput && endDateInput.value)
            params.set("end_date", endDateInput.value);

        const ajaxUrl =
            window.location.pathname +
            (params.toString() ? "?" + params.toString() : "");

        $.ajax({
            url: ajaxUrl,
            type: "GET",
            dataType: "html",
            success: function (response) {
                const parser = new DOMParser();
                const doc = parser.parseFromString(response, "text/html");

                const chartData = JSON.parse(
                    doc.getElementById("chart_data_json").textContent,
                );
                const countData = JSON.parse(
                    doc.getElementById("count_data_json").textContent,
                );
                const downtimeHoursData = JSON.parse(
                    doc.getElementById("downtime_data_json").textContent,
                );
                const runtimeDowntimeData = JSON.parse(
                    doc.getElementById("runtime_data_json").textContent,
                );
                const plannedActualRawData = JSON.parse(
                    doc.getElementById("planned_actual_data_json").textContent,
                );
                const strokeData = JSON.parse(
                    doc.getElementById("stroke_data_json").textContent,
                );
                const unplannedReasonsData = JSON.parse(
                    doc.getElementById("unplanned_reasons_data_json")
                        .textContent,
                );

                // Update overall summary cards (values and progress widths) if present
                try {
                    const summaryFields = [
                        { key: "overall_oee", stripPercent: true },
                        { key: "availability", stripPercent: true },
                        { key: "performance", stripPercent: true },
                        { key: "quality", stripPercent: true },
                    ];

                    summaryFields.forEach((f) => {
                        const valueId = `${f.key}_value`;
                        const progressId = `${f.key}_progress`;

                        const newValEl = doc.getElementById(valueId);
                        if (newValEl) {
                            const newText = newValEl.textContent.trim();
                            // update the visible value
                            const liveValEl = document.getElementById(valueId);
                            if (liveValEl) liveValEl.textContent = newText;

                            // compute percentage and update progress bar width
                            let pct = parseFloat(newText.replace("%", ""));
                            if (isNaN(pct)) pct = 0;
                            const liveProg =
                                document.getElementById(progressId);
                            if (liveProg) liveProg.style.width = pct + "%";
                        }
                    });
                } catch (err) {
                    console.warn("Failed updating summary cards:", err);
                }

                // Update machine select options if server returned a new one (keeps server-driven list in sync)
                try {
                    const newSelect = doc.getElementById("machine-select");
                    const liveSelect =
                        document.getElementById("machine-select");
                    if (newSelect && liveSelect) {
                        // preserve user selection if present, otherwise adopt server selection
                        const prevVal = liveSelect.value;
                        liveSelect.innerHTML = newSelect.innerHTML;
                        if (
                            prevVal &&
                            [...liveSelect.options].some(
                                (o) => o.value === prevVal,
                            )
                        ) {
                            liveSelect.value = prevVal;
                        }
                    }
                } catch (err) {
                    console.warn("Failed updating machine select:", err);
                }

                // Replace machine cards container so new selection/filtering is reflected
                try {
                    const newCards = doc.getElementById(
                        "machine-cards-container",
                    );
                    const liveCards = document.getElementById(
                        "machine-cards-container",
                    );
                    if (newCards && liveCards) {
                        // preserve selected machine to re-apply highlight
                        const prevVal =
                            (document.getElementById("machine-select") || {})
                                .value || "";
                        liveCards.innerHTML = newCards.innerHTML;
                        // reattach handlers for newly replaced DOM nodes
                        attachCardClickHandlers();
                        // re-highlight selected card if present
                        if (prevVal) {
                            const sel = liveCards.querySelector(
                                `.machine-card[data-machine="${prevVal.replace(/"/g, '\\"')}"]`,
                            );
                            if (sel) sel.classList.add("selected");
                        }
                    }
                } catch (err) {
                    console.warn("Failed replacing machine cards:", err);
                }

                renderCharts(
                    chartData,
                    countData,
                    downtimeHoursData,
                    runtimeDowntimeData,
                    plannedActualRawData,
                    strokeData,
                    unplannedReasonsData,
                );

                // reattach handlers in case charts or other parts caused replacement
                attachCardClickHandlers();

                // reflect current filter params in the browser URL so manual reloads preserve filters
                try {
                    const newUrl = ajaxUrl;
                    window.history.replaceState(null, "", newUrl);
                } catch (err) {
                    // ignore if history API not available
                }
            },
            error: function () {
                console.error("Error refreshing charts.");
            },
        });
    }

    // Listen for cellChanged event from the inline template script and refresh charts.
    // This ensures the AJAX refresh runs after the template rebuilt the machine <select>.
    document.addEventListener("cellChanged", function () {
        try {
            refreshCharts();
        } catch (err) {
            console.warn("cellChanged handler error:", err);
        }
    });

    // Initial render
    const chartData = JSON.parse(
        document.getElementById("chart_data_json").textContent,
    );
    const countData = JSON.parse(
        document.getElementById("count_data_json").textContent,
    );
    const downtimeHoursData = JSON.parse(
        document.getElementById("downtime_data_json").textContent,
    );
    const runtimeDowntimeData = JSON.parse(
        document.getElementById("runtime_data_json").textContent,
    );
    const plannedActualRawData = JSON.parse(
        document.getElementById("planned_actual_data_json").textContent,
    );
    const strokeData = JSON.parse(
        document.getElementById("stroke_data_json").textContent,
    );
    const unplannedReasonsData = JSON.parse(
        document.getElementById("unplanned_reasons_data_json").textContent,
    );

    renderCharts(
        chartData,
        countData,
        downtimeHoursData,
        runtimeDowntimeData,
        plannedActualRawData,
        strokeData,
        unplannedReasonsData,
    );

    // attach handlers to initial server-rendered cards
    attachCardClickHandlers();

    // Auto-refresh every 30 seconds
    setInterval(refreshCharts, 300000);
});
