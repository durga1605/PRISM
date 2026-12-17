document.addEventListener("DOMContentLoaded", () => {
  const _meta = document.getElementById("charge-analysis-meta").dataset;
  const API_URL = _meta.urlApi;
  const PLANT_CODE = _meta.plantCode || "";
  const DEFAULT_START = _meta.defaultStart || "";
  const DEFAULT_END = _meta.defaultEnd || "";
  const TREND_URL = _meta.trendUrl || "";

  function parseYMD(str) {
    if (!str) return null;
    const parts = str.split("-");
    if (parts.length !== 3) return null;
    const y = parseInt(parts[0], 10);
    const m = parseInt(parts[1], 10) - 1;
    const d = parseInt(parts[2], 10);
    if ([y, m, d].some((v) => Number.isNaN(v))) return null;
    return new Date(y, m, d);
  }

  function toISODate(dt) {
    if (!dt) return "";
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, "0");
    const d = String(dt.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function toISOTime(dt) {
    if (!dt) return "";
    const h = String(dt.getHours()).padStart(2, "0");
    const m = String(dt.getMinutes()).padStart(2, "0");
    const s = String(dt.getSeconds()).padStart(2, "0");
    return `${h}:${m}:${s}`;
  }

  function currentISTDate() {
    const now = new Date();
    return new Date(now.toLocaleString("en-US", { timeZone: "Asia/Kolkata" }));
  }

  function defaultStartDate() {
    const parsed = parseYMD(DEFAULT_START);
    if (parsed) return parsed;
    const dt = currentISTDate();
    return new Date(dt.getFullYear(), dt.getMonth(), 1);
  }

  function defaultEndDate() {
    const parsed = parseYMD(DEFAULT_END);
    if (parsed) return parsed;
    return currentISTDate();
  }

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
  const startDateFilter = document.getElementById("startDateFilter");
  const endDateFilter = document.getElementById("endDateFilter");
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
                <tr class="analysis-row-clickable" data-charge-no="${row.charge_no || ""}" data-machine-id="${row.machine_id || ""}" data-machine="${row.machine || ""}" data-status="${row.status || ""}" data-start-date="${row.start_date || ""}" data-start-time="${row.start_time || ""}" data-end-date="${row.end_date || ""}" data-end-time="${row.end_time || ""}" data-has-end-time="${row.has_end_time ? "true" : "false"}">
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
    ruleNote.textContent = "(init) loading...";
    try {
      const startVal = (startDateFilter.value || "").trim();
      const endVal = (endDateFilter.value || "").trim();

      if (!startVal) {
        ruleNote.textContent = "(failed) Please select Start Date.";
        analysisRows.innerHTML = "";
        return;
      }
      if (!endVal) {
        ruleNote.textContent = "(failed) Please select End Date.";
        analysisRows.innerHTML = "";
        return;
      }
      if (startVal > endVal) {
        ruleNote.textContent =
          "(failed) Start Date cannot be greater than End Date.";
        analysisRows.innerHTML = "";
        return;
      }

      const payload = {
        start_date: startVal,
        end_date: endVal,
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
      const dateRange = `${startVal} → ${endVal}`;
      let note = `(done) ${dateRange} machine=${machineFilter.value} status=${statusFilter.value} processed=${meta.processed ?? 0} written=${meta.written ?? 0} skipped invalid=${meta.skipped_invalid ?? 0} failed=${meta.failed ?? 0} source=${meta.opc_collection || "-"}`;
      if (data.fallback) {
        note = `${data.fallback_message || "Showing latest available charges"} | ${note}`;
      }
      ruleNote.textContent = note;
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

  startDateFilter.value = toISODate(defaultStartDate());
  endDateFilter.value = toISODate(defaultEndDate());
  // Only run on explicit button click — analysis is expensive (per-charge Mongo queries)
  runBtn.addEventListener("click", runAnalysis);

  // Don't auto-run on page load — wait for explicit user action.
  // The classification of 80 charges is expensive; only run when user clicks.

  document.getElementById("analysisRows")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (btn && btn.classList.contains("detail-btn")) {
      return;
    }
    const row = e.target.closest("tr");
    if (!row) return;
    const chargeNo = row.dataset.chargeNo;
    const machineId = row.dataset.machineId;
    const status = row.dataset.status;
    const startDate = row.dataset.startDate;
    const startTime = row.dataset.startTime;
    const endDate = row.dataset.endDate;
    const endTime = row.dataset.endTime;
    if (chargeNo && machineId) {
      openChargeSingleReportModal(
        chargeNo,
        machineId,
        startDate,
        startTime,
        endDate,
        endTime,
        status,
      );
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
      .getElementById("charge-report-theme-btn")
      ?.addEventListener("click", () => {
        const modalEl = document.getElementById("chargeSingleReportModal");
        if (modalEl) {
          modalEl.classList.toggle("theme-light");
          if (chargeReport && chargeReport.state.data) {
            chargeReport.reload();
          }
        }
      });
    document
      .getElementById("charge-report-excel-btn")
      ?.addEventListener("click", async () => {
        const meta = chargeReport.state.meta || {};
        const chargeNo = meta.chargeno || "";
        const machine = meta.machine || "";
        const status = meta.status || "";
        if (!chargeNo || !machine) {
          alert("Charge details not loaded yet.");
          return;
        }
        const btn = document.getElementById("charge-report-excel-btn");
        if (btn) {
          btn.disabled = true;
          btn.textContent = "Generating...";
        }
        const startDate = meta.startDate || "";
        const startTime = meta.timeFrom || "";
        const endDate = meta.endDate || "";
        const endTime = meta.timeTo || "";
        const params = new URLSearchParams();
        params.set("plant_code", PLANT_CODE);
        params.set("machine", machine);
        params.set("charge_no", chargeNo);
        if (status) params.set("status", status);
        if (startDate) params.set("start_date", startDate);
        if (startTime) params.set("start_time", startTime);
        if (endDate) params.set("end_date", endDate);
        if (endTime) params.set("end_time", endTime);
        try {
          const resp = await fetch(
            `/furnace/ajax/charge-report/excel/?${params.toString()}`,
            { credentials: "same-origin" },
          );
          if (!resp.ok) {
            const err = await resp.json().catch(() => ({}));
            alert(err.error || "Failed to download Excel.");
            return;
          }
          const blob = await resp.blob();
          const blobUrl = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = blobUrl;
          a.download = `Charge_${chargeNo}_${machine}.xlsx`;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          URL.revokeObjectURL(blobUrl);
        } catch (e) {
          alert("Download failed: " + (e.message || e));
        } finally {
          if (btn) {
            btn.disabled = false;
            btn.innerHTML =
              '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" class="sr-btn-icon"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><polyline points="10 9 9 9 8 9"/></svg> Excel';
          }
        }
      });
  }

  function _unused_navigateToChargeReport(chargeNo, machineId) {
    // kept for future use — navigates to full charge report page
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
    status,
  ) {
    const modalEl = document.getElementById("chargeSingleReportModal");
    if (!modalEl || !chargeReport || typeof bootstrap === "undefined") return;

    chargeReport.setLoading(true);
    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    modal.show();

    const badge = document.getElementById("chargeStatusBadge");
    if (badge && status) {
      badge.textContent = status;
      badge.className =
        "charge-status-badge " +
        (status === "RED" ? "status-red" : "status-green");
    } else if (badge) {
      badge.textContent = "";
      badge.className = "charge-status-badge";
    }

    const hasEnd = !!(endDate && endTime);
    const effectiveEndDate = endDate || toISODate(currentISTDate());
    const effectiveEndTime = endTime || toISOTime(currentISTDate());

    const params = new URLSearchParams();
    if (PLANT_CODE) params.set("plant_code", PLANT_CODE);
    params.set("machine", machineId || "SQF1");
    params.set("charge_no", chargeNo || "");
    if (startDate) params.set("start_date", startDate);
    if (effectiveEndDate) params.set("end_date", effectiveEndDate);
    if (startTime) params.set("time_from", startTime);
    if (effectiveEndTime) params.set("time_to", effectiveEndTime);

    let payload = null;
    let fetchError = null;
    try {
      const chartKeys = ["temp", "cp", "agit", "oil_temp", "rpm", "alarms"];
      const results = await Promise.all(
        chartKeys.map(async (chartKey) => {
          const chartParams = new URLSearchParams(params);
          chartParams.set("chart", chartKey);
          try {
            const resp = await fetch(`${TREND_URL}?${chartParams}`, {
              credentials: "same-origin",
              cache: "no-store",
              headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            const text = await resp.text();
            const data = text ? JSON.parse(text) : {};
            return resp.ok && !data.error ? data : null;
          } catch (_) {
            return null;
          }
        }),
      );
      const good = results.filter(Boolean);
      if (good.length) {
        payload = {
          ...good[0],
          charts: good.flatMap((data) => data.charts || []),
        };
      } else {
        fetchError = "No telemetry data available for this window.";
      }
    } catch (e) {
      fetchError = "No telemetry data available for this window.";
    }

    await SingleReportChart.waitForModalShown(modalEl);
    chargeReport.setLoading(false);

    const machine = machineId || "—";
    const dateRange =
      startDate && effectiveEndDate && startDate !== effectiveEndDate
        ? `${startDate} → ${effectiveEndDate}`
        : startDate || "—";
    const timeRange =
      startTime && effectiveEndTime
        ? ` | ${startTime} – ${effectiveEndTime} IST`
        : "";
    const ongoingTag = hasEnd ? "" : " (Ongoing)";
    const chargeInfo = chargeNo ? ` | Charge: ${chargeNo}${ongoingTag}` : "";
    chargeReport.setTitle(
      `${machine} — Charge Single Report`,
      `${dateRange}${timeRange}${chargeInfo}`,
    );

    const c = document.getElementById("charge_report_chart_container");
    if (!payload) {
      if (c)
        c.innerHTML = `<p class="chart-empty">${fetchError || "No telemetry data for this charge window."}</p>`;
      return;
    }

    try {
      chargeReport.build(payload, {
        machine: machine,
        chargeno: chargeNo,
        startDate: startDate || "",
        endDate: effectiveEndDate || "",
        timeFrom: startTime || "",
        timeTo: effectiveEndTime || "",
        status: status || "",
        window: payload && payload.window ? payload.window : {},
      });
      requestAnimationFrame(() => chargeReport.state.chart?.reflow());
    } catch (buildError) {
      if (c) c.innerHTML = '<p class="chart-empty">Failed to render chart.</p>';
    }
  }
});
