document.addEventListener("DOMContentLoaded", () => {
  const meta = document.getElementById("loading-time-meta").dataset;
  const API_URL = meta.urlApi;
  const PLANT_CODE = meta.plantCode || "";
  const DEFAULT_MONTH = meta.defaultMonth || "";

  const monthFilter = document.getElementById("monthFilter");
  const machineFilter = document.getElementById("machineFilter");
  const totalCycles = document.getElementById("totalCycles");
  const totalLoading = document.getElementById("totalLoading");
  const statusNote = document.getElementById("statusNote");
  const scaleMaxLabel = document.getElementById("scaleMaxLabel");
  const trendList = document.getElementById("trendList");
  const heatmapHead = document.getElementById("heatmapHead");
  const heatmapBody = document.getElementById("heatmapBody");
  const detailRows = document.getElementById("detailRows");
  const modal = document.getElementById("loadingDetailModal");
  const modalTitle = document.getElementById("detailModalTitle");
  const modalRows = document.getElementById("detailModalRows");
  const modalClose = document.getElementById("detailModalClose");

  let rowCache = [];

  function formatDuration(minutes) {
    const n = Number(minutes);
    if (!Number.isFinite(n) || n <= 0) return "0 sec";

    const totalSec = n * 60;
    if (totalSec < 60) {
      const s =
        totalSec < 10 ? Number(totalSec.toFixed(1)) : Math.round(totalSec);
      return `${s} sec`;
    }
    if (n < 60) {
      const m = n < 10 ? Number(n.toFixed(2)) : Number(n.toFixed(1));
      return `${m} min`;
    }
    const h = n / 60;
    const formatted = h < 10 ? Number(h.toFixed(2)) : Number(h.toFixed(1));
    return `${formatted} hr`;
  }

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fillMachines(machines, selected) {
    const current = selected || machineFilter.value || "ALL";
    const seeded = [...machineFilter.options]
      .map((o) => o.value)
      .filter((v) => v && v !== "ALL");
    if (!seeded.length) {
      const opts = ['<option value="ALL">All</option>'];
      (machines || []).forEach((m) => {
        opts.push(`<option value="${esc(m)}">${esc(m)}</option>`);
      });
      machineFilter.innerHTML = opts.join("");
    }
    machineFilter.value = [...machineFilter.options].some(
      (o) => o.value === current,
    )
      ? current
      : "ALL";
  }

  function renderTrend(daily, scaleMax) {
    scaleMaxLabel.textContent = `Scale max: ${formatDuration(scaleMax || 0)}`;
    if (!daily || !daily.length) {
      trendList.innerHTML = '<div class="empty-note">No daily data.</div>';
      return;
    }
    trendList.innerHTML = daily
      .map((d) => {
        const tone = d.tone || "gray";
        const width = d.width_pct || 2;
        return `
          <div class="trend-row">
            <span class="trend-date">${esc(d.label)}</span>
            <div class="trend-track">
              <div class="trend-fill fill-${tone}" style="width:${width}%"></div>
            </div>
            <span class="trend-value">${esc(formatDuration(d.loading_min))}</span>
          </div>`;
      })
      .join("");
  }

  function renderHeatmap(heatmap) {
    const dates = (heatmap && heatmap.dates) || [];
    const machines = (heatmap && heatmap.machines) || [];
    const cells = (heatmap && heatmap.cells) || {};

    if (!dates.length || !machines.length) {
      heatmapHead.innerHTML = "";
      heatmapBody.innerHTML =
        '<tr><td class="empty-note">No heatmap data.</td></tr>';
      return;
    }

    heatmapHead.innerHTML = `<tr><th>Machine</th>${dates
      .map((d) => `<th>${esc(d.label)}</th>`)
      .join("")}</tr>`;

    heatmapBody.innerHTML = machines
      .map((machine) => {
        const tds = dates
          .map((d) => {
            const cell = cells[`${machine}|${d.date_key}`] || {
              label: "-",
              tone: "gray",
            };
            return `<td class="heat-cell heat-${cell.tone || "gray"}">${esc(
              cell.label,
            )}</td>`;
          })
          .join("");
        return `<tr><td class="machine-col">${esc(machine)}</td>${tds}</tr>`;
      })
      .join("");
  }

  function renderRows(rows) {
    rowCache = rows || [];
    if (!rowCache.length) {
      detailRows.innerHTML =
        '<tr><td colspan="5" class="empty-note">No rows for selected filters.</td></tr>';
      return;
    }
    detailRows.innerHTML = rowCache
      .map(
        (row, idx) => `
        <tr>
          <td>${esc(row.date)}</td>
          <td>${esc(row.machine)}</td>
          <td>
            <button class="btn-mini" type="button" data-row-idx="${idx}">
              ${esc(row.cycles)} Details
            </button>
          </td>
          <td>${esc(formatDuration(row.loading_min))}</td>
          <td>${esc(row.loading_pct)}%</td>
        </tr>`,
      )
      .join("");
  }

  function openDetails(idx) {
    const row = rowCache[idx];
    if (!row) return;
    modalTitle.textContent = `${row.date} · ${row.machine}`;
    const details = row.details || [];
    modalRows.innerHTML = details.length
      ? details
          .map(
            (d) => `
          <tr>
            <td>${esc(d.charge_no)}</td>
            <td>${esc(d.prev_charge_no)}</td>
            <td>${esc(d.start)}</td>
            <td>${esc(d.end)}</td>
            <td>${esc(formatDuration(d.gap_min))}</td>
          </tr>`,
          )
          .join("")
      : '<tr><td colspan="5">No cycle details.</td></tr>';
    modal.hidden = false;
  }

  function closeDetails() {
    modal.hidden = true;
  }

  async function loadData() {
    statusNote.textContent = "(loading) fetching heat_treatment…";
    try {
      const payload = {
        month: monthFilter.value || DEFAULT_MONTH,
        machine: machineFilter.value || "ALL",
      };
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 120000);
      const url = new URL(API_URL, window.location.origin);
      if (PLANT_CODE) url.searchParams.set("plant_code", PLANT_CODE);

      const response = await fetch(url.toString(), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": meta.csrfToken || "",
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(payload),
        signal: controller.signal,
        credentials: "same-origin",
      });
      clearTimeout(timeoutId);
      const data = await response.json();
      if (!response.ok || data.error) {
        throw new Error(data.error || "Failed to load analysis");
      }

      const summary = data.summary || {};
      totalCycles.textContent = summary.total_cycles ?? 0;
      totalLoading.textContent = formatDuration(summary.total_loading_min ?? 0);

      fillMachines(data.machines || [], payload.machine);
      renderTrend(data.daily || [], data.scale_max || 0);
      renderHeatmap(data.heatmap || {});
      renderRows(data.rows || []);

      statusNote.textContent = `(done) month=${data.month} cycles=${summary.total_cycles ?? 0} loading=${formatDuration(summary.total_loading_min ?? 0)}`;
    } catch (error) {
      const msg =
        error.name === "AbortError"
          ? "Request timeout after 120s."
          : error.message;
      statusNote.textContent = `(failed) ${msg}`;
      trendList.innerHTML = "";
      heatmapHead.innerHTML = "";
      heatmapBody.innerHTML = "";
      detailRows.innerHTML = "";
    }
  }

  detailRows.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-row-idx]");
    if (!btn) return;
    openDetails(Number(btn.dataset.rowIdx));
  });
  modalClose.addEventListener("click", closeDetails);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeDetails();
  });
  monthFilter.addEventListener("change", loadData);
  machineFilter.addEventListener("change", loadData);

  if (!monthFilter.value && DEFAULT_MONTH) {
    monthFilter.value = DEFAULT_MONTH;
  }
  loadData();
});
