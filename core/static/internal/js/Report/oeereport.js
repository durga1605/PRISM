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
  if (leftLogoBase64 && rightLogoBase64) {
    return Promise.resolve();
  }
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

function showLoading(show) {
  const el = document.getElementById("loading");
  if (!el) return;
  el.classList.toggle("d-none", !show);
}

function setReportTitle(type) {
  const el = document.getElementById("report-title");
  if (!el) return;
  const titles = {
    shift: "SHIFT-WISE OEE REPORT",
    machine: "MACHINE-WISE OEE REPORT",
    partcount: "DETAILED PART COUNT REPORT",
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
  const line = $("#line-select").val();
  if (machine) {
    el.textContent = `Machine: ${machine}`;
  } else if (line) {
    el.textContent = `Line: ${line}`;
  } else if (allMachines && allMachines.length > 0) {
    el.textContent = `Machines: ${allMachines.join(", ")}`;
  } else {
    el.textContent = "";
  }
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
  if (parts.length === 3) {
    return `${parts[2]}-${parts[1]}-${parts[0]}`;
  }
  return dateStr;
}

const REPORT_COLUMNS = {
  shift: [
    {
      title: "Date",
      field: "date",
      formatter: (c) => formatDateDisplay(c.getValue()),
      width: 100,
    },
    { title: "Day", field: "day", width: 100 },
    { title: "Line", field: "line", width: 120 },
    { title: "Shift", field: "shift", hozAlign: "center", width: 100 },
    { title: "Machine", field: "machine", width: 120 },
    { title: "Overall OEE (%)", field: "oee", hozAlign: "center", width: 110 },
    {
      title: "Availability (%)",
      field: "availability",
      hozAlign: "center",
      width: 120,
    },
    {
      title: "Performance (%)",
      field: "performance",
      hozAlign: "center",
      width: 120,
    },
    { title: "Quality (%)", field: "quality", hozAlign: "center", width: 100 },
    { title: "Target", field: "target", hozAlign: "center", width: 90 },
    { title: "Actual", field: "actual", hozAlign: "center", width: 90 },
    { title: "Variance", field: "variance", hozAlign: "center", width: 100 },
    {
      title: "Downtime (min)",
      field: "downtime",
      hozAlign: "center",
      width: 110,
    },
    { title: "Remarks", field: "remarks", width: 140 },
  ],
  machine: [
    { title: "Line", field: "line", width: 130 },
    { title: "Machine", field: "machine", width: 130 },
    {
      title: "Date",
      field: "date",
      formatter: (c) => formatDateDisplay(c.getValue()),
      width: 100,
    },
    { title: "Day", field: "day", width: 100 },
    { title: "Shift", field: "shift", hozAlign: "center", width: 100 },
    { title: "Target", field: "target", hozAlign: "center", width: 90 },
    { title: "Actual", field: "actual", hozAlign: "center", width: 90 },
    { title: "Variance", field: "variance", hozAlign: "center", width: 100 },
    { title: "OEE (%)", field: "oee", hozAlign: "center", width: 90 },
    {
      title: "Availability (%)",
      field: "availability",
      hozAlign: "center",
      width: 120,
    },
    {
      title: "Performance (%)",
      field: "performance",
      hozAlign: "center",
      width: 120,
    },
    { title: "Quality (%)", field: "quality", hozAlign: "center", width: 100 },
    {
      title: "Downtime (min)",
      field: "downtime",
      hozAlign: "center",
      width: 110,
    },
    { title: "Remarks", field: "remarks", width: 140 },
  ],
  partcount: [
    {
      title: "Date",
      field: "date",
      formatter: (c) => formatDateDisplay(c.getValue()),
      width: 100,
    },
    { title: "Day", field: "day", width: 100 },
    { title: "Machine", field: "machine", width: 120 },
    { title: "Shift", field: "shift", hozAlign: "center", width: 100 },
    {
      title: "Total Part Count",
      field: "total",
      hozAlign: "center",
      width: 120,
    },
    { title: "Target Count", field: "target", hozAlign: "center", width: 110 },
    { title: "Actual Count", field: "actual", hozAlign: "center", width: 110 },
    { title: "Remarks", field: "remarks", width: 140 },
  ],
};

let oeeTable = null;

function renderRows(data) {
  try {
    if (oeeTable) {
      oeeTable.setData(data || []);
    }
  } catch (err) {
    console.error("Report table update failed:", err);
    alert("Could not update the report table.");
  }
}

function renderRowsSafe(data) {
  pendingRows = data || [];
  if (!tableBuilt) return;
  renderRows(pendingRows);
}

function updateShiftDropdown(shifts, selectedShift) {
  const select = $("#shift-select");
  const keep = selectedShift || select.val() || "";
  select.find("option:not(:first)").remove();
  if (!shifts || !shifts.length) return;
  shifts.forEach(function (item) {
    let val, label;
    if (Array.isArray(item)) {
      val = item[0];
      label = item[1] || item[0];
    } else {
      val =
        typeof item === "object" ? item.id || item.value || "" : String(item);
      label =
        typeof item === "object"
          ? item.label || item.id || String(item)
          : String(item);
    }
    select.append($("<option></option>").attr("value", val).text(label));
  });
  if (keep && select.find(`option[value="${keep}"]`).length) {
    select.val(keep);
  }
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
  if (keep && select.find(`option[value="${keep}"]`).length) {
    select.val(keep);
  }
}

function applyColumns() {
  if (!oeeTable) return;
  const cols = REPORT_COLUMNS[currentReportType] || REPORT_COLUMNS.shift;
  oeeTable.setColumns(cols);
}

function initTable() {
  const cols = REPORT_COLUMNS[currentReportType] || REPORT_COLUMNS.shift;
  oeeTable = new Tabulator("#OeeShiftTable", {
    layout: "fitColumns",
    responsiveLayout: "collapse",
    placeholder: "No data found",
    renderVertical: "basic",
    autoResize: false,
    pagination: "local",
    paginationSize: OEE_ROWS_PER_PAGE,
    paginationSizeSelector: false,
    columns: cols,
  });

  oeeTable.on("tableBuilt", function () {
    tableBuilt = true;
    renderRowsSafe(pendingRows);
  });

  renderRowsSafe(pendingRows);
}

function destroyTable() {
  if (oeeTable) {
    try {
      oeeTable.destroy();
    } catch (e) {
      // ignore
    }
    oeeTable = null;
    tableBuilt = false;
    pendingRows = [];
  }
}

function reloadTable() {
  destroyTable();
  initTable();
}

function fetchReportData() {
  showLoading(true);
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
      if (resp.all_lines) {
        allLines = resp.all_lines;
      }
      if (resp.all_machines) {
        allMachines = resp.all_machines;
      }
      if (resp.all_shifts) {
        updateShiftDropdown(resp.all_shifts, resp.selected_shift);
      }
      if (resp.selected_line !== undefined) {
        $("#line-select").val(resp.selected_line || "");
      }
      if (resp.selected_machine !== undefined) {
        updateMachineDropdown(allMachines, resp.selected_machine);
      }
      if (resp.selected_shift !== undefined) {
        $("#shift-select").val(resp.selected_shift || "");
      }
      if (resp.start_date) {
        $("#start-date").val(resp.start_date);
      }
      if (resp.end_date) {
        $("#end-date").val(resp.end_date);
      }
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
      const msg =
        xhr.responseJSON && xhr.responseJSON.error
          ? xhr.responseJSON.error
          : "Error loading report";
      alert(msg);
    },
  });
}

