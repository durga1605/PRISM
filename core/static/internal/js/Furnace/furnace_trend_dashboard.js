document.addEventListener("DOMContentLoaded", function () {
  const REFRESH_MS = 30000;
  const IST_OFFSET_MIN = -330;
  const FETCH_TIMEOUT_MS = 90000;

  const meta = document.getElementById("furnace-trend-meta");
  const API_URL = meta?.dataset.apiUrl || "/furnace/trend-dashboard/data/";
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

  const CHART_LAYOUT = [
    { key: "temp", fallbackTitle: "Furnace Temperature", unit: "°C" },
    { key: "cp", fallbackTitle: "Carbon Potential", unit: "%" },
    { key: "agit", fallbackTitle: "Agitator Speed", unit: "RPM" },
    { key: "oil_temp", fallbackTitle: "Oil Temperature", unit: "°C" },
    { key: "rpm", fallbackTitle: "Furnace RPM", unit: "RPM" },
    { key: "alarms", fallbackTitle: "Alarm Status", unit: "" },
  ];

  /** True when selected date is strictly before today (IST). */
  function isHistoricalDate() {
    const dateVal = document.getElementById("date")?.value || "";
    if (!dateVal) return false;
    const todayIst = new Date().toLocaleDateString("en-CA", {
      timeZone: "Asia/Kolkata",
    });
    return dateVal < todayIst;
  }

  function skeletonHTML() {
    const bars = Array.from({ length: 10 }, () => "<span></span>").join("");
    return `
      <div class="chart-skeleton">
        <div class="chart-skeleton-bars">${bars}</div>
        <span class="chart-skeleton-label">Loading…</span>
      </div>`;
  }

  function init() {
    if (DEFAULT_DATE) {
      const dateEl = document.getElementById("date");
      if (dateEl && !dateEl.value) dateEl.value = DEFAULT_DATE;
    }
    const fromEl = document.getElementById("time_from");
    const toEl = document.getElementById("time_to");
    if (fromEl && !fromEl.value) fromEl.value = DEFAULT_TIME_FROM;
    if (toEl && !toEl.value) toEl.value = DEFAULT_TIME_TO || nowTimeIst();

    $form?.addEventListener("submit", (e) => {
      e.preventDefault();
      requestTrendData(true);
    });

    ["plant", "machine", "date", "time_from", "time_to"].forEach((id) => {
      document.getElementById(id)?.addEventListener("change", () => {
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

    $autoRefresh?.addEventListener("change", setupAutoRefresh);
    initChartExpandModal();
    startClock();
    ensureChartShells(true);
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
    const fromEl = document.getElementById("time_from");
    const toEl = document.getElementById("time_to");
    if (fromEl) fromEl.value = times.from;
    if (toEl) {
      const todayIst = new Date().toLocaleDateString("en-CA", {
        timeZone: "Asia/Kolkata",
      });
      const dateVal = document.getElementById("date")?.value || "";
      if (
        dateVal === todayIst &&
        times.to !== "00:00" &&
        times.to > nowTimeIst()
      ) {
        toEl.value = nowTimeIst();
      } else {
        toEl.value = times.to;
      }
    }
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
    const date = document.getElementById("date")?.value || "";
    const shift = document.getElementById("shift")?.value || "A";
    const timeFrom = document.getElementById("time_from")?.value || "";
    const timeTo = document.getElementById("time_to")?.value || "";
    const params = new URLSearchParams();
    if (plant) params.set("plant_code", plant);
    params.set("machine", machine);

    const todayIst = new Date().toLocaleDateString("en-CA", {
      timeZone: "Asia/Kolkata",
    });

    if (date) {
      params.set("date", date);
      params.set("shift", shift);
      if (timeFrom) params.set("time_from", timeFrom);
      if (timeTo) params.set("time_to", timeTo);
      if (date === todayIst) params.set("today_shift", "1");
    } else {
      params.set("today_shift", "1");
    }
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
      if (typeof console !== "undefined" && console.debug) {
        console.debug("Furnace trend fetch:", reqUrl);
      }

      const response = await fetch(reqUrl, {
        credentials: "same-origin",
        signal: controller.signal,
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const data = await parseJsonResponse(response);

      if (seq !== dataSeq) return;

      if (!response.ok || data.error) {
        if (!background) {
          showError(data.error || "Unable to load trend data");
          if (!lastPayload) {
            CHART_LAYOUT.forEach((cfg) => {
              const el = document.getElementById(`chart-${cfg.key}`);
              if (el && el.querySelector(".chart-skeleton")) {
                el.innerHTML = '<p class="chart-empty">No data</p>';
              }
            });
          }
        }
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

  function baseOptions(height = 210, xMin, xMax) {
    const xAxis = {
      type: "datetime",
      labels: { style: { color: CHART_THEME.text, fontSize: "10px" } },
      gridLineColor: CHART_THEME.grid,
      lineColor: CHART_THEME.grid,
    };
    if (xMin != null) xAxis.min = xMin;
    if (xMax != null) xAxis.max = xMax;
    return {
      chart: {
        type: "line",
        backgroundColor: CHART_THEME.bg,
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
        itemStyle: { color: CHART_THEME.text, fontSize: "10px" },
      },
      xAxis,
      yAxis: {
        title: { text: null },
        labels: { style: { color: CHART_THEME.text, fontSize: "10px" } },
        gridLineColor: CHART_THEME.grid,
      },
      tooltip: {
        shared: true,
        backgroundColor: "#1a1f26",
        style: { color: "#e2e8f0", fontSize: "11px" },
      },
    };
  }

  function seriesFromChartData(chartData, isAlarm) {
    return (chartData.series || []).map((s) => ({
      name: s.name,
      data: (s.data || []).map((pt) => [pt.x ?? pt[0], pt.y ?? pt[1]]),
      color: s.color,
      dashStyle: s.dashStyle || "Solid",
      marker: { enabled: false, radius: 2 },
      step: isAlarm ? "left" : undefined,
      lineWidth: isAlarm ? 2 : 1.5,
    }));
  }

  function renderDashboard(data, seq) {
    if (seq !== dataSeq) return;

    if ($windowLabel && data.window) {
      $windowLabel.textContent = `${data.window.start} → ${data.window.end}`;
    }

    const chartMap = chartMapFromPayload(data.charts);
    const { startMs, endMs } = windowBounds(data);

    CHART_LAYOUT.forEach((layout) => {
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
        series: seriesFromChartData(chartData, isAlarm),
      });
    });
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
      series: seriesFromChartData(chartData, isAlarm),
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

  init();
});
