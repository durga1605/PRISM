// Function to update serial numbers
function updateSerialNumbers() {
    $(".machine-row").each(function (index) {
        $(this)
            .find(".sno-field")
            .val(index + 1);
    });
}

// Function to validate cycle time only for UNCHECKED processes
function validateCycleTime() {
    let isValid = true;
    let errorMessage = "";

    // Clear previous error highlights
    $(".cycle-time-input").css("border-color", "");

    // Check each machine row for cycle time, but only if the process is NOT checked
    $(".machine-row").each(function () {
        const isChecked = $(this).find(".process-checkbox").is(":checked");

        if (!isChecked) {
            // Changed from isChecked to !isChecked
            $(this)
                .find(".machines-row")
                .each(function (index) {
                    const cycleTimeInput = $(this).find(".cycle-time-input");
                    const cycleTime = cycleTimeInput.val().trim();

                    if (!cycleTime) {
                        isValid = false;
                        const machineName =
                            $(this)
                                .find('input[name="process_name[]"]')
                                .val()
                                .trim() || "this machine";
                        const processName =
                            $(this)
                                .closest(".machine-row")
                                .find('input[name="machine_description[]"]')
                                .val()
                                .trim() || "this process";
                        errorMessage = `Please enter the cycle time for ${machineName} in process "${processName}"`;

                        // Highlight the problematic field
                        cycleTimeInput.css("border-color", "red");

                        // Scroll to the first error
                        if ($(".cycle-time-input:invalid").length === 1) {
                            $("html, body").animate(
                                {
                                    scrollTop:
                                        cycleTimeInput.offset().top - 100,
                                },
                                500,
                            );
                        }

                        return false; // Break out of the loop
                    }
                });

            if (!isValid) return false; // Break out of the outer loop if we found an error
        }
    });

    return { isValid, errorMessage };
}

// Toggle cycle time requirement based on checkbox
function toggleCycleTimeRequirement(checkbox) {
    const machineRow = $(checkbox).closest(".machine-row");
    const cycleTimeInputs = machineRow.find(".cycle-time-input");

    if ($(checkbox).is(":checked")) {
        // When checked, cycle time is NOT required
        cycleTimeInputs.prop("required", false);
        cycleTimeInputs.css("border-color", "#ccc");
    } else {
        // When NOT checked, cycle time IS required
        cycleTimeInputs.prop("required", true);
        cycleTimeInputs.css("border-color", "");
    }
}

