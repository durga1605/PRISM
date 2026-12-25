document.addEventListener("DOMContentLoaded", function () {
    const tableElement = document.getElementById("wipreport");
    if (!tableElement) return;

    const apiUrl = "/pic2light/report/api/";

    const loading = document.getElementById("loading");
    const errorBox = document.getElementById("wipreport-error");
    const totalCount = document.getElementById("total-count");

    const startDate = document.getElementById("startDate");
    const endDate = document.getElementById("endDate");
    const statusFilter = document.getElementById("statusFilter");
    const shiftFilter = document.getElementById("shiftFilter");

    const filterBtn = document.getElementById("filterBtn");
    const clearBtn = document.getElementById("clearBtn");

    const pdfBtn = document.getElementById("generatePdf");
    const excelBtn = document.getElementById("generateExcel");

    let shiftDropdownLoaded = false;

    // ---------------------------------
    // DEFAULT DATE RANGE (LAST 7 DAYS TO TODAY)
    // ---------------------------------
    function getLocalDate(date) {
        const year = date.getFullYear();
        const month = String(date.getMonth() + 1).padStart(2, "0");
        const day = String(date.getDate()).padStart(2, "0");

        return `${year}-${month}-${day}`;
    }

    const today = new Date();

    const endDateValue = getLocalDate(today);

    const sevenDaysAgo = new Date(today);
    sevenDaysAgo.setDate(today.getDate() - 6);

    const startDateValue = getLocalDate(sevenDaysAgo);

    if (startDate) startDate.value = startDateValue;
    if (endDate) endDate.value = endDateValue;

    function showInspectionImage(imageUrl, camera) {
        const image = document.getElementById("inspectionPreviewImage");

        // image.onload = function () {
        //     console.log(
        //         "Image loaded:",
        //         image.naturalWidth,
        //         image.naturalHeight,
        //     );
        // };

        image.onerror = function () {
            console.error("Image failed:", imageUrl);
        };

        image.src = imageUrl;

        document.getElementById("inspectionImageTitle").textContent =
            `${camera} Inspection Image`;

        bootstrap.Modal.getOrCreateInstance(
            document.getElementById("inspectionImageModal"),
        ).show();
    }
    function statusFormatter(cell) {
        const value = String(cell.getValue() || "")
            .trim()
            .toUpperCase();

        if (value === "OK" || value === "PASS") {
            return `<span class="badge bg-success">OK</span>`;
        }

        if (value === "NOT OK" || value === "FAIL" || value === "NG") {
            return `<span class="badge bg-danger">NOT OK</span>`;
        }

        return "";
    }

    // ---------------------------------
    // LOAD SHIFT DROPDOWN
    // ---------------------------------
    function loadShiftDropdown(shifts) {
        if (!shiftFilter || !Array.isArray(shifts)) return;

        const previousValue = shiftFilter.value || "ALL";

        shiftFilter.innerHTML = "";

        const allOption = document.createElement("option");
        allOption.value = "ALL";
        allOption.textContent = "All Shifts";

        shiftFilter.appendChild(allOption);

        shifts.forEach(function (shift) {
            const option = document.createElement("option");

            option.value = shift.value;
            option.textContent = shift.name;

            shiftFilter.appendChild(option);
        });

        // Preserve previous selection when options are refreshed
        if (
            Array.from(shiftFilter.options).some(
                (option) => option.value === previousValue,
            )
        ) {
            shiftFilter.value = previousValue;
        } else {
            shiftFilter.value = "ALL";
        }

        shiftDropdownLoaded = true;
    }

    // ---------------------------------
    // TABULATOR TABLE
    // ---------------------------------
    const inspectionTable = new Tabulator("#wipreport", {
        height: "600px",
        layout: "fitColumns",

        pagination: true,
        paginationMode: "local",
        paginationSize: 10,
        paginationSizeSelector: [10, 25, 50, 100],

        placeholder: "No PicktoLight inspection records found.",

        initialSort: [
            {
                column: "start_time",
                dir: "desc",
            },
        ],

        columns: [
            {
                title: "S.No",
                field: "sno",
                width: 75,
                hozAlign: "center",
                headerHozAlign: "center",
            },

            {
                title: "Station",
                field: "station_code",
                minWidth: 110,
            },

            {
                title: "Employee Code",
                field: "employee_code",
                minWidth: 130,
            },

            {
                title: "Shift",
                field: "shift",
                minWidth: 90,
                hozAlign: "center",
                headerHozAlign: "center",
            },

            {
                title: "CAM1",
                field: "cam1_status",
                hozAlign: "center",
                formatter: function (cell) {
                    const row = cell.getRow().getData();
                    const status = row.cam1_status || "-";

                    return `
            <div class="d-flex align-items-center justify-content-center gap-2">
                <span class="badge ${status === "OK" ? "bg-success" : "bg-danger"}">
                    ${status}
                </span>
                ${
                    row.cam1_image_url
                        ? `
                    <button type="button"
                            class="btn btn-sm btn-outline-primary"
                            title="View CAM1 Image">
                        <i class="fa fa-eye"></i>
                    </button>
                `
                        : ""
                }
            </div>
        `;
                },
                cellClick: function (e, cell) {
                    if (!e.target.closest("button")) return;

                    const row = cell.getRow().getData();

                    if (row.cam1_image_url) {
                        showInspectionImage(row.cam1_image_url, "CAM1");
                    }
                },
            },

            {
                title: "CAM2",
                field: "cam2_status",
                hozAlign: "center",
                formatter: function (cell) {
                    const row = cell.getRow().getData();
                    const status = row.cam2_status || "-";

                    return `
            <div class="d-flex align-items-center justify-content-center gap-2">
                <span class="badge ${status === "OK" ? "bg-success" : "bg-danger"}">
                    ${status}
                </span>
                ${
                    row.cam2_image_url
                        ? `
                    <button type="button"
                            class="btn btn-sm btn-outline-primary"
                            title="View CAM2 Image">
                        <i class="fa fa-eye"></i>
                    </button>
                `
                        : ""
                }
            </div>
        `;
                },
                cellClick: function (e, cell) {
                    if (!e.target.closest("button")) return;

                    const row = cell.getRow().getData();

                    if (row.cam2_image_url) {
                        showInspectionImage(row.cam2_image_url, "CAM2");
                    }
                },
            },

            {
                title: "Overall Status",
                field: "overall_status",
                hozAlign: "center",
                headerHozAlign: "center",
                formatter: statusFormatter,
                minWidth: 140,
            },

            {
                title: "Start Time",
                field: "start_time",
                minWidth: 180,
                hozAlign: "center",
            },

            {
                title: "End Time",
                field: "end_time",
                minWidth: 180,
                hozAlign: "center",
            },

            {
                title: "Duration",
                field: "inspection_duration",
                minWidth: 120,
                hozAlign: "center",
            },
        ],
    });

    // ---------------------------------
    // LOAD REPORT
    // ---------------------------------
    async function loadReport() {
        loading?.classList.remove("d-none");
        errorBox?.classList.add("d-none");

        try {
            const params = new URLSearchParams();

            if (startDate?.value) {
                params.append("start_date", startDate.value);
            }

            if (endDate?.value) {
                params.append("end_date", endDate.value);
            }

            // STATUS FILTER
            params.append("status", statusFilter?.value || "ALL");

            // SHIFT FILTER
            params.append("shift", shiftFilter?.value || "ALL");

            const response = await fetch(`${apiUrl}?${params.toString()}`, {
                method: "GET",
                headers: {
                    "X-Requested-With": "XMLHttpRequest",
                },
                credentials: "same-origin",
            });

            if (!response.ok) {
                throw new Error(`HTTP Error: ${response.status}`);
            }

            const result = await response.json();

            if (result.status !== "success") {
                throw new Error(result.message || "Unable to load report");
            }

            // ---------------------------------
            // LOAD SHIFT DROPDOWN
            // ---------------------------------
            if (!shiftDropdownLoaded) {
                loadShiftDropdown(result.shifts || []);
            }

            // ---------------------------------
            // UPDATE TABLE
            // ---------------------------------
            await inspectionTable.setData(result.data || []);

            // ---------------------------------
            // TOTAL COUNT
            // ---------------------------------
            if (totalCount) {
                totalCount.textContent = result.total_count ?? 0;
            }
        } catch (error) {
            console.error("PicktoLight report error:", error);

            await inspectionTable.clearData();

            if (totalCount) {
                totalCount.textContent = "0";
            }

            if (errorBox) {
                errorBox.textContent = error.message;
                errorBox.classList.remove("d-none");
            }
        } finally {
            loading?.classList.add("d-none");
        }
    }

    // ---------------------------------
    // FILTER BUTTON
    // ---------------------------------
    filterBtn?.addEventListener("click", function (event) {
        event.preventDefault();

        loadReport();
    });

    // ---------------------------------
    // CLEAR BUTTON
    // ---------------------------------
    clearBtn?.addEventListener("click", function (event) {
        event.preventDefault();

        if (startDate) startDate.value = startDateValue;
        if (endDate) endDate.value = endDateValue;

        if (statusFilter) {
            statusFilter.value = "ALL";
        }

        if (shiftFilter) {
            shiftFilter.value = "ALL";
        }

        loadReport();
    });

    // ---------------------------------
    // PDF EXPORT
    // ---------------------------------
    pdfBtn?.addEventListener("click", function () {
        inspectionTable.download(
            "pdf",
            "PicktoLight_Report.pdf",
            {
                orientation: "landscape",
                title: "PICKTOLIGHT INSPECTION REPORT",
            },
            {
                autoTable: {
                    styles: {
                        fontSize: 8,
                    },
                    theme: "grid",
                },
            },
        );
    });

    // ---------------------------------
    // EXCEL EXPORT
    // ---------------------------------
    excelBtn?.addEventListener("click", function () {
        inspectionTable.download("xlsx", "PicktoLight_Report.xlsx", {
            sheetName: "PicktoLight Report",
        });
    });

    // ---------------------------------
    // INITIAL LOAD
    // ---------------------------------
    loadReport();
});
