const _meta = document.getElementById("wipreport-meta").dataset;
const WIPREPORT_FILTER_URL = _meta.urlFilter;

$(document).ready(function () {
  function setTodayDates() {
    var today = new Date();
    var yyyy = today.getFullYear();
    var mm = String(today.getMonth() + 1).padStart(2, "0");
    var dd = String(today.getDate()).padStart(2, "0");
    var todayStr = yyyy + "-" + mm + "-" + dd;
    $('input[name="start_date"]').val(todayStr);
    $('input[name="end_date"]').val(todayStr);
  }

  function getTodayFileName() {
    let today = new Date().toISOString().split("T")[0];
    return today + "_Workorder_Report";
  }

  setTodayDates();

  var reportTable = $("#wipreport").DataTable({
    paging: true,
    searching: true,
    ordering: true,
    info: true,
    pageLength: 25,
    lengthMenu: [10, 25, 50, 100],
    language: {
      emptyTable: "No data found",
    },
  });

  function createExportReport() {
    var report = document.getElementById("report-section").cloneNode(true);
    var reportTableElement = report.querySelector("#wipreport");
    var rows = reportTable
      .rows({ search: "applied", order: "applied" })
      .nodes()
      .toArray();
    var tbody = reportTableElement.tBodies[0];
    tbody.replaceChildren();

    if (rows.length) {
      rows.forEach(function (row) {
        tbody.appendChild(row.cloneNode(true));
      });
    } else {
      var emptyRow = tbody.insertRow();
      var emptyCell = emptyRow.insertCell();
      emptyCell.colSpan = 11;
      emptyCell.textContent = "No data found";
    }

    var tableWrapper = reportTableElement.closest(
      ".dt-container, .dataTables_wrapper",
    );
    if (tableWrapper) {
      tableWrapper.replaceWith(reportTableElement);
    }

    report
      .querySelectorAll(
        ".dt-search, .dt-length, .dt-info, .dt-paging, .dataTables_filter, .dataTables_length, .dataTables_info, .dataTables_paginate",
      )
      .forEach(function (element) {
        element.remove();
      });

    return report;
  }

  async function loadLogoDataUrl(url) {
    var response = await fetch(url);
    if (!response.ok) {
      throw new Error("Unable to load report logo.");
    }

    var blob = await response.blob();
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () {
        resolve(reader.result);
      };
      reader.onerror = function () {
        reject(new Error("Unable to read report logo."));
      };
      reader.readAsDataURL(blob);
    });
  }

  async function exportPdf() {
    var rows = reportTable
      .rows({ search: "applied", order: "applied" })
      .data()
      .toArray();
    if (!rows.length) {
      alert("No data to export.");
      return;
    }

    if (
      !window.jspdf ||
      typeof window.jspdf.jsPDF !== "function" ||
      typeof window.jspdf.jsPDF.API.autoTable !== "function"
    ) {
      alert("PDF export unavailable.");
      return;
    }

    try {
      var pdfHead = Array.from(
        document.querySelectorAll("#wipreport thead th"),
        function (header) {
          return header.textContent.trim();
        },
      );
      var pdfBody = rows.map(function (row) {
        return Array.from(row, function (value) {
          return value == null ? "" : String(value);
        });
      });
      var logos = await Promise.all([
        loadLogoDataUrl(_meta.logoLeft),
        loadLogoDataUrl(_meta.logoRight),
      ]);
      var jsPDF = window.jspdf.jsPDF;
      var doc = new jsPDF({
        orientation: "landscape",
        unit: "pt",
        format: "a4",
      });
      var pageWidth = doc.internal.pageSize.getWidth();
      var logoWidth = 55;
      var logoHeight = 22;
      var logoTop = 8;

      function drawHeader() {
        doc.addImage(logos[0], "PNG", 20, logoTop, logoWidth, logoHeight);
        doc.addImage(
          logos[1],
          "PNG",
          pageWidth - logoWidth - 20,
          logoTop,
          logoWidth,
          logoHeight,
        );
        doc.setFontSize(13);
        doc.setFont("helvetica", "bold");
        doc.setTextColor(39, 55, 111);
        doc.text(
          "WORK ORDER REPORT",
          pageWidth / 2,
          logoTop + logoHeight / 2 + 3,
          {
            align: "center",
          },
        );
        doc.setFontSize(8);
        doc.setFont("helvetica", "normal");
        doc.setTextColor(100);
        doc.text(
          "Generated: " +
            new Date().toLocaleString("en-IN", {
              timeZone: "Asia/Kolkata",
            }),
          pageWidth / 2,
          logoTop + logoHeight + 8,
          { align: "center" },
        );
        doc.setDrawColor(39, 55, 111);
        doc.setLineWidth(0.5);
        doc.line(
          20,
          logoTop + logoHeight + 14,
          pageWidth - 20,
          logoTop + logoHeight + 14,
        );
      }

      drawHeader();
      doc.autoTable({
        startY: logoTop + logoHeight + 18,
        head: [pdfHead],
        body: pdfBody,
        theme: "grid",
        styles: { fontSize: 5.5, cellPadding: 2, halign: "center" },
        headStyles: {
          fillColor: [145, 22, 22],
          textColor: 255,
          fontStyle: "bold",
          halign: "center",
        },
        columnStyles: {
          3: { cellWidth: 130 },
        },
        alternateRowStyles: { fillColor: [245, 247, 250] },
        didDrawPage: function () {
          if (doc.internal.getCurrentPageInfo().pageNumber > 1) {
            drawHeader();
          }
          doc.setFontSize(7);
          doc.setTextColor(150);
          doc.text(
            "Page " +
              doc.internal.getCurrentPageInfo().pageNumber +
              " of " +
              doc.internal.getNumberOfPages(),
            pageWidth / 2,
            doc.internal.pageSize.getHeight() - 10,
            { align: "center" },
          );
        },
        margin: {
          left: 20,
          right: 20,
          top: logoTop + logoHeight + 18,
        },
      });

      doc.save(getTodayFileName() + ".pdf");
    } catch (error) {
      console.error("Work order PDF export failed:", error);
      alert("Unable to create PDF. Please try again.");
    }
  }

  var loadTimer = null;
  var loadStartedAt = 0;

  function startLoadTimer() {
    stopLoadTimer();
    loadStartedAt = Date.now();
    $("#loading-seconds").text("0");
    $("#loading").removeClass("d-none");
    loadTimer = setInterval(function () {
      var secs = Math.floor((Date.now() - loadStartedAt) / 1000);
      $("#loading-seconds").text(secs);
    }, 250);
  }

  function stopLoadTimer() {
    if (loadTimer) {
      clearInterval(loadTimer);
      loadTimer = null;
    }
    $("#loading").addClass("d-none");
  }

  $("#filterBtn").click(function () {
    var formData = $("#filterForm").serialize();
    startLoadTimer();
    $.ajax({
      url: WIPREPORT_FILTER_URL,
      type: "POST",
      data: formData,
      dataType: "json",
      headers: {
        "X-CSRFToken": getCSRFToken(),
      },
      success: function (data) {
        var rows = data.wipreport.map(function (item) {
          return [
            item.timestamp?.substring(0, 10) || "-",
            item.shift || "-",
            item.machine_id || "-",
            item.machine_description || "-",
            item.work_order || "-",
            item.woqty || 0,
            item.ok_qty || 0,
            item.rejected_count || 0,
            item.start_time || "-",
            item.completed_time || "-",
            item.time_difference || "-",
          ];
        });
        reportTable.clear();
        reportTable.rows.add(rows).draw();
        $("#total-count").text("Total Count: " + (data.total_count || 0));
      },
      complete: function () {
        stopLoadTimer();
      },
      error: function () {
        alert("Error occurred while loading data.");
      },
    });
  });

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    reportTable.search("").draw();
    setTodayDates();
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    var table = createExportReport().querySelector("#wipreport");
    var wb = XLSX.utils.table_to_book(table, { sheet: "Workorder Report" });
    XLSX.writeFile(wb, getTodayFileName() + ".xlsx");
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();
    exportPdf();
  });
});
