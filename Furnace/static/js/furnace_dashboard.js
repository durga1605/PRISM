document.addEventListener("DOMContentLoaded", function () {
  const REFRESH_INTERVAL = 15000;
  const meta = document.getElementById("furnace-dashboard-meta");
  const API_URL = meta ? meta.dataset.apiUrl : "/furnace-dashboard/api/data/";
  const EXCEL_EXPORT_URL =
    meta?.dataset.excelExportUrl || "/furnace/single-report/excel/";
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

  async function downloadExcelWorkbook(filename, infoRows, header, dataRows) {
    const csrfToken = meta?.dataset.csrfToken;
    if (!csrfToken) throw new Error("Missing CSRF token. Reload the page.");

    const response = await fetch(EXCEL_EXPORT_URL, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({
        filename,
        info_rows: infoRows,
        header,
        data_rows: dataRows,
      }),
    });
    if (!response.ok) {
      let message = `Excel export failed (${response.status}).`;
      try {
        const result = await response.json();
        if (result.error) message = result.error;
      } catch (_) {}
      throw new Error(message);
    }

    const objectUrl = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }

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

    document
      .getElementById("single-report-btn")
      ?.addEventListener("click", openSingleReport);
    document
      .getElementById("single-report-print-btn")
      ?.addEventListener("click", () => window.print());
    document
      .getElementById("single-report-img-btn")
      ?.addEventListener("click", downloadSingleReportImage);
    document
      .getElementById("single-report-excel-btn")
      ?.addEventListener("click", downloadSingleReportExcel);
    const singleModal = document.getElementById("singleReportModal");
    singleModal?.addEventListener("hidden.bs.modal", () => {
      if (singleReportChart) {
        try {
          singleReportChart.destroy();
        } catch (_) {}
        singleReportChart = null;
      }
      lastSingleReportSeriesData = [];
      lastSingleReportMeta = {};
      document
        .getElementById("single-report-excel-btn")
        ?.setAttribute("disabled", "");
      document
        .getElementById("single-report-img-btn")
        ?.setAttribute("disabled", "");
      const c = document.getElementById("single_report_chart_container");
      if (c) c.innerHTML = "";
      const l = document.getElementById("single_report_legend");
      if (l) l.innerHTML = "";
    });

    fetchData({ showChartLoading: true });
    setInterval(() => fetchData({ background: true }), REFRESH_INTERVAL);
  }

  function normalizeMachineId(machineId) {
    return String(machineId || "")
      .trim()
      .toUpperCase();
  }

  function machineDisplayLabel(machineId) {
    const machine = normalizeMachineId(machineId);
    if (!machine) return "-";
    if (/^SQF\d+$/i.test(machine)) {
      const value = machine.replace(/^SQF/i, "");
      const num = Number(value);
      if (Number.isFinite(num)) {
        return `SQF-${String(num).padStart(2, "0")}`;
      }
    }
    return machine;
  }

  function syncMachineSelect(machines) {
    const select = document.getElementById("machine_select");
    if (!select || !machines.length) return;

    const preferred =
      normalizeMachineId(currentMachine) ||
      normalizeMachineId(select.value) ||
      normalizeMachineId(machines[0].id);
    const ids = machines.map(function (m) {
      return normalizeMachineId(m.id);
    });
    const fallback = ids.includes(preferred) ? preferred : ids[0];
    const selectedValue = ids.includes(preferred) ? preferred : fallback;

    const same =
      select.options.length === machines.length &&
      Array.from(select.options).every(function (opt, i) {
        return normalizeMachineId(opt.value) === ids[i];
      });
    if (same) {
      if (selectedValue && ids.indexOf(selectedValue) >= 0) {
        select.value = selectedValue;
        currentMachine = selectedValue;
      }
      return;
    }

    select.innerHTML = machines
      .map(function (m) {
        const value = normalizeMachineId(m.id);
        const selected = value === selectedValue ? " selected" : "";
        const label = m.label || machineDisplayLabel(value);
        return (
          '<option value="' +
          String(value).replace(/"/g, "&quot;") +
          '"' +
          selected +
          ">" +
          label +
          "</option>"
        );
      })
      .join("");

    if (selectedValue && ids.indexOf(selectedValue) >= 0) {
      select.value = selectedValue;
      currentMachine = selectedValue;
    } else {
      select.selectedIndex = 0;
      currentMachine =
        normalizeMachineId(select.value || currentMachine) || ids[0];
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
      {
        name: "Oil Temp SP",
        data: [],
        color: CHART_THEME.sp,
        dashStyle: "Dash",
      },
    ]);
    updateTrendChart("temp_trend_chart", "Furnace Temp (°C)", [], []);
    updateTrendChart("cp_trend_chart", "Carbon Potential (%)", [], []);
    updateTrendChart("oil_trend_chart", "Oil Temp (°C)", [], []);
    updateTrendChart("rpm_trend_chart", "RPM", [], []);
  }

  function setDashboardFetching(show) {
    const el = document.getElementById("dashboard_fetch_status");
    const loading = document.getElementById("dashboard_loading");
    const content = document.getElementById("dashboard_content");
    if (el) {
      el.classList.toggle("d-none", !show);
    }
    if (loading) {
      loading.hidden = !show;
      loading.setAttribute("aria-hidden", String(!show));
    }
    if (content) {
      content.classList.toggle("is-loading", show);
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
    const requestedMachine = normalizeMachineId(currentMachine);

    if (showChartLoading) {
      setDashboardFetching(true);
      setChartPanelsLoading(true);
    }

    try {
      const plantQuery = PLANT_CODE
        ? `&plant_code=${encodeURIComponent(PLANT_CODE)}`
        : "";
      const rangeQuery = getDateFilterQuery() || "&today_shift=1";
      const url = `${API_URL}?machine=${encodeURIComponent(requestedMachine)}${plantQuery}${rangeQuery}`;
      const response = await fetch(url, { credentials: "same-origin" });
      const data = await response.json();

      if (
        seq !== dataSeq ||
        normalizeMachineId(currentMachine) !== requestedMachine
      ) {
        return;
      }

      if (!response.ok || data.error) {
        console.error("API Error:", data.error || response.statusText);
        showFetchError(data.error || "Unable to load furnace data");
        endFetchUi(uiSeq);
        return;
      }

      if (data.no_data) {
        showNoDataMessage(data.message);
        endFetchUi(uiSeq);
        return;
      }

      const responseMachine = normalizeMachineId(
        data.machine_id || requestedMachine,
      );
      if (responseMachine && responseMachine !== requestedMachine) {
        return;
      }

      clearFetchError();
      document
        .getElementById("dashboard_content")
        ?.classList.remove("has-no-data");
      syncMachineSelect(data.available_machines || []);
      if (normalizeMachineId(currentMachine) !== requestedMachine) {
        return;
      }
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
      if (data.fallback) {
        const el = document.getElementById("shift_window_label");
        if (el) {
          el.textContent = `${data.fallback_message || "Showing latest available data"} | ${el.textContent}`;
          el.classList.add("fallback-warning");
        }
      }
      endFetchUi(uiSeq);
    });
  }

  function updateTrendChartsAll(data) {
    const trends = data.trends || {};
    const filter = data.date_filter || {};
    const startMs = Number(filter.window_start_ms);
    const endMs = Number(filter.window_end_ms);

    updateLineChart(
      "oil_line_chart",
      "Oil Temperature (°C)",
      [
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
          name: "Oil Temp SP",
          data: trends.oil?.[2]?.data || [],
          color: CHART_THEME.sp,
          dashStyle: "Dash",
        },
      ],
      startMs,
      endMs,
    );
    updateTrendChart(
      "temp_trend_chart",
      "Furnace Temp (°C)",
      trends.temp || [],
      trends.temp_sp || [],
      startMs,
      endMs,
    );
    updateTrendChart(
      "cp_trend_chart",
      "Carbon Potential (%)",
      trends.cp || [],
      trends.cp_sp || [],
      startMs,
      endMs,
    );
    updateTrendChart(
      "oil_trend_chart",
      "Oil Temp (°C)",
      trends.oil?.[0]?.data || [],
      [],
      startMs,
      endMs,
    );
    updateTrendChart(
      "rpm_trend_chart",
      "RPM",
      trends.rpm || [],
      [],
      startMs,
      endMs,
    );
  }

  function showFetchError(message) {
    const el = document.getElementById("dashboard_error");
    if (el) {
      el.textContent = message;
      el.classList.remove("dashboard-no-data");
      el.classList.remove("d-none");
    }
  }

  function showNoDataMessage(message) {
    const el = document.getElementById("dashboard_error");
    if (el) {
      el.textContent =
        message || "No data is available in DB for this date/time.";
      el.classList.add("dashboard-no-data");
      el.classList.remove("d-none");
    }
    document.getElementById("dashboard_content")?.classList.add("has-no-data");

    const lastUpdate = document.getElementById("last_update");
    const server = document.getElementById("server_name");
    if (lastUpdate) lastUpdate.textContent = "-";
    if (server) server.textContent = "-";
  }

  function clearFetchError() {
    const el = document.getElementById("dashboard_error");
    if (el) {
      el.textContent = "";
      el.classList.remove("dashboard-no-data");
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
    const defaultFurnaceName = machineDisplayLabel(
      currentMachine || data.machine_id,
    );

    const setText = (id, value) => {
      const el = document.getElementById(id);
      if (el) el.textContent = value ?? "-";
    };

    setText(
      "batch_charge_no",
      batch.charge_number || data.charge_number || "N/A",
    );
    setText(
      "batch_furnace_name",
      batch.furnace_name || defaultFurnaceName || "-",
    );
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
    // Prefer window_start_ms / window_end_ms from the server's response so
    // the modal uses the same dynamic shift window sourced from
    // PMS_shift_config (no hardcoded 08:00 anywhere).
    if (lastDashboardPayload?.date_filter?.window_start_ms) {
      const f = lastDashboardPayload.date_filter;
      return {
        startMs: Number(f.window_start_ms),
        endMs: Math.min(Number(f.window_end_ms) || Date.now(), Date.now()),
      };
    }
    if (lastSingleReportMeta?.window?.start_ms) {
      const w = lastSingleReportMeta.window;
      return {
        startMs: Number(w.start_ms),
        endMs: Math.min(Number(w.end_ms) || Date.now(), Date.now()),
      };
    }
    // Fallback: 08:00 → 08:00 next day (clamped to now) in IST.
    const istNow = new Date(
      new Date().toLocaleString("en-US", { timeZone: "Asia/Kolkata" }),
    );
    const start = new Date(istNow);
    start.setHours(8, 0, 0, 0);
    if (istNow < start) {
      start.setDate(start.getDate() - 1);
    }
    const end = new Date(start);
    end.setDate(end.getDate() + 1);
    return {
      startMs: start.getTime(),
      endMs: Math.min(end.getTime(), Date.now()),
    };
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
        ordinal: false,
        startOnTick: false,
        endOnTick: false,
        minPadding: 0,
        maxPadding: 0,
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

  function updateLineChart(elementId, title, seriesData, startMs, endMs) {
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

    const xAxisOverride =
      Number.isFinite(startMs) && Number.isFinite(endMs)
        ? { min: startMs, max: endMs, minRange: endMs - startMs }
        : {};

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
        xAxis: { ...baseChartOptions().xAxis, ...xAxisOverride },
        series: mappedSeries,
      });
      return;
    }

    const chart = charts[elementId];
    while (chart.series.length) {
      chart.series[0].remove(false);
    }
    mappedSeries.forEach((series) => chart.addSeries(series, false));
    if (Number.isFinite(startMs) && Number.isFinite(endMs)) {
      chart.xAxis[0].setExtremes(startMs, endMs, false);
    }
    chart.redraw(false);
  }

  function updateTrendChart(elementId, title, pvData, spData, startMs, endMs) {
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

    const xAxisOverride =
      Number.isFinite(startMs) && Number.isFinite(endMs)
        ? { min: startMs, max: endMs, minRange: endMs - startMs }
        : {};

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
        xAxis: { ...baseChartOptions().xAxis, ...xAxisOverride },
        series,
      });
      return;
    }

    const chart = charts[elementId];
    while (chart.series.length) {
      chart.series[0].remove(false);
    }
    series.forEach((item) => chart.addSeries(item, false));
    if (Number.isFinite(startMs) && Number.isFinite(endMs)) {
      chart.xAxis[0].setExtremes(startMs, endMs, false);
    }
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
          name: "Oil Temp SP",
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
        minRange:
          Number.isFinite(startMs) && Number.isFinite(endMs)
            ? endMs - startMs
            : undefined,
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

  // ── Single Report ─────────────────────────────────────────────────────────

  let singleReportChart = null;
  let lastSingleReportSeriesData = [];
  let lastSingleReportMeta = {};

  function setSingleReportLoading(show) {
    document
      .getElementById("single_report_loading")
      ?.classList.toggle("d-none", !show);
  }

  function buildSingleReportChart(data) {
    const container = document.getElementById("single_report_chart_container");
    if (!container || typeof Highcharts === "undefined") return;

    if (singleReportChart) {
      try {
        singleReportChart.destroy();
      } catch (_) {}
      singleReportChart = null;
    }
    container.innerHTML = "";

    const trends = data?.trends || {};
    const seriesData = [];

    const addSeries = (name, points, color, dash, yAxis) => {
      if (!points || !points.length) return;
      seriesData.push({
        name,
        data: points.map((pt) => [pt.x ?? pt[0], pt.y ?? pt[1]]),
        color,
        dashStyle: dash || "Solid",
        yAxis,
        lineWidth: 1.5,
        marker: { enabled: false },
      });
    };

    addSeries("Temp PV", trends.temp, "#f5a623", "Solid", 0);
    addSeries("Temp SP", trends.temp_sp, "#e2e8f0", "Dash", 0);
    addSeries("CP PV", trends.cp, "#26d07c", "Solid", 1);
    addSeries("CP SP", trends.cp_sp, "#e2e8f0", "Dash", 1);
    addSeries("Oil L PV", trends.oil?.[0]?.data, "#22d3ee", "Solid", 2);
    addSeries("Oil R PV", trends.oil?.[1]?.data, "#38bdf8", "Dash", 2);
    addSeries("Oil Temp SP", trends.oil?.[2]?.data, "#e2e8f0", "Dash", 2);
    addSeries("RPM", trends.rpm, "#f472b6", "Solid", 3);

    if (!seriesData.length) {
      container.innerHTML = '<p class="chart-empty">No data available</p>';
      return;
    }

    const modalBody = container.closest(".single-report-modal-body");
    const chartH = Math.max(
      440,
      (modalBody?.clientHeight || window.innerHeight * 0.72) - 180,
    );

    const yAxes = [
      {
        title: {
          text: "Temperature (°C)",
          style: { color: "#f5a623", fontSize: "10px" },
        },
        labels: { style: { color: "#f5a623", fontSize: "10px" } },
        gridLineColor: "rgba(255,255,255,0.07)",
        opposite: false,
      },
      {
        title: {
          text: "CP (%)",
          style: { color: "#26d07c", fontSize: "10px" },
        },
        labels: { style: { color: "#26d07c", fontSize: "10px" } },
        gridLineWidth: 0,
        opposite: true,
        min: 0,
        max: 1.5,
      },
      {
        title: {
          text: "Oil Temp (°C)",
          style: { color: "#22d3ee", fontSize: "10px" },
        },
        labels: { style: { color: "#22d3ee", fontSize: "10px" } },
        gridLineWidth: 0,
        opposite: false,
      },
      {
        title: {
          text: "Speed (RPM)",
          style: { color: "#a78bfa", fontSize: "10px" },
        },
        labels: { style: { color: "#a78bfa", fontSize: "10px" } },
        gridLineWidth: 0,
        opposite: true,
      },
    ];

    // Derive explicit window bounds from the API response so the axis is
    // always pinned to the requested start/end time, not the first/last data point.
    const _filter = data?.date_filter || {};
    const _win = data?.window || {};
    const _sMs = Number(_filter.window_start_ms || _win.start_ms);
    const _eMs = Number(_filter.window_end_ms || _win.end_ms);

    const xAxis = {
      type: "datetime",
      ordinal: false,
      startOnTick: false,
      endOnTick: false,
      minPadding: 0,
      maxPadding: 0,
      labels: { style: { color: "#94a3b8", fontSize: "10px" } },
      gridLineColor: "rgba(255,255,255,0.07)",
      lineColor: "rgba(255,255,255,0.07)",
    };
    if (Number.isFinite(_sMs) && Number.isFinite(_eMs) && _eMs > _sMs) {
      xAxis.min = _sMs;
      xAxis.max = _eMs;
      xAxis.minRange = _eMs - _sMs;
    }

    singleReportChart = Highcharts.chart(container, {
      chart: {
        type: "line",
        backgroundColor: "transparent",
        height: chartH,
        spacing: [12, 16, 8, 8],
        events: {
          mouseOut: resetSingleReportLegendValues,
        },
      },
      title: { text: null },
      credits: { enabled: false },
      exporting: { enabled: false },
      accessibility: { enabled: false },
      time: { timezoneOffset: -330 },
      legend: {
        enabled: false,
      },
      xAxis,
      yAxis: yAxes,
      tooltip: {
        shared: true,
        backgroundColor: "#1a1f26",
        style: { color: "#e2e8f0", fontSize: "11px" },
        formatter: function () {
          const points = this.points || [this];
          updateSingleReportLegendValues(points);
          const chart = points[0].series.chart;
          return chart.tooltip.defaultFormatter.call(this, chart.tooltip);
        },
      },
      series: seriesData,
      plotOptions: {
        series: {
          states: { hover: { lineWidthPlus: 0 } },
        },
      },
    });

    buildSingleReportLegend(data, seriesData);
    lastSingleReportSeriesData = seriesData;
    lastSingleReportMeta = {
      machine: document.getElementById("machine_select")?.value || "",
      startDate: document.getElementById("filter_start_date")?.value || "",
      endDate: document.getElementById("filter_end_date")?.value || "",
      window: data?.window || {},
    };
    document
      .getElementById("single-report-excel-btn")
      ?.removeAttribute("disabled");
    document
      .getElementById("single-report-img-btn")
      ?.removeAttribute("disabled");
  }

  function buildSingleReportLegend(data, seriesData) {
    const el = document.getElementById("single_report_legend");
    if (!el) return;
    const machine = document.getElementById("machine_select")?.value || "—";
    const win = data?.window || {};

    const table = document.createElement("table");
    table.className = "single-report-legend-table";

    const infoRow = table.insertRow();
    [
      `Machine: ${machine}`,
      `Window: ${win.start || "—"} → ${win.end || "—"} IST`,
    ].forEach((text) => {
      const td = infoRow.insertCell();
      td.className = "srlt-info";
      td.textContent = text;
    });

    const seriesRow = table.insertRow();
    const seriesCell = seriesRow.insertCell();
    seriesCell.colSpan = infoRow.cells.length;
    seriesCell.className = "srlt-series-wrap";
    const seriesGrid = document.createElement("div");
    seriesGrid.className = "srlt-series-grid";
    const columns = [];
    const columnByName = Object.create(null);

    seriesData.forEach((s, index) => {
      const isSetpoint = /\sSP$/i.test(s.name);
      const groupName =
        s.name === "Oil Temp SP"
          ? "Oil L"
          : s.name.replace(/\s+(?:PV|SP)$/i, "");
      if (columnByName[groupName] == null) {
        columnByName[groupName] = columns.length;
        columns.push(groupName);
      }

      const td = document.createElement("div");
      td.className = "srlt-series-cell";
      td.style.gridColumn = String(columnByName[groupName] + 1);
      td.style.gridRow = isSetpoint ? "1" : "2";
      // CSS custom property driven by the class — avoids inline style="..."
      // which is blocked by the page CSP.
      td.style.setProperty("--srlt-color", s.color);

      const toggle = document.createElement("label");
      toggle.className = "srlt-toggle";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.className = "srlt-checkbox";
      checkbox.checked = true;
      checkbox.setAttribute("aria-label", `Show ${s.name}`);
      checkbox.addEventListener("change", () => {
        const chartSeries = singleReportChart?.series[index];
        chartSeries?.setVisible(checkbox.checked);
      });

      const swatch = document.createElement("span");
      swatch.className = `srlt-swatch${s.dashStyle === "Dash" ? " srlt-swatch--dash" : ""}`;
      swatch.style.borderTopColor = s.color;

      const label = document.createElement("span");
      label.className = "srlt-label";
      label.dataset.seriesIndex = String(index);
      label.dataset.seriesName = s.name;
      const last = s.data?.length ? s.data[s.data.length - 1][1] : null;
      label.dataset.lastValue = last != null ? last.toFixed(2) : "—";
      label.textContent = `${s.name} ${label.dataset.lastValue}`;

      toggle.appendChild(checkbox);
      toggle.appendChild(swatch);
      toggle.appendChild(label);
      td.appendChild(toggle);
      seriesGrid.appendChild(td);
    });

    seriesGrid.style.setProperty("--srlt-column-count", String(columns.length));
    seriesCell.appendChild(seriesGrid);

    el.innerHTML = "";
    el.appendChild(table);
  }

  function updateSingleReportLegendValues(points) {
    const legend = document.getElementById("single_report_legend");
    if (!legend) return;
    const labels = legend.querySelectorAll("[data-series-index]");
    labels.forEach((label) => {
      label.textContent = `${label.dataset.seriesName} —`;
    });
    points.forEach((point) => {
      const label = legend.querySelector(
        `[data-series-index="${point.series.index}"]`,
      );
      if (!label) return;
      const numericValue = Number(point.y);
      label.textContent = `${label.dataset.seriesName} ${
        point.y != null && Number.isFinite(numericValue)
          ? numericValue.toFixed(2)
          : "—"
      }`;
    });
  }

  function resetSingleReportLegendValues() {
    document
      .querySelectorAll("#single_report_legend [data-series-index]")
      .forEach((label) => {
        label.textContent = `${label.dataset.seriesName} ${label.dataset.lastValue}`;
      });
  }

  async function openSingleReport() {
    const modalEl = document.getElementById("singleReportModal");
    if (!modalEl || typeof bootstrap === "undefined") return;

    setSingleReportLoading(true);
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();

    let payload = null;
    if (lastDashboardPayload) {
      payload = lastDashboardPayload;
    }

    await new Promise((resolve) => {
      if (modalEl.classList.contains("show")) {
        resolve();
      } else {
        modalEl.addEventListener("shown.bs.modal", resolve, { once: true });
      }
    });

    setSingleReportLoading(false);

    const machine = document.getElementById("machine_select")?.value || "—";
    const titleEl = document.getElementById("singleReportTitle");
    if (titleEl) titleEl.textContent = `${machine} — Single Report`;

    const subtitle = document.getElementById("singleReportSubtitle");
    if (subtitle && payload?.window) {
      subtitle.textContent = `${payload.window.start || "—"} → ${payload.window.end || "—"} IST`;
    } else if (subtitle) {
      subtitle.textContent = "";
    }

    if (payload) {
      buildSingleReportChart(payload);
      requestAnimationFrame(() => singleReportChart?.reflow());
    } else {
      const c = document.getElementById("single_report_chart_container");
      if (c)
        c.innerHTML =
          '<p class="chart-empty">No data — check filters and try again</p>';
    }
  }

  function downloadSingleReportImage() {
    const meta = lastSingleReportMeta;
    const filename = `${meta.machine || "furnace"}_single_report_${meta.startDate || "report"}.png`;

    const btn = document.getElementById("single-report-img-btn");
    const resetBtn = () => {
      if (btn) {
        btn.removeAttribute("disabled");
        btn.innerHTML =
          '<svg class="srlt-btn-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg> Image';
      }
    };

    if (!singleReportChart) {
      alert("No chart to export.");
      return;
    }

    if (btn) {
      btn.setAttribute("disabled", "");
      btn.textContent = "Capturing…";
    }

    try {
      const svgStr = singleReportChart.getSVG({
        chart: { backgroundColor: "#0b1220" },
      });

      let svg = svgStr;
      if (!svg.trim().startsWith("<?xml")) {
        svg = '<?xml version="1.0" encoding="UTF-8"?>\n' + svg;
      }
      if (!svg.includes('xmlns="http://www.w3.org/2000/svg"')) {
        svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"');
      }
      svg = svg.replace(/<foreignObject[\s\S]*?<\/foreignObject>/gi, "");

      const svgBase64 = btoa(unescape(encodeURIComponent(svg)));
      const svgUrl = "data:image/svg+xml;base64," + svgBase64;

      const parser = new DOMParser();
      const svgDoc = parser.parseFromString(svg, "image/svg+xml");
      const svgEl = svgDoc.documentElement;
      const svgW = parseFloat(svgEl.getAttribute("width")) || 1200;
      const svgH = parseFloat(svgEl.getAttribute("height")) || 600;
      const scale = 2;

      const canvas = document.createElement("canvas");
      canvas.width = svgW * scale;
      canvas.height = svgH * scale;
      const ctx = canvas.getContext("2d");

      ctx.fillStyle = "#0b1220";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(scale, scale);

      const img = new Image();

      img.onload = () => {
        ctx.drawImage(img, 0, 0);
        canvas.toBlob((blob) => {
          if (!blob) {
            console.error("Canvas toBlob returned null");
            resetBtn();
            return;
          }
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = filename;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          setTimeout(() => URL.revokeObjectURL(a.href), 5000);
          resetBtn();
        }, "image/png");
      };

      img.onerror = (err) => {
        console.error("SVG render failed:", err);
        resetBtn();
        alert("Image export failed — SVG could not be rendered.");
      };

      img.src = svgUrl;
    } catch (err) {
      console.error("Image export failed:", err);
      resetBtn();
      alert("Image export failed: " + (err.message || err));
    }
  }

  function buildThirtySecondGrid(seriesData, startMs, endMs) {
    const stepMs = 30 * 1000;
    const pointTimes = seriesData
      .flatMap((series) => series.data.map(([ts]) => ts))
      .filter(Number.isFinite);
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) {
      if (!pointTimes.length) return { timestamps: [], values: [] };
      startMs = Math.min(...pointTimes);
      endMs = Math.max(...pointTimes);
    }

    const firstTick = Math.ceil(startMs / stepMs) * stepMs;
    const lastTick = Math.floor(endMs / stepMs) * stepMs;
    if (lastTick < firstTick) return { timestamps: [], values: [] };

    const timestamps = [];
    const values = seriesData.map((series) => {
      const points = series.data
        .filter(([ts]) => Number.isFinite(ts))
        .slice()
        .sort((a, b) => a[0] - b[0]);
      let index = 0;
      let latest = null;
      const sampled = [];
      for (let ts = firstTick; ts <= lastTick; ts += stepMs) {
        while (index < points.length && points[index][0] <= ts) {
          latest = points[index][1];
          index++;
        }
        sampled.push(latest);
      }
      return sampled;
    });
    for (let ts = firstTick; ts <= lastTick; ts += stepMs) {
      timestamps.push(ts);
    }
    return { timestamps, values };
  }

  async function downloadSingleReportExcel() {
    if (!lastSingleReportSeriesData.length) return;

    const meta = lastSingleReportMeta;
    const seriesData = lastSingleReportSeriesData;
    const windowBounds = getTodayShiftBoundsMs();
    const grid = buildThirtySecondGrid(
      seriesData,
      Number(meta.window?.start_ms ?? windowBounds.startMs),
      Math.min(Number(meta.window?.end_ms ?? windowBounds.endMs), Date.now()),
    );

    const seriesNames = seriesData.map((s) => s.name);

    const infoRows = [
      ["Furnace Single Report"],
      [],
      ["Machine", meta.machine || "—"],
      ["Sampling Interval", "30 seconds"],
      ["Window Start", meta.window?.start || "—"],
      ["Window End", meta.window?.end || "—"],
      [],
      [
        "Generated",
        new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) +
          " IST",
      ],
    ];
    const header = ["Timestamp (IST)", "Date", "Time", ...seriesNames];
    const dataRows = grid.timestamps.map((ts, rowIndex) => {
      const dt = new Date(ts);
      const istStr = dt.toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      });
      const datePart = dt.toLocaleDateString("en-CA", {
        timeZone: "Asia/Kolkata",
      });
      const timePart = dt.toLocaleTimeString("en-GB", {
        timeZone: "Asia/Kolkata",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      });
      const vals = seriesNames.map((name, seriesIndex) => {
        const v = grid.values[seriesIndex]?.[rowIndex];
        return v != null ? Math.round(v * 1000) / 1000 : "";
      });
      return [istStr, datePart, timePart, ...vals];
    });

    const date = meta.startDate || "report";
    const filename = `${meta.machine || "furnace"}_single_report_${date}.xlsx`;
    downloadExcelWorkbook(filename, infoRows, header, dataRows).catch((error) =>
      alert(error.message),
    );
  }

  // ─────────────────────────────────────────────────────────────────────────

  init();
});
