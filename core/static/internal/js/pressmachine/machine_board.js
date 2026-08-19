/**
 * Machine Board — status cards for every machine in work_order_entry
 */
(function () {
  "use strict";

  const meta = document.getElementById("mb-meta");
  if (!meta) return;

  const API = meta.dataset.apiUrl;
  const dateInput = document.getElementById("mb-date");
  const machineSel = document.getElementById("mb-machine");
  const shiftSel = document.getElementById("mb-shift");
  const searchInput = document.getElementById("mb-search");
  const errorEl = document.getElementById("mb-error");
  const grid = document.getElementById("mb-grid");
  let allMachines = [];
  const charts = {};

  function fillShiftSelect(shiftOptions, selected) {
    if (!shiftSel || !shiftOptions || !shiftOptions.length) return;
    const cur = selected != null ? selected : shiftSel.value;
    shiftSel.innerHTML = "";
    shiftOptions.forEach(function (s) {
      const o = document.createElement("option");
      o.value = s.name;
      o.textContent = s.label || s.name;
      if (s.name === cur) o.selected = true;
      shiftSel.appendChild(o);
    });
    if (!shiftSel.value) shiftSel.value = "ALL";
  }

  function fillMachineSelect(options, selected) {
    if (!machineSel) return;
    const cur =
      selected != null && selected !== undefined ? selected : machineSel.value;
    machineSel.innerHTML = '<option value="">All</option>';
    (options || []).forEach(function (v) {
      if (!v) return;
      const o = document.createElement("option");
      o.value = v;
      o.textContent = v;
      if (v === cur) o.selected = true;
      machineSel.appendChild(o);
    });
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
        .map(function (m) {
          const part =
            m.part_number && m.part_number !== "—"
              ? "Part No (" + m.part_number + ")"
              : "Part No (—)";
          return (
            '<div class="mb-chip">' +
            "<strong>" +
            (m.machine_name || "—") +
            "</strong>" +
            "<span>" +
            part +
            "</span>" +
            "<span>" +
            (m.shift_qty || "0") +
            "</span>" +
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
    if (total <= 0) data[3].y = 1;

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
      tooltip: {
        pointFormat: "<b>{point.y:.0f} min</b> ({point.percentage:.0f}%)",
      },
      plotOptions: {
        pie: {
          innerSize: "58%",
          dataLabels: { enabled: false },
          borderWidth: 0,
          size: "100%",
        },
      },
      series: [{ name: "Time", data: data }],
    });
  }

  function qtyLine(current, target, label) {
    const c = Number(current) || 0;
    const t = Number(target) || 0;
    return c + "/" + t + " - " + label;
  }

  function cardHtml(m, idx) {
    const wifi = m.connected
      ? '<i class="fas fa-wifi mb-wifi"></i>'
      : '<span class="mb-offline-meta">' +
        '<i class="fas fa-wifi mb-wifi mb-wifi--off"></i>' +
        (m.last_seen && m.last_seen !== "—"
          ? '<span class="mb-offline-ts">' + m.last_seen + "</span>"
          : "") +
        "</span>";

    const interlockBadge =
      m.status === "Interlock" && m.interlock_duration
        ? '<div class="mb-interlock-badge">Interlock Duration: ' +
          m.interlock_duration +
          "</div>"
        : "";

    const partHtml =
      m.part_number && m.part_number !== "—"
        ? 'Part Number (<span class="mb-part">' + m.part_number + "</span>)"
        : "Part Number (—)";

    const donutId = "mb-donut-" + idx;

    return (
      '<article class="mb-card mb-card--' +
      m.status +
      '">' +
      '<header class="mb-card-header">' +
      "<span>" +
      (m.machine_name || "—") +
      "</span>" +
      wifi +
      "</header>" +
      interlockBadge +
      '<div class="mb-card-body">' +
      '<div class="mb-rows">' +
      '<div class="mb-row"><i class="fas fa-user"></i><span>' +
      (m.operator_line || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-list"></i><span>' +
      partHtml +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-cog"></i><span>WO - ' +
      (m.work_order || "—") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-chart-bar"></i><span>' +
      qtyLine(m.total_qty, m.total_target, "Total Quantity") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-truck"></i><span>' +
      qtyLine(m.shift_qty, m.shift_target, "Shift Quantity") +
      "</span></div>" +
      '<div class="mb-row"><i class="fas fa-clock"></i><span>' +
      (m.work_duration || "—") +
      " - Work Duration" +
      "</span></div>" +
      '<div class="mb-row mb-row--run"><span class="mb-dot mb-dot--run"></span><span>Running Status - ' +
      (m.running || "00:00") +
      "</span></div>" +
      '<div class="mb-row mb-row--idle"><span class="mb-dot mb-dot--idle"></span><span>Idle Status - ' +
      (m.idle || "00:00") +
      "</span></div>" +
      '<div class="mb-row mb-row--down"><span class="mb-dot mb-dot--down"></span><span>Downtime Status - ' +
      (m.downtime || "00:00") +
      "</span></div>" +
      "</div>" +
      '<div class="mb-chart-wrap">' +
      '<div class="mb-donut" id="' +
      donutId +
      '"></div>' +
      '<button type="button" class="mb-menu" aria-label="Menu"><i class="fas fa-bars"></i></button>' +
      "</div>" +
      "</div></article>"
    );
  }

  function renderGrid() {
    destroyCharts();
    const st = statusFilter();
    const q = (searchInput.value || "").trim().toLowerCase();

    const filtered = allMachines.filter(function (m) {
      if (st !== "All" && m.status !== st) return false;
      if (!q) return true;
      const hay = (m.machine_name || "") + " " + (m.part_number || "");
      return hay.toLowerCase().indexOf(q) >= 0;
    });

    if (!filtered.length) {
      grid.innerHTML = '<div class="mb-empty">No machines match filter</div>';
      document.getElementById("mb-page-info").textContent = "0 - 0 of 0";
      return;
    }

    grid.innerHTML = filtered.map(cardHtml).join("");

    filtered.forEach(function (m, i) {
      renderDonut("mb-donut-" + i, m.donut || {});
    });

    document.getElementById("mb-page-info").textContent =
      "1 - " + filtered.length + " of " + filtered.length;
  }

  function apply(data) {
    document.getElementById("mb-date-label").textContent = data.date || "—";
    fillShiftSelect(data.shift_options, data.selected_shift);
    fillMachineSelect(
      data.machine_options ||
        (data.machines || []).map(function (m) {
          return m.machine_name;
        }),
      data.selected_machine,
    );
    allMachines = data.machines || [];
    renderSummary(data.counts || {}, data.summary || {});
    renderGrid();
  }

  function load() {
    const date = dateInput.value || meta.dataset.defaultDate;
    const machine = machineSel && machineSel.value ? machineSel.value : "";
    const shift = shiftSel && shiftSel.value ? shiftSel.value : "ALL";
    showError("");
    let url = API + "?date=" + encodeURIComponent(date);
    if (machine) url += "&machine=" + encodeURIComponent(machine);
    url += "&shift=" + encodeURIComponent(shift);
    fetch(url, {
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
  if (machineSel) machineSel.addEventListener("change", load);
  searchInput.addEventListener("input", renderGrid);
  document.querySelectorAll('input[name="mb-status"]').forEach(function (el) {
    el.addEventListener("change", renderGrid);
  });

  load();
  setInterval(load, 30000);
})();