function onReportTypeChange() {
  const type = $("#report-type").val() || "shift";
  if (type === currentReportType && oeeTable) {
    return;
  }
  currentReportType = type;
  setReportTitle(type);
  updateMachineSubtitle();
  applyColumns();
  if (oeeTable) {
    oeeTable.setData([]);
  }
  fetchReportData();
}

function setActiveReportTab(type) {
  $(".report-tab").each(function () {
    const active = $(this).data("report-type") === type;
    $(this).toggleClass("active", active).attr("aria-selected", active);
  });
}

$(document).ready(function () {
  setDefaultDates();
  setActiveReportTab(currentReportType);
  setReportTitle(currentReportType);
  updateMachineSubtitle();

  const cols = REPORT_COLUMNS[currentReportType] || REPORT_COLUMNS.shift;
  oeeTable = new Tabulator("#OeeShiftTable", {
    layout: "fitColumns",
    responsiveLayout: "collapse",
    placeholder: "No data found",
    renderVertical: "basic",
    autoResize: false,
    pagination: "local",
    paginationSize: OEE_ROWS_PER_PAGE,
    paginationSizeSelector: false,
    columns: cols,
  });

  oeeTable.on("tableBuilt", function () {
    tableBuilt = true;
    renderRows(pendingRows);
  });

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

  $("#line-select").on("change", function () {
    fetchReportData();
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
      alert("Could not export Excel. See console for details.");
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
          alert("Could not generate PDF. See console for details.");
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
  if (start) {
    $("#start-date").val(start);
  }
  if (end) {
    $("#end-date").val(end);
  }
}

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
  if (keep && select.find(`option[value="${keep}"]`).length) {
    select.val(keep);
  }
}

function showTruncationWarning(truncated, maxRows) {
  const existing = document.getElementById("oee-shift-truncation-warning");
  if (!truncated) {
    if (existing) {
      existing.remove();
    }
    return;
  }
  if (existing) {
    return;
  }
  const alert = document.createElement("div");
  alert.id = "oee-shift-truncation-warning";
  alert.className = "alert alert-warning py-2 mb-2";
  alert.textContent = `Showing first ${maxRows} rows. Narrow the date range to see more.`;
  const loading = document.getElementById("loading");
  loading.parentNode.insertBefore(alert, loading);
}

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

function buildPartCountGroups(rows) {
  const groups = [];
  const structure = {};
  rows.forEach(function (r) {
    const dk = r.date || r.created_at;
    if (!structure[dk]) structure[dk] = {};
    const lk = r.line || "";
    if (!structure[dk][lk]) structure[dk][lk] = {};
    const mk = r.machine || "";
    if (!structure[dk][lk][mk]) structure[dk][lk][mk] = {};
    const sk = r.shift || "";
    if (!structure[dk][lk][mk][sk]) structure[dk][lk][mk][sk] = [];
    structure[dk][lk][mk][sk].push(r);
  });

  Object.keys(structure)
    .sort()
    .reverse()
    .forEach(function (date) {
      Object.keys(structure[date])
        .sort()
        .forEach(function (line) {
          const day = getDayName(date);
          groups.push({ type: "date_line", date, day, line });
          Object.keys(structure[date][line])
            .sort()
            .forEach(function (machine) {
              groups.push({ type: "machine", machine });
              Object.keys(structure[date][line][machine])
                .sort()
                .forEach(function (shift) {
                  const shiftRows = structure[date][line][machine][shift];
                  shiftRows.forEach(function (r) {
                    groups.push({ type: "row", data: r });
                  });
                });
              const machineRows = Object.values(
                structure[date][line][machine],
              ).flat();
              groups.push({
                type: "machine_total",
                machine,
                target: sumValues(machineRows, "target"),
                actual: sumValues(machineRows, "actual"),
                variance: sumValues(machineRows, "variance"),
                total: sumValues(machineRows, "total"),
              });
            });
          const lineRows = Object.values(structure[date][line]).flat();
          groups.push({
            type: "line_total",
            target: sumValues(lineRows, "target"),
            actual: sumValues(lineRows, "actual"),
            variance: sumValues(lineRows, "variance"),
            total: sumValues(lineRows, "total"),
          });
        });
    });
  return groups;
}

function exportExcel(rows, reportType) {
  const XLSX = window.XLSX || window.xlsx;
  if (!XLSX) {
    alert("Excel library not loaded.");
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
    const groups = buildShiftWiseGroups(rows);
    groups.forEach(function (g) {
      if (g.type === "date_line") {
        wsData.push([
          `${formatDateDisplay(g.date)} ${g.day} — LINE: ${g.line}`,
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
        ]);
      } else if (g.type === "shift") {
        wsData.push([
          `SHIFT: ${g.shift}`,
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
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
    const groups = buildMachineWiseGroups(rows);
    groups.forEach(function (g) {
      if (g.type === "line") {
        wsData.push([
          `LINE: ${g.line}`,
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
        ]);
      } else if (g.type === "machine") {
        wsData.push([
          `MACHINE: ${g.machine}`,
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
          "",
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
  } else {
    headers = [
      "Date",
      "Day",
      "Line",
      "Machine",
      "Shift",
      "Total Part Count",
      "Target Count",
      "Actual Count",
      "Remarks",
    ];
    wsData.push(headers);
    const groups = buildPartCountGroups(rows);
    groups.forEach(function (g) {
      if (g.type === "date_line") {
        wsData.push([
          `${formatDateDisplay(g.date)} ${g.day} — LINE: ${g.line}`,
          "",
          "",
          "",
          "",
          "",
          "",
          "",
        ]);
      } else if (g.type === "machine") {
        wsData.push([`MACHINE: ${g.machine}`, "", "", "", "", "", "", ""]);
      } else if (g.type === "machine_total") {
        wsData.push([
          "",
          "",
          "",
          "MACHINE TOTAL",
          "",
          g.total,
          g.target,
          g.actual,
          "",
        ]);
      } else if (g.type === "line_total") {
        wsData.push([
          "",
          "",
          "",
          "LINE TOTAL",
          "",
          g.total,
          g.target,
          g.actual,
          "",
        ]);
      } else if (g.type === "row") {
        const r = g.data;
        wsData.push([
          formatDateDisplay(r.date),
          r.day,
          r.line,
          r.machine,
          r.shift,
          r.total,
          r.target,
          r.actual,
          r.remarks,
        ]);
      }
    });
  }

  const ws = XLSX.utils.aoa_to_sheet(wsData);
  ws["!cols"] = headers.map(() => ({ wch: 18 }));
  XLSX.utils.book_append_sheet(wb, ws, "Report");
  XLSX.writeFile(
    wb,
    `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.xlsx`,
  );
}

function generatePdf(rows, reportType) {
  const { jsPDF } = window.jspdf;
  if (!jsPDF) {
    alert("PDF library not loaded.");
    return;
  }

  const doc = new jsPDF({
    orientation: "landscape",
    unit: "pt",
    format: "a4",
  });

  const pageWidth = doc.internal.pageSize.getWidth();
  const margin = 28;
  const start = document.getElementById("start-date")?.value || "";
  const end = document.getElementById("end-date")?.value || "";
  const titles = {
    shift: "SHIFT-WISE OEE REPORT",
    machine: "MACHINE-WISE OEE REPORT",
    partcount: "DETAILED PART COUNT REPORT",
  };
  const reportName = titles[reportType] || "OEE REPORT";
  const line = document.getElementById("line-select")?.value || "All lines";
  const machine =
    document.getElementById("machine-select")?.value || "All machines";
  const shift = document.getElementById("shift-select")?.value || "All shifts";

  if (typeof doc.autoTable !== "function") {
    alert("PDF table library not loaded.");
    return;
  }

  const headers =
    reportType === "shift"
      ? [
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
        ]
      : reportType === "machine"
        ? [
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
          ]
        : [
            "Date",
            "Day",
            "Machine",
            "Shift",
            "Total",
            "Target",
            "Actual",
            "Remarks",
          ];

  const tableRows = [];
  const sectionRows = new Set();
  const totalRows = new Set();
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
  const rowValues = (r) =>
    reportType === "shift"
      ? [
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
        ]
      : reportType === "machine"
        ? [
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
          ]
        : [
            formatDateDisplay(r.date),
            r.day,
            r.machine,
            r.shift,
            r.total,
            r.target,
            r.actual,
            r.remarks || "",
          ];

  const addData = (r) =>
    tableRows.push(rowValues(r).map((value) => String(value ?? "")));
  if (reportType === "shift") {
    buildShiftWiseGroups(rows).forEach((g) => {
      if (g.type === "date_line")
        addSection(
          `${formatDateDisplay(g.date)}  ${g.day}   |   LINE: ${g.line}`,
          "date",
        );
      else if (g.type === "shift") addSection(`SHIFT: ${g.shift}`, "shift");
      else if (g.type === "row") addData(g.data);
      else if (g.type === "shift_total")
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
      else if (g.type === "daily_total")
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
    });
  } else if (reportType === "machine") {
    buildMachineWiseGroups(rows).forEach((g) => {
      if (g.type === "line") addSection(`LINE: ${g.line}`, "line");
      else if (g.type === "machine")
        addSection(`MACHINE: ${g.machine}`, "machine");
      else if (g.type === "row") addData(g.data);
      else if (g.type === "machine_summary")
        addTotal("MACHINE SUMMARY", [
          "",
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
    });
  } else {
    let partDataRows = [];
    let dateTargetShown = new Set();
    buildPartCountGroups(rows).forEach((g) => {
      if (g.type === "date_line")
        addSection(
          `${formatDateDisplay(g.date)}  ${g.day}   |   LINE: ${g.line}`,
          "date",
        );
      else if (g.type === "machine")
        addSection(`MACHINE: ${g.machine}`, "machine");
      else if (g.type === "row") {
        const row = rowValues(g.data).map((value) => String(value ?? ""));
        const targetKey = `${g.data.date || ""}|${g.data.machine || ""}`;
        if (dateTargetShown.has(targetKey)) row[5] = "";
        else dateTargetShown.add(targetKey);
        row[2] = g.data.machine || "";
        partDataRows.push(tableRows.length);
        tableRows.push(row);
      } else if (g.type === "machine_total")
        (() => {
          if (partDataRows.length) {
            const first = tableRows[partDataRows[0]];
            partDataRows.slice(1).forEach((index) => {
              tableRows[index][5] = "";
            });
          }
          addTotal(`MACHINE TOTAL (${g.machine})`, [
            "",
            "",
            "",
            "",
            g.total,
            "",
            g.actual,
            "",
          ]);
          partDataRows = [];
        })();
      else if (g.type === "line_total")
        addTotal("LINE TOTAL", [
          "",
          "",
          "",
          "",
          "",
          g.total,
          g.target,
          g.actual,
        ]);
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
    page.text(
      `Line: ${line}   |   Machine: ${machine}   |   Shift: ${shift}`,
      pageWidth / 2,
      49,
      { align: "center" },
    );
    page.setDrawColor(70, 85, 100);
    page.line(margin, 57, pageWidth - margin, 57);
    page.setFontSize(8);
    page.setTextColor(90, 100, 110);
    page.line(
      margin,
      page.internal.pageSize.getHeight() - 25,
      pageWidth - margin,
      page.internal.pageSize.getHeight() - 25,
    );
    page.text(
      `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
      margin,
      page.internal.pageSize.getHeight() - 12,
    );
    page.text(
      `Page ${data.pageNumber}`,
      pageWidth - margin,
      page.internal.pageSize.getHeight() - 12,
      { align: "right" },
    );
  };

  const pdfRows = tableRows.map((row) => {
    const clean = Array.from({ length: headers.length }, (_, index) =>
      String(row[index] ?? ""),
    );
    clean._kind = row._kind;
    return clean;
  });

  doc.autoTable({
    head: [headers],
    body: pdfRows,
    startY: 66,
    margin: { left: margin, right: margin, top: 66, bottom: 32 },
    theme: "grid",
    styles: {
      fontSize: reportType === "shift" || reportType === "machine" ? 6.5 : 7.5,
      cellPadding: 3,
      overflow: "linebreak",
      valign: "middle",
    },
    headStyles: {
      fillColor: [31, 78, 121],
      textColor: 255,
      fontStyle: "bold",
      halign: "center",
    },
    alternateRowStyles: { fillColor: [244, 247, 250] },
    columnStyles: { 0: { cellWidth: "auto" } },
    didParseCell: function (data) {
      const raw = data.row.raw;
      if (sectionRows.has(data.row.index)) {
        data.cell.styles = {
          ...data.cell.styles,
          fillColor: raw._kind === "date" ? [221, 232, 242] : [235, 240, 244],
          fontStyle: "bold",
          textColor: [20, 35, 50],
        };
      } else if (totalRows.has(data.row.index)) {
        data.cell.styles = {
          ...data.cell.styles,
          fillColor: [217, 226, 234],
          fontStyle: "bold",
        };
      }
    },
    didDrawPage: addPageHeader,
  });

  doc.save(
    `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.pdf`,
  );
}
