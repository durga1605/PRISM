const _meta = document.getElementById("oeeshift-meta").dataset;
const OEE_SHIFT_URL = _meta.urlOeereport;
const LEFT_LOGO_URL = _meta.urlLogoLeft;
const RIGHT_LOGO_URL = _meta.urlLogoRight;

let leftLogoBase64 = null;
let rightLogoBase64 = null;
let logosLoading = null;

const OEE_ROWS_PER_PAGE = 20;

let currentReportType =
    window.__oeereportReportType ||
    document.getElementById("report-type")?.value ||
    "partcount";
let currentData = [];
let currentTotalActual = 0;
let allLines = window.__oeereportAllLines || [];
let allMachines = window.__oeereportAllMachines || [];
let allShifts = window.__oeereportAllShifts || [];
let allPartNumbers = [];
let currentAvailableMachines = [];
let currentSelectedMachines = [];
let machineSlimSelect = null;
let shiftSlimSelect = null;
let updatingShiftDropdown = false;
let updatingMachineDropdown = false;
let updatingPartNumberDropdown = false;
let lastHandledShiftValue = null;
let partNumberSlimSelect = null;
let startDatePicker = null;
let endDatePicker = null;
let tableBuilt = false;
let pendingRows = window.__oeereportInitialData || [];
let activeReportRequest = null;
let activeReportRequestKey = null;
let reportRequestId = 0;

// ── logo utils ────────────────────────────────────────────────────────────────
function loadImageAsBase64(url) {
    return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = function () {
            const canvas = document.createElement("canvas");
            canvas.width = img.naturalWidth;
            canvas.height = img.naturalHeight;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(img, 0, 0);
            resolve(canvas.toDataURL("image/png"));
        };
        img.onerror = reject;
        img.src = url;
    });
}

function ensureLogosLoaded() {
    if (leftLogoBase64 && rightLogoBase64) return Promise.resolve();
    if (!logosLoading) {
        logosLoading = Promise.all([
            loadImageAsBase64(LEFT_LOGO_URL),
            loadImageAsBase64(RIGHT_LOGO_URL),
        ]).then(([left, right]) => {
            leftLogoBase64 = left;
            rightLogoBase64 = right;
        });
    }
    return logosLoading;
}

// ── UI helpers ────────────────────────────────────────────────────────────────
function showLoading(show) {
    const el = document.getElementById("loading");
    if (!el) return;
    if (show) {
        const messages = {
            shift: "Loading Shift-wise OEE...",
            partcount: "Loading Production Part Qty...",
            oeedaily: "Loading OEE Daily...",
        };
        const message = el.querySelector(
            ".oee-loading-modal span:not([aria-hidden='true'])",
        );
        if (message) {
            message.textContent =
                messages[currentReportType] || "Loading OEE report...";
        }
    }
    el.classList.toggle("d-none", !show);
}

function setReportTitle(type) {
    const el = document.getElementById("report-title");
    if (!el) return;
    const titles = {
        shift: "SHIFT-WISE OEE REPORT",
        machine: "MACHINE-WISE OEE REPORT",
        partcount: "PRODUCTION PART QTY REPORT",
        oeedaily: "OEE DAILY REPORT",
    };
    el.textContent = titles[type] || "REPORT";
    updateMachineSubtitle();
}

function updateMachineSubtitle() {
    const el = document.getElementById("report-subtitle");
    if (!el) return;
    if (currentSelectedMachines.length)
        el.textContent = `Machines: ${currentSelectedMachines.join(", ")}`;
    else if (currentAvailableMachines && currentAvailableMachines.length > 0)
        el.textContent = `Machines: ${currentAvailableMachines.join(", ")}`;
    else el.textContent = "";
}

function getDayName(dateStr) {
    if (!dateStr) return "";
    try {
        const d = new Date(dateStr + "T00:00:00");
        return d.toLocaleDateString("en-US", { weekday: "long" }).toUpperCase();
    } catch (e) {
        return "";
    }
}

function formatDateDisplay(dateStr) {
    if (!dateStr) return "";
    const parts = dateStr.split("-");
    if (parts.length === 3) return `${parts[2]}-${parts[1]}-${parts[0]}`;
    return dateStr;
}

// ── Partcount: dynamic grouping annotations + rowSpan-like Tabulator renderers ─
// Tabulator has no native rowspan. Merged columns render their value only on the
// anchor row; continuation cells keep the column tint and drop internal borders,
// producing a rowspan-like visual. All data comes from the flat API list.
function partCountRowsForTable(rows) {
    if (!rows || !rows.length) return [];
    var out = rows.slice().sort(function (a, b) {
        var da = a.date || "",
            db = b.date || "";
        if (da !== db) return da < db ? 1 : -1; // date desc
        var la = (a.line || "").toString(),
            lb = (b.line || "").toString();
        if (la !== lb) return la < lb ? -1 : 1;
        var ma = (a.machine || "").toString(),
            mb = (b.machine || "").toString();
        if (ma !== mb) return ma < mb ? -1 : 1;
        return 0; // keep original shift order (stable)
    });

    // Machine-block anchors: Date / Day / Machine span a machine's shifts.
    for (var i = 0, n = out.length; i < n; ) {
        var mKey =
            out[i].date +
            "|" +
            (out[i].line || "") +
            "|" +
            (out[i].machine || "");
        var j = i;
        while (
            j < n &&
            out[j].date +
                "|" +
                (out[j].line || "") +
                "|" +
                (out[j].machine || "") ===
                mKey
        )
            j++;
        var mLen = j - i;
        var mMid = Math.floor(mLen / 2);
        var dayWise = 0;
        for (var k = i; k < j; k++)
            dayWise += Number(out[k].actual) || Number(out[k].total) || 0;
        var tgt = Number(out[i].target) || 0;
        for (var kk = 0; kk < mLen; kk++) {
            out[i + kk]._mfirst = kk === 0;
            out[i + kk]._mlast = kk === mLen - 1;
            out[i + kk]._sum = kk === mMid;
            out[i + kk]._dayWise = dayWise;
            out[i + kk]._tgt = tgt;
            out[i + kk]._var = tgt - dayWise;
        }
        i = j;
    }
    // Line-block anchors: Line spans every machine under the same date+line.
    for (var p = 0, q = out.length; p < q; ) {
        var lKey = out[p].date + "|" + (out[p].line || "");
        var r = p;
        while (r < q && out[r].date + "|" + (out[r].line || "") === lKey) r++;
        var lLen = r - p;
        for (var s = 0; s < lLen; s++) {
            out[p + s]._lfirst = s === 0;
            out[p + s]._llast = s === lLen - 1;
        }
        p = r;
    }
    return out;
}

function _pcMergedBorders(cell, isFirst, isLast) {
    var el = cell.getElement();
    el.style.borderTop = isFirst ? "" : "none";
    el.style.borderBottom = isLast ? "" : "none";
}

function pcDateFormatter(cell) {
    var d = cell.getData();
    _pcMergedBorders(cell, d._mfirst, d._mlast);
    return d._mfirst ? formatDateDisplay(cell.getValue()) : "";
}
function pcDayFormatter(cell) {
    var d = cell.getData();
    _pcMergedBorders(cell, d._mfirst, d._mlast);
    if (!d._mfirst) return "";
    return cell.getValue() || getDayName(d.date) || "";
}
function pcLineFormatter(cell) {
    var d = cell.getData();
    _pcMergedBorders(cell, d._lfirst, d._llast);
    return d._lfirst ? String(cell.getValue() || "") : "";
}
function pcMachineFormatter(cell) {
    var d = cell.getData();
    _pcMergedBorders(cell, d._mfirst, d._mlast);
    return d._mfirst ? String(cell.getValue() || "") : "";
}
function pcQtyFormatter(cell) {
    var v = Number(cell.getValue()) || Number(cell.getData().total) || 0;
    return v ? String(v) : "0";
}
function pcDayQtyFormatter(cell) {
    var d = cell.getData();
    return d._sum && d._dayWise != null ? String(d._dayWise) : "";
}
function pcTargetFormatter(cell) {
    var d = cell.getData();
    return d._sum ? String(d._tgt || 0) : "";
}
function pcVarianceFormatter(cell) {
    var d = cell.getData();
    return d._sum ? String(d._var != null ? d._var : 0) : "";
}
function pcDowntimeFormatter(cell) {
    var v = Number(cell.getValue()) || 0;
    return v < 60 ? v + " mins" : (v / 60).toFixed(2) + " hrs";
}
function pcReasonFormatter(cell) {
    var entries = cell.getValue() || [];
    if (!entries.length) return "";
    var ul = document.createElement("ul");
    ul.className = "downtime-reason-list";
    entries.forEach(function (e) {
        var li = document.createElement("li");
        li.textContent =
            (e && e.short_text ? e.short_text : "") +
            ": " +
            (e && e.minutes != null ? Number(e.minutes) : 0) +
            " mins";
        ul.appendChild(li);
    });
    return ul;
}

