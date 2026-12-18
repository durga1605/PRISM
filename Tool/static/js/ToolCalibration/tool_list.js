(function () {
  const meta = document.getElementById("tool-list-meta")?.dataset || {};
  const logoLeftUrl = meta.logoLeft || "";
  const logoRightUrl = meta.logoRight || "";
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

  const setExcelLoading = (visible) => {
    const overlay = document.getElementById("excel-loading-overlay");
    if (!overlay) return;
    overlay.classList.toggle("d-none", !visible);
  };

  const loadLogo = (url) =>
    new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = function () {
        const canvas = document.createElement("canvas");
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext("2d");
        if (!context) {
          reject(new Error("Could not prepare report logo."));
          return;
        }
        context.drawImage(image, 0, 0);
        resolve(canvas.toDataURL("image/png"));
      };
      image.onerror = function () {
        reject(new Error("Could not load report logo: " + url));
      };
      image.src = url;
    });
  let pdfLogos = null;

  const drawPdfPageHeader = (doc) => {
    const pageWidth = doc.internal.pageSize.getWidth();
    doc.addImage(pdfLogos[0], "PNG", 14, 5, 42, 12);
    doc.addImage(pdfLogos[1], "PNG", pageWidth - 56, 5, 42, 12);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(13);
    doc.setTextColor(39, 55, 111);
    doc.text("TOOL / FIXTURE MASTER REPORT", pageWidth / 2, 12, {
      align: "center",
    });
    doc.setFont("helvetica", "normal");
    doc.setFontSize(7);
    doc.setTextColor(100);
    doc.text(
      `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
      pageWidth / 2,
      20,
      { align: "center" },
    );
    doc.setDrawColor(39, 55, 111);
    doc.setLineWidth(0.5);
    doc.line(14, 24, pageWidth - 14, 24);
  };

  $("#generateExcel").click(async function (e) {
    e.preventDefault();
    const $btn = $(this);
    const rows = table.getData();
    if (!rows || !rows.length) {
      alert("No data available to export.");
      return;
    }

    if (typeof XLSX === "undefined") {
      alert("Excel export is unavailable. Missing XLSX library.");
      return;
    }

    try {
      setExcelLoading(true);
      $btn.prop("disabled", true);
      const workbook = XLSX.utils.book_new();

      const masterHeaders = [
        "Type",
        "Process",
        "Tool No",
        "Part No",
        "Issued To",
        "Last Calibration",
        "Calib Months",
        "Next Calibration",
        "Calib Qty",
        "Balance Qty",
        "Status",
      ];
      const masterData = [masterHeaders].concat(rows.map(formatToolMasterRow));
      const masterSheet = XLSX.utils.aoa_to_sheet(masterData);
      XLSX.utils.book_append_sheet(workbook, masterSheet, "Tool Master");

      const productionHeaders = [
        "Tool No",
        "Production Qty",
        "Production Date",
        "Saved At",
      ];
      const calibrationHeaders = [
        "Tool No",
        "Calibration Date",
        "Service By",
        "Issued Location",
        "Status",
        "Duration (min)",
        "Approved By",
        "Saved At",
      ];

      const productionRows = await Promise.all(
        rows.map((row) => fetchHistoryRows(row.tool_number, "production")),
      );
      const calibrationRows = await Promise.all(
        rows.map((row) => fetchHistoryRows(row.tool_number, "calibration")),
      );

      const productionData = [productionHeaders];
      const calibrationData = [calibrationHeaders];

      productionRows.forEach((toolRows) => {
        (toolRows || []).forEach((r) => {
          productionData.push([
            r.tool_number || "-",
            r.qty == null ? "-" : r.qty,
            r.date || "-",
            r.created_at || "-",
          ]);
        });
      });

      calibrationRows.forEach((toolRows) => {
        (toolRows || []).forEach((r) => {
          calibrationData.push([
            r.tool_number || "-",
            r.calibration_date || "-",
            r.service_by || "-",
            r.issued_location || "-",
            r.status || "-",
            r.duration_minutes == null ? "-" : r.duration_minutes,
            r.approved_by || "-",
            r.created_at || "-",
          ]);
        });
      });

      const productionSheet = XLSX.utils.aoa_to_sheet(productionData);
      const calibrationSheet = XLSX.utils.aoa_to_sheet(calibrationData);
      XLSX.utils.book_append_sheet(
        workbook,
        productionSheet,
        "Production History",
      );
      XLSX.utils.book_append_sheet(
        workbook,
        calibrationSheet,
        "Calibration History",
      );

      XLSX.writeFile(workbook, "Tool_Fixture_Master_With_History.xlsx");
    } catch (error) {
      console.error("Excel export failed", error);
      alert("Failed to generate Excel file. Please try again.");
    } finally {
      setExcelLoading(false);
      $btn.prop("disabled", false);
    }
  });

  const buildPdfTable = (doc, startY, headers, rows, options = {}) => {
    doc.autoTable(
      Object.assign(
        {
          startY,
          head: [headers],
          body: rows,
          theme: "grid",
          styles: { fontSize: 8, cellPadding: 2 },
          headStyles: { fillColor: [145, 22, 22], textColor: 255 },
          alternateRowStyles: { fillColor: [245, 247, 250] },
          margin: { left: 14, right: 14, top: 28, bottom: 18 },
          didDrawPage: function (data) {
            drawPdfPageHeader(data.doc);
          },
        },
        options,
      ),
    );
    return doc.lastAutoTable.finalY || startY;
  };

  const getHistoryUrl = (toolNumber, mode) => {
    return (
      urlHistoryTpl.replace("__TOOL__", encodeURIComponent(toolNumber)) +
      "?ajax=1&mode=" +
      encodeURIComponent(mode)
    );
  };

  const fetchHistoryRows = (toolNumber, mode) => {
    return new Promise((resolve) => {
      const url = getHistoryUrl(toolNumber, mode);
      $.ajax({
        url,
        method: "GET",
        cache: false,
        success: function (resp) {
          resolve(resp.rows || []);
        },
        error: function () {
          resolve([]);
        },
      });
    });
  };

  const formatToolMasterRow = (row) => [
    row.type || "-",
    row.process || "-",
    row.tool_number || "-",
    row.part_no || "-",
    row.issued_to || "-",
    row.last_calibration_date || "-",
    row.calibration_months == null ? "-" : row.calibration_months,
    row.next_calibration_date || "-",
    row.calibration_qty == null ? "-" : row.calibration_qty,
    row.balance_qty == null ? "-" : row.balance_qty,
    row.status || "-",
  ];

  $("#generatePdf").click(async function (e) {
    e.preventDefault();

    const rows = table.getData();
    if (!rows || !rows.length) {
      alert("No data available to export.");
      return;
    }

    try {
      pdfLogos = await Promise.all([
        loadLogo(logoLeftUrl),
        loadLogo(logoRightUrl),
      ]);
    } catch (error) {
      console.error("Tool PDF logo load failed:", error);
      alert("Could not load report logos.");
      return;
    }

    const doc = new jsPDF({ orientation: "landscape" });

    const masterHeaders = [
      "Type",
      "Process",
      "Tool No",
      "Part No",
      "Issued To",
      "Last Calibration",
      "Calib Months",
      "Next Calibration",
      "Calib Qty",
      "Balance Qty",
      "Status",
    ];

    const masterRows = rows.map(formatToolMasterRow);
    let nextY = buildPdfTable(doc, 28, masterHeaders, masterRows, {
      styles: { fontSize: 7, cellPadding: 2 },
    });

    for (let i = 0; i < rows.length; i++) {
      const toolNumber = rows[i].tool_number;
      if (!toolNumber) continue;

      const productionRows = await fetchHistoryRows(toolNumber, "production");
      const calibrationRows = await fetchHistoryRows(toolNumber, "calibration");

      const headerTextY = nextY + 12;
      if (headerTextY > 185) {
        doc.addPage();
        nextY = 28;
      } else {
        nextY = headerTextY;
      }

      doc.setFontSize(11);
      doc.text(`Production History — ${toolNumber}`, 14, nextY);
      nextY += 6;

      const productionHeaders = [
        "S.No",
        "Tool No",
        "Production Qty",
        "Production Date",
        "Saved At",
      ];
      const productionBody = productionRows.map((r, idx) => [
        idx + 1,
        r.tool_number || "-",
        r.qty == null ? "-" : r.qty,
        r.date || "-",
        r.created_at || "-",
      ]);

      nextY =
        buildPdfTable(doc, nextY, productionHeaders, productionBody, {
          styles: { fontSize: 7, cellPadding: 2 },
        }) + 8;

      doc.setFontSize(11);
      doc.text(`Calibration History — ${toolNumber}`, 14, nextY);
      nextY += 6;

      const calibrationHeaders = [
        "S.No",
        "Tool No",
        "Calibration Date",
        "Service By",
        "Issued Location",
        "Status",
        "Duration (min)",
        "Approved By",
        "Saved At",
      ];
      const calibrationBody = calibrationRows.map((r, idx) => [
        idx + 1,
        r.tool_number || "-",
        r.calibration_date || "-",
        r.service_by || "-",
        r.issued_location || "-",
        r.status || "-",
        r.duration_minutes == null ? "-" : r.duration_minutes,
        r.approved_by || "-",
        r.created_at || "-",
      ]);

      nextY =
        buildPdfTable(doc, nextY, calibrationHeaders, calibrationBody, {
          styles: { fontSize: 7, cellPadding: 2 },
        }) + 12;
    }

    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    const pageCount = doc.internal.getNumberOfPages();
    for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
      doc.setPage(pageNumber);
      doc.setDrawColor(39, 55, 111);
      doc.setLineWidth(0.3);
      doc.line(14, pageHeight - 15, pageWidth - 14, pageHeight - 15);
      doc.setFont("helvetica", "normal");
      doc.setFontSize(7);
      doc.setTextColor(100);
      doc.text(
        `Page ${pageNumber} of ${pageCount}`,
        pageWidth - 14,
        pageHeight - 7,
        { align: "right" },
      );
    }
    doc.save("Tool_Fixture_Master_With_History.pdf");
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
