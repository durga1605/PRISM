const PM = (() => {
  const d = document.getElementById("planning-master-meta")?.dataset || {};
  return {
    getMachineNames: d.urlGetMachineNames || "",
    getMachineStatusTpl: d.urlGetMachineStatusTpl || "",
    checkPlanningMonthUpload: d.urlCheckPlanningMonthUpload || "",
    uploadPlanningFile: d.urlUploadPlanningFile || "",
    getFilterOptions: d.urlGetFilterOptions || "",
    getPlanningFilter: d.urlGetPlanningFilter || "",
    getPlanningDataTpl: d.urlGetPlanningDataTpl || "",
    updatePlanningRow: d.urlUpdatePlanningRow || "",
    deletePlanningData: d.urlDeletePlanningData || "",
    getMachinesFromPms: d.urlGetMachinesFromPms || "",
    getTodayPlannedParts: d.urlGetTodayPlannedParts || "",
    getDailyPlanEntries: d.urlGetDailyPlanEntries || "",
    updateDailyPlanMachine: d.urlUpdateDailyPlanMachine || "",
    dailyPlanMachineEditHistory: d.urlDailyPlanMachineEditHistory || "",
    saveDailyPlan: d.urlSaveDailyPlan || "",
    getMachinesForPart: d.urlGetMachinesForPart || "",
  };
})();

