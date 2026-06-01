const serviceTable = new Tabulator("#serviceTable", {
  renderVertical: "basic",
  autoResize: false,
  layout: "fitColumns",
  placeholder: "No Service Calibration Records",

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
  serviceTable.setData(resp.rows);
});

let serviceRedrawTimer = null;
function serviceScheduleRedraw() {
  if (serviceRedrawTimer) clearTimeout(serviceRedrawTimer);
  serviceRedrawTimer = setTimeout(function () {
    serviceRedrawTimer = null;
    try {
      serviceTable.redraw(true);
    } catch (e) {
      /* ignore */
    }
  }, 200);
}
window.addEventListener("resize", serviceScheduleRedraw);
document.querySelectorAll('[data-toggle="sidebar"]').forEach(function (btn) {
  btn.addEventListener("click", serviceScheduleRedraw);
});
