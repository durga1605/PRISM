/* ========================================================================
   Line Master — line name input + save, Production Lines DataTable
   ======================================================================== */
(function () {
    "use strict";

    const meta = document.getElementById("line-master-meta");
    if (!meta) return;

    const CSRF_TOKEN = meta.dataset.csrfToken || "";
    const URL_API = meta.dataset.urlApi || "/api/line-master/";
    const URL_SAVE = meta.dataset.urlSave;

    const els = {
        lineName: document.getElementById("lineName"),
        lineNameError: document.getElementById("lineNameError"),
        saveBtn: document.getElementById("saveLineBtn"),
        saveStatus: document.getElementById("saveStatus"),
        error: document.getElementById("linesError"),
    };

    let lineTable = null;
    let saving = false;

    /* ------------------------------------------------------------------ */
    /* Helpers                                                            */
    /* ------------------------------------------------------------------ */
    function showError(el, msg) {
        if (!el) return;
        el.textContent = msg;
        el.classList.remove("d-none");
    }

    function hideError(el) {
        if (!el) return;
        el.textContent = "";
        el.classList.add("d-none");
    }

    function setSaveStatus(msg, kind) {
        if (!els.saveStatus) return;
        els.saveStatus.textContent = msg || "";
        els.saveStatus.className =
            kind === "error"
                ? "save-status text-danger"
                : "save-status text-success";
    }

    function escapeHtml(text) {
        if (text == null) return "";
        const div = document.createElement("div");
        div.appendChild(document.createTextNode(String(text)));
        return div.innerHTML;
    }

    /* ------------------------------------------------------------------ */
    /* DataTable (same options/conventions as the Machine Report table)   */
    /* ------------------------------------------------------------------ */
    function actionButtonsHtml(row) {
        const id = escapeHtml(row.id);
        const name = escapeHtml(row.line_name);
        return (
            '<button type="button" class="line-action-btn text-primary" ' +
            'data-action="edit" data-line-id="' +
            id +
            '" ' +
            'data-line-name="' +
            name +
            '" title="Edit">' +
            '<i class="bi bi-pencil"></i></button>' +
            '<button type="button" class="line-action-btn text-danger" ' +
            'data-action="delete" data-line-id="' +
            id +
            '" ' +
            'data-line-name="' +
            name +
            '" title="Delete">' +
            '<i class="bi bi-trash"></i></button>'
        );
    }

    function initLineTable() {
        if (lineTable) {
            return lineTable;
        }
        if (
            typeof jQuery === "undefined" ||
            !jQuery.fn ||
            !jQuery.fn.DataTable
        ) {
            return null;
        }

        lineTable = jQuery("#linesTable").DataTable({
            paging: true,
            searching: true,
            ordering: true,
            info: true,
            responsive: true,
            data: [],
            language: {
                emptyTable: "No production lines configured for this plant.",
                zeroRecords: "No matching lines.",
            },
            columns: [
                {
                    data: "line_name",
                    className: "w-100",
                },
                {
                    data: null,
                    orderable: false,
                    className: "text-end",
                    render: function (data, type, row) {
                        if (type !== "display") {
                            return data;
                        }
                        return actionButtonsHtml(row);
                    },
                },
            ],
        });

        return lineTable;
    }

    // Plain-table fallback so the saved lines are always visible, even if the
    // DataTables bundle is unavailable.
    function renderFallbackRows(rows) {
        const tbody = document.getElementById("linesTableBody");
        if (!tbody) return;
        tbody.innerHTML = "";
        if (!rows || !rows.length) {
            const tr = document.createElement("tr");
            tr.innerHTML =
                '<td colspan="2" class="text-center text-muted p-4">' +
                "No production lines configured for this plant." +
                "</td>";
            tbody.appendChild(tr);
            return;
        }
        rows.forEach(function (row) {
            const tr = document.createElement("tr");
            tr.innerHTML =
                "<td>" +
                escapeHtml(row.line_name) +
                "</td>" +
                '<td class="text-end">' +
                actionButtonsHtml(row) +
                "</td>";
            tbody.appendChild(tr);
        });
    }

    /* ------------------------------------------------------------------ */
    /* Lines table (right panel)                                          */
    /* ------------------------------------------------------------------ */
    async function loadLines() {
        hideError(els.error);
        const table = initLineTable();
        try {
            const res = await fetch(URL_API, {
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                throw new Error(data.error || "Failed to load lines");
            }
            const rows = Array.isArray(data.lines) ? data.lines : [];
            if (table) {
                table.clear().rows.add(rows).draw(false);
            } else {
                renderFallbackRows(rows);
            }
        } catch (err) {
            if (table) {
                table.clear().draw(false);
            } else {
                renderFallbackRows([]);
            }
            showError(
                els.error,
                err.message || "Failed to load production lines.",
            );
        }
    }

    /* ------------------------------------------------------------------ */
    /* Save line                                                          */
    /* ------------------------------------------------------------------ */
    async function saveLine() {
        const name = els.lineName.value.trim();
        els.lineName.value = name;
        hideError(els.lineNameError);
        setSaveStatus("", null);

        if (!name) {
            showError(els.lineNameError, "Line name is required.");
            els.lineName.focus();
            return;
        }

        if (saving) return;
        saving = true;
        els.saveBtn.disabled = true;
        els.saveBtn.textContent = "Saving\u2026";

        try {
            const res = await fetch(URL_SAVE, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": CSRF_TOKEN,
                    "X-Requested-With": "XMLHttpRequest",
                },
                body: JSON.stringify({ line_name: name }),
            });
            const data = await res.json();
            if (!res.ok || !data.success) {
                throw new Error(data.error || "Save failed.");
            }
            setSaveStatus("Saved.", "success");
            els.lineName.value = "";
            await loadLines();
        } catch (err) {
            setSaveStatus(err.message || "Save failed.", "error");
        } finally {
            saving = false;
            els.saveBtn.disabled = false;
            els.saveBtn.textContent = "Save";
        }
    }

    /* ------------------------------------------------------------------ */
    /* Edit / Delete line                                                 */
    /* ------------------------------------------------------------------ */
    async function postJson(url, payload) {
        const res = await fetch(url, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": CSRF_TOKEN,
                "X-Requested-With": "XMLHttpRequest",
            },
            body: JSON.stringify(payload || {}),
        });
        let data = {};
        try {
            data = await res.json();
        } catch (e) {
            data = {};
        }
        if (!res.ok || !data.success) {
            throw new Error(data.error || "Request failed.");
        }
        return data;
    }

    function editLine(lineId, lineName) {
        Swal.fire({
            title: "Edit Production Line",
            icon: "info",
            iconHtml: '<i class="bi bi-pencil"></i>',
            html: '<p class="lm-dialog-subtitle">Update the line name below.</p>',
            input: "text",
            inputValue: lineName,
            inputAttributes: { "aria-label": "Line name" },
            showCancelButton: true,
            confirmButtonText: "Update",
            cancelButtonText: "Cancel",
            reverseButtons: true,
            confirmButtonColor: "#0d6efd",
            cancelButtonColor: "#6c757d",
            customClass: {
                popup: "lm-swal-popup",
                icon: "lm-swal-icon lm-swal-icon-edit",
                title: "lm-swal-title",
            },
            inputValidator: (value) => {
                if (!value || !value.trim()) {
                    return "Line name is required.";
                }
                return null;
            },
            preConfirm: async (value) => {
                const name = (value || "").trim();
                if (!name) {
                    Swal.showValidationMessage("Line name is required.");
                    return false;
                }
                try {
                    await postJson(`${URL_API}${lineId}/update/`, {
                        line_name: name,
                    });
                } catch (err) {
                    // Keep the dialog open and show the server message inline.
                    Swal.showValidationMessage(
                        err.message || "Could not update the production line.",
                    );
                    return false;
                }
                await loadLines();
                return name;
            },
        })
            .then((result) => {
                if (result.isConfirmed) {
                    Swal.fire({
                        icon: "success",
                        title: "Production line updated",
                        timer: 1500,
                        showConfirmButton: false,
                        toast: true,
                        position: "top-end",
                    });
                }
            })
            .catch((err) => {
                console.error("Update failed:", err);
                Swal.fire({
                    icon: "error",
                    title: "Update failed",
                    text:
                        (err && err.message) ||
                        "Could not update the production line.",
                });
            });
    }

    function deleteLine(lineId, lineName) {
        Swal.fire({
            title: "Delete Production Line?",
            icon: "info",
            iconHtml: '<i class="bi bi-trash"></i>',
            html:
                '<p class="lm-dialog-message">Are you sure you want to delete "' +
                escapeHtml(lineName) +
                '"?</p><p class="lm-dialog-message">This action cannot be undone.</p>',
            showCancelButton: true,
            confirmButtonText: "Delete",
            cancelButtonText: "Cancel",
            reverseButtons: true,
            confirmButtonColor: "#dc3545",
            cancelButtonColor: "#6c757d",
            customClass: {
                popup: "lm-swal-popup",
                icon: "lm-swal-icon lm-swal-icon-delete",
                title: "lm-swal-title",
            },
            preConfirm: async () => {
                try {
                    await postJson(`${URL_API}${lineId}/delete/`);
                } catch (err) {
                    // Keep the dialog open and show the server message inline.
                    Swal.showValidationMessage(
                        err.message || "Could not delete the production line.",
                    );
                    return false;
                }
                await loadLines();
            },
        })
            .then((result) => {
                if (result.isConfirmed) {
                    Swal.fire({
                        icon: "success",
                        title: "Production line deleted",
                        timer: 1500,
                        showConfirmButton: false,
                        toast: true,
                        position: "top-end",
                    });
                }
            })
            .catch((err) => {
                console.error("Delete failed:", err);
                Swal.fire({
                    icon: "error",
                    title: "Delete failed",
                    text:
                        (err && err.message) ||
                        "Could not delete the production line.",
                });
            });
    }

    /* ------------------------------------------------------------------ */
    /* Event wiring                                                       */
    /* ------------------------------------------------------------------ */
    document
        .getElementById("lineMasterForm")
        .addEventListener("submit", (e) => {
            e.preventDefault();
            saveLine();
        });

    els.saveBtn.addEventListener("click", saveLine);

    // Delegated so it keeps working after every DataTable redraw.
    document.getElementById("linesTable").addEventListener("click", (e) => {
        const btn = e.target.closest("button[data-action]");
        if (!btn) return;
        const lineId = btn.dataset.lineId;
        const lineName = btn.dataset.lineName || "";
        if (btn.dataset.action === "edit") {
            editLine(lineId, lineName);
        } else if (btn.dataset.action === "delete") {
            deleteLine(lineId, lineName);
        }
    });

    /* ------------------------------------------------------------------ */
    /* Fit the page into the viewport                                     */
    /* ------------------------------------------------------------------ */
    function fitPageToViewport() {
        const page = document.querySelector(".line-master-page");
        if (!page) return;
        // Measure where the content actually starts, so the page banner,
        // the negative top margin and the padding are all accounted for.
        const rect = page.getBoundingClientRect();
        const top = rect.top + (window.scrollY || 0);
        const viewport =
            document.documentElement.clientHeight || window.innerHeight;
        const available = Math.max(viewport - top - 8, 320);
        page.style.setProperty("--lm-page-height", available + "px");
    }

    let resizeTimer = null;
    window.addEventListener("resize", function () {
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(function () {
            fitPageToViewport();
            if (lineTable) {
                lineTable.columns.adjust().draw(false);
            }
        }, 150);
    });

    // Recalculate once the banner image has loaded and settled the layout.
    window.addEventListener("load", function () {
        fitPageToViewport();
    });

    /* ------------------------------------------------------------------ */
    /* Init                                                               */
    /* ------------------------------------------------------------------ */
    function start() {
        initLineTable();
        fitPageToViewport();
        loadLines();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
})();
