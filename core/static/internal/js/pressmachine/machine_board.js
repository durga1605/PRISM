/**
 * Machine Board — live cards from work_order_entry
 */
(function () {
  "use strict";

  const meta = document.getElementById("mb-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const dateInput = document.getElementById("mb-date");
  const searchInput = document.getElementById("mb-search");
  const errorEl = document.getElementById("mb-error");
  const grid = document.getElementById("mb-grid");
  let allMachines = [];
  const charts = {};

  function showError(msg) {
    if (!msg) {
      errorEl.classList.add("d-none");
      errorEl.textContent = "";
      return;
    }
    errorEl.textContent = msg;
    errorEl.classList.remove("d-none");
  }

  function statusFilter() {
    const el = document.querySelector('input[name="mb-status"]:checked');
    return el ? el.value : "All";
  }

  function destroyCharts() {
    Object.keys(charts).forEach(function (k) {
      if (charts[k]) charts[k].destroy();
      delete charts[k];
    });
  }

  function renderSummary(counts, summary) {
    ["Interlock", "Running", "Idle", "Offline"].forEach(function (st) {
      const countEl = document.querySelector('[data-count="' + st + '"]');
      if (countEl) countEl.textContent = String((counts && counts[st]) || 0);
      const chips = document.querySelector('[data-chips="' + st + '"]');
      if (!chips) return;
      const items = (summary && summary[st]) || [];
      chips.innerHTML = items
        .slice(0, 8)
        .map(function (m) {
          return (
            '<div class="mb-chip"><strong>' +
            (m.machine_name || "—") +
            "</strong>" +
            (m.part_number || "—") +
            " · " +
            (m.shift_qty || "—") +
            "</div>"
          );
        })
        .join("");
    });
  }

  function renderDonut(elId, donut) {
    const data = [
      { name: "Running", y: Number(donut.running) || 0, color: "#22c55e" },
      { name: "Idle", y: Number(donut.idle) || 0, color: "#eab308" },
      { name: "Interlock", y: Number(donut.interlock) || 0, color: "#ef4444" },
      { name: "Offline", y: Number(donut.offline) || 0, color: "#3b82f6" },
    ];
    const total = data.reduce(function (s, d) {
      return s + d.y;
    }, 0);
    if (total <= 0) {
      data[3].y = 1;
    }
    charts[elId] = Highcharts.chart(elId, {
      chart: {
        type: "pie",
        backgroundColor: "transparent",
        height: 96,
        margin: [0, 0, 0, 0],
        spacing: [0, 0, 0, 0],
      },
      title: { text: null },
      credits: { enabled: false },
      tooltip: { enabled: true, pointFormat: "<b>{point.percentage:.0f}%</b>" },
      plotOptions: {
        pie: {
          innerSize: "55%",
          dataLabels: { enabled: false },
          borderWidth: 0,
          size: "100%",
        },
      },
      series: [{ name: "Time", data: data }],
    });
  }

  function cardHtml(m, idx) {
    const statusLabel =
      m.status === "Interlock"
        ? "Interlock Duration"
        : m.status === "Running"
          ? "Running Duration"
          : m.status === "Idle"
            ? "Idle Duration"
            : "Offline";
    const wifi = m.connected
      ? '<i class="fas fa-wifi mb-wifi"></i>'
      : '<i class="fas fa-wifi mb-wifi mb-wifi--off"></i>';
    const donutId = "mb-donut-" + idx;
    return (
      '<article class="mb-card mb-card--' +
      m.status +
      '">' +
      '<div class="mb-card-main">' +
      '<div class="mb-card-top"><span class="mb-card-name">' +
      (m.machine_name || m.machine_id) +
      "</span>" +
      wifi +
      "</div>" +
      '<div class="mb-status-line">' +
      statusLabel +
      ": " +
      (m.status_duration || "00:00") +
      "</div>" +
      '<div class="mb-rows">' +
      '<div class="mb-row"><i class="fas fa-user"></i><span>' +
      (m.operator_id || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-id-badge"></i><span>' +
      (m.operator_name || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-cube"></i><span>' +
      (m.part_number || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-cog"></i><span>WO: ' +
      (m.work_order || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-layer-group"></i><span>Total Qty: ' +
      (m.total_qty || 0) +
      "/" +
      (m.total_target || 0) +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-chart-bar"></i><span>Shift Qty: ' +
      (m.shift_qty || 0) +
      "/" +
      (m.shift_target || 0) +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-clock"></i><span>' +
      (m.timestamp || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-play"></i><span>Run ' +
      (m.running || "00:00") +
      " · Idle " +
      (m.idle || "00:00") +
      " · DT " +
      (m.downtime || "00:00") +
      "</span></div>" +
      "</div></div>" +
      '<div class="mb-donut" id="' +
      donutId +
      '"></div>' +
      "</article>"
    );
  }

  function renderGrid() {
    destroyCharts();
    const st = statusFilter();
    const q = (searchInput.value || "").trim().toLowerCase();
    const filtered = allMachines.filter(function (m) {
      if (st !== "All" && m.status !== st) return false;
      if (!q) return true;
      const hay =
        (m.machine_name || "") +
        " " +
        (m.machine_id || "") +
        " " +
        (m.part_number || "");
      return hay.toLowerCase().indexOf(q) >= 0;
    });

    if (!filtered.length) {
      grid.innerHTML = '<div class="mb-empty">No machines match filter</div>';
      document.getElementById("mb-page-info").textContent = "0 - 0 of 0";
      return;
    }

    grid.innerHTML = filtered
      .map(function (m, i) {
        return cardHtml(m, i);
      })
      .join("");

    filtered.forEach(function (m, i) {
      renderDonut("mb-donut-" + i, m.donut || {});
    });

    document.getElementById("mb-page-info").textContent =
      "1 - " + filtered.length + " of " + filtered.length;
  }

  function apply(data) {
    document.getElementById("mb-date-label").textContent = data.date || "—";
    document.getElementById("mb-group-label").textContent =
      data.group_name || "Default";
    allMachines = data.machines || [];
    renderSummary(data.counts || {}, data.summary || {});
    renderGrid();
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

  document.getElementById("mb-refresh").addEventListener("click", load);
  dateInput.addEventListener("change", load);
  searchInput.addEventListener("input", renderGrid);
  document.querySelectorAll('input[name="mb-status"]').forEach(function (el) {
    el.addEventListener("change", renderGrid);
  });

  load();
  setInterval(load, 30000);
})();
