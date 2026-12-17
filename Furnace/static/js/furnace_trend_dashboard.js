document.addEventListener("DOMContentLoaded", function () {
  const REFRESH_MS = 30000;
  const IST_OFFSET_MIN = -330;
  const FETCH_TIMEOUT_MS = 60000;

  const meta = document.getElementById("furnace-trend-meta");
  const API_URL = meta?.dataset.apiUrl || "/furnace/trend-dashboard/data/";
  const EXCEL_EXPORT_URL =
    meta?.dataset.excelExportUrl || "/furnace/single-report/excel/";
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
  const CHARGE_NOS_URL =
    meta?.dataset.chargeNosUrl || "/furnace/ajax/charge-nos/";
  const DEFAULT_PLANT = meta?.dataset.plantCode || "";
  const DEFAULT_MACHINE = meta?.dataset.defaultMachine || "SQF1";
  const DEFAULT_DATE = meta?.dataset.defaultDate || "";
  const DEFAULT_TIME_FROM = meta?.dataset.defaultTimeFrom || "08:00";
  const DEFAULT_TIME_TO = meta?.dataset.defaultTimeTo || "";

  const $form = document.getElementById("filter-form");
  const $charts = document.getElementById("charts-container");
  const $loading = document.getElementById("loading-overlay");
  const $error = document.getElementById("dashboard_error");
  const $windowLabel = document.getElementById("window_label");
  const $clockLabel = document.getElementById("clock_label");
  const $connection = document.getElementById("connection_status");
  const $autoRefresh = document.getElementById("auto_refresh");

  const chartInstances = {};
  let dataSeq = 0;
  let loadingCount = 0;
  let refreshTimer = null;
  let clockTimer = null;
  let initialLoadDone = false;
  let activeController = null;
  let lastPayload = null;
  let modalChart = null;
  let pendingModalKey = null;
  let chargeMap = {}; // chargeno → {start_time, end_time}

  const SHIFT_TIMES = {
    A: { from: "08:00", to: "16:00" },
    B: { from: "16:00", to: "00:00" },
    C: { from: "00:00", to: "08:00" },
    FULL: { from: "08:00", to: "08:00" },
  };

  const CHART_THEME = {
    bg: "transparent",
    text: "#94a3b8",
    grid: "rgba(255, 255, 255, 0.08)",
  };

  function getChartTheme() {
    const isDark = !document
      .querySelector(".trend-dashboard")
      ?.classList.contains(THEME_LIGHT);
    if (isDark) {
      return {
        bg: "transparent",
        text: "#94a3b8",
        grid: "rgba(255, 255, 255, 0.08)",
        tooltipBg: "#1a1f26",
        tooltipText: "#e2e8f0",
      };
    }
    return {
      bg: "transparent",
      text: "#334155",
      grid: "rgba(0, 0, 0, 0.1)",
      tooltipBg: "#ffffff",
      tooltipText: "#0f172a",
    };
  }

  const CHART_LAYOUT = [
    { key: "temp", fallbackTitle: "Furnace Temperature", unit: "°C" },
    { key: "cp", fallbackTitle: "Carbon Potential", unit: "%" },
    { key: "agit", fallbackTitle: "Agitator Speed", unit: "RPM" },
    { key: "oil_temp", fallbackTitle: "Oil Temperature", unit: "°C" },
    { key: "rpm", fallbackTitle: "Furnace RPM", unit: "RPM" },
    { key: "alarms", fallbackTitle: "Alarm Status", unit: "" },
  ];

  const THEME_KEY = "furnace_trend_theme";
  const THEME_DARK = "theme-dark";
  const THEME_LIGHT = "theme-light";

  function _applyTheme(theme) {
    const root = document.querySelector(".trend-dashboard");
    if (!root) return;
    root.classList.remove(THEME_DARK, THEME_LIGHT);
    root.classList.add(theme);

    ["chartExpandModal", "singleReportModal"].forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.classList.remove(THEME_DARK, THEME_LIGHT);
      el.classList.add(theme);
    });

    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch (_) {}
  }

  function _initTheme() {
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved === THEME_LIGHT || saved === THEME_DARK) {
        _applyTheme(saved);
        return;
      }
    } catch (_) {}
    _applyTheme(THEME_DARK);
  }

  function toggleTheme() {
    const root = document.querySelector(".trend-dashboard");
    const isDark = root && root.classList.contains(THEME_DARK);
    _applyTheme(isDark ? THEME_LIGHT : THEME_DARK);
    if (singleReportChart && lastPayload) {
      buildSingleReportChart(lastPayload);
      requestAnimationFrame(() => singleReportChart?.reflow());
    }
    if (modalChart && lastPayload && pendingModalKey) {
      renderModalChart(pendingModalKey, lastPayload);
      requestAnimationFrame(() => modalChart?.reflow());
    }
  }

  /** True when selected window is fully in the past (end date before today IST). */
  function isHistoricalDate() {
    const todayIst = new Date().toLocaleDateString("en-CA", {
      timeZone: "Asia/Kolkata",
    });
    const endDate = _getEndDate() || _getStartDate();
    if (!endDate) return false;
    return endDate < todayIst;
  }

  function skeletonHTML() {
    const bars = Array.from({ length: 10 }, () => "<span></span>").join("");
    return `
      <div class="chart-skeleton">
        <div class="chart-skeleton-bars">${bars}</div>
        <span class="chart-skeleton-label">Loading…</span>
      </div>`;
  }

  // ── Charge No helpers ─────────────────────────────────────────────────────

  async function fetchChargeNos() {
    const plant = document.getElementById("plant")?.value || DEFAULT_PLANT;
    const machine =
      document.getElementById("machine")?.value || DEFAULT_MACHINE;
    const startDate = _getStartDate();
    const endDate = _getEndDate() || startDate;
    if (!startDate) {
      populateChargeNos([]);
      return;
    }
    const $spin = document.getElementById("charge_loading");
    if ($spin) $spin.classList.remove("d-none");
    try {
      const params = new URLSearchParams();
      if (plant) params.set("plant_code", plant);
      params.set("machine", machine);
      params.set("start_date", startDate);
      if (endDate) params.set("end_date", endDate);
      const resp = await fetch(`${CHARGE_NOS_URL}?${params}`, {
        credentials: "same-origin",
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await resp.json();
      populateChargeNos(data.charges || []);
    } catch (_) {
      populateChargeNos([]);
    } finally {
      if ($spin) $spin.classList.add("d-none");
    }
  }

  function populateChargeNos(charges) {
    const $sel = document.getElementById("charge_no");
    if (!$sel) return;
    chargeMap = {};
    const prev = $sel.value;
    $sel.innerHTML = '<option value="">— Select —</option>';
    charges.forEach((c) => {
      chargeMap[c.chargeno] = c;
      const opt = document.createElement("option");
      opt.value = c.chargeno;
      const timeRange =
        c.start_time && c.end_time
          ? ` (${c.start_time}–${c.end_time})`
          : c.start_time
            ? ` (${c.start_time})`
            : "";
      opt.textContent = `${c.chargeno}${timeRange}`;
      $sel.appendChild(opt);
    });
    // restore prev if still available
    if (prev && chargeMap[prev]) $sel.value = prev;
  }

  function applyChargeNoTimes(chargeno) {
    const c = chargeMap[chargeno];
    if (!c) return;
    function toHHMM(val) {
      if (!val) return "";
      if (val.includes("T")) return val.split("T")[1].slice(0, 5);
      return val.slice(0, 5);
    }
    function toDatePart(val) {
      if (!val) return "";
      if (val.includes("T")) return val.split("T")[0];
      return "";
    }
    if (c.start_dt) {
      _fpSetDatetime(
        fpDatetimeFrom,
        toDatePart(c.start_dt),
        toHHMM(c.start_dt),
      );
    }
    if (c.end_dt) {
      _fpSetDatetime(fpDatetimeTo, toDatePart(c.end_dt), toHHMM(c.end_dt));
    } else if (c.start_dt) {
      _fpSetDatetime(fpDatetimeTo, toDatePart(c.start_dt), toHHMM(c.start_dt));
    }
  }

  // ─────────────────────────────────────────────────────────────────────────
  // Flatpickr instances (module-scoped so applyChargeNoTimes can set values)
  let fpDatetimeFrom = null;
  let fpDatetimeTo = null;

  function _fpDatetimeVal(fp) {
    // Returns { date: "YYYY-MM-DD", time: "HH:MM" } from a datetime flatpickr instance
    if (!fp || !fp.selectedDates.length) return { date: "", time: "" };
    const d = fp.selectedDates[0];
    const date = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const time = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    return { date, time };
  }

  function _fpSetDatetime(fp, dateStr, timeStr) {
    // dateStr = "YYYY-MM-DD", timeStr = "HH:MM"
    if (!fp) return;
    const [y, mo, day] = (dateStr || "").split("-").map(Number);
    const [h, mi] = (timeStr || "00:00").split(":").map(Number);
    if (!y) return;
    const d = new Date(y, mo - 1, day, h || 0, mi || 0, 0, 0);
    fp.setDate(d, false);
  }

  function _getStartDate() {
    return _fpDatetimeVal(fpDatetimeFrom).date;
  }
  function _getEndDate() {
    return _fpDatetimeVal(fpDatetimeTo).date;
  }
  function _getTimeFrom() {
    return _fpDatetimeVal(fpDatetimeFrom).time;
  }
  function _getTimeTo() {
    return _fpDatetimeVal(fpDatetimeTo).time;
  }

  function init() {
    _initTheme();
    // ── Flatpickr: combined datetime pickers ─────────────────────────────
    const commonDatetimeCfg = {
      enableTime: true,
      dateFormat: "Y-m-d H:i",
      time_24hr: true,
      disableMobile: true,
      allowInput: false,
    };

    const onFromChange = () => {
      fetchChargeNos();
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = null;
      }
      requestTrendData(true);
    };
    const onToChange = () => {
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = null;
      }
      requestTrendData(true);
    };

    // Build default datetime strings: "YYYY-MM-DD HH:MM"
    const defaultFromDt = DEFAULT_DATE
      ? `${DEFAULT_DATE} ${DEFAULT_TIME_FROM || "08:00"}`
      : undefined;
    const defaultToDt = DEFAULT_DATE
      ? `${DEFAULT_DATE} ${DEFAULT_TIME_TO || nowTimeIst()}`
      : undefined;

    fpDatetimeFrom = flatpickr("#datetime_from", {
      ...commonDatetimeCfg,
      defaultDate: defaultFromDt,
      onChange: onFromChange,
    });
    fpDatetimeTo = flatpickr("#datetime_to", {
      ...commonDatetimeCfg,
      defaultDate: defaultToDt,
      onChange: onToChange,
    });

    $form?.addEventListener("submit", (e) => {
      e.preventDefault();
      requestTrendData(true);
    });

    // plant / machine → reload charge nos + data
    ["plant", "machine"].forEach((id) => {
      document.getElementById(id)?.addEventListener("change", () => {
        fetchChargeNos();
        if (refreshTimer) {
          clearInterval(refreshTimer);
          refreshTimer = null;
        }
        requestTrendData(true);
      });
    });

    document.getElementById("shift")?.addEventListener("change", () => {
      applyShiftTimes();
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = null;
      }
      requestTrendData(true);
    });

    // Charge no select → fill dates + times + apply
    document.getElementById("charge_no")?.addEventListener("change", (e) => {
      const val = e.target.value;
      if (val) {
        applyChargeNoTimes(val);
        if (refreshTimer) {
          clearInterval(refreshTimer);
          refreshTimer = null;
        }
        requestTrendData(true);
      }
    });

    $autoRefresh?.addEventListener("change", setupAutoRefresh);
    document
      .getElementById("theme-toggle")
      ?.addEventListener("click", toggleTheme);
    initChartExpandModal();

    // Single Report button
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
    document
      .getElementById("singleReportModal")
      ?.addEventListener("hidden.bs.modal", () => {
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

    startClock();
    ensureChartShells(true);
    fetchChargeNos();
    requestTrendData(true);
  }

  function nowTimeIst() {
    return new Date().toLocaleTimeString("en-GB", {
      timeZone: "Asia/Kolkata",
      hour12: false,
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  async function parseJsonResponse(response) {
    const text = await response.text();
    if (!text) {
      return {};
    }

    const trimmed = text.trimStart();
    if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
      try {
        return JSON.parse(text);
      } catch (_error) {
        throw new Error("Invalid JSON response from server.");
      }
    }

    if (trimmed.startsWith("<")) {
      if (response.status === 401 || response.redirected) {
        throw new Error("Session expired. Please sign in again.");
      }
      throw new Error(
        `Server error (${response.status}). Try a shorter time range or check server logs.`,
      );
    }

    throw new Error(`Unexpected response (${response.status}).`);
  }

  function applyShiftTimes() {
    const shift = document.getElementById("shift")?.value || "A";
    const times = SHIFT_TIMES[shift] || SHIFT_TIMES.A;
    const todayIst = new Date().toLocaleDateString("en-CA", {
      timeZone: "Asia/Kolkata",
    });
    // Use the current From date as the base, or today
    const fromDate = _getStartDate() || todayIst;
    let toDate = fromDate;
    let toTime = times.to;
    // If shift crosses midnight (C shift), "to" date is next day
    if (times.from > times.to && times.to !== "00:00") {
      const d = new Date(fromDate);
      d.setDate(d.getDate() + 1);
      toDate = d.toLocaleDateString("en-CA", {
        timeZone: "Asia/Kolkata",
      });
    }
    if (fromDate === todayIst && toTime !== "00:00" && toTime > nowTimeIst()) {
      toTime = nowTimeIst();
    }
    _fpSetDatetime(fpDatetimeFrom, fromDate, times.from);
    _fpSetDatetime(fpDatetimeTo, toDate, toTime);
  }

  function requestTrendData(isFilterChange = false) {
    if (isFilterChange) {
      lastPayload = null;
      ensureChartShells(true);
      fetchData({ background: false });
      return;
    }
    if (!lastPayload) {
      ensureChartShells(true);
    }
    fetchData({ background: !!lastPayload });
  }

  function setupAutoRefresh() {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
    if (!$autoRefresh?.checked || !initialLoadDone || isHistoricalDate()) {
      return;
    }
    refreshTimer = setInterval(
      () => fetchData({ background: true }),
      REFRESH_MS,
    );
  }

  function startClock() {
    const tick = () => {
      const now = new Date().toLocaleTimeString("en-GB", {
        timeZone: "Asia/Kolkata",
        hour12: false,
      });
      if ($clockLabel) $clockLabel.textContent = `${now} IST`;
    };
    tick();
    clockTimer = setInterval(tick, 1000);
  }

  function queryParams() {
    const plant = document.getElementById("plant")?.value || DEFAULT_PLANT;
    const machine =
      document.getElementById("machine")?.value || DEFAULT_MACHINE;
    const startDate = _getStartDate();
    const endDate = _getEndDate() || startDate;
    const shift = document.getElementById("shift")?.value || "A";
    const timeFrom = _getTimeFrom();
    const timeTo = _getTimeTo();
    const params = new URLSearchParams();
    if (plant) params.set("plant_code", plant);
    params.set("machine", machine);
    const todayIst = new Date().toLocaleDateString("en-CA", {
      timeZone: "Asia/Kolkata",
    });
    if (startDate) {
      params.set("start_date", startDate);
      params.set("end_date", endDate || startDate);
      params.set("date", startDate);
      params.set("shift", shift);
      if (timeFrom) params.set("time_from", timeFrom);
      if (timeTo) params.set("time_to", timeTo);
      if (startDate === todayIst) params.set("today_shift", "1");
    } else {
      params.set("today_shift", "1");
    }
    return params.toString();
  }

  function chartQueryParams(chartKey) {
    const params = new URLSearchParams(queryParams());
    if (chartKey) params.set("chart", chartKey);
    return params.toString();
  }

  function setLoading(show) {
    if (!$loading) return;
    loadingCount = Math.max(0, loadingCount + (show ? 1 : -1));
    $loading.classList.toggle("d-none", loadingCount === 0);
  }

  function showError(message) {
    if (!$error) return;
    $error.textContent = message;
    $error.classList.remove("d-none");
    setConnection(false);
  }

  function clearError() {
    if (!$error) return;
    $error.textContent = "";
    $error.classList.add("d-none");
    setConnection(true);
  }

  function setConnection(ok) {
    if (!$connection) return;
    $connection.textContent = ok ? "● Connected" : "● Disconnected";
    $connection.classList.toggle("connection-status--ok", ok);
    $connection.classList.toggle("connection-status--bad", !ok);
  }

  async function fetchData(options = {}) {
    const { background = false } = options;
    const seq = ++dataSeq;

    if (activeController) {
      activeController.abort();
    }
    const controller = new AbortController();
    activeController = controller;
    const timeoutId = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);

    if (!background) setLoading(true);

    try {
      const reqUrl = `${API_URL}?${queryParams()}`;
      const response = await fetch(reqUrl, {
        credentials: "same-origin",
        signal: controller.signal,
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await parseJsonResponse(response);
      if (seq !== dataSeq) return;
      if (!response.ok || data.error) {
        if (!background) showError(data.error || "Unable to load trend data");
        return;
      }
      clearError();
      lastPayload = data;
      renderDashboard(data, seq);

      if (!initialLoadDone) {
        initialLoadDone = true;
        setupAutoRefresh();
      } else {
        setupAutoRefresh();
      }
    } catch (err) {
      if (err.name === "AbortError") {
        if (!background && seq === dataSeq) {
          showError("Request timed out — try Apply again");
          CHART_LAYOUT.forEach((cfg) => {
            const el = document.getElementById(`chart-${cfg.key}`);
            if (el && el.querySelector(".chart-skeleton")) {
              el.innerHTML = '<p class="chart-empty">No data</p>';
            }
          });
        }
        return;
      }
      if (seq !== dataSeq) return;
      if (!background) {
        showError(err.message || "Network error");
        if (!lastPayload) {
          CHART_LAYOUT.forEach((cfg) => {
            const el = document.getElementById(`chart-${cfg.key}`);
            if (el && el.querySelector(".chart-skeleton")) {
              el.innerHTML = '<p class="chart-empty">No data</p>';
            }
          });
        }
      }
    } finally {
      clearTimeout(timeoutId);
      if (!background) setLoading(false);
    }
  }

  function ensureChartShells(withSkeleton = false) {
    if (!$charts) return;
    $charts.innerHTML = CHART_LAYOUT.map(
      (cfg) => `
        <div class="chart-card" id="card-${cfg.key}">
          <div class="chart-card-header">
            <div class="chart-card-title">${cfg.fallbackTitle}${cfg.unit ? ` (${cfg.unit})` : ""}</div>
            <button type="button" class="chart-expand-btn" data-chart-key="${cfg.key}" title="Expand chart" aria-label="Expand chart">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <polyline points="15 3 21 3 21 9"></polyline>
                <polyline points="9 21 3 21 3 15"></polyline>
                <line x1="21" y1="3" x2="14" y2="10"></line>
                <line x1="3" y1="21" x2="10" y2="14"></line>
              </svg>
            </button>
          </div>
          <div class="chart-card-body" id="chart-${cfg.key}">${withSkeleton ? skeletonHTML() : ""}</div>
        </div>
      `,
    ).join("");

    $charts.querySelectorAll(".chart-expand-btn").forEach((btn) => {
      btn.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const key = btn.dataset.chartKey;
        if (key) openChartModal(key);
      });
    });
  }

  function chartMapFromPayload(charts) {
    const map = {};
    (charts || []).forEach((chart) => {
      map[chart.key] = chart;
    });
    return map;
  }

  function windowBounds(data) {
    const startMs = Number(data?.window?.start_ms);
    const endMs = Number(data?.window?.end_ms);
    if (Number.isFinite(startMs) && Number.isFinite(endMs) && endMs > startMs) {
      return { startMs, endMs };
    }
    return { startMs: undefined, endMs: undefined };
  }

  function chartTimestamp(value) {
    if (typeof value === "number") return value;
    if (typeof value !== "string") return Number.NaN;
    const raw = value.trim();
    const iso = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? raw : `${raw}+05:30`;
    return Date.parse(iso);
  }

  function baseOptions(height = 210, xMin, xMax) {
    const theme = getChartTheme();
    const xAxis = {
      type: "datetime",
      ordinal: false,
      startOnTick: false,
      endOnTick: false,
      minPadding: 0,
      maxPadding: 0,
      labels: { style: { color: theme.text, fontSize: "10px" } },
      gridLineColor: theme.grid,
      lineColor: theme.grid,
    };
    if (xMin != null) xAxis.min = xMin;
    if (xMax != null) xAxis.max = xMax;
    if (xMin != null && xMax != null) xAxis.minRange = xMax - xMin;
    return {
      chart: {
        type: "line",
        backgroundColor: theme.bg,
        height,
        spacing: [8, 8, 8, 8],
      },
      title: { text: null },
      credits: { enabled: false },
      exporting: { enabled: false },
      accessibility: { enabled: true },
      time: { timezoneOffset: IST_OFFSET_MIN },
      legend: {
        enabled: true,
        itemStyle: { color: theme.text, fontSize: "10px" },
      },
      xAxis,
      yAxis: {
        title: { text: null },
        labels: { style: { color: theme.text, fontSize: "10px" } },
        gridLineColor: theme.grid,
      },
      tooltip: {
        shared: true,
        backgroundColor: theme.tooltipBg,
        style: { color: theme.tooltipText, fontSize: "11px" },
      },
    };
  }

  function seriesFromChartData(chartData, isAlarm, startMs, endMs) {
    return (chartData.series || []).map((s) => ({
      name: s.name,
      data: (s.data || [])
        .map((pt) => {
          const rawX = pt.x ?? pt[0];
          const x = chartTimestamp(rawX);
          return [x, pt.y ?? pt[1]];
        })
        .filter(
          ([x]) =>
            Number.isFinite(x) &&
            (startMs == null || x >= startMs) &&
            (endMs == null || x <= endMs),
        ),
      color: s.color,
      dashStyle: s.dashStyle || "Solid",
      marker: { enabled: false, radius: 2 },
      step: isAlarm ? "left" : undefined,
      lineWidth: isAlarm ? 2 : 1.5,
    }));
  }

  function renderDashboard(data, seq, onlyKey = null) {
    if (seq !== dataSeq) return;

    if ($windowLabel && data.window) {
      $windowLabel.textContent = `${data.window.start} → ${data.window.end}`;
    }
    if (data.fallback && $windowLabel) {
      $windowLabel.textContent = `${data.fallback_message || "Showing latest available data"} | ${$windowLabel.textContent}`;
      $windowLabel.classList.add("fallback-warning");
    } else if ($windowLabel) {
      $windowLabel.classList.remove("fallback-warning");
    }

    const chartMap = chartMapFromPayload(data.charts);
    const { startMs, endMs } = windowBounds(data);

    CHART_LAYOUT.filter((layout) => !onlyKey || layout.key === onlyKey).forEach(
      (layout) => {
        const container = document.getElementById(`chart-${layout.key}`);
        if (!container || typeof Highcharts === "undefined") return;

        const chartData = chartMap[layout.key];
        const titleEl = document.querySelector(
          `#card-${layout.key} .chart-card-title`,
        );
        const unit = chartData?.unit || layout.unit;
        if (titleEl) {
          titleEl.textContent = `${chartData?.title || layout.fallbackTitle}${unit ? ` (${unit})` : ""}`;
        }

        if (!chartData?.series?.length) {
          container.innerHTML = '<p class="chart-empty">No data</p>';
          if (chartInstances[layout.key]) {
            chartInstances[layout.key].destroy();
            delete chartInstances[layout.key];
          }
          return;
        }

        container.innerHTML = "";
        if (chartInstances[layout.key]) {
          try {
            chartInstances[layout.key].destroy();
          } catch (_) {}
          delete chartInstances[layout.key];
        }

        const isAlarm = layout.key === "alarms";
        const opts = baseOptions(210, startMs, endMs);
        chartInstances[layout.key] = Highcharts.chart(container, {
          ...opts,
          yAxis: {
            ...opts.yAxis,
            min: isAlarm ? 0 : undefined,
            max: isAlarm ? 1 : undefined,
            tickInterval: isAlarm ? 1 : undefined,
          },
          series: seriesFromChartData(chartData, isAlarm, startMs, endMs),
        });
      },
    );
  }

  function setModalLoading(show) {
    document
      .getElementById("chart_expand_loading")
      ?.classList.toggle("d-none", !show);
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

  function renderModalChart(layoutKey, data) {
    const container = document.getElementById("chart_expand_container");
    if (!container || typeof Highcharts === "undefined") return;

    if (modalChart) {
      try {
        modalChart.destroy();
      } catch (_) {}
      modalChart = null;
    }
    container.innerHTML = "";

    const layout = CHART_LAYOUT.find((c) => c.key === layoutKey) || {
      key: layoutKey,
      fallbackTitle: "Chart",
      unit: "",
    };
    const chartMap = chartMapFromPayload(data?.charts);
    const chartData = chartMap[layoutKey];
    const unit = chartData?.unit || layout.unit;
    const title = `${chartData?.title || layout.fallbackTitle}${unit ? ` (${unit})` : ""}`;

    const titleEl = document.getElementById("chartExpandTitle");
    if (titleEl) titleEl.textContent = title;
    const subEl = document.getElementById("chartExpandSubtitle");
    if (subEl && data?.window) {
      subEl.textContent = `${data.window.start} → ${data.window.end} IST`;
    } else if (subEl) {
      subEl.textContent = "";
    }

    if (!chartData?.series?.length) {
      container.innerHTML = '<p class="chart-empty">No data</p>';
      return;
    }

    const { startMs, endMs } = windowBounds(data);
    const modalBody = container.closest(".chart-expand-modal-body");
    const height = Math.max(
      420,
      (modalBody?.clientHeight || window.innerHeight * 0.78) - 24,
    );
    const isAlarm = layoutKey === "alarms";
    const opts = baseOptions(height, startMs, endMs);
    opts.legend.itemStyle.fontSize = "12px";
    opts.xAxis.labels.style.fontSize = "11px";
    opts.yAxis.labels.style.fontSize = "11px";

    modalChart = Highcharts.chart(container, {
      ...opts,
      chart: {
        ...opts.chart,
        height,
        spacing: [12, 16, 16, 12],
      },
      yAxis: {
        ...opts.yAxis,
        min: isAlarm ? 0 : undefined,
        max: isAlarm ? 1 : undefined,
        tickInterval: isAlarm ? 1 : undefined,
      },
      series: seriesFromChartData(chartData, isAlarm, startMs, endMs),
    });
  }

  async function openChartModal(chartKey) {
    const modalEl = document.getElementById("chartExpandModal");
    if (!modalEl || typeof bootstrap === "undefined") return;

    pendingModalKey = chartKey;
    setModalLoading(true);

    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();
    await waitForModalShown(modalEl);
    if (pendingModalKey !== chartKey) return;

    // Show cached payload immediately (same filter window)
    if (lastPayload) {
      renderModalChart(chartKey, lastPayload);
      setModalLoading(false);
      requestAnimationFrame(() => modalChart?.reflow());
    }

    // Refresh once so modal has latest points for full filter range
    try {
      const response = await fetch(`${API_URL}?${queryParams()}`, {
        credentials: "same-origin",
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await parseJsonResponse(response);
      if (pendingModalKey !== chartKey) return;
      if (response.ok && !data.error) {
        lastPayload = data;
        renderModalChart(chartKey, data);
        if ($windowLabel && data.window) {
          $windowLabel.textContent = `${data.window.start} → ${data.window.end}`;
        }
      }
    } catch (_) {
      // keep cached chart if refresh fails
    } finally {
      if (pendingModalKey === chartKey) setModalLoading(false);
      requestAnimationFrame(() => modalChart?.reflow());
    }
  }

  function initChartExpandModal() {
    const modalEl = document.getElementById("chartExpandModal");
    if (!modalEl) return;

    modalEl.addEventListener("hidden.bs.modal", () => {
      pendingModalKey = null;
      if (modalChart) {
        try {
          modalChart.destroy();
        } catch (_) {}
        modalChart = null;
      }
      const container = document.getElementById("chart_expand_container");
      if (container) container.innerHTML = "";
      setModalLoading(false);
    });

    modalEl.addEventListener("shown.bs.modal", () => {
      requestAnimationFrame(() => modalChart?.reflow());
    });
  }

  // ── Single Report ─────────────────────────────────────────────────────────

  const SINGLE_REPORT_SERIES = [
    // key, label, yAxis (0=temp/left, 1=cp/right), color, dash
    {
      chartKey: "temp",
      seriesName: "Temp PV",
      matchName: "PV",
      yAxis: 0,
      color: "#f5a623",
      dash: "Solid",
    },
    {
      chartKey: "temp",
      seriesName: "Temp SP",
      matchName: "SP",
      yAxis: 0,
      color: "#94a3b8",
      dash: "Dash",
    },
    {
      chartKey: "cp",
      seriesName: "CP PV",
      matchName: "PV",
      yAxis: 1,
      color: "#26d07c",
      dash: "Solid",
    },
    {
      chartKey: "cp",
      seriesName: "CP SP",
      matchName: "SP",
      yAxis: 1,
      color: "#e2e8f0",
      dash: "Dash",
    },
    {
      chartKey: "oil_temp",
      seriesName: "Oil L PV",
      matchName: "Left PV",
      yAxis: 2,
      color: "#22d3ee",
      dash: "Solid",
    },
    {
      chartKey: "oil_temp",
      seriesName: "Oil R PV",
      matchName: "Right PV",
      yAxis: 2,
      color: "#38bdf8",
      dash: "Dash",
    },
    {
      chartKey: "oil_temp",
      seriesName: "Oil Temp SP",
      matchName: "SP",
      yAxis: 2,
      color: "#e2e8f0",
      dash: "Dash",
    },
    {
      chartKey: "agit",
      seriesName: "Agit PV",
      matchName: "PV",
      yAxis: 3,
      color: "#a78bfa",
      dash: "Solid",
    },
    {
      chartKey: "agit",
      seriesName: "Agit SP",
      matchName: "SP",
      yAxis: 3,
      color: "#7c3aed",
      dash: "Dash",
    },
    {
      chartKey: "rpm",
      seriesName: "RPM",
      matchName: "PV",
      yAxis: 3,
      color: "#f472b6",
      dash: "Solid",
    },
  ];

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

    const chartMap = chartMapFromPayload(data?.charts);
    const { startMs, endMs } = windowBounds(data);

    // Build series by matching names to source chart keys
    const seriesData = [];
    SINGLE_REPORT_SERIES.forEach((cfg) => {
      const chartData = chartMap[cfg.chartKey];
      if (!chartData) return;
      const src = (chartData.series || []).find(
        (s) => s.name?.toLowerCase() === cfg.matchName.toLowerCase(),
      );
      if (!src?.data?.length) return;
      seriesData.push({
        name: cfg.seriesName,
        data: src.data
          .map((pt) => {
            const rawX = pt.x ?? pt[0];
            const x = typeof rawX === "number" ? rawX : Date.parse(rawX);
            return [x, pt.y ?? pt[1]];
          })
          .filter(
            ([x]) =>
              Number.isFinite(x) &&
              (startMs == null || x >= startMs) &&
              (endMs == null || x <= endMs),
          ),
        color: cfg.color,
        dashStyle: cfg.dash,
        yAxis: cfg.yAxis,
        lineWidth: 1.5,
        marker: { enabled: false },
      });
    });

    if (!seriesData.length) {
      container.innerHTML =
        '<p class="chart-empty" style="padding:3rem;text-align:center;">No data available</p>';
      return;
    }

    const modalBody = container.closest(".single-report-modal-body");
    const chartH = Math.max(
      440,
      (modalBody?.clientHeight || window.innerHeight * 0.72) - 180,
    );
    const theme = getChartTheme();
    const textColor = theme.text;
    const gridColor = theme.grid;

    const yAxes = [
      {
        title: {
          text: "Temperature (°C)",
          style: { color: "#f5a623", fontSize: "10px" },
        },
        labels: { style: { color: "#f5a623", fontSize: "10px" } },
        gridLineColor: gridColor,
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

    const xAxis = {
      type: "datetime",
      ordinal: false,
      startOnTick: false,
      endOnTick: false,
      minPadding: 0,
      maxPadding: 0,
      labels: { style: { color: textColor, fontSize: "10px" } },
      gridLineColor: gridColor,
      lineColor: gridColor,
    };
    if (startMs != null) xAxis.min = startMs;
    if (endMs != null) xAxis.max = endMs;
    if (startMs != null && endMs != null) {
      xAxis.minRange = endMs - startMs;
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
      exporting: {
        enabled: false,
      },
      accessibility: { enabled: true },
      time: { timezoneOffset: IST_OFFSET_MIN },
      legend: {
        enabled: false,
      },
      xAxis,
      yAxis: yAxes,
      tooltip: {
        shared: true,
        backgroundColor: theme.tooltipBg,
        style: { color: theme.tooltipText, fontSize: "11px" },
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

    // Build legend table
    buildSingleReportLegend(data, seriesData);

    // Store for Excel / Image export
    lastSingleReportSeriesData = seriesData;
    lastSingleReportMeta = {
      chargeno: document.getElementById("charge_no")?.value || "",
      machine: document.getElementById("machine")?.value || "",
      startDate: _getStartDate(),
      endDate: _getEndDate(),
      timeFrom: _getTimeFrom(),
      timeTo: _getTimeTo(),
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
    const chargeno = document.getElementById("charge_no")?.value || "—";
    const machine = document.getElementById("machine")?.value || "—";
    const win = data?.window || {};

    // Build using DOM — no inline styles (CSP blocks them)
    const table = document.createElement("table");
    table.className = "single-report-legend-table";

    // Info row
    const infoRow = table.insertRow();
    [
      `Charge: ${chargeno}`,
      `Machine: ${machine}`,
      `Window: ${win.start || "—"} → ${win.end || "—"} IST`,
    ].forEach((text) => {
      const td = infoRow.insertCell();
      td.className = "srlt-info";
      td.textContent = text;
    });

    // Series row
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
      td.dataset.color = s.color; // set via JS property (not style attr)
      td.style.setProperty("--series-color", s.color); // CSS var OK with self src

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
      swatch.dataset.color = s.color;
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

      // Apply color via JS (not inline style attr — bypasses CSP attr restriction)
      td.style.color = s.color;
      swatch.style.borderTopColor = s.color;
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

  // ── Single Report — Image download via Highcharts SVG → Canvas → PNG ──────
  function downloadSingleReportImage() {
    const meta = lastSingleReportMeta;
    const charge = meta.chargeno ? `_${meta.chargeno}` : "";
    const filename = `${meta.machine || "furnace"}_single_report${charge}_${meta.startDate || "report"}.png`;

    const btn = document.getElementById("single-report-img-btn");
    const resetBtn = () => {
      if (btn) {
        btn.removeAttribute("disabled");
        btn.innerHTML =
          '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:4px;vertical-align:-1px"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg> Image';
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

  // ── Single Report — Excel download ────────────────────────────────────────
  async function downloadSingleReportExcel() {
    if (!lastSingleReportSeriesData.length) return;

    const meta = lastSingleReportMeta;
    const seriesData = lastSingleReportSeriesData;
    const grid = buildThirtySecondGrid(
      seriesData,
      Number(meta.window?.start_ms),
      Math.min(Number(meta.window?.end_ms), Date.now()),
    );

    const seriesNames = seriesData.map((s) => s.name);

    // ── Sheet 1: Info ──────────────────────────────────────────────────────
    const infoRows = [
      ["Furnace Single Report"],
      [],
      ["Machine", meta.machine || "—"],
      ["Charge No", meta.chargeno || "—"],
      ["Sampling Interval", "30 seconds"],
      ["Start Date", meta.startDate || "—"],
      ["End Date", meta.endDate || "—"],
      ["From (IST)", meta.timeFrom || "—"],
      ["To (IST)", meta.timeTo || "—"],
      ["Window Start", meta.window.start || "—"],
      ["Window End", meta.window.end || "—"],
      [],
      [
        "Generated",
        new Date().toLocaleString("en-IN", {
          timeZone: "Asia/Kolkata",
        }) + " IST",
      ],
    ];
    // ── Sheet 2: Time-series data ──────────────────────────────────────────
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

    const charge = meta.chargeno ? `_${meta.chargeno}` : "";
    const date = meta.startDate || "report";
    const filename = `${meta.machine || "furnace"}_single_report${charge}_${date}.xlsx`;
    downloadExcelWorkbook(filename, infoRows, header, dataRows).catch((error) =>
      alert(error.message),
    );
  }

  async function openSingleReport() {
    const modalEl = document.getElementById("singleReportModal");
    if (!modalEl || typeof bootstrap === "undefined") return;

    setSingleReportLoading(true);
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();

    // Show current chart data first. Refresh in background.
    let payload = lastPayload;
    const refreshPromise = fetch(`${API_URL}?${queryParams()}`, {
      credentials: "same-origin",
      cache: "no-store",
      headers: { "X-Requested-With": "XMLHttpRequest" },
    })
      .then(async (resp) => {
        const data = await parseJsonResponse(resp);
        return resp.ok && !data.error ? data : null;
      })
      .catch(() => null);

    await waitForModalShown(modalEl);
    setSingleReportLoading(false);

    const machine = document.getElementById("machine")?.value || "—";
    const chargeno = document.getElementById("charge_no")?.value || "";
    const startDate = _getStartDate();
    const endDate = _getEndDate() || startDate;
    const timeFrom = _getTimeFrom();
    const timeTo = _getTimeTo();

    const titleEl = document.getElementById("singleReportTitle");
    if (titleEl) titleEl.textContent = `${machine} — Single Report`;

    const subtitle = document.getElementById("singleReportSubtitle");
    if (subtitle && payload && payload.window) {
      const win = payload.window;
      const base = `${win.start} → ${win.end} IST`;
      const notice = payload.fallback
        ? `${payload.fallback_message || "Showing latest available data"} | `
        : "";
      const chargeInfo = chargeno ? ` | Charge: ${chargeno}` : "";
      subtitle.textContent = `${notice}${base}${chargeInfo}`;
    } else if (subtitle) {
      const timeRange =
        timeFrom && timeTo ? ` | ${timeFrom} – ${timeTo} IST` : "";
      const chargeInfo = chargeno ? ` | Charge: ${chargeno}` : "";
      subtitle.textContent = `${startDate || ""}${timeRange}${chargeInfo}`;
    }

    if (payload) {
      buildSingleReportChart(payload);
      requestAnimationFrame(() => singleReportChart?.reflow());
    } else {
      const c = document.getElementById("single_report_chart_container");
      if (c)
        c.innerHTML =
          '<p class="chart-empty" style="padding:3rem;text-align:center;">No data — check filters and try again</p>';
    }

    refreshPromise.then((data) => {
      if (!data) return;
      lastPayload = data;
      buildSingleReportChart(data);
      requestAnimationFrame(() => singleReportChart?.reflow());
    });
  }

  // ─────────────────────────────────────────────────────────────────────────

  function initTheme() {
    try {
      const saved = localStorage.getItem("furnace_trend_theme");
      if (saved === "theme-light" || saved === "theme-dark") {
        const root = document.querySelector(".trend-dashboard");
        if (root) root.classList.add(saved);
        return;
      }
    } catch (_) {}
    const root = document.querySelector(".trend-dashboard");
    if (root) root.classList.add("theme-dark");
  }

  initTheme();
  init();
});
