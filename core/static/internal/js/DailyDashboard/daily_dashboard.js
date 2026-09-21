/**
 * Daily Dashboard — AJAX + Highcharts
 */
(function () {
  "use strict";

  const meta = document.getElementById("dd-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const dateInput = document.getElementById("dd-date");
  const errorEl = document.getElementById("dd-error");
  const pageNumEl = document.getElementById("dd-page-num");

  let page = 1;
  let charts = {};

  const HC = {
    chart: { backgroundColor: "transparent", style: { fontFamily: "inherit" } },
    title: { text: null },
    credits: { enabled: false },
    exporting: {
      enabled: true,
      buttons: {
        contextButton: {
          menuItems: [
            "downloadPNG",
            "downloadJPEG",
            "downloadPDF",
            "downloadCSV",
          ],
        },
      },
    },
  };

  function minsToLabel(m) {
    const n = Math.max(0, Math.round(Number(m) || 0));
    const h = Math.floor(n / 60);
    const mm = n % 60;
    return h + "h " + mm + "m";
  }

  function showError(msg) {
    if (!msg) {
      errorEl.classList.add("d-none");
      errorEl.textContent = "";
      return;
    }
    errorEl.textContent = msg;
    errorEl.classList.remove("d-none");
  }

  function setDateLabels(displayDate) {
    document.querySelectorAll(".dd-date-label").forEach(function (el) {
      el.textContent = displayDate;
    });
  }

  function destroyChart(key) {
    if (charts[key]) {
      charts[key].destroy();
      charts[key] = null;
    }
  }

  function renderActivity(activity) {
    const map = {
      total_machines: activity.total_machines,
      missed_checkins: activity.missed_checkins,
      no_workorder: activity.no_workorder,
      run_time: activity.run_time,
      idle_time: activity.idle_time,
      downtime: activity.downtime,
    };
    Object.keys(map).forEach(function (key) {
      const card = document.querySelector('[data-kpi="' + key + '"] strong');
      if (card) card.textContent = map[key] == null ? "—" : map[key];
    });
  }

  function renderMachinePerf(data) {
    destroyChart("perf");
    const series = [
      { name: "Run", y: data.run_minutes || 0, color: "#22c55e" },
      { name: "Idle", y: data.idle_minutes || 0, color: "#eab308" },
      { name: "Off Time", y: data.off_minutes || 0, color: "#1e3a8a" },
    ];
    const total = series.reduce(function (s, d) {
      return s + d.y;
    }, 0);
    if (total <= 0) {
      series[2].y = 1;
    }

    charts.perf = Highcharts.chart(
      "chart-machine-perf",
      Object.assign({}, HC, {
        chart: { type: "pie", backgroundColor: "transparent", height: 260 },
        plotOptions: {
          pie: {
            innerSize: "62%",
            dataLabels: { enabled: false },
            borderWidth: 0,
          },
        },
        series: [{ name: "Time", data: series }],
        tooltip: {
          pointFormatter: function () {
            return "<b>" + minsToLabel(this.y) + "</b>";
          },
        },
      }),
    );

    const legend = document.getElementById("dd-perf-legend");
    const labels = data.labels || {};
    legend.innerHTML = [
      ["#22c55e", labels.run || "Run"],
      ["#eab308", labels.idle || "Idle"],
      ["#1e3a8a", labels.off || "Off Time"],
    ]
      .map(function (row) {
        return (
          '<span class="dd-legend-item"><span class="dd-legend-swatch" style="background:' +
          row[0] +
          '"></span>' +
          row[1] +
          "</span>"
        );
      })
      .join("");
  }

  function renderBar(containerId, key, categories, values, options) {
    destroyChart(key);
    options = options || {};
    charts[key] = Highcharts.chart(
      containerId,
      Object.assign({}, HC, {
        chart: {
          type: "column",
          backgroundColor: "transparent",
          height: options.height || 280,
        },
        xAxis: {
          categories: categories,
          title: { text: options.xTitle || "Machines" },
          labels: { style: { fontSize: "10px" } },
        },
        yAxis: {
          min: 0,
          title: { text: options.yTitle || "COUNT" },
          labels: options.yFormatter
            ? { formatter: options.yFormatter }
            : undefined,
        },
        legend: { enabled: false },
        plotOptions: {
          column: {
            color: options.color || "#3b82f6",
            borderRadius: 2,
            dataLabels: {
              enabled: true,
              style: {
                fontSize: "10px",
                fontWeight: "600",
                textOutline: "none",
              },
              formatter:
                options.labelFormatter ||
                function () {
                  return this.y;
                },
            },
          },
        },
        series: [{ name: options.seriesName || "Value", data: values }],
        tooltip: options.tooltip || {},
      }),
    );
  }

  function renderProduction(data) {
    document.getElementById("dd-prod-total").textContent = Number(
      data.total || 0,
    ).toLocaleString();
    renderBar(
      "chart-production",
      "production",
      data.categories || [],
      data.values || [],
      {
        seriesName: "Production",
        color: "#3b82f6",
      },
    );
  }

  function renderStroke(data) {
    document.getElementById("dd-stroke-total").textContent = Number(
      data.total || 0,
    ).toLocaleString();
    renderBar(
      "chart-stroke",
      "stroke",
      data.categories || [],
      data.values || [],
      {
        seriesName: "Stroke",
        color: "#3b82f6",
      },
    );
  }

  function renderMachineDowntime(data) {
    document.getElementById("dd-mdt-total").textContent =
      data.total_label || "—";
    const labels = data.labels || [];
    renderBar(
      "chart-machine-dt",
      "machineDt",
      data.categories || [],
      data.values_minutes || [],
      {
        seriesName: "Downtime",
        color: "#3b82f6",
        xTitle: "Machines",
        yTitle: "Duration (Hrs:min)",
        yFormatter: function () {
          return minsToLabel(this.value);
        },
        labelFormatter: function () {
          return labels[this.point.index] || minsToLabel(this.y);
        },
        tooltip: {
          pointFormatter: function () {
            return "<b>" + (labels[this.index] || minsToLabel(this.y)) + "</b>";
          },
        },
      },
    );
  }

  function renderPerDayMachine(data) {
    destroyChart("perDay");
    document.getElementById("dd-pdm-sub").textContent =
      data.subtitle || "All Machine";
    const series = (data.series || []).map(function (s) {
      return {
        name: s.name,
        color: s.color,
        data: s.data,
        dataLabels: {
          enabled: true,
          style: { fontSize: "9px", textOutline: "none", color: "#fff" },
          formatter: function () {
            if (!this.y) return "";
            const lbls = s.labels || [];
            return lbls[this.point.index] || minsToLabel(this.y);
          },
        },
      };
    });
    charts.perDay = Highcharts.chart(
      "chart-per-day-machine",
      Object.assign({}, HC, {
        chart: { type: "column", backgroundColor: "transparent", height: 300 },
        xAxis: {
          categories: data.categories || [],
          title: { text: "Date" },
          labels: { style: { fontSize: "9px" }, rotation: -25 },
        },
        yAxis: {
          min: 0,
          title: { text: "Total Duration (hrs:min)" },
          stackLabels: { enabled: false },
          labels: {
            formatter: function () {
              return minsToLabel(this.value);
            },
          },
        },
        legend: { align: "center", verticalAlign: "bottom" },
        plotOptions: { column: { stacking: "normal", borderWidth: 0 } },
        series: series,
        tooltip: {
          shared: true,
          formatter: function () {
            let s = "<b>" + this.x + "</b>";
            this.points.forEach(function (p) {
              if (p.y) s += "<br/>" + p.series.name + ": " + minsToLabel(p.y);
            });
            return s;
          },
        },
      }),
    );
  }

  function renderDtEmployee(data) {
    destroyChart("emp");
    document.getElementById("dd-emp-total").textContent =
      data.total_label || "—";
    charts.emp = Highcharts.chart(
      "chart-dt-employee",
      Object.assign({}, HC, {
        chart: { type: "column", backgroundColor: "transparent", height: 320 },
        xAxis: {
          categories: data.categories || [],
          labels: { style: { fontSize: "9px" }, rotation: -20 },
        },
        yAxis: {
          min: 0,
          title: { text: "Duration (hrs:min)" },
          labels: {
            formatter: function () {
              return minsToLabel(this.value);
            },
          },
        },
        legend: {
          align: "center",
          verticalAlign: "bottom",
          itemStyle: { fontSize: "10px" },
        },
        plotOptions: { column: { stacking: "normal", borderWidth: 0 } },
        series: data.series || [],
        tooltip: {
          shared: true,
          formatter: function () {
            let s = "<b>" + this.x + "</b>";
            this.points.forEach(function (p) {
              if (p.y) s += "<br/>" + p.series.name + ": " + minsToLabel(p.y);
            });
            return s;
          },
        },
      }),
    );
  }

  function renderDtReason(data) {
    document.getElementById("dd-reason-total").textContent =
      data.total_label || "—";
    const labels = data.labels || [];
    renderBar(
      "chart-dt-reason",
      "reason",
      data.categories || [],
      data.values_minutes || [],
      {
        seriesName: "Duration",
        color: "#3b82f6",
        xTitle: "Work Orders",
        yTitle: "Duration (Hrs:min)",
        height: 300,
        yFormatter: function () {
          return minsToLabel(this.value);
        },
        labelFormatter: function () {
          return labels[this.point.index] || minsToLabel(this.y);
        },
        tooltip: {
          pointFormatter: function () {
            return "<b>" + (labels[this.index] || minsToLabel(this.y)) + "</b>";
          },
        },
      },
    );
  }

  function showScreen(n) {
    page = n;
    document.querySelectorAll(".dd-screen").forEach(function (el) {
      const on = Number(el.getAttribute("data-screen")) === page;
      el.classList.toggle("d-none", !on);
    });
    pageNumEl.textContent = String(page);
    // reflow charts when becoming visible
    setTimeout(function () {
      Object.keys(charts).forEach(function (k) {
        if (charts[k]) charts[k].reflow();
      });
    }, 50);
  }

  function apply(data) {
    setDateLabels(data.date || meta.dataset.displayDate);
    renderActivity(data.activity || {});
    renderMachinePerf(data.machine_performance || {});
    renderProduction(data.production || {});
    renderStroke(data.stroke || {});
    renderMachineDowntime(data.machine_downtime || {});
    renderPerDayMachine(data.per_day_machine || {});
    renderDtEmployee(data.downtime_employee || {});
    renderDtReason(data.downtime_reason || {});
  }

  function load() {
    const date = dateInput.value || meta.dataset.defaultDate;
    showError("");
    fetch(API + "?date=" + encodeURIComponent(date), {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (res) {
        if (!res.ok)
          throw new Error("Failed to load dashboard (" + res.status + ")");
        return res.json();
      })
      .then(apply)
      .catch(function (err) {
        showError(err.message || "Load failed");
      });
  }

  document.getElementById("dd-refresh").addEventListener("click", load);
  dateInput.addEventListener("change", load);
  document.getElementById("dd-prev").addEventListener("click", function () {
    showScreen(page <= 1 ? 2 : page - 1);
  });
  document.getElementById("dd-next").addEventListener("click", function () {
    showScreen(page >= 2 ? 1 : page + 1);
  });

  showScreen(1);
  load();
})();
