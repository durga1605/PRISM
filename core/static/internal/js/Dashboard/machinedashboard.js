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

  // If dashboard panels are not rendered yet (no cell selected), stop here.
  if (!document.getElementById("machine-oee-chart")) {
    return;
  }

  function syncSummaryProgressBars() {
    const keys = ["overall_oee", "availability", "performance", "quality"];
    keys.forEach((key) => {
      const valEl = document.getElementById(`${key}_value`);
      const progEl = document.getElementById(`${key}_progress`);
      if (!valEl || !progEl) return;
      let pct = parseFloat(String(valEl.textContent).replace("%", "").trim());
      if (Number.isNaN(pct)) pct = 0;
      pct = Math.min(100, Math.max(0, pct));
      progEl.style.width = `${pct}%`;
    });
  }
  syncSummaryProgressBars();

  // Cell filter: rebuild machine <select> from server JSON, then refresh charts
  const cellSelect = document.getElementById("cell-select");
  const machineSelect = document.getElementById("machine-select");
  const machineCellMapEl = document.getElementById("machine_cell_map_json");
  if (cellSelect && machineSelect && machineCellMapEl) {
    let machineCellMap = [];
    try {
      machineCellMap = JSON.parse(machineCellMapEl.textContent) || [];
    } catch (e) {
      machineCellMap = [];
    }
    function updateMachinesFromCell() {
      if (!cellSelect || !machineSelect) return;
      const selectedCell = cellSelect.value;
      const prevSelection = machineSelect.value;
      machineSelect.innerHTML = '<option value="">All Machines</option>';
      const filtered = selectedCell
        ? machineCellMap.filter(
            (m) => String(m.cell_id) === String(selectedCell),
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
      // Do not fire change / refreshCharts here — user applies filters with Apply only.
    }
    cellSelect.addEventListener("change", updateMachinesFromCell);
    if (cellSelect.value) {
      updateMachinesFromCell();
    }
  }

  const toggleMachinesBtn = document.getElementById("toggle-machines-btn");
  const machineCardsContainer = document.getElementById(
    "machine-cards-container",
  );
  const machinesBtnText = document.getElementById("machines-btn-text");
  if (toggleMachinesBtn && machineCardsContainer && machinesBtnText) {
    toggleMachinesBtn.addEventListener("click", function () {
      machineCardsContainer.classList.toggle("hidden");
      machinesBtnText.textContent = machineCardsContainer.classList.contains(
        "hidden",
      )
        ? "Show Machines"
        : "Hide Machines";
    });
  }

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
    const NO_DATA_COLOR = "#c5c8ce";

    function machineHasData(d) {
      if (!d) return false;
      if (d.has_data === false) return false;
      if (d.data_source === "No Data") return false;
      return true;
    }

    function oeeBarColor(d, i) {
      if (!machineHasData(d)) return NO_DATA_COLOR;
      const y = Number(d.y) || 0;
      if (y >= 100) return "#28a745";
      if (y >= 65) return "#ffc107";
      if (y >= 30) return "#fd7e14";
      return colors[i % colors.length];
    }

    // Keep zero / no-data machines visible (grey stub bar + label).
    const coloredChartData = chartData.map((d, i) => {
      const hasData = machineHasData(d);
      return {
        ...d,
        y: Number(d.y) || 0,
        color: oeeBarColor(d, i),
        has_data: hasData,
      };
    });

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
                color: savedTheme === "dark" ? "#ff6b6b" : "#dc3545",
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
                color: savedTheme === "dark" ? "#51cf66" : "#28a745",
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
          minPointLength: 4,
          dataLabels: {
            enabled: true,
            formatter: function () {
              if (!machineHasData(this.point.options)) return "No Data";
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
                const select = document.getElementById("machine-select");
                if (select) select.value = this.name;

                // Update visual selection on cards if present
                document
                  .querySelectorAll(".machine-card.selected")
                  .forEach((c) => c.classList.remove("selected"));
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
          colorByPoint: true,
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
          const percentage = ((this.point.y / total) * 100).toFixed(1);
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
          const d = downtimeHoursData[this.point.index] || {};
          const m = this.point ? this.point.y : this.y;
          if (!machineHasData(d) && !(Number(m) > 0)) {
            return `<b>${this.x}</b><br/>No data today`;
          }
          return `<b>${
            this.x
          }</b><br/>Unplanned: <b>${formatMinutesAsHours(m)}</b>`;
        },
      },
      plotOptions: {
        column: {
          borderRadius: 4,
          minPointLength: 4,
          dataLabels: {
            enabled: true,
            formatter: function () {
              const d = downtimeHoursData[this.point.index] || {};
              if (!machineHasData(d) && !(Number(this.y) > 0)) return "No Data";
              return formatMinutesAsHours(this.y);
            },
          },
        },
      },
      series: [
        {
          name: "Unplanned Minutes",
          colorByPoint: true,
          data: downtimeHoursData.map((d) => ({
            name: d.name,
            y: d.unplanned || 0,
            status: d.status,
            color: machineHasData(d) ? "#ff7f0e" : NO_DATA_COLOR,
          })),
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

    // --- Revenue Loss Chart (optional DOM — template may comment this card out) ---
    const revenueLossEl = document.getElementById("revenue-loss-column-chart");
    if (revenueLossEl) {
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
    }
    const hasStrokeData = strokeData && strokeData.length > 0;

    const strokeCategories = hasStrokeData
      ? strokeData.map((d) => d.machine)
      : ["No Data"];

    const strokeSeriesData = hasStrokeData
      ? strokeData.map((d) => d.total_stroke ?? d.stroke ?? 0)
      : [null];

    // --- Stroke Count Chart (plant 034 only — skip if div absent) ---
    const strokeChartEl = document.getElementById("stroke-count-chart");
    if (strokeChartEl) {
      Highcharts.chart("stroke-count-chart", {
        chart: {
          type: "column",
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
              enabled: true,
              inside: false,
              style: {
                fontWeight: "bold",
                color: savedTheme === "dark" ? "#ffffff" : "#000000",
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
    const plannedData = categories.map((m) => {
      const hasAny =
        (planMap[m].planned || 0) > 0 || (planMap[m].actual || 0) > 0;
      return {
        y: planMap[m].planned,
        color: hasAny ? "#c9157e" : NO_DATA_COLOR,
      };
    });
    const actualData = categories.map((m) => {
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
                return Highcharts.numberFormat(this.y, 0, ".", ",");
              },
              style: {
                fontSize: "11px",
                fontWeight: "bold",
                textOutline: "none",
                color: savedTheme === "dark" ? "#ffffff" : "#000000",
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

    // --- Planned vs Actual Chart 2 (for plant_code 034) ---
    const chart2El = document.getElementById("planned-vs-actual-chart-2");
    if (chart2El) {
      Highcharts.chart("planned-vs-actual-chart-2", {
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
        yAxis: { min: 0, title: { text: "Quantity" } },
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
                return Highcharts.numberFormat(this.y, 0, ".", ",");
              },
              style: {
                fontSize: "11px",
                fontWeight: "bold",
                textOutline: "none",
                color: savedTheme === "dark" ? "#ffffff" : "#000000",
              },
            },
          },
        },
        series: [
          { name: "Planned", data: plannedData, color: "#c97515" },
          { name: "Actual", data: actualData, color: "#3fb328" },
        ],
        credits: { enabled: false },
      });
    }
  }

  // helper to bind click/keyboard handlers to machine cards
  function attachCardClickHandlers() {
    document.querySelectorAll(".machine-card[data-machine]").forEach((card) => {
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

  // Machine/cell <select>: no AJAX on change — use Apply (GET form) to load data.

  // -------- AJAX REFRESH FUNCTION --------
  function refreshCharts() {
    // Last-applied filters: start from URL (matches Apply / full page load).
    // Machine overlay from <select> supports chart/card drill-down without full reload.
    const params = new URLSearchParams(window.location.search);
    const projectInputEl = document.getElementById("project-input");
    if (!params.get("project") && projectInputEl && projectInputEl.value) {
      params.set("project", projectInputEl.value);
    }

    const machineSelect = document.getElementById("machine-select");
    const machineVal = machineSelect ? machineSelect.value : "";
    if (machineVal) params.set("machine", machineVal);
    else params.delete("machine");

    // collect optional date inputs if present (template may later add these)
    const startDateInput = document.querySelector('input[name="start_date"]');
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
          doc.getElementById("unplanned_reasons_data_json").textContent,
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
              const liveProg = document.getElementById(progressId);
              if (liveProg) liveProg.style.width = pct + "%";
            }
          });
        } catch (err) {
          console.warn("Failed updating summary cards:", err);
        }

        // Update machine select options if server returned a new one (keeps server-driven list in sync)
        try {
          const newSelect = doc.getElementById("machine-select");
          const liveSelect = document.getElementById("machine-select");
          if (newSelect && liveSelect) {
            // preserve user selection if present, otherwise adopt server selection
            const prevVal = liveSelect.value;
            liveSelect.innerHTML = newSelect.innerHTML;
            if (
              prevVal &&
              [...liveSelect.options].some((o) => o.value === prevVal)
            ) {
              liveSelect.value = prevVal;
            }
          }
        } catch (err) {
          console.warn("Failed updating machine select:", err);
        }

        // Replace machine cards container so new selection/filtering is reflected
        try {
          const newCards = doc.getElementById("machine-cards-container");
          const liveCards = document.getElementById("machine-cards-container");
          if (newCards && liveCards) {
            // preserve selected machine to re-apply highlight
            const prevVal =
              (document.getElementById("machine-select") || {}).value || "";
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
