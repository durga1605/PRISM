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
                            <td colspan="9"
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
          /*
           * =====================================================
           * GROUP DATA BY:
           *
           *       DATE + MACHINE ID
           *
           * Work Orders will NOT be grouped.
           *
           * Example:
           *
           * 2026-09-30 | AST00172 | WO1
           * 2026-09-30 | AST00172 | WO2
           * 2026-09-30 | AST00172 | WO3
           *
           * Will become:
           *
           * Date rowspan = 3
           * Machine rowspan = 3
           *
           * WO1
           * WO2
           * WO3
           * =====================================================
           */

          var groupedData = {};

          $.each(data.wipreport, function (index, item) {
            // ---------------------------------
            // DATE
            // ---------------------------------

            var date = item.timestamp ? item.timestamp.substring(0, 10) : "-";

            // ---------------------------------
            // MACHINE ID
            // ---------------------------------

            var machineId = item.machine_id || "-";

            // ---------------------------------
            // UNIQUE GROUP KEY
            // ---------------------------------

            var groupKey = date + "|" + machineId;

            // ---------------------------------
            // CREATE GROUP
            // ---------------------------------

            if (!groupedData[groupKey]) {
              groupedData[groupKey] = {
                date: date,

                machine_id: machineId,

                records: [],
              };
            }

            // ---------------------------------
            // ADD WORK ORDER
            // ---------------------------------

            groupedData[groupKey].records.push(item);
          });

          // =================================================
          // RENDER GROUPED DATA
          // =================================================

          $.each(groupedData, function (groupKey, group) {
            /*
             * Number of Work Orders
             *
             * This value becomes rowspan.
             */

            var rowCount = group.records.length;

            // =========================================
            // EACH WORK ORDER
            // =========================================

            $.each(group.records, function (index, item) {
              var row = "<tr>";

              // =================================
              // DATE + MACHINE ID
              //
              // ONLY FIRST ROW
              // =================================

              if (index === 0) {
                row += `
                                            <td
                                                rowspan="${rowCount}"
                                                class="grouped-cell"
                                            >
                                                ${escapeHtml(group.date)}
                                            </td>

                                            <td
                                                rowspan="${rowCount}"
                                                class="grouped-cell"
                                            >
                                                ${escapeHtml(group.machine_id)}
                                            </td>
                                        `;
              }

              // =================================
              // WORK ORDER
              // =================================

              row += `
                                        <td>
                                            ${escapeHtml(
                                              item.work_order || "-",
                                            )}
                                        </td>
                                    `;

              row += renderMergedCell(
                group.records,
                index,
                "work_order_status",
              );
              row += renderMergedCell(group.records, index, "coil_no");
              row += renderMergedCell(group.records, index, "tool_id");

              // =================================
              // PRODUCTION QTY
              // =================================

              row += `
                                        <td>
                                            ${item.work_order_count || 0}
                                        </td>
                                    `;

              // =================================
              // LOT QTY
              // =================================

              row += `
                                        <td>
                                            ${item.lot_qty || 0}
                                        </td>
                                    `;

              // =================================
              // TIME
              // =================================

              row += `
                                        <td>
                                            ${escapeHtml(
                                              item.completed_time || "-",
                                            )}
                                        </td>
                                    `;

              row += "</tr>";

              tableBody.append(row);
            });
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

  function renderMergedCell(records, index, key) {
    var value = records[index][key] || "-";
    var previousValue = index > 0 ? records[index - 1][key] || "-" : null;

    if (index > 0 && value === previousValue) {
      return "";
    }

    var rowspan = 1;
    for (var next = index + 1; next < records.length; next++) {
      if ((records[next][key] || "-") !== value) {
        break;
      }
      rowspan++;
    }

    return `
      <td rowspan="${rowspan}" class="grouped-cell">
        ${escapeHtml(value)}
      </td>
    `;
  }

  // =========================================================
  // INITIAL LOAD
  // =========================================================

  $("#filterBtn").trigger("click");
});
