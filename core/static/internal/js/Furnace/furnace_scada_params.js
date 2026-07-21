(() => {
  const meta = document.getElementById("fsp-meta")?.dataset || {};
  const LIST_URL = meta.urlList || "";
  const SAVE_URL = meta.urlSave || "";
  const HISTORY_URL = meta.urlHistory || "";
  const PLANT_CODE = meta.plantCode || "";
  const PARAM_COUNT = meta.paramCount || "41";

  const partSelect = document.getElementById("partSelect");
  const tableBody = document.getElementById("paramTableBody");
  const tableCard = document.getElementById("paramTableCard");
  const emptyHint = document.getElementById("emptyPartHint");
  const resultSummary = document.getElementById("resultSummary");
  const saveAllBtn = document.getElementById("saveAllBtn");
  const historyBtn = document.getElementById("historyBtn");
  const historyCard = document.getElementById("historyCard");
  const historyBody = document.getElementById("historyTableBody");
  const depRowsEl = document.getElementById("depRows");

  /** @type {Record<string, any>} */
  let rowStore = {};

  const SPEC_HINTS = {
    none: "Not set yet. Leave other boxes empty.",
    range: "Type lowest (Min) and highest (Max) OK number. Example: 0 and 15.",
    tolerance:
      "Type middle number (Center) and allowed gap (Tolerance). Example: 1010 and 10 → OK from 1000 to 1020.",
    setpoint_tolerance:
      "Reading should stay near Set Point. Type Tolerance (example 5).",
    max: "Type Max. Reading must stay below this number.",
    min: "Type Min. Reading must stay above this number.",
    exact: "Type the exact OK word/number. Example: ON.",
    categorical:
      "Type OK words only. Example: Medium   or   Low, Medium, High.",
    zero: "Choose: must be 0, or must not be 0.",
    ht_sheet: "Follow HT process sheet value. Ask supervisor if not sure.",
  };

  const ALERT_HINTS = {
    immediate: "Wrong reading → alarm at once. No waiting.",
    duration_out_of_spec:
      "Wrong reading must continue for these many minutes. If it becomes OK earlier → no alarm.",
    process_stage:
      "Check only during that process name. Example: During Process.",
    multi_param:
      "This reading wrong AND other condition also wrong. Use Add Condition.",
    time_relative:
      "Used near quench / special time. Ask supervisor for Event name.",
  };

  function getCsrfToken() {
    return document.getElementById("csrfToken")?.value || "";
  }

  function setSummary(text) {
    if (resultSummary) resultSummary.textContent = text;
  }

  function selectedPartNo() {
    return (partSelect?.value || "").trim();
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function emptySpec() {
    return {
      rule_type: "none",
      min_value: null,
      max_value: null,
      center_value: null,
      tolerance: null,
      expected_value: null,
      operator: "eq",
      allowed_values: [],
      reference_source: "fixed",
      ht_sheet_key: "",
      unit: "",
    };
  }

  function emptyAlert() {
    return {
      rule_type: "duration_out_of_spec",
      enabled: true,
      duration_minutes: null,
      process_stage: "",
      dependencies: [],
      time_relative: {
        event: "",
        window_minutes: null,
        tolerance: null,
        spec_overrides: [],
      },
    };
  }

  function summarizeSpec(spec, setPoint) {
    const t = (spec?.rule_type || "none").toLowerCase();
    if (t === "range")
      return `${spec.min_value ?? ""} to ${spec.max_value ?? ""}`;
    if (t === "tolerance")
      return `${spec.center_value ?? ""} ± ${spec.tolerance ?? ""}`;
    if (t === "setpoint_tolerance")
      return `SP ${spec.center_value ?? setPoint ?? ""} ± ${spec.tolerance ?? ""}`;
    if (t === "max") return `< ${spec.max_value ?? ""}`;
    if (t === "min") return `> ${spec.min_value ?? ""}`;
    if (t === "exact") return `= ${spec.expected_value ?? ""}`;
    if (t === "categorical")
      return (
        (spec.allowed_values || []).join(", ") || spec.expected_value || ""
      );
    if (t === "zero") return spec.operator === "ne" ? "non-zero" : "zero";
    if (t === "ht_sheet") return "HT Process Sheet";
    return "";
  }

  function summarizeAlert(alert) {
    const t = (alert?.rule_type || "").toLowerCase();
    if (t === "immediate") return "Alert immediately when out of spec";
    if (t === "duration_out_of_spec")
      return `Out of spec > ${alert.duration_minutes ?? "?"} min`;
    if (t === "process_stage")
      return `During ${alert.process_stage || "stage"}`;
    if (t === "multi_param") return "Multi-param dependency";
    if (t === "time_relative")
      return `Near ${alert.time_relative?.event || "event"}`;
    return "";
  }

  function initTooltips(root) {
    if (!window.bootstrap?.Tooltip) return;
    (root || document)
      .querySelectorAll('[data-bs-toggle="tooltip"]')
      .forEach((el) => {
        window.bootstrap.Tooltip.getOrCreateInstance(el);
      });
  }

  function toggleSpecFields() {
    const type = (
      document.getElementById("specRuleType")?.value || "none"
    ).toLowerCase();
    document.querySelectorAll(".fsp-spec-field").forEach((el) => {
      const show = (el.dataset.specShow || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      el.classList.toggle("d-none", show.length > 0 && !show.includes(type));
    });
    const hint = document.getElementById("specRuleHint");
    if (hint) hint.textContent = SPEC_HINTS[type] || "";
  }

  function toggleAlertFields() {
    const type = (
      document.getElementById("alertRuleType")?.value || "duration_out_of_spec"
    ).toLowerCase();
    document.querySelectorAll(".fsp-alert-field").forEach((el) => {
      const show = (el.dataset.alertShow || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      el.classList.toggle("d-none", show.length > 0 && !show.includes(type));
    });
    // Always show dependencies for multi_param; for others optional but we already
    // include duration_out_of_spec in data-alert-show so users can still add deps.
    const hint = document.getElementById("alertRuleHint");
    if (hint) hint.textContent = ALERT_HINTS[type] || "";
  }

  function paramOptionsHtml(selectedKey) {
    return Object.values(rowStore)
      .sort((a, b) => a.sno - b.sno)
      .map(
        (row) =>
          `<option value="${escapeHtml(row.param_key)}" ${
            row.param_key === selectedKey ? "selected" : ""
          }>${escapeHtml(row.sno)}. ${escapeHtml(row.parameter)}</option>`,
      )
      .join("");
  }

  function addDepRow(dep) {
    if (!depRowsEl) return;
    const row = document.createElement("div");
    row.className = "row g-2 align-items-end fsp-dep-row mb-2";
    row.innerHTML = `
      <div class="col-md-5">
        <label class="form-label small mb-0">Parameter</label>
        <select class="form-select form-select-sm dep-param">${paramOptionsHtml(
          dep?.param_key || "",
        )}</select>
      </div>
      <div class="col-md-3">
        <label class="form-label small mb-0">Operator</label>
        <select class="form-select form-select-sm dep-op">
          <option value="eq" ${dep?.operator === "eq" ? "selected" : ""}>= equal</option>
          <option value="ne" ${dep?.operator === "ne" ? "selected" : ""}>≠ not equal</option>
          <option value="lt" ${dep?.operator === "lt" ? "selected" : ""}>&lt; less than</option>
          <option value="lte" ${dep?.operator === "lte" ? "selected" : ""}>≤</option>
          <option value="gt" ${dep?.operator === "gt" ? "selected" : ""}>&gt; greater than</option>
          <option value="gte" ${dep?.operator === "gte" ? "selected" : ""}>≥</option>
        </select>
      </div>
      <div class="col-md-3">
        <label class="form-label small mb-0">Value</label>
        <input type="text" class="form-control form-control-sm dep-value" value="${escapeHtml(
          dep?.value ?? "",
        )}" placeholder="e.g. 770">
      </div>
      <div class="col-md-1">
        <button type="button" class="btn btn-sm btn-outline-danger dep-remove" title="Remove">&times;</button>
      </div>`;
    depRowsEl.appendChild(row);
  }

  function renderDeps(deps) {
    if (!depRowsEl) return;
    depRowsEl.innerHTML = "";
    (deps || []).forEach((dep) => addDepRow(dep));
  }

  function collectDepsFromBuilder() {
    const deps = [];
    depRowsEl?.querySelectorAll(".fsp-dep-row").forEach((row) => {
      const param_key = row.querySelector(".dep-param")?.value?.trim();
      const operator = row.querySelector(".dep-op")?.value || "eq";
      let value = row.querySelector(".dep-value")?.value?.trim();
      if (!param_key || value === "" || value === undefined) return;
      const asNum = Number(value);
      if (Number.isFinite(asNum) && String(asNum) === value) {
        value = asNum;
      }
      deps.push({ param_key, operator, value });
    });
    const hidden = document.getElementById("alertDeps");
    if (hidden) hidden.value = JSON.stringify(deps);
    return deps;
  }

  function hideTable() {
    tableCard?.classList.add("d-none");
    emptyHint?.classList.remove("d-none");
    historyCard?.classList.add("d-none");
    if (tableBody) tableBody.innerHTML = "";
    rowStore = {};
    if (saveAllBtn) saveAllBtn.disabled = true;
    if (historyBtn) historyBtn.disabled = true;
    setSummary("Select Part No");
  }

  function showTable() {
    emptyHint?.classList.add("d-none");
    tableCard?.classList.remove("d-none");
    if (saveAllBtn) saveAllBtn.disabled = false;
    if (historyBtn) historyBtn.disabled = false;
  }

  function renderRows(rows) {
    rowStore = {};
    (rows || []).forEach((row) => {
      rowStore[row.param_key] = {
        ...row,
        spec_rule: row.spec_rule || emptySpec(),
        alert_rule: row.alert_rule || emptyAlert(),
        specification:
          row.specification || summarizeSpec(row.spec_rule, row.set_point),
        abnormal_condition:
          row.abnormal_condition || summarizeAlert(row.alert_rule),
      };
    });

    tableBody.innerHTML = Object.values(rowStore)
      .sort((a, b) => a.sno - b.sno)
      .map(
        (row) => `
        <tr data-param-key="${escapeHtml(row.param_key)}">
          <td class="text-center fw-semibold">${escapeHtml(row.sno)}</td>
          <td class="fsp-param">${escapeHtml(row.parameter)}</td>
          <td>
            <input type="text" class="form-control form-control-sm fsp-setpoint"
              value="${escapeHtml(row.set_point ?? "")}" placeholder="Set point">
          </td>
          <td><span class="fsp-spec-label">${escapeHtml(row.specification || "—")}</span></td>
          <td><span class="fsp-alert-label">${escapeHtml(row.abnormal_condition || "—")}</span></td>
          <td class="text-center">
            <button type="button" class="btn btn-sm btn-outline-primary fsp-edit-btn">Edit</button>
          </td>
        </tr>`,
      )
      .join("");
  }

  function syncSetPointsFromDom() {
    tableBody?.querySelectorAll("tr[data-param-key]").forEach((tr) => {
      const key = tr.dataset.paramKey;
      if (!rowStore[key]) return;
      const input = tr.querySelector(".fsp-setpoint");
      rowStore[key].set_point = input ? input.value.trim() : "";
      rowStore[key].specification = summarizeSpec(
        rowStore[key].spec_rule,
        rowStore[key].set_point,
      );
      rowStore[key].abnormal_condition = summarizeAlert(
        rowStore[key].alert_rule,
      );
    });
  }

  function collectRows() {
    syncSetPointsFromDom();
    return Object.values(rowStore).map((row) => ({
      param_key: row.param_key,
      sno: row.sno,
      set_point: row.set_point,
      spec_rule: row.spec_rule,
      alert_rule: row.alert_rule,
    }));
  }

  async function loadPart() {
    const partNo = selectedPartNo();
    if (!partNo) {
      hideTable();
      return;
    }
    setSummary("Loading...");
    try {
      const params = new URLSearchParams({
        plant_code: PLANT_CODE,
        part_no: partNo,
      });
      const response = await fetch(`${LIST_URL}?${params}`, {
        credentials: "same-origin",
      });
      const data = await response.json();
      if (!response.ok || data.error) {
        throw new Error(data.error || `Load failed (${response.status})`);
      }
      renderRows(data.rows || []);
      showTable();
      setSummary(`${PARAM_COUNT} parameters — Part ${partNo}`);
    } catch (error) {
      hideTable();
      alert(error.message || "Load failed.");
    }
  }

  async function saveAll() {
    const partNo = selectedPartNo();
    if (!partNo) {
      alert("Select Part No first.");
      return;
    }
    saveAllBtn.disabled = true;
    setSummary("Saving...");
    try {
      const response = await fetch(SAVE_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify({
          plant_code: PLANT_CODE,
          part_no: partNo,
          rows: collectRows(),
        }),
        credentials: "same-origin",
      });
      const data = await response.json();
      if (!response.ok || data.error) {
        throw new Error(data.error || "Save failed");
      }
      setSummary(data.message || `Saved for Part ${partNo}`);
    } catch (error) {
      setSummary("Error");
      alert(error.message || "Save failed.");
    } finally {
      saveAllBtn.disabled = false;
    }
  }

  function openEditor(paramKey) {
    const row = rowStore[paramKey];
    if (!row) return;
    syncSetPointsFromDom();

    document.getElementById("editParamKey").value = paramKey;
    document.getElementById("editParameter").value = row.parameter || "";
    document.getElementById("editSetPoint").value = row.set_point ?? "";

    const spec = row.spec_rule || emptySpec();
    document.getElementById("specRuleType").value = spec.rule_type || "none";
    document.getElementById("specUnit").value = spec.unit || "";
    document.getElementById("specMin").value = spec.min_value ?? "";
    document.getElementById("specMax").value = spec.max_value ?? "";
    document.getElementById("specCenter").value = spec.center_value ?? "";
    document.getElementById("specTolerance").value = spec.tolerance ?? "";
    document.getElementById("specOperator").value = spec.operator || "eq";
    document.getElementById("specExpected").value = spec.expected_value ?? "";
    document.getElementById("specAllowed").value = (
      spec.allowed_values || []
    ).join(", ");
    document.getElementById("specRefSource").value =
      spec.reference_source || "fixed";
    document.getElementById("specHtKey").value = spec.ht_sheet_key || "";

    const alert = row.alert_rule || emptyAlert();
    document.getElementById("alertRuleType").value =
      alert.rule_type || "duration_out_of_spec";
    document.getElementById("alertDuration").value =
      alert.duration_minutes ?? "";
    document.getElementById("alertStage").value = alert.process_stage || "";
    document.getElementById("alertEnabled").checked = alert.enabled !== false;
    document.getElementById("alertEvent").value =
      alert.time_relative?.event || "";
    document.getElementById("alertEventWindow").value =
      alert.time_relative?.window_minutes ?? "";
    document.getElementById("alertEventTol").value =
      alert.time_relative?.tolerance ?? "";

    renderDeps(alert.dependencies || []);
    collectDepsFromBuilder();

    toggleSpecFields();
    toggleAlertFields();

    document.getElementById("ruleModalTitle").textContent =
      `Configure — ${row.parameter}`;

    const modalEl = document.getElementById("ruleModal");
    if (window.bootstrap?.Modal) {
      window.bootstrap.Modal.getOrCreateInstance(modalEl).show();
    } else {
      modalEl.classList.add("show");
      modalEl.style.display = "block";
    }
    initTooltips(modalEl);
  }

  function applyEditor() {
    const key = document.getElementById("editParamKey").value;
    if (!rowStore[key]) return;

    const deps = collectDepsFromBuilder();

    const allowedRaw = document.getElementById("specAllowed").value.trim();
    const allowed = allowedRaw
      ? allowedRaw
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean)
      : [];

    const numOrNull = (id) => {
      const v = document.getElementById(id).value.trim();
      if (v === "") return null;
      const n = Number(v);
      return Number.isFinite(n) ? n : null;
    };

    rowStore[key].set_point = document
      .getElementById("editSetPoint")
      .value.trim();
    rowStore[key].spec_rule = {
      rule_type: document.getElementById("specRuleType").value,
      unit: document.getElementById("specUnit").value.trim(),
      min_value: numOrNull("specMin"),
      max_value: numOrNull("specMax"),
      center_value: numOrNull("specCenter"),
      tolerance: numOrNull("specTolerance"),
      operator: document.getElementById("specOperator").value,
      expected_value:
        document.getElementById("specExpected").value.trim() || null,
      allowed_values: allowed,
      reference_source: document.getElementById("specRefSource").value,
      ht_sheet_key: document.getElementById("specHtKey").value.trim(),
    };
    rowStore[key].alert_rule = {
      rule_type: document.getElementById("alertRuleType").value,
      enabled: document.getElementById("alertEnabled").checked,
      duration_minutes: numOrNull("alertDuration"),
      process_stage: document.getElementById("alertStage").value.trim(),
      dependencies: deps,
      time_relative: {
        event: document.getElementById("alertEvent").value.trim(),
        window_minutes: numOrNull("alertEventWindow"),
        tolerance: numOrNull("alertEventTol"),
        spec_overrides:
          rowStore[key].alert_rule?.time_relative?.spec_overrides || [],
      },
    };
    rowStore[key].specification = summarizeSpec(
      rowStore[key].spec_rule,
      rowStore[key].set_point,
    );
    rowStore[key].abnormal_condition = summarizeAlert(rowStore[key].alert_rule);

    renderRows(Object.values(rowStore));

    const modalEl = document.getElementById("ruleModal");
    if (window.bootstrap?.Modal) {
      window.bootstrap.Modal.getOrCreateInstance(modalEl).hide();
    } else {
      modalEl.classList.remove("show");
      modalEl.style.display = "none";
    }
  }

  async function loadHistory() {
    const partNo = selectedPartNo();
    if (!partNo || !HISTORY_URL) return;
    try {
      const params = new URLSearchParams({
        plant_code: PLANT_CODE,
        part_no: partNo,
        limit: "100",
      });
      const response = await fetch(`${HISTORY_URL}?${params}`, {
        credentials: "same-origin",
      });
      const data = await response.json();
      if (!response.ok || data.error) {
        throw new Error(data.error || "History load failed");
      }
      const rows = data.rows || [];
      historyBody.innerHTML = rows.length
        ? rows
            .map(
              (r) => `
            <tr>
              <td>${escapeHtml(r.parameter)}</td>
              <td>${escapeHtml(r.actual_value)}</td>
              <td>${escapeHtml(r.specification)}</td>
              <td>${escapeHtml(r.abnormal_start || "-")}</td>
              <td>${escapeHtml(r.alert_triggered_at || "-")}</td>
              <td>${escapeHtml(r.duration_minutes ?? "-")}</td>
              <td><span class="badge bg-danger">${escapeHtml(r.status)}</span></td>
            </tr>`,
            )
            .join("")
        : `<tr><td colspan="7" class="text-center text-muted py-3">No alerts yet.</td></tr>`;
      historyCard?.classList.remove("d-none");
    } catch (error) {
      alert(error.message || "History failed.");
    }
  }

  tableBody?.addEventListener("click", (event) => {
    const btn = event.target.closest(".fsp-edit-btn");
    if (!btn) return;
    const tr = btn.closest("tr[data-param-key]");
    if (tr) openEditor(tr.dataset.paramKey);
  });

  document
    .getElementById("applyRuleBtn")
    ?.addEventListener("click", applyEditor);
  document
    .getElementById("specRuleType")
    ?.addEventListener("change", toggleSpecFields);
  document
    .getElementById("alertRuleType")
    ?.addEventListener("change", toggleAlertFields);
  document.getElementById("addDepBtn")?.addEventListener("click", () => {
    addDepRow({});
  });
  depRowsEl?.addEventListener("click", (event) => {
    if (event.target.closest(".dep-remove")) {
      event.target.closest(".fsp-dep-row")?.remove();
      collectDepsFromBuilder();
    }
  });

  partSelect?.addEventListener("change", () => {
    if (!selectedPartNo()) hideTable();
    else loadPart();
  });
  saveAllBtn?.addEventListener("click", saveAll);
  historyBtn?.addEventListener("click", loadHistory);
  document.getElementById("closeHistoryBtn")?.addEventListener("click", () => {
    historyCard?.classList.add("d-none");
  });

  toggleSpecFields();
  toggleAlertFields();
  initTooltips(document);
  hideTable();
})();
