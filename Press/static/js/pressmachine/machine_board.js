/**
 * Machine Board — date-scoped machine status cards
 */
(function () {
    "use strict";

    const POLL_INTERVAL = 30000;
    console.debug("[MachineBoard] init start");
    const meta = document.getElementById("mb-meta");
    if (!meta) {
        console.debug("[MachineBoard] init aborted: mb-meta missing");
        return;
    }

    const API = meta.dataset.apiUrl;

    const dateInput = document.getElementById("mb-date");
    const machineSel = document.getElementById("mb-machine");
    const shiftSel = document.getElementById("mb-shift");
    const searchInput = document.getElementById("mb-search");
    const errorEl = document.getElementById("mb-error");
    const grid = document.getElementById("mb-grid");
    let allMachines = [];
    const charts = {};

    function fillShiftSelect(shiftOptions, selected) {
        if (!shiftSel || !shiftOptions || !shiftOptions.length) return;
        const cur = selected != null ? selected : shiftSel.value;
        shiftSel.innerHTML = "";
        shiftOptions.forEach(function (s) {
            const o = document.createElement("option");
            o.value = s.name;
            o.textContent = s.label || s.name;
            if (s.name === cur) o.selected = true;
            shiftSel.appendChild(o);
        });
        if (!shiftSel.value) shiftSel.value = "ALL";
    }

    function fillMachineSelect(options, selected) {
        if (!machineSel) return;
        const cur =
            selected != null && selected !== undefined
                ? selected
                : machineSel.value;
        machineSel.innerHTML = '<option value="">All</option>';
        (options || []).forEach(function (v) {
            if (!v) return;
            const o = document.createElement("option");
            o.value = v;
            o.textContent = v;
            if (v === cur) o.selected = true;
            machineSel.appendChild(o);
        });
    }

    function showError(msg) {
        if (!msg) {
            errorEl.classList.add("d-none");
            errorEl.textContent = "";
            return;
        }
        errorEl.textContent = msg;
        errorEl.classList.remove("d-none");
    }

    function handleApiError(status) {
        console.debug("[MachineBoard] handleApiError:", status);
        if (status === 401) {
            window.location.replace("/");
        }
    }

    function statusFilter() {
        const el = document.querySelector('input[name="mb-status"]:checked');
        return el ? el.value : "All";
    }

    function destroyCharts() {
        Object.keys(charts).forEach(function (k) {
            if (charts[k]) charts[k].destroy();
            delete charts[k];
        });
    }

    function renderDonut(elId, donut) {
        const data = [
            {
                name: "Running",
                y: Number(donut.running) || 0,
                color: "#22c55e",
            },
            { name: "Idle", y: Number(donut.idle) || 0, color: "#eab308" },
            {
                name: "Downtime",
                y: Number(donut.interlock) || 0,
                color: "#ef4444",
            },
        ];

        charts[elId] = Highcharts.chart(elId, {
            chart: {
                type: "pie",
                backgroundColor: "transparent",
                height: 96,
                margin: [0, 0, 0, 0],
                spacing: [0, 0, 0, 0],
            },
            title: { text: null },
            credits: { enabled: false },
            tooltip: {
                pointFormat:
                    "<b>{point.y:.0f} min</b> ({point.percentage:.0f}%)",
            },
            plotOptions: {
                pie: {
                    innerSize: "58%",
                    dataLabels: { enabled: false },
                    borderWidth: 0,
                    size: "100%",
                },
            },
            series: [{ name: "Time", data: data }],
        });
    }

    function qtyLine(current, target, label) {
        const c = Number(current) || 0;
        const t = Number(target) || 0;
        return c + "/" + t + " - " + label;
    }

    function cardHtml(m, idx) {
        const status = String(m.status || "Offline").toUpperCase();
        const statusClass = status.charAt(0) + status.slice(1).toLowerCase();
        const machineIdHtml = m.machine_id
            ? '<div class="mb-row"><i class="fas fa-industry"></i><span>' +
              m.machine_id +
              "</span></div>"
            : "";
        const interlockDuration =
            status === "INTERLOCK" && m.interlock_duration
                ? '<span class="mb-interlock-badge">INTERLOCK<br>Duration: ' +
                  m.interlock_duration +
                  "</span>"
                : "";
        const partHtml =
            m.part_number && m.part_number !== "—"
                ? 'Part Number (<span class="mb-part">' +
                  m.part_number +
                  "</span>)"
                : "Part Number (—)";

        const donutId = "mb-donut-" + idx;

        return (
            '<article class="mb-card mb-card--' +
            statusClass +
            '">' +
            '<header class="mb-card-header">' +
            "<span>" +
            (m.machine_name || "—") +
            "</span>" +
            '<span class="mb-card-status">' +
            status +
            "</span>" +
            "</header>" +
            interlockDuration +
            '<div class="mb-card-body">' +
            '<div class="mb-rows">' +
            machineIdHtml +
            '<div class="mb-row"><i class="fas fa-user"></i><span>' +
            (m.operator_line || "—") +
            "</span></div>" +
            '<div class="mb-row"><i class="fas fa-list"></i><span>' +
            partHtml +
            "</span></div>" +
            '<div class="mb-row"><i class="fas fa-cog"></i><span>WO - ' +
            (m.work_order || "—") +
            "</span></div>" +
            '<div class="mb-row"><i class="fas fa-chart-bar"></i><span>' +
            qtyLine(m.total_qty, m.total_target, "Total Quantity") +
            "</span></div>" +
            '<div class="mb-row"><i class="fas fa-truck"></i><span>' +
            qtyLine(m.shift_qty, m.shift_target, "Shift Quantity") +
            "</span></div>" +
            '<div class="mb-row"><i class="fas fa-clock"></i><span>' +
            (m.work_duration || "—") +
            " - Work Duration" +
            "</span></div>" +
            '<div class="mb-row"><i class="fas fa-clock"></i><span>' +
            (m.overall_start_time || "—") +
            " - Overall Start Time" +
            "</span></div>" +
            '<div class="mb-row mb-row--run"><span class="mb-dot mb-dot--run"></span><span>Running Duration - ' +
            (m.running || "00:00") +
            "</span></div>" +
            '<div class="mb-row mb-row--idle"><span class="mb-dot mb-dot--idle"></span><span>Idle Duration - ' +
            (m.idle || "00:00") +
            "</span></div>" +
            '<div class="mb-row mb-row--down"><span class="mb-dot mb-dot--down"></span><span>Downtime Duration - ' +
            (m.downtime || "00:00") +
            "</span></div>" +
            "</div>" +
            '<div class="mb-chart-wrap">' +
            '<div class="mb-donut" id="' +
            donutId +
            '"></div>' +
            '<button type="button" class="mb-menu" aria-label="Menu"><i class="fas fa-bars"></i></button>' +
            "</div>" +
            "</div></article>"
        );
    }
    function updateStatusSummary() {
        const groups = {
            Interlock: [],
            Running: [],
            Idle: [],
            Offline: [],
        };

        allMachines.forEach(function (machine) {
            const status = String(machine.status || "Offline").toUpperCase();

            let group;

            if (status === "INTERLOCK") {
                group = "Interlock";
            } else if (status === "RUNNING") {
                group = "Running";
            } else if (status === "IDLE") {
                group = "Idle";
            } else {
                group = "Offline";
            }

            groups[group].push(machine);
        });

        Object.keys(groups).forEach(function (status) {
            const machines = groups[status];

            const countEl = document.querySelector(
                '[data-count="' + status + '"]',
            );

            const chipsEl = document.querySelector(
                '[data-chips="' + status + '"]',
            );

            if (countEl) {
                countEl.textContent = machines.length;
            }

            if (!chipsEl) return;

            chipsEl.innerHTML = machines
                .map(function (machine) {
                    const machineName = machine.machine_name || "—";

                    return (
                        '<div class="mb-status-machine">' +
                        '<div class="mb-status-machine-name">' +
                        machineName +
                        "</div>" +
                        "</div>"
                    );
                })
                .join("");
        });
    }
    function renderGrid() {
        destroyCharts();
        const q = (searchInput.value || "").trim().toLowerCase();

        const filtered = allMachines.filter(function (m) {
            const selectedStatus = statusFilter();
            if (
                selectedStatus !== "All" &&
                String(m.status || "").toLowerCase() !==
                    selectedStatus.toLowerCase()
            ) {
                return false;
            }
            if (!q) return true;
            const hay = (m.machine_name || "") + " " + (m.part_number || "");
            return hay.toLowerCase().indexOf(q) >= 0;
        });

        if (!filtered.length) {
            grid.innerHTML =
                '<div class="mb-empty">No machines match filter</div>';
            document.getElementById("mb-page-info").textContent = "0 - 0 of 0";
            return;
        }

        grid.innerHTML = filtered.map(cardHtml).join("");

        filtered.forEach(function (m, i) {
            renderDonut("mb-donut-" + i, m.donut || {});
        });

        document.getElementById("mb-page-info").textContent =
            "1 - " + filtered.length + " of " + filtered.length;
    }

    function apply(data) {
        document.getElementById("mb-date-label").textContent = data.date || "—";

        fillShiftSelect(data.shift_options, data.selected_shift);

        fillMachineSelect(
            data.machine_options ||
                (data.machines || []).map(function (m) {
                    return m.machine_name;
                }),
            data.selected_machine,
        );

        // Normalize machine_status -> status
        allMachines = (data.machines || []).map(function (machine) {
            machine.status =
                machine.status || machine.machine_status || "Offline";

            return machine;
        });

        updateStatusSummary();
        renderGrid();
    }

    function load() {
        const date = dateInput.value || meta.dataset.defaultDate;
        const machine = machineSel && machineSel.value ? machineSel.value : "";
        const shift = shiftSel && shiftSel.value ? shiftSel.value : "ALL";
        showError("");
        const url =
            API +
            "?date=" +
            encodeURIComponent(date) +
            (machine ? "&machine=" + encodeURIComponent(machine) : "") +
            "&shift=" +
            encodeURIComponent(shift);
        console.debug("[MachineBoard] board API request:", url);
        fetch(url, {
            credentials: "same-origin",
            headers: { Accept: "application/json" },
        })
            .then(function (res) {
                console.debug(
                    "[MachineBoard] board API response:",
                    res.status,
                    res.statusText,
                );
                if (!res.ok) {
                    handleApiError(res.status);
                    return res.json().then(function (body) {
                        throw new Error(
                            (body && body.error) ||
                                "Failed to load (" + res.status + ")",
                        );
                    });
                }
                return res.json();
            })
            .then(apply)
            .catch(function (err) {
                console.debug("[MachineBoard] board API error:", err.message);
                showError(err.message || "Load failed");
            });
    }

    let existingBoardTimer = null;
    let existingBoardRequest = null;

    function startExistingBoard() {
        console.debug("[MachineBoard] startExistingBoard");
        if (existingBoardTimer !== null) {
            console.debug(
                "[MachineBoard] startExistingBoard skipped: timer already running",
            );
            return;
        }
        load();
        existingBoardTimer = setInterval(load, POLL_INTERVAL);
    }

    function stopExistingBoard() {
        console.debug("[MachineBoard] stopExistingBoard");
        if (existingBoardTimer !== null) {
            clearInterval(existingBoardTimer);
            existingBoardTimer = null;
        }
        if (existingBoardRequest) {
            existingBoardRequest.abort();
            existingBoardRequest = null;
        }
    }

    function startMachineBoard() {
        console.debug("[MachineBoard] startMachineBoard");
        startExistingBoard();
    }

    function stopMachineBoard() {
        console.debug("[MachineBoard] stopMachineBoard");
        stopExistingBoard();
    }

    const combined = document.getElementById("pmd-tabs");
    const refreshButton = document.getElementById("mb-refresh");
    function refreshDashboard() {
        load();
    }
    [dateInput, machineSel, shiftSel].forEach(function (control) {
        if (control) control.addEventListener("change", refreshDashboard);
    });
    if (refreshButton) {
        refreshButton.addEventListener("click", refreshDashboard);
    }

    if (combined) {
        const machineTabButton = document.getElementById("tab-machine-btn");
        if (machineTabButton) {
            machineTabButton.addEventListener("click", startMachineBoard);
        }
        document
            .querySelectorAll('input[name="mb-status"]')
            .forEach(function (input) {
                input.addEventListener("change", function () {
                    renderGrid();
                });
            });
        if (searchInput) {
            searchInput.addEventListener("input", function () {
                renderGrid();
            });
        }

        document
            .querySelectorAll('#pmd-tabs [data-bs-toggle="tab"]')
            .forEach(function (btn) {
                btn.addEventListener("shown.bs.tab", function (event) {
                    const target = event.target
                        .getAttribute("data-bs-target")
                        .slice(1);
                    if (target !== "tab-machine") {
                        stopMachineBoard();
                    }
                });
            });
        const machineTab = document.getElementById("tab-machine");
        if (machineTab && machineTab.classList.contains("active")) {
            startMachineBoard();
        }
    } else {
        startMachineBoard();
    }
})();
