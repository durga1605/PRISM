const reportRoot = document.getElementById("wip-detail-report");

console.log("WIP detail report script loaded:", reportRoot);
if (!reportRoot) {
    throw new Error("WIP detail report container is missing.");
}
const _meta = reportRoot.querySelector("#wip-detail-meta").dataset;
const PROCESS_MACHINE_URL = _meta.urlProcessMachine;
const TRACE_COUNT_URL = _meta.urlTraceCount;
const SAP_PLANT_CODE = _meta.sapPlantCode;
const $wip = (selector) => $(selector, reportRoot);

function setDefaultDates() {
    const start = _meta.defaultStart || "";
    const end = _meta.defaultEnd || "";
    const fromPicker = reportRoot.querySelector("#start-date")._flatpickr;
    const toPicker = reportRoot.querySelector("#end-date")._flatpickr;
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

function initializeWipDetailReport() {
    const partSelect = new SlimSelect({
        select: reportRoot.querySelector("#part-filter"),
        settings: {
            showSearch: true,
            placeholderText: "All Parts",
        },
    });
    let toPicker = null;
    const fromPicker = window.flatpickr(
        reportRoot.querySelector("#start-date"),
        {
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
        },
    );
    toPicker = window.flatpickr(reportRoot.querySelector("#end-date"), {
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
    const $processTable = $wip("#process-table-wrap");
    const $processBody = $wip("#process-table tbody");
    const $processStatus = $wip("#process-status");
    const $processError = $wip("#process-error");
    const $processInitial = $wip("#process-initial");
    const $productionCountCard = $wip("#production-count-card");
    const $processPagination = $wip("#process-pagination");
    const $processPaginationWrap = $wip("#process-pagination-wrap");
    const pageSize = 10;
    let currentProcesses = [];
    let currentTotal = 0;
    let currentPage = 1;

    function clearProcessResult() {
        $processBody.empty();
        $processTable.addClass("d-none");
        $processPaginationWrap.addClass("d-none");
        $processStatus.addClass("d-none").text("");
        $processError.addClass("d-none").text("");
        $processInitial.addClass("d-none");
        $productionCountCard.addClass("d-none");
        $wip("#total-production-count, #table-total-production-count").text(
            "0",
        );
        currentProcesses = [];
        currentTotal = 0;
        currentPage = 1;
    }

    function formatCount(value) {
        if (value === "Unavailable") {
            return value;
        }
        const count = Number(value);
        return Number.isFinite(count) ? String(count) : "0";
    }

    function renderPagination() {
        $processPagination.empty();
        const pageCount = Math.max(
            1,
            Math.ceil(currentProcesses.length / pageSize),
        );
        if (pageCount <= 1) {
            $processPaginationWrap.addClass("d-none");
            return;
        }
        $processPaginationWrap.removeClass("d-none");

        function appendPage(label, page, disabled, active) {
            const $item = $("<li>").addClass("page-item");
            if (disabled) {
                $item.addClass("disabled");
            }
            if (active) {
                $item.addClass("active");
            }
            const $link = $("<button>")
                .addClass("page-link")
                .attr("type", "button")
                .text(label);
            if (!disabled) {
                $link.on("click", function () {
                    currentPage = page;
                    renderProcessPage();
                });
            }
            $item.append($link).appendTo($processPagination);
        }

        appendPage("Previous", currentPage - 1, currentPage === 1, false);
        for (let page = 1; page <= pageCount; page += 1) {
            appendPage(String(page), page, false, page === currentPage);
        }
        appendPage("Next", currentPage + 1, currentPage === pageCount, false);
    }

    function renderProcessPage() {
        $processBody.empty();
        const pageCount = Math.max(
            1,
            Math.ceil(currentProcesses.length / pageSize),
        );
        currentPage = Math.min(Math.max(currentPage, 1), pageCount);
        const start = (currentPage - 1) * pageSize;
        const pageProcesses = currentProcesses.slice(start, start + pageSize);

        pageProcesses.forEach(function (process, pageIndex) {
            const $row = $("<tr>");
            $("<td>")
                .text(start + pageIndex + 1)
                .appendTo($row);
            $("<td>")
                .text(process.process_name || "")
                .appendTo($row);
            $("<td>")
                .text(process.description || "")
                .appendTo($row);
            $("<td>").text(formatCount(process.count)).appendTo($row);
            const inspection = process.inspection;
            $("<td>")
                .text(
                    inspection === null ||
                        inspection === undefined ||
                        String(inspection).trim() === ""
                        ? "-"
                        : inspection,
                )
                .appendTo($row);
            $("<td>")
                .text(
                    Array.isArray(process.work_orders)
                        ? process.work_orders.join(", ")
                        : "",
                )
                .appendTo($row);
            $processBody.append($row);
        });
        renderPagination();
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

        const totalUnavailable = response.total_count === "Unavailable";
        const total = totalUnavailable
            ? "Unavailable"
            : Number(response.total_count);
        if (!totalUnavailable && !Number.isFinite(total)) {
            showProcessError("The production count response was not valid.");
            return;
        }

        currentProcesses = processes;
        currentTotal = total;
        currentPage = 1;
        renderProcessPage();
        $wip("#total-production-count, #table-total-production-count").text(
            formatCount(total),
        );
        $productionCountCard.removeClass("d-none");
        $processTable.removeClass("d-none");
        if (response.final_inspection_error) {
            showProcessError(response.final_inspection_error);
        }
    }

    $wip("#filterBtn").on("click", function () {
        cancelActiveRequest();
        $wip("#loading").addClass("d-none");
        clearProcessResult();

        const material = $wip("#part-filter").val();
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
        $wip("#loading").removeClass("d-none");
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
                $wip("#loading").addClass("d-none");
                return;
            }
            if (response.error) {
                showProcessError(response.error);
                $wip("#loading").addClass("d-none");
                return;
            }

            const processes = Array.isArray(response.machine_data)
                ? response.machine_data
                : [];
            if (processes.length === 0) {
                showProcessStatus(
                    "No process data found for the selected Part Number.",
                );
                $wip("#loading").addClass("d-none");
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
                $wip("#loading").addClass("d-none");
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
            $wip("#loading").addClass("d-none");
        });

        bapiRequest.always(function () {
            if (activeRequest === bapiRequest) {
                activeRequest = null;
            }
        });
    });

    function getFileName(extension) {
        const today = new Date().toISOString().slice(0, 10);
        return `WIP_Detail_Report_${today}.${extension}`;
    }

    function imageAsDataUrl(source) {
        return new Promise(function (resolve, reject) {
            const image = new Image();
            image.onload = function () {
                const canvas = document.createElement("canvas");
                canvas.width = image.naturalWidth;
                canvas.height = image.naturalHeight;
                const context = canvas.getContext("2d");
                if (!context) {
                    reject(new Error("Could not prepare report logo."));
                    return;
                }
                context.drawImage(image, 0, 0);
                resolve(canvas.toDataURL("image/png"));
            };
            image.onerror = function () {
                reject(new Error("Could not load report logo."));
            };
            image.src = source;
        });
    }

    function formatPdfDate(value) {
        if (!value) {
            return "";
        }
        const parts = String(value).split("-");
        return parts.length === 3
            ? `${parts[2]}-${parts[1]}-${parts[0]}`
            : value;
    }

    async function downloadWipDetailPdf() {
        const jsPDF = window.jspdf && window.jspdf.jsPDF;
        if (!jsPDF) {
            throw new Error("PDF library unavailable.");
        }

        const selectedPart = $wip("#part-filter").val() || "";
        const startDate = fromPicker.selectedDates[0]
            ? fromPicker.formatDate(fromPicker.selectedDates[0], "Y-m-d")
            : "";
        const endDate = toPicker.selectedDates[0]
            ? toPicker.formatDate(toPicker.selectedDates[0], "Y-m-d")
            : "";
        const period = `${formatPdfDate(startDate)} to ${formatPdfDate(endDate)}`;

        const logoImages = reportRoot.querySelectorAll(
            ".oeedaily-report-header .logo-normal img",
        );
        if (logoImages.length < 2) {
            throw new Error("Report logos missing.");
        }
        const leftLogo = await imageAsDataUrl(logoImages[0].src);
        const rightLogo = await imageAsDataUrl(logoImages[1].src);

        const doc = new jsPDF({
            orientation: "landscape",
            unit: "pt",
            format: "a4",
        });
        const pageWidth = doc.internal.pageSize.getWidth();
        const pageHeight = doc.internal.pageSize.getHeight();
        const margin = 28;

        function drawHeader(pageNumber) {
            doc.setPage(pageNumber);
            doc.addImage(leftLogo, "PNG", margin, 18, 48, 20);
            doc.addImage(rightLogo, "PNG", pageWidth - margin - 48, 18, 48, 20);
            doc.setFont("helvetica", "bold");
            doc.setFontSize(12);
            doc.setTextColor(32, 53, 111);
            doc.text("WIP DETAIL REPORT", pageWidth / 2, 27, {
                align: "center",
            });

            doc.setFont("helvetica", "normal");
            doc.setFontSize(7);
            doc.setTextColor(75, 85, 99);
            const details =
                `Report Type: WIP DETAIL    |    Period: ${period}    |    ` +
                `Plant Code: ${SAP_PLANT_CODE}    |    Part Number: ${selectedPart}`;
            doc.text(details, pageWidth / 2, 43, {
                align: "center",
                maxWidth: pageWidth - 145,
            });

            doc.setDrawColor(39, 55, 111);
            doc.setLineWidth(0.55);
            doc.line(margin, 53, pageWidth - margin, 53);
        }

        drawHeader(1);

        const body = currentProcesses.map(function (process, index) {
            return [
                String(index + 1),
                process.process_name || "",
                process.description || "",
                formatCount(process.count),
                Array.isArray(process.work_orders)
                    ? process.work_orders.join(", ")
                    : "",
            ];
        });

        doc.autoTable({
            startY: 63,
            margin: { top: 63, right: margin, bottom: 28, left: margin },
            head: [
                [
                    "Sl. No.",
                    "Process Name",
                    "Description",
                    "Count",
                    "Work Order",
                ],
            ],
            body,
            foot: [
                [
                    "",
                    "",
                    "Total Production Count",
                    formatCount(currentTotal),
                    "",
                ],
            ],
            tableWidth: pageWidth - margin * 2,
            styles: {
                font: "helvetica",
                fontSize: 7,
                textColor: [38, 50, 56],
                lineColor: [203, 211, 220],
                lineWidth: 0.35,
                cellPadding: 3,
                valign: "middle",
                overflow: "linebreak",
            },
            headStyles: {
                fillColor: [145, 22, 22],
                textColor: [255, 255, 255],
                fontStyle: "bold",
                halign: "center",
                valign: "middle",
                cellPadding: 3,
                minCellHeight: 16,
            },
            bodyStyles: {
                minCellHeight: 14,
            },
            alternateRowStyles: {
                fillColor: [245, 247, 250],
            },
            columnStyles: {
                0: { halign: "center", cellWidth: 45 },
                1: { cellWidth: 150 },
                2: { cellWidth: 230 },
                3: { halign: "center", cellWidth: 55 },
                4: { cellWidth: 305 },
            },
            footStyles: {
                fillColor: [233, 236, 239],
                textColor: [38, 50, 56],
                fontStyle: "bold",
                lineWidth: 0.35,
                cellPadding: 3,
            },
            rowPageBreak: "avoid",
            showHead: "everyPage",
            showFoot: "lastPage",
            didParseCell: function (data) {
                if (data.section === "foot" && data.column.index === 2) {
                    data.cell.styles.halign = "right";
                }
                if (data.section === "foot" && data.column.index === 3) {
                    data.cell.styles.halign = "center";
                }
            },
            didDrawPage: function (data) {
                if (data.pageNumber > 1) {
                    drawHeader(data.pageNumber);
                }
            },
        });

        const pageCount = doc.internal.getNumberOfPages();
        for (let page = 1; page <= pageCount; page += 1) {
            doc.setPage(page);
            doc.setDrawColor(39, 55, 111);
            doc.setLineWidth(0.3);
            doc.line(
                margin,
                pageHeight - 20,
                pageWidth - margin,
                pageHeight - 20,
            );
            doc.setFont("helvetica", "normal");
            doc.setFontSize(7);
            doc.setTextColor(120);
            doc.text(
                `Page ${page} of ${pageCount}`,
                pageWidth - margin,
                pageHeight - 10,
                { align: "right" },
            );
        }
        doc.save(getFileName("pdf"));
    }

    $wip("#generateExcel").on("click", function () {
        if (typeof XLSX === "undefined" || currentProcesses.length === 0) {
            showProcessError("Filter the report before exporting.");
            return;
        }

        const rows = [
            ["Sl. No.", "Process Name", "Description", "Count", "Work Order"],
        ];
        currentProcesses.forEach(function (process, index) {
            rows.push([
                index + 1,
                process.process_name || "",
                process.description || "",
                formatCount(process.count),
                Array.isArray(process.work_orders)
                    ? process.work_orders.join(", ")
                    : "",
            ]);
        });
        rows.push([
            "",
            "",
            "Total Production Count",
            formatCount(currentTotal),
            "",
        ]);

        const worksheet = XLSX.utils.aoa_to_sheet(rows);
        worksheet["!cols"] = [
            { wch: 10 },
            { wch: 24 },
            { wch: 36 },
            { wch: 12 },
            { wch: 55 },
        ];
        const workbook = XLSX.utils.book_new();
        XLSX.utils.book_append_sheet(workbook, worksheet, "WIP Detail");
        XLSX.writeFile(workbook, getFileName("xlsx"));
    });

    $wip("#generatePdf").on("click", function () {
        if (currentProcesses.length === 0) {
            showProcessError("Filter the report before exporting.");
            return;
        }
        downloadWipDetailPdf().catch(function (error) {
            console.error("WIP detail PDF export failed:", error);
            showProcessError("Unable to create PDF. Please try again.");
        });
    });

    $wip("#clearBtn").on("click", function () {
        cancelActiveRequest();
        $wip("#loading").addClass("d-none");
        $wip("#filterForm")[0].reset();
        partSelect.setSelected("", false);
        setDefaultDates();
        clearProcessResult();
        $processInitial.removeClass("d-none");
    });
}

const containingTab = reportRoot.closest(".tab-pane");
const tabTrigger = containingTab
    ? document.querySelector(`[data-bs-target="#${containingTab.id}"]`)
    : null;
if (tabTrigger) {
    tabTrigger.addEventListener("shown.bs.tab", initializeWipDetailReport, {
        once: true,
    });
} else {
    $(document).ready(initializeWipDetailReport);
}
