const _meta = document.getElementById("oeeshift-meta").dataset;
const OEE_SHIFT_URL = _meta.urlOeereport;
const LEFT_LOGO_URL = _meta.urlLogoLeft;
const RIGHT_LOGO_URL = _meta.urlLogoRight;

let leftLogoBase64 = null;
let rightLogoBase64 = null;
let logosLoading = null;

const OEE_ROWS_PER_PAGE = 20;

let currentReportType =
  window.__oeereportReportType ||
  document.getElementById("report-type")?.value ||
  "shift";
let currentData = [];
let allLines = window.__oeereportAllLines || [];
let allMachines = window.__oeereportAllMachines || [];
let allShifts = window.__oeereportAllShifts || [];
let currentSelectedMachine = window.__oeereportSelectedMachine || "";
let tableBuilt = false;
let pendingRows = window.__oeereportInitialData || [];

// ── logo utils ────────────────────────────────────────────────────────────────
function loadImageAsBase64(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = function () {
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0);
      resolve(canvas.toDataURL("image/png"));
    };
    img.onerror = reject;
    img.src = url;
  });
}

function ensureLogosLoaded() {
  if (leftLogoBase64 && rightLogoBase64) return Promise.resolve();
  if (!logosLoading) {
    logosLoading = Promise.all([
      loadImageAsBase64(LEFT_LOGO_URL),
      loadImageAsBase64(RIGHT_LOGO_URL),
    ]).then(([left, right]) => {
      leftLogoBase64 = left;
      rightLogoBase64 = right;
    });
  }
  return logosLoading;
}

// ── UI helpers ────────────────────────────────────────────────────────────────
function showLoading(show) {
  const el = document.getElementById("loading");
  if (el) el.classList.toggle("d-none", !show);
}

function setReportTitle(type) {
  const el = document.getElementById("report-title");
  if (!el) return;
  const titles = {
    shift: "SHIFT-WISE OEE REPORT",
    machine: "MACHINE-WISE OEE REPORT",
    partcount: "DETAILED PART QTY REPORT",
    oeedaily: "OEE DAILY REPORT",
  };
  el.textContent = titles[type] || "REPORT";
  updateMachineSubtitle();
}

function updateMachineSubtitle() {
  const el = document.getElementById("report-subtitle");
  if (!el) return;
  const machine =
    currentSelectedMachine ||
    (allMachines && allMachines.length === 1 ? allMachines[0] : "");
  if (machine) el.textContent = `Machine: ${machine}`;
  else if (allMachines && allMachines.length > 0)
    el.textContent = `Machines: ${allMachines.join(", ")}`;
  else el.textContent = "";
}

function getDayName(dateStr) {
  if (!dateStr) return "";
  try {
    const d = new Date(dateStr + "T00:00:00");
    return d.toLocaleDateString("en-US", { weekday: "long" }).toUpperCase();
  } catch (e) {
    return "";
  }
}

function formatDateDisplay(dateStr) {
  if (!dateStr) return "";
  const parts = dateStr.split("-");
  if (parts.length === 3) return `${parts[2]}-${parts[1]}-${parts[0]}`;
  return dateStr;
}

// ── Tabulator columns (shift / machine / partcount / oeedaily) ────────────────
const REPORT_COLUMNS = {
  shift: [
    {
      title: "Date",
      field: "date",
      formatter: (c) => formatDateDisplay(c.getValue()),
      minWidth: 90,
    },
    { title: "Day", field: "day", minWidth: 75 },
    { title: "Line", field: "line", minWidth: 80 },
    { title: "Shift", field: "shift", hozAlign: "center", minWidth: 70 },
    { title: "Machine", field: "machine", minWidth: 90 },
    {
      title: "Overall OEE (%)",
      field: "oee",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Availability (%)",
      field: "availability",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Performance (%)",
      field: "performance",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Quality (%)",
      field: "quality",
      hozAlign: "center",
      minWidth: 85,
    },
    // { title: "Target", field: "target", hozAlign: "center", minWidth: 70 },
    { title: "Actual", field: "actual", hozAlign: "center", minWidth: 70 },
    // { title: "Variance", field: "variance", hozAlign: "center", minWidth: 80 },
    {
      title: "Downtime (min)",
      field: "downtime",
      hozAlign: "center",
      minWidth: 100,
    },
    { title: "Downtime Reason", field: "remarks", minWidth: 100 },
  ],
  machine: [
    { title: "Line", field: "line", minWidth: 80 },
    { title: "Machine", field: "machine", minWidth: 90 },
    {
      title: "Date",
      field: "date",
      formatter: (c) => formatDateDisplay(c.getValue()),
      minWidth: 90,
    },
    { title: "Day", field: "day", minWidth: 75 },
    { title: "Shift", field: "shift", hozAlign: "center", minWidth: 70 },
    { title: "Target", field: "target", hozAlign: "center", minWidth: 70 },
    { title: "Actual", field: "actual", hozAlign: "center", minWidth: 70 },
    { title: "Variance", field: "variance", hozAlign: "center", minWidth: 80 },
    { title: "OEE (%)", field: "oee", hozAlign: "center", minWidth: 80 },
    {
      title: "Availability (%)",
      field: "availability",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Performance (%)",
      field: "performance",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Quality (%)",
      field: "quality",
      hozAlign: "center",
      minWidth: 85,
    },
    {
      title: "Downtime (min)",
      field: "downtime",
      hozAlign: "center",
      minWidth: 100,
    },
    { title: "Downtime Reason", field: "remarks", minWidth: 100 },
  ],
  partcount: null, // partcount uses custom grouped HTML table (not Tabulator)
  oeedaily: [
    {
      title: "Date",
      field: "date",
      formatter: (c) => {
        const v = c.getValue();
        return v ? String(v).substring(0, 10) : "";
      },
      minWidth: 90,
    },
    { title: "Machine", field: "machine", minWidth: 100 },
    {
      title: "Overall OEE",
      field: "overall_oee",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Availability (%)",
      field: "availability",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Performance (%)",
      field: "performance",
      hozAlign: "center",
      minWidth: 100,
    },
    {
      title: "Quality (%)",
      field: "quality",
      hozAlign: "center",
      minWidth: 85,
    },
    { title: "Planned", field: "planned", hozAlign: "center", minWidth: 75 },
    {
      title: "Actual Count",
      field: "actual",
      hozAlign: "center",
      minWidth: 90,
    },
    {
      title: "Downtime (min)",
      field: "downtime",
      hozAlign: "center",
      minWidth: 100,
    },
  ],
};