// ── Tabulator columns (shift / machine / partcount / oeedaily) ────────────────
const REPORT_COLUMNS = {
    shift: [
        {
            title: "Date",
            field: "date",
            formatter: (c) => formatDateDisplay(c.getValue()),
            minWidth: 90,
        },
        { title: "Day", field: "day", minWidth: 75 },
        { title: "Line", field: "line", minWidth: 80 },
        { title: "Shift", field: "shift", hozAlign: "center", minWidth: 70 },
        { title: "Machine", field: "machine", minWidth: 90 },
        {
            title: "Overall OEE (%)",
            field: "oee",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Availability (%)",
            field: "availability",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Performance (%)",
            field: "performance",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Quality (%)",
            field: "quality",
            hozAlign: "center",
            minWidth: 85,
        },
        { title: "Target", field: "target", hozAlign: "center", minWidth: 70 },
        { title: "Actual", field: "actual", hozAlign: "center", minWidth: 70 },
        // { title: "Variance", field: "variance", hozAlign: "center", minWidth: 80 },
        {
            title: "Downtime (min)",
            field: "downtime",
            hozAlign: "center",
            minWidth: 100,
        },
        { title: "Downtime Reason", field: "remarks", minWidth: 100 },
        {
            title: "Run Time (min)",
            field: "run_time",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Idle Time (min)",
            field: "idle_time",
            hozAlign: "center",
            minWidth: 100,
        },
    ],
    machine: [
        { title: "Line", field: "line", minWidth: 80 },
        { title: "Machine", field: "machine", minWidth: 90 },
        {
            title: "Date",
            field: "date",
            formatter: (c) => formatDateDisplay(c.getValue()),
            minWidth: 90,
        },
        { title: "Day", field: "day", minWidth: 75 },
        { title: "Shift", field: "shift", hozAlign: "center", minWidth: 70 },
        { title: "Target", field: "target", hozAlign: "center", minWidth: 70 },
        { title: "Actual", field: "actual", hozAlign: "center", minWidth: 70 },
        {
            title: "Variance",
            field: "variance",
            hozAlign: "center",
            minWidth: 80,
        },
        { title: "OEE (%)", field: "oee", hozAlign: "center", minWidth: 80 },
        {
            title: "Availability (%)",
            field: "availability",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Performance (%)",
            field: "performance",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Quality (%)",
            field: "quality",
            hozAlign: "center",
            minWidth: 85,
        },
        {
            title: "Downtime (min)",
            field: "downtime",
            hozAlign: "center",
            minWidth: 100,
        },
        { title: "Downtime Reason", field: "remarks", minWidth: 100 },
        {
            title: "Run Time (min)",
            field: "run_time",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Idle Time (min)",
            field: "idle_time",
            hozAlign: "center",
            minWidth: 100,
        },
    ],
    partcount: [
        {
            title: "Date",
            field: "date",
            frozen: true,
            cssClass: "pc-merge-date",
            minWidth: 105,
            widthGrow: 1,
            formatter: pcDateFormatter,
        },
        {
            title: "Day",
            field: "day",
            frozen: true,
            cssClass: "pc-merge-day",
            minWidth: 95,
            widthGrow: 1,
            formatter: pcDayFormatter,
        },
        {
            title: "Block",
            field: "line",
            frozen: true,
            cssClass: "pc-merge-line",
            minWidth: 115,
            widthGrow: 1.1,
            formatter: pcLineFormatter,
        },
        {
            title: "Machine",
            field: "machine",
            frozen: true,
            cssClass: "pc-merge-machine",
            minWidth: 110,
            widthGrow: 1,
            formatter: pcMachineFormatter,
        },
        {
            title: "Part No",
            field: "part_no",
            minWidth: 90,
            widthGrow: 0.8,
        },
        {
            title: "Shift",
            field: "shift",
            hozAlign: "center",
            minWidth: 80,
            widthGrow: 0.8,
        },
        {
            title: "Shift-wise QTY",
            field: "actual",
            hozAlign: "right",
            cssClass: "pc-num",
            minWidth: 105,
            widthGrow: 1,
            formatter: pcQtyFormatter,
        },
        {
            title: "Day-wise QTY",
            field: "daywise",
            hozAlign: "right",
            cssClass: "pc-num",
            minWidth: 105,
            widthGrow: 1,
            formatter: pcDayQtyFormatter,
        },
        {
            title: "Planned QTY",
            field: "target",
            hozAlign: "right",
            cssClass: "pc-num",
            minWidth: 95,
            widthGrow: 0.9,
            formatter: pcTargetFormatter,
        },
        {
            title: "Variance",
            field: "variance",
            hozAlign: "right",
            cssClass: "pc-num",
            minWidth: 90,
            widthGrow: 0.9,
            formatter: pcVarianceFormatter,
        },
        {
            title: "Downtime Min/Hrs",
            field: "downtime",
            hozAlign: "right",
            cssClass: "pc-num",
            minWidth: 110,
            widthGrow: 1,
            formatter: pcDowntimeFormatter,
        },
        {
            title: "Downtime Reason",
            field: "downtime_entries",
            minWidth: 150,
            widthGrow: 2,
            cssClass: "pc-reason",
            formatter: pcReasonFormatter,
        },
    ],
    oeedaily: [
        {
            title: "Date",
            field: "date",
            formatter: (c) => {
                const v = c.getValue();
                return v ? String(v).substring(0, 10) : "";
            },
            minWidth: 90,
        },
        { title: "Machine", field: "machine", minWidth: 100 },
        {
            title: "Overall OEE",
            field: "overall_oee",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Availability (%)",
            field: "availability",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Performance (%)",
            field: "performance",
            hozAlign: "center",
            minWidth: 100,
        },
        {
            title: "Quality (%)",
            field: "quality",
            hozAlign: "center",
            minWidth: 85,
        },
        {
            title: "Planned",
            field: "planned",
            hozAlign: "center",
            minWidth: 75,
        },
        {
            title: "Actual Count",
            field: "actual",
            hozAlign: "center",
            minWidth: 90,
        },
        {
            title: "Downtime (min)",
            field: "downtime",
            hozAlign: "center",
            minWidth: 100,
        },
    ],
};

let oeeTable = null;

// ── Tabulator render ──────────────────────────────────────────────────────────
function getTabulatorOptions(reportType) {
    var base = {
        placeholder: "No data found",
        autoResize: true,
        layout: "fitColumns",
        renderVertical: "virtual",
    };
    if (reportType === "partcount") {
        base.layout = "fitColumns";
        base.renderVertical = "virtual";
        base.rowClass = function (data) {
            return data && data._mlast ? "pc-machine-last" : "";
        };
    } else {
        base.pagination = "local";
        base.paginationSize = OEE_ROWS_PER_PAGE;
        base.paginationSizeSelector = false;
        base.renderVertical = "basic";
    }
    return base;
}

function renderRows(data) {
    try {
        if (!oeeTable || !tableBuilt) return;
        var table = oeeTable;
        var toSet =
            currentReportType === "partcount"
                ? partCountRowsForTable(data || [])
                : data || [];
        table
            .setData(toSet)
            .then(function () {
                if (oeeTable === table) applyTableSearch(table);
            })
            .catch(function (err) {
                console.error("Report table update failed:", err);
            });
    } catch (err) {
        console.error("Report table update failed:", err);
    }
}

function applyTableSearch(table) {
    if (!table) return;
    var input = document.getElementById("oeeTableSearch");
    var query = input ? input.value.trim().toLowerCase() : "";
    if (!query) {
        table.clearFilter();
        return;
    }

    table.setFilter(function (row) {
        return Object.keys(row || {}).some(function (field) {
            if (field.charAt(0) === "_") return false;
            var value = row[field];
            if (value === null || value === undefined) return false;
            var text =
                typeof value === "object"
                    ? JSON.stringify(value) || ""
                    : String(value);
            return text.toLowerCase().includes(query);
        });
    });
}

function renderRowsSafe(data) {
    pendingRows = data || [];
    if (!tableBuilt) return;
    renderRows(pendingRows);
}

function applyColumns() {
    if (!oeeTable || !tableBuilt) {
        if (!oeeTable) initTabulatorTable(currentReportType);
        return;
    }
    var cols = REPORT_COLUMNS[currentReportType] || REPORT_COLUMNS.shift;
    oeeTable.setColumns(cols);
}

function initTabulatorTable(reportType) {
    reportType = reportType || currentReportType;
    if (oeeTable) {
        try {
            oeeTable.destroy();
        } catch (e) {}
        oeeTable = null;
        tableBuilt = false;
    }
    var cols = REPORT_COLUMNS[reportType] || REPORT_COLUMNS.shift;
    var opts = getTabulatorOptions(reportType);
    var root = document.getElementById("OeeShiftTable");
    if (root) root.classList.toggle("pc-partcount", reportType === "partcount");
    var table = new Tabulator(
        "#OeeShiftTable",
        Object.assign(opts, { columns: cols }),
    );
    oeeTable = table;
    tableBuilt = false;
    table.on("tableBuilt", function () {
        if (oeeTable !== table) return;
        tableBuilt = true;
        renderRows(pendingRows);
    });
}

function destroyTabulatorTable() {
    if (oeeTable) {
        try {
            oeeTable.destroy();
        } catch (e) {}
        oeeTable = null;
        tableBuilt = false;
    }
    var root = document.getElementById("OeeShiftTable");
    if (root) root.classList.remove("pc-partcount");
}

function destroyPartCountGroupedTable() {
    var el = document.getElementById("partcount-grouped-wrap");
    if (el) el.remove();
}

// Partcount report now renders via Tabulator (see REPORT_COLUMNS.partcount).

