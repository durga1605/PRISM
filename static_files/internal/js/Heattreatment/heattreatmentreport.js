const _meta = document.getElementById("heattreatment-report-meta").dataset;
const URL_FILTER = _meta.urlFilter;

function escAttr(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}

$(document).ready(function () {
  $("#filterForm .ht-no-space").on("input", function () {
    this.value = this.value.replace(/\s+/g, "");
  });

  function setTodayDate() {
    let today = new Date().toISOString().split("T")[0];
    if (!$('input[name="start_date"]').val()) {
      $('input[name="start_date"]').val(today);
      $('input[name="end_date"]').val(today);
    }
  }

  function getTodayFileName() {
    let today = new Date().toISOString().split("T")[0];
    return today + "_HeatTreatment_Report";
  }

  setTodayDate();

  $("#filterBtn").click(function (e) {
    e.preventDefault();
    let formData = $("#filterForm").serialize();
    $.ajax({
      url: URL_FILTER,
      type: "POST",
      data: formData,
      headers: { "X-CSRFToken": $("[name=csrfmiddlewaretoken]").val() },
      dataType: "json",
      beforeSend: function () {
        $("#heattable tbody").html(
          '<tr><td colspan="9" class="text-center">Loading...</td></tr>',
        );
        $("#no-records-msg").addClass("d-none");
      },
      success: function (data) {
        let tbody = $("#heattable tbody");
        tbody.empty();
        if (!data.records || data.records.length === 0) {
          $("#no-records-msg").removeClass("d-none");
          return;
        }
        $("#no-records-msg").addClass("d-none");
        $.each(data.records, function (i, rec) {
          let batchList = rec.batch_no
            .map((b) => `<li>${escAttr(b)}</li>`)
            .join("");
          let woList = rec.work_orders
            .map((w) => `<li>${escAttr(w)}</li>`)
            .join("");
          let row = `<tr>
                            <td>${i + 1}</td>
                            <td>${escAttr(rec.chargeno)}</td>
                            <td><ul class="mb-0 ps-3">${batchList}</ul></td>
                            <td>${escAttr(rec.operator_id)}</td>
                            <td>${escAttr(rec.scanned_machine)}</td>
                            <td>${escAttr(rec.process_name)}</td>
                            <td>${escAttr(rec.start_time)}</td>
                            <td>${escAttr(rec.end_time)}</td>
                            <td><ul class="mb-0 ps-3">${woList}</ul></td>
                        </tr>`;
          tbody.append(row);
        });
      },
      error: function () {
        $("#heattable tbody").html(
          '<tr><td colspan="9" class="text-center text-danger">Error loading data</td></tr>',
        );
      },
    });
  });

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    $('input[name="start_date"]').val("");
    $('input[name="end_date"]').val("");
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    let table = document.getElementById("heattable");
    if (!table) {
      alert("No data to export");
      return;
    }
    let backupHTML = table.innerHTML;
    $("#heattable tbody tr").each(function () {
      let batchCell = $(this).find("td").eq(2);
      let batchValues = [];
      batchCell.find("li").each(function () {
        batchValues.push($(this).text().trim());
      });
      batchCell.text(batchValues.join(", "));
      let woCell = $(this).find("td").eq(8);
      let woValues = [];
      woCell.find("li").each(function () {
        woValues.push($(this).text().trim());
      });
      woCell.text(woValues.join(", "));
    });
    let wb = XLSX.utils.table_to_book(table, {
      sheet: "Heat Treatment Report",
    });
    XLSX.writeFile(wb, getTodayFileName() + ".xlsx");
    table.innerHTML = backupHTML;
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    let element = document.getElementById("report-section");
    if (!element) {
      alert("No data to export");
      return;
    }

    var opt = {
      margin: 0.1,
      filename: getTodayFileName() + ".pdf",
      image: { type: "jpeg", quality: 0.98 },
      html2canvas: { scale: 2 },
      jsPDF: {
        unit: "in",
        format: "a4",
        orientation: "landscape",
      },
    };

    html2pdf().from(element).set(opt).save();
  });
});
