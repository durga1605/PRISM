const _meta = document.getElementById("heattreatment-report-meta").dataset;
const URL_FILTER = _meta.urlFilter;
const URL_CHARGE_NOS = _meta.urlChargeNos;

function escAttr(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/'/g, "&#039;");
}

$(document).ready(function () {
  let currentRecords = [];

  $("#filterForm .ht-no-space").on("input", function () {
    this.value = this.value.replace(/\s+/g, "");
  });

  let chargeNoSelect = null;

  function initChargeNoSelect() {
    if (typeof SlimSelect === "undefined") {
      setTimeout(initChargeNoSelect, 50);
      return;
    }
    chargeNoSelect = new SlimSelect({
      select: "#chargeNoSelect",
      placeholder: "All Charges",
      allowDeselect: true,
      searchPlaceholder: "Search charge no...",
      searchText: "No results",
      closeOnSelect: true,
    });
  }

  function loadChargeNos(onComplete) {
    if (!URL_CHARGE_NOS) {
      if (onComplete) onComplete();
      return;
    }
    const startDate = $('input[name="start_date"]').val() || "";
    const endDate = $('input[name="end_date"]').val() || "";
    $.ajax({
      url: URL_CHARGE_NOS,
      type: "GET",
      data: { start_date: startDate, end_date: endDate },
      dataType: "json",
      success: function (data) {
        const list = Array.isArray(data.charge_nos) ? data.charge_nos : [];
        const options = [{ text: "All Charges", value: "" }].concat(
          list.map(function (cn) {
            return { text: cn, value: cn };
          }),
        );
        if (chargeNoSelect) {
          chargeNoSelect.setData(options);
          chargeNoSelect.set("");
        } else {
          const $sel = $("#chargeNoSelect");
          $sel.empty();
          $sel.append('<option value="">All Charges</option>');
          options.forEach(function (opt) {
            $sel.append(
              '<option value="' +
                escAttr(opt.value) +
                '">' +
                escAttr(opt.text) +
                "</option>",
            );
          });
          $sel.val("");
        }
      },
      complete: function () {
        if (onComplete) onComplete();
      },
    });
  }

  function setTodayDate() {
    let today = new Date().toISOString().split("T")[0];
    if (!$('input[name="start_date"]').val()) {
      $('input[name="start_date"]').val(today);
      $('input[name="end_date"]').val(today);
    }
  }

  function getTodayFileName() {
    let today = new Date().toISOString().split("T")[0];
    return today + "_HeatTreatment_Report";
  }

  setTodayDate();
  initChargeNoSelect();
  loadChargeNos(function () {
    $("#filterBtn").click();
  });

  $('input[name="start_date"], input[name="end_date"]').on(
    "change",
    function () {
      loadChargeNos();
    },
  );

  $("#filterBtn").click(function (e) {
    e.preventDefault();
    let formData = $("#filterForm").serialize();
    $.ajax({
      url: URL_FILTER,
      type: "POST",
      data: formData,
      headers: { "X-CSRFToken": $("[name=csrfmiddlewaretoken]").val() },
      dataType: "json",
      beforeSend: function () {
        $("#heattable tbody").html(
          '<tr><td colspan="9" class="text-center">Loading...</td></tr>',
        );
        $("#no-records-msg").addClass("d-none");
      },
      success: function (data) {
        console.log("[heattreatment] ajax success", data);
        currentRecords = Array.isArray(data.records) ? data.records : [];
        let tbody = $("#heattable tbody");
        tbody.empty();
        if (currentRecords.length === 0) {
          $("#no-records-msg").removeClass("d-none");
          tbody.html(
            '<tr><td colspan="9" class="text-center">No records found</td></tr>',
          );
          return;
        }
        $("#no-records-msg").addClass("d-none");
        $.each(currentRecords, function (i, group) {
          const procs = group.processes || [];
          $.each(procs, function (j, proc) {
            const isFirst = j === 0;
            const rowspan =
              procs.length > 1 ? ` rowspan="${procs.length}"` : "";
            const batchList = (proc.batch_no || [])
              .map((b) => `<li>${escAttr(b)}</li>`)
              .join("");
            const woList = (group.work_order_details || [])
              .map(
                (w) =>
                  `<li>${escAttr(w.wo_no)}${w.old_material ? " (" + escAttr(w.old_material) + ")" : ""}</li>`,
              )
              .join("");
            const serial = isFirst ? i + 1 : `${i + 1}.${j + 1}`;
            const chargeCell = isFirst
              ? `<td${rowspan}>${escAttr(group.charge_no)}</td>`
              : "";
            const woCell = isFirst
              ? `<td${rowspan}><ul class="mb-0 ps-3">${woList}</ul></td>`
              : "";
            const operatorCell = isFirst
              ? `<td${rowspan}>${escAttr(group.operator_id)}</td>`
              : "";
            const row = `<tr>
              <td>${serial}</td>
              ${chargeCell}
              ${woCell}
              ${operatorCell}
              <td><ul class="mb-0 ps-3">${batchList}</ul></td>
              <td>${escAttr(proc.scanned_machine)}</td>
              <td>${escAttr(proc.process_name)}</td>
              <td>${escAttr(proc.start_time)}</td>
              <td>${escAttr(proc.end_time)}</td>
            </tr>`;
            tbody.append(row);
          });
        });
      },
      error: function () {
        currentRecords = [];
        $("#heattable tbody").html(
          '<tr><td colspan="9" class="text-center text-danger">Error loading data</td></tr>',
        );
      },
    });
  });

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    $('input[name="start_date"]').val("");
    $('input[name="end_date"]').val("");
    if (chargeNoSelect && typeof chargeNoSelect.set === "function") {
      chargeNoSelect.set("");
    }
    $("#filterBtn").click();
  });

  $("#generateExcel").click(function (e) {
    e.preventDefault();
    if (currentRecords.length === 0) {
      alert("No records to export");
      return;
    }

    const headers = [
      "S.No",
      "Charge No",
      "Work Order",
      "Operator ID",
      "Batch No",
      "Machine",
      "Process Name",
      "Start Time",
      "End Time",
    ];
    const rows = [];
    currentRecords.forEach(function (group, i) {
      const workOrders =
        (group.work_order_details || [])
          .map(function (wo) {
            return `${wo.wo_no || "-"}${wo.old_material ? ` (${wo.old_material})` : ""}`;
          })
          .join(", ") || "-";

      (group.processes || []).forEach(function (proc, j) {
        rows.push([
          j === 0 ? String(i + 1) : `${i + 1}.${j + 1}`,
          group.charge_no || "-",
          workOrders,
          group.operator_id || "-",
          (proc.batch_no || []).join(", ") || "-",
          proc.scanned_machine || "-",
          proc.process_name || "-",
          proc.start_time || "-",
          proc.end_time || "-",
        ]);
      });
    });

    const tableRows = [headers, ...rows]
      .map(function (row, rowIndex) {
        const tag = rowIndex === 0 ? "th" : "td";
        return `<tr>${row
          .map(function (value) {
            return `<${tag}>${escAttr(value)}</${tag}>`;
          })
          .join("")}</tr>`;
      })
      .join("");
    const excelHtml = `<!doctype html>
      <html xmlns:o="urn:schemas-microsoft-com:office:office"
            xmlns:x="urn:schemas-microsoft-com:office:excel"
            xmlns="http://www.w3.org/TR/REC-html40">
      <head><meta charset="utf-8"><style>
        body { font-family: Arial, sans-serif; }
        h2 { color: #20356f; text-align: center; }
        table { border-collapse: collapse; width: 100%; }
        th { background: #20356f; color: #fff; font-weight: bold; }
        th, td { border: 1px solid #b7c4d8; padding: 7px; vertical-align: middle; }
        td { mso-number-format: "\\@"; }
        tr:nth-child(even) td { background: #f1f4f9; }
      </style></head>
      <body><h2>HEAT TREATMENT REPORT</h2>
      <table>${tableRows}</table></body></html>`;
    const blob = new Blob(["\ufeff", excelHtml], {
      type: "application/vnd.ms-excel;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const downloadLink = document.createElement("a");
    downloadLink.href = url;
    downloadLink.download = getTodayFileName() + ".xls";
    document.body.appendChild(downloadLink);
    downloadLink.click();
    downloadLink.remove();
    setTimeout(function () {
      URL.revokeObjectURL(url);
    }, 1000);
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    let element = document.getElementById("report-section");
    if (!element) {
      alert("No data to export");
      return;
    }

    var opt = {
      margin: 0.25,
      filename: getTodayFileName() + ".pdf",
      image: { type: "jpeg", quality: 0.98 },
      html2canvas: { scale: 2, backgroundColor: "#ffffff" },
      jsPDF: {
        unit: "in",
        format: "a4",
        orientation: "landscape",
      },
    };

    html2pdf().from(element).set(opt).save();
  });
});