let oeeTable = null;

// ── Tabulator render ──────────────────────────────────────────────────────────
function renderRows(data) {
  try {
    if (oeeTable) oeeTable.setData(data || []);
  } catch (err) {
    console.error("Report table update failed:", err);
  }
}

function renderRowsSafe(data) {
  pendingRows = data || [];
  if (currentReportType === "partcount") {
    renderPartCountGroupedTable(pendingRows);
    return;
  }
  if (!tableBuilt) return;
  renderRows(pendingRows);
}

function applyColumns() {
  if (currentReportType === "partcount") {
    destroyTabulatorTable();
    renderPartCountGroupedTable(currentData);
    return;
  }
  destroyPartCountGroupedTable();
  if (!oeeTable) {
    initTabulatorTable();
    return;
  }
  const cols = REPORT_COLUMNS[currentReportType] || REPORT_COLUMNS.shift;
  oeeTable.setColumns(cols);
}

function initTabulatorTable() {
  if (oeeTable) {
    try {
      oeeTable.destroy();
    } catch (e) {}
    oeeTable = null;
    tableBuilt = false;
  }
  const cols = REPORT_COLUMNS[currentReportType] || REPORT_COLUMNS.shift;
  oeeTable = new Tabulator("#OeeShiftTable", {
    layout: "fitColumns",
    responsiveLayout: false,
    placeholder: "No data found",
    renderVertical: "basic",
    autoResize: true,
    pagination: "local",
    paginationSize: OEE_ROWS_PER_PAGE,
    paginationSizeSelector: false,
    columns: cols,
  });
  oeeTable.on("tableBuilt", function () {
    tableBuilt = true;
    renderRows(pendingRows);
  });
}

function destroyTabulatorTable() {
  if (oeeTable) {
    try {
      oeeTable.destroy();
    } catch (e) {}
    oeeTable = null;
    tableBuilt = false;
  }
}

function destroyPartCountGroupedTable() {
  const el = document.getElementById("partcount-grouped-wrap");
  if (el) el.remove();
}

/**
 * Partcount grouped table — CSP-safe (no inline styles).
 * Uses CSS classes from oeedailyreport.css.
 */
function renderPartCountGroupedTable(rows) {
  destroyPartCountGroupedTable();
  const container = document.getElementById("OeeShiftTable");
  if (!container) return;

  const wrap = document.createElement("div");
  wrap.id = "partcount-grouped-wrap";

  if (!rows || !rows.length) {
    const empty = document.createElement("div");
    empty.className = "partcount-no-data";
    empty.textContent = "No data found";
    wrap.appendChild(empty);
    container.appendChild(wrap);
    return;
  }

  // Build date→line→machine→shifts structure
  const dateMap = {};
  const dateOrder = [];
  rows.forEach(function (r) {
    const dk = r.date || "";
    const lk = r.line || "";
    const mk = r.machine || "";
    if (!dateMap[dk]) {
      dateMap[dk] = {};
      dateOrder.push(dk);
    }
    if (!dateMap[dk][lk]) dateMap[dk][lk] = {};
    if (!dateMap[dk][lk][mk]) dateMap[dk][lk][mk] = [];
    dateMap[dk][lk][mk].push(r);
  });
  dateOrder.sort().reverse();

  const table = document.createElement("table");
  table.className = "pc-table";

  // thead
  const thead = document.createElement("thead");
  const htr = document.createElement("tr");
  htr.className = "pc-thead-row";
  [
    { label: "Date" },
    { label: "Day" },
    { label: "Line" },
    { label: "Machine" },
    { label: "Shift" },
    { label: "Shift-wise QTY", num: true },
    { label: "Day-wise QTY", num: true },
    { label: "Target QTY", num: true },
    { label: "Variance", num: true },
    { label: "Downtime Min/Hrs", num: true },
    { label: "Downtime Reason" },
  ].forEach(function (c) {
    const th = document.createElement("th");
    th.textContent = c.label;
    if (c.num) th.classList.add("pc-th-num");
    htr.appendChild(th);
  });
  thead.appendChild(htr);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  let rowIdx = 0;

  dateOrder.forEach(function (date) {
    const lineKeys = Object.keys(dateMap[date]).sort();
    const day = getDayName(date);

    lineKeys.forEach(function (lk) {
      const machineKeys = Object.keys(dateMap[date][lk]).sort();
      let lineTotalRows = 0;
      machineKeys.forEach(function (mk) {
        lineTotalRows += dateMap[date][lk][mk].length;
      });
      let lineRendered = false;

      machineKeys.forEach(function (mk) {
        const shiftRows = dateMap[date][lk][mk];
        const shiftCount = shiftRows.length;
        const midIdx = Math.floor(shiftCount / 2);
        const dayWiseQty = shiftRows.reduce(function (s, r) {
          return s + (Number(r.actual) || Number(r.total) || 0);
        }, 0);
        const targetDisplay = shiftRows[0]
          ? Number(shiftRows[0].target) || 0
          : 0;

        shiftRows.forEach(function (r, idx) {
          const tr = document.createElement("tr");
          tr.className = rowIdx++ % 2 === 0 ? "pc-row-even" : "pc-row-odd";

          function mkTd(text, extraClass, rowSpan) {
            const td = document.createElement("td");
            td.className = "pc-td" + (extraClass ? " " + extraClass : "");
            td.textContent = text === null || text === undefined ? "" : text;
            if (rowSpan && rowSpan > 1) td.rowSpan = rowSpan;
            return td;
          }

          // Date + Day: show once per machine, spanning that machine's shifts only
          if (idx === 0) {
            tr.appendChild(
              mkTd(formatDateDisplay(date), "pc-td-date", shiftCount),
            );
            tr.appendChild(mkTd(day, "pc-td-day", shiftCount));
          }
          if (!lineRendered) {
            tr.appendChild(mkTd(lk || "—", "pc-td-line", lineTotalRows));
            lineRendered = true;
          }
          if (idx === 0) {
            tr.appendChild(mkTd(mk || "—", "pc-td-machine", shiftCount));
          }

          tr.appendChild(mkTd(r.shift || "", "pc-td-shift"));
          tr.appendChild(mkTd(r.actual ?? r.total ?? 0, "pc-td-num"));
          tr.appendChild(
            mkTd(idx === midIdx ? dayWiseQty || 0 : "", "pc-td-num"),
          );
          tr.appendChild(
            mkTd(idx === midIdx ? targetDisplay || 0 : "", "pc-td-num"),
          );
          tr.appendChild(
            mkTd(
              idx === midIdx ? targetDisplay - dayWiseQty || 0 : "",
              "pc-td-num",
            ),
          );
          const dtVal = Number(r.downtime) || 0;
          const dtDisplay =
            dtVal < 60 ? dtVal + " mins" : (dtVal / 60).toFixed(2) + " hrs";
          tr.appendChild(mkTd(dtDisplay, "pc-td-num"));
          let reasonHtml = "";
          if (r.downtime_entries && r.downtime_entries.length) {
            reasonHtml =
              '<ul class="downtime-reason-list">' +
              r.downtime_entries
                .map((e) => `<li>${e.short_text}: ${e.minutes} mins</li>`)
                .join("") +
              "</ul>";
          }
          const reasonTd = document.createElement("td");
          reasonTd.className = "pc-td pc-td-reason downtime-reason-cell";
          reasonTd.innerHTML = reasonHtml;
          tr.appendChild(reasonTd);

          tbody.appendChild(tr);
        });
      });
    });
  });

  table.appendChild(tbody);
  wrap.appendChild(table);
  container.appendChild(wrap);
}

