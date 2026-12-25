/* =======================
       CSRF TOKEN
    ======================= */
if (typeof window.jQuery === "undefined") {
    console.warn("Prepacking partial script skipped: jQuery is not loaded.");
} else {
    let prepackingPartialDocuments = [];

    function getCSRF() {
        return document.getElementById("csrfToken").value;
    }

    /* =======================
     HELPERS
     ======================= */
    function pad2(n) {
        return String(n).padStart(2, "0");
    }

    function escapeHtml(value) {
        return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    /* =======================
     LOADING OVERLAY
     ======================= */
    function showOverlay(text) {
        const overlay = document.getElementById("prepackingOverlay");
        const overlayText = document.getElementById("prepackingOverlayText");
        if (overlayText && text) overlayText.textContent = text;
        if (overlay) {
            overlay.classList.add("prepacking-overlay--active");
            overlay.setAttribute("aria-hidden", "false");
        }
    }

    function hideOverlay() {
        const overlay = document.getElementById("prepackingOverlay");
        if (overlay) {
            overlay.classList.remove("prepacking-overlay--active");
            overlay.setAttribute("aria-hidden", "true");
        }
    }

    function showDownloadLoading() {
        const el = document.getElementById("downloadLoading");
        if (el) el.classList.add("download-loading--active");
    }

    function hideDownloadLoading() {
        const el = document.getElementById("downloadLoading");
        if (el) el.classList.remove("download-loading--active");
    }

    /* =======================
     FLATPICKR DATE/TIME PICKERS
     ======================= */
    let startPicker = null;
    let endPicker = null;

    function toHidden(dateObj, dateId, timeId) {
        const dateEl = document.getElementById(dateId);
        const timeEl = document.getElementById(timeId);
        if (!dateObj) {
            if (dateEl) dateEl.value = "";
            if (timeEl) timeEl.value = "";
            return;
        }
        if (dateEl) {
            dateEl.value =
                dateObj.getFullYear() +
                "-" +
                pad2(dateObj.getMonth() + 1) +
                "-" +
                pad2(dateObj.getDate());
        }
        if (timeEl) {
            timeEl.value =
                pad2(dateObj.getHours()) + ":" + pad2(dateObj.getMinutes());
        }
    }

    function syncHiddenFromPickers() {
        if (startPicker) {
            toHidden(
                startPicker.selectedDates[0],
                "prepackingStartDate",
                "prepackingStartTime",
            );
        }
        if (endPicker) {
            toHidden(
                endPicker.selectedDates[0],
                "prepackingEndDate",
                "prepackingEndTime",
            );
        }
    }

    function initPickers() {
        if (typeof flatpickr !== "function") {
            console.warn(
                "flatpickr is not loaded; date/time pickers disabled.",
            );
            return;
        }

        const now = new Date();
        const todayStart = new Date(
            now.getFullYear(),
            now.getMonth(),
            now.getDate(),
            0,
            0,
        );
        const todayEnd = new Date(
            now.getFullYear(),
            now.getMonth(),
            now.getDate(),
            23,
            59,
        );

        const commonCfg = {
            enableTime: true,
            dateFormat: "Y-m-d H:i",
            time_24hr: true,
            minuteIncrement: 1,
        };

        startPicker = flatpickr("#prepackingStartDt", {
            ...commonCfg,
            defaultDate: todayStart,
            defaultHour: 0,
            defaultMinute: 0,
            onChange: function (dates) {
                toHidden(
                    dates[0],
                    "prepackingStartDate",
                    "prepackingStartTime",
                );
            },
        });

        endPicker = flatpickr("#prepackingEndDt", {
            ...commonCfg,
            defaultDate: todayEnd,
            defaultHour: 23,
            defaultMinute: 59,
            onChange: function (dates) {
                toHidden(dates[0], "prepackingEndDate", "prepackingEndTime");
            },
        });
    }

    function startOfToday() {
        const n = new Date();
        return new Date(n.getFullYear(), n.getMonth(), n.getDate(), 0, 0);
    }

    function endOfToday() {
        const n = new Date();
        return new Date(n.getFullYear(), n.getMonth(), n.getDate(), 23, 59);
    }

    function applyQuickRange(kind) {
        if (!startPicker || !endPicker) return;

        let from = null;
        let to = null;

        if (kind === "today") {
            from = startOfToday();
            to = endOfToday();
        } else if (kind === "7d") {
            from = startOfToday();
            from.setDate(from.getDate() - 6);
            to = endOfToday();
        } else if (kind === "month") {
            const n = new Date();
            from = new Date(n.getFullYear(), n.getMonth(), 1, 0, 0);
            to = endOfToday();
        } else if (kind === "lastmonth") {
            const n = new Date();
            let y = n.getFullYear();
            let m = n.getMonth() - 1;
            if (m < 0) {
                m = 11;
                y -= 1;
            }
            from = new Date(y, m, 1, 0, 0);
            to = new Date(y, m + 1, 0, 23, 59);
        } else {
            return;
        }

        startPicker.setDate(from, false);
        endPicker.setDate(to, false);
        syncHiddenFromPickers();
        $("#prepackingFilterBtn").click();
    }

    function formatDateTime(dateObj) {
        return (
            pad2(dateObj.getDate()) +
            "-" +
            pad2(dateObj.getMonth() + 1) +
            "-" +
            dateObj.getFullYear() +
            " " +
            pad2(dateObj.getHours()) +
            ":" +
            pad2(dateObj.getMinutes())
        );
    }

    function updateRangeInfo() {
        const el = document.getElementById("prepackingRangeText");
        if (!el) return;

        const s = startPicker ? startPicker.selectedDates[0] : null;
        const e = endPicker ? endPicker.selectedDates[0] : null;

        let text = "All dates";
        if (s && e) {
            text = formatDateTime(s) + "  →  " + formatDateTime(e);
        } else if (s) {
            text = "From " + formatDateTime(s);
        } else if (e) {
            text = "Until " + formatDateTime(e);
        }
        el.textContent = text;
    }

    /* =======================
     FILTER DROPDOWNS (operator / machine / part)
     ======================= */
    function populateSelect(selectId, values) {
        const sel = document.getElementById(selectId);
        if (!sel) return;

        const previous = sel.value;
        const allLabel = sel.getAttribute("data-all-label") || "All";

        sel.innerHTML = "";

        const allOpt = document.createElement("option");
        allOpt.value = "";
        allOpt.textContent = allLabel;
        sel.appendChild(allOpt);

        (values || []).forEach(function (value) {
            const opt = document.createElement("option");
            opt.value = value;
            opt.textContent = value;
            sel.appendChild(opt);
        });

        // keep the current selection when it still exists in the new option set
        if (previous && (values || []).indexOf(previous) !== -1) {
            sel.value = previous;
        }
    }

    function loadFilterOptions() {
        const done = $.Deferred();

        $.ajax({
            url: document.getElementById("prepackingOptionsUrl").value,
            type: "POST",
            headers: { "X-CSRFToken": getCSRF() },
            data: $("#prepackingFilterForm").serialize(),
            success: function (res) {
                populateSelect("prepackingOperatorSelect", res.operators || []);
                populateSelect("prepackingMachineSelect", res.machines || []);
                populateSelect("prepackingPartSelect", res.part_names || []);
            },
            error: function () {
                console.warn("[prepacking] failed to load filter options");
            },
            complete: function () {
                done.resolve();
            },
        });

        return done.promise();
    }

    /* =======================
     AGGREGATIONS
     ======================= */
    function dedupeSubprocessEntries(subprocessData) {
        const seen = new Set();
        const entries = [];

        Object.entries(subprocessData || {}).forEach(([desc, wo]) => {
            const key = `${String(desc).trim()}|${String(wo).trim()}`;
            if (seen.has(key)) {
                return;
            }
            seen.add(key);
            entries.push([desc, wo]);
        });

        return entries;
    }

    function computeAggregations(documents) {
        const docs = documents || [];
        const operators = new Set();
        const machines = new Set();
        const parts = new Set();
        const dayCounts = {};
        let components = 0;

        docs.forEach((doc) => {
            if (doc.operator_id) operators.add(String(doc.operator_id).trim());
            if (doc.machine_id) machines.add(String(doc.machine_id).trim());
            if (doc.process_name) parts.add(String(doc.process_name).trim());
            components += dedupeSubprocessEntries(doc.subprocess_data).length;
            if (doc.submitted_at) {
                const day = String(doc.submitted_at).slice(0, 10);
                dayCounts[day] = (dayCounts[day] || 0) + 1;
            }
        });

        let peakDay = null;
        let peakCount = 0;
        Object.keys(dayCounts).forEach((day) => {
            if (dayCounts[day] > peakCount) {
                peakCount = dayCounts[day];
                peakDay = day;
            }
        });

        return {
            records: docs.length,
            components: components,
            operators: operators.size,
            machines: machines.size,
            parts: parts.size,
            peakDay: peakDay,
            peakCount: peakCount,
        };
    }

    function animateCount(el, target) {
        if (!el) return;
        const token = (el._countToken || 0) + 1;
        el._countToken = token;
        const from = parseInt(el.getAttribute("data-count") || "0", 10) || 0;
        const duration = 600;
        const t0 = performance.now();

        function frame(t) {
            if (el._countToken !== token) return;
            const p = Math.min((t - t0) / duration, 1);
            const eased = 1 - Math.pow(1 - p, 3);
            el.textContent = Math.round(
                from + (target - from) * eased,
            ).toLocaleString("en-IN");
            if (p < 1) {
                requestAnimationFrame(frame);
            } else {
                el.setAttribute("data-count", String(target));
            }
        }
        requestAnimationFrame(frame);
    }

    function renderStats(documents) {
        const s = computeAggregations(documents);

        animateCount(document.getElementById("statTotalRecords"), s.records);
        animateCount(document.getElementById("statComponents"), s.components);
        animateCount(document.getElementById("statOperators"), s.operators);
        animateCount(document.getElementById("statMachines"), s.machines);
        animateCount(document.getElementById("statParts"), s.parts);

        const peakDayEl = document.getElementById("statPeakDay");
        const peakCountEl = document.getElementById("statPeakDayCount");
        if (peakDayEl) peakDayEl.textContent = s.peakDay || "–";
        if (peakCountEl)
            peakCountEl.textContent = s.peakDay ? "(" + s.peakCount + ")" : "";
    }

    /* =======================
     EXCEL DATA
     ======================= */
    function buildPrepackingExcelData(documents) {
        const wsData = [
            [
                "SL NO",
                "DATE & TIME",
                "OPERATOR",
                "MACHINE",
                "PART NAME",
                "PART QR",
                "COMPONENT WO",
                "DESCRIPTION",
            ],
        ];
        const seenRows = new Set();
        let slNo = 1;

        (documents || []).forEach((doc) => {
            const rows = dedupeSubprocessEntries(doc.subprocess_data);
            const displayRows = rows.length ? rows : [["", ""]];

            displayRows.forEach(([desc, wo]) => {
                const row = [
                    slNo,
                    doc.submitted_at || "",
                    doc.operator_id || "",
                    doc.machine_id || "",
                    doc.process_name || "",
                    doc.qr_code || "",
                    wo || "",
                    desc || "",
                ];
                const rowKey = row.slice(1).join("|");

                if (seenRows.has(rowKey)) {
                    return;
                }

                seenRows.add(rowKey);
                wsData.push(row);
            });

            slNo += 1;
        });

        return wsData;
    }

    /* =======================
     FILTER BUTTON (POST)
     ======================= */
    $("#prepackingFilterBtn").click(function () {
        showOverlay("Loading prepacking report…");

        // options + documents run in parallel — one round trip each
        const optionsReq = loadFilterOptions();
        const dataReq = $.ajax({
            url: document.getElementById("prepackingFilterUrl").value,
            type: "POST",
            headers: { "X-CSRFToken": getCSRF() },
            data: $("#prepackingFilterForm").serialize(),
            success: function (res) {
                const documents = res.documents || [];
                prepackingPartialDocuments = documents;

                renderStats(documents);
                updateRangeInfo();
                renderTable(documents);
            },
            error: function () {
                alert("Something went wrong while filtering");
            },
        });

        $.when(optionsReq, dataReq).always(function () {
            hideOverlay();
        });
    });

    /* =======================
     TABLE RENDERING
     ======================= */
    function renderTable(documents) {
        const tbody = $("#tableBody");
        tbody.empty();
        const query = (
            document.getElementById("prepackingTableSearch")?.value || ""
        )
            .trim()
            .toLowerCase();
        const visibleDocuments = (documents || []).filter(function (doc) {
            return !query || JSON.stringify(doc).toLowerCase().includes(query);
        });

        if (!visibleDocuments.length) {
            tbody.append(
                `<tr><td colspan="8" class="text-center">No data found</td></tr>`,
            );
            return;
        }

        // build one HTML string, then a single DOM insert — much faster for
        // month-wide result sets than per-row appends
        let totalRows = 0;
        visibleDocuments.forEach(function (doc) {
            const rows = dedupeSubprocessEntries(doc.subprocess_data);
            totalRows += rows.length || 1;
        });
        const animate = totalRows <= 500;

        let html = "";
        let slNo = 1;

        visibleDocuments.forEach((doc) => {
            const rows = dedupeSubprocessEntries(doc.subprocess_data);
            const rowspan = rows.length || 1;
            const displayRows = rows.length ? rows : [["", ""]];

            displayRows.forEach((row, index) => {
                html += animate ? "<tr class='prepacking-row-enter'>" : "<tr>";

                if (index === 0) {
                    html +=
                        `<td rowspan="${rowspan}">${slNo}</td>` +
                        `<td rowspan="${rowspan}">${escapeHtml(doc.submitted_at)}</td>` +
                        `<td rowspan="${rowspan}">${escapeHtml(doc.operator_id)}</td>` +
                        `<td rowspan="${rowspan}">${escapeHtml(doc.machine_id)}</td>` +
                        `<td rowspan="${rowspan}">${escapeHtml(doc.process_name)}</td>` +
                        `<td rowspan="${rowspan}">${escapeHtml(doc.qr_code)}</td>`;
                }

                html +=
                    `<td>${escapeHtml(row[1])}</td>` +
                    `<td>${escapeHtml(row[0])}</td>` +
                    "</tr>";
            });

            slNo++;
        });

        tbody.html(html);
    }

    $("#prepackingTableSearch").on("input", function () {
        renderTable(prepackingPartialDocuments);
    });

    /* =======================
     CLEAR FILTER
     ======================= */
    $("#prepackingClearBtn").click(function () {
        $("#prepackingFilterForm")[0].reset();
        if (startPicker) {
            startPicker.setDate(startOfToday(), false);
            toHidden(
                startPicker.selectedDates[0],
                "prepackingStartDate",
                "prepackingStartTime",
            );
        }
        if (endPicker) {
            endPicker.setDate(endOfToday(), false);
            toHidden(
                endPicker.selectedDates[0],
                "prepackingEndDate",
                "prepackingEndTime",
            );
        }
        $("#prepackingFilterBtn").click();
    });

    /* =======================
     QUICK RANGE BUTTONS
     ======================= */
    $(".prepacking-range-btn").click(function () {
        applyQuickRange($(this).data("range"));
    });

    /* =======================
     EXCEL EXPORT
     ======================= */
    $("#generateExcelp").click(function (e) {
        e.preventDefault();

        if (!prepackingPartialDocuments.length) {
            alert("No data to export");
            return;
        }

        showOverlay("Generating Excel download…");
        showDownloadLoading();

        setTimeout(function () {
            try {
                const wb = XLSX.utils.book_new();
                const ws = XLSX.utils.aoa_to_sheet(
                    buildPrepackingExcelData(prepackingPartialDocuments),
                );

                XLSX.utils.book_append_sheet(wb, ws, "PrePacking Report");
                XLSX.writeFile(wb, "PrePacking_Report.xlsx");
            } finally {
                hideDownloadLoading();
                hideOverlay();
            }
        }, 60);
    });

    /* =======================
     PDF EXPORT (server-side ReportLab)
     ======================= */
    const PREPACK_REPORT_PDF_URL =
        window.PREPACK_REPORT_PDF_URL ||
        document.getElementById("prepackingPdfUrl")?.value ||
        "/prepackingreport_pdf/";

    function exportPrepackingPdf(e) {
        e.preventDefault();

        if (!prepackingPartialDocuments.length) {
            alert("No data to export");
            return;
        }

        showOverlay("Generating PDF download…");
        showDownloadLoading();

        const qs = $("#prepackingFilterForm").serialize();
        const url = PREPACK_REPORT_PDF_URL + (qs ? "?" + qs : "");

        fetch(url, { method: "GET" })
            .then(function (res) {
                if (!res.ok) {
                    throw new Error(
                        "PDF export failed (status " + res.status + ")",
                    );
                }
                return res.blob();
            })
            .then(function (blob) {
                const a = document.createElement("a");
                const name =
                    "PrePacking_Report_" +
                    new Date().toISOString().slice(0, 10) +
                    ".pdf";
                a.href = URL.createObjectURL(blob);
                a.download = name;
                a.classList.add("prepacking-hide");
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                URL.revokeObjectURL(a.href);
            })
            .catch(function (err) {
                console.error("[prepacking] PDF export error:", err);
                alert("PDF export failed. See console for details.");
            })
            .finally(function () {
                hideDownloadLoading();
                hideOverlay();
            });
    }

    $("#generatePdfp").click(exportPrepackingPdf);

    /* =======================
     INIT
     ======================= */
    $(document).ready(function () {
        initPickers();
        syncHiddenFromPickers();
        updateRangeInfo();
        $("#prepackingFilterBtn").click();
    });
}
