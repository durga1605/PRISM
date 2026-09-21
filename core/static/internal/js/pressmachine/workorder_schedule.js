(function () {
    "use strict";

    var meta = document.getElementById("wos-meta");
    if (!meta) return;

    var API_LIST = meta.dataset.apiList;
    var API_BASE = meta.dataset.apiBase;
    var ADD_URL = meta.dataset.addUrl;
    var DEFAULT_PAGE_SIZE = parseInt(meta.dataset.pageSize || "25", 10);

    var state = {
        currentPage: 1,
        pageSize: DEFAULT_PAGE_SIZE,
        searchTitle: "",
        searchCode: "",
        totalRecords: 0,
        totalPages: 0,
        workOrders: [],
        workOrderMap: null,
        workOrderCodes: null,
        machines: [],
        selectedMachineId: null,
        filteredByMachine: [],
    };

    var els = {
        tbody: document.getElementById("wos-tbody"),
        searchBtn: document.getElementById("wos-search-btn"),
        resetBtn: document.getElementById("wos-reset-btn"),
        addBtn: document.getElementById("wos-add-mapping-btn"),
        startDate: document.getElementById("wos-start-date"),
        endDate: document.getElementById("wos-end-date"),
        machineGroup: document.getElementById("wos-machine-group"),
        pageSize: document.getElementById("wos-page-size"),
        prevPage: document.getElementById("wos-prev-page"),
        nextPage: document.getElementById("wos-next-page"),
        pageInfo: document.getElementById("wos-pagination-info"),
        pageNumbers: document.getElementById("wos-page-numbers"),
        errorBox: document.getElementById("wos-error"),
        retryBtn: document.getElementById("wos-retry-btn"),

        machineList: document.getElementById("wos-machine-list"),
        machineCount: document.getElementById("wos-machine-count"),
        selectedMachineLabel: document.getElementById("wos-selected-machine"),
        scheduleMeta: document.getElementById("wos-schedule-meta"),
        scheduleTable: document.getElementById("wos-schedule-table"),
        loadingState: document.getElementById("wos-loading-state"),
        emptyState: document.getElementById("wos-empty-state"),
        errorState: document.getElementById("wos-error-state"),
        errorTitle: document.querySelector("#wos-error-state .wos-error-title"),
        errorText: document.querySelector("#wos-error-state .wos-error-text"),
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

    function escapeHtml(text) {
        var div = document.createElement("div");
        div.textContent = text == null ? "" : String(text);
        return div.innerHTML;
    }

    function fmtDate(value) {
        if (!value) return "-";
        try {
            var d = new Date(value);
            if (isNaN(d.getTime())) {
                var s = String(value);
                return s.length >= 10 ? s.substring(0, 10) : s;
            }
            var dd = String(d.getDate()).padStart(2, "0");
            var mm = String(d.getMonth() + 1).padStart(2, "0");
            var yyyy = d.getFullYear();
            return dd + "-" + mm + "-" + yyyy;
        } catch (e) {
            return "-";
        }
    }

    function deriveStatus(wo) {
        var qty = Number(wo.quantity) || 0;
        var cavity = Number(wo.cavity) || 0;
        if (qty === 0 && cavity === 0) return "pending";
        if (wo.is_interlock && qty > 0) return "progress";
        if (cavity > 0 && qty > 0 && !wo.is_secondary_operation)
            return "completed";
        if (qty > 0) return "progress";
        return "pending";
    }

    function statusLabel(key) {
        return (
            {
                pending: "Pending",
                progress: "In Progress",
                completed: "Completed",
                cancelled: "Cancelled",
            }[key] || "Pending"
        );
    }

    function machineKey(wo) {
        return (wo.operation || "Default").toString().trim() || "Default";
    }

    function buildMachineList(docs) {
        var map = new Map();
        docs.forEach(function (wo) {
            var key = machineKey(wo);
            if (!map.has(key)) {
                map.set(key, { id: key, name: key, count: 0 });
            }
            map.get(key).count += 1;
        });
        var list = Array.from(map.values());
        list.sort(function (a, b) {
            return a.name.localeCompare(b.name);
        });
        return list;
    }

    function showView(name) {
        if (els.loadingState) els.loadingState.hidden = name !== "loading";
        if (els.emptyState) els.emptyState.hidden = name !== "empty";
        if (els.errorState) els.errorState.hidden = name !== "error";
        if (els.scheduleTable) els.scheduleTable.hidden = name !== "data";
    }

    function fetchWorkOrders() {
        if (els.errorBox) els.errorBox.hidden = true;
        showView("loading");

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

        state.workOrders = docs;
        state.totalRecords = pag.total || 0;
        state.totalPages = pag.total_pages || 0;

        state.workOrderMap = new Map();
        docs.forEach(function (wo) {
            state.workOrderMap.set(wo.id, wo);
        });

        state.workOrderCodes = new Set();
        docs.forEach(function (wo) {
            state.workOrderCodes.add(wo.workorder_code);
        });

        state.machines = buildMachineList(docs);
        if (
            !state.selectedMachineId ||
            !state.machines.some(function (m) {
                return m.id === state.selectedMachineId;
            })
        ) {
            state.selectedMachineId = state.machines.length
                ? state.machines[0].id
                : null;
        }

        renderMachineList();
        if (state.selectedMachineId && els.selectedMachineLabel) {
            var m = state.machines.find(function (x) {
                return x.id === state.selectedMachineId;
            });
            els.selectedMachineLabel.textContent = m ? m.name : "Default";
        }

        renderScheduleRows();
        renderPagination();
    }

    function renderMachineList() {
        if (!els.machineList) return;
        els.machineList.innerHTML = "";
        if (!state.machines.length) {
            els.machineList.innerHTML =
                '<li class="wos-empty-state wos-empty-state--inline">' +
                '<p class="wos-empty-text">No machines yet.</p></li>';
            if (els.machineCount) els.machineCount.textContent = "0";
            return;
        }
        var frag = document.createDocumentFragment();
        state.machines.forEach(function (m) {
            var li = document.createElement("li");
            li.className = "wos-machine-item";
            li.setAttribute("role", "option");
            li.setAttribute("tabindex", "0");
            li.dataset.machineId = m.id;
            li.innerHTML =
                '<span class="wos-machine-icon"><i class="fas fa-cog"></i></span>' +
                '<span class="wos-machine-name">' +
                escapeHtml(m.name) +
                "</span>" +
                '<span class="wos-machine-meta">' +
                m.count +
                "</span>";
            frag.appendChild(li);
        });
        els.machineList.appendChild(frag);
        if (els.machineCount) {
            els.machineCount.textContent = String(state.machines.length);
        }
        applyActiveMachine();
    }

    function applyActiveMachine() {
        if (!els.machineList) return;
        var items = els.machineList.querySelectorAll(".wos-machine-item");
        items.forEach(function (it) {
            if (it.dataset.machineId === state.selectedMachineId) {
                it.classList.add("active");
            } else {
                it.classList.remove("active");
            }
        });
    }

    function selectMachine(id) {
        state.selectedMachineId = id;
        applyActiveMachine();
        var machine = state.machines.find(function (m) {
            return m.id === id;
        });
        if (els.selectedMachineLabel) {
            els.selectedMachineLabel.textContent = machine
                ? machine.name
                : "Default";
        }
        renderScheduleRows();
    }

    function renderScheduleRows() {
        if (!els.tbody) return;
        var machine = state.selectedMachineId;
        state.filteredByMachine = machine
            ? state.workOrders.filter(function (wo) {
                  return machineKey(wo) === machine;
              })
            : state.workOrders.slice();

        if (els.scheduleMeta) {
            els.scheduleMeta.textContent =
                state.filteredByMachine.length +
                " record" +
                (state.filteredByMachine.length === 1 ? "" : "s");
        }

        els.tbody.innerHTML = "";

        if (!state.filteredByMachine.length) {
            showView("empty");
            return;
        }

        var frag = document.createDocumentFragment();
        state.filteredByMachine.forEach(function (wo, idx) {
            frag.appendChild(renderRow(wo, idx));
        });
        els.tbody.appendChild(frag);
        showView("data");
    }

    function renderRow(wo, idx) {
        var tr = document.createElement("tr");
        tr.setAttribute("data-id", wo.id);

        var statusKey = deriveStatus(wo);
        var plannedAt = wo.created_at || wo.updated_at || "";
        var plannedQty = wo.quantity != null ? wo.quantity : 0;
        var actualQty = wo.cavity != null ? wo.cavity : 0;
        var seq = idx + 1;

        tr.innerHTML =
            "<td>" +
            "<div class='d-flex align-items-center gap-2'>" +
            "<span class='wo-color-swatch' data-wo-color=''></span>" +
            "<span class='fw-semibold'>" +
            escapeHtml(wo.workorder_code || wo.workorder_title) +
            "</span>" +
            "</div>" +
            "<div class='wos-title-subtext'>" +
            escapeHtml(wo.workorder_title) +
            "</div>" +
            "</td>" +
            "<td>" +
            escapeHtml(wo.operation || "-") +
            "</td>" +
            "<td>" +
            escapeHtml(fmtDate(plannedAt)) +
            "</td>" +
            "<td class='text-center'>" +
            escapeHtml(plannedQty) +
            "</td>" +
            "<td class='text-center'>" +
            escapeHtml(actualQty) +
            "</td>" +
            "<td><span class='wos-status wos-status--" +
            statusKey +
            "'>" +
            escapeHtml(statusLabel(statusKey)) +
            "</span></td>" +
            "<td class='text-center'>" +
            escapeHtml(seq) +
            "</td>" +
            "<td class='text-center'>" +
            "<button type='button' class='btn btn-sm wo-action-btn wo-action-edit me-1' " +
            "title='Edit' data-action='edit' data-id='" +
            escapeHtml(wo.id) +
            "'>" +
            "<i class='fas fa-edit'></i></button>" +
            "<button type='button' class='btn btn-sm wo-action-btn wo-action-delete' " +
            "title='Delete' data-action='delete' data-id='" +
            escapeHtml(wo.id) +
            "'>" +
            "<i class='fas fa-trash'></i></button>" +
            "</td>";

        var swatch = tr.querySelector("[data-wo-color]");
        if (swatch) {
            swatch.style.backgroundColor = wo.workorder_color || "#2196F3";
        }
        return tr;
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
                "wos-page-num btn btn-sm " +
                (i === state.currentPage
                    ? "btn-primary"
                    : "btn-outline-secondary");
            span.textContent = i;
            if (i === state.currentPage) span.classList.add("active");
            span.addEventListener("click", function () {
                state.currentPage = parseInt(this.textContent, 10);
                fetchWorkOrders();
            });
            frag.appendChild(span);
        }
        els.pageNumbers.appendChild(frag);
    }

    function showError(msg) {
        if (els.errorBox) {
            els.errorBox.textContent = msg;
            els.errorBox.hidden = false;
        }
        if (els.errorTitle)
            els.errorTitle.textContent = "Unable to load Work Order Schedule";
        if (els.errorText)
            els.errorText.textContent = msg || "Please try again.";
        showView("error");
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

    function handleReset() {
        if (els.startDate) els.startDate.value = "";
        if (els.endDate) els.endDate.value = "";
        if (els.machineGroup) els.machineGroup.value = "default";
        state.searchTitle = "";
        state.searchCode = "";
        state.currentPage = 1;
        fetchWorkOrders();
    }

    function handleAdd() {
        window.location.href = ADD_URL;
    }

    function handleDelete(id) {
        var wo = state.workOrderMap.get(id);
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
            title: "Delete Schedule Row?",
            text: "Workorder Code: " + wo.workorder_code,
            icon: "warning",
            showCancelButton: true,
            confirmButtonText: "Yes, delete",
            cancelButtonText: "Cancel",
            confirmButtonColor: "#dc3545",
            cancelButtonColor: "#6c757d",
        }).then(function (result) {
            if (result.isConfirmed) performDelete(id);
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
                    result.data.message || "Schedule row deleted.",
                );
                fetchWorkOrders();
            })
            .catch(function () {
                showSwal(false, "Error", "Something went wrong.");
            });
    }

    if (els.tbody) {
        els.tbody.addEventListener("click", function (e) {
            var btn = e.target.closest("button[data-action]");
            if (!btn) return;
            var action = btn.getAttribute("data-action");
            var id = btn.getAttribute("data-id");
            var wo = state.workOrderMap.get(id);
            if (action === "edit" && wo) {
                window.location.href =
                    "/pressmachine/workorder-schedule/" + id + "/edit/";
            } else if (action === "delete") {
                handleDelete(id);
            }
        });
    }

    if (els.machineList) {
        els.machineList.addEventListener("click", function (e) {
            var item = e.target.closest(".wos-machine-item");
            if (!item) return;
            selectMachine(item.dataset.machineId);
        });
        els.machineList.addEventListener("keydown", function (e) {
            var item = e.target.closest(".wos-machine-item");
            if (!item) return;
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                selectMachine(item.dataset.machineId);
            }
        });
    }

    if (els.searchBtn)
        els.searchBtn.addEventListener("click", function () {
            state.currentPage = 1;
            fetchWorkOrders();
        });
    if (els.resetBtn) els.resetBtn.addEventListener("click", handleReset);
    if (els.addBtn) els.addBtn.addEventListener("click", handleAdd);
    if (els.retryBtn)
        els.retryBtn.addEventListener("click", function () {
            fetchWorkOrders();
        });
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

    fetchWorkOrders();
})();
