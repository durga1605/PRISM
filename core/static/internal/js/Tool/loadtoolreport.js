$(document).ready(function () {
  $("#generateExcel").click(function (e) {
    e.preventDefault();
    const tableEl = document.getElementById("partnoTable");
    const wb = XLSX.utils.table_to_book(tableEl, { sheet: "Tool Report" });
    XLSX.writeFile(wb, "Tool_Report.xlsx");
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();
    const element = document.getElementById("report-section");
    const opt = {
      margin: [0.5, 0.5, 0.5, 0.5],
      filename: "Tool_Report.pdf",
      pagebreak: { mode: ["avoid-all", "css", "legacy"] },
      html2canvas: {
        scale: 3,
        useCORS: true,
        scrollY: 0,
        scrollX: 0,
        windowHeight: element.scrollHeight,
      },
      jsPDF: {
        unit: "pt",
        format: "a4",
        orientation: "landscape",
      },
    };
    html2pdf().set(opt).from(element).save();
  });
});