// ── Dropdown helpers ──────────────────────────────────────────────────────────
function updateShiftDropdown(shifts, selectedShift) {
    const select = document.getElementById("shift-select");
    if (!select) return;
    if (!shifts || !shifts.length) return;
    const keep =
        selectedShift === undefined || selectedShift === null
            ? select.value || ""
            : String(selectedShift);
    const options = [{ text: "All Shifts", value: "" }];
    shifts.forEach(function (item) {
        const val =
            typeof item === "object"
                ? String(item.id || item.value || "")
                : String(item);
        const label =
            typeof item === "object"
                ? item.label || item.id || String(item)
                : String(item);
        options.push({ text: label, value: val });
    });

    const selectedValue = options.some(function (option) {
        return option.value === keep;
    })
        ? keep
        : "";
    lastHandledShiftValue = selectedValue;
    const sameOptions =
        select.options.length === options.length &&
        options.every(function (option, index) {
            return (
                select.options[index].value === option.value &&
                select.options[index].text === option.text
            );
        });
    if (sameOptions && select.value === selectedValue) return;

    updatingShiftDropdown = true;
    try {
        if (shiftSlimSelect) {
            if (!sameOptions) shiftSlimSelect.setData(options);
            if (select.value !== selectedValue) {
                shiftSlimSelect.setSelected(selectedValue, false);
            }
            return;
        }

        if (!sameOptions) {
            select.replaceChildren();
            options.forEach(function (option) {
                select.add(new Option(option.text, option.value));
            });
        }
        select.value = selectedValue;
    } finally {
        updatingShiftDropdown = false;
    }
}

function updatePartNumberDropdown(partNumbers, selectedPartNumber) {
    const select = document.getElementById("part-no-select");
    if (!select) return;

    const current =
        selectedPartNumber == null
            ? select.value || "All Parts"
            : String(selectedPartNumber);
    const options = [{ text: "All Parts", value: "All Parts" }];
    (partNumbers || []).forEach(function (partNumber) {
        const value = String(partNumber || "").trim();
        if (
            value &&
            value.toLowerCase() !== "all parts" &&
            !options.some(function (option) {
                return option.value === value;
            })
        ) {
            options.push({ text: value, value: value });
        }
    });

    const selectedValue = options.some(function (option) {
        return option.value === current;
    })
        ? current
        : "All Parts";
    options.forEach(function (option) {
        option.selected = option.value === selectedValue;
    });

    updatingPartNumberDropdown = true;
    try {
        if (partNumberSlimSelect) {
            partNumberSlimSelect.setData(options);
            return;
        }

        select.replaceChildren();
        options.forEach(function (option) {
            select.add(
                new Option(option.text, option.value, false, option.selected),
            );
        });
    } finally {
        updatingPartNumberDropdown = false;
    }
}

function updateMachineDropdown(machines, selectedMachines) {
    const select = document.getElementById("machine-select");
    if (!select) return;
    const selected = new Set(
        (Array.isArray(selectedMachines)
            ? selectedMachines
            : selectedMachines
              ? [selectedMachines]
              : []
        ).map(String),
    );
    currentAvailableMachines = Array.from(
        new Set(
            (machines || [])
                .map(function (machine) {
                    return typeof machine === "object"
                        ? String(machine.value || machine.id || "")
                        : String(machine || "");
                })
                .filter(Boolean),
        ),
    );
    const options = currentAvailableMachines.map(function (value) {
        return { text: value, value, selected: selected.has(value) };
    });
    const emptyState = document.getElementById("machine-empty-state");
    if (emptyState) emptyState.hidden = options.length > 0;
    if (machineSlimSelect) {
        if (options.length) {
            if (typeof machineSlimSelect.enable === "function")
                machineSlimSelect.enable();
        } else if (typeof machineSlimSelect.disable === "function") {
            machineSlimSelect.disable();
        }
    } else {
        select.disabled = options.length === 0;
    }
    updatingMachineDropdown = true;
    try {
        if (machineSlimSelect) machineSlimSelect.setData(options);
        else {
            select.replaceChildren();
            options.forEach(function (option) {
                select.add(
                    new Option(
                        option.text,
                        option.value,
                        false,
                        option.selected,
                    ),
                );
            });
        }
    } finally {
        updatingMachineDropdown = false;
    }
}

function getMachineNamesFromRows(rows) {
    return Array.from(
        new Set(
            (rows || [])
                .map(function (row) {
                    return String(row.machine || "").trim();
                })
                .filter(Boolean),
        ),
    ).sort(function (a, b) {
        return a.localeCompare(b, undefined, { sensitivity: "base" });
    });
}

// ── AJAX fetch ────────────────────────────────────────────────────────────────
const OEE_DAILY_URL =
    document.getElementById("oeeshift-meta")?.dataset?.urlOeedaily || "";

function fetchReportData() {
    const isDaily = currentReportType === "oeedaily";
    let url;
    let data;
    if (isDaily) {
        url = OEE_DAILY_URL;
        data = {
            start_date: $("#start-date").val(),
            end_date: $("#end-date").val(),
            machine: $("#machine-select").val() || [],
        };
    } else {
        $("#report-type").val(currentReportType);
        url = OEE_SHIFT_URL;
        data = $("#filterForm").serializeArray();
    }

    const requestKey = `${url}:${JSON.stringify(data)}`;
    if (activeReportRequest && activeReportRequestKey === requestKey) return;

    const requestId = ++reportRequestId;
    if (activeReportRequest) activeReportRequest.abort();
    activeReportRequestKey = requestKey;
    showLoading(true);

    if (isDaily) {
        activeReportRequest = $.ajax({
            url: url,
            type: "POST",
            data: data,
            dataType: "json",
            traditional: true,
            headers: {
                "X-CSRFToken": getCSRFToken(),
                "X-Requested-With": "XMLHttpRequest",
            },
            success: function (resp) {
                if (requestId !== reportRequestId) return;
                if (resp.error) {
                    alert(resp.error);
                    return;
                }
                currentData = resp.oee_results || [];
                currentTotalActual = Number(resp.total_actual) || 0;
                currentSelectedMachines = resp.selected_machines || [];
                updateMachineDropdown(allMachines, currentSelectedMachines);
                updateMachineSubtitle();
                applyColumns();
                renderRowsSafe(currentData);
            },
            complete: function () {
                if (requestId === reportRequestId) {
                    activeReportRequest = null;
                    activeReportRequestKey = null;
                    showLoading(false);
                }
            },
            error: function (xhr) {
                if (requestId !== reportRequestId || xhr.statusText === "abort")
                    return;
                const msg =
                    xhr.responseJSON?.error || "Error loading OEE Daily report";
                alert(msg);
            },
        });
        return;
    }

    activeReportRequest = $.ajax({
        url: url,
        type: "POST",
        data: data,
        dataType: "json",
        headers: {
            "X-CSRFToken": getCSRFToken(),
            "X-Requested-With": "XMLHttpRequest",
        },
        success: function (resp) {
            if (requestId !== reportRequestId) return;
            if (resp.error) {
                alert(resp.error);
                return;
            }
            currentData = resp.oee_results || [];
            currentTotalActual = Number(resp.total_actual) || 0;
            if (resp.all_lines) allLines = resp.all_lines;
            if (resp.all_machines) allMachines = resp.all_machines;
            if (Array.isArray(resp.available_part_numbers)) {
                allPartNumbers = resp.available_part_numbers;
                updatePartNumberDropdown(
                    allPartNumbers,
                    resp.selected_part_number,
                );
            }
            currentSelectedMachines =
                resp.selected_machines ||
                (resp.selected_machine ? [resp.selected_machine] : []);
            if (
                resp.report_type === "partcount" &&
                resp.selected_part_number &&
                resp.selected_part_number !== "All Parts" &&
                currentSelectedMachines.length === 0
            ) {
                updateMachineDropdown(getMachineNamesFromRows(currentData), []);
            } else if (Array.isArray(resp.available_machines)) {
                updateMachineDropdown(
                    resp.available_machines,
                    currentSelectedMachines,
                );
            } else if (resp.report_type !== "partcount") {
                updateMachineDropdown(allMachines, currentSelectedMachines);
            }
            if (resp.all_shifts)
                updateShiftDropdown(resp.all_shifts, resp.selected_shift);
            if (resp.start_date) {
                setReportDate(startDatePicker, "#start-date", resp.start_date);
            }
            if (resp.end_date) {
                setReportDate(endDatePicker, "#end-date", resp.end_date);
            }
            setReportTitle(resp.report_type || currentReportType);
            currentReportType = resp.report_type || currentReportType;
            applyColumns();
            updateMachineSubtitle();
            renderRowsSafe(currentData);
        },
        complete: function () {
            if (requestId === reportRequestId) {
                activeReportRequest = null;
                activeReportRequestKey = null;
                showLoading(false);
            }
        },
        error: function (xhr) {
            if (requestId !== reportRequestId || xhr.statusText === "abort")
                return;
            const msg = xhr.responseJSON?.error || "Error loading report";
            alert(msg);
        },
    });
}

function cancelActiveReportRequest() {
    if (!activeReportRequest) return;
    reportRequestId += 1;
    activeReportRequest.abort();
    activeReportRequest = null;
    activeReportRequestKey = null;
    showLoading(false);
}

function clearReportData() {
    currentData = [];
    currentTotalActual = 0;
    renderRowsSafe([]);
}

function onReportTypeChange() {
    const type = $("#report-type").val() || "shift";
    cancelActiveReportRequest();
    clearReportData();
    setActiveReportTab(type);
    currentReportType = type;
    setReportTitle(type);
    updateMachineSubtitle();
    const hideFilters = type === "oeedaily";
    $("#shift-select").closest(".col-md-2").toggle(!hideFilters);

    destroyTabulatorTable();
    destroyPartCountGroupedTable();
    initTabulatorTable(type);
    fetchReportData();
}

function setActiveReportTab(type) {
    $(".report-tab").each(function () {
        const active = $(this).data("report-type") === type;
        $(this)
            .toggleClass("active", active)
            .attr("aria-selected", active)
            .attr("tabindex", active ? "0" : "-1");
    });
}

