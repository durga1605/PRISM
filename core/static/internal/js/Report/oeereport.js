const _meta = document.getElementById("oeeshift-meta").dataset;
const OEE_SHIFT_URL = _meta.urlOeereport;
const LEFT_LOGO_URL = _meta.urlLogoLeft;
const RIGHT_LOGO_URL = _meta.urlLogoRight;

let leftLogoBase64 = null;
let rightLogoBase64 = null;
let logosLoading = null;

const OEE_ROWS_PER_PAGE = 20;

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
  const el = document.getElementById("oee-shift-initial-data");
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

function updateShiftDropdown(shifts, selectedShift) {
  const select = $("#shift-select");
  const keep = selectedShift || select.val() || "";
  select.find("option:not(:first)").remove();
  (shifts || []).forEach(function (item) {
    select.append(
      $("<option></option>").attr("value", item.id).text(item.label),
    );
  });
  if (keep && select.find(`option[value="${keep}"]`).length) {
    select.val(keep);
  }
}

function showTruncationWarning(truncated, maxRows) {
  const existing = document.getElementById("oee-shift-truncation-warning");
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
  alert.id = "oee-shift-truncation-warning";
  alert.className = "alert alert-warning py-2 mb-2";
  alert.textContent = `Showing first ${maxRows} rows. Narrow the date range to see more.`;
  const loading = document.getElementById("loading");
  loading.parentNode.insertBefore(alert, loading);
}

$(document).ready(function () {
  setDefaultDates();

  const oeeTable = new Tabulator("#OeeShiftTable", {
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
      { title: "Shift", field: "shift", hozAlign: "center" },
      { title: "Machine", field: "machine" },
      { title: "Overall OEE", field: "overall_oee", hozAlign: "center" },
      { title: "Availability (%)", field: "availability", hozAlign: "center" },
      { title: "Performance (%)", field: "performance", hozAlign: "center" },
      { title: "Quality (%)", field: "quality", hozAlign: "center" },
      { title: "Total Count", field: "total_count", hozAlign: "center" },
      { title: "Downtime (min)", field: "downtime", hozAlign: "center" },
    ],
  });

  function renderRows(data) {
    try {
      oeeTable.setData(data || []);
    } catch (err) {
      console.error("OEE shift table update failed:", err);
      alert("Could not update the report table.");
    }
  }

  // Tabulator v6 init can be async; avoid setData before `tableBuilt`.
  let tableBuilt = false;
  let pendingRows = readInitialData();

  function renderRowsSafe(data) {
    pendingRows = data || [];
    if (!tableBuilt) return;
    try {
      oeeTable.setData(pendingRows);
    } catch (err) {
      console.error("OEE shift table update failed:", err);
      alert("Could not update the report table.");
    }
  }

  oeeTable.on("tableBuilt", function () {
    tableBuilt = true;
    renderRowsSafe(pendingRows);
  });

  // Seed pending; Tabulator will render after `tableBuilt`.
  renderRowsSafe(pendingRows);

  $("#filterBtn").click(function () {
    $("#loading").removeClass("d-none");

    $.ajax({
      url: OEE_SHIFT_URL,
      type: "POST",
      data: $("#filterForm").serialize(),
      dataType: "json",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      success: function (resp) {
        if (resp.error) {
          alert(resp.error);
          return;
        }
        showTruncationWarning(resp.truncated, resp.max_rows);
        if (resp.all_shifts) {
          updateShiftDropdown(resp.all_shifts, $("#shift-select").val());
        }
        renderRowsSafe(resp.oee_results);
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
    setDefaultDates();
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    oeeTable.download("xlsx", "OEE_Shiftwise_Report.xlsx", {
      sheetName: "OEE Shiftwise Report",
    });
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    ensureLogosLoaded()
      .then(function () {
        oeeTable.download("pdf", "OEE_Shiftwise_Report.pdf", {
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
              doc.text("OEE SHIFTWISE REPORT", pageWidth / 2, 32, {
                align: "center",
              });
            },
          },
        });
      })
      .catch(function () {
        alert("Could not load logos for PDF");
      });
  });
});
