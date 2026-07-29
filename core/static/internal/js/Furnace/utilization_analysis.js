const dayNames = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
let machines = [];
const FETCH_TIMEOUT_MS = 60000;

let activeMachine = "";
let monthLabelMap = {};
let utilizationCache = {};
let apiUrl = "";
let plantCode = "";
let defaultMonth = "";
let loadSeq = 0;

function currentMonthKey() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  return `${now.getFullYear()}-${month}`;
}

function readMeta() {
  const meta = document.getElementById("utilization-meta");
  if (!meta) return;
  apiUrl = meta.dataset.apiUrl || "";
  plantCode = meta.dataset.plantCode || "";
  defaultMonth = meta.dataset.defaultMonth || currentMonthKey();

  const fromJson = document.getElementById("utilization-machines");
  if (fromJson) {
    try {
      const parsed = JSON.parse(fromJson.textContent);
      if (Array.isArray(parsed) && parsed.length) {
        machines = parsed.map((m) => String(m).trim()).filter(Boolean);
      }
    } catch (e) {
      machines = [];
    }
  }

  if (!machines.length) {
    machines = Array.from(
      document.querySelectorAll("#machineTabs .machine-pill[data-machine]"),
    )
      .map((btn) => btn.dataset.machine || btn.textContent.trim())
      .filter(Boolean);
  }

  activeMachine =
    meta.dataset.defaultMachine || machines[0] || "SQF-01";
  if (!machines.includes(activeMachine)) {
    activeMachine = machines[0] || "SQF-01";
  }
}

function showLoading(furnace, hint) {
  const overlay = document.getElementById("utilLoadingOverlay");
  const nameEl = document.getElementById("utilLoadingFurnace");
  const hintEl = document.getElementById("utilLoadingHint");
  if (nameEl) nameEl.textContent = furnace || activeMachine;
  if (hintEl) hintEl.textContent = hint || "Fetching utilization…";
  if (overlay) overlay.classList.remove("d-none");

  document.querySelectorAll(".machine-pill").forEach((btn) => {
    btn.classList.toggle(
      "is-loading",
      btn.textContent === (furnace || activeMachine),
    );
  });
  document.getElementById("activeMachineLabel").textContent =
    furnace || activeMachine;
  document.getElementById("machineMonthMeta").textContent =
    `Loading ${furnace || activeMachine}…`;
}

function hideLoading() {
  const overlay = document.getElementById("utilLoadingOverlay");
  if (overlay) overlay.classList.add("d-none");
  document.querySelectorAll(".machine-pill.is-loading").forEach((btn) => {
    btn.classList.remove("is-loading");
  });
}

function buildClientMonthList() {
  const anchor = defaultMonth || currentMonthKey();
  const [yearStr, monthStr] = anchor.split("-");
  let year = parseInt(yearStr, 10);
  let month = parseInt(monthStr, 10);
  const items = [];

  for (let i = 0; i < 12; i += 1) {
    const key = `${year}-${String(month).padStart(2, "0")}`;
    const labelDate = new Date(year, month - 1, 1);
    items.push({
      key,
      label: labelDate.toLocaleString("en-US", {
        month: "long",
        year: "numeric",
      }),
    });
    month -= 1;
    if (month === 0) {
      month = 12;
      year -= 1;
    }
  }
  return items;
}

function buildApiUrl(params) {
  const url = new URL(apiUrl, window.location.origin);
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, value);
    }
  });
  if (plantCode) {
    url.searchParams.set("plant_code", plantCode);
  }
  return url.toString();
}

