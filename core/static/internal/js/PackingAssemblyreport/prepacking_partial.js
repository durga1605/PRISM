(function () {
  const metaEl = document.getElementById("prepacking-report-partial-meta");
  const tableEl = document.getElementById("PrepackingReportTable");
  if (!metaEl || !tableEl) {
    return;
  }

  const PREPACK_FILTER_URL = metaEl.dataset.urlFilter;
  const ROWS_PER_PAGE = 20;

  function readInitialData() {
    const el = document.getElementById("prepacking-initial-data");
    if (!el || !el.textContent) {
      return [];
    }
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return [];
    }
  }

  function flattenPrepackingDocs(docs) {
    const rows = [];
    let sl = 1;
    (docs || []).forEach((doc) => {
      const entries = Object.entries(doc.subprocess_data || {});
      if (!entries.length) {
        rows.push({
          sl_no: sl++,
          datetime: doc.submitted_at || "",
          operator_id: doc.operator_id || "",
          machine_id: doc.machine_id || "",
          part_name: doc.process_name || "",
          part_qr: doc.qr_code || "",
          workorder: "",
          description: "",
        });
        return;
      }
      entries.forEach(([desc, wo]) => {
        rows.push({
          sl_no: sl,
          datetime: doc.submitted_at || "",
          operator_id: doc.operator_id || "",
          machine_id: doc.machine_id || "",
          part_name: doc.process_name || "",
          part_qr: doc.qr_code || "",
          workorder: wo || "",
          description: desc || "",
        });
      });
      sl++;
    });
    return rows;
  }

  function setTodayDates() {
    const today = new Date().toISOString().split("T")[0];
    $("#prepacking-start-date").val(today);
    $("#prepacking-end-date").val(today);
  }

  const prepackTable = new Tabulator("#PrepackingReportTable", {
    layout: "fitColumns",
    placeholder: "No data found",
    renderVertical: "basic",
    autoResize: false,
    pagination: "local",
    paginationSize: ROWS_PER_PAGE,
    paginationSizeSelector: false,
    columns: [
      { title: "SL NO", field: "sl_no", hozAlign: "center", width: 70 },
      { title: "Date & Time", field: "datetime" },
      { title: "Operator", field: "operator_id" },
      { title: "Machine", field: "machine_id" },
      { title: "Part Name", field: "part_name" },
      { title: "Part QR", field: "part_qr" },
      { title: "Workorder", field: "workorder" },
      { title: "Description", field: "description" },
    ],
  });

  function renderRows(docs) {
    const flat = flattenPrepackingDocs(docs);
    prepackTable.setData(flat);
    $("#totalRecords").text((docs || []).length);
    window.requestAnimationFrame(function () {
      prepackTable.redraw(true);
    });
  }

  $('button[data-bs-target="#prepackingreport"]').on(
    "shown.bs.tab",
    function () {
      prepackTable.redraw(true);
    },
  );

  $("#prepackingFilterBtn").click(function () {
    $("#prepackingLoading").removeClass("d-none");
    $.ajax({
      url: PREPACK_FILTER_URL,
      type: "POST",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      data: $("#prepackingFilterForm").serialize(),
      dataType: "json",
      success: function (res) {
        renderRows(res.documents || []);
      },
      complete: function () {
        $("#prepackingLoading").addClass("d-none");
      },
      error: function () {
        alert("Error loading prepacking report");
      },
    });
  });

  $("#prepackingClearBtn").click(function () {
    $("#prepackingFilterForm")[0].reset();
    setTodayDates();
    $("#prepackingFilterBtn").click();
  });

  $("#prepackingGenerateExcel").click(function (e) {
    e.preventDefault();
    prepackTable.download("xlsx", "PrePacking_Report.xlsx", {
      sheetName: "PrePacking Report",
    });
  });

  setTodayDates();
  // Default tab on load — fetch today's data without manual Filter click
  window.setTimeout(function () {
    $("#prepackingFilterBtn").click();
  }, 0);
})();
