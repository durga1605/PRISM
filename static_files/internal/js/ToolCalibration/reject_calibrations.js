const rejectTable = new Tabulator("#rejectTable", {
  renderVertical: "basic",
  autoResize: false,
  layout: "fitColumns",
  placeholder: "No Rejection Calibration Records",

  columns: [
    { title: "Date", field: "calibration_date" },
    { title: "Service By", field: "service_by" },
    { title: "Issued Location", field: "issued_location" },
    { title: "Duration (min)", field: "duration" },
    { title: "Approved By", field: "approved_by" },
    {
      title: "File",
      field: "file",
      formatter: (cell) => {
        const url = cell.getValue();
        return url ? `<a href="${url}" target="_blank" class="btn btn-sm btn-secondary">View</a>` : "-";
      },
    },
  ],
});

$.get(`${window.location.pathname}?ajax=1`, (resp) => {
  rejectTable.setData(resp.rows);
});

let rejectRedrawTimer = null;
function rejectScheduleRedraw() {
  if (rejectRedrawTimer) clearTimeout(rejectRedrawTimer);
  rejectRedrawTimer = setTimeout(function () {
    rejectRedrawTimer = null;
    try {
      rejectTable.redraw(true);
    } catch (e) {
      /* ignore */
    }
  }, 200);
}
window.addEventListener("resize", rejectScheduleRedraw);
document.querySelectorAll('[data-toggle="sidebar"]').forEach(function (btn) {
  btn.addEventListener("click", rejectScheduleRedraw);
});
