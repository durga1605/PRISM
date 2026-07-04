document.addEventListener("DOMContentLoaded", function () {
  const REFRESH_MS = 10000;
  const IST_OFFSET_MIN = -330;

  const meta = document.getElementById("furnace-trend-meta");
  const API_URL = meta?.dataset.apiUrl || "/furnace/trend-dashboard/data/";
  const DEFAULT_PLANT = meta?.dataset.plantCode || "";
  const DEFAULT_MACHINE = meta?.dataset.defaultMachine || "SQF1";
  const DEFAULT_DATE = meta?.dataset.defaultDate || "";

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
    // { key: "oil_level", fallbackTitle: "Oil Level", unit: "%" },
    // { key: "gas_pressure", fallbackTitle: "Gas Pressure", unit: "mbar" },
    // { key: "intake_air", fallbackTitle: "Intake Air Temp", unit: "°C" },
    // { key: "stack_temp", fallbackTitle: "Stack Temp", unit: "°C" },
    // { key: "diff_pressure", fallbackTitle: "Differential Pressure", unit: "Pa" },
    { key: "alarms", fallbackTitle: "Alarm Status", unit: "" },
    // { key: "power", fallbackTitle: "Power Consumption", unit: "kW" },
  ];

  function init() {
    if (DEFAULT_DATE) {
      const dateEl = document.getElementById("date");
      if (dateEl && !dateEl.value) dateEl.value = DEFAULT_DATE;
    }

    $form?.addEventListener("submit", (e) => {
      e.preventDefault();
      fetchData({ showLoading: true });
    });

    ["plant", "machine", "date", "shift"].forEach((id) => {
      document.getElementById(id)?.addEventListener("change", () => {
        fetchData({ showLoading: true });
      });
    });

    $autoRefresh?.addEventListener("change", setupAutoRefresh);
    startClock();
    ensureChartShells();
    fetchData({ showLoading: true });
  }

  function setupAutoRefresh() {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
    if (!$autoRefresh?.checked || !initialLoadDone) {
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
    const params = new URLSearchParams();
    if (plant) params.set("plant_code", plant);
    params.set("machine", machine);
    if (date) {
      params.set("date", date);
      params.set("shift", shift);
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
    const { showLoading = false, background = false } = options;
    const seq = ++dataSeq;

    if (activeController) {
      activeController.abort();
    }
    activeController = new AbortController();

    if (showLoading) setLoading(true);

    try {
      const response = await fetch(`${API_URL}?${queryParams()}`, {
        credentials: "same-origin",
        signal: activeController.signal,
      });
      const data = await response.json();

      if (seq !== dataSeq) return;

      if (!response.ok || data.error) {
        if (!background) showError(data.error || "Unable to load trend data");
        return;
      }

      clearError();
      renderDashboard(data, seq);

      if (!initialLoadDone) {
        initialLoadDone = true;
        setupAutoRefresh();
      }
    } catch (err) {
      if (err.name === "AbortError") return;
      if (seq !== dataSeq) return;
      if (!background) showError(err.message || "Network error");
    } finally {
      if (showLoading) setLoading(false);
    }
  }

  function ensureChartShells() {
    if (!$charts) return;
    $charts.innerHTML = CHART_LAYOUT.map(
      (cfg) => `
        <div class="chart-card" id="card-${cfg.key}">
          <div class="chart-card-title">${cfg.fallbackTitle}${cfg.unit ? ` (${cfg.unit})` : ""}</div>
          <div class="chart-card-body" id="chart-${cfg.key}"></div>
        </div>
      `,
    ).join("");
  }

  function chartMapFromPayload(charts) {
    const map = {};
    (charts || []).forEach((chart) => {
      map[chart.key] = chart;
    });
    return map;
  }

  function baseOptions(title) {
    return {
      chart: {
        type: "line",
        backgroundColor: CHART_THEME.bg,
        height: 210,
        spacing: [8, 8, 8, 8],
      },
      title: { text: null },
      credits: { enabled: false },
      time: { timezoneOffset: IST_OFFSET_MIN },
      legend: {
        enabled: true,
        itemStyle: { color: CHART_THEME.text, fontSize: "10px" },
      },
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
      tooltip: {
        shared: true,
        backgroundColor: "#1a1f26",
        style: { color: "#e2e8f0", fontSize: "11px" },
      },
    };
  }

  function renderDashboard(data, seq) {
    if (seq !== dataSeq) return;

    if ($windowLabel && data.window) {
      $windowLabel.textContent = `${data.window.start} → ${data.window.end}`;
    }

    const chartMap = chartMapFromPayload(data.charts);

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

      const isAlarm = layout.key === "alarms";
      const series = chartData.series.map((s) => ({
        name: s.name,
        data: (s.data || []).map((pt) => [pt.x ?? pt[0], pt.y ?? pt[1]]),
        color: s.color,
        dashStyle: s.dashStyle || "Solid",
        marker: { enabled: false, radius: 2 },
        step: isAlarm ? "left" : undefined,
        lineWidth: isAlarm ? 2 : 1.5,
      }));

      chartInstances[layout.key] = Highcharts.chart(container, {
        ...baseOptions(),
        yAxis: {
          ...baseOptions().yAxis,
          min: isAlarm ? 0 : undefined,
          max: isAlarm ? 1 : undefined,
          tickInterval: isAlarm ? 1 : undefined,
        },
        series,
      });
    });
  }

  init();
});
