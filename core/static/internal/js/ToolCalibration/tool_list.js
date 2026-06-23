(function () {
  const meta = document.getElementById("tool-list-meta")?.dataset || {};
  const userRole = meta.userRole || "";
  const isReadonlyView = meta.readonlyView === "true";
  const urlListAjaxBase = meta.urlToolFixtureListAjax || "";
  const urlEditTpl = meta.urlEditToolTpl || "";
  const urlEntryTpl = meta.urlToolEntryTpl || "";
  const urlCalibrateTpl = meta.urlToolCalibrateTpl || "";
  const urlHistoryTpl = meta.urlToolHistoryTpl || "";

  const table = new Tabulator("#toolTable", {
    // Virtual + ResizeObserver + fitColumns can thrash/freeze when sidebar width changes.
    renderVertical: "basic",
    autoResize: false,
    layout: "fitColumns",
    pagination: "local",
    paginationSize: 10,
    placeholder: "No Tools Found",

    columns: [
      { title: "Type", field: "type" },
      { title: "Process", field: "process" },
      { title: "Tool No", field: "tool_number" },
      { title: "Part No", field: "part_no" },
      {
        title: "Issued To",
        field: "issued_to",
        hozAlign: "center",
        formatter: function (cell) {
          const row = cell.getRow().getData();

          const issuedTo = (row.issued_to || "").toUpperCase();
          const vendor = (row.vendor_name || "").trim();

          if (issuedTo === "VENDOR") {
            return vendor
              ? `<span class="badge bg-warning text-dark">VENDOR (${vendor})</span>`
              : `<span class="badge bg-warning text-dark">VENDOR</span>`;
          }

          return `<span class="badge bg-info">INHOUSE</span>`;
        },
      },
      {
        title: "Last Calibration",
        field: "last_calibration_date",
        formatter: (cell) => {
          const val = cell.getValue();
          if (!val) return "-";
          return new Date(val).toLocaleDateString("en-IN");
        },
      },

      { title: "Calib Months", field: "calibration_months" },
      {
        title: "Next Calibration",
        field: "next_calibration_date",
        formatter: (cell) => {
          const val = cell.getValue();
          if (!val) return "-";
          return new Date(val).toLocaleDateString("en-IN");
        },
      },
      { title: "Calib Qty", field: "calibration_qty" },
      {
        title: "Balance Qty",
        field: "balance_qty",
        hozAlign: "center",
        formatter: (cell) => {
          const val = cell.getValue();
          if (val === null || val === undefined) return "-";

          if (val <= 0) {
            return `<span class="badge bg-danger">0</span>`;
          }
          if (val <= 50) {
            return `<span class="badge bg-warning text-dark">${val}</span>`;
          }
          return `<span class="badge bg-success">${val}</span>`;
        },
      },

      {
        title: "Status",
        field: "status",
        hozAlign: "center",
        formatter: (cell) => {
          const val = cell.getValue();

          if (val === "Overdue") {
            return `<span class="badge bg-danger">Overdue</span>`;
          }
          if (val === "Due Soon") {
            return `<span class="badge bg-warning text-dark">Due Soon</span>`;
          }
          return `<span class="badge bg-success">Scheduled</span>`;
        },
      },

      {
        title: "Photo",
        field: "photo",
        hozAlign: "center",
        formatter: (cell) => {
          const url = cell.getValue();
          if (!url) return "-";
          return `<a href="${url}" target="_blank" class="btn btn-sm btn-secondary"><i class="fa fa-eye" aria-hidden="true"></i> View</a>`;
        },
      },

      {
        title: "Checklist",
        field: "checklist_file",
        hozAlign: "center",
        formatter: (cell) => {
          const url = cell.getValue();
          if (!url) return "-";
          return `<a href="${url}" target="_blank" class="btn btn-sm btn-danger"><i class="fa fa-eye" aria-hidden="true"></i> View</a>`;
        },
      },
      {
        title: "Actions",
        hozAlign: "center",
        headerSort: false,
        width: 320,
        formatter: function () {
          const showEdit =
            !isReadonlyView && (userRole === "2" || userRole === "8");
          const showMutating = !isReadonlyView;

          return `
                        <div class="d-flex gap-1 justify-content-center">
                            ${
                              showEdit
                                ? `
                                // <button class="btn btn-sm btn-outline-warning fw-bold action-edit">
                                //     Edit
                                // </button>
                            `
                                : ""
                            }

                            ${
                              showMutating
                                ? `
                            <button class="btn btn-sm btn-outline-primary fw-bold action-entry">
                                Entry
                            </button>

                            <button class="btn btn-sm btn-outline-success fw-bold action-calibrate">
                                Calibrate
                            </button>
                            `
                                : ""
                            }

                            <button class="btn btn-sm btn-outline-info fw-bold action-history">
                                History
                            </button>
                        </div>
                    `;
        },
        cellClick: function (e, cell) {
          const row = cell.getRow().getData();
          const tn = encodeURIComponent(row.tool_number || "");

          if (e.target.classList.contains("action-edit")) {
            window.location.href = urlEditTpl.replace(
              "__ID__",
              encodeURIComponent(String(row._id || "")),
            );
          }

          if (e.target.classList.contains("action-entry")) {
            window.location.href = urlEntryTpl.replace("__TOOL__", tn);
          }

          if (e.target.classList.contains("action-calibrate")) {
            window.location.href = urlCalibrateTpl.replace("__TOOL__", tn);
          }

          if (e.target.classList.contains("action-history")) {
            window.location.href = urlHistoryTpl.replace("__TOOL__", tn);
          }
        },
      },
    ],
  });

  function loadData(params = {}) {
    let url = urlListAjaxBase;
    const query = new URLSearchParams(params).toString();
    if (query) url += "&" + query;

    $.ajax({
      url,
      type: "GET",
      success: function (resp) {
        table.setData(resp.rows);
      },
      error: function () {
        alert("Failed to load tool master data");
      },
    });
  }

  $("#filter_btn").click(function () {
    const params = {
      start_date: $("#start_date").val(),
      end_date: $("#end_date").val(),
      type: $("#type_filter").val(),
      status: $("#status_filter").val(),
      part: $("#part_filter").val(),
      issued: $("#issued_filter").val(),
    };
    loadData(params);
  });

  $("#clear_btn").click(function () {
    $("#start_date").val("");
    $("#end_date").val("");
    $("#type_filter").val("");
    $("#status_filter").val("");
    $("#part_filter").val("");
    $("#issued_filter").val("");
    loadData();
  });

  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.has("status")) {
    $("#status_filter").val(urlParams.get("status"));
    loadData({ status: urlParams.get("status") });
  } else {
    loadData();
  }

  let redrawTimer = null;
  function scheduleTableRedraw() {
    if (redrawTimer) {
      clearTimeout(redrawTimer);
    }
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

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    table.download("xlsx", "Tool_Fixture_Master.xlsx", {
      sheetName: "Tool / Fixture Master",
    });
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();
    table.download("pdf", "Tool_Fixture_Master.pdf", {
      orientation: "landscape",
      title: "Tool / Fixture Master List",
      autoTable: {
        margin: { top: 20 },
        styles: { fontSize: 8 },
        headStyles: {
          fillColor: [39, 55, 111],
          textColor: 255,
        },
      },
    });
  });

  $("#searchBox").on("keyup", function () {
    const searchTerm = $(this).val().toLowerCase();

    if (searchTerm === "") {
      table.clearFilter();
    } else {
      table.setFilter(function (data) {
        return (
          (data.type &&
            data.type.toString().toLowerCase().includes(searchTerm)) ||
          (data.process &&
            data.process.toString().toLowerCase().includes(searchTerm)) ||
          (data.tool_number &&
            data.tool_number.toString().toLowerCase().includes(searchTerm)) ||
          (data.part_no &&
            data.part_no.toString().toLowerCase().includes(searchTerm)) ||
          (data.issued_to &&
            data.issued_to.toString().toLowerCase().includes(searchTerm)) ||
          (data.vendor_name &&
            data.vendor_name.toString().toLowerCase().includes(searchTerm)) ||
          (data.status &&
            data.status.toString().toLowerCase().includes(searchTerm)) ||
          (data.calibration_months &&
            data.calibration_months
              .toString()
              .toLowerCase()
              .includes(searchTerm)) ||
          (data.calibration_qty &&
            data.calibration_qty
              .toString()
              .toLowerCase()
              .includes(searchTerm)) ||
          (data.balance_qty &&
            data.balance_qty.toString().toLowerCase().includes(searchTerm))
        );
      });
    }
  });
})();