// ── Init ──────────────────────────────────────────────────────────────────────
$(document).ready(function () {
    if (typeof flatpickr === "function") {
        const datePickerOptions = {
            allowInput: false,
            dateFormat: "Y-m-d",
            altInput: true,
            altFormat: "d-m-Y",
            altInputClass: "form-control",
            disableMobile: true,
        };
        startDatePicker = flatpickr(
            document.getElementById("start-date"),
            Object.assign({}, datePickerOptions),
        );
        endDatePicker = flatpickr(
            document.getElementById("end-date"),
            Object.assign({}, datePickerOptions),
        );
    }

    const machineFilterContainer = document.getElementById(
        "machine-filter-container",
    );
    if (machineFilterContainer && typeof SlimSelect !== "undefined") {
        machineSlimSelect = new SlimSelect({
            select: "#machine-select",
            settings: {
                placeholderText: "All Machines",
                searchPlaceholder: "Find machine...",
                closeOnSelect: false,
                maxValuesShown: 2,
                openPosition: "down",
                contentLocation: machineFilterContainer,
            },
        });
        const machineMenu = machineSlimSelect.render.content.main;
        if (machineMenu.parentElement !== machineFilterContainer) {
            machineFilterContainer.appendChild(machineMenu);
        }
    }
    const partNumberSelect = document.getElementById("part-no-select");
    if (partNumberSelect) {
        allPartNumbers = Array.from(partNumberSelect.options)
            .map(function (option) {
                return option.value;
            })
            .filter(function (value) {
                return value && value !== "All Parts";
            });
    }
    const machineSelect = document.getElementById("machine-select");
    if (machineSelect) {
        currentAvailableMachines = Array.from(machineSelect.options)
            .map(function (option) {
                return option.value;
            })
            .filter(Boolean);
    }
    if (typeof SlimSelect !== "undefined") {
        const shiftSelect = document.getElementById("shift-select");
        if (shiftSelect) {
            shiftSlimSelect = new SlimSelect({
                select: shiftSelect,
                settings: {
                    showSearch: true,
                    placeholderText: "All Shifts",
                },
            });
        }
        if (partNumberSelect) {
            partNumberSlimSelect = new SlimSelect({
                select: partNumberSelect,
                settings: {
                    showSearch: true,
                    placeholderText: "All Parts",
                },
            });
        }
    }
    currentSelectedMachines = $("#machine-select").val() || [];
    if (!allMachines.length) {
        allMachines = currentAvailableMachines.slice();
    }
    const shiftSelect = document.getElementById("shift-select");
    if (shiftSelect && !allShifts.length) {
        allShifts = Array.from(shiftSelect.options)
            .filter(function (option) {
                return option.value;
            })
            .map(function (option) {
                return { id: option.value, label: option.textContent.trim() };
            });
    }
    setDefaultDates();
    setActiveReportTab(currentReportType);
    setReportTitle(currentReportType);
    updateMachineSubtitle();

    initTabulatorTable(currentReportType);

    $("#filterBtn").click(function () {
        fetchReportData();
    });
    $("#filterBtn").trigger("click");

    $("#clearBtn").click(function () {
        cancelActiveReportRequest();
        $("#filterForm")[0].reset();
        $("#report-type").val(currentReportType);
        currentSelectedMachines = [];
        updateMachineDropdown(allMachines, []);
        updatePartNumberDropdown(allPartNumbers, "All Parts");
        updateShiftDropdown(allShifts, "");
        updateMachineSubtitle();
        setDefaultDates();
        clearReportData();
    });

    $(".report-tab").on("click", function () {
        const type = $(this).data("report-type");
        $("#report-type").val(type);
        setActiveReportTab(type);
        onReportTypeChange();
    });

    $("#machine-select").on("change", function () {
        if (updatingMachineDropdown) {
            return;
        }
        currentSelectedMachines = $(this).val() || [];
        updateMachineSubtitle();
    });

    $("#part-no-select").on("change", function () {
        if (currentReportType !== "partcount" || updatingPartNumberDropdown) {
            return;
        }
        currentSelectedMachines = [];
        updateMachineDropdown(allMachines, []);
    });

    $("#oeeTableSearch").on("input", function () {
        applyTableSearch(oeeTable);
    });

    $("#generateExcel").click(function (e) {
        e.preventDefault();
        if (!currentData || !currentData.length) {
            alert("No data to export.");
            return;
        }
        try {
            exportExcel(currentData, currentReportType);
        } catch (err) {
            console.error("Excel export failed:", err);
            alert("Could not export Excel.");
        }
    });

    $("#generatePdf").click(function (e) {
        e.preventDefault();
        if (!currentData || !currentData.length) {
            alert("No data to export.");
            return;
        }
        ensureLogosLoaded()
            .then(function () {
                try {
                    generatePdf(
                        currentData,
                        currentReportType,
                        currentTotalActual,
                    );
                } catch (err) {
                    console.error("PDF export failed:", err);
                    alert("Could not generate PDF.");
                }
            })
            .catch(function () {
                alert("Could not load logos for PDF");
            });
    });
});

function setDefaultDates() {
    const start = _meta.defaultStart || "";
    const end = _meta.defaultEnd || "";
    if (start) setReportDate(startDatePicker, "#start-date", start);
    if (end) setReportDate(endDatePicker, "#end-date", end);
}

function setReportDate(datePicker, selector, value) {
    if (datePicker) {
        datePicker.setDate(value, false, "Y-m-d");
    } else {
        $(selector).val(value);
    }
}

function showTruncationWarning(truncated, maxRows) {
    const existing = document.getElementById("oee-shift-truncation-warning");
    if (!truncated) {
        if (existing) existing.remove();
        return;
    }
    if (existing) return;
    const alert = document.createElement("div");
    alert.id = "oee-shift-truncation-warning";
    alert.className = "alert alert-warning py-2 mb-2";
    alert.textContent = `Showing first ${maxRows} rows. Narrow the date range to see more.`;
    const loading = document.getElementById("loading");
    loading.parentNode.insertBefore(alert, loading);
}

// ── Group builders (shift/machine — for Excel/PDF) ────────────────────────────
function groupBy(arr, keyFn) {
    const map = {};
    arr.forEach(function (item) {
        const key = keyFn(item);
        if (!map[key]) map[key] = [];
        map[key].push(item);
    });
    return map;
}

function sumValues(arr, key) {
    return arr.reduce((acc, item) => acc + (Number(item[key]) || 0), 0);
}
function sumDailyTargets(rows) {
    const targets = new Map();
    rows.forEach(function (row) {
        const key = JSON.stringify([
            row.date || row.created_at || "",
            row.machine || "",
        ]);
        if (!targets.has(key)) targets.set(key, Number(row.target) || 0);
    });
    return Array.from(targets.values()).reduce(
        (sum, target) => sum + target,
        0,
    );
}
function avgValues(arr, key) {
    if (!arr.length) return 0;
    return sumValues(arr, key) / arr.length;
}

function buildShiftWiseGroups(rows) {
    const groups = [];
    const dateMap = {};
    rows.forEach(function (r) {
        const dk = r.date || r.created_at;
        if (!dateMap[dk]) dateMap[dk] = {};
        const lk = r.line || "";
        if (!dateMap[dk][lk]) dateMap[dk][lk] = {};
        const sk = r.shift || "";
        if (!dateMap[dk][lk][sk]) dateMap[dk][lk][sk] = [];
        dateMap[dk][lk][sk].push(r);
    });
    Object.keys(dateMap)
        .sort()
        .reverse()
        .forEach(function (date) {
            Object.keys(dateMap[date])
                .sort()
                .forEach(function (line) {
                    const day = getDayName(date);
                    groups.push({ type: "date_line", date, day, line });
                    Object.keys(dateMap[date][line])
                        .sort()
                        .forEach(function (shift) {
                            groups.push({ type: "shift", shift });
                            dateMap[date][line][shift].forEach(function (r) {
                                groups.push({ type: "row", data: r });
                            });
                            const shiftRows = dateMap[date][line][shift];
                            groups.push({
                                type: "shift_total",
                                shift,
                                target: sumValues(shiftRows, "target"),
                                actual: sumValues(shiftRows, "actual"),
                                variance: sumValues(shiftRows, "variance"),
                            });
                        });
                    const dayRows = Object.values(dateMap[date][line]).flat();
                    const dailyTarget = sumDailyTargets(dayRows);
                    const dailyActual = sumValues(dayRows, "actual");
                    groups.push({
                        type: "daily_total",
                        target: dailyTarget,
                        actual: dailyActual,
                        variance: dailyTarget - dailyActual,
                    });
                });
        });
    return groups;
}

function buildMachineWiseGroups(rows) {
    const groups = [];
    const lineMap = {};
    rows.forEach(function (r) {
        const lk = r.line || "";
        if (!lineMap[lk]) lineMap[lk] = {};
        const mk = r.machine || "";
        if (!lineMap[lk][mk]) lineMap[lk][mk] = [];
        lineMap[lk][mk].push(r);
    });
    Object.keys(lineMap)
        .sort()
        .forEach(function (line) {
            groups.push({ type: "line", line });
            Object.keys(lineMap[line])
                .sort()
                .forEach(function (machine) {
                    groups.push({ type: "machine", machine });
                    const machineRows = lineMap[line][machine];
                    machineRows.forEach(function (r) {
                        groups.push({ type: "row", data: r });
                    });
                    const target = sumDailyTargets(machineRows);
                    const actual = sumValues(machineRows, "actual");
                    groups.push({
                        type: "machine_summary",
                        target,
                        actual,
                        variance: target - actual,
                        oee: avgValues(machineRows, "oee"),
                        availability: avgValues(machineRows, "availability"),
                        performance: avgValues(machineRows, "performance"),
                        quality: avgValues(machineRows, "quality"),
                    });
                });
        });
    return groups;
}