$("#search-process").on("click", function () {
    const csrfToken = getCSRFToken();
    const url = $("#getProcessMachineDataURL").val();
    const sapPlantCode = $("#sap_plant_code").val();
    const material = $('input[name="material"]').val();

    if (!sapPlantCode || !material) {
        Swal.fire(
            "Error",
            "Please provide both SAP Plant Code and Material.",
            "error",
        );
        return;
    }

    Swal.fire({
        title: "Fetching Machine Data...",
        html: "Please wait while we retrieve the process details.",
        allowOutsideClick: false,
        didOpen: () => Swal.showLoading(),
    });

    $.ajax({
        type: "POST",
        url: url,
        headers: { "X-CSRFToken": csrfToken },
        data: { sap_plant_code: sapPlantCode, material: material },
        success: function (response) {
            Swal.close();
            if (!response.machine_data || response.machine_data.length === 0) {
                Swal.fire(
                    "Error",
                    "No machine data found for given input.",
                    "error",
                );
                return;
            }

            let changesDetected = false;

            const sapDescriptions = response.machine_data.map(
                (d) => d.description?.trim() || "",
            );
            const uiRows = $(".machine-row");

            // 🔄 Remove UI rows not in SAP
            uiRows.each(function () {
                const uiDesc = $(this)
                    .find('input[name="machine_description[]"]')
                    .val()
                    .trim();
                if (!sapDescriptions.includes(uiDesc)) {
                    $(this).remove();
                    changesDetected = true;
                }
            });

            // 🔁 Sync existing rows and append new ones
            response.machine_data.forEach((descData, index) => {
                const newDesc = descData.description?.trim() || "";
                const newMachines =
                    descData.machine_nos?.map((name) => name.trim()) || [];

                let matchedRow = null;
                $(".machine-row").each(function () {
                    const uiDesc = $(this)
                        .find('input[name="machine_description[]"]')
                        .val()
                        .trim();
                    if (uiDesc === newDesc) {
                        matchedRow = $(this);
                        return false;
                    }
                });

                if (matchedRow) {
                    // ✅ Update existing row
                    const machineContainer = matchedRow.find(".machine-fields");
                    const currentMachineNames = machineContainer
                        .find('input[name="process_name[]"]')
                        .map(function () {
                            return $(this).val().trim();
                        })
                        .get();

                    // 🔄 Remove machines not in SAP
                    machineContainer.find(".machines-row").each(function () {
                        const name = $(this)
                            .find('input[name="process_name[]"]')
                            .val()
                            .trim();
                        if (!newMachines.includes(name)) {
                            $(this).remove();
                            changesDetected = true;
                        }
                    });

                    // 🔁 Update or add machines
                    newMachines.forEach((machineName, i) => {
                        const existingInput = machineContainer
                            .find('input[name="process_name[]"]')
                            .filter(function () {
                                return $(this).val().trim() === machineName;
                            });

                        if (existingInput.length === 0) {
                            machineContainer.append(`
                                <div class="row g-2 mt-1 machines-row border-bottom-primary align-items-end">
                                    <div class="col-md-3">
                                        <label class="form-label fw-bold">Machine Name</label>
                                        <input type="text" name="process_name[]" class="form-control" value="${machineName}">
                                    </div>
                                    <div class="col-md-3">
                                        <label class="form-label fw-bold">Machine Status</label>
                                        <input type="text" name="process_status[]" class="form-control" value="Active" readonly>
                                    </div>
                                    <div class="col-md-2">
                                        <label class="form-label fw-bold">Cycle Time</label>
                                        <input type="text" name="cycle_time[]" class="form-control cycle-time-input" value="">
                                    </div>
                                    <div class="col-md-2">
                                        <label class="form-label fw-bold">Setup Time</label>
                                        <input type="text" name="setup_time[]" class="form-control" value="">
                                    </div>
                                </div>`);
                            changesDetected = true;
                        }
                    });
                } else {
                    // ➕ Append new process
                    const newRow = $(`
                        <div class="row g-3 machine-row border-bottom-primary">
                            <div class="col-md-1">
                                <label class="form-label fw-bold">S.No</label>
                                <input type="text" name="sno[]" class="form-control sno-field" value="${$(".machine-row").length + 1}" readonly>
                            </div>
                            <div class="col-md-5">
                                <label class="form-label fw-bold">Machine Process</label>
                                <input type="text" name="machine_description[]" class="form-control" value="${newDesc}">
                            </div>
                            <div class="col-md-2 d-flex align-items-center">
                                <label class="form-check-label fw-bold me-2">Vendor Process</label>
                                <input type="checkbox" name="isChecked[]" class="form-check-input process-checkbox">
                            </div>
                            <div class="machine-fields mt-2 w-100"></div>
                        </div>`);

                    const machineContainer = newRow.find(".machine-fields");
                    newMachines.forEach((machineName) => {
                        machineContainer.append(`
                            <div class="row g-2 mt-1 machines-row border-bottom-primary align-items-end">
                                <div class="col-md-3">
                                    <label class="form-label fw-bold">Machine Name</label>
                                    <input type="text" name="process_name[]" class="form-control" value="${machineName}">
                                </div>
                                <div class="col-md-3">
                                    <label class="form-label fw-bold">Machine Status</label>
                                    <input type="text" name="process_status[]" class="form-control" value="Active" readonly>
                                </div>
                                <div class="col-md-2">
                                    <label class="form-label fw-bold">Cycle Time</label>
                                    <input type="text" name="cycle_time[]" class="form-control cycle-time-input" value="">
                                </div>
                                <div class="col-md-2">
                                    <label class="form-label fw-bold">Setup Time</label>
                                    <input type="text" name="setup_time[]" class="form-control" value="">
                                </div>
                            </div>`);
                    });

                    $(
                        "#input-fields-container .card:first .description-fields",
                    ).append(newRow);
                    changesDetected = true;
                }
            });

            // Update serial numbers after changes
            updateSerialNumbers();

            if (changesDetected) {
                Swal.fire(
                    "Success",
                    "Machine data synced with SAP successfully!",
                    "success",
                );
            } else {
                Swal.fire(
                    "No Changes",
                    "No changes found in SAP data.",
                    "info",
                );
            }
        },
        error: function (xhr) {
            Swal.close();
            Swal.fire(
                "Error",
                xhr.responseJSON?.error || "Something went wrong.",
                "error",
            );
        },
    });
});

