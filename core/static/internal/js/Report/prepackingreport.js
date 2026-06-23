const PREPACK_REPORT_FILTER_URL =
  window.PREPACK_REPORT_FILTER_URL ||
  document.getElementById("prepacking-report-meta")?.dataset?.urlFilter ||
  "/prepackingreport_filter/filter/";

let prepackingDocuments = [];

function getCSRF() {
  return document.getElementById("csrfToken").value;
}

function getFilterForm() {
  return $("#prepackingFilterForm, #filterForm").first();
}

function dedupeSubprocessEntries(subprocessData) {
  const seen = new Set();
  const entries = [];

  Object.entries(subprocessData || {}).forEach(([desc, wo]) => {
    const key = `${String(desc).trim()}|${String(wo).trim()}`;
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    entries.push([desc, wo]);
  });

  return entries;
}

function renderPrepackingRows(documents) {
  prepackingDocuments = documents || [];
  const tbody = $("#tableBody");
  tbody.empty();

  if (!prepackingDocuments.length) {
    tbody.append(
      `<tr><td colspan="8" class="text-center">No data found</td></tr>`,
    );
    $("#totalRecords").text("0");
    return 0;
  }

  const totalRecords = prepackingDocuments.length;
  let slNo = 1;

  prepackingDocuments.forEach((doc) => {
    const rows = dedupeSubprocessEntries(doc.subprocess_data);
    const rowCount = rows.length || 1;
    const displayRows = rows.length ? rows : [["", ""]];

    displayRows.forEach((row, index) => {
      let tr = "<tr>";

      if (index === 0) {
        tr += `
          <td rowspan="${rowCount}">${slNo}</td>
          <td rowspan="${rowCount}">${doc.submitted_at || ""}</td>
          <td rowspan="${rowCount}">${doc.operator_id || ""}</td>
          <td rowspan="${rowCount}">${doc.machine_id || ""}</td>
          <td rowspan="${rowCount}">${doc.process_name || ""}</td>
          <td rowspan="${rowCount}">${doc.qr_code || ""}</td>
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

function buildPrepackingExcelData() {
  const wsData = [
    [
      "SL NO",
      "DATE & TIME",
      "OPERATOR",
      "MACHINE",
      "PART NAME",
      "PART QR",
      "COMPONENT WO",
      "DESCRIPTION",
    ],
  ];
  const seenRows = new Set();
  let slNo = 1;

  prepackingDocuments.forEach((doc) => {
    const rows = dedupeSubprocessEntries(doc.subprocess_data);
    const displayRows = rows.length ? rows : [["", ""]];

    displayRows.forEach(([desc, wo]) => {
      const row = [
        slNo,
        doc.submitted_at || "",
        doc.operator_id || "",
        doc.machine_id || "",
        doc.process_name || "",
        doc.qr_code || "",
        wo || "",
        desc || "",
      ];
      const rowKey = row.slice(1).join("|");

      if (seenRows.has(rowKey)) {
        return;
      }

      seenRows.add(rowKey);
      wsData.push(row);
    });

    slNo += 1;
  });

  return wsData;
}

function exportPrepackingExcel(e) {
  e.preventDefault();

  if (!prepackingDocuments.length) {
    alert("No data to export");
    return;
  }

  const wb = XLSX.utils.book_new();
  const ws = XLSX.utils.aoa_to_sheet(buildPrepackingExcelData());

  XLSX.utils.book_append_sheet(wb, ws, "PrePacking Report");
  XLSX.writeFile(wb, "PrePacking_Report.xlsx");
}

function runPrepackingFilter() {
  const loading = $("#prepackingLoading, #loading").first();
  loading.show();

  $.ajax({
    url: PREPACK_REPORT_FILTER_URL,
    type: "POST",
    headers: { "X-CSRFToken": getCSRF() },
    data: getFilterForm().serialize(),
    success: function (res) {
      loading.hide();
      renderPrepackingRows(res.documents || []);
    },
    error: function () {
      loading.hide();
      alert("Something went wrong while filtering");
    },
  });
}

$("#generateExcel, #generateExcelp").click(exportPrepackingExcel);
$("#prepackingFilterBtn, #filterBtn").click(runPrepackingFilter);
$("#prepackingClearBtn, #clearBtn").click(function () {
  getFilterForm()[0].reset();
  runPrepackingFilter();
});

$(document).ready(function () {
  runPrepackingFilter();
});
