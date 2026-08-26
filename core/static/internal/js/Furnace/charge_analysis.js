document.addEventListener("DOMContentLoaded", () => {
  const _meta = document.getElementById("charge-analysis-meta").dataset;
  const API_URL = _meta.urlApi;
  const PLANT_CODE = _meta.plantCode || "";
  const DEFAULT_MONTH = _meta.defaultMonth || "";
  const TREND_URL = _meta.trendUrl || "";

  // Charge Single Report renderer — shared module, same multi-axis chart as the
  // furnace trend dashboard "Single Report".
  const chargeReport =
    typeof SingleReportChart !== "undefined"
      ? SingleReportChart.create({
          containerId: "charge_report_chart_container",
          legendId: "charge_report_legend",
          loadingId: "charge_report_loading",
          excelBtnId: "charge-report-excel-btn",
          imgBtnId: "charge-report-img-btn",
          printBtnId: "charge-report-print-btn",
          modalId: "chargeSingleReportModal",
          titleId: "chargeSingleReportTitle",
          subtitleId: "chargeSingleReportSubtitle",
          emptyMessage: "No telemetry data for this charge window.",
          imgBtnLabel: "Image",
        })
      : null;
  const runBtn = document.getElementById("runAnalysisBtn");
  const monthFilter = document.getElementById("monthFilter");
  const machineFilter = document.getElementById("machineFilter");
  const statusFilter = document.getElementById("statusFilter");
  const cpSetpoints = () =>
    Array.from(document.querySelectorAll(".cp-setpoint")).map((el) =>
      toNumber(el.value, 90),
    );
  const redCount = document.getElementById("redCount");
  const greenCount = document.getElementById("greenCount");
  const redPercent = document.getElementById("redPercent");
  const ruleNote = document.getElementById("ruleNote");
  const analysisRows = document.getElementById("analysisRows");
  const defaultText = "Run RED/GREEN Analysis";
  const toNumber = (v, fallback) => {
    const n = Number(v);
    return Number.isFinite(n) ? n : fallback;
  };

  function formatWorkOrders(workOrders) {
    if (!workOrders || !workOrders.length) return "-";
    return workOrders
      .map((wo) => {
        if (wo && typeof wo === "object") {
          const no = wo.workorder_no || wo.work_order || "";
          const part = wo.part_no || wo.op_oldmaterial || "";
          if (no && part) return `${no} - ${part}`;
          return no || part || "";
        }
        return String(wo || "");
      })
      .filter(Boolean)
      .join(", ");
  }

  function rowHtml(row) {
    const statusClass = row.status === "RED" ? "pill-red" : "pill-green";
    const violated = (row.violated_kpis || []).join(", ") || "-";
    const workOrders = formatWorkOrders(row.work_orders);
    return `
                <tr class="analysis-row-clickable" data-charge-no="${row.charge_no || ""}" data-machine-id="${row.machine_id || ""}" data-machine="${row.machine || ""}" data-start-date="${row.start_date || ""}" data-start-time="${row.start_time || ""}" data-end-date="${row.end_date || ""}" data-end-time="${row.end_time || ""}">
                    <td>${row.charge_no || "-"}</td>
                    <td>${row.machine || "-"}</td>
                    <td>${row.start || "-"}</td>
                    <td>${row.end || "-"}</td>
                    <td><span class="pill ${statusClass}">${row.status || "-"}</span></td>
                    <td class="center-cell"><button class="detail-btn" type="button">${row.violations || 0} Details</button></td>
                    <td class="kpi-cell">${violated}</td>
                    <td class="why-cell">${workOrders}</td>
                </tr>
            `;
  }

  async function runAnalysis() {
    runBtn.classList.add("running");
    runBtn.textContent = "Running...";
    try {
      const payload = {
        month: monthFilter.value,
        machine: machineFilter.value,
        status: statusFilter.value,
        cp_threshold: 90,
        window_minutes: 10,
        default_cp_sp: Math.max(90, ...cpSetpoints()),
      };

      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 120000);
      const url = new URL(API_URL, window.location.origin);
      if (PLANT_CODE) {
        url.searchParams.set("plant_code", PLANT_CODE);
      }
      const response = await fetch(url.toString(), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": _meta.csrfToken || "",
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(payload),
        signal: controller.signal,
        credentials: "same-origin",
      });
      clearTimeout(timeoutId);
      const data = await response.json();
      if (!response.ok || data.error) {
        throw new Error(data.error || "Failed to run analysis");
      }

      const summary = data.summary || {};
      const rows = data.rows || [];
      const meta = data.meta || {};
      redCount.textContent = summary.red ?? 0;
      greenCount.textContent = summary.green ?? 0;
      redPercent.textContent = `${summary.red_pct ?? 0}%`;
      ruleNote.textContent = `(done) machine=${machineFilter.value} processed=${meta.processed ?? 0} written=${meta.written ?? 0} skipped invalid=${meta.skipped_invalid ?? 0} failed=${meta.failed ?? 0} source=${meta.opc_collection || "-"}`;
      analysisRows.innerHTML = rows.map(rowHtml).join("");
    } catch (error) {
      const msg =
        error.name === "AbortError"
          ? "Request timeout after 120s (check DB query/index/collection mapping)."
          : error.message;
      ruleNote.textContent = `(failed) ${msg}`;
      analysisRows.innerHTML = "";
    } finally {
      runBtn.classList.remove("running");
      runBtn.textContent = defaultText;
    }
  }

  function currentMonthKey() {
    if (DEFAULT_MONTH) {
      return DEFAULT_MONTH;
    }
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    return `${y}-${m}`;
  }

  monthFilter.value = currentMonthKey();
  runBtn.addEventListener("click", runAnalysis);
  monthFilter.addEventListener("change", runAnalysis);
  machineFilter.addEventListener("change", runAnalysis);
  statusFilter.addEventListener("change", runAnalysis);

  document.getElementById("analysisRows")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (btn && btn.classList.contains("detail-btn")) {
      return;
    }
    const row = e.target.closest("tr");
    if (!row) return;
    const chargeNo = row.dataset.chargeNo;
    const machineId = row.dataset.machineId;
    const startDate = row.dataset.startDate;
    const startTime = row.dataset.startTime;
    const endDate = row.dataset.endDate;
    const endTime = row.dataset.endTime;
    if (chargeNo && machineId) {
      navigateToChargeReport(chargeNo, machineId);
    }
  });

  if (chargeReport) {
    document
      .getElementById("chargeSingleReportModal")
      ?.addEventListener("hidden.bs.modal", () => chargeReport.destroy());
    document
      .getElementById("charge-report-print-btn")
      ?.addEventListener("click", () => window.print());
    document
      .getElementById("charge-report-img-btn")
      ?.addEventListener("click", () => chargeReport.downloadImage());
    document
      .getElementById("charge-report-excel-btn")
      ?.addEventListener("click", () => chargeReport.downloadExcel());
  }

  function navigateToChargeReport(chargeNo, machineId) {
    const url = `/furnace/charge/${encodeURIComponent(machineId || "")}/${encodeURIComponent(chargeNo || "")}/report/`;
    window.location.href = url;
  }

  async function openChargeSingleReportModal(
    chargeNo,
    machineId,
    startDate,
    startTime,
    endDate,
    endTime,
  ) {
    const modalEl = document.getElementById("chargeSingleReportModal");
    if (!modalEl || !chargeReport || typeof bootstrap === "undefined") return;

    chargeReport.setLoading(true);
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();

    const params = new URLSearchParams();
    if (PLANT_CODE) params.set("plant_code", PLANT_CODE);
    params.set("machine", machineId || "SQF1");
    if (startDate) params.set("start_date", startDate);
    if (endDate) params.set("end_date", endDate);
    if (startTime) params.set("time_from", startTime);
    if (endTime) params.set("time_to", endTime);

    let payload = null;
    try {
      const resp = await fetch(`${TREND_URL}?${params}`, {
        credentials: "same-origin",
        cache: "no-store",
        headers: { "X-Requested-With": "XMLHttpRequest" },
      });
      const text = await resp.text();
      const data = text ? JSON.parse(text) : {};
      if (resp.ok && !data.error) payload = data;
    } catch (e) {
      payload = null;
    }

    await SingleReportChart.waitForModalShown(modalEl);
    chargeReport.setLoading(false);

    const machine = machineId || "—";
    const dateRange =
      startDate && endDate && startDate !== endDate
        ? `${startDate} → ${endDate}`
        : startDate || "—";
    const timeRange =
      startTime && endTime ? ` | ${startTime} – ${endTime} IST` : "";
    const chargeInfo = chargeNo ? ` | Charge: ${chargeNo}` : "";
    chargeReport.setTitle(
      `${machine} — Charge Single Report`,
      `${dateRange}${timeRange}${chargeInfo}`,
    );

    if (payload) {
      chargeReport.build(payload, {
        machine: machine,
        chargeno: chargeNo,
        startDate: startDate,
        endDate: endDate,
        timeFrom: startTime,
        timeTo: endTime,
      });
      requestAnimationFrame(() => chargeReport.state.chart?.reflow());
    } else {
      const c = document.getElementById("charge_report_chart_container");
      if (c)
        c.innerHTML =
          '<p class="chart-empty" style="padding:3rem;text-align:center;">No telemetry data for this charge window.</p>';
    }
  }

  runAnalysis();
});