$(document).ready(function () {
    // Initialize checkbox states
    $(".process-checkbox").each(function () {
        toggleCycleTimeRequirement(this);
    });

    // Update button event
    $("#submit-update").on("click", function (event) {
        event.preventDefault();

        const controlplanno = $("#controlplanno").val()?.trim();

        if (!controlplanno) {
            Swal.fire({
                icon: "error",
                title: "Validation Error",
                text: "Please fill in the Control Plan No field.",
            });
            return;
        }

        // Validate cycle time only for UNCHECKED processes
        const cycleTimeValidation = validateCycleTime();
        if (!cycleTimeValidation.isValid) {
            Swal.fire({
                icon: "error",
                title: "Validation Error",
                text: cycleTimeValidation.errorMessage,
            });
            return;
        }

        const processes = [];
        let isValid = true;
        let errorMessage = "";

        // Process all cells (including any dynamically added)
        $("#input-fields-container .card").each(function (i, card) {
            const cell_id = $(card)
                .find('input[name="cell_id[]"]')
                .val()
                .trim();
            const cell_name = $(card)
                .find('input[name="cell_name[]"]')
                .val()
                .trim();

            if (!cell_id || !cell_name) {
                isValid = false;
                errorMessage = `Please enter Cell ID and Cell Name for Cell #${i + 1}`;
                return false;
            }

            const processList = [];

            $(card)
                .find(".machine-row")
                .each(function (j, row) {
                    const description = $(row)
                        .find('input[name="machine_description[]"]')
                        .val()
                        ?.trim();

                    const isChecked = $(row)
                        .find('input[type="checkbox"][name="isChecked[]"]')
                        .is(":checked")
                        ? 1
                        : 0;

                    const downtimeConfig =
                        $(row).find('input[name="downtime"]').val()?.trim() ||
                        0;

                    if (!description) {
                        isValid = false;
                        errorMessage = `Please enter Machine Description for Process #${j + 1} under Cell #${i + 1}`;
                        return false;
                    }

                    const machines = [];
                    $(row)
                        .find(".machines-row")
                        .each(function (k, machineRow) {
                            const processName = $(machineRow)
                                .find('input[name="process_name[]"]')
                                .val()
                                ?.trim();
                            const processStatus = $(machineRow)
                                .find('input[name="process_status[]"]')
                                .val();
                            const cycleTime = $(machineRow)
                                .find('input[name="cycle_time[]"]')
                                .val();
                            const setupTime = $(machineRow)
                                .find('input[name="setup_time[]"]')
                                .val();

                            machines.push({
                                machineName: processName,
                                processStatus: processStatus,
                                cycleTime: cycleTime,
                                setupTime: setupTime,
                            });
                        });

                    processList.push({
                        sno: $(row).find('input[name="sno[]"]').val(),
                        description: description,
                        isChecked: isChecked,
                        downtime: downtimeConfig,
                        machines: machines,
                    });
                });

            processes.push({
                cell_id: cell_id,
                cell_name: cell_name,
                process: processList,
            });
        });

        if (!isValid) {
            Swal.fire({
                icon: "error",
                title: "Validation Error",
                text: errorMessage,
            });
            return;
        }

        const payload = {
            controlplanno: controlplanno,
            processes: processes,
        };
        console.log("Final Payload:", JSON.stringify(payload, null, 2));
        Swal.fire({
            title: "Are you sure?",
            text: "Do you want to save this process?",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#3085d6",
            cancelButtonColor: "#d33",
            confirmButtonText: "Yes, save it!",
        }).then((result) => {
            if (result.isConfirmed) {
                $.ajax({
                    url: document.getElementById("edit-station-meta").dataset
                        .urlUpdateProcess,
                    method: "POST",
                    headers: { "X-CSRFToken": getCSRFToken() },
                    data: JSON.stringify(payload),
                    contentType: "application/json",
                    success: function (response) {
                        Swal.fire({
                            icon: "success",
                            title: "Saved!",
                            text: response.message,
                        }).then(() => {
                            if (response.redirect_url) {
                                window.location.href = response.redirect_url;
                            }
                        });
                    },
                    error: function (xhr) {
                        Swal.fire({
                            icon: "error",
                            title: "Error",
                            text:
                                xhr.responseJSON?.message ||
                                "An error occurred",
                        });
                    },
                });
            }
        });
    });

    // Toggle cycle time requirement when checkbox changes
    $(document).on("change", ".process-checkbox", function () {
        toggleCycleTimeRequirement(this);
    });

    // Real-time validation for cycle time - validate when NOT checked
    $(document).on("blur", ".cycle-time-input", function () {
        const machineRow = $(this).closest(".machine-row");
        const isChecked = machineRow.find(".process-checkbox").is(":checked");
        const cycleTime = $(this).val().trim();

        // Validate when NOT checked
        if (!isChecked && !cycleTime) {
            $(this).css("border-color", "red");
        } else {
            $(this).css("border-color", "");
        }
    });
});
