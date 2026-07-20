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
        var tableBody = $("#wipreport tbody");
        tableBody.empty();
        if (data.wipreport.length === 0) {
          tableBody.append(
            '<tr><td colspan="8" class="text-center">No data found</td></tr>',
          );
        } else {
          $.each(data.wipreport, function (index, item) {
            var row = `
                                <tr>
                                    <td>${item.timestamp?.substring(0, 10) || "-"}</td>
                                    <td>${item.shift || "-"}</td>
                                    <td>${item.machine_id || "-"}</td>
                                    <td>${item.machine_description || "-"}</td>
                                    <td>${item.work_order || "-"}</td>
                                    <td>${item.work_order_count || 0}</td>
                                    <td>${item.ok_qty || 0}</td>
                                    <td>${item.rejected_count || 0}</td>
                                    <td>${item.start_time || "-"}</td>
                                    <td>${item.completed_time || "-"}</td>
                                    <td>${item.time_difference || "-"}</td>
                                </tr>`;
            tableBody.append(row);
          });
        }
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
    setTodayDates();
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    var table = document.getElementById("wipreport");
    var wb = XLSX.utils.table_to_book(table, { sheet: "Workorder Report" });
    XLSX.writeFile(wb, getTodayFileName() + ".xlsx");
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();
    var element = document.getElementById("report-section");
    var opt = {
      margin: 0.5,
      filename: getTodayFileName() + ".pdf",
      image: { type: "jpeg", quality: 0.98 },
      html2canvas: { scale: 2 },
      jsPDF: { unit: "in", format: "a4", orientation: "landscape" },
    };
    html2pdf().from(element).set(opt).save();
  });
});
