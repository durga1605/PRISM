const _meta = document.getElementById("oeedaily-meta").dataset;
const OEE_DAILY_URL = _meta.urlOeedaily;
const LEFT_LOGO_URL = _meta.urlLogoLeft;
const RIGHT_LOGO_URL = _meta.urlLogoRight;

let leftLogoBase64 = null;
let rightLogoBase64 = null;

function loadImageAsBase64(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = function () {
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(img, 0, 0);
      resolve(canvas.toDataURL("image/png"));
    };
    img.onerror = reject;
    img.src = url;
  });
}

$(document).ready(function () {
  function setTodayDates() {
    const today = new Date();
    const yyyy = today.getFullYear();
    const mm = String(today.getMonth() + 1).padStart(2, "0");
    const dd = String(today.getDate()).padStart(2, "0");
    const todayStr = `${yyyy}-${mm}-${dd}`;
    $("#start-date").val(todayStr);
    $("#end-date").val(todayStr);
  }
  setTodayDates();

  const oeeTable = new Tabulator("#OeeDailyTable", {
    layout: "fitColumns",
    responsiveLayout: "collapse",
    placeholder: "No data found",
    pagination: "local",
    paginationSize: 25,
    columns: [
      {
        title: "Date",
        field: "created_at",
        formatter: (c) => c.getValue()?.substring(0, 10),
      },
      { title: "Machine", field: "machine" },
      { title: "Overall OEE", field: "overall_oee", hozAlign: "center" },
      { title: "Availability (%)", field: "availability", hozAlign: "center" },
      { title: "Performance (%)", field: "performance", hozAlign: "center" },
      { title: "Quality (%)", field: "quality", hozAlign: "center" },
      // { title: "Total Count", field: "total_count", hozAlign: "center" },
      { title: "Planned", field: "planned", hozAlign: "center" },
      { title: "Actual", field: "actual", hozAlign: "center" },
      { title: "Downtime (min)", field: "downtime", hozAlign: "center" },
    ],
  });

  function renderRows(data) {
    oeeTable.replaceData(data || []);
  }

  $("#filterBtn").click(function () {
    $("#loading").removeClass("d-none");

    $.ajax({
      url: OEE_DAILY_URL,
      type: "POST",
      data: $("#filterForm").serialize(),
      dataType: "json",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      success: function (resp) {
        renderRows(resp.oee_results);
      },
      complete: function () {
        $("#loading").addClass("d-none");
      },
      error: function () {
        alert("Error loading report");
      },
    });
  });

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    setTodayDates();
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    oeeTable.download("xlsx", "OEE_Daily_Report.xlsx", {
      sheetName: "OEE Daily Report",
    });
  });

  Promise.all([
    loadImageAsBase64(LEFT_LOGO_URL),
    loadImageAsBase64(RIGHT_LOGO_URL),
  ]).then(([left, right]) => {
    leftLogoBase64 = left;
    rightLogoBase64 = right;
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    if (!leftLogoBase64 || !rightLogoBase64) {
      alert("Logos are loading, try again");
      return;
    }

    oeeTable.download("pdf", "OEE_Daily_Report.pdf", {
      orientation: "landscape",
      title: " ",
      autoTable: {
        margin: { top: 65 },
        styles: { fontSize: 8 },
        headStyles: {
          fillColor: [39, 55, 111],
          textColor: 255,
        },
        didDrawPage: function (data) {
          const doc = data.doc;
          const pageWidth = doc.internal.pageSize.getWidth();

          doc.addImage(leftLogoBase64, "PNG", 20, 15, 55, 18);
          doc.addImage(rightLogoBase64, "PNG", pageWidth - 75, 15, 55, 18);

          doc.setFontSize(14);
          doc.text("OEE DAILY REPORT", pageWidth / 2, 32, { align: "center" });
        },
      },
    });
  });

  $("#filterBtn").click();
});
