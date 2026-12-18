/**
 * Press Machine Dashboard — AJAX + Highcharts
 */
(function () {
  "use strict";

  const meta = document.getElementById("pm-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const FILTERS_URL = meta.dataset.filtersUrl;
  const EXPORT_URL = meta.dataset.exportUrl;
  const DETAIL_BASE = meta.dataset.detailBase.replace(/\/?$/, "/");

  const els = {
    form: document.getElementById("pm-filters"),
    date: document.getElementById("pm-date"),
    shift: document.getElementById("pm-shift"),
    machine: document.getElementById("pm-machine"),
    process: document.getElementById("pm-process"),
    wo: document.getElementById("pm-wo"),
    search: document.getElementById("pm-search"),
    auto: document.getElementById("pm-auto"),
    reset: document.getElementById("pm-reset"),
    clock: document.getElementById("pm-clock"),
    status: document.getElementById("pm-status"),
    themeToggle: document.getElementById("pm-theme-toggle"),
    error: document.getElementById("pm-error"),
    summaryBody: document.getElementById("pm-summary-body"),
    recentBody: document.getElementById("pm-recent-body"),
    rankBody: document.getElementById("pm-rank-body"),
  };

  let timer = null;
  let chartStatus = null;
  let chartTrend = null;
  let chartReasons = null;
  let chartDtMachine = null;
  let chartTime = null;
  let chartDtTrend = null;
  let loading = false;

  const HC_BASE = {
    chart: { backgroundColor: "transparent", style: { fontFamily: "inherit" } },
    title: { text: null },
    credits: { enabled: false },
    legend: { itemStyle: { fontSize: "11px", fontWeight: "500" } },
    tooltip: { shared: true },
  };

  function qs() {
    const p = new URLSearchParams();
    p.set("date", els.date.value || "");
    p.set("shift", els.shift.value || "ALL");
    if (els.machine.value) p.set("machine", els.machine.value);
    if (els.process.value) p.set("process", els.process.value);
    if (els.wo.value) p.set("work_order", els.wo.value);
    if (els.search.value.trim()) p.set("search", els.search.value.trim());
    return p.toString();
  }

  function setConn(state, text) {
    els.status.className = "pm-conn pm-conn--" + state;
    els.status.textContent = text;
  }

  function showError(msg) {
    if (!msg) {
      els.error.classList.add("d-none");
      els.error.textContent = "";
      return;
    }
    els.error.textContent = msg;
    els.error.classList.remove("d-none");
  }

  function badge(status) {
    const key = String(status || "")
      .toLowerCase()
      .replace(/\s+/g, "");
    const map = {
      running: "pm-badge--running",
      idle: "pm-badge--idle",
      setup: "pm-badge--setup",
      down: "pm-badge--down",
      completed: "pm-badge--done",
      inprogress: "pm-badge--progress",
    };
    const cls = map[key] || "pm-badge--done";
    return '<span class="pm-badge ' + cls + '">' + (status || "—") + "</span>";
  }

  function fillSelect(sel, items, placeholder) {
    const cur = sel.value;
    sel.innerHTML = '<option value="">' + placeholder + "</option>";
    (items || []).forEach(function (v) {
      const o = document.createElement("option");
      o.value = v;
      o.textContent = v;
      if (v === cur) o.selected = true;
      sel.appendChild(o);
    });
  }

  function animateKpi(el, value) {
    el.classList.remove("skeleton");
    const valEl = el.querySelector(".pm-kpi-val");
    if (!valEl) return;
    valEl.textContent = value == null ? "—" : value;
    el.style.animation = "none";
    void el.offsetWidth;
    el.style.animation = "pm-kpi-in 0.35s ease both";
  }

  function renderKpis(kpis) {
    const map = {
      active_machines: kpis.active_machines,
      running_machines: kpis.running_machines,
      idle_machines: kpis.idle_machines,
      setup_machines: kpis.setup_machines,
      total_stroke_count: Number(kpis.total_stroke_count || 0).toLocaleString(),
      production_time: kpis.production_time,
      total_downtime: kpis.total_downtime,
      total_idle_time: kpis.total_idle_time,
      total_unplanned_downtime: kpis.total_unplanned_downtime,
      total_rejected_count: kpis.total_rejected_count,
    };
    Object.keys(map).forEach(function (key) {
      const el = document.querySelector('[data-kpi="' + key + '"]');
      if (el) animateKpi(el, map[key]);
    });
  }

  function renderStatus(data) {
    const has = (data || []).some(function (d) {
      return d.y > 0;
    });
    document
      .querySelector('[data-empty="status"]')
      .classList.toggle("d-none", has);
    if (!has) {
      if (chartStatus) chartStatus.destroy();
      chartStatus = null;
      return;
    }
    chartStatus = Highcharts.chart(
      "chart-status",
      Object.assign({}, HC_BASE, {
        chart: { type: "pie", backgroundColor: "transparent", height: 200 },
        plotOptions: {
          pie: {
            innerSize: "62%",
            dataLabels: { enabled: true, format: "{point.name}: {point.y}" },
            showInLegend: true,
          },
        },
        series: [{ name: "Machines", data: data }],
      }),
    );
  }

  function renderTrend(pt) {
    const cats = (pt && pt.stroke_categories) || [];
    const data = (pt && pt.strokes) || [];
    const has = data.some(function (v) {
      return v > 0;
    });
    document
      .querySelector('[data-empty="trend"]')
      .classList.toggle("d-none", has || cats.length > 0);
    chartTrend = Highcharts.chart(
      "chart-trend",
      Object.assign({}, HC_BASE, {
        chart: {
          type: "areaspline",
          backgroundColor: "transparent",
          height: 200,
        },
        xAxis: { categories: cats, labels: { style: { fontSize: "10px" } } },
        yAxis: { title: { text: null }, min: 0 },
        plotOptions: {
          series: { dataLabels: { enabled: true } },
        },
        series: [
          {
            name: "Strokes",
            data: data,
            color: "#0b6bcb",
            fillColor: {
              linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
              stops: [
                [0, "rgba(11,107,203,0.28)"],
                [1, "rgba(11,107,203,0.02)"],
              ],
            },
          },
        ],
      }),
    );
  }

  function renderTimeDist(data) {
    const has = (data || []).some(function (d) {
      return d.y > 0;
    });
    document
      .querySelector('[data-empty="time"]')
      .classList.toggle("d-none", has);
    if (chartTime) {
      chartTime.destroy();
      chartTime = null;
    }
    if (!has) return;
    chartTime = Highcharts.chart(
      "chart-time",
      Object.assign({}, HC_BASE, {
        chart: { type: "pie", backgroundColor: "transparent", height: 200 },
        plotOptions: {
          pie: {
            innerSize: "62%",
            dataLabels: { enabled: true, format: "{point.name}: {point.y}" },
            showInLegend: true,
          },
        },
        series: [{ name: "Minutes", data: data || [] }],
      }),
    );
  }

  function renderReasons(rr) {
    chartReasons = Highcharts.chart(
      "chart-reasons",
      Object.assign({}, HC_BASE, {
        chart: { type: "bar", backgroundColor: "transparent", height: 200 },
        xAxis: {
          categories: rr.categories || [],
          labels: { style: { fontSize: "10px" } },
        },
        yAxis: { title: { text: "Minutes" }, min: 0 },
        legend: { enabled: false },
        plotOptions: {
          series: { dataLabels: { enabled: true } },
        },
        series: [
          {
            name: "Minutes",
            data: rr.data || [],
            color: "#dc2626",
          },
        ],
      }),
    );
  }

  function renderDtMachine(dm) {
    chartDtMachine = Highcharts.chart(
      "chart-dt-machine",
      Object.assign({}, HC_BASE, {
        chart: { type: "column", backgroundColor: "transparent", height: 200 },
        xAxis: {
          categories: dm.categories || [],
          labels: { style: { fontSize: "10px" } },
        },
        yAxis: { title: { text: "Minutes" }, min: 0 },
        legend: { enabled: false },
        plotOptions: {
          series: { dataLabels: { enabled: true } },
        },
        series: [
          {
            name: "Minutes",
            data: dm.data || [],
            color: "#0b6bcb",
          },
        ],
      }),
    );
  }

  function renderDtTrend(rows) {
    if (chartDtTrend) {
      chartDtTrend.destroy();
      chartDtTrend = null;
    }
    const cats = (rows || []).map(function (r) {
      return r.date;
    });
    const vals = (rows || []).map(function (r) {
      return r.minutes;
    });
    chartDtTrend = Highcharts.chart(
      "chart-dt-trend",
      Object.assign({}, HC_BASE, {
        chart: {
          type: "areaspline",
          backgroundColor: "transparent",
          height: 200,
        },
        xAxis: { categories: cats, labels: { style: { fontSize: "10px" } } },
        yAxis: { title: { text: "Minutes" }, min: 0 },
        legend: { enabled: false },
        plotOptions: {
          series: { dataLabels: { enabled: true } },
        },
        series: [
          {
            name: "Minutes",
            data: vals,
            color: "#dc2626",
            fillColor: {
              linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
              stops: [
                [0, "rgba(220,38,38,0.28)"],
                [1, "rgba(220,38,38,0.02)"],
              ],
            },
          },
        ],
      }),
    );
  }

  function renderSummary(rows) {
    if (!rows || !rows.length) {
      els.summaryBody.innerHTML =
        '<tr><td colspan="11" class="text-center text-muted">No machine data for filters</td></tr>';
      return;
    }
    els.summaryBody.innerHTML = rows
      .map(function (r) {
        return (
           '<tr data-machine="' +
           esc(r.machine_id) +
           '">' +
           "<td><strong>" +
           esc(r.machine_name || r.machine_id) +
           "</strong></td>" +
          "<td>" +
          esc(r.process) +
          "</td>" +
          "<td>" +
          esc(r.operator) +
          "</td>" +
          "<td>" +
          esc(r.work_order) +
          "</td>" +
          "<td>" +
          badge(r.status) +
          "</td>" +
          "<td>" +
          r.stroke_count +
          "</td>" +
          "<td>" +
          esc(r.running_time) +
          "</td>" +
          "<td>" +
          esc(r.idle_time) +
          "</td>" +
          "<td>" +
          esc(r.downtime) +
          "</td>" +
          "<td>" +
          esc(r.unplanned_downtime) +
          "</td>" +
          "<td>" +
          r.rejected_count +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function renderRecent(rows) {
    if (!rows || !rows.length) {
      els.recentBody.innerHTML =
        '<tr><td colspan="8" class="text-center text-muted">No work orders</td></tr>';
      return;
    }
    els.recentBody.innerHTML = rows
      .map(function (r) {
        return (
          "<tr>" +
          "<td>" +
           esc(r.machine_name || r.machine_id) +
           "</td>" +
           "<td>" +
           esc(r.operator) +
          "</td>" +
          "<td>" +
          esc(r.work_order) +
          "</td>" +
          "<td>" +
          esc(r.start_time) +
          "</td>" +
          "<td>" +
          esc(r.end_time) +
          "</td>" +
          "<td>" +
          esc(r.duration) +
          "</td>" +
          "<td>" +
          r.stroke_count +
          "</td>" +
          "<td>" +
          badge(r.status) +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function renderRank(rows) {
    if (!rows || !rows.length) {
      els.rankBody.innerHTML =
        '<tr><td colspan="6" class="text-center text-muted">No ranking data</td></tr>';
      return;
    }
    els.rankBody.innerHTML = rows
      .map(function (r, i) {
        return (
          '<tr data-machine="' +
          esc(r.machine_id) +
          '">' +
          "<td>" +
          (i + 1) +
          "</td>" +
          "<td><strong>" +
          esc(r.machine_name || r.machine_id) +
          "</strong></td>" +
          "<td>" +
          r.stroke_count +
          "</td>" +
          "<td>" +
          esc(r.running_time) +
          "</td>" +
          "<td>" +
          esc(r.downtime) +
          "</td>" +
          "<td><strong>" +
          r.efficiency +
          "%</strong></td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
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
    // Restore default "ALL" selection if current value not in new options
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
      fillSelect(els.machine, data.machines, "All");
      fillSelect(els.process, data.processes, "All");
      fillSelect(els.wo, data.work_orders, "All");
    } catch (e) {
      /* ignore */
    }
  }

  async function loadDashboard() {
    if (loading) return;
    loading = true;
    setConn("load", "● Updating…");
    showError("");
    try {
      const res = await fetch(API + "?" + qs(), { credentials: "same-origin" });
      const data = await res.json();
      if (!data.ok) throw new Error(data.error || "Load failed");
      renderKpis(data.kpis || {});
      renderSummary(data.machine_summary || []);
      renderRecent(data.recent_work_orders || []);
      renderRank(data.top_machines || []);
      renderStatus(data.machine_status || []);
      renderTrend(data.production_trend || {});
      renderTimeDist(data.time_distribution || []);
      renderReasons(data.downtime_reasons || {});
      renderDtMachine(data.downtime_by_machine || {});
      renderDtTrend(data.downtime_trend || []);
      els.clock.textContent = "Updated " + (data.generated_at || "");
      setConn("ok", "● Live");
    } catch (err) {
      showError(err.message || "Failed to load dashboard");
      setConn("err", "● Error");
    } finally {
      loading = false;
    }
  }

  function schedule() {
    if (timer) clearInterval(timer);
    if (els.auto.checked) {
      timer = setInterval(loadDashboard, 30000);
    }
  }

  function setTheme(theme) {
    const dark = theme === "dark";
    document.body.classList.toggle("pm-theme-dark", dark);
    if (els.themeToggle) {
      els.themeToggle.textContent = dark ? "Light" : "Dark";
      els.themeToggle.title = dark
        ? "Switch to light theme"
        : "Switch to dark theme";
    }
    try {
      localStorage.setItem("pmTheme", theme);
    } catch (e) {
      /* ignore */
    }
  }

  function initTheme() {
    let theme = "light";
    try {
      theme = localStorage.getItem("pmTheme") || theme;
    } catch (e) {
      theme = "light";
    }
    if (theme !== "dark" && theme !== "light") {
      theme =
        window.matchMedia &&
        window.matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light";
    }
    setTheme(theme);
  }

  if (els.themeToggle) {
    els.themeToggle.addEventListener("click", function () {
      setTheme(
        document.body.classList.contains("pm-theme-dark") ? "light" : "dark",
      );
    });
  }

  function openDetail(machineId) {
    if (!machineId) return;
    window.location.href =
      DETAIL_BASE + "machine/" + encodeURIComponent(machineId) + "/";
  }

  els.form.addEventListener("submit", function (e) {
    e.preventDefault();
    loadDashboard();
  });

  els.reset.addEventListener("click", function () {
    els.date.value = meta.dataset.defaultDate || "";
    els.shift.value = "ALL";
    els.machine.value = "";
    els.process.value = "";
    els.wo.value = "";
    els.search.value = "";
    loadDashboard();
  });

  els.auto.addEventListener("change", schedule);

  els.date.addEventListener("change", function () {
    loadFilters();
  });
  els.shift.addEventListener("change", function () {
    loadFilters();
  });

  document.getElementById("pm-excel").addEventListener("click", function () {
    window.open(EXPORT_URL + "?format=csv&" + qs(), "_blank");
  });
  document.getElementById("pm-pdf").addEventListener("click", function () {
    window.open(EXPORT_URL + "?format=pdf&" + qs(), "_blank");
  });
  document.getElementById("pm-print").addEventListener("click", function () {
    window.print();
  });

  document.addEventListener("click", function (e) {
    const tr = e.target.closest("tr[data-machine]");
    if (tr) openDetail(tr.getAttribute("data-machine"));
  });

  // Highcharts theme light
  if (window.Highcharts) {
    Highcharts.setOptions({
      colors: ["#2563eb", "#10b981", "#f59e0b", "#ef4444", "#0ea5e9"],
    });
  }

  initTheme();
  loadFilters().then(loadDashboard);
  schedule();
})();
