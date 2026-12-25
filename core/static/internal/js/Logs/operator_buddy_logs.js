(function () {
    "use strict";

    function levelBadgeNode(lv) {
        var cls = "bg-secondary";
        if (lv === "SUCCESS") cls = "bg-success";
        else if (lv === "ERROR") cls = "bg-danger";
        else if (lv === "WARNING") cls = "bg-warning";
        else if (lv === "INFO") cls = "bg-info";
        var span = document.createElement("span");
        span.className = "badge " + cls;
        span.textContent = lv || "UNKNOWN";
        return span;
    }

    function setText(id, value) {
        var el = document.getElementById(id);
        if (el) el.textContent = value;
    }

    function init() {
        var cfg = document.getElementById("logsPage");
        if (!cfg) return;

        var tableId = cfg.getAttribute("data-logs-table") || "operatorBuddyLogsTable";
        var url = cfg.getAttribute("data-logs-url") || "";
        var form = document.getElementById("logFilterForm");
        var tableEl = document.getElementById(tableId);
        if (!form || !tableEl || !url) return;

        var emptyMsg = document.getElementById("emptyMsg");
        var tableWrap = document.getElementById("logsTableWrap");
        var resetBtn = document.getElementById("resetFilter");
        var applyBtn = document.getElementById("applyFilter");
        var moduleSelect = form.elements.module;

        var defaultStart = form.elements.start_date.value;
        var defaultEnd = form.elements.end_date.value;

        var dt = null;
        var isInitialLoad = true;

        function cell(text, className) {
            var td = document.createElement("td");
            if (className) td.className = className;
            var str = text === null || text === undefined ? "-" : String(text);
            td.textContent = str;
            if (str.length > 80) {
                td.title = str;
                td.style.cursor = "help";
                td.setAttribute("data-full", str);
                td.addEventListener("click", function () {
                    if (td.classList.contains("expanded")) {
                        td.textContent = str.slice(0, 80) + "…";
                        td.classList.remove("expanded");
                    } else {
                        td.textContent = td.getAttribute("data-full");
                        td.classList.add("expanded");
                    }
                });
            }
            return td;
        }

        function buildRow(log) {
            var tr = document.createElement("tr");
            var levelTd = document.createElement("td");
            levelTd.appendChild(levelBadgeNode(log.level_name));
            tr.appendChild(cell(log.timestamp_display));
            tr.appendChild(cell(log.module));
            tr.appendChild(cell(log.method));
            tr.appendChild(levelTd);
            tr.appendChild(cell(log.plant_code));
            tr.appendChild(cell(log.ip_address));
            tr.appendChild(cell(log.message, "log-message"));
            tr.appendChild(cell(log.path, "log-path"));
            return tr;
        }

        function updateSummary(rows) {
            var error = 0,
                warning = 0,
                info = 0,
                success = 0;
            rows.forEach(function (r) {
                if (r.level_name === "ERROR") error++;
                else if (r.level_name === "WARNING") warning++;
                else if (r.level_name === "INFO") info++;
                else if (r.level_name === "SUCCESS") success++;
            });
            setText("statTotal", rows.length);
            setText("statError", error);
            setText("statWarning", warning);
            setText("statInfo", info);
            setText("statSuccess", success);
        }

        function setEmpty(isEmpty) {
            if (emptyMsg) emptyMsg.classList.toggle("is-active", isEmpty);
            if (tableWrap) tableWrap.classList.toggle("is-empty", isEmpty);
        }

        function initDataTable(logs) {
            if (typeof $ === "undefined" || !$.fn.DataTable) {
                console.warn("DataTables not ready, retrying...");
                setTimeout(function () {
                    initDataTable(logs);
                }, 100);
                return;
            }

            try {
                if (dt) {
                    dt.clear();
                    dt.rows.add(logs);
                    dt.draw();
                    return;
                }

                var columns = [
                    { data: "timestamp_display", title: "Timestamp" },
                    { data: "module", title: "Module" },
                    { data: "method", title: "Method" },
                    {
                        data: "level_name",
                        title: "Level",
                        render: function (data) {
                            var cls = "bg-secondary";
                            if (data === "SUCCESS") cls = "bg-success";
                            else if (data === "ERROR") cls = "bg-danger";
                            else if (data === "WARNING")
                                cls = "bg-warning";
                            else if (data === "INFO") cls = "bg-info";
                            return (
                                '<span class="badge ' +
                                cls +
                                '">' +
                                (data || "UNKNOWN") +
                                "</span>"
                            );
                        },
                    },
                    { data: "plant_code", title: "Plant Code" },
                    { data: "ip_address", title: "IP Address" },
                    {
                        data: "message",
                        title: "Message",
                        className: "log-message",
                    },
                    {
                        data: "path",
                        title: "Path",
                        className: "log-path",
                    },
                ];

                dt = $(tableEl).DataTable({
                    data: logs,
                    columns: columns,
                    scrollX: true,
                    scrollCollapse: true,
                    pageLength: 25,
                    lengthMenu: [
                        [10, 25, 50, 100],
                        [10, 25, 50, 100],
                    ],
                    paging: true,
                    searching: true,
                    ordering: true,
                    order: [[0, 'desc']],
                    info: true,
                    autoWidth: false,
                    responsive: false,
                    language: {
                        search: "_INPUT_",
                        searchPlaceholder: "Search...",
                        lengthMenu: "_MENU_ records per page",
                        info: "Showing _START_ to _END_ of _TOTAL_ entries",
                        paginate: {
                            first: "First",
                            last: "Last",
                            next: "Next",
                            previous: "Previous",
                        },
                    },
                    dom:
                        '<"row"<"col-sm-12 col-md-6"l><"col-sm-12 col-md-6"f>>' +
                        '<"row"<"col-sm-12"tr>>' +
                        '<"row"<"col-sm-12 col-md-5"i><"col-sm-12 col-md-7"p>>',
                    initComplete: function () {
                        var api = this.api();
                        api.columns.adjust();
                    },
                    drawCallback: function () {
                        try {
                            var api = this.api();
                            api.columns.adjust();
                            if (api && typeof api.rows === "function") {
                                var data = api.rows({ search: "applied" }).data().toArray();
                                updateSummary(data);
                                setEmpty(data.length === 0);
                            }
                        } catch (e) {
                            console.warn("drawCallback error:", e);
                        }
                    },
                });

                setEmpty(logs.length === 0);
            } catch (err) {
                console.error("DataTable initialization failed:", err);
                setEmpty(true);
                if (!isInitialLoad) {
                    window.alert("Unable to load logs. Please try again.");
                }
            }
        }

        function updateModuleOptions(modules) {
            if (!moduleSelect || !Array.isArray(modules)) return;
            var selected = moduleSelect.value;
            moduleSelect.innerHTML = '<option value="">All modules</option>';
            modules
                .map(function (module) {
                    return String(module || "").trim();
                })
                .filter(Boolean)
                .filter(function (module, index, list) {
                    return list.indexOf(module) === index;
                })
                .sort(function (a, b) {
                    return a.localeCompare(b);
                })
                .forEach(function (module) {
                    var option = document.createElement("option");
                    option.value = module;
                    option.textContent = module;
                    moduleSelect.appendChild(option);
                });
            if (
                Array.from(moduleSelect.options).some(function (option) {
                    return option.value === selected;
                })
            ) {
                moduleSelect.value = selected;
            } else {
                moduleSelect.value = "";
            }
        }

        function currentParams() {
            var params = new URLSearchParams();
            params.append("ajax", "1");
            new FormData(form).forEach(function (value, key) {
                if (key) params.append(key, value);
            });
            return params;
        }

        function applyFilter() {
            var start = form.elements.start_date.value;
            var end = form.elements.end_date.value;
            if (start && end && start > end) {
                window.alert(
                    "The 'From' date and time cannot be after the 'To' date and time.",
                );
                return;
            }

            if (applyBtn) {
                applyBtn.disabled = true;
                applyBtn.textContent = "Loading...";
            }
            var separator = url.indexOf("?") === -1 ? "?" : "&";
            var fetchUrl = url + separator + currentParams().toString();
            console.log("Fetching URL:", fetchUrl);
            fetch(fetchUrl, {
                headers: { Accept: "application/json" },
                credentials: "same-origin"
            })
                .then(function (response) {
                    console.log("Response status:", response.status, response.statusText);
                    console.log("Response headers:", [...response.headers.entries()]);
                    if (response.redirected) {
                        console.error("Request was redirected to:", response.url);
                        throw new Error("Session expired - redirected to login");
                    }
                    if (!response.ok)
                        throw new Error("HTTP " + response.status + " " + response.statusText);
                    var contentType = response.headers.get("content-type");
                    if (contentType && !contentType.includes("application/json")) {
                        return response.text().then(function (text) {
                            console.error("Non-JSON response:", text.substring(0, 500));
                            throw new Error("Server returned non-JSON response (check console)");
                        });
                    }
                    return response.json();
                })
                .then(function (resp) {
                    console.log("API Response:", resp);
                    if (resp && resp.status === "success" && Array.isArray(resp.logs)) {
                        initDataTable(resp.logs);
                        updateModuleOptions(resp.modules);
                    } else if (resp && resp.status === "error") {
                        console.error("API Error:", resp.error);
                        throw new Error(resp.error || "Unknown error");
                    } else {
                        console.warn("Unexpected response format:", resp);
                        if (resp && Array.isArray(resp.logs)) {
                            initDataTable(resp.logs);
                            updateModuleOptions(resp.modules || []);
                        } else {
                            initDataTable([]);
                            updateModuleOptions([]);
                        }
                    }
                })
                .catch(function (err) {
                    console.error("Fetch error:", err);
                    var tbody = tableEl.querySelector("tbody");
                    if (tbody && isInitialLoad) {
                        tbody.innerHTML = '<tr><td colspan="8" class="text-center text-danger">Error loading logs: ' + (err.message || err) + '. <button class="btn btn-sm btn-link" onclick="location.reload()">Retry</button></td></tr>';
                    }
                    if (!isInitialLoad) {
                        window.alert("Unable to load logs: " + (err.message || err));
                    } else {
                        console.warn("Initial log load failed, will retry on filter");
                        setTimeout(function () {
                            if (isInitialLoad) {
                                console.log("Retrying initial load...");
                                applyFilter();
                            }
                        }, 500);
                    }
                })
                .finally(function () {
                    isInitialLoad = false;
                    if (applyBtn) {
                        applyBtn.disabled = false;
                        applyBtn.textContent = "Apply filters";
                    }
                });
        }

        form.addEventListener("submit", function (event) {
            event.preventDefault();
            applyFilter();
        });

        if (resetBtn) {
            resetBtn.addEventListener("click", function () {
                form.elements.start_date.value = defaultStart;
                form.elements.end_date.value = defaultEnd;
                form.elements.level.value = "ALL";
                form.elements.module.value = "";
                form.elements.search.value = "";
                applyFilter();
            });
        }

        applyFilter();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();