let currentPlanningData = [];
    let filteredData = [];
    let currentPage = 1;
    let currentPlanningId = null;
    let allMachines = [];
    let masterMachineList = [];
    let machineStatuses = {};
    const itemsPerPage = 10;

    document.addEventListener('DOMContentLoaded', async function () {
        await loadMachineList();
        initializeUploadForm();
        initializeFilters();
        initializeHistoryButtons();
        initializeDailyPlanTab();
        const saveEditMachineBtn = document.getElementById('saveEditMachineBtn');
        if (saveEditMachineBtn) {
            saveEditMachineBtn.addEventListener('click', saveEditedMachine);
        }
        loadPlanningData();
    });

    // Load machine names for dropdowns
    async function loadMachineList() {
        try {
            const response = await fetch(PM.getMachineNames);
            const result = await response.json();
            allMachines = result.machines || [];
            const normalized = (allMachines || [])
                .map(m => String(m || '').trim())
                .filter(Boolean);
            masterMachineList = [...new Set(normalized)].sort();
        } catch (error) {
            console.error('Failed to load machine list:', error);
            showToast('Unable to load machines. You can still update after saving.', 'warning');
        }
    }

    // Get machine status for a row
    async function fetchMachineStatus(machineName) {
        if (!machineName) return 'Unknown';

        if (machineStatuses[machineName]) {
            return machineStatuses[machineName];
        }

        try {
            const response = await fetch(PM.getMachineStatusTpl.replace('PLACEHOLDER', encodeURIComponent(machineName)));
            const result = await response.json();
            const status = result.machine_status || 'Unknown';
            machineStatuses[machineName] = status;
            return status;
        } catch (error) {
            console.error('Failed to fetch machine status for', machineName, error);
            return 'Unknown';
        }
    }

    // Show file information
    function showFileInfo(file) {
        const filePreview = document.getElementById('filePreview');
        const fileName = document.getElementById('fileName');
        const fileSize = document.getElementById('fileSize');

        if (!filePreview || !fileName || !fileSize) return;

        fileName.textContent = file.name;
        fileSize.textContent = formatFileSize(file.size);
        filePreview.classList.remove('d-none');
    }

    // Format file size
    function formatFileSize(bytes) {
        if (bytes === 0) return '0 Bytes';
        const k = 1024;
        const sizes = ['Bytes', 'KB', 'MB', 'GB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
    }

    // Initialize upload form
    function initializeUploadForm() {
        const uploadForm = document.getElementById('uploadForm');
        const fileInput = document.getElementById('planningFile');
        const monthSelect = document.getElementById('planningMonthSelect');
        const uploadBtn = document.getElementById('uploadBtn');
        const uploadLockMessage = document.getElementById('uploadLockMessage');
        const removeUploadBtn = document.getElementById('removeUploadBtn');
        let existingPlanningId = '';

        if (!uploadForm) {
            console.error("Upload form not found");
            return;
        }

        async function checkMonthUploadLock() {
            if (!monthSelect || !monthSelect.value) {
                if (fileInput) fileInput.disabled = false;
                if (uploadBtn) uploadBtn.disabled = false;
                if (uploadLockMessage) uploadLockMessage.textContent = '';
                if (removeUploadBtn) removeUploadBtn.classList.add('d-none');
                return;
            }
            try {
                const year = new Date().getFullYear();
                const params = new URLSearchParams({
                    month: monthSelect.value,
                    year: String(year)
                });
                const response = await fetch(`${PM.checkPlanningMonthUpload}?${params.toString()}`);
                const result = await response.json();
                const isAdmin = !!result.is_admin;

                if (result.status && result.exists) {
                    existingPlanningId = result.planning_id || '';
                    if (fileInput) fileInput.disabled = true;
                    if (uploadBtn) uploadBtn.disabled = true;
                    if (uploadLockMessage) {
                        uploadLockMessage.textContent = `Already uploaded file for ${result.month}-${result.year}: ${result.filename || '-'}`;
                    }
                    if (removeUploadBtn) {
                        if (isAdmin) {
                            removeUploadBtn.classList.remove('d-none');
                        } else {
                            removeUploadBtn.classList.add('d-none');
                        }
                    }
                } else {
                    existingPlanningId = '';
                    if (fileInput) fileInput.disabled = false;
                    if (uploadBtn) uploadBtn.disabled = false;
                    if (uploadLockMessage) uploadLockMessage.textContent = '';
                    if (removeUploadBtn) removeUploadBtn.classList.add('d-none');
                }
            } catch (error) {
                console.error('Failed to check month upload lock:', error);
            }
        }

        if (monthSelect) {
            monthSelect.addEventListener('change', checkMonthUploadLock);
        }

        if (removeUploadBtn) {
            removeUploadBtn.addEventListener('click', async () => {
                if (!monthSelect || !monthSelect.value) {
                    showToast('Please select month', 'warning');
                    return;
                }
                const year = new Date().getFullYear();
                if (!confirm(`Remove uploaded planning file for ${monthSelect.value}-${year}?`)) {
                    return;
                }
                if (!existingPlanningId) {
                    showToast('No uploaded file id found for selected month', 'warning');
                    return;
                }
                try {
                    const body = new URLSearchParams({
                        planning_id: existingPlanningId
                    });
                    const response = await fetch(PM.deletePlanningData, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/x-www-form-urlencoded',
                            'X-CSRFToken': getCSRFToken()
                        },
                        body: body.toString()
                    });
                    const text = await response.text();
                    let result = null;
                    try {
                        result = JSON.parse(text);
                    } catch (parseErr) {
                        throw new Error(`Unexpected non-JSON response (status ${response.status})`);
                    }
                    if (result.status) {
                        showToast(result.message, 'success');
                        if (fileInput) fileInput.value = '';
                        existingPlanningId = '';
                        await checkMonthUploadLock();
                    } else {
                        showToast(result.message || 'Failed to remove upload', 'danger');
                    }
                } catch (err) {
                    showToast('Error removing upload: ' + err.message, 'danger');
                }
            });
        }
        checkMonthUploadLock();

        if (fileInput) {
            let uploadNoteShown = false;
            fileInput.addEventListener('click', (e) => {
                if (uploadNoteShown) return;
                e.preventDefault();

                const uploadNoteMessage = [
                    "Note:",
                    "",
                    "1. Make sure all fields are filled.",
                    "2. Only input machines existing on shopfloor.",
                    "3. Machine and Daily total count should be added.",
                    "4. Download and use sample template for reference.",
                    "5. Double check before uploading."
                ].join("\n");
                if (typeof Swal !== "undefined") {
                    Swal.fire({
                        icon: "info",
                        title: "Note",
                        html: `
                            <ol style="text-align:left; margin:0; padding-left: 1.25rem;">
                                <li>Make sure all fields are filled.</li>
                                <li>Only input machines existing on shopfloor.</li>
                                <li>Machine and Daily total count should be added.</li>
                                <li>Download and use sample template for reference.</li>
                                <li>Double check before uploading.</li>
                            </ol>
                        `,
                        showCloseButton: true,
                        showConfirmButton: false,
                        allowOutsideClick: false,
                        allowEscapeKey: false
                    }).then(() => {
                        uploadNoteShown = true;
                        setTimeout(() => fileInput.click(), 0);
                    });
                    return;
                }
                alert(uploadNoteMessage);

                uploadNoteShown = true;
                setTimeout(() => fileInput.click(), 0);
            });
        }

        uploadForm.addEventListener('submit', async (e) => {
            e.preventDefault();

            if (monthSelect && !monthSelect.value) {
                showToast('Please select month', 'warning');
                return;
            }

            if (!fileInput.files.length) {
                showToast('Please select a file to upload', 'warning');
                return;
            }

            const selectedFile = fileInput.files[0];
            if (!selectedFile.name.toLowerCase().endsWith('.xlsx')) {
                showToast('Only .xlsx format is accepted', 'warning');
                return;
            }

            const formData = new FormData(uploadForm);

            // Show loading state
            const uploadBtnText = document.getElementById('uploadBtnText');
            const uploadBtnSpinner = document.getElementById('uploadBtnSpinner');

            uploadBtn.disabled = true;
            uploadBtnText.classList.add('d-none');
            uploadBtnSpinner.classList.remove('d-none');

            try {
                const response = await fetch(PM.uploadPlanningFile, {
                    method: 'POST',
                    body: formData,
                    headers: {
                        'X-CSRFToken': getCSRFToken()
                    }
                });

                const result = await response.json();

                if (result.status) {
                    showToast(result.message, 'success');
                    // Keep data tab refreshed
                    document.getElementById('data-tab').click();
                    loadPlanningData(result.planning_id);
                    // Auto show Daily Plan rows generated from uploaded file
                    const today = new Date().toISOString().split('T')[0];
                    document.getElementById('dailyplan-tab').click();
                    await loadDailyPlanEntries('', today);
                    // Reset form
                    uploadForm.reset();
                    const filePreviewEl = document.getElementById('filePreview');
                    if (filePreviewEl) filePreviewEl.classList.add('d-none');
                } else {
                    showToast(result.message, 'danger');
                }
            } catch (error) {
                showToast('Error uploading file: ' + error.message, 'danger');
            } finally {
                uploadBtn.disabled = false;
                uploadBtnText.classList.remove('d-none');
                uploadBtnSpinner.classList.add('d-none');
            }
        });
    }

    // Get CSRF token
    function getCSRFToken() {
        return document.querySelector('[name=csrfmiddlewaretoken]').value;
    }

    // Initialize filters
    function initializeFilters() {
        document.getElementById('applyFilters').addEventListener('click', applyFilters);
        document.getElementById('resetFilters').addEventListener('click', resetFilters);
        document.getElementById('refreshData').addEventListener('click', () => loadPlanningData());
        document.getElementById('exportData').addEventListener('click', exportData);

        // Add event listeners for month/year changes to update machines and parts, then apply filters
        document.getElementById('filterMonth').addEventListener('change', async () => {
            await updateFiltersForMonthYear();
            applyFilters();
        });
        document.getElementById('filterYear').addEventListener('change', async () => {
            await updateFiltersForMonthYear();
            applyFilters();
        });

        // Add event listeners for machine and part changes to auto-apply filters
        document.getElementById('filterMachine').addEventListener('change', applyFilters);
        document.getElementById('filterPart').addEventListener('change', applyFilters);
    }

    // Update machines and parts dropdowns when month/year changes
    async function updateFiltersForMonthYear() {
        const month = document.getElementById('filterMonth').value;
        const year = document.getElementById('filterYear').value;

        if (!month || !year) {
            document.getElementById('filterMachine').innerHTML = '<option value="">All Machines</option>';
            document.getElementById('filterPart').innerHTML = '<option value="">All Parts</option>';
            return;
        }

        try {
            let url = PM.getFilterOptions;
            let params = new URLSearchParams();
            params.append('month', month);
            params.append('year', year);

            const response = await fetch(url + '?' + params.toString());
            const result = await response.json();

            if (result.status) {
                const machineSelect = document.getElementById('filterMachine');
                const partSelect = document.getElementById('filterPart');

                // ✅ Machines
                machineSelect.innerHTML =
                    '<option value="">All Machines</option>' +
                    result.machines.map(m => `<option value="${m}">${m}</option>`).join('');

                // ✅ Parts
                partSelect.innerHTML =
                    '<option value="">All Parts</option>' +
                    result.parts.map(p => `<option value="${p}">${p}</option>`).join('');

                // Reset selections
                machineSelect.value = "";
                partSelect.value = "";
            }

        } catch (error) {
            console.error('Error loading filter options:', error);
        }
    }



    // Apply filters
    async function applyFilters() {
        const month = document.getElementById('filterMonth').value;
        const year = document.getElementById('filterYear').value;
        const machine = document.getElementById('filterMachine').value;
        const part = document.getElementById('filterPart').value;

        // If month and year are selected, fetch data for that period first
        if (month && year) {
            try {
                let url = PM.getPlanningFilter;
                let params = new URLSearchParams();
                params.append('month', month);
                params.append('year', year);
                if (machine) params.append('machine_id', machine);
                if (part) params.append('part_no', part);

                const response = await fetch(url + '?' + params.toString());
                const result = await response.json();

                if (result.status && result.data.length) {
                    // Combine all data and extract summary_row from first document
                    let summaryRow = null;
                    if (result.data[0] && result.data[0].summary_row) {
                        summaryRow = result.data[0].summary_row;
                    }

                    // Store summary_row globally for use in renderTable
                    window.currentSummaryRow = summaryRow;

                    currentPlanningData = result.data.flatMap(doc =>
                        (doc.data || []).map(row => ({
                            ...row,
                            planning_id: doc._id,
                            planning_month: doc.planning_month,
                            planning_year: doc.planning_year
                        }))
                    );
                    filteredData = [...currentPlanningData];

                    // Update machines and parts dropdowns
                    const machines = [...new Set(currentPlanningData.map(r => r.Machine_ID || r.Machine_Number || r.Customer).filter(Boolean))];
                    const parts = [...new Set(currentPlanningData.map(r => r.Planned_Part_No || r.Part_No || r.Project).filter(Boolean))];



                    // Re-apply machine and part filters if selected
                    if (machine || part) {
                        filteredData = currentPlanningData.filter(row => {
                            const rowMachine = row.Machine_ID || row.Machine_Number || row.Customer || '';
                            if (machine && rowMachine !== machine) return false;
                            const rowPart = row.Planned_Part_No || row.Part_No || row.Project || '';
                            if (part && rowPart !== part) return false;
                            return true;
                        });
                    }

                    currentPage = 1;
                    renderTable();
                    updatePagination();
                    showToast(`Found ${filteredData.length} matching records`, 'info');
                } else {
                    // No data for selected month/year
                    currentPlanningData = [];
                    filteredData = [];
                    document.getElementById('filterMachine').innerHTML = '<option value="">All Machines</option>';
                    document.getElementById('filterPart').innerHTML = '<option value="">All Parts</option>';
                    currentPage = 1;
                    renderTable();
                    showToast('No data found for selected month/year', 'warning');
                }
            } catch (error) {
                console.error('Error applying filters:', error);
                showToast('Error applying filters', 'error');
            }
        } else {
            // If no month/year selected, filter the currently loaded data
            filteredData = currentPlanningData.filter(row => {
                // Month filter - check planning_month field
                if (month && row.planning_month !== month) return false;
                // Year filter - check planning_year field
                if (year && row.planning_year != year) return false;
                // Machine filter - check multiple possible field names
                const rowMachine = row.Machine_ID || row.Machine_Number || row.Customer || '';
                if (machine && rowMachine !== machine) return false;
                // Part filter - check multiple possible field names
                const rowPart = row.Planned_Part_No || row.Part_No || row.Project || '';
                if (part && rowPart !== part) return false;
                return true;
            });

            currentPage = 1;
            renderTable();
            showToast(`Found ${filteredData.length} matching records`, 'info');
        }
    }

    // Reset filters
    function resetFilters() {
        document.getElementById('filterMonth').value = '';
        document.getElementById('filterYear').value = '';
        document.getElementById('filterMachine').value = '';
        document.getElementById('filterPart').value = '';

        filteredData = [...currentPlanningData];
        currentPage = 1;
        renderTable();
    }
    // Load planning data
    async function loadPlanningData(planningId = null) {

        currentPlanningId = planningId || null;

        const tableBody = document.getElementById('planningTableBody');

        tableBody.innerHTML = `
<tr>
<td colspan="6" class="text-center py-5">
<span class="loading-spinner"></span>
<p class="mt-2">Loading data...</p>
</td>
</tr>
`;

        try {

            let url = PM.getPlanningFilter;
            let params = new URLSearchParams();

            if (planningId) {

                // Get specific planning data

                const response = await fetch(PM.getPlanningDataTpl.replace('PLACEHOLDER', planningId));

                const result = await response.json();

                if (result.status) {

                    // Extract summary_row if available
                    if (result.data && result.data.summary_row) {
                        window.currentSummaryRow = result.data.summary_row;
                    }

                    currentPlanningData = (result.data.data || []).map(row => ({
                        ...row,
                        planning_id: planningId,
                        planning_month: result.data.planning_month,
                        planning_year: result.data.planning_year
                    }));
                    filteredData = [...currentPlanningData];

                    await Promise.all(currentPlanningData.map(async (row) => {
                        if (row.Machine_ID) {
                            machineStatuses[row.Machine_ID] = await fetchMachineStatus(row.Machine_ID);
                        }
                    }));

                    populateFilters();
                    renderTable();
                    updatePagination();

                }

            }

            else {

                // Get all filtered data

                const month = document.getElementById('filterMonth').value;
                const year = document.getElementById('filterYear').value;
                const machine = document.getElementById('filterMachine').value;
                const part = document.getElementById('filterPart').value;

                if (month) params.append('month', month);
                if (year) params.append('year', year);
                if (machine) params.append('machine_id', machine);
                if (part) params.append('part_no', part);

                const response = await fetch(url + '?' + params.toString());
                const result = await response.json();

                if (result.status && result.data.length) {

                    // Combine all data and extract summary_row from first document
                    let summaryRow = null;
                    if (result.data[0] && result.data[0].summary_row) {
                        summaryRow = result.data[0].summary_row;
                    }

                    // Store summary_row globally for use in renderTable
                    window.currentSummaryRow = summaryRow;

                    currentPlanningData = result.data.flatMap(doc =>
                        (doc.data || []).map(row => ({
                            ...row,
                            planning_id: doc._id,
                            planning_month: doc.planning_month,
                            planning_year: doc.planning_year
                        }))
                    );
                    filteredData = [...currentPlanningData];

                    await Promise.all(currentPlanningData.map(async (row) => {
                        if (row.Machine_ID) {
                            machineStatuses[row.Machine_ID] = await fetchMachineStatus(row.Machine_ID);
                        }
                    }));

                    populateFilters();
                    renderTable();
                    updatePagination();

                }

                else {

                    tableBody.innerHTML = `
<tr>
<td colspan="6" class="text-center text-muted py-5">
<i class="fa fa-inbox fs-1 d-block mb-3"></i>
No data available
</td>
</tr>
`;

                }

            }

        }

        catch (error) {

            console.error('Error loading data:', error);

            tableBody.innerHTML = `
<tr>
<td colspan="6" class="text-center text-danger py-5">
Error loading data
</td>
</tr>
`;

        }

    }


    // Populate filter dropdowns (only Machine and Part - Month/Year are static)
    function populateFilters() {

        // Get unique machines and parts from the data
        const machines = [...new Set(currentPlanningData.map(r => r.Machine_ID || r.Machine_Number || r.Customer).filter(Boolean))];
        const parts = [...new Set(currentPlanningData.map(r => r.Planned_Part_No || r.Part_No || r.Project).filter(Boolean))];

        const machineSelect = document.getElementById('filterMachine');
        const partSelect = document.getElementById('filterPart');

        // Only populate Machine and Part dropdowns (Month and Year have static options)
        machineSelect.innerHTML =
            '<option value="">All Machines</option>' +
            machines.map(m => `<option value="${m}">${m}</option>`).join('');

        partSelect.innerHTML =
            '<option value="">All Parts</option>' +
            parts.map(p => `<option value="${p}">${p}</option>`).join('');

    }


    // Render table
    function renderTable() {

        const tableBody = document.getElementById('planningTableBody');

        // Update summary cards
        const viewDataMonthlyQty = document.getElementById('viewDataMonthlyQty');
        const viewDataDailyQty = document.getElementById('viewDataDailyQty');
        const viewDataTotalParts = document.getElementById('viewDataTotalParts');
        const viewDataMonthlyLabel = document.getElementById('viewDataMonthlyLabel');
        const viewDataDailyLabel = document.getElementById('viewDataDailyLabel');

        // Get today's date for daily planned qty lookup
        const today = new Date();
        const todayDay = today.getDate();
        const todayMonthName = today.toLocaleString('en-US', { month: 'short' }).toUpperCase();
        const todayDateKey = todayDay + '-' + todayMonthName;  // e.g., "17-MAR"
        const currentMonthName = today.toLocaleString('en-US', { month: 'long' }).toUpperCase();
        const currentYear = today.getFullYear();

        // Update labels to show current month and date
        if (viewDataMonthlyLabel) {
            viewDataMonthlyLabel.textContent = currentMonthName + ' ' + currentYear + ' Planned Qty';
        }
        if (viewDataDailyLabel) {
            viewDataDailyLabel.textContent = todayDateKey + ' Planned Qty';
        }

        if (filteredData.length > 0) {
            // Check if we have summary_row with correct totals (from Excel SUM row)
            const summaryRow = window.currentSummaryRow || null;

            // Calculate totals from filtered data
            let totalMonthlyQty = 0;  // Total Qty for the month
            let totalDailyQty = 0;    // Today's specific planned qty from Date_Values
            const uniqueParts = new Set();

            // If summary_row exists, use it for totals (it's the SUM from Excel)
            if (summaryRow) {
                totalMonthlyQty = summaryRow.Total_Qty || 0;
                const summaryDateValues = summaryRow.Date_Values || {};
                // Try different key formats for today
                if (summaryDateValues[todayDay]) {
                    totalDailyQty = summaryDateValues[todayDay];
                } else if (summaryDateValues[String(todayDay)]) {
                    totalDailyQty = summaryDateValues[String(todayDay)];
                } else if (summaryDateValues[todayDateKey]) {
                    totalDailyQty = summaryDateValues[todayDateKey];
                }
                // Count unique parts from regular data
                filteredData.forEach(row => {
                    const partNo = row.Planned_Part_No || row.Part_No || row.Project || '';
                    if (partNo) uniqueParts.add(partNo);
                });
            } else {
                // Fallback: calculate from individual rows
                filteredData.forEach(row => {
                    // Total Qty for the month - from Total_Qty field in Excel
                    const totalQty = row.Total_Qty || row.total_planned_qty || 0;
                    // Today's specific planned qty - look up from Date_Values
                    let todayQty = 0;
                    const dateValues = row.Date_Values || {};

                    // 🔥 Always use numeric key FIRST
                    if (dateValues[String(todayDay)]) {
                        todayQty = dateValues[String(todayDay)];
                    }
                    else if (dateValues[todayDay]) {
                        todayQty = dateValues[todayDay];
                    }
                    // fallback (not really needed)
                    else if (dateValues[todayDateKey]) {
                        todayQty = dateValues[todayDateKey];
                    }
                    const partNo = row.Planned_Part_No || row.Part_No || row.Project || '';

                    totalMonthlyQty += parseInt(totalQty) || 0;
                    totalDailyQty += parseInt(todayQty) || 0;
                    if (partNo) uniqueParts.add(partNo);
                });
            }

            if (viewDataMonthlyQty) viewDataMonthlyQty.textContent = totalMonthlyQty.toLocaleString();
            if (viewDataDailyQty) viewDataDailyQty.textContent = totalDailyQty.toLocaleString();
            if (viewDataTotalParts) viewDataTotalParts.textContent = uniqueParts.size;
        } else {
            if (viewDataMonthlyQty) viewDataMonthlyQty.textContent = '0';
            if (viewDataDailyQty) viewDataDailyQty.textContent = '0';
            if (viewDataTotalParts) viewDataTotalParts.textContent = '0';
        }

        if (!filteredData.length) {

            tableBody.innerHTML = `
<tr>
<td colspan="12" class="text-center text-muted py-5">
<i class="fa fa-inbox fs-1 d-block mb-3"></i>
No data available
</td>
</tr>
`;

            return;

        }

        const start = (currentPage - 1) * itemsPerPage;
        const end = start + itemsPerPage;

        const pageData = filteredData.slice(start, end);

        tableBody.innerHTML = pageData.map(row => {

            const achievement = row.achievement_percentage || 0;

            let statusClass = 'status-pending';
            let statusText = row.performance_status || 'Pending';

            if (achievement >= 100) {
                statusClass = 'status-completed';
                statusText = 'Completed';
            }

            else if (achievement >= 80) {
                statusClass = 'status-progress';
                statusText = 'In Progress';
            }

            const machineId = row.Machine_ID || '';
            const machineOptions = allMachines.map(machine => {
                const selected = machine === machineId ? 'selected' : '';
                return `<option value="${machine}" ${selected}>${machine}</option>`;
            }).join('');

            const dailyTarget = row.daily_target || row.Scheduled_Qty || row.Target_Qty || 0;

            return `
<tr>
<!-- <td>${row.Date || '-'}</td> -->
<td>${row.Machine_ID || row.Machine_Number || '-'}</td>
<td>${row.Planned_Part_No || row.Project || '-'}</td>
<td>${row.Schedule_Qty || row.Scheduled_Qty || 0}</td>
<!-- <td>${row.Output_Per_Day || row.planned_qty_per_day || 0}</td> -->
<td>${row.Total_Qty || row.total_planned_qty || 0}</td>
</tr>
`;

        }).join('');

        document.getElementById('showingStart').textContent = filteredData.length ? start + 1 : 0;
        document.getElementById('showingEnd').textContent = Math.min(end, filteredData.length);
        document.getElementById('totalItems').textContent = filteredData.length;

    }
    // Get progress color
    function getProgressColor(percentage) {

        if (percentage >= 100) return '#10b981';
        if (percentage >= 80) return '#f59e0b';

        return '#ef4444';

    }

    async function onMachineChange(rowNumber) {
        const select = document.getElementById(`machineSelect-${rowNumber}`);
        if (!select) return;

        const machineName = select.value;
        const status = await fetchMachineStatus(machineName);
        document.getElementById(`machineStatus-${rowNumber}`).textContent = status;
    }

    async function updateMachineForRow(rowNumber, planningId = null) {

        planningId = planningId || currentPlanningId;

        if (!planningId) {
            showToast('Please select or upload a plan first', 'warning');
            return;
        }

        const select = document.getElementById(`machineSelect-${rowNumber}`);
        if (!select) return;

        const selectedMachine = select.value;

        if (!selectedMachine) {
            showToast('Please select a machine before updating', 'warning');
            return;
        }

        try {

            const payload = new URLSearchParams();
            payload.append('planning_id', planningId);
            payload.append('row_number', rowNumber);
            payload.append('field_name', 'Machine_ID');
            payload.append('field_value', selectedMachine);

            const response = await fetch(PM.updatePlanningRow, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': getCSRFToken(),
                    'Content-Type': 'application/x-www-form-urlencoded',
                },
                body: payload.toString(),
            });

            const result = await response.json();

            if (result.status) {
                showToast('Machine updated successfully', 'success');
            } else {
                showToast(result.message || 'Update failed', 'danger');
            }

        } catch (error) {
            console.error(error);
            showToast('Error updating row', 'danger');
        }
    }

    // Update pagination
    function updatePagination() {

        const totalPages = Math.ceil(filteredData.length / itemsPerPage);

        const pagination = document.getElementById('pagination');
        const container = document.getElementById('paginationContainer');

        if (filteredData.length <= itemsPerPage) {

            container.classList.add('d-none');
            return;

        }

        container.classList.remove('d-none');

        let paginationHTML = '';

        // Previous button
        paginationHTML += `
<li class="page-item ${currentPage === 1 ? 'disabled' : ''}">
<a class="page-link" href="javascript:void(0)" onclick="changePage(${currentPage - 1})">Previous</a>
</li>
`;

        // Page numbers
        for (let i = 1; i <= totalPages; i++) {

            if (i === 1 || i === totalPages || (i >= currentPage - 2 && i <= currentPage + 2)) {

                paginationHTML += `
<li class="page-item ${i === currentPage ? 'active' : ''}">
<a class="page-link" href="javascript:void(0)" onclick="changePage(${i})">${i}</a>
</li>
`;

            }

            else if (i === currentPage - 3 || i === currentPage + 3) {

                paginationHTML += `
<li class="page-item disabled">
<span class="page-link">...</span>
</li>
`;

            }

        }

        // Next button
        paginationHTML += `
<li class="page-item ${currentPage === totalPages ? 'disabled' : ''}">
<a class="page-link" href="javascript:void(0)" onclick="changePage(${currentPage + 1})">Next</a>
</li>
`;

        pagination.innerHTML = paginationHTML;

    }


    // Change page
    function changePage(page) {

        const totalPages = Math.ceil(filteredData.length / itemsPerPage);

        if (page < 1 || page > totalPages) return;

        currentPage = page;

        renderTable();
        updatePagination();

    }


    // Initialize history buttons
    function initializeHistoryButtons() {

        document.querySelectorAll('.view-data').forEach(btn => {

            btn.addEventListener('click', async (e) => {

                const id = e.currentTarget.dataset.id;

                const modal = new bootstrap.Modal(document.getElementById('viewDataModal'));
                modal.show();

                try {

                    const response = await fetch(PM.getPlanningDataTpl.replace('PLACEHOLDER', id));

                    const result = await response.json();

                    if (result.status) {

                        const data = result.data.data || [];

                        document.getElementById('modalDataContent').innerHTML = renderModalTable(data);

                    }

                }

                catch (error) {

                    document.getElementById('modalDataContent').innerHTML =
                        '<p class="text-danger">Error loading data</p>';

                }

            });

        });


        document.querySelectorAll('.delete-data').forEach(btn => {

            btn.addEventListener('click', async (e) => {

                const id = e.currentTarget.dataset.id;

                if (confirm('Are you sure you want to delete this planning data?')) {

                    try {

                        const formData = new FormData();

                        formData.append('planning_id', id);

                        const response = await fetch(PM.deletePlanningData, {
                            method: 'POST',
                            body: formData,
                            headers: { 'X-CSRFToken': getCSRFToken() }
                        });

                        const result = await response.json();

                        if (result.status) {

                            showToast('Data deleted successfully', 'success');

                            location.reload();

                        }

                        else {

                            showToast(result.message, 'danger');

                        }

                    }

                    catch (error) {

                        showToast('Error deleting data', 'danger');

                    }

                }

            });

        });

    }


    // Render modal table
    function renderModalTable(data) {

        if (!data.length)
            return '<p class="text-muted">No data available</p>';

        let html = '<div class="table-responsive"><table class="table table-sm table-bordered">';

        html += '<thead><tr>';

        Object.keys(data[0]).forEach(key => {

            if (!['row_number', 'planning_month', 'planning_year'].includes(key)) {

                html += `<th>${key}</th>`;

            }

        });

        html += '</tr></thead><tbody>';

        data.forEach(row => {

            html += '<tr>';

            Object.entries(row).forEach(([key, value]) => {

                if (!['row_number', 'planning_month', 'planning_year'].includes(key)) {

                    html += `<td>${value}</td>`;

                }

            });

            html += '</tr>';

        });

        html += '</tbody></table></div>';

        return html;

    }

    function showToast(message, type = "info") {
        const iconMap = {
            success: "success",
            danger: "error",
            warning: "warning",
            info: "info"
        };

        if (typeof Swal !== "undefined") {
            Swal.fire({
                icon: iconMap[type] || "info",
                text: message,
                showCloseButton: true,
                showConfirmButton: false,
                allowOutsideClick: false,
                allowEscapeKey: false,
                timer: null
            });
            return;
        }

        alert(message);
    }
    function exportData() {

        if (!filteredData.length) {
            showToast("No data to export", "warning");
            return;
        }

        let csv = [];

        // headers
        const headers = [
            "Date", "Day", "Shift", "Machine ID", "Machine Name",
            "Part No", "Part Name", "Target Qty", "Actual Qty", "Achievement", "Status"
        ];

        csv.push(headers.join(","));

        // rows
        filteredData.forEach(row => {

            const achievement = row.achievement_percentage || 0;

            let status = "Pending";

            if (achievement >= 100) {
                status = "Completed";
            }
            else if (achievement >= 80) {
                status = "In Progress";
            }

            csv.push([
                row.Date || '',
                row.Day || '',
                row.Shift || '',
                row.Machine_ID || '',
                row.Machine_Name || '',
                row.Part_No || '',
                row.Part_Name || '',
                row.Target_Qty || 0,
                status
            ].join(","));

        });

        // create download file
        const csvFile = new Blob([csv.join("\n")], { type: "text/csv" });

        const downloadLink = document.createElement("a");
        downloadLink.href = URL.createObjectURL(csvFile);
        downloadLink.download = "production_planning.csv";

        document.body.appendChild(downloadLink);
        downloadLink.click();
        document.body.removeChild(downloadLink);

    }

    // ================== Daily Plan Tab Functions ==================

    // Store global data
    window.dailyPlanData = null;
    window.dailyPlanEntriesAll = [];

    // Initialize Daily Plan tab
    function initializeDailyPlanTab() {
        const dailyPlanDate = document.getElementById('dailyPlanDate');

        // Block future dates (keep only current-day and past-day)
        if (dailyPlanDate) {
            const today = new Date().toISOString().split('T')[0];
            dailyPlanDate.max = today;
            if (!dailyPlanDate.value) dailyPlanDate.value = today;
        }

        // Handle date filter change
        if (dailyPlanDate) {
            dailyPlanDate.addEventListener('change', async () => {
                const date = dailyPlanDate.value;
                // Safety: never request future date
                const today = new Date().toISOString().split('T')[0];
                if (date && date > today) {
                    showToast('Future dates not allowed', 'warning');
                    dailyPlanDate.value = today;
                    await loadDailyPlanEntries('', today);
                    return;
                }
                await loadDailyPlanEntries('', date);
            });
        }

        // Load machines from PMS_machine_info and planned parts when tab is clicked
        const dailyPlanTab = document.getElementById('dailyplan-tab');
        if (dailyPlanTab) {
            dailyPlanTab.addEventListener('show.bs.tab', async () => {
                const date = dailyPlanDate ? dailyPlanDate.value : '';
                await loadDailyPlanEntries('', date);
            });
        }

        const machineFilter = document.getElementById('dailyPlanMachineFilter');
        const partFilter = document.getElementById('dailyPlanPartFilter');
        if (machineFilter) machineFilter.addEventListener('change', applyDailyPlanFilters);
        if (partFilter) partFilter.addEventListener('change', applyDailyPlanFilters);
    }

    // Load Machines from PMS Machine Info
    async function loadMachinesFromPMS() {
        const machineFilter = document.getElementById('machineFilter');

        if (!machineFilter) return;

        try {
            const response = await fetch(PM.getMachinesFromPms);
            const result = await response.json();

            if (result.status && result.machines && result.machines.length > 0) {
                // Store for later use
                window.pmsMachines = result.machines;

            } else {
            }
        } catch (error) {
            console.error('Error loading PMS machines:', error);
        }
    }

    // Load saved machines for a specific date (to filter out already saved machines)
    async function loadSavedMachinesForDate(date) {
        try {
            const url = PM.getTodayPlannedParts + '?date=' + date;
            const response = await fetch(url);
            const result = await response.json();

            if (result.status && result.saved_machines_by_part) {
                window.savedMachinesByPart = result.saved_machines_by_part;
            }
        } catch (error) {
            console.error('Error loading saved machines:', error);
        }
    }

    async function loadDailyPlanEntries(month = '', date = '') {
        const dailyPlanTableBody = document.getElementById('dailyPlanTableBody');
        if (!dailyPlanTableBody) return;

        try {
            let url = PM.getDailyPlanEntries;
            const params = new URLSearchParams();

            if (month) params.append('month', month);
            if (date) params.append('date', date);

            if (params.toString()) {
                url += '?' + params.toString();
            }

            const response = await fetch(url);
            const result = await response.json();

            if (result.status && result.entries && result.entries.length > 0) {
                renderDailyPlanTable(result.entries);
            } else {
                dailyPlanTableBody.innerHTML = `
                <tr>
                    <td colspan="6" class="text-center text-muted py-5">
                        <i class="fa fa-calendar-range fs-1 d-block mb-3"></i>
                        No daily plans found
                    </td>
                </tr>`;
            }

        } catch (error) {
            console.error('Error loading daily plan entries:', error);
        }
    }

    function renderDailyPlanTable(entries) {
        const dailyPlanTableBody = document.getElementById('dailyPlanTableBody');
        const today = new Date().toISOString().split('T')[0];
        window.dailyPlanEntriesAll = Array.isArray(entries) ? entries : [];

        function escapeAttr(value) {
            return String(value ?? '')
                .replace(/&/g, '&amp;')
                .replace(/"/g, '&quot;')
                .replace(/'/g, '&#39;')
                .replace(/</g, '&lt;')
                .replace(/>/g, '&gt;');
        }

        if (!entries || entries.length === 0) {
            dailyPlanTableBody.innerHTML = `
            <tr>
                <td colspan="6" class="text-center text-muted py-5">
                    <i class="fa fa-calendar-range fs-1 d-block mb-3"></i>
                    No daily plans saved yet
                </td>
            </tr>`;
            return;
        }

        populateDailyPlanFilterOptions(window.dailyPlanEntriesAll);

        const machineFilterVal = (document.getElementById('dailyPlanMachineFilter')?.value || '').trim();
        const partFilterVal = (document.getElementById('dailyPlanPartFilter')?.value || '').trim();

        const filteredEntries = window.dailyPlanEntriesAll.filter(entry => {
            const machine = String(entry.machine || '').trim();
            const partNo = String(entry.part_no || '').trim();
            if (machineFilterVal && machine !== machineFilterVal) return false;
            if (partFilterVal && partNo !== partFilterVal) return false;
            return true;
        });

        if (!filteredEntries.length) {
            dailyPlanTableBody.innerHTML = `
            <tr>
                <td colspan="6" class="text-center text-muted py-5">
                    <i class="fa fa-filter fs-1 d-block mb-3"></i>
                    No rows match selected filters
                </td>
            </tr>`;
            return;
        }

        let html = '';
        filteredEntries.forEach(entry => {
            const machine = entry.machine || '-';
            const partNo = entry.part_no || '';
            const scheduleQty = entry.schedule_qty || 0;
            const outputPerDay = entry.output_per_day || 0;
            const totalQty = entry.total_qty || 0;
            const entryId = entry._id || '';
            const entryDate = String(entry.plan_date || entry.date || today);
            const showEditMachine = entryDate === today;
            html += `
            <tr>
                <td>${entry.plan_date || entry.date || today}</td>
                <td>
                    <span>${machine}</span>
                    ${
                        showEditMachine
                            ? `<button
                                type="button"
                                class="btn btn-outline-primary edit-machine-btn"
                                data-machine="${escapeAttr(machine)}"
                                data-entry-id="${escapeAttr(entryId)}"
                                data-part-no="${escapeAttr(partNo)}"
                                data-plan-date="${escapeAttr(entry.plan_date || entry.date || today)}"
                                data-schedule-qty="${escapeAttr(scheduleQty)}"
                                data-output-per-day="${escapeAttr(outputPerDay)}"
                                data-total-qty="${escapeAttr(totalQty)}">
                                Edit Machine
                            </button>`
                            : ``
                    }
                    <button
                        type="button"
                        class="btn btn-outline-secondary edit-history-btn"
                        data-entry-id="${escapeAttr(entryId)}"
                        data-part-no="${escapeAttr(partNo)}"
                        data-plan-date="${escapeAttr(entry.plan_date || entry.date || today)}"
                        style="margin-left:4px;padding:2px 8px;font-size:11px;line-height:1.2;">
                        History
                    </button>
                </td>
                <td>${partNo || '-'}</td>
                <td>${scheduleQty}</td>
                <td>${outputPerDay}</td>
                <td>${totalQty}</td>
            </tr>`;
        });

        dailyPlanTableBody.innerHTML = html;

        // Refresh summary from uploaded rows (no part/machine selection flow)
        const totalRows = filteredEntries.length;
        const totalScheduleQty = filteredEntries.reduce((sum, e) => sum + (parseInt(e.schedule_qty) || 0), 0);
        const totalOutputPerDay = filteredEntries.reduce((sum, e) => sum + (parseInt(e.output_per_day) || 0), 0);
        const totalQty = filteredEntries.reduce((sum, e) => sum + (parseInt(e.total_qty) || 0), 0);

        const summaryPartNo = document.getElementById('summaryPartNo');
        const summaryMachine = document.getElementById('summaryMachine');
        const summaryScheduleQty = document.getElementById('summaryScheduleQty');
        const summaryOutputPerDay = document.getElementById('summaryOutputPerDay');
        const summaryTotalQty = document.getElementById('summaryTotalQty');

        if (summaryPartNo) summaryPartNo.textContent = `${totalRows} Rows`;
        if (summaryMachine) summaryMachine.textContent = 'From Upload';
        if (summaryScheduleQty) summaryScheduleQty.textContent = totalScheduleQty;
        if (summaryOutputPerDay) summaryOutputPerDay.textContent = totalOutputPerDay;
        if (summaryTotalQty) summaryTotalQty.textContent = totalQty;

        dailyPlanTableBody.querySelectorAll('.edit-machine-btn').forEach(btn => {
            btn.addEventListener('click', function () {
                openEditMachineModal(this.dataset);
            });
        });
        dailyPlanTableBody.querySelectorAll('.edit-history-btn').forEach(btn => {
            btn.addEventListener('click', function () {
                openEditHistoryModal(this.dataset);
            });
        });
    }

    function populateDailyPlanFilterOptions(entries) {
        const machineFilter = document.getElementById('dailyPlanMachineFilter');
        const partFilter = document.getElementById('dailyPlanPartFilter');
        if (!machineFilter || !partFilter) return;

        const prevMachine = machineFilter.value || '';
        const prevPart = partFilter.value || '';

        const machines = [...new Set([...(masterMachineList || [])])].sort();
        const parts = [...new Set((entries || []).map(e => String(e.part_no || '').trim()).filter(Boolean))].sort();

        machineFilter.innerHTML = '<option value="">All Machines</option>' +
            machines.map(m => `<option value="${m}">${m}</option>`).join('');
        partFilter.innerHTML = '<option value="">All Parts</option>' +
            parts.map(p => `<option value="${p}">${p}</option>`).join('');

        if (prevMachine && machines.includes(prevMachine)) machineFilter.value = prevMachine;
        if (prevPart && parts.includes(prevPart)) partFilter.value = prevPart;
    }

    function applyDailyPlanFilters() {
        renderDailyPlanTable(window.dailyPlanEntriesAll || []);
    }

    function openEditMachineModal(data) {
        const entryIdEl = document.getElementById('editMachineEntryId');
        const partNoEl = document.getElementById('editMachinePartNo');
        const currentMachineEl = document.getElementById('editMachineCurrent');
        const machineSelectEl = document.getElementById('editMachineSelect');

        if (!entryIdEl || !partNoEl || !currentMachineEl || !machineSelectEl) return;

        const entryId = data.entryId || '';
        const partNo = data.partNo || '-';
        const currentMachine = data.machine || '';

        entryIdEl.value = entryId;
        partNoEl.textContent = partNo;
        currentMachineEl.textContent = currentMachine || '-';

        machineSelectEl.innerHTML = '<option value="">Select Machine</option>';
        const merged = [...new Set([...(masterMachineList || [])])].sort();

        merged.forEach(machineName => {
            const option = document.createElement('option');
            option.value = machineName;
            option.textContent = machineName;
            if (machineName === currentMachine) option.selected = true;
            machineSelectEl.appendChild(option);
        });

        if (!merged.length && currentMachine) {
            const option = document.createElement('option');
            option.value = currentMachine;
            option.textContent = currentMachine;
            option.selected = true;
            machineSelectEl.appendChild(option);
        }

        const modalEl = document.getElementById('editMachineModal');
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();
    }

    async function saveEditedMachine() {
        const entryId = document.getElementById('editMachineEntryId')?.value || '';
        const machine = document.getElementById('editMachineSelect')?.value || '';
        const saveBtn = document.getElementById('saveEditMachineBtn');

        if (!entryId) {
            showToast('Row id missing. Reload and try again.', 'danger');
            return;
        }
        if (!machine) {
            showToast('Select replacement machine', 'warning');
            return;
        }

        try {
            if (saveBtn) {
                saveBtn.disabled = true;
                saveBtn.innerHTML = '<span class="loading-spinner"></span> Saving...';
            }

            const response = await fetch(PM.updateDailyPlanMachine, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': getCSRFToken()
                },
                body: JSON.stringify({
                    entry_id: entryId,
                    new_machine: machine
                })
            });

            const result = await response.json();
            if (result.status) {
                showToast(result.message || 'Machine switched', 'success');
                await loadMachineList();
                const modalEl = document.getElementById('editMachineModal');
                bootstrap.Modal.getOrCreateInstance(modalEl).hide();
                await loadDailyPlanEntries();
            } else {
                showToast(result.message || 'Failed to update machine', 'danger');
            }
        } catch (error) {
            console.error('Error updating machine:', error);
            showToast('Error updating machine', 'danger');
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.innerHTML = '<i class="fa fa-save me-1"></i>Save';
            }
        }
    }

    async function openEditHistoryModal(data) {
        const entryId = data.entryId || '';
        const partNo = data.partNo || '';
        const planDate = data.planDate || '';
        const currentMachine = data.machine || '';
        const bodyEl = document.getElementById('editHistoryBody');
        const partNoEl = document.getElementById('editHistoryPartNo');
        const currentMachineEl = document.getElementById('editHistoryCurrentMachine');
        if (!bodyEl) return;
        if (partNoEl) partNoEl.textContent = partNo || '-';
        if (currentMachineEl) currentMachineEl.textContent = currentMachine || '-';

        bodyEl.innerHTML = `<tr><td colspan="5" class="text-center text-muted py-3">Loading...</td></tr>`;

        const modalEl = document.getElementById('editHistoryModal');
        const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        modal.show();

        try {
            const params = new URLSearchParams();
            if (partNo) params.append('part_no', partNo);
            if (planDate) params.append('plan_date', planDate);
            if (!partNo && !planDate && entryId) params.append('entry_id', entryId);

            const response = await fetch(`${PM.dailyPlanMachineEditHistory}?${params.toString()}`);
            const result = await response.json();

            if (!result.status) {
                bodyEl.innerHTML = `<tr><td colspan="5" class="text-center text-danger py-3">${result.message || 'Failed to load history'}</td></tr>`;
                return;
            }

            const rows = result.rows || [];
            if (!rows.length) {
                bodyEl.innerHTML = `<tr><td colspan="5" class="text-center text-muted py-3">No edit history</td></tr>`;
                return;
            }

            if (currentMachineEl) {
                currentMachineEl.textContent = rows[0].new_machine || currentMachine || '-';
            }

            bodyEl.innerHTML = rows.map(r => `
                <tr>
                    <td>${r.edited_at || '-'}</td>
                    <td>${r.edited_by_id || '-'}</td>
                    <td>${r.edited_by_name || '-'}</td>
                    <td>${r.old_machine || '-'}</td>
                    <td>${r.new_machine || '-'}</td>
                </tr>
            `).join('');
        } catch (error) {
            bodyEl.innerHTML = `<tr><td colspan="5" class="text-center text-danger py-3">Error loading history</td></tr>`;
        }
    }


    // ==============================
    // UPDATE BUTTON HANDLER
    // ==============================
    function initializeUpdateButtonHandler() {
        const updateDailyPlanBtn = document.getElementById('updateDailyPlanBtn');
        const plannedPartNoFilter = document.getElementById('plannedPartNoFilter');
        const machineFilter = document.getElementById('machineFilter');
        const scheduleQtyDisplay = document.getElementById('scheduleQtyDisplay');
        const outputPerDayDisplay = document.getElementById('outputPerDayDisplay');

        if (updateDailyPlanBtn) {
            updateDailyPlanBtn.addEventListener('click', async () => {

                const partNo = plannedPartNoFilter.value;
                const machine = machineFilter.value;
                const scheduleQty = scheduleQtyDisplay.value;
                const outputPerDay = outputPerDayDisplay.value;
                const totalQty = scheduleQty;

                if (!partNo) {
                    showToast('Please select a Part No', 'warning');
                    return;
                }

                if (!machine) {
                    showToast('Please select a Machine', 'warning');
                    return;
                }

                try {
                    updateDailyPlanBtn.disabled = true;
                    updateDailyPlanBtn.innerHTML = '<span class="loading-spinner"></span> Saving...';

                    const today = new Date().toISOString().split('T')[0]; // YYYY-MM-DD

                    const response = await fetch(PM.saveDailyPlan, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                            'X-CSRFToken': getCSRFToken()
                        },
                        body: JSON.stringify({
                            part_no: partNo.trim().toUpperCase(),  // ✅ Normalize
                            machine: machine,
                            schedule_qty: parseInt(scheduleQty) || 0,
                            output_per_day: parseInt(outputPerDay) || 0,
                            total_qty: parseInt(totalQty) || 0,
                            plan_date: today  // ✅ Explicit date
                        })
                    });

                    const result = await response.json();

                    if (result.status) {
                        showToast(result.message || 'Daily plan saved successfully', 'success');

                        // Reload parts (IMPORTANT FIX)
                        const today = new Date().toISOString().split('T')[0];
                        await loadPlannedPartNos('', today);

                        // Also reload saved machines info for machine filtering
                        await loadSavedMachinesForDate(today);

                        // Reset fields
                        plannedPartNoFilter.value = '';
                        machineFilter.innerHTML = '<option value="">Select Machine</option>';
                        machineFilter.disabled = true;
                        scheduleQtyDisplay.value = '';
                        outputPerDayDisplay.value = '';
                        updateDailyPlanBtn.disabled = true;

                        // Reload table
                        await loadDailyPlanEntries('', today);

                    } else {
                        showToast(result.message || 'Error saving daily plan', 'danger');
                    }

                } catch (error) {
                    console.error('Error saving daily plan:', error);
                    showToast('Error saving daily plan', 'danger');
                } finally {
                    updateDailyPlanBtn.disabled = false;
                    updateDailyPlanBtn.innerHTML = '<i class="fa fa-check-circle"></i> Update';
                }
            });
        }
    }


    // ==============================
    // LOAD PLANNED PARTS (MAIN FIX)
    // ==============================
    async function loadPlannedPartNos(month = '', date = '') {

        const plannedPartNoFilter = document.getElementById('plannedPartNoFilter');
        const dailyPlanEmpty = document.getElementById('dailyPlanEmpty');
        const dailyPlanSummary = document.getElementById('dailyPlanSummary');
        const dailyPlanTableBody = document.getElementById('dailyPlanTableBody');

        if (!plannedPartNoFilter) return;

        try {
            let url = PM.getTodayPlannedParts;
            const params = new URLSearchParams();

            if (month) params.append('month', month);
            if (date) params.append('date', date);

            if (params.toString()) {
                url += '?' + params.toString();
            }

            const response = await fetch(url);
            const result = await response.json();

            // Store saved machines for machine dropdown filtering
            if (result.saved_machines_by_part) {
                window.savedMachinesByPart = result.saved_machines_by_part;
            }

            if (result.status && result.parts && result.parts.length > 0) {

                dailyPlanEmpty.style.display = 'none';
                dailyPlanSummary.style.display = 'block';

                const dateLabel = date ? date : 'Today';

                // Clear dropdown
                plannedPartNoFilter.innerHTML = `<option value="">Select Part No (${dateLabel})</option>`;

                // ✅ Show all parts with remaining machine count (update on save)

                result.parts.forEach(part => {

                    // Get remaining machines - fallback to total_machines if not present
                    let machinesLeft = part.remaining_machines;
                    if (machinesLeft === undefined || machinesLeft === null) {
                        machinesLeft = part.total_machines || 1;
                    }

                    const statusText = ` (${machinesLeft})`;

                    const option = document.createElement('option');
                    option.value = part.part_no;
                    option.dataset.scheduleQty = part.schedule_qty;
                    option.dataset.outputPerDay = part.output_per_day;
                    option.dataset.totalQty = part.total_qty;
                    option.dataset.machine = part.machine;
                    option.dataset.totalMachines = part.total_machines || 1;
                    option.dataset.savedMachines = part.saved_machines || 0;
                    option.dataset.remainingMachines = machinesLeft;
                    option.textContent = `${part.part_no}${statusText}`;

                    plannedPartNoFilter.appendChild(option);
                });

                // Table render (only parts with remaining machines)
                let tableHtml = '';
                result.parts.forEach(part => {
                    const machinesLeft = part.remaining_machines || 0;
                    const statusBadge = `<span class="badge bg-warning">${machinesLeft} left</span>`;

                    tableHtml += `
                    <tr>
                        <td>${dateLabel}</td>
                        <td>${part.machine || '-'}</td>
                        <td>${part.part_no} ${statusBadge}</td>
                        <td>${part.schedule_qty || 0}</td>
                        <td>${part.output_per_day || 0}</td>
                        <td>${part.total_qty || 0}</td>
                    </tr>`;
                });

                dailyPlanTableBody.innerHTML = tableHtml;

            } else {
                plannedPartNoFilter.innerHTML = '<option value="">No Parts Found</option>';
                dailyPlanEmpty.style.display = 'block';
                dailyPlanSummary.style.display = 'none';
            }

        } catch (error) {
            console.error('Error loading planned part nos:', error);
            showToast('Error loading part numbers', 'danger');
        }
    }

    // Load Machines for Selected Part
    async function loadMachinesForPart(partNo) {
        const machineFilter = document.getElementById('machineFilter');
        const scheduleQtyDisplay = document.getElementById('scheduleQtyDisplay');
        const outputPerDayDisplay = document.getElementById('outputPerDayDisplay');
        const updateDailyPlanBtn = document.getElementById('updateDailyPlanBtn');

        if (!machineFilter) return;

        try {
            const response = await fetch(`${PM.getMachinesForPart}?part_no=${encodeURIComponent(partNo)}`);
            const result = await response.json();

            if (result.status) {
                // Populate machine dropdown
                machineFilter.innerHTML = '<option value="">Select Machine</option>';

                if (result.machines_data && result.machines_data.length > 0) {
                    // Store all machine data globally for easy access
                    window.machinesDataForPart = result.machines_data;

                    result.machines_data.forEach(m => {
                        const option = document.createElement('option');
                        option.value = m.machine;
                        option.textContent = m.machine;
                        option.dataset.scheduleQty = m.schedule_qty;
                        option.dataset.outputPerDay = m.output_per_day;
                        option.dataset.totalQty = m.total_qty;

                        if (m.machine === result.default_machine) {
                            option.selected = true;
                        }
                        machineFilter.appendChild(option);
                    });

                    machineFilter.disabled = false;
                    updateDailyPlanBtn.disabled = false;

                    // Trigger change to show default values
                    machineFilter.dispatchEvent(new Event('change'));
                } else {
                    showToast('No machines found for this part', 'warning');
                    machineFilter.disabled = true;
                    updateDailyPlanBtn.disabled = true;
                }
            }
        } catch (error) {
            console.error('Error loading machines:', error);
            showToast('Error loading machines', 'danger');
        }
    }

    // Handle Machine Selection Change
    function initializeMachineChangeHandler() {
        const machineFilter = document.getElementById('machineFilter');
        const scheduleQtyDisplay = document.getElementById('scheduleQtyDisplay');
        const outputPerDayDisplay = document.getElementById('outputPerDayDisplay');
        const summaryMachine = document.getElementById('summaryMachine');
        const summaryScheduleQty = document.getElementById('summaryScheduleQty');
        const summaryTotalQty = document.getElementById('summaryTotalQty');
        const summaryPartNo = document.getElementById('summaryPartNo');
        const dailyPlanSummary = document.getElementById('dailyPlanSummary');
        const dailyPlanEmpty = document.getElementById('dailyPlanEmpty');
        const plannedPartNoFilter = document.getElementById('plannedPartNoFilter');

        if (machineFilter) {
            machineFilter.addEventListener('change', () => {
                const selectedOption = machineFilter.options[machineFilter.selectedIndex];

                if (selectedOption && selectedOption.value) {
                    const scheduleQty = selectedOption.dataset.scheduleQty || 0;
                    const outputPerDay = selectedOption.dataset.outputPerDay || 0;
                    const totalQty = selectedOption.dataset.totalQty || 0;

                    // Update display fields
                    scheduleQtyDisplay.value = scheduleQty;
                    outputPerDayDisplay.value = outputPerDay;

                    // Update summary
                    summaryPartNo.textContent = plannedPartNoFilter.value;
                    summaryMachine.textContent = selectedOption.value;
                    summaryScheduleQty.textContent = scheduleQty;
                    summaryTotalQty.textContent = totalQty;

                    // Show summary
                    dailyPlanSummary.style.display = 'block';
                    dailyPlanEmpty.style.display = 'none';
                } else {
                    scheduleQtyDisplay.value = '';
                    outputPerDayDisplay.value = '';
                }
            });
        }
    }

    // Load Daily Plan Data
    async function loadDailyPlanData(partNo, machine) {
        const summaryPartNo = document.getElementById('summaryPartNo');
        const summaryMachine = document.getElementById('summaryMachine');
        const summaryScheduleQty = document.getElementById('summaryScheduleQty');
        const summaryTotalQty = document.getElementById('summaryTotalQty');
        const dailyPlanSummary = document.getElementById('dailyPlanSummary');
        const dailyPlanEmpty = document.getElementById('dailyPlanEmpty');
        const dailyPlanTableBody = document.getElementById('dailyPlanTableBody');

        try {
            const response = await fetch(`${PM.getMachinesForPart}?part_no=${encodeURIComponent(partNo)}`);
            const result = await response.json();

            if (result.status && result.machines_data) {
                // Find the selected machine's data
                const machineData = result.machines_data.find(m => m.machine === machine);

                if (machineData) {
                    // Update summary
                    summaryPartNo.textContent = partNo;
                    summaryMachine.textContent = machine;
                    summaryScheduleQty.textContent = machineData.schedule_qty || 0;
                    summaryTotalQty.textContent = machineData.total_qty || 0;
                }

                // Show the summary section
                dailyPlanSummary.style.display = 'block';
                dailyPlanEmpty.style.display = 'none';

                // Build table rows - show all machines for this part
                let tableHtml = '';
                if (result.machines_data && result.machines_data.length > 0) {
                    result.machines_data.forEach(m => {
                        tableHtml += `
                        <tr>
                            <td>${new Date().toLocaleDateString()}</td>
                            <td>${m.machine}</td>
                            <td>${partNo}</td>
                            <td>${m.schedule_qty}</td>
                            <td>${m.output_per_day}</td>
                            <td>${m.total_qty}</td>
                        </tr>`;
                    });
                } else {
                    tableHtml = `<tr><td colspan="6" class="text-center text-muted py-5">No data available</td></tr>`;
                }
                dailyPlanTableBody.innerHTML = tableHtml;
            }
        } catch (error) {
            console.error('Error loading daily plan:', error);
            showToast('Error loading daily plan data', 'danger');
        }
    }

    // Initialize on DOM ready
    // Note: initializeDailyPlanTab is already called in the main DOMContentLoaded
    // This is kept for compatibility but should not double-initialize;