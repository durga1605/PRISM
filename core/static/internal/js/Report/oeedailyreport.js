const _meta = document.getElementById("oeedaily-meta").dataset;
const OEE_DAILY_URL = _meta.urlOeedaily;
const LEFT_LOGO_URL = _meta.urlLogoLeft;
const RIGHT_LOGO_URL = _meta.urlLogoRight;
const SELECTED_PROJECT = _meta.selectedProject || "All";
const CSRFToken = document.getElementById("csrfToken").value;
let leftLogoBase64 = null;
let rightLogoBase64 = null;
let logosLoading = null;
let currentData = [];
let currentTotalActual = 0;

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

function ensureLogosLoaded() {
  if (leftLogoBase64 && rightLogoBase64) {
    return Promise.resolve();
  }
  if (!logosLoading) {
    logosLoading = Promise.all([
      loadImageAsBase64(LEFT_LOGO_URL),
      loadImageAsBase64(RIGHT_LOGO_URL),
    ]).then(([left, right]) => {
      leftLogoBase64 = left;
      rightLogoBase64 = right;
    });
  }
  return logosLoading;
}

function readInitialData() {
  const el = document.getElementById("oee-initial-data");
  if (!el || !el.textContent) {
    return [];
  }
  try {
    return JSON.parse(el.textContent);
  } catch (e) {
    return [];
  }
}

function setDefaultDates() {
  const start = _meta.defaultStart || "";
  const end = _meta.defaultEnd || "";
  if (start) {
    $("#start-date").val(start);
  }
  if (end) {
    $("#end-date").val(end);
  }
}

function showTruncationWarning(truncated, maxRows) {
  const existing = document.getElementById("oee-truncation-warning");
  if (!truncated) {
    if (existing) {
      existing.remove();
    }
    return;
  }
  if (existing) {
    return;
  }
  const alert = document.createElement("div");
  alert.id = "oee-truncation-warning";
  alert.className = "alert alert-warning py-2 mb-2";
  alert.textContent = `Showing first ${maxRows} rows. Narrow the date range to see more.`;
  const loading = document.getElementById("loading");
  loading.parentNode.insertBefore(alert, loading);
}

const OEE_ROWS_PER_PAGE = 20;

