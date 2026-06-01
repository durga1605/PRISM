document.addEventListener("DOMContentLoaded", function () {
    // Helper: safely parse JSON from <script type="application/json"> tag by id
    function getJsonData(id) {
        const el = document.getElementById(id);
        if (el) {
            try {
                return JSON.parse(el.textContent);
            } catch (e) {
                console.error(`Error parsing JSON for ${id}`, e);
            }
        }
        return [];
    }

    // Helper: parse simple JSON object (not array)
    function getJsonDataSimple(id) {
        const el = document.getElementById(id);
        if (el) {
            try {
                return JSON.parse(el.textContent);
            } catch (e) {
                console.error(`Error parsing JSON for ${id}`, e);
            }
        }
        return null;
    }

    // --- INITIAL DATA (from server-rendered JSON tags) ---
    const revenueLossDataRaw = getJsonData("revenue_loss_data_json") || [];
    const partsUsedDataRaw = getJsonData("parts_used_data_json") || [];
    const workOrderProgressDataRaw =
        getJsonData("work_order_progress_data_json") || [];
    let planVsActualRaw = getJsonDataSimple("plan_vs_actual_json") || [];

    // keep mutable references used by theme switcher / re-renders
    let currentRevenueData = revenueLossDataRaw.slice();
    let currentPartsData = partsUsedDataRaw.slice();
    let currentWorkOrderData = workOrderProgressDataRaw.slice();

    // Transform data for Highcharts
    const revenueLossCategories = revenueLossDataRaw.map(
        (item) => `${item.work_order} - ${item.part}`,
    );
    const revenueLossData = revenueLossDataRaw.map((item) => ({
        y: item.loss,
        rejected_count: item.total_rejected,
    }));

    const partsUsedData = partsUsedDataRaw.map((item) => ({
        name: item.part_name,
        y: item.work_order_count,
    }));

    const workOrderCategories = workOrderProgressDataRaw.map(
        (item) => `${item.work_order} (${item.part})`,
    );
    const workOrderRejectedData = workOrderProgressDataRaw.map(
        (item) => item.rejected_count,
    );
    const workOrderPassedData = workOrderProgressDataRaw.map(
        (item) => item.passed_count,
    );

    const machineDescriptionOkQtyDataRaw =
        getJsonData("machine_description_ok_qty_data_json") || [];

    let currentMachineDescriptionOkQtyData =
        machineDescriptionOkQtyDataRaw.slice();

    // Render Plan vs Actual Chart (Machine-wise)
    function renderPlanVsActualChart() {
        const machineData = planVsActualRaw || [];

        if (!machineData || machineData.length === 0) {
            Highcharts.chart("plan_vs_actual_chart", {
                chart: { type: "column", height: 350 },
                title: {
                    text: "Machine-wise Plan vs Actual",
                },
                xAxis: { categories: ["No Data"] },
                yAxis: { min: 0, title: { text: "Quantity" } },
                series: [
                    {
                        name: "Planned",
                        data: [0],
                        color: "#06b6d4",
                    },
                    {
                        name: "Actual",
                        data: [0],
                        color: "#10b981",
                    },
                ],
            });
            return;
        }

        const categories = machineData.map((m) => m.machine || "Unknown");
        const plannedData = machineData.map((m) => m.planned_qty || 0);
        const actualData = machineData.map((m) => m.actual_qty || 0);

        Highcharts.chart("plan_vs_actual_chart", {
            chart: { type: "column", height: 350 },
            title: { text: "Part-wise Plan vs Actual - Today" },
            xAxis: {
                categories: categories,
                title: { text: "Machine" },
                labels: { rotation: -45, style: { fontSize: "11px" } },
            },
            yAxis: {
                min: 0,
                title: { text: "Quantity" },
            },
            tooltip: {
                shared: true,
                pointFormat:
                    '<span style="color:{series.color}">\u25CF</span> {series.name}: <b>{point.y}</b><br/>',
            },
            plotOptions: {
                column: {
                    dataLabels: {
                        enabled: true,
                        style: { fontWeight: "bold", fontSize: "10px" },
                    },
                },
            },
            series: [
                {
                    name: "Planned",
                    data: plannedData,
                    color: "#06b6d4",
                },
                {
                    name: "Actual",
                    data: actualData,
                    color: "#b93e18",
                },
            ],
        });
    }

    function renderMachineDescriptionOkQtyChart(
        dataRaw = currentMachineDescriptionOkQtyData,
    ) {
        const categories = (dataRaw || []).map(
            (item) => item.machine_description || "Unknown",
        );
        const values = (dataRaw || []).map((item) => item.ok_qty || 0);

        Highcharts.chart("machine_description_ok_qty_chart", {
            chart: { type: "column", height: 350 },
            title: { text: "Part Wise Process" },
            xAxis: {
                categories: categories,
                title: { text: "Machine Description" },
                labels: { rotation: -45, style: { fontSize: "10px" } },
            },
            yAxis: {
                min: 0,
                title: { text: "OK Qty" },
            },
            tooltip: {
                pointFormat:
                    '<span style="color:{series.color}">\u25CF</span> OK Qty: <b>{point.y}</b><br/>',
            },
            plotOptions: {
                column: {
                    dataLabels: {
                        enabled: true,
                        style: { fontWeight: "bold", fontSize: "10px" },
                    },
                },
            },
            series: [
                {
                    name: "OK Qty",
                    data: values,
                    color: "#10b981",
                },
            ],
        });
    }

    // Define themes
    const darkTheme = {
        chart: { backgroundColor: "#222738", style: { color: "#FFFFFF" } },
        title: { style: { color: "#FFFFFF" } },
        xAxis: {
            labels: { style: { color: "#CCCCCC" } },
            title: { style: { color: "#CCCCCC" } },
        },
        yAxis: {
            labels: { style: { color: "#CCCCCC" } },
            title: { style: { color: "#CCCCCC" } },
        },
        legend: { itemStyle: { color: "#CCCCCC" } },
        tooltip: { backgroundColor: "#333333", style: { color: "#FFFFFF" } },
    };

    const lightTheme = {
        chart: { backgroundColor: "#FFFFFF", style: { color: "#000000" } },
        title: { style: { color: "#000000" } },
        xAxis: {
            labels: { style: { color: "#333333" } },
            title: { style: { color: "#333333" } },
        },
        yAxis: {
            labels: { style: { color: "#333333" } },
            title: { style: { color: "#333333" } },
        },
        legend: { itemStyle: { color: "#333333" } },
        tooltip: { backgroundColor: "#F0F0F0", style: { color: "#000000" } },
    };

    // Render charts (use defaults that fall back to current datasets)
    function renderRevenueLossChart(dataRaw = currentRevenueData) {
        const categories = (dataRaw || []).map(
            (item) => `${item.work_order} - ${item.part}`,
        );
        const data = (dataRaw || []).map((item) => ({
            y: item.loss,
            rejected_count: item.total_rejected,
        }));
        Highcharts.chart("revenue_loss_data", {
            chart: { type: "column" },
            title: { text: "Revenue Loss Due to Rejection" },
            xAxis: {
                categories: categories,
                title: { text: "Work Order - Part" },
                labels: { rotation: -45, style: { fontSize: "12px" } },
            },
            yAxis: { min: 0, title: { text: "Loss (₹)" } },
            tooltip: {
                formatter: function () {
                    return `<b>${this.x}</b><br>Rejected Qty: ${
                        this.point.rejected_count
                    }<br>Loss: ₹${Highcharts.numberFormat(this.y, 2)}`;
                },
            },
            series: [
                {
                    name: "Loss",
                    data: data,
                    color: "#e74c3c",
                },
            ],
        });
    }

    function renderPartsUsedChart(dataRaw = currentPartsData) {
        const data = (dataRaw || []).map((item) => ({
            name: item.part_name,
            y: item.work_order_count,
        }));
        Highcharts.chart("parts_used_chart", {
            chart: { type: "pie" },
            title: { text: "Parts in Progress" },
            plotOptions: {
                pie: {
                    innerSize: "60%",
                    dataLabels: {
                        enabled: true,
                        format: "{point.name}: {point.y}",
                        style: { fontSize: "12px" },
                    },
                },
            },
            tooltip: {
                formatter: function () {
                    return `<b>${this.point.name}</b><br>Used in ${this.y} Work Orders`;
                },
            },
            series: [
                {
                    name: "Work Orders",
                    data: data,
                    colorByPoint: true,
                },
            ],
        });
    }

    function renderWorkOrderProgressChart(dataRaw = currentWorkOrderData) {
        const categories = (dataRaw || []).map(
            (item) => `${item.work_order} (${item.part})`,
        );
        const rejected = (dataRaw || []).map(
            (item) => item.rejected_count || 0,
        );
        const passed = (dataRaw || []).map((item) => item.passed_count || 0);
        Highcharts.chart("work_order_progress_chart", {
            chart: { type: "column" },
            title: { text: "Work Order Progress" },
            xAxis: {
                categories: categories,
                title: { text: "Work Orders" },
                labels: { style: { fontSize: "11px" } },
            },
            yAxis: {
                min: 0,
                title: { text: "Total WOQty" },
                stackLabels: {
                    enabled: true,
                    style: { fontWeight: "bold", color: "gray" },
                },
            },
            legend: { reversed: true },
            tooltip: {
                shared: true,
                pointFormat:
                    '<span style="color:{series.color}">\u25CF</span> {series.name}: <b>{point.y}</b><br/>',
            },
            plotOptions: {
                series: {
                    stacking: "normal",
                    dataLabels: {
                        enabled: true,
                        color: "white",
                        style: {
                            fontWeight: "bold",
                            textOutline: "1px contrast",
                        },
                    },
                },
            },
            series: [
                { name: "Rejected", data: rejected, color: "#e74c3c" },
                { name: "Passed", data: passed, color: "#2ecc71" },
            ],
        });
    }

    // Initial theme and initial chart draw
    let savedTheme = localStorage.getItem("selectedTheme") || "light";
    let initialTheme = savedTheme === "dark" ? darkTheme : lightTheme;
    Highcharts.setOptions(Highcharts.merge({}, initialTheme));
    renderRevenueLossChart(revenueLossDataRaw);
    renderPartsUsedChart(partsUsedDataRaw);
    renderWorkOrderProgressChart(workOrderProgressDataRaw);
    renderPlanVsActualChart();
    renderMachineDescriptionOkQtyChart();

    // loader helpers
    const loader = document.getElementById("loading-overlay");
    function showLoader() {
        if (loader) loader.classList.remove("d-none");
    }
    function hideLoader() {
        if (loader) loader.classList.add("d-none");
    }

    // button helpers
    const applyButton = document.querySelector(
        '#partFilterForm button[type="submit"]',
    );
    const clearButton = document.getElementById("clear-filters-btn");
    const processSelect = document.getElementById("process-select");
    const partSelect = document.getElementById("part-select");
    const allPartOptions = partSelect ? partSelect.innerHTML : "";
    function setButtonsDisabled(state) {
        if (applyButton) applyButton.disabled = state;
        if (clearButton) clearButton.disabled = state;
    }

    function rebuildPartOptions(parts) {
        if (!partSelect) return;
        const safeParts = Array.isArray(parts) ? parts : [];
        const options = ['<option value="">All parts</option>'];
        safeParts.forEach((part) => {
            if (part) {
                options.push(`<option value="${part}">${part}</option>`);
            }
        });
        partSelect.innerHTML = options.join("");
        partSelect.value = "";
    }

    // Dynamically filter parts based on selected process
    if (processSelect && partSelect) {
        processSelect.addEventListener("change", function () {
            const selectedProcess = (processSelect.value || "").trim();
            if (!selectedProcess) {
                partSelect.innerHTML = allPartOptions;
                partSelect.value = "";
                return;
            }

            const partsUrl = `/wipdashboard/get-parts-for-process/?process=${encodeURIComponent(selectedProcess)}`;
            fetch(partsUrl, {
                method: "GET",
                headers: {
                    "X-Requested-With": "XMLHttpRequest",
                },
            })
                .then((resp) => resp.json())
                .then((data) => {
                    rebuildPartOptions(data.parts || []);
                })
                .catch((err) => {
                    console.error("Failed to load parts for process", err);
                    partSelect.innerHTML = allPartOptions;
                    partSelect.value = "";
                });
        });
    }

    // --- AJAX filter submission (prevent full page reload) ---
    const filterForm = document.getElementById("partFilterForm");
    if (filterForm) {
        filterForm.addEventListener("submit", function (e) {
            e.preventDefault();
            const formData = new FormData(filterForm);
            const csrfToken = formData.get("csrfmiddlewaretoken");

            showLoader();
            setButtonsDisabled(true);

            fetch(window.location.href, {
                method: "POST",
                headers: {
                    "X-CSRFToken": csrfToken,
                    "X-Requested-With": "XMLHttpRequest",
                },
                body: formData,
            })
                .then((resp) => resp.json())
                .then((data) => {
                    console.log("AJAX Response received:", data);
                    console.log("Revenue loss data:", data.revenue_loss_data);
                    console.log("Parts used data:", data.parts_used_data);
                    console.log(
                        "Work order progress data:",
                        data.work_order_progress_data,
                    );

                    // Update counters
                    const ids = {
                        total_production: "total_production",
                        total_rejected: "total_rejected",
                        total_work_order: "total_work_order",
                        total_part_count: "total_part_count",
                        total_work_order_count: "total_work_order_count",
                        daily_planned_qty: "daily_planned_qty",
                    };
                    if (document.getElementById(ids.total_production))
                        document.getElementById(
                            ids.total_production,
                        ).textContent = data.total_production || 0;
                    if (document.getElementById(ids.total_rejected))
                        document.getElementById(
                            ids.total_rejected,
                        ).textContent = data.total_rejected || 0;
                    if (document.getElementById(ids.total_work_order))
                        document.getElementById(
                            ids.total_work_order,
                        ).textContent = data.total_work_order || 0;
                    if (document.getElementById(ids.total_part_count))
                        document.getElementById(
                            ids.total_part_count,
                        ).textContent = data.total_part_count || 0;
                    if (document.getElementById(ids.total_work_order_count))
                        document.getElementById(
                            ids.total_work_order_count,
                        ).textContent = data.total_work_order_count || 0;
                    if (document.getElementById(ids.daily_planned_qty))
                        document.getElementById(
                            ids.daily_planned_qty,
                        ).textContent = data.daily_planned_qty || 0;

                    // update current datasets so theme toggles use latest data
                    currentRevenueData = data.revenue_loss_data || [];
                    currentPartsData = data.parts_used_data || [];
                    currentWorkOrderData = data.work_order_progress_data || [];

                    // Update plan vs actual data from AJAX response
                    planVsActualRaw = data.machine_plan_actual || [];
                    // Rebuild machines HTML
                    const machinesContainer =
                        document.getElementById("machines-container");
                    if (machinesContainer) {
                        let html = "";
                        if (
                            Array.isArray(data.machines_data) &&
                            data.machines_data.length
                        ) {
                            data.machines_data.forEach((m) => {
                                html += `<div class="col-xl-2 col-lg-2 col-md-4 col-sm-6 position-relative machine-wrapper">
							<div class="card machine-card text-center">
								<div class="card-header">
									<h6 class="text-primary mb-0"><i class="fas fa-tools me-2 text-success"></i>${m.machine_id}</h6>
								</div>
							</div>
							<div class="machine-details-popup">
								<p class="mb-1"><strong>Part Names (${m.parts_count || (m.parts && m.parts.length) || 0}):</strong></p>
								<div class="mb-1">${(m.parts || []).map((p) => `<span class="badge bg-info me-1 mb-1">${p}</span>`).join("")}</div>
								<p class="mb-1"><strong>Work Orders (${m.work_orders_count || (m.work_orders && m.work_orders.length) || 0}):</strong></p>
								<div class="mb-1">${(m.work_orders || []).map((w) => `<span class="badge bg-warning text-dark me-1 mb-1">${w}</span>`).join("")}</div>
							</div>
						</div>`;
                            });
                        } else {
                            html = `<div class="col-12 text-center py-4"><i class="fas fa-industry fa-3x text-muted mb-3"></i><p class="text-muted">No machine data found.</p></div>`;
                        }
                        machinesContainer.innerHTML = html;
                    }

                    // Re-render charts with returned data arrays
                    console.log("Rendering charts with data:", {
                        revenue: currentRevenueData,
                        parts: currentPartsData,
                        workOrder: currentWorkOrderData,
                        machine_description_ok_qty_data:
                            data.machine_description_ok_qty_data,
                    });
                    renderRevenueLossChart(currentRevenueData);
                    renderPartsUsedChart(currentPartsData);
                    renderWorkOrderProgressChart(currentWorkOrderData);
                    renderPlanVsActualChart();
                    currentMachineDescriptionOkQtyData =
                        data.machine_description_ok_qty_data || [];
                    renderMachineDescriptionOkQtyChart();
                })
                .catch((err) => {
                    console.error("Filter request failed", err);
                })
                .finally(() => {
                    hideLoader();
                    setButtonsDisabled(false);
                });
        });
    }

    // Clear button: perform AJAX GET to fetch server default (last month)
    if (clearButton) {
        clearButton.addEventListener("click", function () {
            showLoader();
            setButtonsDisabled(true);

            fetch(window.location.href, {
                method: "GET",
                headers: {
                    "X-Requested-With": "XMLHttpRequest",
                },
            })
                .then((resp) => resp.json())
                .then((data) => {
                    // Update form inputs to reflect server defaults (if provided)
                    if (document.getElementById("start-date"))
                        document.getElementById("start-date").value =
                            data.start_date || "";
                    if (document.getElementById("end-date"))
                        document.getElementById("end-date").value =
                            data.end_date || "";
                    if (document.getElementById("part-select"))
                        document.getElementById("part-select").value =
                            data.selected_part || "";
                    if (document.getElementById("process-select"))
                        document.getElementById("process-select").value =
                            data.selected_process || "";
                    if (!data.selected_process && partSelect) {
                        partSelect.innerHTML = allPartOptions;
                        partSelect.value = "";
                    }

                    // Update counters + datasets + machines similar to apply handler
                    if (document.getElementById("total_production"))
                        document.getElementById(
                            "total_production",
                        ).textContent = data.total_production || 0;
                    if (document.getElementById("total_rejected"))
                        document.getElementById("total_rejected").textContent =
                            data.total_rejected || 0;
                    if (document.getElementById("total_work_order"))
                        document.getElementById(
                            "total_work_order",
                        ).textContent = data.total_work_order || 0;
                    if (document.getElementById("total_part_count"))
                        document.getElementById(
                            "total_part_count",
                        ).textContent = data.total_part_count || 0;
                    if (document.getElementById("total_work_order_count"))
                        document.getElementById(
                            "total_work_order_count",
                        ).textContent = data.total_work_order_count || 0;
                    if (document.getElementById("daily_planned_qty"))
                        document.getElementById(
                            "daily_planned_qty",
                        ).textContent = data.daily_planned_qty || 0;

                    currentRevenueData = data.revenue_loss_data || [];
                    currentPartsData = data.parts_used_data || [];
                    currentWorkOrderData = data.work_order_progress_data || [];

                    // Update plan vs actual data from AJAX response
                    planVsActualRaw = data.machine_plan_actual || [];

                    // Rebuild machines
                    const machinesContainer =
                        document.getElementById("machines-container");
                    if (machinesContainer) {
                        let html = "";
                        if (
                            Array.isArray(data.machines_data) &&
                            data.machines_data.length
                        ) {
                            data.machines_data.forEach((m) => {
                                html += `<div class="col-xl-2 col-lg-2 col-md-4 col-sm-6 position-relative machine-wrapper">
							<div class="card machine-card text-center">
								<div class="card-header">
									<h6 class="text-primary mb-0"><i class="fas fa-tools me-2 text-success"></i>${m.machine_id}</h6>
								</div>
							</div>
							<div class="machine-details-popup">
								<p class="mb-1"><strong>Part Names (${m.parts_count || (m.parts && m.parts.length) || 0}):</strong></p>
								<div class="mb-1">${(m.parts || []).map((p) => `<span class="badge bg-info me-1 mb-1">${p}</span>`).join("")}</div>
								<p class="mb-1"><strong>Work Orders (${m.work_orders_count || (m.work_orders && m.work_orders.length) || 0}):</strong></p>
								<div class="mb-1">${(m.work_orders || []).map((w) => `<span class="badge bg-warning text-dark me-1 mb-1">${w}</span>`).join("")}</div>
							</div>
						</div>`;
                            });
                        } else {
                            html = `<div class="col-12 text-center py-4"><i class="fas fa-industry fa-3x text-muted mb-3"></i><p class="text-muted">No machine data found.</p></div>`;
                        }
                        machinesContainer.innerHTML = html;
                    }

                    // Re-render charts with current data
                    renderRevenueLossChart(currentRevenueData);
                    renderPartsUsedChart(currentPartsData);
                    renderWorkOrderProgressChart(currentWorkOrderData);
                    renderPlanVsActualChart();
                    currentMachineDescriptionOkQtyData =
                        data.machine_description_ok_qty_data || [];
                    renderMachineDescriptionOkQtyChart();
                })
                .catch((err) => {
                    console.error("Clear request failed", err);
                })
                .finally(() => {
                    hideLoader();
                    setButtonsDisabled(false);
                });
        });
    }

    // Toggle filters
    const toggleButton = document.getElementById("toggle-filters-btn");
    const filtersSection = document.getElementById("date-filters");
    const buttonText = document.getElementById("filter-btn-text");

    if (toggleButton && filtersSection && buttonText) {
        buttonText.textContent = filtersSection.classList.contains("hidden")
            ? "Show Filters"
            : "Hide Filters";
        toggleButton.addEventListener("click", function () {
            filtersSection.classList.toggle("hidden");
            buttonText.textContent = filtersSection.classList.contains("hidden")
                ? "Show Filters"
                : "Hide Filters";
        });
    }

    // Theme switcher buttons
    document.querySelectorAll('[data-setting="color-mode"]').forEach((btn) => {
        btn.addEventListener("click", () => {
            const mode = btn.getAttribute("data-value");
            const theme = mode === "dark" ? darkTheme : lightTheme;
            localStorage.setItem("selectedTheme", mode);
            Highcharts.setOptions(Highcharts.merge({}, theme));
            // Use current* datasets which contain the filtered data
            renderRevenueLossChart(currentRevenueData);
            renderPartsUsedChart(currentPartsData);
            renderWorkOrderProgressChart(currentWorkOrderData);
            renderPlanVsActualChart();
            renderMachineDescriptionOkQtyChart();
        });
    });
});