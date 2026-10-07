const _meta = document.getElementById("heattreatment-report-meta").dataset;
const URL_FILTER = _meta.urlFilter;
const URL_CHARGE_NOS = _meta.urlChargeNos;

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
        let tbody = $("#heattable tbody");
        tbody.empty();
        if (!data.records || data.records.length === 0) {
          $("#no-records-msg").removeClass("d-none");
          return;
        }
        $("#no-records-msg").addClass("d-none");
        $.each(data.records, function (i, group) {
          const procs = group.processes || [];
          $.each(procs, function (j, proc) {
            const isFirst = j === 0;
            const rowspan = procs.length > 1 ? procs.length : null;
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
              ? `<td rowspan="${rowspan}">${escAttr(group.charge_no)}</td>`
              : "";
            const woCell = isFirst
              ? `<td rowspan="${rowspan}"><ul class="mb-0 ps-3">${woList}</ul></td>`
              : "";
            const operatorCell = isFirst
              ? `<td rowspan="${rowspan}">${escAttr(group.operator_id)}</td>`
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
    let table = document.getElementById("heattable");
    if (!table) {
      alert("No data to export");
      return;
    }
    let backupHTML = table.innerHTML;
    $("#heattable tbody tr").each(function () {
      let cells = $(this).find("td");
      let batchCell = cells.eq(4);
      let batchValues = [];
      batchCell.find("li").each(function () {
        batchValues.push($(this).text().trim());
      });
      batchCell.text(batchValues.join(", "));
      let woCell = cells.eq(2);
      let woValues = [];
      woCell.find("li").each(function () {
        woValues.push($(this).text().trim());
      });
      woCell.text(woValues.join(", "));
    });
    let wb = XLSX.utils.table_to_book(table, {
      sheet: "Heat Treatment Report",
    });
    XLSX.writeFile(wb, getTodayFileName() + ".xlsx");
    table.innerHTML = backupHTML;
  });

  $("#generatePdf").click(function (e) {
    e.preventDefault();

    let element = document.getElementById("report-section");
    if (!element) {
      alert("No data to export");
      return;
    }

    var opt = {
      margin: 0.1,
      filename: getTodayFileName() + ".pdf",
      image: { type: "jpeg", quality: 0.98 },
      html2canvas: { scale: 2 },
      jsPDF: {
        unit: "in",
        format: "a4",
        orientation: "landscape",
      },
    };

    html2pdf().from(element).set(opt).save();
  });
});
