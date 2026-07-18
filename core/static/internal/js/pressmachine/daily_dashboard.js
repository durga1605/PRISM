/**
 * Daily Dashboard — work_order_entry AJAX + Highcharts (single page)
 */
(function () {
  "use strict";

  const meta = document.getElementById("dd-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const dateInput = document.getElementById("dd-date");
  const errorEl = document.getElementById("dd-error");
  const charts = {};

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

  function emptyChart(containerId, message) {
    const el = document.getElementById(containerId);
    if (!el) return;
    el.innerHTML =
      '<div class="dd-empty-chart">' + (message || "No data") + "</div>";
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
    const machineEl = document.getElementById("dd-perf-machine");
    if (machineEl) machineEl.textContent = data.machine || "—";

    const series = [
      { name: "Run", y: Number(data.run_minutes) || 0, color: "#22c55e" },
      { name: "Idle", y: Number(data.idle_minutes) || 0, color: "#eab308" },
      { name: "Off Time", y: Number(data.off_minutes) || 0, color: "#1e3a8a" },
    ];
    const total = series.reduce(function (s, d) {
      return s + d.y;
    }, 0);
    if (total <= 0) {
      emptyChart("chart-machine-perf", "No machine time data");
      document.getElementById("dd-perf-legend").innerHTML = "";
      return;
    }

    charts.perf = Highcharts.chart(
      "chart-machine-perf",
      Highcharts.merge(HC, {
        chart: { type: "pie", height: 260 },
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

    const labels = data.labels || {};
    document.getElementById("dd-perf-legend").innerHTML = [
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
    categories = categories || [];
    values = values || [];

    if (!categories.length || !values.length) {
      emptyChart(containerId, options.emptyMsg || "No data for this date");
      return;
    }

    const yAxis = {
      min: 0,
      title: { text: options.yTitle || "COUNT" },
      labels: { style: { fontSize: "10px" } },
    };
    if (options.yFormatter) {
      yAxis.labels.formatter = options.yFormatter;
    }

    const xAxis = {
      categories: categories,
      title: { text: options.xTitle || "Machines" },
      labels: {
        style: { fontSize: "10px" },
        rotation: options.xRotation || 0,
      },
    };

    charts[key] = Highcharts.chart(
      containerId,
      Highcharts.merge(HC, {
        chart: {
          type: "column",
          height: options.height || 280,
        },
        xAxis: xAxis,
        yAxis: yAxis,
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
        tooltip: options.tooltip || { pointFormat: "<b>{point.y}</b>" },
      }),
    );
  }

  function renderProduction(data) {
    document.getElementById("dd-prod-total").textContent = Number(
      data.total || 0,
    ).toLocaleString();
    renderBar("chart-production", "production", data.categories, data.values, {
      seriesName: "Production",
      color: "#3b82f6",
      emptyMsg: "No production strokes",
    });
  }

  function renderStroke(data) {
    document.getElementById("dd-stroke-total").textContent = Number(
      data.total || 0,
    ).toLocaleString();
    renderBar("chart-stroke", "stroke", data.categories, data.values, {
      seriesName: "Stroke",
      color: "#3b82f6",
      emptyMsg: "No stroke data",
    });
  }

  function renderMachineDowntime(data) {
    document.getElementById("dd-mdt-total").textContent =
      data.total_label || "—";
    const labels = data.labels || [];
    renderBar(
      "chart-machine-dt",
      "machineDt",
      data.categories,
      data.values_minutes,
      {
        seriesName: "Downtime",
        color: "#3b82f6",
        xTitle: "Machines",
        yTitle: "Duration (Hrs:min)",
        emptyMsg: "No downtime data",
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
    const categories = data.categories || [];
    const rawSeries = data.series || [];
    if (!categories.length || !rawSeries.length) {
      emptyChart("chart-per-day-machine", "No machine time data");
      return;
    }
    const series = rawSeries.map(function (s) {
      return {
        name: s.name,
        color: s.color,
        data: s.data || [],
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
      Highcharts.merge(HC, {
        chart: { type: "column", height: 300 },
        xAxis: {
          categories: categories,
          title: { text: "Machines" },
          labels: { style: { fontSize: "9px" }, rotation: -25 },
        },
        yAxis: {
          min: 0,
          title: { text: "Total Duration (hrs:min)" },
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
            (this.points || []).forEach(function (p) {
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
    const categories = data.categories || [];
    const series = data.series || [];
    if (!categories.length || !series.length) {
      emptyChart("chart-dt-employee", "No employee downtime");
      return;
    }
    charts.emp = Highcharts.chart(
      "chart-dt-employee",
      Highcharts.merge(HC, {
        chart: { type: "column", height: 320 },
        xAxis: {
          categories: categories,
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
        series: series,
        tooltip: {
          shared: true,
          formatter: function () {
            let s = "<b>" + this.x + "</b>";
            (this.points || []).forEach(function (p) {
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
      data.categories,
      data.values_minutes,
      {
        seriesName: "Duration",
        color: "#3b82f6",
        xTitle: "Work Orders",
        yTitle: "Duration (Hrs:min)",
        height: 300,
        xRotation: -25,
        emptyMsg: "No downtime reasons",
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
        if (!res.ok) {
          return res.json().then(function (body) {
            throw new Error(
              (body && body.error) || "Failed to load (" + res.status + ")",
            );
          });
        }
        return res.json();
      })
      .then(apply)
      .catch(function (err) {
        showError(err.message || "Load failed");
      });
  }

  document.getElementById("dd-refresh").addEventListener("click", load);
  dateInput.addEventListener("change", load);
  load();
})();
