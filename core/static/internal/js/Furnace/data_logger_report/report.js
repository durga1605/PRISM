(() => {
  const meta = document.getElementById("fdl-meta")?.dataset || {};
  const QUERY_URL = meta.urlQuery || "";
  const EXPORT_EXCEL_URL = meta.urlExportExcel || "";
  const EXPORT_PDF_URL = meta.urlExportPdf || "";
  const LOGO_LEFT_URL = meta.logoLeft || "";
  const LOGO_RIGHT_URL = meta.logoRight || "";
  const DEFAULT_DATE = meta.defaultDate || "";
  const DEFAULT_HOUR = meta.defaultHour || "0";
  const DEFAULT_PLANT = meta.defaultPlant || "";

  const form = document.getElementById("filterForm");
  const tableBody = document.getElementById("loggerTableBody");
  const heatTreatmentTableBody = document.getElementById(
    "heatTreatmentTableBody",
  );
  const heatTreatmentSummary = document.getElementById("heatTreatmentSummary");
  const telemetrySummary = document.getElementById("telemetrySummary");
  const paginationControls = document.getElementById("paginationControls");
  const loadingSpinner = document.getElementById("loadingSpinner");
  const resultSummary = document.getElementById("resultSummary");
  const emptyState = document.getElementById("emptyState");
  const hourField = document.getElementById("hourField");

  let currentPage = 1;
  let totalPages = 1;
  let lastFilters = null;
  let selectedCharge = null;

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

  function renderHeatTreatmentRows(rows) {
    if (!heatTreatmentTableBody) {
      return;
    }

    if (!rows || !rows.length) {
      heatTreatmentTableBody.innerHTML =
        '<tr><td colspan="10" class="text-center text-muted py-4">No heat treatment charges found for selected filters.</td></tr>';
      if (heatTreatmentSummary) {
        heatTreatmentSummary.textContent = "0 charges";
      }
      return;
    }

    heatTreatmentTableBody.innerHTML = rows
      .map(
        (row, index) => `
          <tr data-charge-index="${index}" tabindex="0" role="button">
            <td>${row.row_num ?? "-"}</td>
            <td>${row.charge_number ?? "-"}</td>
            <td>${row.batch_numbers ?? "-"}</td>
            <td>${row.operator_id ?? "-"}</td>
            <td>${row.machine ?? "-"}</td>
            <td>${row.process_name ?? "-"}</td>
            <td>${row.start_time ?? "-"}</td>
            <td>${row.end_time ?? "-"}</td>
            <td>${row.duration ?? "-"}</td>
            <td>${row.work_orders ?? "-"}</td>
          </tr>
        `,
      )
      .join("");

    heatTreatmentTableBody
      .querySelectorAll("tr[data-charge-index]")
      .forEach((tr) => {
        const row = rows[Number(tr.dataset.chargeIndex)];
        tr.addEventListener("click", () => fetchChargeTelemetry(row, tr));
        tr.addEventListener("keydown", (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            fetchChargeTelemetry(row, tr);
          }
        });
      });

    if (heatTreatmentSummary) {
      heatTreatmentSummary.textContent = `${rows.length.toLocaleString()} charge${rows.length === 1 ? "" : "s"}`;
    }
  }

  function renderRows(rows) {
    if (!rows || !rows.length) {
      tableBody.innerHTML =
        '<tr><td colspan="8" class="text-center text-muted py-4">No telemetry variations found for selected filters.</td></tr>';
      emptyState?.classList.remove("d-none");
      if (telemetrySummary) {
        telemetrySummary.textContent = "0 changes";
      }
      return;
    }

    emptyState?.classList.add("d-none");
    if (telemetrySummary) {
      telemetrySummary.textContent = "Value changes only";
    }
    tableBody.innerHTML = rows
      .map((row) => {
        const alertClass = isAlertValue(row.parameter, row.value)
          ? " is-alert"
          : "";
        const remarks = row.remarks
          ? `<span class="fdl-remark-badge">${row.remarks}</span>`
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
            <td>${remarks}</td>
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
        btn.addEventListener("click", () => {
          const nextFilters = lastFilters
            ? { ...lastFilters, page: targetPage }
            : null;
          fetchRows(
            targetPage,
            nextFilters,
            Boolean(nextFilters?.charge_start),
          );
        });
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

    resultSummary.textContent = `${total.toLocaleString()} changes`;
  }

  function setLoading(isLoading) {
    loadingSpinner?.classList.toggle("d-none", !isLoading);
  }

  async function fetchRows(
    page = 1,
    requestFilters = null,
    preserveCharges = false,
  ) {
    if (!QUERY_URL) {
      return;
    }

    const filters = requestFilters || collectFilters(page);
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

      if (!preserveCharges) {
        renderHeatTreatmentRows(data.heat_treatment_rows || []);
      }
      renderRows(data.rows || []);
      renderPagination(data.page || 1, data.total_pages || 1, data.total || 0);
      const label = data.variation_mode ? "changes" : "results";
      const htTotal = data.heat_treatment_total || 0;
      if (data.truncated) {
        resultSummary.textContent = `${(data.total || 0).toLocaleString()}+ ${label} | ${htTotal} charges`;
      } else if ((data.total || 0) === 0 && htTotal === 0) {
        resultSummary.textContent = "No data";
      } else if (data.total_pages <= 1) {
        resultSummary.textContent = `${(data.total || 0).toLocaleString()} ${label} | ${htTotal} charges`;
      }
    } catch (error) {
      const msg =
        error.message === "Failed to fetch"
          ? "Cannot reach server — check Django is running, then retry."
          : error.message;
      if (heatTreatmentTableBody) {
        heatTreatmentTableBody.innerHTML = `<tr><td colspan="10" class="text-center text-danger py-4">${msg}</td></tr>`;
      }
      tableBody.innerHTML = `<tr><td colspan="8" class="text-center text-danger py-4">${msg}</td></tr>`;
      resultSummary.textContent = "Error";
      paginationControls.innerHTML = "";
    } finally {
      setLoading(false);
    }
  }

  function fetchChargeTelemetry(charge, rowElement) {
    if (!charge?.start_iso || !charge?.end_iso || !charge.charge_number) {
      return;
    }
    selectedCharge = charge;
    heatTreatmentTableBody
      ?.querySelectorAll("tr[data-charge-index]")
      .forEach((row) => row.classList.remove("is-selected"));
    rowElement?.classList.add("is-selected");

    const filters = {
      ...collectFilters(1),
      charge_number: charge.charge_number === "-" ? "" : charge.charge_number,
      charge_start: charge.start_iso,
      charge_end: charge.end_iso,
      charge_furnace: charge.furnace_number || charge.machine,
    };
    fetchRows(1, filters, true);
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
    selectedCharge = null;
    if (heatTreatmentTableBody) {
      heatTreatmentTableBody.innerHTML =
        '<tr><td colspan="10" class="text-center text-muted py-4">Use Search to load heat treatment charge details.</td></tr>';
    }
    if (heatTreatmentSummary) {
      heatTreatmentSummary.textContent = "Use Search to load charge details";
    }
    if (telemetrySummary) {
      telemetrySummary.textContent = "Value changes only";
    }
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

  function loadLogoAsDataUrl(url) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = function () {
        const canvas = document.createElement("canvas");
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext("2d");
        if (!context) {
          reject(new Error("Could not prepare report logo."));
          return;
        }
        context.drawImage(image, 0, 0);
        resolve(canvas.toDataURL("image/png"));
      };
      image.onerror = function () {
        reject(new Error("Could not load report logo: " + url));
      };
      image.src = url;
    });
  }

  async function exportPdfClient(rows, heatTreatmentRows) {
    if (typeof window.jspdf === "undefined") {
      alert("PDF library not loaded.");
      return;
    }
    const [leftLogo, rightLogo] = await Promise.all([
      loadLogoAsDataUrl(LOGO_LEFT_URL),
      loadLogoAsDataUrl(LOGO_RIGHT_URL),
    ]);
    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ orientation: "landscape" });
    const drawPageHeader = function (data) {
      const pageWidth = data.doc.internal.pageSize.getWidth();
      data.doc.addImage(leftLogo, "PNG", 14, 5, 42, 12);
      data.doc.addImage(rightLogo, "PNG", pageWidth - 56, 5, 42, 12);
      data.doc.setFont("helvetica", "bold");
      data.doc.setFontSize(13);
      data.doc.setTextColor(39, 55, 111);
      data.doc.text("FURNACE DATA LOGGER REPORT", pageWidth / 2, 12, {
        align: "center",
      });
      data.doc.setFont("helvetica", "normal");
      data.doc.setFontSize(7);
      data.doc.setTextColor(100);
      data.doc.text(
        `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
        pageWidth / 2,
        20,
        { align: "center" },
      );
      data.doc.setDrawColor(39, 55, 111);
      data.doc.setLineWidth(0.5);
      data.doc.line(14, 24, pageWidth - 14, 24);
      data.doc.setDrawColor(145, 22, 22);
    };
    let startY = 29;

    if (heatTreatmentRows && heatTreatmentRows.length) {
      doc.setFontSize(10);
      doc.text("Heat Treatment Charges", 14, startY);
      startY += 5;
      doc.autoTable({
        head: [
          [
            "#",
            "Charge",
            "Batch",
            "Operator",
            "Machine",
            "Process",
            "Start",
            "End",
            "Duration",
            "Work Orders",
          ],
        ],
        body: heatTreatmentRows.map((row, idx) => [
          String(row.row_num || idx + 1),
          row.charge_number || "",
          row.batch_numbers || "",
          row.operator_id || "",
          row.machine || "",
          row.process_name || "",
          row.start_time || "",
          row.end_time || "",
          row.duration || "",
          row.work_orders || "",
        ]),
        startY,
        margin: { top: 29, bottom: 18, left: 14, right: 14 },
        styles: { fontSize: 6 },
        headStyles: { fillColor: [145, 22, 22] },
        didDrawPage: drawPageHeader,
      });
      startY = doc.lastAutoTable.finalY + 10;
      doc.text("Telemetry Variations", 14, startY);
      startY += 5;
    }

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
      startY,
      margin: { top: 29, bottom: 18, left: 14, right: 14 },
      styles: { fontSize: 7 },
      headStyles: { fillColor: [145, 22, 22] },
      didDrawPage: drawPageHeader,
    });
    const pageCount = doc.internal.getNumberOfPages();
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
      doc.setPage(pageNumber);
      doc.setDrawColor(39, 55, 111);
      doc.setLineWidth(0.3);
      doc.line(14, pageHeight - 15, pageWidth - 14, pageHeight - 15);
      doc.setFont("helvetica", "normal");
      doc.setFontSize(7);
      doc.setTextColor(100);
      doc.text(
        `Page ${pageNumber} of ${pageCount}`,
        pageWidth - 14,
        pageHeight - 7,
        { align: "right" },
      );
    }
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
      await exportPdfClient(data.rows || [], data.heat_treatment_rows || []);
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
  fetchRows(1);
})();
