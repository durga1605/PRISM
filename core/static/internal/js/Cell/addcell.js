let processCount = 0;

function addProcess() {
  processCount++;
  const container = document.getElementById("input-fields-container");

  const card = document.createElement("div");
  card.classList.add("card", "mb-4", "shadow-sm", "p-3");

  card.innerHTML = `
<div class="row g-3">
  <div class="col-md-4">
    <label class="form-label fw-bold">Cell ID</label>
    <input type="text" name="cell_id[]" class="form-control" required>
  </div>
  <div class="col-md-4">
    <label class="form-label fw-bold">Cell Name</label>
    <input type="text" name="cell_name[]" class="form-control" required>
  </div>

  <div class="col-md-2 text-end">
    <button type="button" class="btn btn-sm btn-outline-secondary mt-4 add-description-btn disabled"
      data-process-id="${processCount}">Add Process</button>
  </div>
</div>
<div class="description-fields mt-3" id="description-fields-${processCount}"></div>
`;
  container.appendChild(card);
}

function addDescription(processId) {
  const container = document.getElementById(`description-fields-${processId}`);
  const descriptionId = Date.now(); // unique per description

  const row = document.createElement("div");
  row.classList.add("row", "g-3", "machine-row", "border-bottom-primary");

  row.innerHTML = `
<div class="col-md-1">
  <label class="form-label fw-bold">S.No</label>
  <input type="text" name="sno[]" class="form-control sno-field" readonly>
</div>
<div class="col-md-6">
  <label class="form-label fw-bold">Machine Process</label>
  <input type="text" name="machine_description[]" class="form-control" required readonly>
</div>
<div class="col-md-1 d-flex flex-column align-items-center">
  <label class="form-label fw-bold mt-2" for="desc-check-${descriptionId}">Vendor Process</label>
  <div class="form-check">
    <input class="form-check-input" type="checkbox" name="description_check[]" id="desc-check-${descriptionId}">
  </div>
</div>

<div class="col-md-2 text-end">
  <button type="button" class="btn btn-sm btn-outline-primary mt-4 add-machine-btn disabled"
    data-description-id="${descriptionId}">Add Machine</button>
</div>

<div class="machine-fields mt-2 w-100" id="machine-fields-${descriptionId}"></div>
`;

  container.appendChild(row);
  updateSerialNumbers(container);
}

function addMachine(descriptionId) {
  const container = document.getElementById(`machine-fields-${descriptionId}`);
  const row = document.createElement("div");
  row.classList.add(
    "row",
    "g-2",
    "mt-1",
    "machines-row",
    "border-bottom-primary",
    "align-items-end"
  );

  row.innerHTML = `
<div class="col-md-3">
  <label class="form-label fw-bold">Machine Name</label>
  <select name="processName[]" class="form-control process-name-select" required>
    <option value="">Loading...</option>
  </select>
</div>
<div class="col-md-3">
  <label class="form-label fw-bold">Machine Status</label>
  <input type="text" name="process_status[]" class="form-control" required readonly>
</div>
<div class="col-md-2">
  <label class="form-label fw-bold">Cycle Time</label>
  <input type="text" name="cycle_time[]" class="form-control timepicker" placeholder="Select time">
</div>
<div class="col-md-2">
  <label class="form-label fw-bold">Setup Time</label>
  <input type="text" name="setup_time[]" class="form-control timepicker" placeholder="Select time">
</div>

`;

  container.appendChild(row);
  updateSerialNumbers(container);

  const machineSelect = row.querySelector(".process-name-select");
  const machineURL = document.getElementById("getMachineNamesURL").value;

  $.ajax({
    url: machineURL,
    method: "GET",
    success: function (data) {
      machineSelect.innerHTML = '<option value="">Select Machine</option>';
      data.machines.forEach((machine) => {
        machineSelect.innerHTML += `<option value="${machine}">${machine}</option>`;
      });
    },
    error: function () {
      machineSelect.innerHTML =
        '<option value="">Error loading machines</option>';
    },
  });

  flatpickr(row.querySelectorAll(".timepicker"), {
    enableTime: true,
    noCalendar: true,
    dateFormat: "H:i",
    time_24hr: true,
  });
}

function updateSerialNumbers(container) {
  const rows = container.querySelectorAll(".machine-row");
  rows.forEach((row, index) => {
    const snoField = row.querySelector(".sno-field");
    if (snoField) snoField.value = index + 1;
  });
}

function fetchMachineStatus(selectElement) {
  const machineName = $(selectElement).val();
  const statusInput = $(selectElement)
    .closest(".row")
    .find('input[name="process_status[]"]');

  $.ajax({
    url: `/get_machine_status/${machineName}/`,
    method: "GET",
    success: function (data) {
      statusInput.val(data.machine_status);
    },
    error: function () {
      statusInput.val("Error");
    },
  });
}

