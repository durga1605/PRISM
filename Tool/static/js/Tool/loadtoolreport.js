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
    PrismReportPdfTemplate.downloadHtmlReport(
      element,
      "Tool_Report.pdf",
    ).catch(function (error) {
      console.error("Tool PDF export failed:", error);
      alert("Unable to create PDF. Please try again.");
    });
  });
});