/**
 * Build partcount groups for Excel/PDF.
 * Returns flat list of {type, ...} entries.
 * For data rows: day-wise QTY and target shown only on middle shift of each machine-date block.
 */
function buildPartCountGroups(rows) {
    const groups = [];
    // Structure: dateMap[date][line][machine] = [shiftRows...]
    const dateMap = {};
    const dateOrder = [];
    rows.forEach(function (r) {
        const dk = r.date || "";
        const lk = r.line || "";
        const mk = r.machine || "";
        if (!dateMap[dk]) {
            dateMap[dk] = {};
            dateOrder.push(dk);
        }
        if (!dateMap[dk][lk]) dateMap[dk][lk] = {};
        if (!dateMap[dk][lk][mk]) dateMap[dk][lk][mk] = [];
        dateMap[dk][lk][mk].push(r);
    });
    dateOrder.sort().reverse();

    dateOrder.forEach(function (date) {
        const day = getDayName(date);
        const lineKeys = Object.keys(dateMap[date]).sort();
        lineKeys.forEach(function (lk) {
            groups.push({ type: "date_line", date, day, line: lk });
            const machineKeys = Object.keys(dateMap[date][lk]).sort();
            machineKeys.forEach(function (mk) {
                groups.push({ type: "machine_header", machine: mk });
                const shiftRows = dateMap[date][lk][mk];
                const shiftCount = shiftRows.length;
                const midIdx = Math.floor(shiftCount / 2);
                const dayWiseQty = shiftRows.reduce(function (s, r) {
                    return s + (Number(r.actual) || Number(r.total) || 0);
                }, 0);
                const targetDisplay = shiftRows[0]
                    ? Number(shiftRows[0].target) || 0
                    : 0;

                shiftRows.forEach(function (r, idx) {
                    groups.push({
                        type: "row",
                        data: r,
                        isFirstShift: idx === 0,
                        showDayWise: idx === midIdx,
                        dayWiseQty,
                        targetDisplay,
                        machine: mk,
                        line: lk,
                        date,
                        day,
                        downtimeEntries: r.downtime_entries || [],
                    });
                });
                // Machine total
                const totalQty = shiftRows.reduce(function (s, r) {
                    return s + (Number(r.actual) || Number(r.total) || 0);
                }, 0);
                const totalDt = shiftRows.reduce(function (s, r) {
                    return s + (Number(r.downtime) || 0);
                }, 0);
                groups.push({
                    type: "machine_total",
                    machine: mk,
                    totalQty,
                    dayWiseQty: totalQty,
                    targetDisplay,
                    variance: targetDisplay - totalQty,
                    totalDt,
                });
            });
        });
    });
    return groups;
}

// ── Excel export ──────────────────────────────────────────────────────────────
function exportExcel(rows, reportType) {
    const XLSX = window.XLSX || window.xlsx;
    if (!XLSX) {
        alert("Excel library not loaded.");
        return;
    }

    // oeedaily — simple flat export
    if (reportType === "oeedaily") {
        const wb = XLSX.utils.book_new();
        const headers = [
            "Date",
            "Machine",
            "Overall OEE",
            "Availability (%)",
            "Performance (%)",
            "Quality (%)",
            "Planned",
            "Actual Count",
            "Downtime (min)",
        ];
        const wsData = [
            headers,
            ...rows.map(function (r) {
                return [
                    r.date ? String(r.date).substring(0, 10) : "",
                    r.machine,
                    r.overall_oee,
                    r.availability,
                    r.performance,
                    r.quality,
                    r.planned,
                    r.actual,
                    r.downtime,
                ];
            }),
        ];
        const ws = XLSX.utils.aoa_to_sheet(wsData);
        ws["!cols"] = headers.map(() => ({ wch: 18 }));
        XLSX.utils.book_append_sheet(wb, ws, "OEE Daily");
        XLSX.writeFile(
            wb,
            `OEE_Daily_Report_${new Date().toISOString().slice(0, 10)}.xlsx`,
        );
        return;
    }

    const wb = XLSX.utils.book_new();
    const wsData = [];
    let headers = [];

    if (reportType === "shift") {
        headers = [
            "Date",
            "Day",
            "Line",
            "Shift",
            "Machine",
            "OEE (%)",
            "Availability (%)",
            "Performance (%)",
            "Quality (%)",
            "Target",
            "Actual",
            "Variance",
            "Downtime (min)",
            "Remarks",
            "Run Time (min)",
            "Idle Time (min)",
        ];
        wsData.push(headers);
        buildShiftWiseGroups(rows).forEach(function (g) {
            if (g.type === "date_line") {
                wsData.push([
                    `${formatDateDisplay(g.date)} ${g.day} — LINE: ${g.line}`,
                    ...Array(headers.length - 1).fill(""),
                ]);
            } else if (g.type === "shift") {
                wsData.push([
                    `SHIFT: ${g.shift}`,
                    ...Array(headers.length - 1).fill(""),
                ]);
            } else if (g.type === "shift_total") {
                wsData.push([
                    "",
                    "",
                    "",
                    "SHIFT TOTAL",
                    "",
                    "",
                    "",
                    "",
                    "",
                    g.target,
                    g.actual,
                    g.variance,
                    "",
                    "",
                    "",
                    "",
                ]);
            } else if (g.type === "daily_total") {
                wsData.push([
                    "",
                    "",
                    "",
                    "DAILY TOTAL",
                    "",
                    "",
                    "",
                    "",
                    "",
                    g.target,
                    g.actual,
                    g.variance,
                    "",
                    "",
                    "",
                    "",
                ]);
            } else if (g.type === "row") {
                const r = g.data;
                wsData.push([
                    formatDateDisplay(r.date),
                    r.day,
                    r.line,
                    r.shift,
                    r.machine,
                    r.oee,
                    r.availability,
                    r.performance,
                    r.quality,
                    r.target,
                    r.actual,
                    r.variance,
                    r.downtime,
                    r.remarks,
                    r.run_time,
                    r.idle_time,
                ]);
            }
        });
        // write shift excel
        const wsShift = XLSX.utils.aoa_to_sheet(wsData);
        wsShift["!cols"] = headers.map(() => ({ wch: 18 }));
        XLSX.utils.book_append_sheet(wb, wsShift, "Report");
        XLSX.writeFile(
            wb,
            `OEE_Report_shift_${new Date().toISOString().slice(0, 10)}.xlsx`,
        );
        return;
    } else if (reportType === "machine") {
        headers = [
            "Line",
            "Machine",
            "Date",
            "Day",
            "Shift",
            "Target",
            "Actual",
            "Variance",
            "OEE (%)",
            "Availability (%)",
            "Performance (%)",
            "Quality (%)",
            "Downtime (min)",
            "Remarks",
            "Run Time (min)",
            "Idle Time (min)",
        ];
        wsData.push(headers);
        buildMachineWiseGroups(rows).forEach(function (g) {
            if (g.type === "line") {
                wsData.push([
                    `LINE: ${g.line}`,
                    ...Array(headers.length - 1).fill(""),
                ]);
            } else if (g.type === "machine") {
                wsData.push([
                    `MACHINE: ${g.machine}`,
                    ...Array(headers.length - 1).fill(""),
                ]);
            } else if (g.type === "machine_summary") {
                wsData.push([
                    "",
                    "MACHINE SUMMARY",
                    "",
                    "",
                    "",
                    g.target,
                    g.actual,
                    g.variance,
                    g.oee,
                    g.availability,
                    g.performance,
                    g.quality,
                    "",
                    "",
                    "",
                    "",
                ]);
            } else if (g.type === "row") {
                const r = g.data;
                wsData.push([
                    r.line,
                    r.machine,
                    formatDateDisplay(r.date),
                    r.day,
                    r.shift,
                    r.target,
                    r.actual,
                    r.variance,
                    r.oee,
                    r.availability,
                    r.performance,
                    r.quality,
                    r.downtime,
                    r.remarks,
                    r.run_time,
                    r.idle_time,
                ]);
            }
        });
        // write shift/machine excel
        const wsShiftMachine = XLSX.utils.aoa_to_sheet(wsData);
        wsShiftMachine["!cols"] = headers.map(() => ({ wch: 18 }));
        XLSX.utils.book_append_sheet(wb, wsShiftMachine, "Report");
        XLSX.writeFile(
            wb,
            `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.xlsx`,
        );
        return;
    } else {
        // partcount — grouped format matching reference image
        headers = [
            "Date",
            "Day",
            "Line",
            "Machine",
            "Part No",
            "Shift",
            "Shift-wise QTY",
            "Day-wise QTY",
            "Planned QTY",
            "Variance",
            "Downtime Min/Hrs",
            "Downtime Reason",
        ];
        wsData.push(headers);
        // Track merge ranges: {col, startRow, endRow}
        const merges = [];
        // Map: "date|line|machine" → {startRow, count}
        const machineBlocks = {};
        const dateBlocks = {};
        const lineBlocks = {};

        buildPartCountGroups(rows).forEach(function (g) {
            if (g.type === "date_line") {
                wsData.push([
                    `${formatDateDisplay(g.date)}  ${g.day}   |   LINE: ${g.line}`,
                    ...Array(headers.length - 1).fill(""),
                ]);
            } else if (g.type === "machine_header") {
                wsData.push([
                    "",
                    "",
                    "",
                    `MACHINE: ${g.machine}`,
                    ...Array(headers.length - 4).fill(""),
                ]);
            } else if (g.type === "row") {
                const r = g.data;
                const rowIdx = wsData.length; // 0-based; header is row 0
                const blockKey = `${g.date}|${g.line}|${g.machine}`;
                const dateLineKey = `${g.date}|${g.line}`;

                if (g.isFirstShift) {
                    machineBlocks[blockKey] = { startRow: rowIdx, count: 1 };
                    // Date/Day span across all shifts of same date (across all lines/machines)
                    if (!dateBlocks[g.date])
                        dateBlocks[g.date] = { startRow: rowIdx, count: 1 };
                    else dateBlocks[g.date].count++;
                    if (!lineBlocks[dateLineKey])
                        lineBlocks[dateLineKey] = {
                            startRow: rowIdx,
                            count: 1,
                        };
                    else lineBlocks[dateLineKey].count++;
                } else {
                    if (machineBlocks[blockKey])
                        machineBlocks[blockKey].count++;
                    if (dateBlocks[g.date]) dateBlocks[g.date].count++;
                    if (lineBlocks[dateLineKey])
                        lineBlocks[dateLineKey].count++;
                }

                const dtVal = Number(r.downtime) || 0;
                const dtDisplay =
                    dtVal < 60
                        ? dtVal + " mins"
                        : (dtVal / 60).toFixed(2) + " hrs";
                const reasonDisplay =
                    g.downtimeEntries && g.downtimeEntries.length
                        ? g.downtimeEntries
                              .map((e) => `${e.short_text}: ${e.minutes} mins`)
                              .join(", ")
                        : "";
                wsData.push([
                    g.isFirstShift ? formatDateDisplay(g.date) : "",
                    g.isFirstShift ? g.day : "",
                    g.isFirstShift ? g.line : "",
                    g.isFirstShift ? g.machine : "",
                    r.part_no || "",
                    r.shift || "",
                    r.actual || r.total || 0,
                    g.showDayWise ? g.dayWiseQty || "" : "",
                    g.showDayWise ? g.targetDisplay || "" : "",
                    g.showDayWise ? g.targetDisplay - g.dayWiseQty || 0 : "",
                    dtDisplay,
                    reasonDisplay,
                ]);
            } else if (g.type === "machine_total") {
                wsData.push([
                    "",
                    "",
                    "",
                    "MACHINE TOTAL",
                    "",
                    "",
                    g.totalQty,
                    g.dayWiseQty,
                    g.targetDisplay || "",
                    g.variance ?? "",
                    g.totalDt || "",
                    "",
                ]);
            }
        });

        const ws = XLSX.utils.aoa_to_sheet(wsData);
        // Build merge list for Date (col 0), Day (col 1), Line (col 2), Machine (col 3)
        const xlsMerges = [];
        Object.values(machineBlocks).forEach(function (b) {
            if (b.count > 1) {
                // Machine col = 3
                xlsMerges.push({
                    s: { r: b.startRow, c: 3 },
                    e: { r: b.startRow + b.count - 1, c: 3 },
                });
            }
        });
        Object.values(lineBlocks).forEach(function (b) {
            if (b.count > 1) {
                xlsMerges.push({
                    s: { r: b.startRow, c: 2 },
                    e: { r: b.startRow + b.count - 1, c: 2 },
                });
            }
        });
        Object.values(dateBlocks).forEach(function (b) {
            if (b.count > 1) {
                xlsMerges.push({
                    s: { r: b.startRow, c: 0 },
                    e: { r: b.startRow + b.count - 1, c: 0 },
                });
                xlsMerges.push({
                    s: { r: b.startRow, c: 1 },
                    e: { r: b.startRow + b.count - 1, c: 1 },
                });
            }
        });
        if (xlsMerges.length) ws["!merges"] = xlsMerges;
        if (reportType === "partcount" || reportType === "oeedaily") {
            ws["!cols"] = [
                { wch: 12 },
                { wch: 10 },
                { wch: 12 },
                { wch: 18 },
                { wch: 8 },
                { wch: 14 },
                { wch: 14 },
                { wch: 12 },
                { wch: 12 },
                { wch: 14 },
                { wch: 30 },
            ];
        } else {
            ws["!cols"] = headers.map(() => ({ wch: 18 }));
        }
        XLSX.utils.book_append_sheet(wb, ws, "Report");
        XLSX.writeFile(
            wb,
            `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.xlsx`,
        );
        return;
    }
}

