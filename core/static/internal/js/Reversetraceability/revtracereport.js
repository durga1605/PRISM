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
  if (!element || typeof html2pdf === "undefined") return;

  const opt = {
    margin: [0.2, 0.2, 0.2, 0.2],
    filename: getTodayFileName(),
    image: { type: "jpeg", quality: 0.98 },
    html2canvas: {
      scale: 2,
    },
    jsPDF: {
      unit: "in",
      format: "a4",
      orientation: "portrait",
    },
  };

  html2pdf().from(element).set(opt).save();
});