// ── Dropdown helpers ──────────────────────────────────────────────────────────
function updateShiftDropdown(shifts, selectedShift) {
  const select = $("#shift-select");
  const keep = selectedShift || select.val() || "";
  select.find("option:not(:first)").remove();
  if (!shifts || !shifts.length) return;
  shifts.forEach(function (item) {
    const val =
      typeof item === "object" ? item.id || item.value || "" : String(item);
    const label =
      typeof item === "object"
        ? item.label || item.id || String(item)
        : String(item);
    select.append($("<option></option>").attr("value", val).text(label));
  });
  if (keep && select.find(`option[value="${keep}"]`).length) select.val(keep);
}

function updateMachineDropdown(machines, selectedMachine) {
  const select = $("#machine-select");
  const keep = selectedMachine || select.val() || "";
  select.find("option:not(:first)").remove();
  machines.forEach(function (m) {
    const val =
      typeof m === "object" ? m.value || m.id || String(m) : String(m);
    const label = typeof m === "object" ? m.label || String(m) : String(m);
    select.append($("<option></option>").attr("value", val).text(label));
  });
  if (keep && select.find(`option[value="${keep}"]`).length) select.val(keep);
}

// ── AJAX fetch ────────────────────────────────────────────────────────────────
const OEE_DAILY_URL =
  document.getElementById("oeeshift-meta")?.dataset?.urlOeedaily || "";

function fetchReportData() {
  showLoading(true);

  if (currentReportType === "oeedaily") {
    // OEE Daily uses its own endpoint
    const data = {
      start_date: $("#start-date").val(),
      end_date: $("#end-date").val(),
      machine: $("#machine-select").val() || "",
    };
    $.ajax({
      url: OEE_DAILY_URL,
      type: "POST",
      data: data,
      dataType: "json",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      success: function (resp) {
        if (resp.error) {
          alert(resp.error);
          return;
        }
        currentData = resp.oee_results || [];
        applyColumns();
        renderRowsSafe(currentData);
      },
      complete: function () {
        showLoading(false);
      },
      error: function (xhr) {
        const msg = xhr.responseJSON?.error || "Error loading OEE Daily report";
        alert(msg);
      },
    });
    return;
  }

  const formData = $("#filterForm").serializeArray();
  const data = {};
  formData.forEach(function (f) {
    data[f.name] = f.value;
  });
  data.report_type = currentReportType;

  $.ajax({
    url: OEE_SHIFT_URL,
    type: "POST",
    data: data,
    dataType: "json",
    headers: {
      "X-CSRFToken": getCSRFToken(),
      "X-Requested-With": "XMLHttpRequest",
    },
    success: function (resp) {
      if (resp.error) {
        alert(resp.error);
        return;
      }
      currentData = resp.oee_results || [];
      if (resp.all_lines) allLines = resp.all_lines;
      if (resp.all_machines) allMachines = resp.all_machines;
      if (resp.all_shifts)
        updateShiftDropdown(resp.all_shifts, resp.selected_shift);
      if (resp.selected_machine !== undefined)
        updateMachineDropdown(allMachines, resp.selected_machine);
      if (resp.selected_shift !== undefined)
        $("#shift-select").val(resp.selected_shift || "");
      if (resp.start_date) $("#start-date").val(resp.start_date);
      if (resp.end_date) $("#end-date").val(resp.end_date);
      setReportTitle(resp.report_type || currentReportType);
      currentReportType = resp.report_type || currentReportType;
      currentSelectedMachine = resp.selected_machine || "";
      applyColumns();
      updateMachineSubtitle();
      renderRowsSafe(currentData);
    },
    complete: function () {
      showLoading(false);
    },
    error: function (xhr) {
      const msg = xhr.responseJSON?.error || "Error loading report";
      alert(msg);
    },
  });
}

function onReportTypeChange() {
  const type = $("#report-type").val() || "shift";
  currentReportType = type;
  setReportTitle(type);
  updateMachineSubtitle();
  const hideFilters = type === "oeedaily";
  $("#shift-select").closest(".col-md-2").toggle(!hideFilters);

  if (type === "partcount") {
    destroyTabulatorTable();
    renderPartCountGroupedTable([]);
  } else {
    destroyPartCountGroupedTable();
    if (!oeeTable) initTabulatorTable();
    else {
      applyColumns();
      oeeTable.setData([]);
    }
  }
  fetchReportData();
}

function setActiveReportTab(type) {
  $(".report-tab").each(function () {
    const active = $(this).data("report-type") === type;
    $(this).toggleClass("active", active).attr("aria-selected", active);
  });
}

