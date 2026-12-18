(function () {
  const meta = document.getElementById("view-all-calibrations-meta")?.dataset;
  const userRole = meta?.userRole || "";
  const urlApproveCalibration = meta?.urlApproveCalibration || "";
  const csrfToken = meta?.csrfToken || "";

  const table = new Tabulator("#historyTable", {
    renderVertical: "basic",
    autoResize: false,
    layout: "fitColumns",
    index: "id",
    placeholder: "No Records",

    pagination: "local",
    paginationSize: 10,
    columns: [
      { title: "Calibration Date", field: "calibration_date" },
      { title: "Service By", field: "service_by" },
      { title: "Issued Location", field: "issued_location" },
      { title: "Duration (min)", field: "duration" },
      { title: "Status", field: "status" },
      {
        title: "Approved By",
        field: "approved_by",
        formatter: (c) => c.getValue() || "-",
      },
      {
        title: "File",
        field: "file",
        formatter: (c) =>
          c.getValue()
            ? `<a href="${c.getValue()}" target="_blank"
                         class="btn btn-sm btn-secondary">View</a>`
            : "-",
      },
      {
        title: "Action",
        hozAlign: "center",
        formatter: function (cell) {
          const d = cell.getRow().getData();

          const approvedBy =
            typeof d.approved_by === "string" &&
            d.approved_by.trim().length > 0;

          const allowedRoles = ["2", "8"];
          const isAllowed = allowedRoles.includes(userRole);

          if (approvedBy) {
            return `<span class="badge bg-success">Approved</span>`;
          }

          if (isAllowed) {
            return `
                            <button class="btn btn-sm btn-success approve-btn">
                                Approve
                            </button>
                        `;
          }

          return "";
        },
        cellClick: function (e, cell) {
          if (!e.target.classList.contains("approve-btn")) return;

          const row = cell.getRow();
          const rowData = row.getData();

          Swal.fire({
            title: "Approve Calibration?",
            text: "This action cannot be undone",
            icon: "warning",
            showCancelButton: true,
            confirmButtonText: "Yes, Approve",
            confirmButtonColor: "#198754",
          }).then((result) => {
            if (!result.isConfirmed) return;

            fetch(urlApproveCalibration, {
              method: "POST",
              credentials: "same-origin",
              headers: {
                "X-CSRFToken": csrfToken,
                "Content-Type": "application/x-www-form-urlencoded",
              },
              body: `id=${encodeURIComponent(rowData.id)}`,
            })
              .then((r) => r.json())
              .then((resp) => {
                if (resp.status === "success") {
                  row.update({ approved_by: resp.approved_by });
                  row.getTable().redraw(true);
                } else {
                  Swal.fire("Error", resp.msg, "error");
                }
              });
          });
        },
      },
    ],
  });

  $.get(`${window.location.pathname}?ajax=1`, (r) => table.setData(r.rows));

  let vaRedrawTimer = null;
  function vaScheduleRedraw() {
    if (vaRedrawTimer) clearTimeout(vaRedrawTimer);
    vaRedrawTimer = setTimeout(function () {
      vaRedrawTimer = null;
      try {
        table.redraw(true);
      } catch (e) {
        /* ignore */
      }
    }, 200);
  }
  window.addEventListener("resize", vaScheduleRedraw);
  document.querySelectorAll('[data-toggle="sidebar"]').forEach(function (btn) {
    btn.addEventListener("click", vaScheduleRedraw);
  });
})();
