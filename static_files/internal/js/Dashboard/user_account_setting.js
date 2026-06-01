    let processCount = 0;  // Initializing processCount as an integer
    let machineCounts = {};
    let toolCounts = {};
    
    function addProcess() {
        processCount++;
        machineCounts[processCount] = 0; // Initialize machine count for this process
        toolCounts[processCount] = {};   // Initialize tool count for this process
    
        const container = document.getElementById('input-fields-container');
        const newProcessField = document.createElement('div');
        newProcessField.classList.add('card', 'mb-4', 'shadow-sm', 'p-3');
        newProcessField.innerHTML = `
            <div class="row g-3">
                <div class="col-md-4">
                    <label class="form-label fw-bold">Cell ID</label>
                    <input type="text" class="form-control" id="cell_id_${processCount}" name="cell_id[]" placeholder="Enter Cell ID" required>
                </div>
                <div class="col-md-4">
                    <label class="form-label fw-bold">Cell Name</label>
                    <input type="text" class="form-control" id="cell_name_${processCount}" name="cell_name[]" placeholder="Enter Cell Name" required>
                </div>
                <div class="col-md-2 d-flex align-items-center justify-content-center">
                    <button type="button" class="btn btn-outline-danger btn-sm mt-4" onclick="removeProcess(this)">Remove Cell</button>
                </div>
                <div class="col-md-2 text-end">
                    <button type="button" class="btn btn-sm btn-outline-primary add-machine-btn" onclick="addMachine(${processCount})">
                        Add Machine
                    </button>
                </div>
            </div>
            <div class="machine-fields" id="machine-fields-${processCount}"></div>
        `;
        container.appendChild(newProcessField);
    }
    
    function addMachine(processId) {
        machineCounts[processId]++;
        const machineContainer = document.getElementById(`machine-fields-${processId}`);
        const machineIndex = machineCounts[processId];
    
        const newMachineField = document.createElement('div');
        newMachineField.id = `machine-fields-row-${processId}-${machineIndex}`;
        newMachineField.classList.add('row', 'g-3', 'mt-1', 'machine-row', 'border-bottom-primary', 'pb-3', 'mb-3');
        newMachineField.innerHTML = `
            <div class="col-md-3">
                <label class="form-label fw-bold">Machine ID</label>
                <input type="text" class="form-control" id="machine_id_${processId}_${machineIndex}" name="machine_id${machineIndex}[]" placeholder="Enter Machine ID" required>
            </div>
            <div class="col-md-3">
                <label class="form-label fw-bold">Machine Name</label>
                <input type="text" class="form-control" id="machine_name_${processId}_${machineIndex}" name="machine_name${machineIndex}[]" placeholder="Enter Machine Name" required>
            </div>
            <div class="col-md-3">
                <label class="form-label fw-bold">Machine Status</label>
                <input type="text" class="form-control" id="machine_status_${processId}_${machineIndex}" name="machine_status${machineIndex}[]" placeholder="Enter Machine Status" required>
            </div>
            <div class="col-md-3 d-flex align-items-center justify-content-between">
                <button type="button" class="btn mt-4 btn-sm btn-outline-primary add-tool-btn" onclick="addTool(this, ${processId}, ${machineIndex})">
                    Add Tool
                </button>
                <button type="button" class="btn btn-outline-danger btn-sm" onclick="removeMachine(this)">
                    <i class="fa-solid fa-xmark"></i>
                </button>
            </div>
            <div class="tools-container mt-3" id="tools-container-${processId}-${machineIndex}"></div>
        `;
        machineContainer.appendChild(newMachineField);
    }
    
    function addTool(machineField, processId, machineIndex) {
        if (!toolCounts[processId][machineIndex]) {
            toolCounts[processId][machineIndex] = 0;
        }
        toolCounts[processId][machineIndex]++;
        
        const toolsContainer = machineField.closest('.machine-row').querySelector('.tools-container');
        const toolIndex = toolCounts[processId][machineIndex];
        
        const newToolField = document.createElement('div');
        newToolField.classList.add('row', 'g-3', 'tool-row', 'mt-2');
        newToolField.innerHTML = `
            <div class="col-md-3">
                <label class="form-label fw-bold">Tool No</label>
                <input type="text" class="form-control" id="tool_no_${processId}_${machineIndex}_${toolIndex}" name="tool_no${toolIndex}[]" placeholder="Enter Tool No" required>
            </div>
            <div class="col-md-3">
                <label class="form-label fw-bold">Tool Name</label>
                <input type="text" class="form-control" id="tool_name_${processId}_${machineIndex}_${toolIndex}" name="tool_name${toolIndex}[]" placeholder="Enter Tool Name" required>
            </div>
            <div class="col-md-3">
                <label class="form-label fw-bold">Tool Status</label>
                <input type="text" class="form-control" id="tool_status_${processId}_${machineIndex}_${toolIndex}" name="tool_status${toolIndex}[]" placeholder="Enter Tool Status" required>
            </div>
            <div class="col-md-2">
                <label class="form-label fw-bold">Tool Life(Remaining)</label>
                <input type="text" class="form-control" id="tool_life_${processId}_${machineIndex}_${toolIndex}" name="tool_life${toolIndex}[]" placeholder="Enter Tool Life" required>
            </div>
            <div class="col-md-1 d-flex align-items-center justify-content-center">
                <button type="button" class="btn btn-outline-danger btn-sm" onclick="removeTool(this)">
                    <i class="fa-solid fa-xmark"></i>
                </button>
            </div>
        `;
        toolsContainer.appendChild(newToolField);
    }
    
    function removeProcess(button) {
        button.closest('.card').remove();
    }
    
    function removeMachine(button) {
        button.closest('.machine-row').remove();
    }
    
    function removeTool(button) {
        button.closest('.tool-row').remove();
    }
    
    // Initialize first process on DOM load
    document.addEventListener('DOMContentLoaded', addProcess);
