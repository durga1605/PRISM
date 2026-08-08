document.addEventListener("DOMContentLoaded", function () {
  const REFRESH_INTERVAL = 10000;
  const meta = document.getElementById("furnace-dashboard-meta");
  const API_URL = meta ? meta.dataset.apiUrl : "/furnace-dashboard/api/data/";
  const PLANT_CODE = meta ? meta.dataset.plantCode : "";

  const DEFAULT_MACHINE = meta ? meta.dataset.defaultMachine : "SQF1";

  let currentMachine = DEFAULT_MACHINE || "SQF1";
  let dataSeq = 0;
  let fetchSeq = 0;
  let chartsInitialized = false;
  let dateFilterActive = false;
  let lastDashboardPayload = null;
  let pendingModalChartKey = null;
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
    initDateFilter();
    initChartExpandButtons();

    const machineSelect = document.getElementById("machine_select");
    if (machineSelect) {
      currentMachine = machineSelect.value || currentMachine;
      machineSelect.addEventListener("change", function (e) {
        currentMachine = e.target.value;
        fetchData({ showChartLoading: true });
      });
    }
    fetchData({ showChartLoading: true });
    setInterval(() => fetchData({ background: true }), REFRESH_INTERVAL);
  }

  function syncMachineSelect(machines) {
    const select = document.getElementById("machine_select");
    if (!select || !machines.length) return;

    const prev = select.value || currentMachine;
    const ids = machines.map(function (m) {
      return m.id;
    });
    const same =
      select.options.length === machines.length &&
      Array.from(select.options).every(function (opt, i) {
        return opt.value === machines[i].id;
      });
    if (same) {
      if (prev && ids.indexOf(prev) >= 0) select.value = prev;
      return;
    }

    select.innerHTML = machines
      .map(function (m) {
        const selected = m.id === prev ? " selected" : "";
        const label = m.label || m.id;
        return (
          '<option value="' +
          String(m.id).replace(/"/g, "&quot;") +
          '"' +
          selected +
          ">" +
          label +
          "</option>"
        );
      })
      .join("");

    if (prev && ids.indexOf(prev) >= 0) {
      select.value = prev;
      currentMachine = prev;
    } else {
      select.selectedIndex = 0;
      currentMachine = select.value || currentMachine;
    }
  }

  function getIstYmd(offsetDays = 0) {
    const base = new Date(
      new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" }),
    );
    base.setDate(base.getDate() + offsetDays);
    const y = base.getFullYear();
    const m = String(base.getMonth() + 1).padStart(2, "0");
    const d = String(base.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function initDateFilter() {
    const startEl = document.getElementById("filter_start_date");
    const endEl = document.getElementById("filter_end_date");
    const applyBtn = document.getElementById("filter_apply");
    const clearBtn = document.getElementById("filter_clear");
    if (!startEl || !endEl) {
      return;
    }

    startEl.value = "";
    endEl.value = "";
    dateFilterActive = false;

    applyBtn?.addEventListener("click", () => {
      if (!startEl.value || !endEl.value) {
        return;
      }
      dateFilterActive = true;
      fetchData({ showChartLoading: true });
    });
    clearBtn?.addEventListener("click", () => {
      dateFilterActive = false;
      startEl.value = "";
      endEl.value = "";
      updateShiftWindowLabel(null);
      fetchData({ showChartLoading: true });
    });
    startEl.addEventListener("change", () => {
      dateFilterActive = Boolean(startEl.value && endEl.value);
    });
    endEl.addEventListener("change", () => {
      dateFilterActive = Boolean(startEl.value && endEl.value);
    });
  }

  function getDateFilterQuery() {
    if (!dateFilterActive) {
      return "";
    }
    const startEl = document.getElementById("filter_start_date");
    const endEl = document.getElementById("filter_end_date");
    const start = startEl?.value || "";
    const end = endEl?.value || "";
    if (!start || !end) {
      return "";
    }
    return (
      `&start_date=${encodeURIComponent(start)}` +
      `&end_date=${encodeURIComponent(end)}`
    );
  }

  function updateShiftWindowLabel(filterMeta) {
    const el = document.getElementById("shift_window_label");
    if (!el) {
      return;
    }
    if (!filterMeta?.window_start || !filterMeta?.window_end) {
      el.textContent = "";
      el.classList.add("d-none");
      return;
    }
    el.textContent = `| Shift: ${filterMeta.window_start} → ${filterMeta.window_end} IST`;
    el.classList.remove("d-none");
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

  function setDashboardFetching(show) {
    const el = document.getElementById("dashboard_fetch_status");
    if (el) {
      el.classList.toggle("d-none", !show);
    }
  }

  function setChartPanelsLoading(show) {
    document.querySelectorAll(".chart-panel").forEach((panel) => {
      panel.classList.toggle("is-data-loading", show);
    });
  }

  function endFetchUi(seq) {
    if (seq !== fetchSeq) {
      return;
    }
    setDashboardFetching(false);
    setChartPanelsLoading(false);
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

  function formatWorkOrders(workOrders) {
    if (!workOrders || !workOrders.length) return "-";
    return workOrders
      .map((wo) => {
        if (wo && typeof wo === "object") {
          const no = wo.workorder_no || wo.work_order || "-";
          const part = wo.part_no || wo.op_oldmaterial || "-";
          const qty = wo.wo_qty || wo.woqty || "-";
          return `${no} / ${part} / ${qty}`;
        }
        return String(wo || "");
      })
      .filter(Boolean)
      .join(", ");
  }

  async function fetchData(options = {}) {
    const { showChartLoading = false, background = false } = options;
    const seq = ++dataSeq;
    const uiSeq = ++fetchSeq;

    if (showChartLoading) {
      setDashboardFetching(true);
      setChartPanelsLoading(true);
    }

    try {
      const plantQuery = PLANT_CODE
        ? `&plant_code=${encodeURIComponent(PLANT_CODE)}`
        : "";
      const url = `${API_URL}?machine=${encodeURIComponent(currentMachine)}${plantQuery}${getDateFilterQuery()}`;
      const response = await fetch(url, { credentials: "same-origin" });
      const data = await response.json();

      if (seq !== dataSeq) {
        return;
      }

      if (!response.ok || data.error) {
        console.error("API Error:", data.error || response.statusText);
        showFetchError(data.error || "Unable to load furnace data");
        endFetchUi(uiSeq);
        return;
      }

      clearFetchError();
      syncMachineSelect(data.available_machines || []);
      updateShiftWindowLabel(data.date_filter || null);
      applyDashboardData(data, seq, uiSeq);
    } catch (error) {
      if (seq !== dataSeq) {
        return;
      }
      console.error("Error fetching dashboard data:", error);
      showFetchError(error.message);
      endFetchUi(uiSeq);
    }
  }

  function applyDashboardData(data, seq, uiSeq) {
    lastDashboardPayload = data;
    updateKPIs(data.metrics || {}, data.kpis || {});
    updateStatus(data);
    updateAlarms(data.alarms || {}, data.alarm_status);
    updateBatchInfo(data);
    updateAgitatorTable(data.agitator_details || []);

    requestAnimationFrame(() => {
      if (seq !== dataSeq) {
        return;
      }
      updateGaugeCharts(data);
      updateTrendChartsAll(data);
      endFetchUi(uiSeq);
    });
  }

  function updateTrendChartsAll(data) {
    const trends = data.trends || {};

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
    setText("batch_work_orders", formatWorkOrders(batch.work_orders));
    setText("batch_qty", batch.batch_qty || "-");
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

  function updateGaugeCharts(data) {
    const metrics = data.metrics || {};
    const kpis = data.kpis || {};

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
  }

  function updateCharts(data) {
    updateGaugeCharts(data);
    updateTrendChartsAll(data);
  }

  function getTodayShiftBoundsMs() {
    const istNow = new Date(
      new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" }),
    );
    const start = new Date(istNow);
    start.setHours(8, 0, 0, 0);
    if (istNow < start) {
      start.setDate(start.getDate() - 1);
    }
    return { startMs: start.getTime(), endMs: Date.now() };
  }

  function filterTrendsToTodayShift(trends) {
    const { startMs, endMs } = getTodayShiftBoundsMs();
    const filterPts = (pts) =>
      (pts || []).filter((p) => p.x >= startMs && p.x <= endMs);
    return {
      temp: filterPts(trends.temp),
      temp_sp: filterPts(trends.temp_sp),
      cp: filterPts(trends.cp),
      cp_sp: filterPts(trends.cp_sp),
      rpm: filterPts(trends.rpm),
      oil: (trends.oil || []).map((s) => ({
        ...s,
        data: filterPts(s.data),
      })),
    };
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

  let modalChart = null;

  const CHART_EXPAND_META = {
    oil_line: { title: "Oil Temperature", chartId: "oil_line_chart" },
    temp_trend: { title: "Furnace Temp Trend", chartId: "temp_trend_chart" },
    cp_trend: { title: "Carbon Potential Trend", chartId: "cp_trend_chart" },
    oil_trend: { title: "Oil Temp Trend", chartId: "oil_trend_chart" },
    rpm_trend: { title: "RPM Trend", chartId: "rpm_trend_chart" },
  };

  function buildExpandSeries(chartKey, trends) {
    if (chartKey === "oil_line") {
      return [
        {
          type: "line",
          name: "Left Oil PV",
          data: trends.oil?.[0]?.data || [],
          color: CHART_THEME.oilL,
          marker: { enabled: false },
        },
        {
          type: "line",
          name: "Right Oil PV",
          data: trends.oil?.[1]?.data || [],
          color: CHART_THEME.oilR,
          marker: { enabled: false },
        },
        {
          type: "line",
          name: "Setpoint",
          data: trends.oil?.[2]?.data || [],
          color: CHART_THEME.sp,
          dashStyle: "Dash",
          marker: { enabled: false },
        },
      ];
    }
    if (chartKey === "temp_trend") {
      return [
        {
          type: "line",
          name: "PV",
          data: trends.temp || [],
          color: CHART_THEME.pv,
          marker: { enabled: false },
        },
        {
          type: "line",
          name: "SP",
          data: trends.temp_sp || [],
          color: CHART_THEME.sp,
          dashStyle: "Dash",
          marker: { enabled: false },
        },
      ];
    }
    if (chartKey === "cp_trend") {
      return [
        {
          type: "line",
          name: "PV",
          data: trends.cp || [],
          color: CHART_THEME.pv,
          marker: { enabled: false },
        },
        {
          type: "line",
          name: "SP",
          data: trends.cp_sp || [],
          color: CHART_THEME.sp,
          dashStyle: "Dash",
          marker: { enabled: false },
        },
      ];
    }
    if (chartKey === "oil_trend") {
      return [
        {
          type: "line",
          name: "Oil Temp PV",
          data: trends.oil?.[0]?.data || [],
          color: CHART_THEME.oilL,
          marker: { enabled: false },
        },
      ];
    }
    return [
      {
        type: "line",
        name: "RPM",
        data: trends.rpm || [],
        color: CHART_THEME.pv,
        marker: { enabled: false },
      },
    ];
  }

  function setModalChartLoading(show) {
    const loading = document.getElementById("chart_expand_loading");
    if (loading) {
      loading.classList.toggle("d-none", !show);
    }
  }

  async function fetchTodayShiftData() {
    const plantQuery = PLANT_CODE
      ? `&plant_code=${encodeURIComponent(PLANT_CODE)}`
      : "";
    const url = `${API_URL}?machine=${encodeURIComponent(currentMachine)}${plantQuery}&today_shift=1&lite=1`;
    const response = await fetch(url, { credentials: "same-origin" });
    const data = await response.json();
    if (!response.ok || data.error) {
      throw new Error(data.error || "Unable to load chart data");
    }
    return data;
  }

  function renderModalChart(chartKey, trends, filterMeta, title) {
    const container = document.getElementById("chart_expand_container");
    if (!container || typeof Highcharts === "undefined") {
      return;
    }

    if (modalChart) {
      modalChart.destroy();
      modalChart = null;
    }

    container.innerHTML = "";

    const series = buildExpandSeries(chartKey, trends);
    const { startMs, endMs } = getTodayShiftBoundsMs();

    const modalBody = container.closest(".chart-expand-modal-body");
    const width = Math.max(
      container.clientWidth || 0,
      modalBody?.clientWidth || 0,
      640,
    );
    const chartHeight = Math.max(
      360,
      (modalBody?.clientHeight || window.innerHeight * 0.72) - 40,
    );

    modalChart = Highcharts.chart(container, {
      ...baseChartOptions(),
      chart: {
        type: "line",
        backgroundColor: CHART_THEME.bg,
        height: chartHeight,
        width,
      },
      title: {
        text: title || CHART_EXPAND_META[chartKey]?.title || "Chart",
        align: "left",
        style: { color: "#e2e8f0", fontSize: "16px", fontWeight: "600" },
      },
      xAxis: {
        ...baseChartOptions().xAxis,
        min: startMs,
        max: endMs,
      },
      legend: {
        enabled: true,
        itemStyle: { fontSize: "12px", color: CHART_THEME.text },
      },
      series,
    });

    const titleEl = document.getElementById("chartExpandTitle");
    if (titleEl) {
      titleEl.textContent =
        title || CHART_EXPAND_META[chartKey]?.title || "Chart";
    }

    const subEl = document.getElementById("chartExpandSubtitle");
    if (subEl && filterMeta?.window_start && filterMeta?.window_end) {
      subEl.textContent = `${filterMeta.window_start} → ${filterMeta.window_end} IST`;
    } else if (subEl) {
      subEl.textContent = "Today 8:00 AM IST → now";
    }
  }

  function waitForModalShown(modalEl) {
    return new Promise((resolve) => {
      if (modalEl.classList.contains("show")) {
        resolve();
        return;
      }
      modalEl.addEventListener("shown.bs.modal", () => resolve(), {
        once: true,
      });
    });
  }

  async function openChartModal(chartKey) {
    const meta = CHART_EXPAND_META[chartKey];
    const modalEl = document.getElementById("chartExpandModal");
    if (!meta || !modalEl || typeof bootstrap === "undefined") {
      return;
    }

    pendingModalChartKey = chartKey;
    setModalChartLoading(true);

    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();
    await waitForModalShown(modalEl);

    if (pendingModalChartKey !== chartKey) {
      return;
    }

    let trends = null;
    let filterMeta = null;
    if (lastDashboardPayload?.trends) {
      trends = filterTrendsToTodayShift(lastDashboardPayload.trends);
      const { startMs, endMs } = getTodayShiftBoundsMs();
      filterMeta = {
        window_start: new Date(startMs).toLocaleString("en-IN", {
          timeZone: "Asia/Kolkata",
        }),
        window_end: new Date(endMs).toLocaleString("en-IN", {
          timeZone: "Asia/Kolkata",
        }),
      };
      renderModalChart(chartKey, trends, filterMeta, meta.title);
      setModalChartLoading(false);
      requestAnimationFrame(() => modalChart?.reflow());
    }

    try {
      const data = await fetchTodayShiftData();
      if (pendingModalChartKey !== chartKey) {
        return;
      }
      setModalChartLoading(false);
      renderModalChart(
        chartKey,
        data.trends || {},
        data.date_filter || filterMeta,
        meta.title,
      );
      requestAnimationFrame(() => modalChart?.reflow());
    } catch (error) {
      setModalChartLoading(false);
      if (!trends) {
        console.error("Chart expand failed:", error);
        showFetchError(error.message || "Unable to load expanded chart");
      }
    }
  }

  function initChartExpandButtons() {
    document.querySelectorAll(".chart-expand-btn").forEach((btn) => {
      btn.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const chartKey = btn.dataset.chartKey;
        if (chartKey) {
          openChartModal(chartKey);
        }
      });
    });

    const modalEl = document.getElementById("chartExpandModal");
    if (!modalEl) {
      return;
    }

    modalEl.addEventListener("hidden.bs.modal", () => {
      pendingModalChartKey = null;
      if (modalChart) {
        modalChart.destroy();
        modalChart = null;
      }
      const container = document.getElementById("chart_expand_container");
      if (container) {
        container.innerHTML = "";
      }
    });

    modalEl.addEventListener("shown.bs.modal", () => {
      requestAnimationFrame(() => modalChart?.reflow());
    });
  }

  init();
});