// ── Init ──────────────────────────────────────────────────────────────────────
$(document).ready(function () {
  setDefaultDates();
  setActiveReportTab(currentReportType);
  setReportTitle(currentReportType);
  updateMachineSubtitle();

  if (currentReportType === "partcount") {
    renderPartCountGroupedTable(pendingRows);
  } else {
    initTabulatorTable();
  }

  $("#filterBtn").click(function () {
    fetchReportData();
  });
  $("#filterBtn").trigger("click");

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    setDefaultDates();
    $("#filterBtn").click();
  });

  $(".report-tab").on("click", function () {
    const type = $(this).data("report-type");
    $("#report-type").val(type);
    setActiveReportTab(type);
    onReportTypeChange();
  });

  $("#machine-select").on("change", function () {
    fetchReportData();
  });
  $("#shift-select").on("change", function () {
    fetchReportData();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    if (!currentData || !currentData.length) {
      alert("No data to export.");
      return;
    }
    try {
      exportExcel(currentData, currentReportType);
    } catch (err) {
      console.error("Excel export failed:", err);
      alert("Could not export Excel.");
    }
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();
    if (!currentData || !currentData.length) {
      alert("No data to export.");
      return;
    }
    ensureLogosLoaded()
      .then(function () {
        try {
          generatePdf(currentData, currentReportType);
        } catch (err) {
          console.error("PDF export failed:", err);
          alert("Could not generate PDF.");
        }
      })
      .catch(function () {
        alert("Could not load logos for PDF");
      });
  });
});

function setDefaultDates() {
  const start = _meta.defaultStart || "";
  const end = _meta.defaultEnd || "";
  if (start) $("#start-date").val(start);
  if (end) $("#end-date").val(end);
}

function showTruncationWarning(truncated, maxRows) {
  const existing = document.getElementById("oee-shift-truncation-warning");
  if (!truncated) {
    if (existing) existing.remove();
    return;
  }
  if (existing) return;
  const alert = document.createElement("div");
  alert.id = "oee-shift-truncation-warning";
  alert.className = "alert alert-warning py-2 mb-2";
  alert.textContent = `Showing first ${maxRows} rows. Narrow the date range to see more.`;
  const loading = document.getElementById("loading");
  loading.parentNode.insertBefore(alert, loading);
}

// ── Group builders (shift/machine — for Excel/PDF) ────────────────────────────
function groupBy(arr, keyFn) {
  const map = {};
  arr.forEach(function (item) {
    const key = keyFn(item);
    if (!map[key]) map[key] = [];
    map[key].push(item);
  });
  return map;
}

function sumValues(arr, key) {
  return arr.reduce((acc, item) => acc + (Number(item[key]) || 0), 0);
}
function avgValues(arr, key) {
  if (!arr.length) return 0;
  return sumValues(arr, key) / arr.length;
}

function buildShiftWiseGroups(rows) {
  const groups = [];
  const dateMap = {};
  rows.forEach(function (r) {
    const dk = r.date || r.created_at;
    if (!dateMap[dk]) dateMap[dk] = {};
    const lk = r.line || "";
    if (!dateMap[dk][lk]) dateMap[dk][lk] = {};
    const sk = r.shift || "";
    if (!dateMap[dk][lk][sk]) dateMap[dk][lk][sk] = [];
    dateMap[dk][lk][sk].push(r);
  });
  Object.keys(dateMap)
    .sort()
    .reverse()
    .forEach(function (date) {
      Object.keys(dateMap[date])
        .sort()
        .forEach(function (line) {
          const day = getDayName(date);
          groups.push({ type: "date_line", date, day, line });
          Object.keys(dateMap[date][line])
            .sort()
            .forEach(function (shift) {
              groups.push({ type: "shift", shift });
              dateMap[date][line][shift].forEach(function (r) {
                groups.push({ type: "row", data: r });
              });
              const shiftRows = dateMap[date][line][shift];
              groups.push({
                type: "shift_total",
                shift,
                target: sumValues(shiftRows, "target"),
                actual: sumValues(shiftRows, "actual"),
                variance: sumValues(shiftRows, "variance"),
              });
            });
          const dayRows = Object.values(dateMap[date][line]).flat();
          groups.push({
            type: "daily_total",
            target: sumValues(dayRows, "target"),
            actual: sumValues(dayRows, "actual"),
            variance: sumValues(dayRows, "variance"),
          });
        });
    });
  return groups;
}

function buildMachineWiseGroups(rows) {
  const groups = [];
  const lineMap = {};
  rows.forEach(function (r) {
    const lk = r.line || "";
    if (!lineMap[lk]) lineMap[lk] = {};
    const mk = r.machine || "";
    if (!lineMap[lk][mk]) lineMap[lk][mk] = [];
    lineMap[lk][mk].push(r);
  });
  Object.keys(lineMap)
    .sort()
    .forEach(function (line) {
      groups.push({ type: "line", line });
      Object.keys(lineMap[line])
        .sort()
        .forEach(function (machine) {
          groups.push({ type: "machine", machine });
          const machineRows = lineMap[line][machine];
          machineRows.forEach(function (r) {
            groups.push({ type: "row", data: r });
          });
          groups.push({
            type: "machine_summary",
            target: sumValues(machineRows, "target"),
            actual: sumValues(machineRows, "actual"),
            variance: sumValues(machineRows, "variance"),
            oee: avgValues(machineRows, "oee"),
            availability: avgValues(machineRows, "availability"),
            performance: avgValues(machineRows, "performance"),
            quality: avgValues(machineRows, "quality"),
          });
        });
    });
  return groups;
}

/**
 * Build partcount groups for Excel/PDF.
 * Returns flat list of {type, ...} entries.
 * For data rows: day-wise QTY and target shown only on middle shift of each machine-date block.
 */
function buildPartCountGroups(rows) {
  const groups = [];
  // Structure: dateMap[date][line][machine] = [shiftRows...]
  const dateMap = {};
  const dateOrder = [];
  rows.forEach(function (r) {
    const dk = r.date || "";
    const lk = r.line || "";
    const mk = r.machine || "";
    if (!dateMap[dk]) {
      dateMap[dk] = {};
      dateOrder.push(dk);
    }
    if (!dateMap[dk][lk]) dateMap[dk][lk] = {};
    if (!dateMap[dk][lk][mk]) dateMap[dk][lk][mk] = [];
    dateMap[dk][lk][mk].push(r);
  });
  dateOrder.sort().reverse();

  dateOrder.forEach(function (date) {
    const day = getDayName(date);
    const lineKeys = Object.keys(dateMap[date]).sort();
    lineKeys.forEach(function (lk) {
      groups.push({ type: "date_line", date, day, line: lk });
      const machineKeys = Object.keys(dateMap[date][lk]).sort();
      machineKeys.forEach(function (mk) {
        groups.push({ type: "machine_header", machine: mk });
        const shiftRows = dateMap[date][lk][mk];
        const shiftCount = shiftRows.length;
        const midIdx = Math.floor(shiftCount / 2);
        const dayWiseQty = shiftRows.reduce(function (s, r) {
          return s + (Number(r.actual) || Number(r.total) || 0);
        }, 0);
        const targetDisplay = shiftRows[0]
          ? Number(shiftRows[0].target) || 0
          : 0;

        shiftRows.forEach(function (r, idx) {
          groups.push({
            type: "row",
            data: r,
            isFirstShift: idx === 0,
            showDayWise: idx === midIdx,
            dayWiseQty,
            targetDisplay,
            machine: mk,
            line: lk,
            date,
            day,
            downtimeEntries: r.downtime_entries || [],
          });
        });
        // Machine total
        const totalQty = shiftRows.reduce(function (s, r) {
          return s + (Number(r.actual) || Number(r.total) || 0);
        }, 0);
        const totalDt = shiftRows.reduce(function (s, r) {
          return s + (Number(r.downtime) || 0);
        }, 0);
        groups.push({
          type: "machine_total",
          machine: mk,
          totalQty,
          dayWiseQty: totalQty,
          targetDisplay,
          variance: targetDisplay - totalQty,
          totalDt,
        });
      });
    });
  });
  return groups;
}

