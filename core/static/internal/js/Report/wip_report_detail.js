const _meta = document.getElementById("wip-detail-meta").dataset;
const PROCESS_MACHINE_URL = _meta.urlProcessMachine;
const TRACE_COUNT_URL = _meta.urlTraceCount;
const SAP_PLANT_CODE = _meta.sapPlantCode;

function setDefaultDates() {
    const start = _meta.defaultStart || "";
    const end = _meta.defaultEnd || "";
    const fromPicker = document.getElementById("start-date")._flatpickr;
    const toPicker = document.getElementById("end-date")._flatpickr;
    if (start) {
        fromPicker.setDate(start, false, "Y-m-d");
    } else {
        fromPicker.clear();
    }
    toPicker.set("minDate", fromPicker.selectedDates[0] || null);
    if (end) {
        toPicker.setDate(end, false, "Y-m-d");
    } else {
        toPicker.clear();
    }
}

$(document).ready(function () {
    const partSelect = new SlimSelect({
        select: "#part-filter",
        settings: {
            showSearch: true,
            placeholderText: "All Parts",
        },
    });
    let toPicker = null;
    const fromPicker = window.flatpickr("#start-date", {
        dateFormat: "Y-m-d",
        altInput: true,
        altFormat: "d-m-Y",
        altInputClass: "form-control",
        allowInput: false,
        disableMobile: true,
        onChange: function (selectedDates) {
            if (!toPicker) {
                return;
            }
            const fromDate = selectedDates[0] || null;
            toPicker.set("minDate", fromDate);
            if (
                fromDate &&
                toPicker.selectedDates[0] &&
                toPicker.selectedDates[0] < fromDate
            ) {
                toPicker.setDate(fromDate, false);
            }
        },
    });
    toPicker = window.flatpickr("#end-date", {
        dateFormat: "Y-m-d",
        altInput: true,
        altFormat: "d-m-Y",
        altInputClass: "form-control",
        allowInput: false,
        disableMobile: true,
        minDate: fromPicker.selectedDates[0] || null,
    });
    setDefaultDates();

    let activeRequest = null;
    let activeRequestId = 0;
    const $processTable = $("#process-table-wrap");
    const $processBody = $("#process-table tbody");
    const $processStatus = $("#process-status");
    const $processError = $("#process-error");
    const $processInitial = $("#process-initial");
    const $productionCountCard = $("#production-count-card");

    function clearProcessResult() {
        $processBody.empty();
        $processTable.addClass("d-none");
        $processStatus.addClass("d-none").text("");
        $processError.addClass("d-none").text("");
        $processInitial.addClass("d-none");
        $productionCountCard.addClass("d-none");
        $("#total-production-count, #table-total-production-count").text("0");
    }

    function showProcessStatus(message) {
        $processStatus.text(message).removeClass("d-none");
    }

    function showProcessError(message) {
        $processError.text(message).removeClass("d-none");
    }

    function cancelActiveRequest() {
        activeRequestId += 1;
        const request = activeRequest;
        activeRequest = null;
        if (request) {
            request.abort();
        }
    }

    function errorMessage(xhr, fallback) {
        return xhr.responseJSON && xhr.responseJSON.error
            ? xhr.responseJSON.error
            : fallback;
    }

    function renderProcessResults(response) {
        const processes = Array.isArray(response.processes)
            ? response.processes
            : [];
        if (processes.length === 0) {
            showProcessStatus(
                "No process data found for the selected Part Number.",
            );
            return;
        }

        const total = Number(response.total_count);
        if (!Number.isFinite(total)) {
            showProcessError("The production count response was not valid.");
            return;
        }

        processes.forEach(function (process, index) {
            const $row = $("<tr>");
            $("<td>")
                .text(index + 1)
                .appendTo($row);
            $("<td>")
                .text(process.process_name || "")
                .appendTo($row);
            $("<td>")
                .text(process.description || "")
                .appendTo($row);
            $("<td>").text(process.count).appendTo($row);
            $("<td>")
                .text(
                    Array.isArray(process.work_orders)
                        ? process.work_orders.join(", ")
                        : "",
                )
                .appendTo($row);
            $processBody.append($row);
        });

        $("#total-production-count, #table-total-production-count").text(total);
        $productionCountCard.removeClass("d-none");
        $processTable.removeClass("d-none");
    }

    $("#filterBtn").on("click", function () {
        cancelActiveRequest();
        $("#loading").addClass("d-none");
        clearProcessResult();

        const material = $("#part-filter").val();
        if (!material) {
            showProcessError("Please select a Part Number.");
            return;
        }
        if (!SAP_PLANT_CODE) {
            showProcessError(
                "SAP Plant Code is not available for the selected plant.",
            );
            return;
        }

        const startDate = fromPicker.selectedDates[0]
            ? fromPicker.formatDate(fromPicker.selectedDates[0], "Y-m-d")
            : "";
        const endDate = toPicker.selectedDates[0]
            ? toPicker.formatDate(toPicker.selectedDates[0], "Y-m-d")
            : "";
        if (!startDate || !endDate) {
            showProcessError("Select both From Date and To Date.");
            return;
        }

        const requestId = activeRequestId;
        $("#loading").removeClass("d-none");
        const bapiRequest = $.ajax({
            url: PROCESS_MACHINE_URL,
            type: "POST",
            data: {
                material: material,
                sap_plant_code: SAP_PLANT_CODE,
            },
            dataType: "json",
            headers: {
                "X-CSRFToken": getCSRFToken(),
            },
        });
        activeRequest = bapiRequest;

        bapiRequest.done(function (response) {
            if (requestId !== activeRequestId) {
                return;
            }
            if (!response || typeof response !== "object") {
                showProcessError(
                    "The process and machine response was not valid.",
                );
                $("#loading").addClass("d-none");
                return;
            }
            if (response.error) {
                showProcessError(response.error);
                $("#loading").addClass("d-none");
                return;
            }

            const processes = Array.isArray(response.machine_data)
                ? response.machine_data
                : [];
            if (processes.length === 0) {
                showProcessStatus(
                    "No process data found for the selected Part Number.",
                );
                $("#loading").addClass("d-none");
                return;
            }

            activeRequest = null;
            const traceCountRequest = $.ajax({
                url: TRACE_COUNT_URL,
                type: "POST",
                contentType: "application/json",
                processData: false,
                data: JSON.stringify({
                    part_number: material,
                    start_date: startDate,
                    end_date: endDate,
                    machine_data: processes,
                }),
                dataType: "json",
                headers: {
                    "X-CSRFToken": getCSRFToken(),
                },
            });
            activeRequest = traceCountRequest;

            traceCountRequest.done(function (countResponse) {
                if (requestId !== activeRequestId) {
                    return;
                }
                if (!countResponse || typeof countResponse !== "object") {
                    showProcessError(
                        "The production count response was not valid.",
                    );
                    return;
                }
                if (countResponse.error) {
                    showProcessError(countResponse.error);
                    return;
                }
                renderProcessResults(countResponse);
            });

            traceCountRequest.fail(function (xhr, status) {
                if (requestId !== activeRequestId || status === "abort") {
                    return;
                }
                showProcessError(
                    errorMessage(
                        xhr,
                        "Unable to load production count data. Please try again.",
                    ),
                );
            });

            traceCountRequest.always(function () {
                if (
                    requestId !== activeRequestId ||
                    activeRequest !== traceCountRequest
                ) {
                    return;
                }
                activeRequest = null;
                $("#loading").addClass("d-none");
            });
        });

        bapiRequest.fail(function (xhr, status) {
            if (requestId !== activeRequestId || status === "abort") {
                return;
            }
            showProcessError(
                errorMessage(
                    xhr,
                    "Unable to load process and machine data. Please try again.",
                ),
            );
            $("#loading").addClass("d-none");
        });

        bapiRequest.always(function () {
            if (activeRequest === bapiRequest) {
                activeRequest = null;
            }
        });
    });

    $("#clearBtn").on("click", function () {
        cancelActiveRequest();
        $("#loading").addClass("d-none");
        $("#filterForm")[0].reset();
        partSelect.setSelected("", false);
        setDefaultDates();
        clearProcessResult();
        $processInitial.removeClass("d-none");
    });
});
