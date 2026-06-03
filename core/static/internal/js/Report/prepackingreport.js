const PREPACK_REPORT_FILTER_URL =
  window.PREPACK_REPORT_FILTER_URL || "/prepackingreport_filter/filter/";

function getCSRF() {
  return document.getElementById("csrfToken").value;
}

function renderPrepackingRows(documents) {
  const tbody = $("#tableBody");
  tbody.empty();

  if (!documents || documents.length === 0) {
    tbody.append(
      `<tr><td colspan="8" class="text-center">No data found</td></tr>`,
    );
    $("#totalRecords").text("0");
    return 0;
  }

  const totalRecords = documents.length;
  let slNo = 1;

  documents.forEach((doc) => {
    const rows = Object.entries(doc.subprocess_data || {});

    rows.forEach((row, index) => {
      let tr = "<tr>";

      if (index === 0) {
        tr += `
          <td rowspan="${rows.length}">${slNo}</td>
          <td rowspan="${rows.length}">${doc.submitted_at || ""}</td>
          <td rowspan="${rows.length}">${doc.operator_id || ""}</td>
          <td rowspan="${rows.length}">${doc.machine_id || ""}</td>
          <td rowspan="${rows.length}">${doc.process_name || ""}</td>
          <td rowspan="${rows.length}">${doc.qr_code || ""}</td>
        `;
      }

      tr += `
        <td>${row[1] || ""}</td>
        <td>${row[0] || ""}</td>
      </tr>`;

      tbody.append(tr);
    });

    slNo += 1;
  });

  $("#totalRecords").text(totalRecords);
  return totalRecords;
}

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

function getCSRF() {
  return document.getElementById("csrfToken").value;
}

/* =======================
       FILTER BUTTON (POST)
    ======================= */
$("#prepackingFilterBtn").click(function () {
  $("#prepackingLoading").show();

  $.ajax({
    url: PREPACK_REPORT_FILTER_URL,
    type: "POST",
    headers: { "X-CSRFToken": getCSRF() },
    data: $("#prepackingFilterForm").serialize(),
    success: function (res) {
      $("#prepackingLoading").hide();
      renderPrepackingRows(res.documents || []);
    },
    error: function () {
      $("#prepackingLoading").hide();
      alert("Something went wrong while filtering");
    },
  });
});

/* =======================
       AUTO LOAD TODAY DATA
    ======================= */
$(document).ready(function () {
  $("#prepackingFilterBtn").click();
});

/* =======================
       CLEAR FILTER
    ======================= */
$("#prepackingClearBtn").click(function () {
  $("#prepackingFilterForm")[0].reset();
  $("#prepackingFilterBtn").click();
});

/* =======================
       EXCEL EXPORT
    ======================= */
$("#generateExcelp").click(function (e) {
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
