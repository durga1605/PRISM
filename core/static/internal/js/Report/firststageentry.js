const _meta = document.getElementById("wipreport-meta").dataset;

const WIPREPORT_FILTER_URL = _meta.urlFilter;

$(document).ready(function () {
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
        var tableBody = $("#wipreport tbody");

        tableBody.empty();

        // =============================================
        // NO DATA
        // =============================================

        if (!data.wipreport || data.wipreport.length === 0) {
          tableBody.append(`
                        <tr>
                            <td colspan="11"
                                class="text-center">
                                No data found
                            </td>
                        </tr>
                    `);
        }

        // =============================================
        // DATA AVAILABLE
        // =============================================
        else {
          $.each(data.wipreport, function (_, item) {
            var date = item.timestamp ? item.timestamp.substring(0, 10) : "-";
            tableBody.append(`
              <tr>
                <td>${escapeHtml(date)}</td>
                <td>${escapeHtml(item.machine_id || "-")}</td>
                <td>${escapeHtml(item.work_order || "-")}</td>
                <td>${escapeHtml(item.work_order_status || "-")}</td>
                <td>${escapeHtml(item.coil_no || "-")}</td>
                <td>${escapeHtml(item.coil_changed || "-")}</td>
                <td>${escapeHtml(item.changed_coil || "-")}</td>
                <td>${escapeHtml(item.tool_id || "-")}</td>
                <td>${escapeHtml(item.work_order_count || 0)}</td>
                <td>${escapeHtml(item.lot_qty || 0)}</td>
                <td>${escapeHtml(item.completed_time || "-")}</td>
              </tr>
            `);
          });
        }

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

    var table = document.getElementById("wipreport");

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

    var element = document.getElementById("report-section");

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

    html2pdf().from(element).set(opt).save();
  });

  // =========================================================
  // HTML ESCAPE
  // Prevent HTML injection from database values
  // =========================================================

  function escapeHtml(value) {
    if (value === null || value === undefined) {
      return "-";
    }

    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // =========================================================
  // INITIAL LOAD
  // =========================================================

  $("#filterBtn").trigger("click");
});
