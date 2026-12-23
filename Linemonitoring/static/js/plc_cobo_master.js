(function () {
    "use strict";

    const meta = document.getElementById("plc-cobo-master-meta");
    if (!meta) return;

    const form = document.getElementById("plcCoboMasterForm");
    const lineSelect = document.getElementById("pcmLineName");
    const coboBody = document.getElementById("pcmCoboTableBody");
    const addCoboBtn = document.getElementById("addCoboBtn");
    const saveBtn = document.getElementById("saveCoboMasterBtn");
    const statusNode = document.getElementById("pcmSaveStatus");
    function setStatus(message, isError) {
        statusNode.textContent = message || "";
        statusNode.className =
            "pcm-save-status " + (isError ? "text-danger" : "text-success");
    }

    function escapeHtml(value) {
        const node = document.createElement("span");
        node.textContent = value == null ? "" : String(value);
        return node.innerHTML;
    }

    function addCoboRow(values) {
        values = values || {};
        const row = document.createElement("tr");
        row.innerHTML =
            '<td><input type="text" class="form-control pcm-cobo-id" placeholder="Cobot ID" value="' +
            escapeHtml(values.cobo_id || "") +
            '"></td>' +
            '<td><input type="text" class="form-control pcm-cobo-name" placeholder="Cobo Name" value="' +
            escapeHtml(values.cobo_name || "") +
            '"></td>' +
            '<td><input type="text" class="form-control pcm-cobo-ip" placeholder="Cobo IP" value="' +
            escapeHtml(values.cobo_ip || "") +
            '"></td>' +
            '<td><input type="number" min="0" step="any" class="form-control pcm-planned-cycle" placeholder="Cycle" value="' +
            escapeHtml(values.planned_cycle || "") +
            '"></td>' +
            '<td><select class="form-select pcm-cobo-status">' +
            '<option value="active"' +
            (String(values.status || "active").toLowerCase() === "inactive"
                ? ""
                : " selected") +
            ">Active</option>" +
            '<option value="inactive"' +
            (String(values.status || "").toLowerCase() === "inactive"
                ? " selected"
                : "") +
            ">Inactive</option>" +
            "</select></td>" +
            '<td class="text-center"><div class="pcm-action-buttons">' +
            '<button type="button" class="btn btn-outline-success btn-sm pcm-add-machine" title="Add Machine Name">' +
            '<i class="fa fa-plus"></i></button>' +
            '<button type="button" class="btn btn-outline-danger btn-sm pcm-delete-cobo" title="Delete Cobo">' +
            '<i class="fa fa-trash"></i></button></div>' +
            '<div class="pcm-machine-list"></div></td>';
        coboBody.appendChild(row);
        const machineList = row.querySelector(".pcm-machine-list");
        (Array.isArray(values.machine_names)
            ? values.machine_names
            : []
        ).forEach(function (machineName) {
            addMachineInput(machineList, machineName);
        });
    }

    function addMachineInput(container, machineName) {
        const wrapper = document.createElement("div");
        wrapper.className = "pcm-machine-select-wrap";
        wrapper.innerHTML =
            '<input type="text" class="form-control form-control-sm pcm-machine-name" placeholder="Enter Machine Name" value="' +
            escapeHtml(machineName || "") +
            '">' +
            '<button type="button" class="btn btn-link btn-sm text-danger p-0 pcm-remove-machine" title="Remove Machine Name">' +
            '<i class="fa fa-times"></i></button>';
        container.appendChild(wrapper);
    }

    async function loadLines() {
        try {
            const response = await fetch(meta.dataset.urlLines, {
                credentials: "same-origin",
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            const data = await response.json();
            if (!response.ok || !data.success) {
                throw new Error(data.error || "Failed to load line names.");
            }
            (Array.isArray(data.lines) ? data.lines : []).forEach(
                function (lineName) {
                    const option = document.createElement("option");
                    option.value = lineName;
                    option.textContent = lineName;
                    lineSelect.appendChild(option);
                },
            );
        } catch (error) {
            setStatus(error.message || "Failed to load line names.", true);
        }
    }

    async function loadSavedCoboDetails() {
        const tableBody = document.getElementById("pcmSavedCoboTableBody");
        if (!tableBody) return;
        tableBody.replaceChildren();
        try {
            const response = await fetch(meta.dataset.urlList, {
                credentials: "same-origin",
                cache: "no-store",
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            const data = await response.json();
            if (!response.ok || !data.success) {
                throw new Error(
                    data.error || "Failed to load saved Cobo details.",
                );
            }
            const records = Array.isArray(data.records) ? data.records : [];
            if (!records.length) {
                const row = document.createElement("tr");
                row.innerHTML =
                    '<td colspan="10" class="text-center text-muted p-3">No saved Cobo details available.</td>';
                tableBody.appendChild(row);
                return;
            }
            records.forEach(function (record) {
                const row = document.createElement("tr");
                const machineNames = Array.isArray(record.machine_names)
                    ? record.machine_names.join(", ")
                    : "";
                row.innerHTML =
                    "<td>" +
                    escapeHtml(record.line_name) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.plc_id) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.plc_model) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.plc_ip) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.cobo_id) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.cobo_name) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.cobo_ip) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.planned_cycle) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(machineNames) +
                    "</td>" +
                    "<td>" +
                    escapeHtml(record.status) +
                    "</td>";
                tableBody.appendChild(row);
            });
        } catch (error) {
            setStatus(
                error.message || "Failed to load saved Cobo details.",
                true,
            );
        }
    }

    addCoboBtn.addEventListener("click", function () {
        addCoboRow();
    });

    coboBody.addEventListener("click", function (event) {
        const addButton = event.target.closest(".pcm-add-machine");
        if (addButton) {
            const row = addButton.closest("tr");
            addMachineInput(row.querySelector(".pcm-machine-list"));
            return;
        }

        const removeButton = event.target.closest(".pcm-remove-machine");
        if (removeButton) {
            removeButton.closest(".pcm-machine-select-wrap").remove();
            return;
        }

        const deleteButton = event.target.closest(".pcm-delete-cobo");
        if (deleteButton) {
            deleteButton.closest("tr").remove();
            if (!coboBody.children.length) addCoboRow();
        }
    });

    form.addEventListener("submit", async function (event) {
        event.preventDefault();
        setStatus("", false);

        const coboDetails = Array.from(coboBody.querySelectorAll("tr")).map(
            function (row) {
                return {
                    cobo_id: row.querySelector(".pcm-cobo-id").value,
                    cobo_name: row.querySelector(".pcm-cobo-name").value,
                    cobo_ip: row.querySelector(".pcm-cobo-ip").value,
                    planned_cycle:
                        row.querySelector(".pcm-planned-cycle").value,
                    status: row.querySelector(".pcm-cobo-status").value,
                    machine_names: Array.from(
                        row.querySelectorAll(".pcm-machine-name"),
                    )
                        .map(function (input) {
                            return input.value;
                        })
                        .filter(function (machineName) {
                            return machineName !== "";
                        }),
                };
            },
        );

        const payload = {
            line_name: lineSelect.value,
            plc_id: document.getElementById("pcmPlcId").value,
            plc_model: document.getElementById("pcmPlcModel").value,
            plc_ip: document.getElementById("pcmPlcIp").value,
            cobo_details: coboDetails,
        };

        saveBtn.disabled = true;
        try {
            const response = await fetch(meta.dataset.urlSave, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": meta.dataset.csrfToken,
                    "X-Requested-With": "XMLHttpRequest",
                },
                body: JSON.stringify(payload),
            });
            const data = await response.json();
            if (!response.ok || !data.success) {
                throw new Error(
                    data.error || "Failed to save PLC Cobo details.",
                );
            }
            setStatus(data.message || "Saved successfully.", false);
            await loadSavedCoboDetails();
        } catch (error) {
            setStatus(
                error.message || "Failed to save PLC Cobo details.",
                true,
            );
        } finally {
            saveBtn.disabled = false;
        }
    });

    addCoboRow();
    loadLines();
    loadSavedCoboDetails();
})();
