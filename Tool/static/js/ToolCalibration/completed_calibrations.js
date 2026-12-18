(function () {
  const meta = document.getElementById("tc-completed-meta")?.dataset;
  const historyTpl = meta?.urlCalibrationHistoryByToolTpl || "";

  const table = new Tabulator("#completedTable", {
    renderVertical: "basic",
    autoResize: false,
    layout: "fitColumns",
    placeholder: "No Completed Calibrations",
    pagination: "local",
    paginationSize: 10,
    columns: [
      { title: "Tool No", field: "tool_number" },
      { title: "Calibration Date", field: "calibration_date" },
      { title: "Service By", field: "service_by" },
      { title: "Issued Location", field: "issued_location" },
      { title: "Duration (min)", field: "duration" },
      {
        title: "File",
        field: "file",
        formatter: (c) =>
          c.getValue()
            ? `<a href="${c.getValue()}" target="_blank" class="btn btn-sm btn-secondary">View</a>`
            : "-",
      },
      {
        title: "Approval Status",
        field: "approval_status",
        formatter: (c) => {
          const val = c.getValue();
          if (val === "Approved") {
            return `<span class="badge bg-success">${val}</span>`;
          } else if (val === "Pending") {
            return `<span class="badge bg-warning text-dark">${val}</span>`;
          }
          return val || "-";
        },
      },
      {
        title: "Action",
        hozAlign: "center",
        formatter: () => `
                <button class="btn btn-sm btn-primary view-all">
                    View All
                </button>
            `,
        cellClick: (e, cell) => {
          const row = cell.getRow().getData();
          const href = historyTpl.replace(
            "PLACEHOLDER",
            encodeURIComponent(row.tool_number),
          );
          window.location.href = href;
        },
      },
    ],
  });

  $.get(`${window.location.pathname}?ajax=1`, (r) => table.setData(r.rows));

  let redrawTimer = null;
  function scheduleTableRedraw() {
    if (redrawTimer) clearTimeout(redrawTimer);
    redrawTimer = setTimeout(function () {
      redrawTimer = null;
      try {
        table.redraw(true);
      } catch (e) {
        /* ignore */
      }
    }, 200);
  }
  window.addEventListener("resize", scheduleTableRedraw);
  document.querySelectorAll('[data-toggle="sidebar"]').forEach(function (btn) {
    btn.addEventListener("click", scheduleTableRedraw);
  });
})();
