const table = new Tabulator("#passTable", {
  renderVertical: "basic",
  autoResize: false,
  layout: "fitColumns",
  placeholder: "No Pass Calibration Records",

  columns: [
    { title: "Tool No", field: "tool_number" },
    { title: "Calibration Date", field: "calibration_date" },
    { title: "Service By", field: "service_by" },
    { title: "Issued Location", field: "issued_location" },
    { title: "Duration (min)", field: "duration" },
    { title: "Approved By", field: "approved_by" },
    {
      title: "File",
      field: "file",
      formatter: (c) =>
        c.getValue()
          ? `<a href="${c.getValue()}" target="_blank" class="btn btn-sm btn-secondary">View</a>`
          : "-",
    },
  ],
});

$.get(`${window.location.pathname}?ajax=1`, (r) => table.setData(r.rows));

let passRedrawTimer = null;
function passScheduleRedraw() {
  if (passRedrawTimer) clearTimeout(passRedrawTimer);
  passRedrawTimer = setTimeout(function () {
    passRedrawTimer = null;
    try {
      table.redraw(true);
    } catch (e) {
      /* ignore */
    }
  }, 200);
}
window.addEventListener("resize", passScheduleRedraw);
document.querySelectorAll('[data-toggle="sidebar"]').forEach(function (btn) {
  btn.addEventListener("click", passScheduleRedraw);
});
