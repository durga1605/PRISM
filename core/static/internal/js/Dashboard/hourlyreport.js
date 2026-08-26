(function () {
  "use strict";

  const meta = document.getElementById("hourly-meta")?.dataset || {};
  const URL_API = meta.urlHourly || "";

  const $from = document.getElementById("from_dt");
  const $to = document.getElementById("to_dt");
  const $machine = document.getElementById("machine_sel");
  const $loadBtn = document.getElementById("loadBtn");
  const $clearBtn = document.getElementById("clearBtn");
  const $excelBtn = document.getElementById("generateExcel");
  const $pdfBtn = document.getElementById("generatePdf");
  const $loading = document.getElementById("loading");
  const $error = document.getElementById("hourly_error");
  const $tableEl = document.getElementById("hourlyTable");

  let activeController = null;
  let loadCache = null;

  const table = new Tabulator("#hourlyTable", {
    renderVertical: "basic",
    autoResize: false,
    layout: "fitData",
    pagination: "local",
    paginationSize: 25,
    placeholder: "No hourly data available.",
    headerFilterLiveFilter: true,
    headerFilterPlaceholder: "Filter...",

    rowFormatter: function (row) {
      const data = row.getData();

      // Highlight the final Machine Total row
      if (data._isTotalRow) {
        row.getElement().style.fontWeight = "bold";
        row.getElement().style.backgroundColor = "#f0f0f0";
      }
    },

    columns: [
      {
        title: "Hour (IST)",
        field: "hour",
        width: 160,
        hozAlign: "left",
        headerHozAlign: "center",
        frozen: true,
      },
    ],
  });

  function setLoading(visible) {
    if ($loading) $loading.classList.toggle("d-none", !visible);
  }

  function showError(msg) {
    if (!$error) {
      alert(msg);
      return;
    }

    $error.textContent = msg || "";
    $error.classList.toggle("d-none", !msg);
  }

  function clearError() {
    showError("");
  }

  function fmtLocal(d) {
    const pad = (n) => String(n).padStart(2, "0");

    return (
      d.getFullYear() +
      "-" +
      pad(d.getMonth() + 1) +
      "-" +
      pad(d.getDate()) +
      "T" +
      pad(d.getHours()) +
      ":" +
      pad(d.getMinutes())
    );
  }

  function defaultRange() {
    const now = new Date(
      new Date().toLocaleString("en-US", {
        timeZone: "Asia/Kolkata",
      }),
    );

    let start = new Date(
      now.getFullYear(),
      now.getMonth(),
      now.getDate(),
      8,
      0,
    );

    if (now < start) {
      start = new Date(start.getTime() - 24 * 60 * 60 * 1000);
    }

    const end = new Date(
      now.getFullYear(),
      now.getMonth(),
      now.getDate(),
      now.getHours(),
      now.getMinutes(),
    );

    return {
      start,
      end,
    };
  }

  // ------------------------------------------------------------
  // Add Machine Total row
  // ------------------------------------------------------------
  function addMachineTotalRow(columns, rows) {
    if (!rows || !rows.length) {
      return rows;
    }

    const totalRow = {
      hour: "Machine Total",
      _isTotalRow: true,
    };

    let grandTotal = 0;

    columns.forEach(function (col) {
      const field = col.field;

      // Skip Hour column
      if (field === "hour") {
        return;
      }

      // Calculate machine total
      // For "_total", this will calculate the grand total.
      const total = rows.reduce(function (sum, row) {
        return sum + (Number(row[field]) || 0);
      }, 0);

      totalRow[field] = total;

      if (field !== "_total") {
        grandTotal += total;
      }
    });

    // Grand total of all machines
    totalRow["_total"] = grandTotal;

    return rows.concat([totalRow]);
  }

  function loadReport() {
    const fromVal = $from?.value || "";
    const toVal = $to?.value || "";
    const machineVal = ($machine?.value || "").trim();

    if (!fromVal || !toVal) {
      showError("Please select both From and To date/time.");
      return;
    }

    clearError();
    setLoading(true);

    const params = new URLSearchParams({
      from: fromVal,
      to: toVal,
    });

    if (machineVal) {
      params.set("machine", machineVal);
    }

    const cacheKey = `hourly:v8:${fromVal}:${toVal}:${machineVal || "ALL"}`;

    // Use cached data
    if (loadCache && loadCache.key === cacheKey) {
      table.setColumns(loadCache.columns);
      table.setData(loadCache.rows);
      table.redraw();

      setLoading(false);
      return;
    }

    if (activeController) {
      activeController.abort();
    }

    const controller = new AbortController();
    activeController = controller;

    // All machines may hit live MT-Link for empty ones — allow up to ~60s
    const timeoutMs = machineVal ? 50000 : 70000;

    const timeoutId = setTimeout(function () {
      controller.abort();
    }, timeoutMs);

    const headers = {};

    if (typeof getCSRFToken === "function") {
      headers["X-CSRFToken"] = getCSRFToken();
    }

    fetch(URL_API + "?" + params.toString(), {
      credentials: "same-origin",
      headers: headers,
      signal: controller.signal,
      cache: "no-store",
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return {
            ok: res.ok,
            data: data,
          };
        });
      })

      .then(function (result) {
        if (!result.ok) {
          showError(result.data.error || "Failed to load report.");
          return;
        }

        const data = result.data;

        const columns = data.columns || [];
        const rows = data.rows || [];

        // ------------------------------------------------------
        // Add Machine Total row at the bottom
        // ------------------------------------------------------
        const rowsWithTotal = addMachineTotalRow(columns, rows);

        // Cache the data including the total row
        loadCache = {
          key: cacheKey,
          columns: columns,
          rows: rowsWithTotal,
        };

        table.setColumns(columns);
        table.setData(rowsWithTotal);
        table.redraw();
      })

      .catch(function (err) {
        if (err.name === "AbortError") {
          showError(
            "Request timed out. Try a shorter date range or one machine.",
          );
        } else {
          console.error("Hourly report loading failed:", err);
          showError("Something went wrong while loading report.");
        }
      })

      .finally(function () {
        clearTimeout(timeoutId);
        setLoading(false);
      });
  }

  function clearFilters() {
    const range = defaultRange();

    if ($from) {
      $from.value = fmtLocal(range.start);
    }

    if ($to) {
      $to.value = fmtLocal(range.end);
    }

    if ($machine) {
      $machine.value = "";
    }

    loadCache = null;

    clearError();
    loadReport();
  }

  function exportExcel() {
    const rows = table.getData();

    if (!rows || !rows.length) {
      showError("No data to export.");
      return;
    }

    if (typeof XLSX === "undefined") {
      showError("Excel export unavailable. Missing XLSX library.");
      return;
    }

    try {
      clearError();

      const headers = table.getColumns().map(function (c) {
        return c.getDefinition().title;
      });

      const fields = table.getColumns().map(function (c) {
        return c.getField();
      });

      const data = [headers];

      rows.forEach(function (row) {
        data.push(
          fields.map(function (f) {
            return row[f] != null ? row[f] : "";
          }),
        );
      });

      const ws = XLSX.utils.aoa_to_sheet(data);
      const wb = XLSX.utils.book_new();

      XLSX.utils.book_append_sheet(wb, ws, "Hourly Report");

      XLSX.writeFile(wb, "hourly_machine_report.xlsx");
    } catch (err) {
      console.error("Excel export failed", err);
      showError("Failed to generate Excel.");
    }
  }

  function exportPdf() {
    const rows = table.getData();

    if (!rows || !rows.length) {
      showError("No data to export.");
      return;
    }

    if (typeof window.jspdf === "undefined") {
      showError("PDF export unavailable.");
      return;
    }

    try {
      clearError();

      const { jsPDF } = window.jspdf;

      const doc = new jsPDF({
        orientation: "landscape",
        unit: "pt",
        format: "a4",
      });

      doc.setFontSize(14);

      doc.text("Hourly Machine Report", 40, 40);

      doc.setFontSize(9);

      doc.text(
        "Generated: " +
          new Date().toLocaleString("en-IN", {
            timeZone: "Asia/Kolkata",
          }),
        40,
        58,
      );

      const columns = table.getColumns().map(function (c) {
        return {
          title: c.getDefinition().title,
          dataKey: c.getField(),
        };
      });

      const body = rows.map(function (row) {
        return columns.map(function (col) {
          return row[col.dataKey] != null ? row[col.dataKey] : "";
        });
      });

      doc.autoTable({
        startY: 72,

        head: [
          columns.map(function (c) {
            return c.title;
          }),
        ],

        body: body,

        theme: "grid",

        styles: {
          fontSize: 8,
          cellPadding: 4,
        },

        headStyles: {
          fillColor: [39, 55, 111],
          textColor: 255,
        },

        alternateRowStyles: {
          fillColor: [245, 247, 250],
        },

        margin: {
          left: 40,
          right: 40,
        },
      });

      doc.save("hourly_machine_report.pdf");
    } catch (err) {
      console.error("PDF export failed", err);
      showError("Failed to generate PDF.");
    }
  }

  // ------------------------------------------------------------
  // Horizontal mouse wheel scrolling
  // ------------------------------------------------------------
  if ($tableEl) {
    $tableEl.addEventListener(
      "wheel",
      function (e) {
        const scroller = this.querySelector(".tabulator-tableholder");

        if (!scroller) return;

        const atLeft = scroller.scrollLeft === 0;

        const atRight =
          scroller.scrollLeft + scroller.clientWidth >=
          scroller.scrollWidth - 1;

        if (
          e.deltaY !== 0 &&
          !(atLeft && e.deltaY < 0) &&
          !(atRight && e.deltaY > 0)
        ) {
          e.preventDefault();

          scroller.scrollLeft += e.deltaY * 2;
        }
      },
      {
        passive: false,
      },
    );
  }

  // ------------------------------------------------------------
  // Button events
  // ------------------------------------------------------------
  if ($loadBtn) {
    $loadBtn.addEventListener("click", loadReport);
  }

  if ($clearBtn) {
    $clearBtn.addEventListener("click", clearFilters);
  }

  if ($excelBtn) {
    $excelBtn.addEventListener("click", exportExcel);
  }

  if ($pdfBtn) {
    $pdfBtn.addEventListener("click", exportPdf);
  }

  // ------------------------------------------------------------
  // Enter in date fields → load
  // ------------------------------------------------------------
  [$from, $to].forEach(function (el) {
    if (!el) return;

    el.addEventListener("keydown", function (e) {
      if (e.key === "Enter") {
        e.preventDefault();
        loadReport();
      }
    });
  });

  // ------------------------------------------------------------
  // Machine selection
  // ------------------------------------------------------------
  if ($machine) {
    $machine.addEventListener("change", function () {
      loadCache = null;
      loadReport();
    });
  }

  // ------------------------------------------------------------
  // Initial load
  // ------------------------------------------------------------
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", loadReport);
  } else {
    loadReport();
  }
})();
