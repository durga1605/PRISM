/**
 * Shift Settings — dynamic card UI
 * Settings → Shift
 */

(function () {
  "use strict";

  const app = document.getElementById("shiftSettingsApp");
  if (!app) return;

  const API_SAVE = app.dataset.apiSave;
  const API_DELETE = app.dataset.apiDelete;
  const CSRF = document.getElementById("csrfToken").value;

  const container = document.getElementById("shiftCardsContainer");
  const alertBox = document.getElementById("shiftAlert");

  const SHIFT_TYPES = ["Working Shift", "Non-Working Shift"];

  let shifts = [];
  let deleteTarget = null;

  const deleteModalEl = document.getElementById("deleteShiftModal");
  const deleteModal = new bootstrap.Modal(deleteModalEl);

  // -------------------------------------------------------
  // AM/PM helpers
  // -------------------------------------------------------
  function ampm(timeStr) {
    if (!timeStr) return "";
    const h = parseInt(timeStr.split(":")[0], 10);
    if (isNaN(h)) return "";
    return h < 12 ? "AM" : "PM";
  }

  function ampmClass(timeStr) {
    if (!timeStr) return "shift-ampm-none";
    const h = parseInt(timeStr.split(":")[0], 10);
    if (isNaN(h)) return "shift-ampm-none";
    return h < 12 ? "shift-ampm-am" : "shift-ampm-pm";
  }

  function updateAmpm(idx) {
    const s = shifts[idx];
    const startBadge = container.querySelector(
      `.shift-start-ampm[data-idx="${idx}"]`,
    );
    const endBadge = container.querySelector(
      `.shift-end-ampm[data-idx="${idx}"]`,
    );
    if (startBadge) {
      startBadge.textContent = ampm(s.start_time);
      startBadge.className = `shift-ampm-badge shift-start-ampm ${ampmClass(s.start_time)}`;
    }
    if (endBadge) {
      endBadge.textContent = ampm(s.end_time);
      endBadge.className = `shift-ampm-badge shift-end-ampm ${ampmClass(s.end_time)}`;
    }
  }

  // -------------------------------------------------------
  // Init
  // -------------------------------------------------------
  function init() {
    try {
      shifts = JSON.parse(app.dataset.shifts || "[]");
    } catch (_) {
      shifts = [];
    }
    if (!Array.isArray(shifts) || shifts.length === 0) {
      shifts = defaultShifts();
    }
    render();
    bindStaticButtons();
  }

  function defaultShifts() {
    return [
      {
        name: "Shift 1",
        start_time: "08:00",
        end_time: "16:30",
        shift_type: "Working Shift",
        display_order: 1,
        is_active: true,
      },
      {
        name: "Shift 2",
        start_time: "16:30",
        end_time: "01:00",
        shift_type: "Working Shift",
        display_order: 2,
        is_active: true,
      },
      {
        name: "Shift 3",
        start_time: "01:00",
        end_time: "08:00",
        shift_type: "Working Shift",
        display_order: 3,
        is_active: true,
      },
    ];
  }

  // -------------------------------------------------------
  // Render
  // -------------------------------------------------------
  function render() {
    container.innerHTML = "";
    shifts.forEach((shift, idx) => {
      const col = document.createElement("div");
      col.className = "col-sm-6 col-md-4 col-lg-3";
      col.dataset.idx = idx;
      col.innerHTML = buildCardHTML(shift, idx);
      container.appendChild(col);
    });
    bindCardEvents();
    updateAllDurations();
  }

  function buildCardHTML(shift, idx) {
    const typeOptions = SHIFT_TYPES.map(
      (t) =>
        `<option value="${esc(t)}" ${shift.shift_type === t ? "selected" : ""}>${esc(t)}</option>`,
    ).join("");

    return `
      <div class="shift-card shadow-sm h-100" data-idx="${idx}">
        <div class="shift-card-header">
          <span class="shift-card-title">Shift ${idx + 1}</span>
          <button class="btn-remove-shift" data-idx="${idx}" title="Remove shift" aria-label="Remove shift">
            <i class="fa fa-times"></i>
          </button>
        </div>
        <div class="shift-card-body">

          <div class="mb-2">
            <p class="shift-field-label">Shift Name</p>
            <input type="text" class="form-control form-control-sm shift-name"
                   data-idx="${idx}" value="${esc(shift.name)}" placeholder="e.g. Shift 1" autocomplete="off">
          </div>

          <div class="mb-2">
            <p class="shift-field-label">Start Time</p>
            <div class="d-flex align-items-center gap-2">
              <input type="time" class="form-control form-control-sm shift-start"
                     data-idx="${idx}" value="${esc(shift.start_time)}">
              <span class="shift-ampm-badge shift-start-ampm ${ampmClass(shift.start_time)}"
                    data-idx="${idx}">${ampm(shift.start_time)}</span>
            </div>
          </div>

          <div class="mb-2">
            <p class="shift-field-label">End Time</p>
            <div class="d-flex align-items-center gap-2">
              <input type="time" class="form-control form-control-sm shift-end"
                     data-idx="${idx}" value="${esc(shift.end_time)}">
              <span class="shift-ampm-badge shift-end-ampm ${ampmClass(shift.end_time)}"
                    data-idx="${idx}">${ampm(shift.end_time)}</span>
            </div>
          </div>

          <div class="mb-2 text-center">
            <p class="shift-field-label">Duration</p>
            <div class="shift-duration-display" data-idx="${idx}">—</div>
          </div>

          <div class="mb-0">
            <p class="shift-field-label">Shift Type</p>
            <select class="form-select form-select-sm shift-type" data-idx="${idx}">
              ${typeOptions}
            </select>
          </div>

        </div>
      </div>`;
  }

  // -------------------------------------------------------
  // Card event binding
  // -------------------------------------------------------
  function bindCardEvents() {
    container.querySelectorAll(".btn-remove-shift").forEach((btn) => {
      btn.addEventListener("click", function () {
        const idx = parseInt(this.dataset.idx);
        const shift = shifts[idx];
        if (shift._saved) {
          deleteTarget = { idx, name: shift.name, existing: true };
          document.getElementById("deleteShiftNameDisplay").textContent =
            shift.name;
          deleteModal.show();
        } else {
          shifts.splice(idx, 1);
          reorder();
          render();
        }
      });
    });

    container.querySelectorAll(".shift-name").forEach((el) => {
      el.addEventListener("input", function () {
        shifts[parseInt(this.dataset.idx)].name = this.value;
      });
    });

    container.querySelectorAll(".shift-start").forEach((el) => {
      el.addEventListener("change", function () {
        const idx = parseInt(this.dataset.idx);
        shifts[idx].start_time = this.value;
        updateDuration(idx);
        updateAmpm(idx);
      });
    });

    container.querySelectorAll(".shift-end").forEach((el) => {
      el.addEventListener("change", function () {
        const idx = parseInt(this.dataset.idx);
        shifts[idx].end_time = this.value;
        updateDuration(idx);
        updateAmpm(idx);
      });
    });

    container.querySelectorAll(".shift-type").forEach((el) => {
      el.addEventListener("change", function () {
        shifts[parseInt(this.dataset.idx)].shift_type = this.value;
      });
    });
  }

  function bindStaticButtons() {
    document
      .getElementById("btnAddShiftTop")
      .addEventListener("click", addShift);
    document
      .getElementById("btnAddShiftBottom")
      .addEventListener("click", addShift);
    document
      .getElementById("btnSaveShifts")
      .addEventListener("click", saveShifts);

    document
      .getElementById("btnConfirmDelete")
      .addEventListener("click", function () {
        deleteModal.hide();
        if (deleteTarget && deleteTarget.existing) {
          deleteSingleShift(deleteTarget.name, deleteTarget.idx);
        } else if (deleteTarget) {
          shifts.splice(deleteTarget.idx, 1);
          reorder();
          render();
        }
        deleteTarget = null;
      });
  }

  // -------------------------------------------------------
  // Add shift
  // -------------------------------------------------------
  function addShift() {
    const nextNum = shifts.length + 1;
    shifts.push({
      name: `Shift ${nextNum}`,
      start_time: "",
      end_time: "",
      shift_type: "Working Shift",
      display_order: nextNum,
      is_active: true,
      _saved: false,
    });
    render();
    const cols = container.querySelectorAll("[data-idx]");
    const last = cols[cols.length - 1];
    if (last) last.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // -------------------------------------------------------
  // Duration
  // -------------------------------------------------------
  function calcDuration(startStr, endStr) {
    if (!startStr || !endStr) return "—";
    const [sh, sm] = startStr.split(":").map(Number);
    const [eh, em] = endStr.split(":").map(Number);
    let sMins = sh * 60 + sm;
    let eMins = eh * 60 + em;
    if (eMins <= sMins) eMins += 1440;
    const diff = eMins - sMins;
    const h = Math.floor(diff / 60);
    const m = diff % 60;
    return `${h}:${m.toString().padStart(2, "0")}`;
  }

  function updateDuration(idx) {
    const s = shifts[idx];
    const disp = container.querySelector(
      `.shift-duration-display[data-idx="${idx}"]`,
    );
    if (disp) disp.textContent = calcDuration(s.start_time, s.end_time);
  }

  function updateAllDurations() {
    shifts.forEach((_, idx) => updateDuration(idx));
  }

  // -------------------------------------------------------
  // Save
  // -------------------------------------------------------
  function saveShifts() {
    syncFromDOM();
    const btn = document.getElementById("btnSaveShifts");
    btn.disabled = true;
    btn.innerHTML = '<i class="fa fa-spinner fa-spin me-1"></i> Saving…';

    fetch(API_SAVE, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF },
      body: JSON.stringify({
        shifts: shifts.map((s, idx) => ({
          name: s.name,
          start_time: s.start_time,
          end_time: s.end_time,
          shift_type: s.shift_type,
          display_order: idx + 1,
          is_active: true,
        })),
      }),
    })
      .then((r) => r.json())
      .then((data) => {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa fa-save me-1"></i> Save';
        if (data.ok) {
          shifts = (data.shifts || []).map((s) => ({ ...s, _saved: true }));
          render();
          showAlert("Shifts saved successfully.", "success");
        } else {
          showAlert(data.error || "Save failed.", "danger");
        }
      })
      .catch(() => {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa fa-save me-1"></i> Save';
        showAlert("Network error — could not save shifts.", "danger");
      });
  }

  // -------------------------------------------------------
  // Delete
  // -------------------------------------------------------
  function deleteSingleShift(name, idx) {
    fetch(API_DELETE, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF },
      body: JSON.stringify({ name }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (data.ok) {
          shifts.splice(idx, 1);
          reorder();
          render();
          showAlert(`Shift "${name}" deleted.`, "success");
        } else {
          showAlert(data.error || "Delete failed.", "danger");
        }
      })
      .catch(() =>
        showAlert("Network error — could not delete shift.", "danger"),
      );
  }

  // -------------------------------------------------------
  // Helpers
  // -------------------------------------------------------
  function syncFromDOM() {
    container.querySelectorAll("[data-idx]").forEach((col) => {
      const idx = parseInt(col.dataset.idx);
      if (isNaN(idx) || idx >= shifts.length) return;
      const nameEl = col.querySelector(".shift-name");
      const startEl = col.querySelector(".shift-start");
      const endEl = col.querySelector(".shift-end");
      const typeEl = col.querySelector(".shift-type");
      if (nameEl) shifts[idx].name = nameEl.value;
      if (startEl) shifts[idx].start_time = startEl.value;
      if (endEl) shifts[idx].end_time = endEl.value;
      if (typeEl) shifts[idx].shift_type = typeEl.value;
    });
  }

  function reorder() {
    shifts.forEach((s, i) => {
      s.display_order = i + 1;
    });
  }

  function showAlert(msg, type) {
    alertBox.className = `mb-3 shift-alert-${type}`;
    alertBox.textContent = msg;
    setTimeout(() => {
      alertBox.className = "d-none";
      alertBox.textContent = "";
    }, 4000);
  }

  function esc(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  init();
})();
