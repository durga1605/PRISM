(function () {
  const metaEl = document.getElementById("assembly-partial-meta");
  const tableEl = document.getElementById("AssemblyReportTable");
  if (!metaEl || !tableEl) {
    return;
  }

  const ASM_FILTER_URL = metaEl.dataset.urlFilter;
  const ROWS_PER_PAGE = 20;
  const LEFT_LOGO = document.querySelector(
    '#assembly-report-section img[alt="PMS Logo"]',
  )?.src;
  const RIGHT_LOGO = document.querySelector(
    '#assembly-report-section img[alt="Right Logo"]',
  )?.src;

  let assemblyTable = null;
  let assemblyLoaded = false;
  let leftLogoBase64 = null;
  let rightLogoBase64 = null;
  let logosLoading = null;

  function readInitialData() {
    const el = document.getElementById("assembly-initial-data");
    if (!el || !el.textContent) {
      return [];
    }
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return [];
    }
  }

  function flattenAssemblyRows(rows) {
    return (rows || []).map((row) => {
      let subprocess = "";
      if (row.subprocess_data) {
        subprocess = Object.values(row.subprocess_data).filter(Boolean).join(", ");
      }
      return {
        createddate: row.createddate || "",
        shift: row.shift || "",
        operator_id: row.operator_id || "",
        machine_id: row.machine_id || "",
        work_order: row.work_order || "",
        process_name: row.process_name || "",
        subprocess_wo: subprocess || "-",
      };
    });
  }

  function setTodayDates() {
    const today = new Date().toISOString().split("T")[0];
    $("#assembly-start-date").val(today);
    $("#assembly-end-date").val(today);
  }

  function refreshTableLayout(table) {
    requestAnimationFrame(function () {
      table.redraw(true);
    });
  }

  function ensureAssemblyTable() {
    if (assemblyTable) {
      return assemblyTable;
    }
    assemblyTable = new Tabulator("#AssemblyReportTable", {
      layout: "fitColumns",
      placeholder: "No data found",
      renderVertical: "basic",
      autoResize: false,
      pagination: "local",
      paginationSize: ROWS_PER_PAGE,
      paginationSizeSelector: false,
      columns: [
        { title: "Date", field: "createddate" },
        { title: "Shift", field: "shift", hozAlign: "center" },
        { title: "Operator", field: "operator_id" },
        { title: "Machine", field: "machine_id" },
        { title: "Assembled Work Order", field: "work_order" },
        { title: "Assembly Process", field: "process_name" },
        { title: "Subprocess WO", field: "subprocess_wo" },
      ],
    });
    return assemblyTable;
  }

  function renderRows(rows) {
    const table = ensureAssemblyTable();
    table.setData(flattenAssemblyRows(rows));
    refreshTableLayout(table);
  }

  function onAssemblyTabShown() {
    window.setTimeout(function () {
      ensureAssemblyTable();
      refreshTableLayout(assemblyTable);
      if (!assemblyLoaded) {
        assemblyLoaded = true;
        setTodayDates();
        $("#assemblyFilterBtn").click();
      }
    }, 50);
  }

  document
    .querySelector('[data-bs-target="#assemblyreport"]')
    ?.addEventListener("shown.bs.tab", onAssemblyTabShown);

  $("#assemblyFilterBtn").click(function () {
    $("#assemblyLoading").removeClass("d-none");
    $.ajax({
      url: ASM_FILTER_URL,
      type: "POST",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      data: $("#assemblyFilterForm").serialize(),
      dataType: "json",
      success: function (res) {
        renderRows(res.report_data || []);
      },
      complete: function () {
        $("#assemblyLoading").addClass("d-none");
      },
      error: function () {
        alert("Error loading assembly report");
      },
    });
  });

  $("#assemblyClearBtn").click(function () {
    $("#assemblyFilterForm")[0].reset();
    setTodayDates();
    $("#assemblyFilterBtn").click();
  });

  function loadImageAsBase64(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = function () {
        const canvas = document.createElement("canvas");
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        canvas.getContext("2d").drawImage(img, 0, 0);
        resolve(canvas.toDataURL("image/png"));
      };
      img.onerror = reject;
      img.src = url;
    });
  }

  function ensureLogosLoaded() {
    if (!LEFT_LOGO || !RIGHT_LOGO) {
      return Promise.reject();
    }
    if (leftLogoBase64 && rightLogoBase64) {
      return Promise.resolve();
    }
    if (!logosLoading) {
      logosLoading = Promise.all([
        loadImageAsBase64(LEFT_LOGO),
        loadImageAsBase64(RIGHT_LOGO),
      ]).then(([l, r]) => {
        leftLogoBase64 = l;
        rightLogoBase64 = r;
      });
    }
    return logosLoading;
  }

  $("#assemblyGenerateExcel").click(function (e) {
    e.preventDefault();
    ensureAssemblyTable().download("xlsx", "Assembly_Report.xlsx", {
      sheetName: "Assembly Report",
    });
  });

  $("#assemblyGeneratePdf").click(function (e) {
    e.preventDefault();
    ensureLogosLoaded()
      .then(function () {
        ensureAssemblyTable().download("pdf", "Assembly_Report.pdf", {
          orientation: "landscape",
          title: " ",
          autoTable: {
            margin: { top: 65 },
            styles: { fontSize: 8 },
            headStyles: { fillColor: [39, 55, 111], textColor: 255 },
            didDrawPage: function (data) {
              const doc = data.doc;
              const w = doc.internal.pageSize.getWidth();
              doc.addImage(leftLogoBase64, "PNG", 20, 15, 55, 18);
              doc.addImage(rightLogoBase64, "PNG", w - 75, 15, 55, 18);
              doc.setFontSize(14);
              doc.text("ASSEMBLY REPORT", w / 2, 32, { align: "center" });
            },
          },
        });
      })
      .catch(function () {
        alert("Could not load logos for PDF");
      });
  });

  setTodayDates();
  if (document.querySelector("#assemblyreport.show.active")) {
    onAssemblyTabShown();
  }
})();