// ── Excel export ──────────────────────────────────────────────────────────────
function exportExcel(rows, reportType) {
  const XLSX = window.XLSX || window.xlsx;
  if (!XLSX) {
    alert("Excel library not loaded.");
    return;
  }

  // oeedaily — simple flat export
  if (reportType === "oeedaily") {
    const wb = XLSX.utils.book_new();
    const headers = [
      "Date",
      "Machine",
      "Overall OEE",
      "Availability (%)",
      "Performance (%)",
      "Quality (%)",
      "Planned",
      "Actual Count",
      "Downtime (min)",
    ];
    const wsData = [
      headers,
      ...rows.map(function (r) {
        return [
          r.date ? String(r.date).substring(0, 10) : "",
          r.machine,
          r.overall_oee,
          r.availability,
          r.performance,
          r.quality,
          r.planned,
          r.actual,
          r.downtime,
        ];
      }),
    ];
    const ws = XLSX.utils.aoa_to_sheet(wsData);
    ws["!cols"] = headers.map(() => ({ wch: 18 }));
    XLSX.utils.book_append_sheet(wb, ws, "OEE Daily");
    XLSX.writeFile(
      wb,
      `OEE_Daily_Report_${new Date().toISOString().slice(0, 10)}.xlsx`,
    );
    return;
  }

  const wb = XLSX.utils.book_new();
  const wsData = [];
  let headers = [];

  if (reportType === "shift") {
    headers = [
      "Date",
      "Day",
      "Line",
      "Shift",
      "Machine",
      "OEE (%)",
      "Availability (%)",
      "Performance (%)",
      "Quality (%)",
      "Target",
      "Actual",
      "Variance",
      "Downtime (min)",
      "Remarks",
    ];
    wsData.push(headers);
    buildShiftWiseGroups(rows).forEach(function (g) {
      if (g.type === "date_line") {
        wsData.push([
          `${formatDateDisplay(g.date)} ${g.day} — LINE: ${g.line}`,
          ...Array(headers.length - 1).fill(""),
        ]);
      } else if (g.type === "shift") {
        wsData.push([
          `SHIFT: ${g.shift}`,
          ...Array(headers.length - 1).fill(""),
        ]);
      } else if (g.type === "shift_total") {
        wsData.push([
          "",
          "",
          "",
          "SHIFT TOTAL",
          "",
          "",
          "",
          "",
          "",
          g.target,
          g.actual,
          g.variance,
          "",
          "",
        ]);
      } else if (g.type === "daily_total") {
        wsData.push([
          "",
          "",
          "",
          "DAILY TOTAL",
          "",
          "",
          "",
          "",
          "",
          g.target,
          g.actual,
          g.variance,
          "",
          "",
        ]);
      } else if (g.type === "row") {
        const r = g.data;
        wsData.push([
          formatDateDisplay(r.date),
          r.day,
          r.line,
          r.shift,
          r.machine,
          r.oee,
          r.availability,
          r.performance,
          r.quality,
          r.target,
          r.actual,
          r.variance,
          r.downtime,
          r.remarks,
        ]);
      }
    });
    // write shift excel
    const wsShift = XLSX.utils.aoa_to_sheet(wsData);
    wsShift["!cols"] = headers.map(() => ({ wch: 18 }));
    XLSX.utils.book_append_sheet(wb, wsShift, "Report");
    XLSX.writeFile(
      wb,
      `OEE_Report_shift_${new Date().toISOString().slice(0, 10)}.xlsx`,
    );
    return;
  } else if (reportType === "machine") {
    headers = [
      "Line",
      "Machine",
      "Date",
      "Day",
      "Shift",
      "Target",
      "Actual",
      "Variance",
      "OEE (%)",
      "Availability (%)",
      "Performance (%)",
      "Quality (%)",
      "Downtime (min)",
      "Remarks",
    ];
    wsData.push(headers);
    buildMachineWiseGroups(rows).forEach(function (g) {
      if (g.type === "line") {
        wsData.push([`LINE: ${g.line}`, ...Array(headers.length - 1).fill("")]);
      } else if (g.type === "machine") {
        wsData.push([
          `MACHINE: ${g.machine}`,
          ...Array(headers.length - 1).fill(""),
        ]);
      } else if (g.type === "machine_summary") {
        wsData.push([
          "",
          "MACHINE SUMMARY",
          "",
          "",
          "",
          g.target,
          g.actual,
          g.variance,
          g.oee,
          g.availability,
          g.performance,
          g.quality,
          "",
          "",
        ]);
      } else if (g.type === "row") {
        const r = g.data;
        wsData.push([
          r.line,
          r.machine,
          formatDateDisplay(r.date),
          r.day,
          r.shift,
          r.target,
          r.actual,
          r.variance,
          r.oee,
          r.availability,
          r.performance,
          r.quality,
          r.downtime,
          r.remarks,
        ]);
      }
    });
    // write shift/machine excel
    const wsShiftMachine = XLSX.utils.aoa_to_sheet(wsData);
    wsShiftMachine["!cols"] = headers.map(() => ({ wch: 18 }));
    XLSX.utils.book_append_sheet(wb, wsShiftMachine, "Report");
    XLSX.writeFile(
      wb,
      `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.xlsx`,
    );
    return;
  } else {
    // partcount — grouped format matching reference image
    headers = [
      "Date",
      "Day",
      "Line",
      "Machine",
      "Shift",
      "Shift-wise QTY",
      "Day-wise QTY",
      "Target QTY",
      "Variance",
      "Downtime Min/Hrs",
      "Downtime Reason",
    ];
    wsData.push(headers);
    // Track merge ranges: {col, startRow, endRow}
    const merges = [];
    // Map: "date|line|machine" → {startRow, count}
    const machineBlocks = {};
    const dateBlocks = {};
    const lineBlocks = {};

    buildPartCountGroups(rows).forEach(function (g) {
      if (g.type === "date_line") {
        wsData.push([
          `${formatDateDisplay(g.date)}  ${g.day}   |   LINE: ${g.line}`,
          ...Array(headers.length - 1).fill(""),
        ]);
      } else if (g.type === "machine_header") {
        wsData.push([
          "",
          "",
          "",
          `MACHINE: ${g.machine}`,
          ...Array(headers.length - 4).fill(""),
        ]);
      } else if (g.type === "row") {
        const r = g.data;
        const rowIdx = wsData.length; // 0-based; header is row 0
        const blockKey = `${g.date}|${g.line}|${g.machine}`;
        const dateLineKey = `${g.date}|${g.line}`;

        if (g.isFirstShift) {
          machineBlocks[blockKey] = { startRow: rowIdx, count: 1 };
          // Date/Day span across all shifts of same date (across all lines/machines)
          if (!dateBlocks[g.date])
            dateBlocks[g.date] = { startRow: rowIdx, count: 1 };
          else dateBlocks[g.date].count++;
          if (!lineBlocks[dateLineKey])
            lineBlocks[dateLineKey] = { startRow: rowIdx, count: 1 };
          else lineBlocks[dateLineKey].count++;
        } else {
          if (machineBlocks[blockKey]) machineBlocks[blockKey].count++;
          if (dateBlocks[g.date]) dateBlocks[g.date].count++;
          if (lineBlocks[dateLineKey]) lineBlocks[dateLineKey].count++;
        }

        const dtVal = Number(r.downtime) || 0;
        const dtDisplay =
          dtVal < 60 ? dtVal + " mins" : (dtVal / 60).toFixed(2) + " hrs";
        wsData.push([
          g.isFirstShift ? formatDateDisplay(g.date) : "",
          g.isFirstShift ? g.day : "",
          g.isFirstShift ? g.line : "",
          g.isFirstShift ? g.machine : "",
          r.shift || "",
          r.actual || r.total || 0,
          g.showDayWise ? g.dayWiseQty || "" : "",
          g.showDayWise ? g.targetDisplay || "" : "",
          g.showDayWise ? g.targetDisplay - g.dayWiseQty || 0 : "",
          dtDisplay,
          g.downtimeEntries && g.downtimeEntries.length
            ? g.downtimeEntries
                .map((e) => `${e.short_text}: ${e.minutes} mins`)
                .join(", ")
            : "",
        ]);
      } else if (g.type === "machine_total") {
        wsData.push([
          "",
          "",
          "",
          "MACHINE TOTAL",
          "",
          g.totalQty,
          g.dayWiseQty,
          g.targetDisplay || "",
          g.variance ?? "",
          g.totalDt || "",
          "",
        ]);
      }
    });

    const ws = XLSX.utils.aoa_to_sheet(wsData);
    // Build merge list for Date (col 0), Day (col 1), Line (col 2), Machine (col 3)
    const xlsMerges = [];
    Object.values(machineBlocks).forEach(function (b) {
      if (b.count > 1) {
        // Machine col = 3
        xlsMerges.push({
          s: { r: b.startRow, c: 3 },
          e: { r: b.startRow + b.count - 1, c: 3 },
        });
      }
    });
    Object.values(lineBlocks).forEach(function (b) {
      if (b.count > 1) {
        xlsMerges.push({
          s: { r: b.startRow, c: 2 },
          e: { r: b.startRow + b.count - 1, c: 2 },
        });
      }
    });
    Object.values(dateBlocks).forEach(function (b) {
      if (b.count > 1) {
        xlsMerges.push({
          s: { r: b.startRow, c: 0 },
          e: { r: b.startRow + b.count - 1, c: 0 },
        });
        xlsMerges.push({
          s: { r: b.startRow, c: 1 },
          e: { r: b.startRow + b.count - 1, c: 1 },
        });
      }
    });
    if (xlsMerges.length) ws["!merges"] = xlsMerges;
    ws["!cols"] = headers.map(() => ({ wch: 18 }));
    XLSX.utils.book_append_sheet(wb, ws, "Report");
    XLSX.writeFile(
      wb,
      `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.xlsx`,
    );
    return;
  }
}

