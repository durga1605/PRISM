/* =======================
       CSRF TOKEN
    ======================= */
if (typeof window.jQuery === "undefined") {
  console.warn("Prepacking partial script skipped: jQuery is not loaded.");
} else {
  let prepackingPartialDocuments = [];

  function getCSRF() {
    return document.getElementById("csrfToken").value;
  }

  function showDownloadLoading() {
    var el = document.getElementById("downloadLoading");
    if (el) {
      el.classList.add("download-loading--active");
    }
  }

  function hideDownloadLoading() {
    var el = document.getElementById("downloadLoading");
    if (el) {
      el.classList.remove("download-loading--active");
    }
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

  function buildPrepackingExcelData(documents) {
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

    (documents || []).forEach((doc) => {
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

  /* =======================
       FILTER BUTTON (POST)
    ======================= */
  $("#prepackingFilterBtn").click(function () {
    $("#prepackingLoading").removeClass("prepacking-hide");
    console.log(
      "[prepacking] sending:",
      $("#prepackingFilterForm").serialize(),
    );

    $.ajax({
      url: document.getElementById("prepackingFilterUrl").value,
      type: "POST",
      headers: { "X-CSRFToken": getCSRF() },
      data: $("#prepackingFilterForm").serialize(),
      success: function (res) {
        console.log(
          "[prepacking] docs count:",
          res.documents ? res.documents.length : "N/A",
          res,
        );
        let tbody = $("#tableBody");
        tbody.empty();
        $("#prepackingLoading").addClass("prepacking-hide");

        let totalRecords = res.documents.length;
        prepackingPartialDocuments = res.documents || [];

        if (!prepackingPartialDocuments.length) {
          tbody.append(
            `<tr><td colspan="8" class="text-center">No data found</td></tr>`,
          );
          $("#totalRecords").text(totalRecords);
          return;
        }

        let slNo = 1;

        res.documents.forEach((doc) => {
          let rows = dedupeSubprocessEntries(doc.subprocess_data);
          let rowspan = rows.length || 1;
          let displayRows = rows.length ? rows : [["", ""]];

          displayRows.forEach((row, index) => {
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
        $("#totalRecords").text(totalRecords);
      },
      error: function () {
        $("#prepackingLoading").addClass("prepacking-hide");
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

    if (!prepackingPartialDocuments.length) {
      alert("No data to export");
      return;
    }

    showDownloadLoading();
    setTimeout(function () {
      const wb = XLSX.utils.book_new();
      const ws = XLSX.utils.aoa_to_sheet(
        buildPrepackingExcelData(prepackingPartialDocuments),
      );

      XLSX.utils.book_append_sheet(wb, ws, "PrePacking Report");
      XLSX.writeFile(wb, "PrePacking_Report.xlsx");
      hideDownloadLoading();
    }, 0);
  });

  /* =======================
        PDF EXPORT (server-side ReportLab)
     ======================= */
  const PREPACK_REPORT_PDF_URL =
    window.PREPACK_REPORT_PDF_URL ||
    document.getElementById("prepackingPdfUrl")?.value ||
    "/prepackingreport_pdf/";

  function exportPrepackingPdf(e) {
    e.preventDefault();

    if (!prepackingPartialDocuments.length) {
      alert("No data to export");
      return;
    }

    showDownloadLoading();

    const qs = $("#prepackingFilterForm").serialize();
    const url = PREPACK_REPORT_PDF_URL + (qs ? "?" + qs : "");

    fetch(url, { method: "GET" })
      .then(function (res) {
        if (!res.ok) {
          throw new Error("PDF export failed (status " + res.status + ")");
        }
        return res.blob();
      })
      .then(function (blob) {
        const a = document.createElement("a");
        const name =
          "PrePacking_Report_" + new Date().toISOString().slice(0, 10) + ".pdf";
        a.href = URL.createObjectURL(blob);
        a.download = name;
        a.classList.add("prepacking-hide");
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(a.href);
      })
      .catch(function (err) {
        console.error("[prepacking] PDF export error:", err);
        alert("PDF export failed. See console for details.");
      })
      .finally(function () {
        hideDownloadLoading();
      });
  }

  $("#generatePdfp").click(exportPrepackingPdf);
}
