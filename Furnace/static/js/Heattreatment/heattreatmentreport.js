const _meta = document.getElementById("heattreatment-report-meta").dataset;
const URL_FILTER = _meta.urlFilter;
const URL_CHARGE_NOS = _meta.urlChargeNos;
const URL_PDF = _meta.urlPdf;
const initialReportData = document.getElementById("heat-treatment-report-data");
let reportGroups = initialReportData
  ? JSON.parse(initialReportData.textContent || "[]")
  : [];

function escAttr(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}

$(document).ready(function () {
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
      placeholder: "All Charge Nos",
      allowDeselect: true,
      searchPlaceholder: "Search charge no...",
      searchText: "No results",
      closeOnSelect: true,
    });
  }

  function loadChargeNos() {
    if (!URL_CHARGE_NOS) return;
    const startDate = $('input[name="start_date"]').val() || "";
    const endDate = $('input[name="end_date"]').val() || "";
    $.ajax({
      url: URL_CHARGE_NOS,
      type: "GET",
      data: { start_date: startDate, end_date: endDate },
      dataType: "json",
      success: function (data) {
        const list = Array.isArray(data.charge_nos) ? data.charge_nos : [];
        const options = list.map(function (cn) {
          return { text: cn, value: cn };
        });
        if (chargeNoSelect) {
          chargeNoSelect.setData(options);
        } else {
          const $sel = $("#chargeNoSelect");
          $sel.empty();
          $sel.append('<option value="">All Charge Nos</option>');
          options.forEach(function (opt) {
            $sel.append(
              '<option value="' +
                escAttr(opt.value) +
                '">' +
                escAttr(opt.text) +
                "</option>",
            );
          });
        }
      },
    });
  }

  initChargeNoSelect();
  loadChargeNos();

  $('input[name="start_date"], input[name="end_date"]').on(
    "change",
    function () {
      loadChargeNos();
    },
  );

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

  function getReportPeriod() {
    const startDate = $('input[name="start_date"]').val();
    const endDate = $('input[name="end_date"]').val();
    if (startDate && endDate) {
      return `${startDate} to ${endDate}`;
    }
    const today = new Date().toISOString().split("T")[0];
    return `${today} to ${today}`;
  }

  function updateReportSummary() {
    const processRecords = reportGroups.reduce(
      (count, group) => count + (group.processes || []).length,
      0,
    );
    $("#report-period-summary").text(
      `Report period: ${getReportPeriod()} | Process records: ${processRecords}`,
    );
  }

  function joinValues(values) {
    return (values || [])
      .map((value) => String(value ?? "").trim())
      .filter(Boolean)
      .join(", ");
  }

  function cellTextWithLineBreaks(cell) {
    const clone = cell.clone();
    clone.find("br").replaceWith("\n");
    return clone
      .text()
      .replace(/\s*\n\s*/g, "\n")
      .trim();
  }

  function buildExcelTable(sourceTable) {
    const exportTable = sourceTable.cloneNode(true);
    let chargeNo = "";
    let workOrder = "";
    let operatorId = "";

    $(exportTable)
      .find("tbody tr")
      .each(function () {
        const cells = $(this).find("td");
        if (cells.length <= 1) return;

        const hasGroupedCells = cells.length === 9;
        const serial = cells.eq(0).text().trim();
        const chargeCell = cells.eq(hasGroupedCells ? 1 : -1);
        const workOrderCell = cells.eq(hasGroupedCells ? 2 : -1);
        const operatorCell = cells.eq(hasGroupedCells ? 3 : -1);
        if (hasGroupedCells) {
          chargeNo = chargeCell.text().trim();
          workOrder = cellTextWithLineBreaks(workOrderCell);
          operatorId = operatorCell.text().trim();
        }

        const batchCell = cells.eq(hasGroupedCells ? 4 : 1);
        const batchText = batchCell.text().replace(/\s+/g, " ").trim();
        const processCell = cells.eq(hasGroupedCells ? 6 : 3);
        const processName = processCell.text().trim();
        const startTime = cells
          .eq(hasGroupedCells ? 7 : 4)
          .text()
          .trim();
        const endTime = cells
          .eq(hasGroupedCells ? 8 : 5)
          .text()
          .trim();
        const machine = cells
          .eq(hasGroupedCells ? 5 : 2)
          .text()
          .trim();

        $(this)
          .empty()
          .append(
            $("<td>").text(serial),
            $("<td>").text(chargeNo),
            $("<td>").text(workOrder),
            $("<td>").text(operatorId),
            $("<td>").text(batchText),
            $("<td>").text(machine),
            $("<td>").text(processName),
            $("<td>").text(startTime),
            $("<td>").text(endTime),
          );
      });

    $(exportTable).find("[rowspan]").removeAttr("rowspan");
    return exportTable;
  }

  function buildReportTable(groups) {
    const table = $("<table>", {
      id: "heattable",
      class: "table table-bordered mb-0",
    });
    const thead = $("<thead>");
    const headerRow = $("<tr>");
    [
      "S.No",
      "Charge No",
      "Work Order",
      "Operator ID",
      "Batch No",
      "Machine",
      "Process Name",
      "Start Time",
      "End Time",
    ].forEach((label) => headerRow.append($("<th>").text(label)));
    thead.append(headerRow);

    const tbody = $("<tbody>");
    (groups || []).forEach((group, groupIndex) => {
      const processes = group.processes || [];
      processes.forEach((process, processIndex) => {
        const row = $("<tr>");
        const isFirst = processIndex === 0;
        row.append(
          $("<td>").text(
            isFirst ? groupIndex + 1 : `${groupIndex + 1}.${processIndex + 1}`,
          ),
        );

        if (isFirst) {
          const chargeCell = $("<td>").text(group.charge_no || "");
          const workOrderCell = $("<td>");
          (group.work_order_details || []).forEach((workOrder, index) => {
            if (index) workOrderCell.append("<br>");
            workOrderCell.append(
              document.createTextNode(
                `${workOrder.wo_no || ""}${workOrder.old_material ? ` (${workOrder.old_material})` : ""}`,
              ),
            );
          });
          const operatorCell = $("<td>").text(group.operator_id || "");
          if (processes.length > 1) {
            chargeCell.attr("rowspan", processes.length);
            workOrderCell.attr("rowspan", processes.length);
            operatorCell.attr("rowspan", processes.length);
          }
          row.append(chargeCell, workOrderCell, operatorCell);
        }

        row.append(
          $("<td>", { class: "ht-report-batch" }).text(
            joinValues(process.batch_no),
          ),
          $("<td>").text(process.scanned_machine || ""),
          $("<td>").text(process.process_name || ""),
          $("<td>").text(process.start_time || ""),
          $("<td>").text(process.end_time || ""),
        );
        tbody.append(row);
      });
    });

    table.append(thead, tbody);
    return table[0];
  }

  setTodayDate();
  updateReportSummary();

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
        reportGroups = Array.isArray(data.records) ? data.records : [];
        let tbody = $("#heattable tbody");
        tbody.empty();
        if (!data.records || data.records.length === 0) {
          $("#no-records-msg").removeClass("d-none");
          updateReportSummary();
          return;
        }
        $("#no-records-msg").addClass("d-none");
        $.each(data.records, function (i, group) {
          const procs = group.processes || [];
          $.each(procs, function (j, proc) {
            const isFirst = j === 0;
            const rowspan = procs.length > 1 ? procs.length : null;
            const batchText = joinValues(proc.batch_no);
            const workOrderText = (group.work_order_details || [])
              .map(
                (w) =>
                  `${escAttr(w.wo_no)}${w.old_material ? " (" + escAttr(w.old_material) + ")" : ""}`,
              )
              .join("<br>");
            const serial = isFirst ? i + 1 : `${i + 1}.${j + 1}`;
            const chargeCell = isFirst
              ? `<td${rowspan ? ` rowspan="${rowspan}"` : ""}>${escAttr(group.charge_no)}</td>`
              : "";
            const woCell = isFirst
              ? `<td${rowspan ? ` rowspan="${rowspan}"` : ""}>${workOrderText}</td>`
              : "";
            const operatorCell = isFirst
              ? `<td${rowspan ? ` rowspan="${rowspan}"` : ""}>${escAttr(group.operator_id)}</td>`
              : "";
            const row = `<tr>
              <td>${serial}</td>
              ${chargeCell}
              ${woCell}
              ${operatorCell}
              <td class="ht-report-batch">${escAttr(batchText)}</td>
              <td>${escAttr(proc.scanned_machine)}</td>
              <td>${escAttr(proc.process_name)}</td>
              <td>${escAttr(proc.start_time)}</td>
              <td>${escAttr(proc.end_time)}</td>
            </tr>`;
            tbody.append(row);
          });
        });
        updateReportSummary();
      },
      error: function () {
        $("#heattable tbody").html(
          '<tr><td colspan="9" class="text-center text-danger">Error loading data</td></tr>',
        );
        updateReportSummary();
      },
    });
  });

  $("#filterBtn").click();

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
    if (!reportGroups.length) {
      alert("No data to export");
      return;
    }
    try {
      const exportTable = buildExcelTable(buildReportTable(reportGroups));
      const wb = XLSX.utils.table_to_book(exportTable, {
        sheet: "Heat Treatment Report",
      });
      XLSX.writeFile(wb, getTodayFileName() + ".xlsx");
    } catch (error) {
      console.error("Heat treatment Excel export failed:", error);
      alert("Unable to create Excel. Please try again.");
    }
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    if (!reportGroups.length) {
      alert("No data to export");
      return;
    }

    const $button = $(this);
    $button.prop("disabled", true);
    $.ajax({
      url: URL_PDF,
      type: "POST",
      data: $("#filterForm").serialize(),
      headers: { "X-CSRFToken": $("[name=csrfmiddlewaretoken]").val() },
      xhrFields: { responseType: "blob" },
      success: function (blob) {
        const downloadUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = downloadUrl;
        link.download = getTodayFileName() + ".pdf";
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(downloadUrl);
      },
      error: function () {
        alert("Unable to create PDF. Please try again.");
      },
      complete: function () {
        $button.prop("disabled", false);
      },
    });
  });
});