function removeProcess(button) {
  button.closest(".card").remove();
}

$(document).ready(function () {
  addProcess();

  $("#add-process-btn").on("click", function () {
    addProcess();
  });

  $("#input-fields-container").on("click", ".add-description-btn", function () {
    const processId = $(this).data("process-id");
    addDescription(processId);
  });

  $("#input-fields-container").on("click", ".add-machine-btn", function () {
    const descriptionId = $(this).data("description-id");
    addMachine(descriptionId);
  });

  $("#input-fields-container").on(
    "change",
    ".process-name-select",
    function () {
      fetchMachineStatus(this);
    }
  );

  $("#submit-process").on("click", function (event) {
    event.preventDefault();

    const partno_id = $("#partno_id").val();
    const controlplanno = $('input[name="controlplanno"]').val()?.trim();

    if (!controlplanno) {
      Swal.fire({
        icon: "error",
        title: "Validation Error",
        text: "Please fill in the Control Plan No field.",
      });
      return;
    }

    const processes = [];
    let isValid = true;
    let errorMessage = "";

    $("#input-fields-container .card").each(function (i, card) {
      const cell_id = $(card).find('input[name="cell_id[]"]').val().trim();
      const cell_name = $(card).find('input[name="cell_name[]"]').val().trim();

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
            .find('input[type="checkbox"][name="description_check[]"]')
            .is(":checked") ? 1 : 0;


          if (!description) {
            isValid = false;
            errorMessage = `Please enter Machine Description for Process #${
              j + 1
            } under Cell #${i + 1}`;
            return false;
          }

          const machines = [];

          $(row)
            .find(".machines-row")
            .each(function (k, machineRow) {
              const processName = $(machineRow)
                .find(
                  'input[name="processName[]"], select[name="processName[]"]'
                ) // for both input & select
                .val(); // ✅ this is the actual machine name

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
                processId: processName,
                processName: processName,
                processStatus: processStatus,
                cycleTime: cycleTime,
                setupTime: setupTime,
              });
            });

          if (!isValid) return false;

          processList.push({
            sno: $(row).find('input[name="sno[]"]').val(),
            description: description,
            isChecked: isChecked,
            machines: machines,
          });
        });

      if (!isValid) return false;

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
          url: `/add_process/${partno_id}/`,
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
              window.location.href = response.redirect_url;
            });
          },
          error: function (xhr) {
            Swal.fire({
              icon: "error",
              title: "Error",
              text: xhr.responseJSON?.message || "An error occurred",
            });
          },
        });
      }
    });
  });
});
$("#search-process").on("click", function () {
  const csrfToken = getCSRFToken();
  const url = $("#getProcessMachineDataURL").val();
  const sapPlantCode = $('input[name="sap_plant_code"]').val();
  const material = $('input[name="material"]').val();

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
    Swal.close(); // ✅ Close loading animation

    console.log("Machine Data:", response.machine_data);

    if (!response.machine_data || response.machine_data.length === 0) {
      Swal.fire("Error", "No machine data found for given input.", "error");
      return;
    }

    $("#input-fields-container").empty();
    processCount = 0;

    addProcess();
    const currentCard = $("#input-fields-container .card").last();

    currentCard.find('input[name="cell_id[]"]').val(``);
    currentCard.find('input[name="cell_name[]"]').val(``);

    const processId = currentCard
      .find(".add-description-btn")
      .data("process-id");

    response.machine_data.forEach((item) => {
      addDescription(processId);
      const descriptionContainer = currentCard.find(
        `#description-fields-${processId}`
      );
      const lastDescriptionRow = descriptionContainer
        .find(".machine-row")
        .last();

      lastDescriptionRow
        .find('input[name="machine_description[]"]')
        .val(item.description);

      const descriptionId = lastDescriptionRow
        .find(".add-machine-btn")
        .data("description-id");

      item.machine_nos.forEach((machineName) => {
        addMachine(descriptionId);
        const machineContainer = $(`#machine-fields-${descriptionId}`);
        const lastMachineRow = machineContainer.find(".machines-row").last();

        lastMachineRow
          .find('select[name="processName[]"]')
          .replaceWith(
            `<input type="text" name="processName[]" class="form-control" value="${machineName}" readonly>`
          );

        lastMachineRow.find('input[name="process_status[]"]').val("Active");
      });
    });

    Swal.fire(
      "Success",
      "All processes added inside a single Cell!",
      "success"
    );
  },

  error: function (xhr) {
    Swal.close(); // ✅ Close loading animation on error
    Swal.fire(
      "Error",
      xhr.responseJSON?.error || "Something went wrong.",
      "error"
    );
  },
});

});