$(document).ready(function () {
  let machineSlimSelect = null;
  if (typeof SlimSelect !== "undefined") {
    machineSlimSelect = new SlimSelect({
      select: "#machine-select",
      settings: {
        placeholderText: "All Machines",
        searchPlaceholder: "Find machine...",
        closeOnSelect: false,
        maxValuesShown: 2,
        contentPosition: "relative",
      },
    });
  }
  setDefaultDates();

  const oeeTable = new Tabulator("#OeeDailyTable", {
    layout: "fitColumns",
    responsiveLayout: "collapse",
    placeholder: "No data found",
    renderVertical: "basic",
    autoResize: false,
    pagination: "local",
    paginationSize: OEE_ROWS_PER_PAGE,
    paginationSizeSelector: false,
    columns: [
      {
        title: "Date",
        field: "date",
        formatter: (c) => {
          const v = c.getValue() || c.getData().created_at;
          return v ? String(v).substring(0, 10) : "";
        },
      },
      { title: "Machine", field: "machine" },
      { title: "Overall OEE", field: "overall_oee", hozAlign: "center" },
      { title: "Availability (%)", field: "availability", hozAlign: "center" },
      { title: "Performance (%)", field: "performance", hozAlign: "center" },
      { title: "Quality (%)", field: "quality", hozAlign: "center" },
      { title: "Planned", field: "planned", hozAlign: "center" },
      { title: "Actual Count", field: "actual", hozAlign: "center" },
      { title: "Downtime (min)", field: "downtime", hozAlign: "center" },
    ],
  });

  function renderRows(data) {
    currentData = data || [];
    console.log("Updating table...");
    console.log(data);

    try {
      oeeTable.setData(currentData);
      console.log("Updated successfully");
    } catch (e) {
      console.error(e);
    }
  }

  renderRows(readInitialData());

  $("#filterBtn").click(function () {
    $("#loading").removeClass("d-none");

    $.ajax({
      url: OEE_DAILY_URL,
      type: "POST",
      data: $("#filterForm").serialize(),
      dataType: "json",
      headers: {
        "X-CSRFToken": CSRFToken,
        "X-Requested-With": "XMLHttpRequest",
      },
      success: function (resp) {
        console.log("Response:", resp);
        console.log("Rows:", resp.oee_results);
        console.log("Table:", oeeTable);

        if (resp.error) {
          alert(resp.error);
          return;
        }

        showTruncationWarning(resp.truncated, resp.max_rows);
        currentTotalActual = Number(resp.total_actual) || 0;
        renderRows(resp.oee_results);
      },
      complete: function () {
        $("#loading").addClass("d-none");
      },
      error: function (xhr) {
        const msg =
          xhr.responseJSON && xhr.responseJSON.error
            ? xhr.responseJSON.error
            : "Error loading report";
        alert(msg);
      },
    });
  });

  $("#filterBtn").trigger("click");

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    if (machineSlimSelect) machineSlimSelect.set([]);
    setDefaultDates();
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    oeeTable.download("xlsx", "OEE_Daily_Report.xlsx", {
      sheetName: "OEE Daily Report",
    });
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    ensureLogosLoaded()
      .then(function () {
        oeeTable.download("pdf", "OEE_Daily_Report.pdf", {
          format: [195, 180],
          orientation: "landscape",
          title: "",
          autoTable: function (doc) {
            return {
              margin: { top: 62, left: 14, right: 14, bottom: 40 },
              styles: { fontSize: 8, halign: "center" },
              tableWidth: "wrap",
              headStyles: {
                fillColor: [31, 78, 121],
                textColor: 255,
                halign: "center",
              },
              didDrawPage: function (data) {
                var pageWidth = doc.internal.pageSize.getWidth();
                var logoH = 22;
                var logoW = 56;
                var topY = 8;

                // Left logo
                doc.addImage(leftLogoBase64, "PNG", 14, topY, logoW, logoH);

                // Right logo
                doc.addImage(
                  rightLogoBase64,
                  "PNG",
                  pageWidth - logoW - 14,
                  topY,
                  logoW,
                  logoH,
                );

                // Title
                doc.setFontSize(14);
                doc.setFont("helvetica", "bold");
                doc.setTextColor(20, 35, 50);
                doc.text("OEE DAILY REPORT", pageWidth / 2, topY + 10, {
                  align: "center",
                });

                // Subtitle: project + period
                const startVal =
                  document.getElementById("start-date")?.value || "";
                const endVal = document.getElementById("end-date")?.value || "";
                const machineVal =
                  Array.from(
                    document.querySelectorAll("#machine-select option:checked"),
                    (option) => option.textContent,
                  ).join(", ") || "All machines";
                doc.setFontSize(8);
                doc.setFont("helvetica", "normal");
                doc.setTextColor(60, 70, 80);
                doc.text(
                  `Project: ${SELECTED_PROJECT}   |   Period: ${startVal} to ${endVal}`,
                  pageWidth / 2,
                  topY + logoH + 4,
                  { align: "center" },
                );
                doc.text(
                  `Machine: ${machineVal}`,
                  pageWidth / 2,
                  topY + logoH + 13,
                  { align: "center" },
                );

                // Separator line
                doc.setLineWidth(0.5);
                doc.setDrawColor(31, 78, 121);
                doc.line(
                  14,
                  topY + logoH + 18,
                  pageWidth - 14,
                  topY + logoH + 18,
                );

                // Footer
                doc.setFontSize(7);
                doc.setTextColor(90, 100, 110);
                var ph = doc.internal.pageSize.getHeight();
                doc.setLineWidth(0.3);
                doc.line(14, ph - 22, pageWidth - 14, ph - 22);
                doc.text(
                  `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
                  14,
                  ph - 10,
                );
                doc.text(`Page ${data.pageNumber}`, pageWidth - 14, ph - 10, {
                  align: "right",
                });
                if (!currentData.length) {
                  doc.setFontSize(8);
                  doc.setFont("helvetica", "bold");
                  doc.text(
                    `Total Production Actual: ${currentTotalActual}`,
                    14,
                    ph - 30,
                  );
                }
              },
              didDrawCell: function (data) {
                if (
                  data.row.section !== "body" ||
                  data.row.index !== data.table.body.length - 1 ||
                  data.column.index !== 0
                ) {
                  return;
                }
                doc.setFontSize(8);
                doc.setFont("helvetica", "bold");
                doc.setTextColor(31, 78, 121);
                doc.text(
                  `Total Production Actual: ${currentTotalActual}`,
                  14,
                  data.cell.y + data.cell.height + 12,
                );
              },
            };
          },
        });
      })
      .catch(function () {
        alert("Could not load logos for PDF");
      });
  });
});
