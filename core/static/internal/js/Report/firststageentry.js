const _meta = document.getElementById("wipreport-meta").dataset;

const WIPREPORT_FILTER_URL = _meta.urlFilter;

$(document).ready(function () {
  var reportColumns = [
    { title: "Date", field: "date", minWidth: 105 },
    { title: "Machine ID", field: "machine_id", minWidth: 110 },
    { title: "Work Order", field: "work_order", minWidth: 130 },
    { title: "Status", field: "work_order_status", minWidth: 100 },
    { title: "Coil No", field: "coil_no", minWidth: 110 },
    { title: "Coil Changed", field: "coil_changed", minWidth: 110 },
    { title: "Changed Coil", field: "changed_coil", minWidth: 110 },
    { title: "Tool ID", field: "tool_id", minWidth: 100 },
    { title: "Production Qty", field: "work_order_count", minWidth: 115 },
    { title: "Lot Qty", field: "lot_qty", minWidth: 90 },
    { title: "Time", field: "completed_time", minWidth: 110 },
  ];
  var reportTable = new Tabulator("#wipreport", {
    layout: "fitColumns",
    pagination: "local",
    paginationSize: 25,
    paginationSizeSelector: [10, 25, 50, 100],
    placeholder: "No data found",
    columns: reportColumns.map(function (column) {
      return Object.assign(
        {
          headerHozAlign: "center",
          hozAlign: "center",
          headerSort: true,
        },
        column,
      );
    }),
  });

  function getActiveRows() {
    return reportTable.getData("active");
  }

  function createExportTable(rows) {
    var table = document.createElement("table");
    table.id = "wipreport";
    table.className = "table table-bordered mb-0";
    var thead = table.createTHead();
    var headerRow = thead.insertRow();
    reportColumns.forEach(function (column) {
      var header = document.createElement("th");
      header.textContent = column.title;
      headerRow.appendChild(header);
    });

    var tbody = table.createTBody();
    rows.forEach(function (rowData) {
      var row = tbody.insertRow();
      reportColumns.forEach(function (column) {
        var cell = row.insertCell();
        var value = rowData[column.field];
        cell.textContent = value === null || value === undefined ? "-" : value;
      });
    });
    return table;
  }

  // =========================================================
  // SET TODAY DATE
  // =========================================================

  function setTodayDates() {
    var today = new Date();

    var yyyy = today.getFullYear();

    var mm = String(today.getMonth() + 1).padStart(2, "0");

    var dd = String(today.getDate()).padStart(2, "0");

    var todayStr = yyyy + "-" + mm + "-" + dd;

    $('input[name="start_date"]').val(todayStr);

    $('input[name="end_date"]').val(todayStr);
  }

  // =========================================================
  // EXCEL / PDF FILE NAME
  // =========================================================

  function getTodayFileName() {
    let today = new Date().toISOString().split("T")[0];

    return today + "_FirstStageReport";
  }

  // =========================================================
  // INITIAL DATE
  // =========================================================

  setTodayDates();

  // =========================================================
  // LOADING TIMER
  // =========================================================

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

  // =========================================================
  // FILTER
  // =========================================================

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

      // =================================================
      // SUCCESS
      // =================================================

      success: function (data) {
        var rows = Array.isArray(data.wipreport)
          ? data.wipreport.map(function (item) {
              return {
                date: item.timestamp ? item.timestamp.substring(0, 10) : "-",
                machine_id: item.machine_id || "-",
                work_order: item.work_order || "-",
                work_order_status: item.work_order_status || "-",
                coil_no: item.coil_no || "-",
                coil_changed: item.coil_changed || "-",
                changed_coil: item.changed_coil || "-",
                tool_id: item.tool_id || "-",
                work_order_count: item.work_order_count || 0,
                lot_qty: item.lot_qty || 0,
                completed_time: item.completed_time || "-",
              };
            })
          : [];
        reportTable.setData(rows);

        // =================================================
        // TOTAL COUNT
        // =================================================

        $("#total-count").text("Total Count: " + (data.total_count || 0));
      },

      // =================================================
      // COMPLETE
      // =================================================

      complete: function () {
        stopLoadTimer();
      },

      // =================================================
      // ERROR
      // =================================================

      error: function (xhr, status, error) {
        console.error("WIP Report Error:", error);
        reportTable.clearData();
        alert("Error occurred while loading data.");
      },
    });
  });

  // =========================================================
  // CLEAR
  // =========================================================

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();

    setTodayDates();

    $("#filterBtn").click();
  });

  // =========================================================
  // EXCEL DOWNLOAD
  // =========================================================

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    var table = createExportTable(getActiveRows());
    var wb = XLSX.utils.table_to_book(table, {
      sheet: "Workorder Report",
    });

    XLSX.writeFile(wb, getTodayFileName() + ".xlsx");
  });

  // =========================================================
  // PDF DOWNLOAD
  // =========================================================

  $("#generatePdf").click(function (e) {
    e.preventDefault();
    var element = document.getElementById("report-section").cloneNode(true);
    var tableHost = element.querySelector("#wipreport");
    if (!tableHost) {
      alert("Unable to prepare report for PDF.");
      return;
    }
    tableHost.replaceWith(createExportTable(getActiveRows()));
    element.style.cssText =
      "box-sizing:border-box;width:100%;padding:16px;background:#fff;";
    document.body.appendChild(element);

    var opt = {
      margin: 0.5,

      filename: getTodayFileName() + ".pdf",

      image: {
        type: "jpeg",

        quality: 0.98,
      },

      html2canvas: {
        scale: 2,
      },

      jsPDF: {
        unit: "in",

        format: "a4",

        orientation: "landscape",
      },
    };

    html2pdf()
      .from(element)
      .set(opt)
      .save()
      .then(function () {
        element.remove();
      })
      .catch(function (error) {
        element.remove();
        console.error("First Stage PDF export failed:", error);
        alert("Unable to create PDF. Please try again.");
      });
  });

  // =========================================================
  // INITIAL LOAD
  // =========================================================

  $("#filterBtn").trigger("click");
});