// ── PDF export ────────────────────────────────────────────────────────────────
function generatePdf(rows, reportType) {
  const { jsPDF } = window.jspdf;
  if (!jsPDF) {
    alert("PDF library not loaded.");
    return;
  }

  const doc = new jsPDF({ orientation: "landscape", unit: "pt", format: "a4" });
  const pageWidth = doc.internal.pageSize.getWidth();
  const margin = 28;
  const start = document.getElementById("start-date")?.value || "";
  const end = document.getElementById("end-date")?.value || "";
  const titles = {
    shift: "SHIFT-WISE OEE REPORT",
    machine: "MACHINE-WISE OEE REPORT",
    partcount: "DETAILED PART QTY REPORT",
    oeedaily: "OEE DAILY REPORT",
  };
  const reportName = titles[reportType] || "OEE REPORT";
  const line = document.getElementById("line-select")?.value || "";
  const machine =
    document.getElementById("machine-select")?.value || "All machines";
  const shift = document.getElementById("shift-select")?.value || "All shifts";
  const selectedProject = _meta.selectedProject || "";

  if (typeof doc.autoTable !== "function") {
    alert("PDF table library not loaded.");
    return;
  }

  let headers, tableRows, sectionRows, totalRows;
  sectionRows = new Set();
  totalRows = new Set();
  let groupInfo = []; // populated for partcount only

  const addSection = (text, kind) => {
    sectionRows.add(tableRows.length);
    const row = Array(headers.length).fill("");
    row[0] = text;
    row._kind = kind;
    tableRows.push(row);
  };
  const addTotal = (label, values) => {
    totalRows.add(tableRows.length);
    const row = values.slice();
    row[0] = label;
    row._kind = "total";
    tableRows.push(row);
  };

  if (reportType === "shift") {
    headers = [
      "Date",
      "Day",
      "Line",
      "Shift",
      "Machine",
      "OEE %",
      "Avail. %",
      "Perf. %",
      "Qual. %",
      "Target",
      "Actual",
      "Variance",
      "Down. min",
      "Remarks",
    ];
    tableRows = [];
    buildShiftWiseGroups(rows).forEach((g) => {
      if (g.type === "date_line")
        addSection(
          `${formatDateDisplay(g.date)}  ${g.day}   |   LINE: ${g.line}`,
          "date",
        );
      else if (g.type === "shift") addSection(`SHIFT: ${g.shift}`, "shift");
      else if (g.type === "row") {
        const r = g.data;
        tableRows.push([
          formatDateDisplay(r.date),
          r.day,
          r.line,
          r.shift,
          r.machine,
          r.oee,
          r.availability,
          r.performance,
          r.quality,
          r.target,
          r.actual,
          r.variance,
          r.downtime,
          r.remarks || "",
        ]);
      } else if (g.type === "shift_total") {
        addTotal(`SHIFT TOTAL (${g.shift})`, [
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          g.target,
          g.actual,
          g.variance,
          "",
          "",
        ]);
      } else if (g.type === "daily_total") {
        addTotal("DAILY TOTAL", [
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          g.target,
          g.actual,
          g.variance,
          "",
          "",
        ]);
      }
    });
  } else if (reportType === "machine") {
    headers = [
      "Line",
      "Machine",
      "Date",
      "Day",
      "Shift",
      "Target",
      "Actual",
      "Variance",
      "OEE %",
      "Avail. %",
      "Perf. %",
      "Qual. %",
      "Down. min",
      "Remarks",
    ];
    tableRows = [];
    buildMachineWiseGroups(rows).forEach((g) => {
      if (g.type === "line") addSection(`LINE: ${g.line}`, "line");
      else if (g.type === "machine")
        addSection(`MACHINE: ${g.machine}`, "machine");
      else if (g.type === "row") {
        const r = g.data;
        tableRows.push([
          r.line,
          r.machine,
          formatDateDisplay(r.date),
          r.day,
          r.shift,
          r.target,
          r.actual,
          r.variance,
          r.oee,
          r.availability,
          r.performance,
          r.quality,
          r.downtime,
          r.remarks || "",
        ]);
      } else if (g.type === "machine_summary") {
        addTotal("MACHINE SUMMARY", [
          "",
          "",
          "",
          "",
          g.target,
          g.actual,
          g.variance,
          g.oee.toFixed(2),
          g.availability.toFixed(2),
          g.performance.toFixed(2),
          g.quality.toFixed(2),
          "",
          "",
        ]);
      }
    });
  } else {
    // partcount — flat table with Line + Machine as columns
    headers = [
      "Date",
      "Day",
      "Line",
      "Machine",
      "Shift",
      "Shift-wise QTY",
      "Day-wise QTY",
      "Target QTY",
      "Variance",
      "Downtime Min/Hrs",
      "Downtime Reason",
    ];
    tableRows = [];

    // Build structure: line → machine → date → [shiftRows]
    const pcMachineMap = {}; // machine → date → [rows]
    const pcMachineOrder = []; // insertion order of machines
    const pcLineOf = {}; // machine → line

    rows.forEach(function (r) {
      const mk = r.machine || "Unknown";
      const dk = r.date || "";
      if (!pcMachineMap[mk]) {
        pcMachineMap[mk] = {};
        pcMachineOrder.push(mk);
      }
      if (!pcMachineMap[mk][dk]) pcMachineMap[mk][dk] = [];
      pcMachineMap[mk][dk].push(r);
      if (!pcLineOf[mk]) pcLineOf[mk] = r.line || "";
    });

    pcMachineOrder.sort();

    pcMachineOrder.forEach(function (mk) {
      const lineName = pcLineOf[mk] || "";
      const dateKeys = Object.keys(pcMachineMap[mk]).sort();

      dateKeys.forEach(function (dk) {
        const shiftRows = pcMachineMap[mk][dk];
        const shiftCount = shiftRows.length;
        const midIdx = Math.floor(shiftCount / 2);
        const day = getDayName(dk);
        const dayWiseQty = shiftRows.reduce(function (s, r) {
          return s + (Number(r.actual) || Number(r.total) || 0);
        }, 0);
        const targetQty = shiftRows[0] ? Number(shiftRows[0].target) || 0 : 0;
        const flatStart = tableRows.length;

        shiftRows.forEach(function (r, idx) {
          const isFirst = idx === 0;
          const isLast = idx === shiftCount - 1;
          const isMid = idx === midIdx;
          const dtVal = Number(r.downtime) || 0;
          const dtDisplay =
            dtVal < 60 ? dtVal + " mins" : (dtVal / 60).toFixed(2) + " hrs";
          const dataRow = [
            isFirst ? formatDateDisplay(dk) : "",
            isFirst ? day : "",
            isFirst ? lineName : "",
            isFirst ? mk : "",
            r.shift || "",
            String(r.actual || r.total || 0),
            isMid ? String(dayWiseQty) : "",
            isMid ? String(targetQty) : "",
            String(r.variance ?? 0),
            dtDisplay,
            r.downtime_entries && r.downtime_entries.length
              ? r.downtime_entries
                  .map((e) => `${e.short_text}: ${e.minutes} mins`)
                  .join(", ")
              : "",
          ];
          tableRows.push(dataRow);

          groupInfo.push({
            isFirstDate: isFirst,
            isLastDate: isLast,
            dateCnt: shiftCount,
            flatStart,
            machine: mk,
          });
        });
      });
    });
  }

  const addPageHeader = (data) => {
    const page = data.doc;
    if (leftLogoBase64)
      page.addImage(leftLogoBase64, "PNG", margin, 14, 88, 30);
    if (rightLogoBase64)
      page.addImage(
        rightLogoBase64,
        "PNG",
        pageWidth - margin - 88,
        14,
        88,
        30,
      );
    page.setTextColor(20, 35, 50);
    page.setFontSize(15);
    page.setFont(undefined, "bold");
    page.text(reportName, pageWidth / 2, 24, { align: "center" });
    page.setFontSize(8);
    page.setFont(undefined, "normal");
    page.text(
      `Report type: ${reportType.toUpperCase()}   |   Period: ${formatDateDisplay(start)} to ${formatDateDisplay(end)}`,
      pageWidth / 2,
      38,
      { align: "center" },
    );
    const projectLabel = selectedProject || "All";
    const machineLabel = machine || "All machines";
    const shiftLabel = shift || "All shifts";
    page.text(
      `Project: ${projectLabel}   |   Machine: ${machineLabel}   |   Shift: ${shiftLabel}`,
      pageWidth / 2,
      49,
      { align: "center" },
    );
    page.setDrawColor(70, 85, 100);
    page.line(margin, 57, pageWidth - margin, 57);
    page.setFontSize(8);
    page.setTextColor(90, 100, 110);
    const ph = page.internal.pageSize.getHeight();
    page.line(margin, ph - 25, pageWidth - margin, ph - 25);
    page.text(
      `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
      margin,
      ph - 12,
    );
    page.text(`Page ${data.pageNumber}`, pageWidth - margin, ph - 12, {
      align: "right",
    });
  };

  const pdfRows = tableRows.map((row) => {
    const clean = Array.from({ length: headers.length }, (_, i) =>
      String(row[i] ?? ""),
    );
    clean._kind = row._kind;
    return clean;
  });

  // For partcount: color lookup by row index
  const pcColorDate = [207, 226, 243]; // #cfe2f3
  const pcColorDay = [207, 226, 243];
  const pcColorLine = [218, 234, 247]; // #daeaf7
  const pcColorMachine = [232, 242, 251]; // #e8f2fb

  doc.autoTable({
    head: [headers],
    body: pdfRows,
    startY: 66,
    margin: { left: margin, right: margin, top: 66, bottom: 32 },
    theme: "grid",
    styles: {
      fontSize: reportType === "partcount" ? 9 : 6.5,
      cellPadding: reportType === "partcount" ? 4 : 3,
      overflow: "linebreak",
      valign: "middle",
      halign: "center",
      lineColor: reportType === "partcount" ? [31, 78, 121] : [180, 190, 200],
      lineWidth: reportType === "partcount" ? 0.5 : 0.1,
    },
    headStyles: {
      fillColor: [31, 78, 121],
      textColor: 255,
      fontStyle: "bold",
      halign: "center",
      fontSize: reportType === "partcount" ? 9 : 7,
      lineColor: [31, 78, 121],
      lineWidth: 0.5,
    },
    alternateRowStyles:
      reportType === "partcount" ? {} : { fillColor: [244, 247, 250] },
    columnStyles:
      reportType === "partcount"
        ? {
            0: { cellWidth: 56 }, // Date
            1: { cellWidth: 46 }, // Day
            2: { cellWidth: 54 }, // Line
            3: { cellWidth: 62 }, // Machine
            4: { cellWidth: 38 }, // Shift
            5: { cellWidth: 52 }, // Shift-wise QTY
            6: { cellWidth: 50 }, // Day-wise QTY
            7: { cellWidth: 46 }, // Target QTY
            8: { cellWidth: 46 }, // Variance
            9: { cellWidth: 46 }, // Downtime
            10: { cellWidth: "auto" }, // Remarks
          }
        : { 0: { cellWidth: "auto" } },
    didParseCell: function (data) {
      const raw = data.row.raw;
      const ri = data.row.index;
      const ci = data.column.index;

      if (reportType === "partcount") {
        if (data.row.section === "head") return;

        const gi = groupInfo[ri];
        if (!gi) return;

        // Date col (0) — blue tint, bold, center
        if (ci === 0) {
          data.cell.styles.fillColor = [207, 226, 243];
          data.cell.styles.fontStyle = "bold";
          data.cell.styles.textColor = [26, 58, 92];
          data.cell.styles.halign = "center";
          data.cell.styles.valign = "middle";
        }
        // Day col (1) — same tint
        else if (ci === 1) {
          data.cell.styles.fillColor = [207, 226, 243];
          data.cell.styles.fontStyle = "bold";
          data.cell.styles.textColor = [26, 58, 92];
          data.cell.styles.halign = "center";
          data.cell.styles.valign = "middle";
        }
        // Line col (2)
        else if (ci === 2) {
          data.cell.styles.fillColor = [207, 226, 243];
          data.cell.styles.fontStyle = "bold";
          data.cell.styles.textColor = [26, 58, 92];
          data.cell.styles.halign = "center";
          data.cell.styles.valign = "middle";
        }
        // Machine col (3)
        else if (ci === 3) {
          data.cell.styles.fillColor = [207, 226, 243];
          data.cell.styles.fontStyle = "bold";
          data.cell.styles.textColor = [26, 58, 92];
          data.cell.styles.halign = "center";
          data.cell.styles.valign = "middle";
        }
        // All remaining cols — center, alternating white/light
        else {
          data.cell.styles.halign = "center";
          data.cell.styles.valign = "middle";
          data.cell.styles.fillColor =
            ri % 2 === 0 ? [255, 255, 255] : [244, 247, 251];
          data.cell.styles.textColor = [30, 40, 50];
        }
      } else if (sectionRows.has(ri)) {
        if (ci > 0) {
          data.cell.text = [];
          data.cell.styles.fillColor =
            raw._kind === "date" ? [221, 232, 242] : [235, 240, 244];
          data.cell.styles.lineWidth = 0;
        } else {
          data.cell.styles = {
            ...data.cell.styles,
            fillColor: raw._kind === "date" ? [221, 232, 242] : [235, 240, 244],
            fontStyle: "bold",
            textColor: [20, 35, 50],
            colSpan: headers.length,
          };
        }
      } else if (totalRows.has(ri)) {
        data.cell.styles = {
          ...data.cell.styles,
          fillColor: [217, 226, 234],
          fontStyle: "bold",
        };
      }
    },
    didDrawCell: function (data) {
      if (reportType !== "partcount") return;
      if (data.row.section === "head") return;

      const ri = data.row.index;
      const ci = data.column.index;
      const gi = groupInfo[ri];
      if (!gi) return;

      const nextGi = groupInfo[ri + 1];
      const isMachineBoundary = !nextGi || nextGi.machine !== gi.machine;

      // Draw extra-thick dark separator at bottom of last row for each machine
      if (isMachineBoundary) {
        const doc2 = data.doc;
        const cell = data.cell;
        doc2.setDrawColor(31, 78, 121);
        doc2.setLineWidth(1.5);
        doc2.line(
          cell.x,
          cell.y + cell.height,
          cell.x + cell.width,
          cell.y + cell.height,
        );
        doc2.setLineWidth(0.5);
        doc2.setDrawColor(31, 78, 121);
      }
    },
    didDrawPage: addPageHeader,
  });

  doc.save(
    `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.pdf`,
  );
}
