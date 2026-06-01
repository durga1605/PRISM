const _meta = document.getElementById("prepacking-report-meta").dataset;
const PREPACK_REPORT_FILTER_URL = _meta.urlFilter;

function getCSRF() {
  return document.getElementById("csrfToken").value;
}

$("#filterBtn").click(function () {
  $("#loading").removeClass("d-none");

  $.ajax({
    url: PREPACK_REPORT_FILTER_URL,
    type: "POST",
    headers: { "X-CSRFToken": getCSRF() },
    data: $("#filterForm").serialize(),
    success: function (res) {
      let tbody = $("#tableBody");
      tbody.empty();
      $("#loading").addClass("d-none");

      if (!res.documents || res.documents.length === 0) {
        tbody.append(
          `<tr><td colspan="8" class="text-center">No data found</td></tr>`,
        );
        return;
      }

      let slNo = 1;

      res.documents.forEach((doc) => {
        let rows = Object.entries(doc.subprocess_data || {});
        let rowspan = rows.length;

        rows.forEach((row, index) => {
          let tr = "<tr>";

          if (index === 0) {
            tr += `
                                <td rowspan="${rowspan}">${slNo}</td>
                                <td rowspan="${rowspan}">${doc.submitted_at}</td>
                                <td rowspan="${rowspan}">${doc.operator_id}</td>
                                <td rowspan="${rowspan}">${doc.machine_id}</td>
                                <td rowspan="${rowspan}">${doc.process_name}</td>
                                <td rowspan="${rowspan}">${doc.qr_code}</td>
                            `;
          }

          tr += `
                            <td>${row[1]}</td>
                            <td>${row[0]}</td>
                        </tr>
                        `;

          tbody.append(tr);
        });

        slNo++;
      });
    },
    error: function () {
      $("#loading").addClass("d-none");
      alert("Something went wrong while filtering");
    },
  });
});

$(document).ready(function () {
  $("#filterBtn").click();
});

$("#clearBtn").click(function () {
  $("#filterForm")[0].reset();
  $("#filterBtn").click();
});

$("#generateExcel").click(function (e) {
  e.preventDefault();

  let wb = XLSX.utils.book_new();
  let ws_data = [];
  let merges = [];
  let rowIndex = 1;

  ws_data.push([
    "SL NO",
    "DATE & TIME",
    "OPERATOR",
    "MACHINE",
    "PART NAME",
    "PART QR",
    "COMPONENT WO",
    "DESCRIPTION",
  ]);

  $("#prepackingTable tbody tr").each(function () {
    let tds = $(this).find("td");

    if (tds.length === 8) {
      let rowspan = parseInt(tds.eq(0).attr("rowspan")) || 1;
      let start = rowIndex;

      ws_data.push([
        tds.eq(0).text(),
        tds.eq(1).text(),
        tds.eq(2).text(),
        tds.eq(3).text(),
        tds.eq(4).text(),
        tds.eq(5).text(),
        tds.eq(6).text(),
        tds.eq(7).text(),
      ]);

      if (rowspan > 1) {
        for (let c = 0; c <= 5; c++) {
          merges.push({
            s: { r: start, c: c },
            e: { r: start + rowspan - 1, c: c },
          });
        }
      }
    } else {
      ws_data.push([
        "",
        "",
        "",
        "",
        "",
        "",
        tds.eq(0).text(),
        tds.eq(1).text(),
      ]);
    }

    rowIndex++;
  });

  let ws = XLSX.utils.aoa_to_sheet(ws_data);
  ws["!merges"] = merges;

  XLSX.utils.book_append_sheet(wb, ws, "PrePacking Report");
  XLSX.writeFile(wb, "PrePacking_Report.xlsx");
});
