(() => {
  const meta = document.getElementById("fdl-meta")?.dataset || {};
  const QUERY_URL = meta.urlQuery || "";
  const EXPORT_EXCEL_URL = meta.urlExportExcel || "";
  const EXPORT_PDF_URL = meta.urlExportPdf || "";
  const DEFAULT_DATE = meta.defaultDate || "";
  const DEFAULT_HOUR = meta.defaultHour || "0";
  const DEFAULT_PLANT = meta.defaultPlant || "";

  const form = document.getElementById("filterForm");
  const tableBody = document.getElementById("loggerTableBody");
  const paginationControls = document.getElementById("paginationControls");
  const loadingSpinner = document.getElementById("loadingSpinner");
  const resultSummary = document.getElementById("resultSummary");
  const emptyState = document.getElementById("emptyState");
  const hourField = document.getElementById("hourField");

  let currentPage = 1;
  let totalPages = 1;
  let lastFilters = null;

  function getCsrfToken() {
    return document.getElementById("csrfToken")?.value || "";
  }

  function selectedPeriod() {
    const checked = form.querySelector('input[name="period"]:checked');
    return checked ? checked.value : "day";
  }

  function toggleHourField() {
    const show = selectedPeriod() === "hour";
    hourField?.classList.toggle("is-hidden", !show);
  }

  function collectFilters(page = 1) {
    const data = new FormData(form);
    return {
      plant: data.get("plant") || DEFAULT_PLANT,
      furnace: data.get("furnace") || "ALL",
      parameter: data.get("parameter") || "ALL",
      charge_number: (data.get("charge_number") || "").trim(),
      date: data.get("date") || DEFAULT_DATE,
      period: selectedPeriod(),
      hour: data.get("hour") || DEFAULT_HOUR,
      page,
      page_size: 50,
    };
  }

  function filtersToQueryString(filters) {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => {
      if (value !== null && value !== undefined && value !== "") {
        params.set(key, value);
      }
    });
    return params.toString();
  }

  function isAlertValue(parameter, value) {
    const tag = String(parameter || "").toUpperCase();
    const num = Number(value);
    if (!Number.isFinite(num)) {
      return false;
    }
    if (tag.includes("ALARM") && num > 0) {
      return true;
    }
    if (tag.includes("FURNACE_TEMP") && num >= 900) {
      return true;
    }
    if (tag.includes("OIL_TEMP") && num >= 120) {
      return true;
    }
    return false;
  }

  function renderRows(rows) {
    if (!rows || !rows.length) {
      tableBody.innerHTML =
        '<tr><td colspan="8" class="text-center text-muted py-4">No Records Found</td></tr>';
      emptyState?.classList.remove("d-none");
      return;
    }

    emptyState?.classList.add("d-none");
    tableBody.innerHTML = rows
      .map((row) => {
        const alertClass = isAlertValue(row.parameter, row.value)
          ? " is-alert"
          : "";
        return `
          <tr>
            <td>${row.row_num ?? "-"}</td>
            <td>${row.plant ?? "-"}</td>
            <td>${row.furnace ?? "-"}</td>
            <td>${row.charge_number ?? "-"}</td>
            <td><span class="fdl-param-link">${row.parameter ?? "-"}</span></td>
            <td><span class="fdl-value-badge${alertClass}">${row.value ?? "-"}</span></td>
            <td>${row.timestamp ?? "-"}</td>
            <td>${row.remarks ?? ""}</td>
          </tr>
        `;
      })
      .join("");
  }

  function renderPagination(page, pages, total) {
    currentPage = page;
    totalPages = pages;
    paginationControls.innerHTML = "";

    if (pages <= 1) {
      return;
    }

    const createItem = (
      label,
      targetPage,
      disabled = false,
      active = false,
    ) => {
      const li = document.createElement("li");
      li.className = `page-item${disabled ? " disabled" : ""}${active ? " active" : ""}`;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "page-link";
      btn.textContent = label;
      btn.disabled = disabled;
      if (!disabled && !active) {
        btn.addEventListener("click", () => fetchRows(targetPage));
      }
      li.appendChild(btn);
      paginationControls.appendChild(li);
    };

    createItem("Prev", page - 1, page <= 1);
    const windowSize = 5;
    const start = Math.max(1, page - Math.floor(windowSize / 2));
    const end = Math.min(pages, start + windowSize - 1);
    for (let p = start; p <= end; p += 1) {
      createItem(String(p), p, false, p === page);
    }
    createItem("Next", page + 1, page >= pages);

    resultSummary.textContent = `${total.toLocaleString()} results`;
  }

  function setLoading(isLoading) {
    loadingSpinner?.classList.toggle("d-none", !isLoading);
  }

  async function fetchRows(page = 1) {
    if (!QUERY_URL) {
      return;
    }

    const filters = collectFilters(page);
    lastFilters = filters;
    setLoading(true);

    try {
      const response = await fetch(QUERY_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(filters),
        credentials: "same-origin",
      });

      let data = {};
      const raw = await response.text();
      if (raw) {
        try {
          data = JSON.parse(raw);
        } catch (parseError) {
          throw new Error(
            response.ok
              ? "Invalid server response"
              : `Server error (${response.status})`,
          );
        }
      }

      if (!response.ok || data.error) {
        throw new Error(data.error || `Request failed (${response.status})`);
      }

      renderRows(data.rows || []);
      renderPagination(data.page || 1, data.total_pages || 1, data.total || 0);
      if (data.truncated) {
        resultSummary.textContent = `${(data.total || 0).toLocaleString()}+ results (narrow filters)`;
      } else if ((data.total || 0) === 0) {
        resultSummary.textContent = "0 results";
      } else if (data.total_pages <= 1) {
        resultSummary.textContent = `${data.total.toLocaleString()} results`;
      }
    } catch (error) {
      const msg =
        error.message === "Failed to fetch"
          ? "Cannot reach server — check Django is running, then retry."
          : error.message;
      tableBody.innerHTML = `<tr><td colspan="8" class="text-center text-danger py-4">${msg}</td></tr>`;
      resultSummary.textContent = "Error";
      paginationControls.innerHTML = "";
    } finally {
      setLoading(false);
    }
  }

  function resetFilters() {
    form.reset();
    if (DEFAULT_DATE) {
      document.getElementById("datePicker").value = DEFAULT_DATE;
    }
    if (DEFAULT_PLANT) {
      document.getElementById("plantSelect").value = DEFAULT_PLANT;
    }
    document.getElementById("hourSelect").value = DEFAULT_HOUR;
    const dayPeriod = form.querySelector("#period-day");
    if (dayPeriod) {
      dayPeriod.checked = true;
    }
    toggleHourField();
    currentPage = 1;
    tableBody.innerHTML =
      '<tr><td colspan="8" class="text-center text-muted py-4">Use Search to load data logger records.</td></tr>';
    paginationControls.innerHTML = "";
    emptyState?.classList.add("d-none");
    resultSummary.textContent = "Ready";
  }

  function exportExcel() {
    if (!EXPORT_EXCEL_URL) {
      return;
    }
    const filters = lastFilters || collectFilters(1);
    const qs = filtersToQueryString({ ...filters, page: 1 });
    window.location.href = `${EXPORT_EXCEL_URL}?${qs}`;
  }

  async function exportPdfClient(rows) {
    if (typeof window.jspdf === "undefined") {
      alert("PDF library not loaded.");
      return;
    }
    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ orientation: "landscape" });
    doc.setFontSize(12);
    doc.text("Furnace Data Logger Report", 14, 14);

    const head = [
      [
        "#",
        "Plant",
        "SQF",
        "Charge",
        "Parameter",
        "Value",
        "Timestamp",
        "Remarks",
      ],
    ];
    const body = rows.map((row, idx) => [
      String(row.row_num || idx + 1),
      row.plant || "",
      row.furnace || "",
      row.charge_number || "",
      row.parameter || "",
      String(row.value ?? ""),
      row.timestamp || "",
      row.remarks || "",
    ]);

    doc.autoTable({
      head,
      body,
      startY: 20,
      styles: { fontSize: 7 },
      headStyles: { fillColor: [31, 78, 121] },
    });
    doc.save("furnace_data_logger.pdf");
  }

  async function exportPdf() {
    const filters = lastFilters || collectFilters(1);
    const qs = filtersToQueryString({ ...filters, page: 1, format: "json" });

    try {
      const response = await fetch(`${EXPORT_PDF_URL}?${qs}`, {
        credentials: "same-origin",
      });
      const contentType = response.headers.get("content-type") || "";

      if (contentType.includes("application/pdf")) {
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "furnace_data_logger.pdf";
        link.click();
        URL.revokeObjectURL(url);
        return;
      }

      const data = await response.json();
      if (data.error) {
        throw new Error(data.error);
      }
      await exportPdfClient(data.rows || []);
    } catch (error) {
      alert(error.message || "PDF export failed.");
    }
  }

  document
    .getElementById("searchBtn")
    ?.addEventListener("click", () => fetchRows(1));
  document.getElementById("resetBtn")?.addEventListener("click", resetFilters);
  document
    .getElementById("exportExcelBtn")
    ?.addEventListener("click", exportExcel);
  document.getElementById("exportPdfBtn")?.addEventListener("click", exportPdf);

  form.querySelectorAll('input[name="period"]').forEach((input) => {
    input.addEventListener("change", toggleHourField);
  });

  toggleHourField();
})();
