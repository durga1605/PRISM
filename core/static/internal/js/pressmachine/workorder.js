(function () {
    "use strict";

    var meta = document.getElementById("wo-meta");
    if (!meta) return;

    var API_LIST = meta.dataset.apiList;
    var API_BASE = meta.dataset.apiBase;
    var ADD_URL = meta.dataset.addUrl;
    var DEFAULT_PAGE_SIZE = parseInt(meta.dataset.pageSize || "25", 10);

    // ── Centralized frontend state ──────────────────────────────
    var state = {
        currentPage: 1,
        pageSize: DEFAULT_PAGE_SIZE,
        searchTitle: "",
        searchCode: "",
        totalRecords: 0,
        totalPages: 0,
        workOrders: [], // Array: current page records only
        workOrderMap: null, // Map: id → record (O(1) lookup)
        workOrderCodes: null, // Set: track codes on current page
    };

    // ── Cached DOM elements ────────────────────────────────────
    var els = {
        tbody: document.getElementById("wo-tbody"),
        searchBtn: document.getElementById("wo-search-btn"),
        resetBtn: document.getElementById("wo-reset-btn"),
        addBtn: document.getElementById("wo-add-btn"),
        searchTitle: document.getElementById("wo-search-title"),
        searchCode: document.getElementById("wo-search-code"),
        pageSize: document.getElementById("wo-page-size"),
        prevPage: document.getElementById("wo-prev-page"),
        nextPage: document.getElementById("wo-next-page"),
        pageInfo: document.getElementById("wo-pagination-info"),
        pageNumbers: document.getElementById("wo-page-numbers"),
        errorBox: document.getElementById("wo-error"),
    };

    function qs(params) {
        var parts = [];
        Object.keys(params).forEach(function (k) {
            if (
                params[k] !== undefined &&
                params[k] !== null &&
                params[k] !== ""
            ) {
                parts.push(
                    encodeURIComponent(k) + "=" + encodeURIComponent(params[k]),
                );
            }
        });
        return parts.join("&");
    }

    function buildQueryString() {
        return qs({
            search_title: state.searchTitle,
            search_code: state.searchCode,
            page: state.currentPage,
            page_size: state.pageSize,
        });
    }

    function fetchWorkOrders() {
        els.errorBox.hidden = true;
        els.tbody.innerHTML =
            '<tr><td colspan="11" class="text-center pm-empty">' +
            '<i class="fas fa-spinner fa-pulse me-2"></i> Loading...' +
            "</td></tr>";

        return fetch(API_LIST + "?" + buildQueryString(), {
            credentials: "same-origin",
        })
            .then(function (res) {
                return res.json().then(function (data) {
                    return { ok: res.ok, data: data };
                });
            })
            .then(function (result) {
                if (!result.ok || !result.data.success) {
                    throw new Error(
                        result.data.error || "Failed to load work orders",
                    );
                }
                return result.data;
            })
            .then(function (payload) {
                renderWorkOrders(payload);
            })
            .catch(function (err) {
                showError(err.message || "Something went wrong.");
            });
    }

    function renderWorkOrders(payload) {
        var docs = payload.data || [];
        var pag = payload.pagination || {};

        // Array: store only current page records
        state.workOrders = docs;
        state.totalRecords = pag.total || 0;
        state.totalPages = pag.total_pages || 0;

        // Map: O(1) lookup by id
        state.workOrderMap = new Map();
        docs.forEach(function (wo) {
            state.workOrderMap.set(wo.id, wo);
        });

        // Set: O(1) code existence check
        state.workOrderCodes = new Set();
        docs.forEach(function (wo) {
            state.workOrderCodes.add(wo.workorder_code);
        });

        renderTable();
        renderPagination();
    }

    function escapeHtml(text) {
        var div = document.createElement("div");
        div.textContent = text == null ? "" : String(text);
        return div.innerHTML;
    }

    function renderRow(wo) {
        var tr = document.createElement("tr");
        tr.setAttribute("data-id", wo.id);

        tr.innerHTML =
            "<td>" +
            escapeHtml(wo.workorder_title) +
            "</td>" +
            "<td>" +
            escapeHtml(wo.workorder_code) +
            "</td>" +
            "<td>" +
            escapeHtml(wo.part) +
            "</td>" +
            "<td class='text-center'>" +
            "<button type='button' class='btn btn-sm wo-action-btn wo-action-edit' " +
            "title='Edit' data-action='edit' data-id='" +
            escapeHtml(wo.id) +
            "'><i class='fas fa-edit'></i></button>" +
            "<button type='button' class='btn btn-sm wo-action-btn wo-action-delete' " +
            "title='Delete' data-action='delete' data-id='" +
            escapeHtml(wo.id) +
            "'><i class='fas fa-trash'></i></button>" +
            "</td>";
        return tr;
    }

    function renderTable() {
        if (!els.tbody) return;
        els.tbody.innerHTML = "";
        if (!state.workOrders.length) {
            els.tbody.innerHTML =
                "<tr><td colspan='4' class='text-center pm-empty'>" +
                "<i class='fas fa-inbox me-2'></i> No work orders found." +
                "</td></tr>";
            return;
        }

        var fragment = document.createDocumentFragment();
        state.workOrders.forEach(function (wo) {
            var tr = renderRow(wo);
            // Set color swatch background via DOM (CSP-safe, no inline style attr)
            var swatch = tr.querySelector("[data-wo-color]");
            if (swatch) {
                swatch.style.backgroundColor = wo.workorder_color || "#2196F3";
            }
            fragment.appendChild(tr);
        });
        els.tbody.appendChild(fragment);
    }

    function renderPagination() {
        if (!els.pageInfo || !els.pageNumbers) return;
        var startIdx =
            state.totalRecords === 0
                ? 0
                : (state.currentPage - 1) * state.pageSize + 1;
        var endIdx = Math.min(
            state.currentPage * state.pageSize,
            state.totalRecords,
        );
        els.pageInfo.textContent =
            state.totalRecords === 0
                ? "0 - 0 of 0"
                : startIdx + " - " + endIdx + " of " + state.totalRecords;

        els.prevPage.disabled = state.currentPage <= 1;
        els.nextPage.disabled = state.currentPage >= state.totalPages;

        renderPageNumbers();
    }

    function renderPageNumbers() {
        if (!els.pageNumbers) return;
        els.pageNumbers.innerHTML = "";
        var total = state.totalPages;
        if (total <= 0) total = 1;

        var visible = 5;
        var start = Math.max(1, state.currentPage - Math.floor(visible / 2));
        var end = Math.min(total, start + visible - 1);
        if (end - start < visible - 1) {
            start = Math.max(1, end - visible + 1);
        }

        var frag = document.createDocumentFragment();
        for (var i = start; i <= end; i++) {
            var span = document.createElement("span");
            span.className =
                "wo-page-num btn btn-sm " +
                (i === state.currentPage
                    ? "btn-primary"
                    : "btn-outline-secondary");
            span.textContent = i;
            if (i === state.currentPage) {
                span.classList.add("active");
            }
            span.addEventListener("click", function () {
                state.currentPage = parseInt(this.textContent, 10);
                fetchWorkOrders();
            });
            frag.appendChild(span);
        }
        els.pageNumbers.appendChild(frag);
    }

    function showError(msg) {
        if (!els.errorBox) return;
        els.errorBox.textContent = msg;
        els.errorBox.hidden = false;
        els.tbody.innerHTML =
            "<tr><td colspan='11' class='text-center pm-empty'>" +
            "<i class='fas fa-exclamation-circle me-2'></i> " +
            escapeHtml(msg) +
            "</td></tr>";
    }

    function showSwal(ok, title, text) {
        if (typeof Swal !== "undefined") {
            Swal.fire({
                icon: ok ? "success" : "error",
                title: title,
                text: text,
                confirmButtonColor: ok ? "#198754" : "#dc3545",
            });
        } else {
            window.alert(text);
        }
    }

    // ── Event handlers ─────────────────────────────────────────
    function handleSearch() {
        state.searchTitle = els.searchTitle.value.trim();
        state.searchCode = els.searchCode.value.trim();
        state.currentPage = 1; // reset to first page on new search
        fetchWorkOrders();
    }

    function handleReset() {
        els.searchTitle.value = "";
        els.searchCode.value = "";
        state.searchTitle = "";
        state.searchCode = "";
        state.currentPage = 1;
        fetchWorkOrders();
    }

    function handleAdd() {
        window.location.href = ADD_URL;
    }

    function handleDelete(id) {
        var wo = state.workOrderMap.get(id); // O(1)
        if (!wo) {
            showSwal(false, "Error", "Work order not found in current view.");
            return;
        }

        if (typeof Swal === "undefined") {
            if (!window.confirm("Delete work order " + wo.workorder_code + "?"))
                return;
            performDelete(id);
            return;
        }

        Swal.fire({
            title: "Delete WorkOrder?",
            text: "Workorder Code: " + wo.workorder_code,
            icon: "warning",
            showCancelButton: true,
            confirmButtonText: "Yes, delete",
            cancelButtonText: "Cancel",
            confirmButtonColor: "#dc3545",
            cancelButtonColor: "#6c757d",
        }).then(function (result) {
            if (result.isConfirmed) {
                performDelete(id);
            }
        });
    }

    function performDelete(id) {
        var deleteUrl = API_BASE + id + "/delete/";
        fetch(deleteUrl, {
            method: "POST",
            credentials: "same-origin",
            headers: { "X-CSRFToken": getCSRFToken() },
        })
            .then(function (res) {
                return res.json().then(function (data) {
                    return { ok: res.ok, data: data };
                });
            })
            .then(function (result) {
                if (!result.ok || !result.data.success) {
                    showSwal(
                        false,
                        "Error",
                        result.data.error || "Delete failed.",
                    );
                    return;
                }
                showSwal(
                    true,
                    "Deleted",
                    result.data.message || "Work order deleted.",
                );
                fetchWorkOrders();
            })
            .catch(function () {
                showSwal(false, "Error", "Something went wrong.");
            });
    }

    // ── Event delegation on tbody ─────────────────────────────
    if (els.tbody) {
        els.tbody.addEventListener("click", function (e) {
            var btn = e.target.closest("button[data-action]");
            if (!btn) return;

            var action = btn.getAttribute("data-action");
            var id = btn.getAttribute("data-id");
            var wo = state.workOrderMap.get(id); // O(1)

            if (action === "edit" && wo) {
                window.location.href =
                    API_BASE.replace("/api/workorders/", "/workorder/") +
                    id +
                    "/edit/";
            } else if (action === "delete") {
                handleDelete(id);
            }
        });
    }

    // ── Bind controls ──────────────────────────────────────────
    if (els.searchBtn) {
        els.searchBtn.addEventListener("click", handleSearch);
    }
    if (els.resetBtn) {
        els.resetBtn.addEventListener("click", handleReset);
    }
    if (els.addBtn) {
        els.addBtn.addEventListener("click", handleAdd);
    }
    if (els.pageSize) {
        els.pageSize.addEventListener("change", function () {
            state.pageSize = parseInt(this.value, 10);
            state.currentPage = 1;
            fetchWorkOrders();
        });
    }
    if (els.prevPage) {
        els.prevPage.addEventListener("click", function () {
            if (state.currentPage > 1) {
                state.currentPage -= 1;
                fetchWorkOrders();
            }
        });
    }
    if (els.nextPage) {
        els.nextPage.addEventListener("click", function () {
            if (state.currentPage < state.totalPages) {
                state.currentPage += 1;
                fetchWorkOrders();
            }
        });
    }

    // Enter key on search inputs
    if (els.searchTitle) {
        els.searchTitle.addEventListener("keypress", function (e) {
            if (e.key === "Enter") handleSearch();
        });
    }
    if (els.searchCode) {
        els.searchCode.addEventListener("keypress", function (e) {
            if (e.key === "Enter") handleSearch();
        });
    }

    // Initial load
    fetchWorkOrders();
})();
