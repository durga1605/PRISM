let processCount = 0;
const stationData = window.stationData;


function addProcess(cell, index) {
  processCount++;
  const container = document.getElementById("input-fields-container");
  const card = document.createElement("div");
  card.classList.add("card", "mb-4", "shadow-sm", "p-3");
  card.setAttribute("data-id", processCount);

  card.innerHTML = `
    <div class="row g-3">
        <div class="col-md-4">
            <label class="form-label fw-bold">Cell ID</label>
            <input type="text" name="cell_id[]" class="form-control" value="${cell.cell_id}" required>
        </div>
        <div class="col-md-4">
            <label class="form-label fw-bold">Cell Name</label>
            <input type="text" name="cell_name[]" class="form-control" value="${cell.cell_name}" required>
        </div>
        <div class="col-md-2 text-end">
            <button type="button" class="btn btn-sm btn-outline-secondary mt-4 add-description-btn hiddenbutton" data-process-id="${processCount}" disabled>Add Process</button>
        </div>
    </div>
    <div class="description-fields mt-3" id="description-fields-${processCount}"></div>
  `;

  container.appendChild(card);

  if (cell.process && Array.isArray(cell.process)) {
    cell.process.forEach((desc, i) => {
      addDescription(processCount, desc, i + 1);
    });
  }
}

function addDescription(processId, description = null, sno = null) {
  const container = document.getElementById(`description-fields-${processId}`);
  const descriptionId = Date.now();
  const row = document.createElement("div");
  row.classList.add("row", "g-3", "machine-row", "border-bottom-primary");

  const desc = description ? description.description : "";
  const checked = description?.isChecked === 1 ? "checked" : "";

  row.innerHTML = `
    <div class="col-md-1">
        <label class="form-label fw-bold">S.No</label>
        <input type="text" name="sno[]" class="form-control sno-field" value="${sno || ""}" readonly>
    </div>
    <div class="col-md-5">
        <label class="form-label fw-bold">Machine Process</label>
        <input type="text" name="machine_description[]" class="form-control" value="${desc}" required>
    </div>
    <div class="col-md-2 d-flex align-items-center">
        <label class="form-check-label fw-bold me-2">Checked</label>
        <input type="checkbox" name="isChecked[]" class="form-check-input" ${checked}>
    </div>
    <div class="col-md-2 text-end">
        <button type="button" class="btn btn-sm btn-outline-primary mt-4 add-machine-btn hiddenbutton" data-description-id="${descriptionId}" disabled>Add Machine</button>
    </div>
    <div class="machine-fields mt-2 w-100" id="machine-fields-${descriptionId}"></div>
  `;

  container.appendChild(row);
  updateSerialNumbers(container);

  if (description && Array.isArray(description.machines)) {
    description.machines.forEach((machine) => {
      addMachine(descriptionId, machine);
    });
  }
}

function addMachine(descriptionId, machine = null) {
  const container = document.getElementById(`machine-fields-${descriptionId}`);
  const row = document.createElement("div");
  row.classList.add("row", "g-2", "mt-1", "machines-row", "border-bottom-primary", "align-items-end");

  const name = machine?.machineName || "";
  const status = machine?.processStatus || "";
  const cycle = machine?.cycleTime || "";
  const setup = machine?.setupTime || "";
  
  console.log("✅ Adding machine row with data:", {
    descriptionId,
    name,
    status,
    cycle,
    setup
  });

  row.innerHTML = `
   <div class="col-md-3">
        <label class="form-label fw-bold">Machine Name</label>
        <input type="text" name="process_name[]" class="form-control" value="${name}" required>
    </div>
    <div class="col-md-3">
        <label class="form-label fw-bold">Machine Status</label>
        <input type="text" name="process_status[]" class="form-control" value="${status}" readonly>
    </div>
    <div class="col-md-2">
        <label class="form-label fw-bold">Cycle Time</label>
        <input type="text" name="cycle_time[]" class="form-control timepicker" value="${cycle}" placeholder="Select time">
    </div>
    <div class="col-md-2">
        <label class="form-label fw-bold">Setup Time</label>
        <input type="text" name="setup_time[]" class="form-control timepicker" value="${setup}" placeholder="Select time">
    </div>
  `;

  container.appendChild(row);

 
}

