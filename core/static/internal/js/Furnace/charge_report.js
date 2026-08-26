document.addEventListener("DOMContentLoaded", function () {
  const meta = document.getElementById("charge-report-meta");
  if (!meta) return;

  let charts = [];
  try {
    charts = window.__CHARGE_REPORT_INITIAL_CHARTS || [];
  } catch (_) {
    charts = [];
  }

  if (!charts.length || typeof Highcharts === "undefined") return;

  const IST_OFFSET_MIN = -330;
  const startMs = meta.dataset.start
    ? new Date(meta.dataset.start).getTime()
    : undefined;
  const endMs = meta.dataset.end
    ? new Date(meta.dataset.end).getTime()
    : undefined;

  function getChartTheme() {
    const isDark = !document
      .querySelector(".charge-report-page")
      ?.classList.contains("theme-light");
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

  function baseOptions(height, xMin, xMax) {
    const theme = getChartTheme();
    const xAxis = {
      type: "datetime",
      labels: { style: { color: theme.text, fontSize: "10px" } },
      gridLineColor: theme.grid,
      lineColor: theme.grid,
    };
    if (xMin != null) xAxis.min = xMin;
    if (xMax != null) xAxis.max = xMax;
    return {
      chart: {
        type: "line",
        backgroundColor: theme.bg,
        height: height,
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
      xAxis: xAxis,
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

  function seriesFromChartData(chartData, isAlarm) {
    return (chartData.series || []).map(function (s) {
      return {
        name: s.name,
        data: (s.data || []).map(function (pt) {
          return [pt.x ?? pt[0], pt.y ?? pt[1]];
        }),
        color: s.color,
        dashStyle: s.dashStyle || "Solid",
        marker: { enabled: false, radius: 2 },
        step: isAlarm ? "left" : undefined,
        lineWidth: isAlarm ? 2 : 1.5,
      };
    });
  }

  function windowBounds() {
    if (Number.isFinite(startMs) && Number.isFinite(endMs) && endMs > startMs) {
      return { startMs: startMs, endMs: endMs };
    }
    return { startMs: undefined, endMs: undefined };
  }

  charts.forEach(function (chartData) {
    const container = document.getElementById("chart-" + chartData.key);
    if (!container) return;

    const isAlarm = chartData.key === "alarms";
    const { startMs, endMs } = windowBounds();
    const opts = baseOptions(210, startMs, endMs);

    Highcharts.chart(container, {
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
});
