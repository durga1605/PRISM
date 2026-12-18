const _metaEl = document.getElementById("tool-history-meta");
const TOOL_HISTORY_BASE_URL = _metaEl ? _metaEl.dataset.urlHistoryBase : "";

let activeMode = "production";
let productionTabBtn;
let calibrationTabBtn;

const productionColumns = [
  { title: "S.No", formatter: "rownum", width: 70 },
  { title: "Tool No", field: "tool_number" },
  { title: "Production Qty", field: "qty" },
  { title: "Production Date", field: "date" },
  { title: "Saved At", field: "created_at" },
];

const calibrationColumns = [
  { title: "S.No", formatter: "rownum", width: 70 },
  { title: "Tool No", field: "tool_number" },
  { title: "Calibration Date", field: "calibration_date" },
  { title: "Service By", field: "service_by" },
  { title: "Issued Location", field: "issued_location" },
  { title: "Status", field: "status" },
  { title: "Duration (min)", field: "duration_minutes" },
  { title: "Approved By", field: "approved_by" },
  { title: "Saved At", field: "created_at" },
];

let table;

function setActiveTab(mode) {
  activeMode = mode;
  if (productionTabBtn)
    productionTabBtn.classList.toggle("active", mode === "production");
  if (calibrationTabBtn)
    calibrationTabBtn.classList.toggle("active", mode === "calibration");
}

function loadHistory(mode) {
  if (!table || !TOOL_HISTORY_BASE_URL) return;
  setActiveTab(mode);
  const nextColumns =
    mode === "production" ? productionColumns : calibrationColumns;
  table.clearData();
  table.redraw(true);

  const applyColumns = table.setColumns(nextColumns);
  const columnReady =
    applyColumns && typeof applyColumns.then === "function"
      ? applyColumns
      : Promise.resolve();

  columnReady.then(() => {
    table.redraw(true);
    const url =
      TOOL_HISTORY_BASE_URL +
      "?ajax=1&mode=" +
      encodeURIComponent(mode) +
      "&_=" +
      Date.now();
    $.ajax({
      url: url,
      method: "GET",
      cache: false,
      success: function (resp) {
        table.setData(resp.rows || []);
        table.redraw(true);
      },
      error: function () {
        table.setData([]);
        table.redraw(true);
      },
    });
  });
}

document.addEventListener("DOMContentLoaded", function () {
  productionTabBtn = document.getElementById("productionTabBtn");
  calibrationTabBtn = document.getElementById("calibrationTabBtn");
  const host = document.getElementById("historyTable");
  if (!host || !productionTabBtn || !calibrationTabBtn) return;

  table = new Tabulator("#historyTable", {
    renderVertical: "basic",
    autoResize: false,
    layout: "fitColumns",
    pagination: "local",
    paginationSize: 10,
    placeholder: "No history found",
    columns: productionColumns,
  });

  let thRedrawTimer = null;
  function thScheduleRedraw() {
    if (thRedrawTimer) clearTimeout(thRedrawTimer);
    thRedrawTimer = setTimeout(function () {
      thRedrawTimer = null;
      try {
        table.redraw(true);
      } catch (e) {
        /* ignore */
      }
    }, 200);
  }
  window.addEventListener("resize", thScheduleRedraw);
  document.querySelectorAll('[data-toggle="sidebar"]').forEach(function (btn) {
    btn.addEventListener("click", thScheduleRedraw);
  });

  productionTabBtn.addEventListener("click", () => loadHistory("production"));
  calibrationTabBtn.addEventListener("click", () => loadHistory("calibration"));

  loadHistory("production");
});
