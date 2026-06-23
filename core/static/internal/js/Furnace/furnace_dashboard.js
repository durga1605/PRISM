document.addEventListener("DOMContentLoaded", function () {
  const REFRESH_INTERVAL = 10000;
  const meta = document.getElementById("furnace-dashboard-meta");
  const API_URL = meta ? meta.dataset.apiUrl : "/furnace-dashboard/api/data/";
  const PLANT_CODE = meta ? meta.dataset.plantCode : "";

  const DEFAULT_MACHINE = meta ? meta.dataset.defaultMachine : "SQF1";

  let currentMachine = DEFAULT_MACHINE || "SQF1";
  let dataSeq = 0;
  let loadingSeq = 0;
  let chartsInitialized = false;
  const charts = {};

  const KPI_TAGS = [
    {
      suffix: "FURNACE_TEMP_PV",
      metric: "temp_pv",
      id: "kpi_temp_pv",
      decimals: 1,
    },
    {
      suffix: "FURNACE_TEMP_SP",
      metric: "temp_sp",
      id: "kpi_temp_sp",
      decimals: 1,
    },
    { suffix: "FURNACE_CP_PV", metric: "cp_pv", id: "kpi_cp_pv", decimals: 1 },
    { suffix: "FURNACE_CP_SP", metric: "cp_sp", id: "kpi_cp_sp", decimals: 1 },
    {
      suffix: "OIL_TEMP_L_PV",
      metric: "oil_temp_l_pv",
      fallbackMetric: "oil_temp_pv",
      id: "kpi_oil_l_pv",
      decimals: 1,
    },
    {
      suffix: "OIL_TEMP_R_PV",
      metric: "oil_temp_r_pv",
      id: "kpi_oil_r_pv",
      decimals: 1,
    },
    {
      suffix: "OIL_TEMP_SP",
      metric: "oil_temp_sp",
      id: "kpi_oil_sp",
      decimals: 1,
    },
    { suffix: "AGIT_SPEED_PV", id: "kpi_agit_pv", decimals: 1 },
    { suffix: "AGIT_SPEED_SP", id: "kpi_agit_sp", decimals: 1 },
    { suffix: "Furnace_RPM", id: "kpi_rpm", decimals: 0 },
  ];

  const CHART_H = { gauge: 220, trend: 205 };
  const IST_OFFSET_MIN = -330; // UTC+5:30

  const CHART_THEME = {
    bg: "transparent",
    text: "#94a3b8",
    grid: "rgba(255, 255, 255, 0.08)",
    pv: "#26d07c",
    sp: "#f5a623",
    oilL: "#26d07c",
    oilR: "#38bdf8",
    trend: "#e2e8f0",
    navy: "#cbd5e1",
  };

  function init() {
    initChartShells();

    const machineSelect = document.getElementById("machine_select");
    if (machineSelect) {
      currentMachine = machineSelect.value || currentMachine;
      machineSelect.addEventListener("change", function (e) {
        currentMachine = e.target.value;
        fetchData({ showLoading: true });
      });
    }
    fetchData({ showLoading: true });
    setInterval(() => fetchData({ background: true }), REFRESH_INTERVAL);
  }

  function initChartShells() {
    if (typeof Highcharts === "undefined" || chartsInitialized) {
      return;
    }
    chartsInitialized = true;

    updateGauge("temp_gauge", 0, 0, "Temperature (°C)", 0, 1500);
    updateGauge("cp_gauge", 0, 0, "Carbon Potential (%)", 0, 100);
    updateGauge("agit_gauge", 0, 0, "Agitator Speed (RPM)", 0, 1000);

    updateLineChart("oil_line_chart", "Oil Temperature (°C)", [
      { name: "Left Oil PV", data: [], color: CHART_THEME.oilL },
      { name: "Right Oil PV", data: [], color: CHART_THEME.oilR },
      { name: "Setpoint", data: [], color: CHART_THEME.sp, dashStyle: "Dash" },
    ]);
    updateTrendChart("temp_trend_chart", "Furnace Temp (°C)", [], []);
    updateTrendChart("cp_trend_chart", "Carbon Potential (%)", [], []);
    updateTrendChart("oil_trend_chart", "Oil Temp (°C)", [], []);
    updateTrendChart("rpm_trend_chart", "RPM", [], []);
  }

  function hideLoadingIfActive(seq) {
    if (loadingSeq === seq) {
      loadingSeq = 0;
      setLoading(false);
    }
  }

  function setLoading(show, label) {
    const overlay = document.getElementById("dashboard_loading");
    const content = document.getElementById("dashboard_content");
    const textEl = overlay?.querySelector(".dashboard-loading-text");
    const machineSelect = document.getElementById("machine_select");

    if (textEl && label) {
      textEl.textContent = `Loading ${label}…`;
    } else if (textEl && show) {
      textEl.textContent = "Loading furnace data…";
    }

    if (overlay) {
      overlay.classList.toggle("is-active", show);
      overlay.setAttribute("aria-hidden", show ? "false" : "true");
    }
    if (content) {
      content.classList.toggle("is-loading", show);
    }
    if (machineSelect) {
      machineSelect.disabled = show;
    }
  }

  function kpiKey(suffix) {
    return `${currentMachine}_${suffix}`;
  }

  function metricValue(metrics, kpis, config) {
    if (metrics && config.metric) {
      const primary = metrics[config.metric];
      if (primary != null && primary !== "") {
        return primary;
      }
      if (config.fallbackMetric && metrics[config.fallbackMetric] != null) {
        return metrics[config.fallbackMetric];
      }
    }
    return kpis[kpiKey(config.suffix || config)];
  }

  function toNumber(value, fallback = 0) {
    const num = Number(value);
    return Number.isFinite(num) ? num : fallback;
  }

  function formatValue(value, decimals) {
    return toNumber(value).toFixed(decimals);
  }

  async function fetchData(options = {}) {
    const { showLoading = false, background = false } = options;
    const seq = ++dataSeq;

    if (showLoading) {
      loadingSeq = seq;
      const label =
        document.getElementById("machine_select")?.selectedOptions?.[0]?.text ||
        currentMachine;
      setLoading(true, label);
    }

    try {
      const plantQuery = PLANT_CODE
        ? `&plant_code=${encodeURIComponent(PLANT_CODE)}`
        : "";
      const url = `${API_URL}?machine=${encodeURIComponent(currentMachine)}${plantQuery}`;
      const response = await fetch(url, { credentials: "same-origin" });
      const data = await response.json();

      if (seq !== dataSeq) {
        return;
      }

      if (!response.ok || data.error) {
        console.error("API Error:", data.error || response.statusText);
        showFetchError(data.error || "Unable to load furnace data");
        return;
      }

      clearFetchError();
      applyDashboardData(data, seq);

      if (showLoading) {
        hideLoadingIfActive(seq);
      }
    } catch (error) {
      if (seq !== dataSeq) {
        return;
      }
      console.error("Error fetching dashboard data:", error);
      showFetchError(error.message);
    } finally {
      if (showLoading) {
        hideLoadingIfActive(seq);
      }
    }
  }

  function applyDashboardData(data, seq) {
    updateKPIs(data.metrics || {}, data.kpis || {});
    updateStatus(data);
    updateAlarms(data.alarms || {}, data.alarm_status);
    updateBatchInfo(data);
    updateAgitatorTable(data.agitator_details || []);

    requestAnimationFrame(() => {
      if (seq !== dataSeq) {
        return;
      }
      updateCharts(data);
    });
  }

  function showFetchError(message) {
    const el = document.getElementById("dashboard_error");
    if (el) {
      el.textContent = message;
      el.classList.remove("d-none");
    }
  }

  function clearFetchError() {
    const el = document.getElementById("dashboard_error");
    if (el) {
      el.textContent = "";
      el.classList.add("d-none");
    }
  }

  function updateKPIs(metrics, kpis) {
    KPI_TAGS.forEach((config) => {
      const element = document.getElementById(config.id);
      if (!element) return;
      element.textContent = formatValue(
        metricValue(metrics, kpis, config),
        config.decimals,
      );
    });

    const chargeEl = document.getElementById("kpi_charge");
    if (chargeEl) {
      chargeEl.textContent = kpis.charge_number || chargeEl.textContent;
    }
  }

  function updateStatus(data) {
    const statusEl = document.getElementById("furnace_status");
    if (statusEl) {
      const status = (data.furnace_status || "BREAKDOWN").toUpperCase();
      statusEl.textContent = status;
      statusEl.className = `furnace-status status-${status.toLowerCase()}`;
    }

    const lastUpdateEl = document.getElementById("last_update");
    if (lastUpdateEl) {
      lastUpdateEl.textContent = data.last_update || "-";
    }

    const serverEl = document.getElementById("server_name");
    if (serverEl) {
      serverEl.textContent = data.server || "-";
    }

    const alarmCountEl = document.getElementById("active_alarm_count");
    if (alarmCountEl) {
      const count = Object.values(data.alarms || {}).filter(
        (v) => toNumber(v) > 0,
      ).length;
      alarmCountEl.textContent = String(count);
    }
  }

  function updateAlarms(alarms, status) {
    const statusBadge = document.getElementById("alarm_status_badge");
    if (statusBadge) {
      statusBadge.textContent = status || "NORMAL";
      statusBadge.className = `badge-status badge-${(status || "normal").toLowerCase()}`;
    }

    Object.keys(alarms).forEach((alarmName) => {
      const val = toNumber(alarms[alarmName]);
      const card = document.getElementById(`alarm_card_${alarmName}`);
      if (!card) return;
      card.querySelector(".alarm-value").textContent = val;
      card.classList.toggle("active", val > 0);
      card.classList.toggle("normal", val <= 0);
    });
  }

  function updateBatchInfo(data) {
    const batch = data.batch || {};
    const metrics = data.metrics || {};
    const kpis = data.kpis || {};

    const setText = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.textContent = value ?? "-";
    };

    setText(
      "batch_charge_no",
      batch.charge_number || data.charge_number || "N/A",
    );
    setText("batch_furnace_name", batch.furnace_name || "-");
    setText("batch_start_time", batch.start_time || "-");
    setText("batch_end_time", batch.end_time || "-");
    setText("batch_details", batch.batch_details || "-");
    setText(
      "batch_work_orders",
      (batch.work_orders || []).length ? batch.work_orders.join(", ") : "-",
    );
    setText(
      "batch_curr_temp",
      `${formatValue(
        metricValue(metrics, kpis, {
          metric: "temp_pv",
          suffix: "FURNACE_TEMP_PV",
        }),
        1,
      )} °C`,
    );
    setText(
      "batch_curr_cp",
      `${formatValue(
        metricValue(metrics, kpis, {
          metric: "cp_pv",
          suffix: "FURNACE_CP_PV",
        }),
        1,
      )} %`,
    );
    setText(
      "batch_curr_rpm",
      `${formatValue(kpis[kpiKey("Furnace_RPM")], 0)} RPM`,
    );
  }

  function updateAgitatorTable(rows) {
    const tbody = document.getElementById("agitator_table_body");
    if (!tbody) return;

    tbody.innerHTML = rows
      .map((row) => {
        const sp = toNumber(row.sp);
        const pv = toNumber(row.pv);
        const deviation = (pv - sp).toFixed(1);
        return `
          <tr>
            <td>${row.description || "-"}</td>
            <td>${sp.toFixed(1)}</td>
            <td>${pv.toFixed(1)}</td>
            <td>${deviation}</td>
          </tr>`;
      })
      .join("");
  }

  function updateCharts(data) {
    const metrics = data.metrics || {};
    const kpis = data.kpis || {};
    const trends = data.trends || {};

    updateGauge(
      "temp_gauge",
      toNumber(
        metricValue(metrics, kpis, {
          metric: "temp_pv",
          suffix: "FURNACE_TEMP_PV",
        }),
      ),
      toNumber(
        metricValue(metrics, kpis, {
          metric: "temp_sp",
          suffix: "FURNACE_TEMP_SP",
        }),
      ),
      "Temperature (°C)",
      0,
      1500,
    );
    updateGauge(
      "cp_gauge",
      toNumber(
        metricValue(metrics, kpis, {
          metric: "cp_pv",
          suffix: "FURNACE_CP_PV",
        }),
      ),
      toNumber(
        metricValue(metrics, kpis, {
          metric: "cp_sp",
          suffix: "FURNACE_CP_SP",
        }),
      ),
      "Carbon Potential (%)",
      0,
      100,
    );
    updateGauge(
      "agit_gauge",
      toNumber(kpis[kpiKey("AGIT_SPEED_PV")]),
      toNumber(kpis[kpiKey("AGIT_SPEED_SP")]),
      "Agitator Speed (RPM)",
      0,
      1000,
    );

    updateLineChart("oil_line_chart", "Oil Temperature (°C)", [
      {
        name: "Left Oil PV",
        data: trends.oil?.[0]?.data || [],
        color: CHART_THEME.oilL,
      },
      {
        name: "Right Oil PV",
        data: trends.oil?.[1]?.data || [],
        color: CHART_THEME.oilR,
      },
      {
        name: "Setpoint",
        data: trends.oil?.[2]?.data || [],
        color: CHART_THEME.sp,
        dashStyle: "Dash",
      },
    ]);

    updateTrendChart(
      "temp_trend_chart",
      "Furnace Temp (°C)",
      trends.temp || [],
      trends.temp_sp || [],
    );
    updateTrendChart(
      "cp_trend_chart",
      "Carbon Potential (%)",
      trends.cp || [],
      trends.cp_sp || [],
    );
    updateTrendChart(
      "oil_trend_chart",
      "Oil Temp (°C)",
      trends.oil?.[0]?.data || [],
    );
    updateTrendChart("rpm_trend_chart", "RPM", trends.rpm || []);
  }

  function getGaugeStyle(elementId) {
    const styles = {
      temp_gauge: {
        dial: "#ff6b6b",
        pivot: "#f1f5f9",
        labelColor: "#f1f5f9",
        bands: [
          { from: 0, to: 600, color: "rgba(38, 208, 126, 0.55)" },
          { from: 600, to: 1000, color: "rgba(245, 166, 35, 0.55)" },
          { from: 1000, to: 1500, color: "rgba(255, 107, 107, 0.6)" },
        ],
      },
      cp_gauge: {
        dial: "#26d07c",
        pivot: "#f1f5f9",
        labelColor: "#f1f5f9",
        bands: [
          { from: 0, to: 40, color: "rgba(38, 208, 126, 0.55)" },
          { from: 40, to: 75, color: "rgba(56, 189, 248, 0.55)" },
          { from: 75, to: 100, color: "rgba(245, 166, 35, 0.55)" },
        ],
      },
      agit_gauge: {
        dial: "#38bdf8",
        pivot: "#f1f5f9",
        labelColor: "#f1f5f9",
        bands: [
          { from: 0, to: 350, color: "rgba(38, 208, 126, 0.55)" },
          { from: 350, to: 700, color: "rgba(56, 189, 248, 0.55)" },
          { from: 700, to: 1000, color: "rgba(245, 166, 35, 0.55)" },
        ],
      },
    };
    return styles[elementId] || styles.temp_gauge;
  }

  function baseChartOptions() {
    return {
      chart: { backgroundColor: CHART_THEME.bg },
      title: { text: null },
      credits: { enabled: false },
      time: { timezoneOffset: IST_OFFSET_MIN },
      xAxis: {
        type: "datetime",
        labels: { style: { color: CHART_THEME.text, fontSize: "10px" } },
        gridLineColor: CHART_THEME.grid,
        lineColor: CHART_THEME.grid,
      },
      yAxis: {
        title: { text: null },
        labels: { style: { color: CHART_THEME.text, fontSize: "10px" } },
        gridLineColor: CHART_THEME.grid,
      },
      legend: {
        itemStyle: { color: CHART_THEME.text, fontSize: "10px" },
        itemHoverStyle: { color: CHART_THEME.navy },
      },
    };
  }

  function updateGauge(elementId, pv, sp, title, min, max) {
    if (
      !document.getElementById(elementId) ||
      typeof Highcharts === "undefined"
    ) {
      return;
    }

    const style = getGaugeStyle(elementId);

    const options = {
      ...baseChartOptions(),
      chart: {
        type: "gauge",
        backgroundColor: "transparent",
        plotBackgroundColor: "transparent",
        height: CHART_H.gauge,
      },
      pane: {
        startAngle: -150,
        endAngle: 150,
        background: [{ backgroundColor: "transparent", borderWidth: 0 }],
      },
      yAxis: {
        min,
        max,
        tickColor: "rgba(255, 255, 255, 0.15)",
        minorTickColor: "rgba(255, 255, 255, 0.08)",
        lineColor: "rgba(255, 255, 255, 0.12)",
        labels: {
          style: {
            color: CHART_THEME.navy,
            fontSize: "10px",
            fontWeight: "600",
          },
        },
        plotBands: style.bands,
      },
      series: [
        {
          name: "PV",
          data: [pv],
          dial: {
            backgroundColor: style.dial,
            borderColor: style.dial,
            baseWidth: 8,
            topWidth: 1,
          },
          dataLabels: {
            format: "{y:.1f}",
            borderWidth: 0,
            backgroundColor: "transparent",
            style: {
              color: style.labelColor,
              fontSize: "20px",
              fontWeight: "700",
              textOutline: "none",
            },
          },
        },
      ],
      plotOptions: {
        gauge: {
          pivot: { backgroundColor: style.pivot, radius: 5 },
        },
      },
    };

    if (!charts[elementId]) {
      charts[elementId] = Highcharts.chart(elementId, options);
    } else {
      charts[elementId].series[0].setData([pv], false);
      charts[elementId].redraw(false);
    }

    const chart = charts[elementId];
    if (chart?.yAxis?.[0]) {
      chart.yAxis[0].removePlotLine("sp-line");
      chart.yAxis[0].addPlotLine({
        id: "sp-line",
        value: sp,
        color: CHART_THEME.sp,
        width: 2,
        zIndex: 5,
      });
    }
  }

  function updateLineChart(elementId, title, seriesData) {
    if (
      !document.getElementById(elementId) ||
      typeof Highcharts === "undefined"
    ) {
      return;
    }

    const mappedSeries = seriesData.map((s) => ({
      type: "line",
      name: s.name,
      data: s.data,
      color: s.color,
      dashStyle: s.dashStyle || "Solid",
      marker: { enabled: false },
    }));

    if (!charts[elementId]) {
      charts[elementId] = Highcharts.chart(elementId, {
        ...baseChartOptions(),
        chart: {
          type: "line",
          backgroundColor: CHART_THEME.bg,
          height: CHART_H.trend,
        },
        legend: {
          enabled: true,
          itemStyle: { fontSize: "9px", color: CHART_THEME.text },
        },
        series: mappedSeries,
      });
      return;
    }

    const chart = charts[elementId];
    while (chart.series.length) {
      chart.series[0].remove(false);
    }
    mappedSeries.forEach((series) => chart.addSeries(series, false));
    chart.redraw(false);
  }

  function updateTrendChart(elementId, title, pvData, spData) {
    if (
      !document.getElementById(elementId) ||
      typeof Highcharts === "undefined"
    ) {
      return;
    }

    const series = [
      {
        type: "line",
        name: "PV",
        data: pvData,
        color: CHART_THEME.pv,
        marker: { enabled: false },
      },
    ];

    if (spData && spData.length) {
      series.push({
        type: "line",
        name: "SP",
        data: spData,
        color: CHART_THEME.sp,
        dashStyle: "Dash",
        marker: { enabled: false },
      });
    }

    if (!charts[elementId]) {
      charts[elementId] = Highcharts.chart(elementId, {
        ...baseChartOptions(),
        chart: {
          type: "line",
          backgroundColor: CHART_THEME.bg,
          height: CHART_H.trend,
        },
        legend: {
          enabled: series.length > 1,
          itemStyle: { fontSize: "9px", color: CHART_THEME.text },
        },
        series,
      });
      return;
    }

    const chart = charts[elementId];
    while (chart.series.length) {
      chart.series[0].remove(false);
    }
    series.forEach((item) => chart.addSeries(item, false));
    chart.redraw(false);
  }

  init();
});