function updateSerialNumbers(container) {
  const rows = container.querySelectorAll(".machine-row");
  rows.forEach((row, index) => {
    const snoField = row.querySelector(".sno-field");
    if (snoField) snoField.value = index + 1;
  });
}

$(document).ready(function () {
  // load initial processes
  stationData.processes.forEach((cell, index) => {
    addProcess(cell, index);
  });

 
  // fetch SAP process data from oldmaterial
  $("#oldmaterial").on("change", function () {
    const material = $(this).val();
    const plantCode = $("#sap_plant_code").val();

    if (!material) return;

    $.ajax({
      url: "/get_process_machine_data/",
      type: "POST",
      data: {
        material: material,
        sap_plant_code: plantCode,
        csrfmiddlewaretoken: $("#csrfToken").val(),
      },
      success: function (response) {
        Swal.fire("Success", "Process & Machine data fetched!", "success");
        console.log(response.machine_data);
        // you can auto-fill fields here if needed
      },
      error: function () {
        Swal.fire("Error", "Failed to fetch process data", "error");
      },
    });
  });
});
$("#search-process").on("click", function () {
  const csrfToken = getCSRFToken();
  const url = $("#getProcessMachineDataURL").val();
  const sapPlantCode = $('input[name="sap_plant_code"]').val();
  const material = $('input[name="material"]').val();
  console.log("SAP:", sapPlantCode, "Material:", material);


  if (!sapPlantCode || !material) {
    Swal.fire(
      "Error",
      "Please provide both SAP Plant Code and Material.",
      "error"
    );
    return;
  }

  Swal.fire({
    title: "Fetching Machine Data...",
    html: "Please wait while we retrieve the process details.",
    allowOutsideClick: false,
    didOpen: () => {
      Swal.showLoading();
    },
  });

  $.ajax({
    type: "POST",
    url: url,
    headers: { "X-CSRFToken": csrfToken },
    data: {
      sap_plant_code: sapPlantCode,
      material: material,
    },
    success: function (response) {
      Swal.close();
      console.log("AJAX Success Response:", response);
      if (!response.machine_data || response.machine_data.length === 0) {
        Swal.fire("Error", "No machine data found for given input.", "error");
        return;
      }

      // Update only machine names and descriptions, keep everything else intact
      const processCards = $("#input-fields-container .card");
      
      // For each process card, update the machine data
      processCards.each(function(index) {
        const card = $(this);
        const processId = card.find(".add-description-btn").data("process-id");
        const descriptionContainer = card.find(`#description-fields-${processId}`);
        
        // Get all description rows
        const descriptionRows = descriptionContainer.find(".machine-row");
        
        // Update each description row with fetched data if available
        descriptionRows.each(function(descIndex) {
          if (response.machine_data[descIndex]) {
            const descData = response.machine_data[descIndex];
            
            // Update description
            $(this).find('input[name="machine_description[]"]').val(descData.description || "");
            
            // Get machine container for this description
            const descriptionId = $(this).find(".add-machine-btn").data("description-id");
            const machineContainer = $(`#machine-fields-${descriptionId}`);
            
            // Clear existing machines and add new ones
            machineContainer.empty();
            
            if (descData.machine_nos && descData.machine_nos.length > 0) {
              descData.machine_nos.forEach((machineName) => {
                addMachine(descriptionId);
                const lastMachineRow = machineContainer.find(".machines-row").last();
                
                // Update machine name
                lastMachineRow.find('input[name="process_name[]"]').val(machineName);
                
                // Set status to Active by default
                lastMachineRow.find('input[name="process_status[]"]').val("Active");
              });
            }
          }
        });
      });

      Swal.fire("Success", "Machine data updated successfully!", "success");
    },
    error: function (xhr) {
      Swal.close();
      Swal.fire(
        "Error",
        xhr.responseJSON?.error || "Something went wrong.",
        "error"
      );
    },
  });
});