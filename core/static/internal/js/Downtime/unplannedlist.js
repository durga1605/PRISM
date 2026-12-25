const _meta = document.getElementById("unplanned-list-meta").dataset;
const UNPLANNED_DATA_URL = _meta.urlFilter;

function loadImageAsBase64(url) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = function () {
      const canvas = document.createElement("canvas");
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
      const context = canvas.getContext("2d");
      if (!context) {
        reject(new Error("Could not prepare report logo."));
        return;
      }
      context.drawImage(image, 0, 0);
      resolve(canvas.toDataURL("image/png"));
    };
    image.onerror = function () {
      reject(new Error("Could not load report logo: " + url));
    };
    image.src = url;
  });
}

function formatPdfDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");
  return match ? `${match[3]}-${match[2]}-${match[1]}` : value;
}

async function downloadDowntimePdf(report) {
  const jsPDF = window.jspdf && window.jspdf.jsPDF;
  if (!jsPDF) {
    throw new Error("PDF library not loaded.");
  }

  const reportTable = report.querySelector("#Unplanneddowntime");
  const logoElements = Array.from(report.querySelectorAll("img"));
  if (!reportTable || logoElements.length < 2) {
    throw new Error("Downtime report table or logos are missing.");
  }

  const [leftLogo, rightLogo] = await Promise.all([
    loadImageAsBase64(logoElements[0].src),
    loadImageAsBase64(logoElements[logoElements.length - 1].src),
  ]);

  const startDate = $("#start_date").val() || report.dataset.defaultStart || "";
  const endDate = $("#end_date").val() || report.dataset.defaultEnd || "";
  const machineSelect = document.getElementById("machine_name");
  const machineName =
    machineSelect && machineSelect.value
      ? machineSelect.options[machineSelect.selectedIndex].textContent.trim()
      : "All machines";
  const shiftName = report.dataset.selectedShift || "All shifts";
  const project = report.dataset.selectedProject || "All";
  const pageMargin = 28;
  const doc = new jsPDF({
    orientation: "landscape",
    unit: "pt",
    format: [780, 842],
  });
  const pageWidth = doc.internal.pageSize.getWidth();

  if (typeof doc.autoTable !== "function") {
    throw new Error("PDF table library not loaded.");
  }

  const body = Array.from(reportTable.querySelectorAll("tbody tr"))
    .filter((row) => !row.querySelector("td[colspan]"))
    .map((row) =>
      Array.from(row.cells, (cell, index) => {
        const text = (cell.innerText || cell.textContent || "")
          .replace(/\s+/g, " ")
          .trim();
        return index === 0 ? formatPdfDate(text) : text;
      }),
    );
  if (!body.length) {
    body.push([
      {
        content: "No data available",
        colSpan: 4,
        styles: { halign: "center" },
      },
    ]);
  }

  const addPageHeader = (data) => {
    const page = data.doc;
    const pageHeight = page.internal.pageSize.getHeight();
    page.addImage(leftLogo, "PNG", pageMargin, 14, 88, 30);
    page.addImage(rightLogo, "PNG", pageWidth - pageMargin - 88, 14, 88, 30);
    page.setTextColor(39, 55, 111);
    page.setFont("helvetica", "bold");
    page.setFontSize(15);
    page.text("DOWNTIME PER DAY REPORT", pageWidth / 2, 24, {
      align: "center",
    });
    page.setFont("helvetica", "normal");
    page.setFontSize(8);
    page.text(
      `Report type: DOWNTIME   |   Period: ${formatPdfDate(startDate)} to ${formatPdfDate(endDate)}`,
      pageWidth / 2,
      38,
      { align: "center" },
    );
    page.text(
      `Project: ${project}   |   Machine: ${machineName}   |   Shift: ${shiftName}`,
      pageWidth / 2,
      49,
      { align: "center" },
    );
    page.setDrawColor(39, 55, 111);
    page.setLineWidth(0.5);
    page.line(pageMargin, 57, pageWidth - pageMargin, 57);
    page.setDrawColor(39, 55, 111);
    page.setLineWidth(0.3);
    page.line(
      pageMargin,
      pageHeight - 25,
      pageWidth - pageMargin,
      pageHeight - 25,
    );
    page.setFontSize(8);
    page.setTextColor(90, 100, 110);
    page.text(
      `Generated: ${new Date().toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
      })}`,
      pageMargin,
      pageHeight - 12,
    );
    page.text(
      `Page ${data.pageNumber}`,
      pageWidth - pageMargin,
      pageHeight - 12,
      { align: "right" },
    );
  };

  doc.autoTable({
    head: [["Date", "Machine Name", "Downtime Min/Hrs", "Downtime Reason"]],
    body,
    startY: 66,
    margin: {
      left: pageMargin,
      right: pageMargin,
      top: 66,
      bottom: 32,
    },
    tableWidth: pageWidth - pageMargin * 2,
    theme: "grid",
    styles: {
      fontSize: 7,
      cellPadding: 4,
      minCellHeight: 18,
      overflow: "linebreak",
      valign: "middle",
      halign: "center",
      lineColor: [180, 190, 200],
      lineWidth: 0.25,
    },
    headStyles: {
      fillColor: [145, 22, 22],
      textColor: 255,
      fontStyle: "bold",
      fontSize: 7,
      cellPadding: 4,
      halign: "center",
      lineColor: [145, 22, 22],
      lineWidth: 0.5,
    },
    alternateRowStyles: { fillColor: [244, 247, 250] },
    columnStyles: {
      0: { cellWidth: 102 },
      1: { cellWidth: 149 },
      2: { cellWidth: 134 },
      3: { cellWidth: 401, halign: "left" },
    },
    didDrawPage: addPageHeader,
  });

  doc.save("Downtime_Report.pdf");
}

$(function () {
  function applyFilter() {
    $.post(
      UNPLANNED_DATA_URL,
      {
        start_date: $("#start_date").val(),
        end_date: $("#end_date").val(),
        machine_name: $("#machine_name").val(),
        csrfmiddlewaretoken: $("#csrfToken").val(),
      },
      function (res) {
        let body = $("#tableBody");
        body.empty();

        if (!res.downtime_list.length) {
          body.append(
            '<tr><td colspan="4" class="text-center">No data</td></tr>',
          );
          return;
        }

        res.downtime_list.forEach((d) => {
          let duration =
            d.total_minutes < 60
              ? d.total_minutes + " mins"
              : d.total_hours + " hrs";

          let reasons =
            '<div class="reason-cell">' +
            d.entries
              .map(
                (e) =>
                  `<span class="reason-badge">${e.short_text}: ${e.minutes} mins</span>`,
              )
              .join("") +
            "</div>";

          body.append(`
                    <tr>
                        <td class="text-center">${d.date}</td>
                        <td class="text-center">${d.process_name}</td>
                        <td class="text-center">${duration}</td>
                        <td>${reasons}</td>
                    </tr>
                `);
        });
      },
    );
  }

  $("#filterBtn").click(applyFilter);
  $("#resetFilter").click(() => location.reload());

  $("#generateExcel").click((e) => {
    e.preventDefault();
    XLSX.writeFile(
      XLSX.utils.table_to_book(document.getElementById("Unplanneddowntime"), {
        sheet: "Downtime Report",
      }),
      "Downtime_Report.xlsx",
    );
  });

  $("#generatePdf").click((e) => {
    e.preventDefault();
    const report = document.getElementById("report-section");
    downloadDowntimePdf(report).catch((error) => {
      console.error("Downtime PDF export failed:", error);
      alert("Unable to create PDF. Please try again.");
    });
  });
});
