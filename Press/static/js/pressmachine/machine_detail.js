/**
 * Press Machine Detail — drill-down page
 */
(function () {
  "use strict";

  const meta = document.getElementById("pm-detail-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const FILTERS_URL = meta.dataset.filtersUrl;
  const els = {
    form: document.getElementById("pm-d-filters"),
    date: document.getElementById("pm-d-date"),
    shift: document.getElementById("pm-d-shift"),
    auto: document.getElementById("pm-d-auto"),
    error: document.getElementById("pm-d-error"),
  };

  let timer = null;
  let chartTime = null;
  let chartStroke = null;
  let chartReasons = null;
  let loading = false;

  function qs() {
    const p = new URLSearchParams();
    p.set("date", els.date.value || "");
    p.set("shift", els.shift.value || "ALL");
    return p.toString();
  }

  function badge(status) {
    const key = String(status || "").toLowerCase();
    const map = {
      running: "pm-badge--running",
      idle: "pm-badge--idle",
      setup: "pm-badge--setup",
      down: "pm-badge--down",
    };
    return (
      '<span class="pm-badge ' +
      (map[key] || "") +
      '">' +
      (status || "—") +
      "</span>"
    );
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function showError(msg) {
    if (!msg) {
      els.error.classList.add("d-none");
      return;
    }
    els.error.textContent = msg;
    els.error.classList.remove("d-none");
  }

  function renderInfo(info, rejected) {
    document.getElementById("d-machine").textContent = info.machine_id || "—";
    document.getElementById("d-process").textContent = info.process || "—";
    document.getElementById("d-type").textContent = info.work_type || "—";
    document.getElementById("d-status").innerHTML = badge(info.status);
    document.getElementById("d-operator").textContent = info.operator || "—";
    document.getElementById("d-wo").textContent = info.work_order || "—";
    document.getElementById("d-reject").textContent =
      rejected == null ? 0 : rejected;
    document.getElementById("pm-d-id").textContent =
      info.machine_id || meta.dataset.machineId;
  }

  function renderTime(data) {
    if (chartTime) {
      chartTime.destroy();
      chartTime = null;
    }
    chartTime = Highcharts.chart("d-chart-time", {
      chart: { type: "pie", backgroundColor: "transparent", height: 220 },
      title: { text: null },
      credits: { enabled: false },
      plotOptions: {
        pie: {
          innerSize: "60%",
          dataLabels: { enabled: true, format: "{point.name}: {point.y}" },
          showInLegend: true,
        },
      },
      series: [{ name: "Minutes", data: data || [] }],
    });
  }

  function renderStroke(st) {
    chartStroke = Highcharts.chart("d-chart-stroke", {
      chart: {
        type: "areaspline",
        backgroundColor: "transparent",
        height: 220,
      },
      title: { text: null },
      credits: { enabled: false },
      xAxis: { categories: (st && st.categories) || [] },
      yAxis: { title: { text: null }, min: 0 },
      plotOptions: {
        series: { dataLabels: { enabled: true } },
      },
      series: [
        {
          name: "Strokes",
          data: (st && st.data) || [],
          color: "#0b6bcb",
          fillOpacity: 0.2,
        },
      ],
    });
  }

  function renderReasons(rr) {
    chartReasons = Highcharts.chart("d-chart-reasons", {
      chart: { type: "bar", backgroundColor: "transparent", height: 220 },
      title: { text: null },
      credits: { enabled: false },
      xAxis: { categories: (rr && rr.categories) || [] },
      yAxis: { title: { text: "Min" }, min: 0 },
      legend: { enabled: false },
      plotOptions: {
        series: { dataLabels: { enabled: true } },
      },
      series: [
        { name: "Minutes", data: (rr && rr.data) || [], color: "#dc2626" },
      ],
    });
  }

  function renderHist(rows) {
    const body = document.getElementById("d-hist-body");
    if (!rows || !rows.length) {
      body.innerHTML =
        '<tr><td colspan="5" class="text-center text-muted">No downtime history</td></tr>';
      return;
    }
    body.innerHTML = rows
      .map(function (r) {
        return (
          "<tr>" +
          "<td>" +
          esc(r.date) +
          "</td>" +
          "<td>" +
          esc(r.code) +
          "</td>" +
          "<td>" +
          esc(r.code_group) +
          "</td>" +
          "<td>" +
          esc(r.short_text) +
          "</td>" +
          "<td>" +
          (r.minutes || 0) +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function renderAct(rows) {
    const body = document.getElementById("d-act-body");
    if (!rows || !rows.length) {
      body.innerHTML =
        '<tr><td colspan="7" class="text-center text-muted">No activities</td></tr>';
      return;
    }
    body.innerHTML = rows
      .map(function (r) {
        return (
          "<tr>" +
          "<td>" +
          esc(r.work_order) +
          "</td>" +
          "<td>" +
          esc(r.operator) +
          "</td>" +
          "<td>" +
          esc(r.process) +
          "</td>" +
          "<td>" +
          esc(r.start) +
          "</td>" +
          "<td>" +
          esc(r.end) +
          "</td>" +
          "<td>" +
          (r.strokes || 0) +
          "</td>" +
          "<td>" +
          (r.rejects || 0) +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function fillShiftSelect(shiftOptions) {
    if (!shiftOptions || !shiftOptions.length) return;
    const cur = els.shift.value;
    els.shift.innerHTML = "";
    shiftOptions.forEach(function (s) {
      const o = document.createElement("option");
      o.value = s.name;
      o.textContent = s.label || s.name;
      if (s.name === cur) o.selected = true;
      els.shift.appendChild(o);
    });
    if (!els.shift.value) els.shift.value = "ALL";
  }

  async function loadFilters() {
    try {
      const p = new URLSearchParams();
      p.set("date", els.date.value || "");
      p.set("shift", els.shift.value || "ALL");
      const res = await fetch(FILTERS_URL + "?" + p.toString(), {
        credentials: "same-origin",
      });
      const data = await res.json();
      if (!data.ok) return;
      fillShiftSelect(data.shift_options);
    } catch (e) {
      /* ignore */
    }
  }

  async function load() {
    if (loading) return;
    loading = true;
    showError("");
    try {
      const res = await fetch(API + "?" + qs(), { credentials: "same-origin" });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || "Load failed");
      renderInfo(data.machine_info || {}, data.rejected_count);
      renderTime(data.time_distribution || []);
      renderStroke(data.stroke_trend || {});
      renderReasons(data.downtime_reasons || {});
      renderHist(data.unplanned_history || []);
      renderAct(data.recent_activities || []);
    } catch (err) {
      showError(err.message || "Failed to load");
    } finally {
      loading = false;
    }
  }

  function schedule() {
    if (timer) clearInterval(timer);
    if (els.auto.checked) timer = setInterval(load, 30000);
  }

  els.form.addEventListener("submit", function (e) {
    e.preventDefault();
    load();
  });
  els.auto.addEventListener("change", schedule);

  loadFilters().then(load);
  schedule();
})();