// ── PDF export ────────────────────────────────────────────────────────────────
function generatePdf(rows, reportType, totalActual) {
    const { jsPDF } = window.jspdf;
    if (!jsPDF) {
        alert("PDF library not loaded.");
        return;
    }

    const selectedMachineNames = Array.from(
        document.querySelectorAll("#machine-select option:checked"),
        (option) => option.textContent,
    );
    const selectedMachineCount = selectedMachineNames.length;
    const includeCombinedDayQty =
        reportType === "partcount" && selectedMachineCount > 1;
    const doc = new jsPDF({
        orientation: "landscape",
        unit: "pt",
        format: reportType === "partcount" ? [842, 1190] : [780, 842],
    });
    const pageWidth = doc.internal.pageSize.getWidth();
    const margin = 28;
    const start = document.getElementById("start-date")?.value || "";
    const end = document.getElementById("end-date")?.value || "";
    const titles = {
        shift: "SHIFT-WISE OEE REPORT",
        machine: "MACHINE-WISE OEE REPORT",
        partcount: "PRODUCTION PART QTY REPORT",
        oeedaily: "OEE DAILY REPORT",
    };
    const reportName = titles[reportType] || "OEE REPORT";
    const line = document.getElementById("line-select")?.value || "";
    const machine =
        selectedMachineCount > 1
            ? `${selectedMachineCount} machines selected`
            : selectedMachineNames[0] || "All machines";
    const shift =
        document.getElementById("shift-select")?.value || "All shifts";
    const selectedProject = _meta.selectedProject || "";

    if (typeof doc.autoTable !== "function") {
        alert("PDF table library not loaded.");
        return;
    }

    let headers, tableRows, sectionRows, totalRows;
    sectionRows = new Set();
    totalRows = new Set();
    let groupInfo = []; // populated for partcount only

    const addSection = (text, kind) => {
        sectionRows.add(tableRows.length);
        const row = Array(headers.length).fill("");
        row[0] = text;
        row._kind = kind;
        tableRows.push(row);
    };
    const addTotal = (label, values) => {
        totalRows.add(tableRows.length);
        const row = values.slice();
        row[0] = label;
        row._kind = "total";
        tableRows.push(row);
    };

    if (reportType === "shift") {
        headers = [
            "Date",
            "Day",
            "Line",
            "Shift",
            "Machine",
            "OEE %",
            "Avail. %",
            "Perf. %",
            "Qual. %",
            "Target",
            "Actual",
            "Variance",
            "Down. min",
            "Remarks",
        ];
        tableRows = [];
        buildShiftWiseGroups(rows).forEach((g) => {
            if (g.type === "date_line")
                addSection(
                    `${formatDateDisplay(g.date)}  ${g.day}   |   LINE: ${g.line}`,
                    "date",
                );
            else if (g.type === "shift")
                addSection(`SHIFT: ${g.shift}`, "shift");
            else if (g.type === "row") {
                const r = g.data;
                tableRows.push([
                    formatDateDisplay(r.date),
                    r.day,
                    r.line,
                    r.shift,
                    r.machine,
                    r.oee,
                    r.availability,
                    r.performance,
                    r.quality,
                    r.target,
                    r.actual,
                    r.variance,
                    r.downtime,
                    r.remarks || "",
                ]);
            } else if (g.type === "shift_total") {
                addTotal(`SHIFT TOTAL (${g.shift})`, [
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    g.target,
                    g.actual,
                    g.variance,
                    "",
                    "",
                ]);
            } else if (g.type === "daily_total") {
                addTotal("DAILY TOTAL", [
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    g.target,
                    g.actual,
                    g.variance,
                    "",
                    "",
                ]);
            }
        });
    } else if (reportType === "machine") {
        headers = [
            "Line",
            "Machine",
            "Date",
            "Day",
            "Shift",
            "Target",
            "Actual",
            "Variance",
            "OEE %",
            "Avail. %",
            "Perf. %",
            "Qual. %",
            "Down. min",
            "Remarks",
        ];
        tableRows = [];
        buildMachineWiseGroups(rows).forEach((g) => {
            if (g.type === "line") addSection(`LINE: ${g.line}`, "line");
            else if (g.type === "machine")
                addSection(`MACHINE: ${g.machine}`, "machine");
            else if (g.type === "row") {
                const r = g.data;
                tableRows.push([
                    r.line,
                    r.machine,
                    formatDateDisplay(r.date),
                    r.day,
                    r.shift,
                    r.target,
                    r.actual,
                    r.variance,
                    r.oee,
                    r.availability,
                    r.performance,
                    r.quality,
                    r.downtime,
                    r.remarks || "",
                ]);
            } else if (g.type === "machine_summary") {
                addTotal("MACHINE SUMMARY", [
                    "",
                    "",
                    "",
                    "",
                    g.target,
                    g.actual,
                    g.variance,
                    g.oee.toFixed(2),
                    g.availability.toFixed(2),
                    g.performance.toFixed(2),
                    g.quality.toFixed(2),
                    "",
                    "",
                ]);
            }
        });
    } else if (reportType === "oeedaily") {
        headers = [
            "Date",
            "Machine",
            "Overall OEE (%)",
            "Availability (%)",
            "Performance (%)",
            "Quality (%)",
            "Planned",
            "Actual Count",
            "Downtime (min)",
        ];
        tableRows = rows.map((r) => [
            r.date ? String(r.date).substring(0, 10) : "",
            r.machine || "",
            r.overall_oee ?? 0,
            r.availability ?? 0,
            r.performance ?? 0,
            r.quality ?? 0,
            r.planned ?? 0,
            r.actual ?? 0,
            r.downtime ?? 0,
        ]);
    } else {
        // partcount — flat table with Line + Machine as columns
        headers = [
            "Date",
            "Day",
            "Line",
            "Machine",
            "Part No",
            "Shift",
            "Shift-wise\nQTY",
            "Day-wise\nQTY",
            "Planned QTY",
            "Variance",
            "Downtime\nMin/Hrs",
            "Downtime\nReason",
        ];
        if (includeCombinedDayQty) {
            headers.splice(7, 0, "Selected Machines\nDay-wise QTY");
        }
        tableRows = [];

        // Group shift rows by machine and date, then emit date-first rows for multi-select PDFs.
        const pcMachineMap = {}; // machine → date → [rows]
        const pcMachineOrder = []; // insertion order of machines
        const pcLineOf = {}; // machine → line

        rows.forEach(function (r) {
            const mk = r.machine || "Unknown";
            const dk = r.date || "";
            if (!pcMachineMap[mk]) {
                pcMachineMap[mk] = {};
                pcMachineOrder.push(mk);
            }
            if (!pcMachineMap[mk][dk]) pcMachineMap[mk][dk] = [];
            pcMachineMap[mk][dk].push(r);
            if (!pcLineOf[mk]) pcLineOf[mk] = r.line || "";
        });

        pcMachineOrder.sort();

        const appendMachineDateRows = function (mk, dk, combinedDayQty) {
            const lineName = pcLineOf[mk] || "";
            const shiftRows = pcMachineMap[mk][dk];
            const shiftCount = shiftRows.length;
            const midIdx = Math.floor(shiftCount / 2);
            const day = getDayName(dk);
            const dayWiseQty = shiftRows.reduce(function (s, r) {
                return s + (Number(r.actual) || Number(r.total) || 0);
            }, 0);
            const targetQty = shiftRows[0]
                ? Number(shiftRows[0].target) || 0
                : 0;
            const varianceDayWise = targetQty - dayWiseQty;
            const flatStart = tableRows.length;

            shiftRows.forEach(function (r, idx) {
                const isFirst = idx === 0;
                const isLast = idx === shiftCount - 1;
                const isMid = idx === midIdx;
                const dtVal = Number(r.downtime) || 0;
                const dtDisplay =
                    dtVal < 60
                        ? dtVal + " mins"
                        : (dtVal / 60).toFixed(2) + " hrs";
                const reasonDisplay =
                    r.downtime_entries && r.downtime_entries.length
                        ? r.downtime_entries
                              .map((e) => `${e.short_text}: ${e.minutes} mins`)
                              .join(", ")
                        : "";
                const dataRow = [
                    isFirst ? formatDateDisplay(dk) : "",
                    isFirst ? day : "",
                    isFirst ? lineName : "",
                    isFirst ? mk : "",
                    r.part_no || "",
                    r.shift || "",
                    String(r.actual || r.total || 0),
                    isMid ? String(dayWiseQty) : "",
                ];
                if (includeCombinedDayQty) {
                    dataRow.push(isFirst ? String(combinedDayQty) : "");
                }
                dataRow.push(
                    isMid ? String(targetQty) : "",
                    isMid ? String(varianceDayWise) : "",
                    dtDisplay,
                    reasonDisplay,
                );
                tableRows.push(dataRow);

                groupInfo.push({
                    isFirstDate: isFirst,
                    isLastDate: isLast,
                    dateCnt: shiftCount,
                    flatStart,
                    machine: mk,
                    date: dk,
                    line: lineName,
                    combinedDayQty,
                });
            });
        };

        if (includeCombinedDayQty) {
            const dateKeys = Array.from(
                new Set(
                    pcMachineOrder.flatMap((mk) =>
                        Object.keys(pcMachineMap[mk]),
                    ),
                ),
            ).sort();
            dateKeys.forEach(function (dk) {
                const machinesForDate = pcMachineOrder.filter(
                    (mk) => pcMachineMap[mk][dk],
                );
                const combinedDayQty = machinesForDate.reduce(function (
                    sum,
                    mk,
                ) {
                    return (
                        sum +
                        pcMachineMap[mk][dk].reduce(function (machineSum, row) {
                            return (
                                machineSum +
                                (Number(row.actual) || Number(row.total) || 0)
                            );
                        }, 0)
                    );
                }, 0);
                machinesForDate.forEach(function (mk) {
                    appendMachineDateRows(mk, dk, combinedDayQty);
                });
            });
        } else {
            pcMachineOrder.forEach(function (mk) {
                Object.keys(pcMachineMap[mk])
                    .sort()
                    .forEach(function (dk) {
                        appendMachineDateRows(mk, dk, 0);
                    });
            });
        }
    }

    const summaryRow = Array(headers.length).fill("");
    summaryRow[0] =
        reportType === "oeedaily"
            ? "TOTAL ACTUAL COUNT"
            : "TOTAL PRODUCTION ACTUAL";
    const totalColumn =
        reportType === "shift"
            ? 10
            : reportType === "machine"
              ? 6
              : reportType === "oeedaily"
                ? 7
                : 5;
    summaryRow[totalColumn] = String(Number(totalActual) || 0);
    totalRows.add(tableRows.length);
    tableRows.push(summaryRow);

    const addPageHeader = (data) => {
        const page = data.doc;
        const isPartCount = reportType === "partcount";
        if (leftLogoBase64)
            page.addImage(leftLogoBase64, "PNG", margin, 14, 88, 30);
        if (rightLogoBase64)
            page.addImage(
                rightLogoBase64,
                "PNG",
                pageWidth - margin - 88,
                14,
                88,
                30,
            );
        page.setTextColor(39, 55, 111);
        page.setFontSize(isPartCount ? 12 : 15);
        page.setFont(undefined, "bold");
        page.text(reportName, pageWidth / 2, isPartCount ? 21 : 24, {
            align: "center",
        });
        page.setFontSize(8);
        page.setFont(undefined, "normal");
        page.text(
            `Report type: ${reportType.toUpperCase()}   |   Period: ${formatDateDisplay(start)} to ${formatDateDisplay(end)}`,
            pageWidth / 2,
            isPartCount ? 32 : 38,
            { align: "center" },
        );
        const projectLabel = selectedProject || "All";
        const machineLabel = machine || "All machines";
        const shiftLabel = shift || "All shifts";
        page.text(
            `Project: ${projectLabel}   |   Machine: ${machineLabel}   |   Shift: ${shiftLabel}`,
            pageWidth / 2,
            isPartCount ? 41 : 49,
            { align: "center" },
        );
        page.setDrawColor(39, 55, 111);
        page.line(
            margin,
            isPartCount ? 48 : 57,
            pageWidth - margin,
            isPartCount ? 48 : 57,
        );
        page.setFontSize(8);
        page.setTextColor(90, 100, 110);
        const ph = page.internal.pageSize.getHeight();
        page.line(margin, ph - 25, pageWidth - margin, ph - 25);
        page.text(
            `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
            margin,
            ph - 12,
        );
        page.text(`Page ${data.pageNumber}`, pageWidth - margin, ph - 12, {
            align: "right",
        });
    };

    const pdfRows = tableRows.map((row) => {
        const clean = Array.from({ length: headers.length }, (_, i) =>
            String(row[i] ?? ""),
        );
        clean._kind = row._kind;
        return clean;
    });

    if (reportType === "partcount") {
        const summaryRowIndex = pdfRows.length - 1;
        pdfRows[summaryRowIndex][0] = {
            content: "TOTAL PRODUCTION ACTUAL",
            colSpan: 5,
            styles: { halign: "left", valign: "middle" },
        };

        const rowSpans = [];
        const mergeCells = function (startRow, endRow, columns) {
            columns.forEach(function (column) {
                let content = "";
                for (let rowIndex = startRow; rowIndex <= endRow; rowIndex++) {
                    if (pdfRows[rowIndex][column]) {
                        content = pdfRows[rowIndex][column];
                        break;
                    }
                }
                if (!content || endRow === startRow) return;
                rowSpans.push({ startRow, endRow, column, content });
            });
        };

        const targetColumn = includeCombinedDayQty ? 8 : 7;
        const varianceColumn = targetColumn + 1;
        for (let dateStart = 0; dateStart < groupInfo.length; ) {
            const date = groupInfo[dateStart].date;
            let dateEnd = dateStart;
            while (
                dateEnd + 1 < groupInfo.length &&
                groupInfo[dateEnd + 1].date === date
            ) {
                dateEnd++;
            }
            if (!includeCombinedDayQty) {
                mergeCells(dateStart, dateEnd, [0, 1]);

                for (let lineStart = dateStart; lineStart <= dateEnd; ) {
                    const line = groupInfo[lineStart].line;
                    let lineEnd = lineStart;
                    while (
                        lineEnd + 1 <= dateEnd &&
                        groupInfo[lineEnd + 1].line === line
                    ) {
                        lineEnd++;
                    }
                    mergeCells(lineStart, lineEnd, [2]);
                    lineStart = lineEnd + 1;
                }
            }

            for (let machineStart = dateStart; machineStart <= dateEnd; ) {
                const machine = groupInfo[machineStart].machine;
                let machineEnd = machineStart;
                while (
                    machineEnd + 1 <= dateEnd &&
                    groupInfo[machineEnd + 1].machine === machine
                ) {
                    machineEnd++;
                }
                mergeCells(
                    machineStart,
                    machineEnd,
                    includeCombinedDayQty
                        ? [0, 1, 2, 3, targetColumn, varianceColumn]
                        : [3, targetColumn, varianceColumn],
                );
                machineStart = machineEnd + 1;
            }
            dateStart = dateEnd + 1;
        }

        const spansStartingByRow = Array.from(
            { length: groupInfo.length },
            () => [],
        );
        const spannedColumnsByRow = Array.from(
            { length: groupInfo.length },
            () => new Set(),
        );
        rowSpans.forEach(function (span) {
            spansStartingByRow[span.startRow].push(span);
            for (
                let rowIndex = span.startRow + 1;
                rowIndex <= span.endRow;
                rowIndex++
            ) {
                spannedColumnsByRow[rowIndex].add(span.column);
            }
        });

        for (let rowIndex = 0; rowIndex < groupInfo.length; rowIndex++) {
            const spansStartingHere = spansStartingByRow[rowIndex];
            const spannedColumns = spannedColumnsByRow[rowIndex];
            const replacements = new Map(
                spansStartingHere.map((span) => [
                    span.column,
                    {
                        content: span.content,
                        rowSpan: span.endRow - span.startRow + 1,
                        styles: { valign: "middle" },
                    },
                ]),
            );
            const originalRow = pdfRows[rowIndex];
            pdfRows[rowIndex] = originalRow.filter(
                (_, column) => !spannedColumns.has(column),
            );
            let removedBeforeColumn = 0;
            for (let column = 0; column < headers.length; column++) {
                const replacement = replacements.get(column);
                if (replacement) {
                    pdfRows[rowIndex].splice(
                        column - removedBeforeColumn,
                        1,
                        replacement,
                    );
                }
                if (spannedColumns.has(column)) removedBeforeColumn++;
            }
        }
    }

    // For partcount: color lookup by row index
    const pcColorDate = [207, 226, 243]; // #cfe2f3
    const pcColorDay = [207, 226, 243];
    const pcColorLine = [218, 234, 247]; // #daeaf7
    const pcColorMachine = [232, 242, 251]; // #e8f2fb
    const partCountTableWidth = pageWidth - margin * 2;
    const partCountColumnWidths = includeCombinedDayQty
        ? [70, 55, 78, 82, 88, 65, 78, 83, 100, 75, 75, 85, 200]
        : [75, 60, 88, 90, 95, 70, 88, 95, 80, 80, 90, 223];
    const partCountWidthScale =
        partCountTableWidth /
        partCountColumnWidths.reduce((total, width) => total + width, 0);
    const scaledPartCountColumnWidths = partCountColumnWidths.map(
        (width) => width * partCountWidthScale,
    );
    const partCountColumnStyles = scaledPartCountColumnWidths.reduce(
        (styles, width, index) => {
            styles[index] = {
                cellWidth: width,
                ...(index === scaledPartCountColumnWidths.length - 1
                    ? { halign: "left" }
                    : {}),
            };
            return styles;
        },
        {},
    );
    let selectedMachineDaySegments = null;

    const tableStartY = reportType === "partcount" ? 56 : 66;
    doc.autoTable({
        head: [headers],
        body: pdfRows,
        startY: tableStartY,
        margin: {
            left: margin,
            right: margin,
            top: tableStartY,
            bottom: 32,
        },
        tableWidth: reportType === "partcount" ? partCountTableWidth : "auto",
        theme: "grid",
        styles: {
            fontSize: reportType === "partcount" ? 8 : 6.5,
            cellPadding: 3,
            ...(reportType === "partcount" ? { minCellHeight: 18 } : {}),
            overflow: "linebreak",
            valign: "middle",
            halign: "center",
            lineColor:
                reportType === "partcount" ? [31, 78, 121] : [180, 190, 200],
            lineWidth: reportType === "partcount" ? 0.5 : 0.1,
        },
        headStyles: {
            fillColor: [145, 22, 22],
            textColor: 255,
            fontStyle: "bold",
            halign: "center",
            fontSize: reportType === "partcount" ? 8 : 7,
            cellPadding: reportType === "partcount" ? 4 : 3,
            lineColor: [145, 22, 22],
            lineWidth: 0.5,
        },
        alternateRowStyles:
            reportType === "partcount" ? {} : { fillColor: [244, 247, 250] },
        columnStyles:
            reportType === "partcount"
                ? partCountColumnStyles
                : { 0: { cellWidth: "auto" } },
        didParseCell: function (data) {
            if (data.row.section === "head") return;

            const raw = data.row.raw;
            const ri = data.row.index;
            const ci = data.column.index;

            if (totalRows.has(ri)) {
                data.cell.styles = {
                    ...data.cell.styles,
                    fillColor: [217, 226, 234],
                    fontStyle: "bold",
                };
                return;
            }

            if (reportType === "partcount") {
                const gi = groupInfo[ri];
                if (!gi) return;

                if (includeCombinedDayQty && ci === 7) {
                    data.cell.text = [];
                    data.cell.styles.fillColor = [226, 239, 218];
                    data.cell.styles.fontStyle = "bold";
                    data.cell.styles.lineWidth = 0;
                    data.cell.styles.halign = "center";
                    data.cell.styles.valign = "middle";
                    return;
                }

                // Date col (0) — blue tint, bold, center
                if (ci === 0) {
                    data.cell.styles.fillColor = [207, 226, 243];
                    data.cell.styles.fontStyle = "bold";
                    data.cell.styles.textColor = [26, 58, 92];
                    data.cell.styles.halign = "center";
                    data.cell.styles.valign = "middle";
                }
                // Day col (1) — same tint
                else if (ci === 1) {
                    data.cell.styles.fillColor = [207, 226, 243];
                    data.cell.styles.fontStyle = "bold";
                    data.cell.styles.textColor = [26, 58, 92];
                    data.cell.styles.halign = "center";
                    data.cell.styles.valign = "middle";
                }
                // Line col (2)
                else if (ci === 2) {
                    data.cell.styles.fillColor = [207, 226, 243];
                    data.cell.styles.fontStyle = "bold";
                    data.cell.styles.textColor = [26, 58, 92];
                    data.cell.styles.halign = "center";
                    data.cell.styles.valign = "middle";
                }
                // Machine col (3)
                else if (ci === 3) {
                    data.cell.styles.fillColor = [207, 226, 243];
                    data.cell.styles.fontStyle = "bold";
                    data.cell.styles.textColor = [26, 58, 92];
                    data.cell.styles.halign = "center";
                    data.cell.styles.valign = "middle";
                }
                // All remaining cols — center, alternating white/light
                else {
                    data.cell.styles.halign = "center";
                    data.cell.styles.valign = "middle";
                    data.cell.styles.fillColor =
                        ri % 2 === 0 ? [255, 255, 255] : [244, 247, 251];
                    data.cell.styles.textColor = [30, 40, 50];
                }
            } else if (sectionRows.has(ri)) {
                if (ci > 0) {
                    data.cell.text = [];
                    data.cell.styles.fillColor =
                        raw._kind === "date"
                            ? [221, 232, 242]
                            : [235, 240, 244];
                    data.cell.styles.lineWidth = 0;
                } else {
                    data.cell.styles = {
                        ...data.cell.styles,
                        fillColor:
                            raw._kind === "date"
                                ? [221, 232, 242]
                                : [235, 240, 244],
                        fontStyle: "bold",
                        textColor: [20, 35, 50],
                        colSpan: headers.length,
                    };
                }
            }
        },
        didDrawCell: function (data) {
            if (reportType !== "partcount") return;
            if (data.row.section === "head") return;

            const ri = data.row.index;
            const ci = data.column.index;
            const gi = groupInfo[ri];
            if (!gi) return;

            if (includeCombinedDayQty && ci === 7) {
                if (!selectedMachineDaySegments)
                    selectedMachineDaySegments = new Map();
                const segmentKey = `${data.pageNumber}|${gi.date}`;
                const segment = selectedMachineDaySegments.get(segmentKey);
                if (segment) {
                    segment.bottom = Math.max(
                        segment.bottom,
                        data.cell.y + data.cell.height,
                    );
                } else {
                    selectedMachineDaySegments.set(segmentKey, {
                        pageNumber: data.pageNumber,
                        x: data.cell.x,
                        width: data.cell.width,
                        top: data.cell.y,
                        bottom: data.cell.y + data.cell.height,
                        value: String(gi.combinedDayQty),
                    });
                }
            }

            const nextGi = groupInfo[ri + 1];
            const isMachineBoundary =
                !nextGi ||
                nextGi.machine !== gi.machine ||
                nextGi.date !== gi.date;

            // Draw extra-thick dark separator at bottom of last row for each machine
            if (isMachineBoundary && !(includeCombinedDayQty && ci === 7)) {
                const doc2 = data.doc;
                const cell = data.cell;
                doc2.setDrawColor(31, 78, 121);
                doc2.setLineWidth(1.5);
                doc2.line(
                    cell.x,
                    cell.y + cell.height,
                    cell.x + cell.width,
                    cell.y + cell.height,
                );
                doc2.setLineWidth(0.5);
                doc2.setDrawColor(31, 78, 121);
            }
        },
        didDrawPage: addPageHeader,
    });

    if (selectedMachineDaySegments) {
        const currentPage = doc.getNumberOfPages();
        selectedMachineDaySegments.forEach(function (segment) {
            doc.setPage(segment.pageNumber);
            doc.setDrawColor(31, 78, 121);
            doc.setLineWidth(0.5);
            doc.rect(
                segment.x,
                segment.top,
                segment.width,
                segment.bottom - segment.top,
            );
            doc.setTextColor(30, 40, 50);
            doc.setFont(undefined, "bold");
            doc.setFontSize(9);
            doc.text(
                segment.value,
                segment.x + segment.width / 2,
                (segment.top + segment.bottom) / 2,
                { align: "center", baseline: "middle" },
            );
        });
        doc.setPage(currentPage);
    }

    doc.save(
        `OEE_Report_${reportType}_${new Date().toISOString().slice(0, 10)}.pdf`,
    );
}
