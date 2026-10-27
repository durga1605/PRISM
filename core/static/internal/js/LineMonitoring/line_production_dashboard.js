/* ============================================================
   Production Monitoring Dashboard — JavaScript
   Scoped to .production-monitor-dashboard.

   The Django view owns all business logic (line/date/shift validation,
   production-day and shift boundaries, MongoDB aggregation and every
   calculated metric). This file only:
     - initialises the Flatpickr calendar and the Slim Select dropdown
     - captures the selected filters
     - requests the Django JSON endpoint
     - renders the returned payload into the existing dashboard markup
     - polls the endpoint for live updates without losing the filters
   ============================================================ */

(function () {
    "use strict";

    var dashboardRoot = document.getElementById("pmDashboardRoot");
    var dateInput = document.getElementById("pmFilterDate");
    var shiftSelect = document.getElementById("pmFilterShift");
    var workOrderSelect = document.getElementById("pmFilterWorkOrder");
    var partSelect = document.getElementById("pmFilterPartNumber");
    var API_URL = dashboardRoot
        ? dashboardRoot.getAttribute("data-api-url") || ""
        : "";
    var lineName = dashboardRoot
        ? dashboardRoot.getAttribute("data-line-name") || ""
        : "";

    var currentDate =
        (dateInput && dateInput.value) ||
        (dashboardRoot && dashboardRoot.getAttribute("data-production-date")) ||
        "";
    var currentShift =
        (shiftSelect && shiftSelect.value) ||
        (dashboardRoot && dashboardRoot.getAttribute("data-shift-filter")) ||
        "all";
    var currentWorkOrder =
        workOrderSelect && workOrderSelect.value !== "all"
            ? workOrderSelect.value
            : "";
    var currentPart =
        partSelect && partSelect.value !== "all" ? partSelect.value : "";

    var charts = {};
    var flatpickrInstance = null;
    var slimSelectInstance = null;
    var pollTimer = null;
    var tablePagination = {};
    var requestInFlight = false;
    var refreshPending = false;

    var POLL_INTERVAL_MS = 30000;

    var THEME_STORAGE_KEY = "pmDashboardTheme";
    var THEME_DARK = "dark";
    var THEME_LIGHT = "light";
    var theme = THEME_DARK;

    function readStoredTheme() {
        var attr = document.documentElement.getAttribute("data-pm-theme");
        if (attr === THEME_LIGHT || attr === THEME_DARK) {
            return attr;
        }
        try {
            var stored = window.localStorage.getItem(THEME_STORAGE_KEY);
            if (stored === THEME_LIGHT || stored === THEME_DARK) {
                return stored;
            }
        } catch (err) {}
        return THEME_DARK;
    }

    function storeTheme(value) {
        try {
            window.localStorage.setItem(THEME_STORAGE_KEY, value);
        } catch (err) {}
    }

    function chartPalette(themeOverride) {
        var activeTheme =
            themeOverride === THEME_LIGHT ? THEME_LIGHT : THEME_DARK;
        if (activeTheme === THEME_LIGHT) {
            return {
                accent: "#087ce0",
                success: "#049e68",
                text: "#183044",
                muted: "#647b8e",
                grid: "#c9d7e3",
                border: "#ffffff",
            };
        }
        return {
            accent: "#0788ff",
            success: "#00d883",
            text: "#e5f2ff",
            muted: "#9bb1c6",
            grid: "#12344a",
            border: "#ffffff",
        };
    }

    function chartTooltipOptions(palette) {
        return {
            backgroundColor: "rgba(255, 255, 255, 0.98)",
            borderColor: palette.border,
            style: { color: palette.text, fontSize: "11px" },
        };
    }

    function updateThemeToggle() {
        var button = document.getElementById("pmThemeToggle");
        if (!button) {
            return;
        }
        var next = theme === THEME_DARK ? THEME_LIGHT : THEME_DARK;
        var label =
            next === THEME_LIGHT
                ? "Switch to Light Theme"
                : "Switch to Dark Theme";
        button.setAttribute("aria-label", label);
        button.setAttribute("title", label);
        button.setAttribute(
            "aria-pressed",
            theme === THEME_LIGHT ? "true" : "false",
        );
        button.setAttribute("data-pm-theme-target", next);
    }

    function applyTheme(nextTheme) {
        theme = nextTheme === THEME_LIGHT ? THEME_LIGHT : THEME_DARK;

        document.documentElement.setAttribute("data-pm-theme", theme);
        var root = document.getElementById("pmDashboardRoot");
        if (root) {
            root.setAttribute("data-pm-theme", theme);
        }

        updateThemeToggle();
        updateChartTheme();
    }

    function initThemeToggle() {
        var button = document.getElementById("pmThemeToggle");
        if (!button || button.pmThemeBound) {
            return;
        }
        button.pmThemeBound = true;
        button.addEventListener("click", function () {
            applyTheme(theme === THEME_DARK ? THEME_LIGHT : THEME_DARK);
            storeTheme(theme);
        });
    }

    function clearProductionDetailFilters() {
        currentWorkOrder = "";
        currentPart = "";

        ["pmFilterWorkOrder", "pmFilterPartNumber"].forEach(function (id) {
            var select = document.getElementById(id);
            if (select) {
                if (id === "pmFilterPartNumber") {
                    select.selectedIndex = -1;
                    select.pmSignature = null;
                } else {
                    select.value = "all";
                }
            }
        });
    }

    function updateClock() {
        var now = new Date();
        var timeStr = now.toLocaleTimeString("en-US", {
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
            hour12: true,
        });
        var clockEl = document.getElementById("pmClock");
        if (clockEl) clockEl.textContent = timeStr;
        var dateEl = document.getElementById("pmDate");
        if (dateEl && currentDate) {
            var productionDate = new Date(currentDate + "T12:00:00");
            if (!isNaN(productionDate.getTime())) {
                dateEl.textContent = productionDate.toLocaleDateString(
                    "en-GB",
                    { day: "numeric", month: "short", year: "numeric" },
                );
            }
        }
    }
    updateClock();
    setInterval(updateClock, 1000);

    function setText(id, value) {
        var el = document.getElementById(id);
        if (el) {
            el.textContent = value;
        }
    }

    function escapeHtml(value) {
        return String(value === null || value === undefined ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function orDash(value) {
        if (value === null || value === undefined || value === "") {
            return "—";
        }
        return value;
    }

    function orDashPercent(value) {
        if (value === null || value === undefined || value === "") {
            return "—";
        }
        return value + "%";
    }

    function emptyRow(columns, message) {
        return (
            '<tr class="pm-empty-row"><td colspan="' +
            columns +
            '" class="pm-empty-cell">' +
            escapeHtml(message) +
            "</td></tr>"
        );
    }

    function updateTablePagination(bodyId, controlsId) {
        var body = document.getElementById(bodyId);
        var controls = document.getElementById(controlsId);
        if (!body || !controls) {
            return;
        }

        var state = tablePagination[bodyId];
        if (!state) {
            state = { page: 1, pageSize: 5 };
            tablePagination[bodyId] = state;
        }

        var rows = Array.prototype.slice.call(body.rows);
        var total = body.querySelector(".pm-empty-row") ? 0 : rows.length;
        var pageCount = Math.max(1, Math.ceil(total / state.pageSize));
        state.page = Math.min(state.page, pageCount);
        var firstIndex = (state.page - 1) * state.pageSize;
        var endIndex = Math.min(firstIndex + state.pageSize, total);

        rows.forEach(function (row, index) {
            row.hidden = total > 0 && (index < firstIndex || index >= endIndex);
        });

        var info = controls.querySelector(".pm-table-page-info");
        if (info) {
            info.textContent =
                total === 0
                    ? "0 of 0"
                    : firstIndex + 1 + "–" + endIndex + " of " + total;
        }

        var previous = controls.querySelector('[data-page-action="previous"]');
        var next = controls.querySelector('[data-page-action="next"]');
        if (previous) {
            previous.disabled = state.page <= 1 || total === 0;
        }
        if (next) {
            next.disabled = state.page >= pageCount || total === 0;
        }

        if (!state.bound) {
            controls.addEventListener("click", function (event) {
                var action = event.target.closest("[data-page-action]");
                if (!action) {
                    return;
                }
                var current = tablePagination[bodyId];
                current.page +=
                    action.getAttribute("data-page-action") === "next" ? 1 : -1;
                updateTablePagination(bodyId, controlsId);
            });
            var pageSizeSelect = controls.querySelector("select");
            if (pageSizeSelect) {
                pageSizeSelect.addEventListener("change", function () {
                    var current = tablePagination[bodyId];
                    current.pageSize = Number(pageSizeSelect.value) || 5;
                    current.page = 1;
                    updateTablePagination(bodyId, controlsId);
                });
            }
            state.bound = true;
        }
    }

    function readJsonScript(id, fallback) {
        var el = document.getElementById(id);
        if (!el) {
            return fallback;
        }
        try {
            var value = JSON.parse(el.textContent || el.innerHTML || "null");
            return value === null ? fallback : value;
        } catch (err) {
            return fallback;
        }
    }

    function initFlatpickr() {
        var dateInput = document.getElementById("pmFilterDate");
        if (!dateInput) {
            return false;
        }

        if (dateInput._flatpickr) {
            flatpickrInstance = dateInput._flatpickr;
            return true;
        }

        if (typeof flatpickr === "undefined") {
            return false;
        }

        try {
            flatpickrInstance = flatpickr(dateInput, {
                dateFormat: "Y-m-d",
                defaultDate: currentDate || undefined,
                allowInput: false,
                appendTo: document.body,
                onReady: function (selectedDates, dateStr, instance) {
                    if (instance && instance.calendarContainer) {
                        instance.calendarContainer.classList.add(
                            "pm-flatpickr",
                        );
                    }
                },
                onChange: function (selectedDates, dateStr) {
                    if (!dateStr || dateStr === currentDate) {
                        return;
                    }
                    currentDate = dateStr;
                    updateShiftTimeRange();
                    refreshDashboard(true);
                },
            });
        } catch (err) {
            console.error("[Production Monitor] Flatpickr init failed:", err);
            return false;
        }

        return true;
    }

    function initSlimSelect() {
        var shiftSelect = document.getElementById("pmFilterShift");
        if (!shiftSelect) {
            return false;
        }

        if (!shiftSelect.pmShiftBound) {
            shiftSelect.pmShiftBound = true;
            shiftSelect.addEventListener("change", function () {
                applyShiftFilter(shiftSelect.value || "all");
            });
        }

        if (shiftSelect.pmSlimSelect) {
            slimSelectInstance = shiftSelect.pmSlimSelect;
            return true;
        }

        if (typeof SlimSelect === "undefined") {
            return false;
        }

        var shiftOptions = Array.prototype.map.call(
            shiftSelect.options,
            function (option) {
                return {
                    text: option.text,
                    value: option.value,
                    selected: option.selected,
                    disabled: option.disabled,
                };
            },
        );

        try {
            slimSelectInstance = new SlimSelect({
                select: shiftSelect,
                data: shiftOptions,
                settings: {
                    showSearch: true,
                    placeholderText: "Select Shift",
                },
                events: {
                    afterChange: function (selectedOptions) {
                        var selected = selectedOptions && selectedOptions[0];
                        applyShiftFilter(selected ? selected.value : "all");
                    },
                },
            });
        } catch (err) {
            console.error("[Production Monitor] Slim Select init failed:", err);
            return false;
        }

        shiftSelect.pmSlimSelect = slimSelectInstance;

        return true;
    }

    function applyShiftFilter(newShift) {
        if (!newShift) {
            return;
        }
        updateShiftTimeRange(newShift);
        if (newShift === currentShift) {
            return;
        }
        currentShift = newShift;
        clearProductionDetailFilters();
        refreshDashboard(true);
    }

    function formatDateOffset(dateValue, dayOffset) {
        var parts = (dateValue || "").split("-").map(Number);
        if (
            parts.length !== 3 ||
            parts.some(function (part) {
                return !isFinite(part);
            })
        ) {
            return dateValue || "";
        }
        var date = new Date(
            Date.UTC(parts[0], parts[1] - 1, parts[2] + dayOffset),
        );
        return [
            date.getUTCFullYear(),
            String(date.getUTCMonth() + 1).padStart(2, "0"),
            String(date.getUTCDate()).padStart(2, "0"),
        ].join("-");
    }

    function updateShiftTimeRange(shiftValue) {
        var select = document.getElementById("pmFilterShift");
        var range = document.getElementById("pmFilterTimeRange");
        if (!select || !range) {
            return;
        }
        var value = shiftValue || select.value || currentShift;
        var option = Array.prototype.find.call(select.options, function (item) {
            return item.value === value;
        });
        if (!option || !option.dataset.startTime || !option.dataset.endTime) {
            return;
        }
        var startDate = formatDateOffset(
            currentDate,
            Number(option.dataset.startDayOffset || 0),
        );
        var endDate = formatDateOffset(
            currentDate,
            Number(option.dataset.endDayOffset || 0),
        );
        range.textContent =
            startDate +
            " " +
            option.dataset.startTime +
            " - " +
            endDate +
            " " +
            option.dataset.endTime;
    }

    function refreshSelectionLabel() {
        var select = document.getElementById("pmFilterShift");
        var selected = select
            ? Array.prototype.find.call(select.options, function (option) {
                  return option.value === currentShift;
              })
            : null;
        var range = document.getElementById("pmFilterTimeRange");
        return (
            currentDate +
            " · " +
            (selected ? selected.text : currentShift) +
            (range && range.textContent ? " · " + range.textContent : "")
        );
    }

    function setRefreshStatus(state, message) {
        var status = document.getElementById("pmRefreshStatus");
        var root = document.getElementById("pmDashboardRoot");
        if (root) {
            root.setAttribute(
                "aria-busy",
                state === "loading" ? "true" : "false",
            );
        }
        if (!status) {
            return;
        }
        status.dataset.state = state;
        status.textContent = message || "";
        status.hidden = !message;
    }

    function fillFilterSelect(
        selectId,
        values,
        currentValue,
        allLabel,
        includeAll,
    ) {
        var select = document.getElementById(selectId);
        if (!select) {
            return;
        }
        var list = values || [];
        var wanted = currentValue || (includeAll === false ? "" : "all");
        var signature = wanted + "|" + list.join(",") + "|" + includeAll;
        if (select.pmSignature === signature) {
            return;
        }
        select.pmSignature = signature;

        var html = "";
        if (includeAll === false && !list.length) {
            html = '<option value="" disabled>No Parts Available</option>';
        } else if (includeAll !== false) {
            html = '<option value="all">' + escapeHtml(allLabel) + "</option>";
        }
        list.forEach(function (value) {
            html +=
                '<option value="' +
                escapeHtml(value) +
                '"' +
                (value === wanted ? " selected" : "") +
                ">" +
                escapeHtml(value) +
                "</option>";
        });
        select.innerHTML = html;
    }

    function renderFilters(data) {
        fillFilterSelect(
            "pmFilterWorkOrder",
            data.available_work_orders,
            data.work_order_filter,
            "All Work Orders",
        );
        fillFilterSelect(
            "pmFilterPartNumber",
            data.available_parts,
            data.part_filter,
            "",
            false,
        );
    }

    function bindFilterSelect(selectId, setter) {
        var select = document.getElementById(selectId);
        if (!select || select.pmBound) {
            return;
        }
        select.pmBound = true;
        select.addEventListener("change", function () {
            var value = select.value || "all";
            setter(value === "all" ? "" : value);
            refreshDashboard(true);
        });
    }

    function renderKpis(data) {
        setText("pmKpiTotalMachines", data.total_machines);
        setText("pmKpiRunning", data.running);
        setText("pmKpiIdle", data.idle);
        setText("pmKpiStopped", data.stopped);
        setText("pmKpiOperators", data.active_operator_count);
        setText("pmKpiProduction", data.total_production);
        setText("pmKpiTarget", "Plan " + orDash(data.total_target) + " Units");
        setText("pmKpiAchievement", orDashPercent(data.achievement));
        setText("pmOperatorCount", data.active_operator_count);

        var ring = document.getElementById("pmKpiRing");
        if (ring) {
            var offset =
                data.ring_offset === null || data.ring_offset === undefined
                    ? 125.66
                    : Number(data.ring_offset).toFixed(1);
            ring.setAttribute("stroke-dashoffset", offset);
        }

        var ringCenter = document.querySelector(".pm-ring-center");
        if (ringCenter) {
            ringCenter.textContent = orDashPercent(data.achievement);
        }
    }

    function renderEmptyState(data) {
        var notice = document.getElementById("pmEmptyNotice");
        if (!notice) {
            return;
        }
        if (data.has_production) {
            notice.hidden = true;
        } else {
            notice.hidden = false;
            var paragraph = notice.querySelector("p");
            if (paragraph) {
                paragraph.innerHTML =
                    "No production records found for line <strong>" +
                    escapeHtml(data.line_name) +
                    "</strong> on <strong>" +
                    escapeHtml(data.production_date) +
                    "</strong>.";
            }
        }

        var windowLabel = document.getElementById("pmWindowLabel");
        if (windowLabel) {
            windowLabel.innerHTML =
                escapeHtml(data.window_start) +
                " &rarr; " +
                escapeHtml(data.window_end);
        }
        setText(
            "pmFilterTimeRange",
            (data.window_start || "") + " - " + (data.window_end || ""),
        );
    }

    function formatCycleTimeMinutes(card) {
        var seconds = Number(card.cycle_time_seconds);
        if (
            card.cycle_time_seconds === null ||
            card.cycle_time_seconds === undefined ||
            card.cycle_time_seconds === "" ||
            !isFinite(seconds) ||
            seconds <= 0
        ) {
            return "—";
        }
        return (seconds / 60).toFixed(2);
    }

    function renderMachineFlow(cards) {
        var container = document.getElementById("pmFlowContainer");
        if (!container) {
            return;
        }

        if (!cards || !cards.length) {
            container.innerHTML =
                '<div class="pm-empty-state"><p>No machines assigned to this line.</p></div>';
            return;
        }

        var html = [];
        cards.forEach(function (card) {
            var achievement =
                card.achievement === null || card.achievement === undefined
                    ? null
                    : Number(card.achievement);
            var progressWidth =
                achievement === null || !isFinite(achievement)
                    ? 0
                    : Math.max(0, Math.min(100, achievement));
            var achievementLabel =
                achievement === null || !isFinite(achievement)
                    ? "—"
                    : orDashPercent(achievement);
            html.push(
                '<div class="pm-machine-card ' +
                    escapeHtml(card.status_class) +
                    '">' +
                    '<div class="pm-machine-header">' +
                    '<span class="pm-machine-id" title="' +
                    escapeHtml(card.machine_name) +
                    '">' +
                    escapeHtml(card.machine_name) +
                    "</span>" +
                    '<span class="pm-machine-status ' +
                    escapeHtml(card.status_class) +
                    '">' +
                    escapeHtml(card.status) +
                    "</span>" +
                    "</div>" +
                    '<div class="pm-machine-metrics">' +
                    '<div class="pm-metric-row pm-metric-row-primary">' +
                    '<div class="pm-metric"><span class="pm-metric-label">Actual</span>' +
                    '<span class="pm-metric-value">' +
                    escapeHtml(orDash(card.today_production)) +
                    "</span></div>" +
                    '<div class="pm-metric"><span class="pm-metric-label">This Hour</span>' +
                    '<span class="pm-metric-value">' +
                    escapeHtml(orDash(card.current_hour)) +
                    "</span></div>" +
                    '<div class="pm-metric"><span class="pm-metric-label">Plan / Target</span>' +
                    '<span class="pm-metric-value">' +
                    escapeHtml(orDash(card.target)) +
                    "</span></div></div>" +
                    '<div class="pm-metric-row pm-metric-row-secondary">' +
                    '<div class="pm-metric"><span class="pm-metric-label">Cycle Time</span>' +
                    '<span class="pm-metric-value">' +
                    escapeHtml(formatCycleTimeMinutes(card)) +
                    "</span></div>" +
                    '<div class="pm-metric"><span class="pm-metric-label">Run Time</span>' +
                    '<span class="pm-metric-value">' +
                    escapeHtml(orDash(card.runtime)) +
                    "</span></div></div>" +
                    '<div class="pm-progress-bar">' +
                    '<svg class="pm-progress-track" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true">' +
                    '<rect class="pm-progress-fill" x="0" y="0" width="' +
                    progressWidth +
                    '" height="8" rx="4"></rect></svg>' +
                    '<span class="pm-progress-text">' +
                    escapeHtml(achievementLabel) +
                    "</span></div>" +
                    "</div></div>",
            );
        });

        container.innerHTML = html.join("");
    }

    function renderPartWise(rows) {
        var body = document.getElementById("pmPartWiseBody");
        if (!body) {
            return;
        }
        if (!rows || !rows.length) {
            body.innerHTML = emptyRow(
                7,
                "No production records for this period.",
            );
            return;
        }
        body.innerHTML = rows
            .map(function (r) {
                return (
                    "<tr><td>" +
                    escapeHtml(r.no) +
                    '</td><td class="pm-part-no">' +
                    escapeHtml(r.part_no) +
                    "</td><td>" +
                    escapeHtml(r.name) +
                    "</td><td>" +
                    escapeHtml(r.wo) +
                    "</td><td>" +
                    escapeHtml(r.quantity) +
                    "</td><td>" +
                    escapeHtml(orDash(r.target)) +
                    '</td><td><span class="pm-badge pm-badge-success">' +
                    escapeHtml(orDashPercent(r.achievement)) +
                    "</span></td></tr>"
                );
            })
            .join("");
    }

    function renderWorkOrders(rows) {
        var body = document.getElementById("pmWorkOrderBody");
        if (!body) {
            return;
        }
        if (!rows || !rows.length) {
            body.innerHTML = emptyRow(9, "No work orders for this period.");
            updateTablePagination("pmWorkOrderBody", "pmWorkOrderPagination");
            return;
        }
        body.innerHTML = rows
            .map(function (r) {
                var statusClass =
                    "pm-status-" +
                    String(r.status || "pending")
                        .toLowerCase()
                        .replace(/\s+/g, "-");
                var achievement = Number(r.achievement);
                var achievementClass =
                    r.achievement === null ||
                    r.achievement === undefined ||
                    r.achievement === "" ||
                    !isFinite(achievement)
                        ? "pm-achievement-unavailable"
                        : achievement < 20
                          ? "pm-achievement-low"
                          : "pm-achievement-high";
                return (
                    "<tr><td>" +
                    escapeHtml(r.no) +
                    '</td><td class="pm-wo">' +
                    escapeHtml(r.wo) +
                    "</td><td>" +
                    escapeHtml(r.part_no) +
                    "</td><td>" +
                    escapeHtml(r.machines) +
                    "</td><td>" +
                    escapeHtml(r.produced) +
                    "</td><td>" +
                    escapeHtml(orDash(r.target)) +
                    '</td><td><span class="pm-badge pm-badge-ach ' +
                    achievementClass +
                    '">' +
                    escapeHtml(orDashPercent(r.achievement)) +
                    "</span></td><td>" +
                    escapeHtml(orDash(r.balance)) +
                    '</td><td><span class="pm-badge ' +
                    escapeHtml(statusClass) +
                    '">' +
                    escapeHtml(r.status) +
                    "</span></td></tr>"
                );
            })
            .join("");
        updateTablePagination("pmWorkOrderBody", "pmWorkOrderPagination");
    }

    function renderOperators(rows) {
        var body = document.getElementById("pmOperatorBody");
        if (!body) {
            return;
        }
        if (!rows || !rows.length) {
            body.innerHTML = emptyRow(7, "No operators for this period.");
            return;
        }
        body.innerHTML = rows
            .map(function (r) {
                return (
                    "<tr><td>" +
                    escapeHtml(r.no) +
                    "</td><td>" +
                    escapeHtml(r.emp_id) +
                    "</td><td>" +
                    escapeHtml(r.name) +
                    "</td><td>" +
                    escapeHtml(r.machine) +
                    "</td><td>" +
                    escapeHtml(r.since) +
                    "</td><td>" +
                    escapeHtml(r.duration) +
                    '</td><td><span class="pm-badge pm-badge-success">' +
                    escapeHtml(r.status) +
                    "</span></td></tr>"
                );
            })
            .join("");
    }

    function renderMachineWise(rows) {
        var body = document.getElementById("pmMachineWiseBody");
        if (!body) {
            return;
        }
        if (!rows || !rows.length) {
            body.innerHTML = emptyRow(
                8,
                "No machine-wise production for this period.",
            );
            updateTablePagination(
                "pmMachineWiseBody",
                "pmMachineWisePagination",
            );
            return;
        }
        body.innerHTML = rows
            .map(function (r) {
                var statusClass =
                    "pm-status-" +
                    String(r.status || "idle")
                        .toLowerCase()
                        .replace(/\s+/g, "-");
                var achievement = Number(r.achievement);
                var achievementClass =
                    r.achievement === null ||
                    r.achievement === undefined ||
                    r.achievement === "" ||
                    !isFinite(achievement)
                        ? "pm-achievement-unavailable"
                        : achievement < 20
                          ? "pm-achievement-low"
                          : "pm-achievement-high";
                return (
                    "<tr><td>" +
                    escapeHtml(r.no) +
                    '</td><td class="pm-machine-name-cell">' +
                    escapeHtml(r.machine) +
                    "</td><td>" +
                    escapeHtml(r.wo) +
                    "</td><td>" +
                    escapeHtml(r.part_no) +
                    "</td><td>" +
                    escapeHtml(orDash(r.quantity)) +
                    "</td><td>" +
                    escapeHtml(orDash(r.target)) +
                    '</td><td><span class="pm-badge pm-badge-ach ' +
                    achievementClass +
                    '">' +
                    escapeHtml(orDashPercent(r.achievement)) +
                    "</span></td><td><span class='pm-badge " +
                    escapeHtml(statusClass) +
                    "'>" +
                    escapeHtml(r.status) +
                    "</span></td></tr>"
                );
            })
            .join("");
        updateTablePagination("pmMachineWiseBody", "pmMachineWisePagination");
    }

    function renderSummaryLegend(summary) {
        var legend = document.getElementById("pmSummaryLegend");
        summary = summary || [];
        if (legend) {
            if (!summary.length) {
                legend.innerHTML =
                    '<span class="pm-summary-legend-value">No part production</span>';
            } else {
                legend.innerHTML = summary
                    .map(function (item) {
                        return (
                            '<div class="pm-summary-legend-row">' +
                            '<span class="pm-summary-legend-dot" style="background-color:' +
                            escapeHtml(item.color) +
                            '"></span><span class="pm-summary-legend-label">' +
                            escapeHtml(item.label) +
                            '</span><span class="pm-summary-legend-value">' +
                            escapeHtml(item.count) +
                            " · " +
                            escapeHtml(item.share) +
                            "%</span></div>"
                        );
                    })
                    .join("");
            }
        }
    }

    function renderSummary(data) {
        setText("pmDoughnutTotal", data.trace_total_production);
        setText("pmSummaryTotal", data.trace_total_production);
        setText("pmSummaryTarget", orDash(data.total_target));
        setText("pmSummaryAch", orDashPercent(data.achievement));
        renderSummaryLegend(data.production_summary);
    }

    function buildHourlyChart(
        labels,
        units,
        operators,
        hourlyDataAvailable,
        operatorDataAvailable,
    ) {
        if (typeof Highcharts === "undefined") {
            return null;
        }
        var container = document.getElementById("pmHourlyChart");
        if (!container) {
            return null;
        }
        var palette = chartPalette();
        return Highcharts.chart(container, {
            chart: {
                type: "column",
                backgroundColor: "transparent",
                spacing: [8, 12, 28, 12],
                style: {
                    fontFamily:
                        "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
                },
            },
            title: { text: null },
            credits: { enabled: false },
            legend: {
                enabled: true,
                align: "center",
                verticalAlign: "bottom",
                itemStyle: { color: palette.text, fontSize: "10px" },
                itemHoverStyle: { color: palette.text },
                itemDistance: 18,
            },
            xAxis: {
                categories: labels || [],
                labels: {
                    rotation: -45,
                    y: 12,
                    style: { color: palette.muted, fontSize: "8px" },
                },
                gridLineColor: palette.grid,
                lineColor: palette.border,
            },
            yAxis: [
                {
                    title: {
                        text: "Units",
                        style: { color: palette.muted, fontSize: "9px" },
                    },
                    labels: {
                        style: { color: palette.muted, fontSize: "9px" },
                    },
                    gridLineColor: palette.grid,
                    min: 0,
                    allowDecimals: false,
                    endOnTick: true,
                },
                {
                    title: {
                        text: "Operators",
                        style: { color: palette.success, fontSize: "9px" },
                    },
                    labels: {
                        style: { color: palette.success, fontSize: "9px" },
                    },
                    min: 0,
                    opposite: true,
                    allowDecimals: false,
                    endOnTick: true,
                    visible: Boolean(operatorDataAvailable),
                },
            ],
            series: [
                {
                    name: "Units Produced",
                    type: "column",
                    data: hourlyDataAvailable ? units || [] : [],
                    color: palette.accent,
                    borderColor: palette.border,
                    borderWidth: 1,
                    yAxis: 0,
                    tooltip: { valueSuffix: " units" },
                    pointPadding: 0.05,
                    groupPadding: 0.08,
                    maxPointWidth: 28,
                    dataLabels: {
                        enabled: true,
                        formatter: function () {
                            return this.y === null ? null : this.y;
                        },
                        style: {
                            color: palette.text,
                            fontSize: "8px",
                            fontWeight: "500",
                            textOutline: "none",
                        },
                    },
                },
                {
                    name: "Active Operators",
                    type: "line",
                    data: operatorDataAvailable ? operators || [] : [],
                    color: palette.success,
                    lineWidth: 2,
                    visible: Boolean(operatorDataAvailable),
                    showInLegend: Boolean(operatorDataAvailable),
                    tooltip: { valueSuffix: " operators" },
                    marker: {
                        radius: 3,
                        fillColor: palette.success,
                        lineWidth: 0,
                    },
                    yAxis: 1,
                },
            ],
            tooltip: {
                shared: true,
                ...chartTooltipOptions(palette),
                valueDecimals: 0,
            },
            plotOptions: {
                column: { borderRadius: 3, borderWidth: 0 },
            },
        });
    }

    function buildDoughnutChart(summary) {
        if (typeof Highcharts === "undefined") {
            return null;
        }
        var container = document.getElementById("pmDoughnutChart");
        if (!container) {
            return null;
        }
        var palette = chartPalette();
        return Highcharts.chart(container, {
            chart: {
                type: "pie",
                backgroundColor: "transparent",
                spacing: [0, 0, 0, 0],
                style: {
                    fontFamily:
                        "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
                },
            },
            title: { text: null },
            credits: { enabled: false },
            legend: { enabled: false },
            tooltip: {
                pointFormatter: function () {
                    return (
                        this.name +
                        ": " +
                        this.y +
                        " units (" +
                        Highcharts.numberFormat(this.percentage, 1) +
                        "%)"
                    );
                },
                ...chartTooltipOptions(palette),
            },
            plotOptions: {
                pie: {
                    innerSize: "70%",
                    borderColor: palette.border,
                    borderWidth: 2,
                    dataLabels: { enabled: false },
                    showInLegend: false,
                },
            },
            series: [
                {
                    data: summary.map(function (item) {
                        return {
                            name: item.label,
                            y: item.count,
                            color: item.color,
                        };
                    }),
                },
            ],
        });
    }

    function updateChartTheme() {
        if (typeof Highcharts === "undefined") {
            return;
        }
        var palette = chartPalette(theme);

        if (charts.hourly) {
            var xAxis = charts.hourly.xAxis[0];
            if (xAxis) {
                xAxis.update({
                    labels: {
                        style: { color: palette.muted, fontSize: "9px" },
                    },
                    gridLineColor: palette.grid,
                });
            }
            var yAxes = charts.hourly.yAxis;
            if (yAxes && yAxes[0]) {
                yAxes[0].update({
                    labels: {
                        style: { color: palette.muted, fontSize: "9px" },
                    },
                    gridLineColor: palette.grid,
                    title: {
                        text: "Units",
                        style: {
                            color: palette.muted,
                            fontSize: "9px",
                        },
                    },
                });
            }
            if (yAxes && yAxes[1]) {
                yAxes[1].update({
                    labels: {
                        style: { color: palette.muted, fontSize: "9px" },
                    },
                    gridLineColor: palette.grid,
                    title: {
                        text: "Operators",
                        style: {
                            color: palette.muted,
                            fontSize: "9px",
                        },
                    },
                });
            }
            var legend = charts.hourly.legend;
            if (legend) {
                legend.update({
                    itemStyle: { color: palette.text, fontSize: "10px" },
                });
            }
            charts.hourly.series[0].update({
                type: "column",
                color: palette.accent,
                borderColor: palette.border,
                pointPadding: 0.05,
                groupPadding: 0.08,
                maxPointWidth: 28,
                dataLabels: {
                    style: {
                        color: palette.text,
                        fontSize: "8px",
                        fontWeight: "500",
                        textOutline: "none",
                    },
                },
            });
            charts.hourly.series[1].update({ color: palette.success });
            charts.hourly.update({
                tooltip: chartTooltipOptions(palette),
            });
            charts.hourly.redraw();
        }

        if (charts.doughnut) {
            charts.doughnut.series[0].update({
                borderColor: palette.border,
                borderWidth: 2,
            });
            charts.doughnut.update({
                tooltip: chartTooltipOptions(palette),
            });
            charts.doughnut.redraw();
        }
    }

    function updateCharts(data) {
        if (typeof Highcharts === "undefined") {
            return;
        }

        var operatorDataAvailable = Boolean(
            data.hourly_operator_data_available,
        );
        var hourlyDataAvailable = Boolean(data.hourly_data_available);
        if (charts.hourly) {
            charts.hourly.xAxis[0].setCategories(data.hourly_labels || []);
            charts.hourly.series[0].setData(
                hourlyDataAvailable ? data.hourly_units || [] : [],
                false,
            );
            charts.hourly.series[1].setData(
                operatorDataAvailable ? data.hourly_operators || [] : [],
                false,
            );
            charts.hourly.series[1].update(
                { showInLegend: operatorDataAvailable },
                false,
            );
            charts.hourly.series[1].setVisible(operatorDataAvailable, false);
            if (charts.hourly.yAxis[1]) {
                charts.hourly.yAxis[1].update(
                    { visible: operatorDataAvailable },
                    false,
                );
            }
            charts.hourly.redraw();
        } else {
            charts.hourly = buildHourlyChart(
                data.hourly_labels || [],
                data.hourly_units || [],
                data.hourly_operators || [],
                hourlyDataAvailable,
                operatorDataAvailable,
            );
        }

        var summary = data.production_summary || [];
        if (charts.doughnut) {
            charts.doughnut.series[0].setData(
                summary.map(function (item) {
                    return {
                        name: item.label,
                        y: item.count,
                        color: item.color,
                    };
                }),
                true,
            );
            charts.doughnut.redraw();
        } else {
            charts.doughnut = buildDoughnutChart(summary);
        }
    }

    function renderDashboard(data) {
        renderKpis(data);
        renderEmptyState(data);
        renderFilters(data);
        renderMachineFlow(data.machine_cards);
        renderPartWise(data.part_wise);
        renderWorkOrders(data.work_order_summary);
        renderMachineWise(data.machine_wise);
        renderSummary(data);
        updateCharts(data);
    }

    function refreshDashboard(showLoading) {
        if (!API_URL) {
            if (showLoading) {
                setRefreshStatus("error", "Dashboard API is unavailable.");
            }
            return;
        }

        if (showLoading) {
            setRefreshStatus(
                "loading",
                "Refreshing production for " + refreshSelectionLabel() + "…",
            );
        }
        if (requestInFlight) {
            refreshPending = true;
            return;
        }

        var url =
            API_URL +
            "?line=" +
            encodeURIComponent(lineName) +
            "&date=" +
            encodeURIComponent(currentDate) +
            "&shift=" +
            encodeURIComponent(currentShift) +
            "&work_order=" +
            encodeURIComponent(currentWorkOrder) +
            "&part=" +
            encodeURIComponent(currentPart);
        var requestedFilters = {
            date: currentDate,
            shift: currentShift,
            work_order: currentWorkOrder,
            part: currentPart,
        };

        requestInFlight = true;

        fetch(url, {
            method: "GET",
            cache: "no-store",
            headers: {
                "X-Requested-With": "XMLHttpRequest",
                Accept: "application/json",
            },
        })
            .then(function (response) {
                if (!response.ok) {
                    return response.text().then(function (body) {
                        var detail = "";
                        try {
                            var errorPayload = JSON.parse(body);
                            detail =
                                errorPayload.error || errorPayload.detail || "";
                        } catch (err) {
                            detail = body
                                .replace(/<[^>]*>/g, " ")
                                .replace(/\s+/g, " ")
                                .trim()
                                .slice(0, 240);
                        }
                        throw new Error(
                            "Dashboard API returned HTTP " +
                                response.status +
                                (detail ? ": " + detail : "") +
                                " (" +
                                response.url +
                                ")",
                        );
                    });
                }
                return response.json();
            })
            .then(function (payload) {
                if (!payload || !payload.success) {
                    var errorMessage =
                        (payload && payload.error) ||
                        "The dashboard could not refresh.";
                    console.warn(
                        "[Production Monitor] Refresh failed:",
                        errorMessage,
                    );
                    if (!refreshPending) {
                        setRefreshStatus("error", errorMessage);
                    }
                    return;
                }
                var data = payload.data || {};
                if (
                    data.production_date !== requestedFilters.date ||
                    data.shift_filter !== requestedFilters.shift ||
                    (data.work_order_filter || "") !==
                        requestedFilters.work_order
                ) {
                    refreshPending = true;
                    return;
                }
                if (
                    requestedFilters.date !== currentDate ||
                    requestedFilters.shift !== currentShift ||
                    requestedFilters.work_order !== currentWorkOrder ||
                    requestedFilters.part !== currentPart
                ) {
                    refreshPending = true;
                    return;
                }
                currentPart = data.part_filter || "";
                renderDashboard(data);
                setRefreshStatus(
                    "success",
                    "Updated production for " + refreshSelectionLabel() + ".",
                );
            })
            .catch(function (err) {
                console.warn("[Production Monitor] Refresh error:", err);
                if (!refreshPending) {
                    setRefreshStatus(
                        "error",
                        err.message ||
                            "Production refresh failed. Please try again.",
                    );
                }
            })
            .then(function () {
                requestInFlight = false;
                if (refreshPending) {
                    refreshPending = false;
                    refreshDashboard(true);
                }
            });
    }

    function startPolling() {
        if (pollTimer) {
            clearInterval(pollTimer);
        }
        pollTimer = setInterval(refreshDashboard, POLL_INTERVAL_MS);
    }

    function bootstrapFilters() {
        var dateReady = initFlatpickr();
        initSlimSelect();

        if (!dateReady && document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", bootstrapFilters, {
                once: true,
            });
        }
    }

    function initCharts() {
        if (typeof Highcharts === "undefined") {
            console.warn(
                "[Production Monitor] Highcharts not loaded; skipping charts.",
            );
            return;
        }
        charts.hourly = buildHourlyChart(
            readJsonScript("pmHourlyLabels", []),
            readJsonScript("pmHourlyUnits", []),
            readJsonScript("pmHourlyOperators", []),
            readJsonScript("pmHourlyDataAvailable", false),
            readJsonScript("pmHourlyOperatorDataAvailable", false),
        );
        charts.doughnut = buildDoughnutChart(
            readJsonScript("pmProductionSummary", []),
        );
        renderSummaryLegend(readJsonScript("pmProductionSummary", []));
    }

    theme = readStoredTheme();
    initThemeToggle();
    initCharts();
    applyTheme(theme);

    bootstrapFilters();
    updateShiftTimeRange();
    updateTablePagination("pmWorkOrderBody", "pmWorkOrderPagination");
    updateTablePagination("pmMachineWiseBody", "pmMachineWisePagination");
    bindFilterSelect("pmFilterWorkOrder", function (value) {
        currentWorkOrder = value;
    });
    bindFilterSelect("pmFilterPartNumber", function (value) {
        currentPart = value;
    });
    startPolling();
    refreshDashboard(true);

    window.pmDemo = {
        lineName: lineName,
        refresh: refreshDashboard,
        getFilters: function () {
            return {
                date: currentDate,
                shift: currentShift,
                work_order: currentWorkOrder,
                part: currentPart,
            };
        },
        getTheme: function () {
            return theme;
        },
        setTheme: function (nextTheme) {
            applyTheme(nextTheme);
            storeTheme(theme);
        },
    };
})();
