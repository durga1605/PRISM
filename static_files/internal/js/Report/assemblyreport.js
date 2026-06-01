const _meta = document.getElementById("assemblyreport-meta").dataset;
const ASM_REPORT_FILTER_URL = _meta.urlFilter;

function getCSRF() {
  return document.getElementById("csrfToken").value;
}

$("#filterBtn").click(function () {
  $.ajax({
    url: ASM_REPORT_FILTER_URL,
    type: "POST",
    headers: { "X-CSRFToken": getCSRF() },
    data: $("#filterForm").serialize(),
    success: function (res) {
      let tbody = $("#reportBody");
      tbody.empty();

      if (res.report_data.length === 0) {
        tbody.append(
          `<tr><td colspan="7" class="text-center">No data found</td></tr>`,
        );
        return;
      }

      res.report_data.forEach((row) => {
        let subprocess = "";
        if (row.subprocess_data) {
          Object.values(row.subprocess_data).forEach(
            (v) => (subprocess += `<li>${v}</li>`),
          );
        }

        tbody.append(`
                    <tr>
                        <td>${row.createddate}</td>
                        <td>${row.shift || ""}</td>
                        <td>${row.operator_id || ""}</td>
                        <td>${row.machine_id || ""}</td>
                        <td>${row.work_order || ""}</td>
                        <td>${row.process_name || ""}</td>
                        <td><ul>${subprocess}</ul></td>
                    </tr>
                `);
      });
    },
  });
});

$("#clearBtn").click(function () {
  $("#filterForm")[0].reset();
  $("#filterBtn").click();
});

function getTodayFileName() {
  let today = new Date().toISOString().split("T")[0];
  return today + "_Assembly_Report";
}

$("#generateExcel").click(function (e) {
  e.preventDefault();

  let table = document.getElementById("wipreport");
  if (!table) {
    alert("No data to export");
    return;
  }
  let backupHTML = table.innerHTML;

  $("#wipreport tbody tr").each(function () {
    let subprocessCell = $(this).find("td").eq(6);

    let values = [];
    subprocessCell.find("li").each(function () {
      values.push($(this).text().trim());
    });

    subprocessCell.text(values.length ? values.join(", ") : "-");
  });

  let wb = XLSX.utils.table_to_book(table, {
    sheet: "Assembly Report",
  });
  XLSX.writeFile(wb, getTodayFileName() + ".xlsx");

  table.innerHTML = backupHTML;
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