async function fetchUtilizationData(monthKey, options = {}) {
  const machineScope = options.machines || activeMachine;
  const cacheKey = `${monthKey || "current"}:${machineScope}:${options.compare || ""}`;
  if (utilizationCache[cacheKey] && !options.force) {
    return utilizationCache[cacheKey];
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);

  try {
    const response = await fetch(
      buildApiUrl({
        month: monthKey || undefined,
        months: options.months,
        machines: options.machines || activeMachine,
        gap_minutes: options.gapMinutes || 5,
        compare: options.compare ? "1" : undefined,
        first_month: options.firstMonth,
        second_month: options.secondMonth,
        first_machine: options.firstMachine,
        second_machine: options.secondMachine,
      }),
      { signal: controller.signal, credentials: "same-origin" },
    );

    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(
        body.error || `Utilization API failed (${response.status})`,
      );
    }

    const payload = await response.json();
    if (payload.error) {
      throw new Error(payload.error);
    }
    utilizationCache[cacheKey] = payload;
    return payload;
  } catch (error) {
    if (error.name === "AbortError") {
      throw new Error("Request timed out. Try again or pick another month.");
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

function applyMonthOptions(availableMonths, selectedMonth, compareSecondMonth) {
  const monthSelect = document.getElementById("monthSelect");
  const firstMonth = document.getElementById("firstMonth");
  const secondMonth = document.getElementById("secondMonth");
  const keepFirst = firstMonth.value;
  const keepSecond = secondMonth.value;
  monthLabelMap = {};

  availableMonths.forEach((entry) => {
    monthLabelMap[entry.key] = entry.label;
  });

  monthSelect.innerHTML = "";
  availableMonths.forEach((entry) => {
    monthSelect.add(new Option(entry.label, entry.key));
  });
  monthSelect.value =
    selectedMonth && monthLabelMap[selectedMonth]
      ? selectedMonth
      : availableMonths[0]?.key || defaultMonth;

  firstMonth.innerHTML = "";
  secondMonth.innerHTML = "";
  availableMonths.forEach((entry) => {
    firstMonth.add(new Option(entry.label, entry.key));
    secondMonth.add(new Option(entry.label, entry.key));
  });

  const primary = monthSelect.value || defaultMonth;
  firstMonth.value =
    keepFirst && monthLabelMap[keepFirst] ? keepFirst : primary;
  secondMonth.value =
    compareSecondMonth && monthLabelMap[compareSecondMonth]
      ? compareSecondMonth
      : keepSecond && monthLabelMap[keepSecond]
        ? keepSecond
        : primary;
}

function seedMonthOptions() {
  applyMonthOptions(buildClientMonthList(), defaultMonth);
}

function getColor(util) {
  if (util === null || util === undefined) return "#f1f5f9";
  if (util === 0) return "#edf2f7";
  if (util <= 20) return "#d6eef6";
  if (util <= 40) return "#b6e4f2";
  if (util <= 60) return "#7dc8de";
  if (util <= 80) return "#379dc0";
  return "#0d5f7f";
}

function syncMachineTabActive() {
  document.querySelectorAll("#machineTabs .machine-pill").forEach((btn) => {
    const name = btn.dataset.machine || btn.textContent.trim();
    btn.classList.toggle("active", name === activeMachine);
  });
}

function wireMachineTabs() {
  document.querySelectorAll("#machineTabs .machine-pill").forEach((btn) => {
    if (btn.dataset.qfBound) return;
    btn.dataset.qfBound = "1";
    btn.addEventListener("click", () => {
      const name = btn.dataset.machine || btn.textContent.trim();
      if (!name || name === activeMachine) return;
      activeMachine = name;
      syncMachineTabActive();
      syncMachineSelects();
      loadDashboard({ force: false });
    });
  });
  syncMachineTabActive();
}

function buildMachineTabs() {
  // Tabs are server-rendered per plant; only refresh active state.
  wireMachineTabs();
}

function machinePayload(payload, machine, monthKey) {
  return payload?.data?.[monthKey]?.[machine] || null;
}

function renderCalendarFromPayload(payload, monthKey) {
  const entry = machinePayload(payload, activeMachine, monthKey);
  const data = entry?.daily || [];
  const summary = entry?.summary || {};
  const [year, month] = monthKey.split("-").map((x) => parseInt(x, 10));
  const daysInMonth = new Date(year, month, 0).getDate();
  const monthLabel = monthLabelMap[monthKey] || monthKey;

  document.getElementById("activeMachineLabel").textContent = activeMachine;
  document.getElementById("subTitleMonth").textContent = monthLabel;

  const avg = Number(summary.avg_utilization || 0).toFixed(2);
  const activeDays = summary.active_days || 0;
  const downDays = summary.downtime_days || 0;
  document.getElementById("machineMonthMeta").textContent =
    `${monthLabel} | Avg ${avg}% | Active ${activeDays} | Downtime ${downDays}`;

  const grid = document.getElementById("calendarGrid");
  grid.innerHTML = "";

  for (let day = 1; day <= daysInMonth; day += 1) {
    const dayDate = new Date(year, month - 1, day);
    const value = Number(data[day - 1] || 0);

    const cell = document.createElement("div");
    cell.className = "day-card";

    const title = document.createElement("div");
    title.className = "day-title";
    title.textContent = dayNames[dayDate.getDay()];

    const num = document.createElement("div");
    num.className = "day-num";
    num.textContent = day;

    const util = document.createElement("div");
    util.className = "day-util";
    util.style.backgroundColor = getColor(value);
    util.textContent = `${value.toFixed(1)}%`;
    util.style.color = value >= 61 ? "#ffffff" : "#1f2937";

    cell.appendChild(title);
    cell.appendChild(num);
    cell.appendChild(util);
    grid.appendChild(cell);
  }
}

async function renderCalendar(force = false) {
  const monthSelect = document.getElementById("monthSelect");
  if (!monthSelect.value) {
    monthSelect.value = defaultMonth || currentMonthKey();
  }
  const monthKey = monthSelect.value || defaultMonth || currentMonthKey();
  const seq = ++loadSeq;
  const furnace = activeMachine;

  showLoading(
    furnace,
    `Loading ${furnace} for ${monthLabelMap[monthKey] || monthKey}…`,
  );

  try {
    const payload = await fetchUtilizationData(monthKey, {
      force,
      machines: furnace,
    });
    if (seq !== loadSeq) return null;

    const resolvedMonth =
      payload.current_month ||
      monthSelect.value ||
      defaultMonth ||
      currentMonthKey();

    if (payload.available_months?.length) {
      applyMonthOptions(
        payload.available_months,
        monthSelect.value || resolvedMonth,
      );
    }

    const activeMonthKey = monthSelect.value || resolvedMonth;
    renderCalendarFromPayload(payload, activeMonthKey);
    return payload;
  } catch (error) {
    if (seq !== loadSeq) return null;
    document.getElementById("machineMonthMeta").textContent =
      `Failed to load ${furnace}: ${error.message}`;
    document.getElementById("subTitleMonth").textContent = "Unavailable";
    return null;
  } finally {
    if (seq === loadSeq) hideLoading();
  }
}

function calcMetricsFromSummary(summary) {
  return {
    avgUtil: Number(summary.avg_utilization || 0),
    totalHours: Number(summary.total_active_hours || 0),
    activeDays: Number(summary.active_days || 0),
    downtimeDays: Number(summary.downtime_days || 0),
  };
}

function formatDiff(current, previous, suffix) {
  const diff = current - previous;
  const sign = diff > 0 ? "+" : "";
  return `${sign}${diff.toFixed(2)}${suffix}`;
}

async function renderComparison(calendarPayload = null) {
  const firstMonthEl = document.getElementById("firstMonth");
  const secondMonthEl = document.getElementById("secondMonth");
  const firstMonth = firstMonthEl.value || defaultMonth;
  const secondMonth = secondMonthEl.value || firstMonth;
  const firstMachine =
    document.getElementById("firstMachine").value || activeMachine;
  const secondMachine =
    document.getElementById("secondMachine").value || activeMachine;

  document.getElementById("comparisonBody").innerHTML =
    `<tr><td colspan="4">Loading comparison...</td></tr>`;

  try {
    let payload = calendarPayload;
    const sameScope =
      calendarPayload &&
      machinePayload(calendarPayload, firstMachine, firstMonth) &&
      machinePayload(calendarPayload, secondMachine, secondMonth);

    if (!sameScope) {
      const months = [...new Set([firstMonth, secondMonth])].join(",");
      const furnaceList = [...new Set([firstMachine, secondMachine])].join(",");
      showLoading(
        furnaceList.includes(",") ? furnaceList : firstMachine,
        "Loading comparison…",
      );
      payload = await fetchUtilizationData(firstMonth, {
        months,
        machines: furnaceList,
        compare: "1",
        firstMonth,
        secondMonth,
        firstMachine,
        secondMachine,
        force: false,
      });
      hideLoading();
    } else {
      payload = {
        ...calendarPayload,
        comparison: {
          left: {
            summary:
              machinePayload(calendarPayload, firstMachine, firstMonth)
                ?.summary || {},
          },
          right: {
            summary:
              machinePayload(calendarPayload, secondMachine, secondMonth)
                ?.summary || {},
          },
        },
      };
    }

    const left = calcMetricsFromSummary(
      payload.comparison?.left?.summary ||
        machinePayload(payload, firstMachine, firstMonth)?.summary ||
        {},
    );
    const right = calcMetricsFromSummary(
      payload.comparison?.right?.summary ||
        machinePayload(payload, secondMachine, secondMonth)?.summary ||
        {},
    );

    document.getElementById("leftMetricHeader").textContent =
      `${monthLabelMap[firstMonth] || firstMonth} / ${firstMachine}`;
    document.getElementById("rightMetricHeader").textContent =
      `${monthLabelMap[secondMonth] || secondMonth} / ${secondMachine}`;

    const rows = [
      {
        metric: "Avg Utilization %",
        left: `${left.avgUtil.toFixed(2)}%`,
        right: `${right.avgUtil.toFixed(2)}%`,
        diff: formatDiff(right.avgUtil, left.avgUtil, "%"),
      },
      {
        metric: "Total Utilized Hours",
        left: `${left.totalHours.toFixed(2)}`,
        right: `${right.totalHours.toFixed(2)}`,
        diff: formatDiff(right.totalHours, left.totalHours, ""),
      },
      {
        metric: "Active Days",
        left: left.activeDays,
        right: right.activeDays,
        diff: `${right.activeDays - left.activeDays > 0 ? "+" : ""}${right.activeDays - left.activeDays}`,
      },
      {
        metric: "Downtime Days",
        left: left.downtimeDays,
        right: right.downtimeDays,
        diff: `${right.downtimeDays - left.downtimeDays > 0 ? "+" : ""}${right.downtimeDays - left.downtimeDays}`,
      },
    ];

    document.getElementById("comparisonBody").innerHTML = rows
      .map(
        (row) => `
                <tr>
                    <td>${row.metric}</td>
                    <td>${row.left}</td>
                    <td>${row.right}</td>
                    <td class="positive-diff">${row.diff}</td>
                </tr>
            `,
      )
      .join("");
  } catch (error) {
    hideLoading();
    document.getElementById("comparisonBody").innerHTML =
      `<tr><td colspan="4">Failed to load comparison: ${error.message}</td></tr>`;
  }
}

function syncMachineSelects() {
  const firstMachine = document.getElementById("firstMachine");
  const secondMachine = document.getElementById("secondMachine");
  if (firstMachine && [...firstMachine.options].some((o) => o.value === activeMachine)) {
    firstMachine.value = activeMachine;
  }
  if (
    secondMachine &&
    [...secondMachine.options].some((o) => o.value === activeMachine)
  ) {
    secondMachine.value = activeMachine;
  }
}

function seedMachineSelects() {
  syncMachineSelects();
}

function wireEvents() {
  document
    .getElementById("monthSelect")
    .addEventListener("change", () => loadDashboard({ force: false }));
  ["firstMonth", "secondMonth", "firstMachine", "secondMachine"].forEach(
    (id) => {
      document.getElementById(id).addEventListener("change", () => {
        renderComparison(null);
      });
    },
  );
}

async function loadDashboard(options = {}) {
  const force = Boolean(options.force);
  const payload = await renderCalendar(force);
  // Compare reuses calendar data when same furnace/month — no extra wait.
  if (payload) {
    renderComparison(payload);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  readMeta();
  seedMonthOptions();
  buildMachineTabs();
  seedMachineSelects();
  wireEvents();
  loadDashboard({ force: false });
});
