/**
 * Report Dashboard — date-range charts from work_order_entry
 */
(function () {
  "use strict";

  const meta = document.getElementById("rd-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const fromInput = document.getElementById("rd-from");
  const toInput = document.getElementById("rd-to");
  const errorEl = document.getElementById("rd-error");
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

  function setRangeLabels(label) {
    document.querySelectorAll(".rd-range").forEach(function (el) {
      el.textContent = label;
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
      '<div class="rd-empty-chart">' + (message || "No data") + "</div>";
  }

  function renderBar(containerId, key, categories, values, options) {
    destroyChart(key);
    options = options || {};
    categories = categories || [];
    values = values || [];
    if (!categories.length || !values.length) {
      emptyChart(containerId, options.emptyMsg || "No data for this range");
      return;
    }

    const yAxis = {
      min: 0,
      title: { text: options.yTitle || "Total Quantity" },
      labels: { style: { fontSize: "10px" } },
    };
    if (options.yFormatter) {
      yAxis.labels.formatter = options.yFormatter;
    }

    charts[key] = Highcharts.chart(
      containerId,
      Highcharts.merge(HC, {
        chart: { type: "column", height: options.height || 320 },
        xAxis: {
          categories: categories,
          title: { text: options.xTitle || "Dates" },
          labels: { style: { fontSize: "10px" }, rotation: -25 },
        },
        yAxis: yAxis,
        legend: { enabled: false },
        plotOptions: {
          column: {
            color: options.color || "#0ea5e9",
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
    document.getElementById("rd-prod-total").textContent = Number(
      data.total || 0,
    ).toLocaleString();
    renderBar(
      "chart-rd-production",
      "production",
      data.categories,
      data.values,
      {
        seriesName: "Production Count",
        yTitle: "PRODUCTION COUNT",
        emptyMsg: "No work_order_count data",
      },
    );
  }

  function renderStrokes(data) {
    const totalEl = document.getElementById("rd-stroke-total");
    if (totalEl) {
      totalEl.textContent = Number(data.total || 0).toLocaleString();
    }
    renderBar("chart-rd-strokes", "strokes", data.categories, data.values, {
      seriesName: "Stroke Count",
      yTitle: "STROKE COUNT",
      emptyMsg: "No stroke_count data",
    });
  }

  function renderDowntime(data) {
    document.getElementById("rd-dt-total").textContent =
      data.total_label || "—";
    const labels = data.labels || [];
    renderBar(
      "chart-rd-downtime",
      "downtime",
      data.categories,
      data.values_minutes,
      {
        seriesName: "Downtime",
        yTitle: "Duration (hrs:min)",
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

  function renderEmployee(data) {
    document.getElementById("rd-emp-total").textContent =
      data.total_label || "—";
    const labels = data.labels || [];
    renderBar(
      "chart-rd-employee",
      "employee",
      data.categories,
      data.values_minutes,
      {
        seriesName: "Duration",
        xTitle: "Operator ID",
        yTitle: "Duration (Hours:Min)",
        height: 360,
        emptyMsg: "No employee downtime",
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

  function renderReason(data) {
    destroyChart("reason");
    document.getElementById("rd-reason-total").textContent =
      data.total_label || "—";
    const categories = data.categories || [];
    const rawSeries = data.series || [];
    if (!categories.length || !rawSeries.length) {
      emptyChart("chart-rd-reason", "No downtime reason data");
      return;
    }
    const series = rawSeries.map(function (s) {
      return {
        name: s.name,
        color: s.color,
        data: s.data || [],
        dataLabels: {
          enabled: true,
          style: { fontSize: "8px", textOutline: "none", color: "#fff" },
          formatter: function () {
            if (!this.y) return "";
            const lbls = s.labels || [];
            return lbls[this.point.index] || minsToLabel(this.y);
          },
        },
      };
    });
    charts.reason = Highcharts.chart(
      "chart-rd-reason",
      Highcharts.merge(HC, {
        chart: { type: "column", height: 420 },
        xAxis: {
          categories: categories,
          title: { text: "Dates" },
          labels: { style: { fontSize: "10px" }, rotation: -25 },
        },
        yAxis: {
          min: 0,
          title: { text: "Duration (Hours:Min)" },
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

  function apply(data) {
    setRangeLabels(data.range_label || "");
    renderProduction(data.production || {});
    renderStrokes(data.strokes_per_day || {});
    renderDowntime(data.downtime_comparison || {});
    renderEmployee(data.downtime_employee || {});
    renderReason(data.downtime_reason || {});
  }

  function load() {
    const from = fromInput.value || meta.dataset.defaultFrom;
    const to = toInput.value || meta.dataset.defaultTo;
    showError("");
    const qs =
      "?from=" + encodeURIComponent(from) + "&to=" + encodeURIComponent(to);
    fetch(API + qs, {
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

  document.getElementById("rd-refresh").addEventListener("click", load);
  fromInput.addEventListener("change", load);
  toInput.addEventListener("change", load);
  load();
})();
