function clearInput() {
  const el = document.getElementById("qrInput");
  if (el) el.value = "";
  window.location.href = window.location.pathname;
}

document.getElementById("clearQrBtn")?.addEventListener("click", () => clearInput());

function getTodayFileName() {
  const today = new Date().toISOString().split("T")[0];
  return `${today}_Reverse_Traceability_Report.pdf`;
}

document.getElementById("generatePDF")?.addEventListener("click", function () {
  const element = document.getElementById("reportContent");
  if (!element) {
    alert("Report data is not available.");
    return;
  }

  PrismReportPdfTemplate.downloadHtmlReport(
    element,
    getTodayFileName(),
    { orientation: "landscape" },
  ).catch(function (error) {
    console.error("Reverse traceability PDF export failed:", error);
    alert("Unable to create PDF. Please try again.");
  });
});
