const _meta = document.getElementById("heat-add-meta").dataset;
const URL_SUBMIT = _meta.urlSubmit;

function readMachines() {
  const el = document.getElementById("heat-add-machines-json");
  if (!el) return [];
  try {
    return JSON.parse(el.textContent);
  } catch {
    return [];
  }
}

let HEAT_MACHINES = [];

function escHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/"/g, "&quot;");
}

function createMachineRow(processIndex) {
  const opts = HEAT_MACHINES.map(
    (m) => `<option value="${escHtml(m)}">${escHtml(m)}</option>`,
  ).join("");
  return `
            <div class="row machine-row">
               <div class="col-lg-4">
                    <label class="form-label fw-bold">Machine Name</label>
                    <select class="form-control" name="machine_name_${processIndex}[]" required>
                        <option value="">Select Machine</option>
                        ${opts}
                    </select>
                </div>
                <div class="col-lg-3">
                    <label class="form-label fw-bold">Status</label>
                    <select class="form-control" name="status_${processIndex}[]" required>
                        <option value="" selected disabled>Select</option>
                        <option value="Active">Active</option>
                        <option value="InActive">InActive</option>
                    </select>
                </div>
                <div class="col-lg-3">
                    <label class="form-label fw-bold">KG per Machine</label>
                    <input type="number" step="0.01" class="form-control" name="capacity_kg_${processIndex}[]" placeholder="Enter KG" required />
                </div>
            
                <div class="col-lg-2 d-flex align-items-end">
                    <button type="button" class="btn btn-danger btn-sm heat-remove-machine">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </div>
        `;
}

function addProcess() {
  const containers = document.querySelectorAll(".component-container");
  const lastSerial = containers.length;
  const processIndex = lastSerial;

  const container = document.createElement("div");
  container.className = "card p-2 component-container";

  container.innerHTML = `
            <div class="row">
                <div class="col-lg-2">
                    <label class="form-label fw-bold">S. No</label>
                    <input type="text" class="form-control" name="serial_no[]" value="${processIndex + 1}" readonly />
                </div>
                <div class="col-lg-5">
                    <label class="form-label fw-bold">Process Name</label>
                    <input type="text" class="form-control" name="process_name[]" placeholder="Enter Process Name" required />
                </div>
                <div class="col-lg-2 d-flex align-items-end justify-content-end">
                    <button type="button" class="btn btn-danger btn-sm heat-remove-container">
                        <i class="fa-solid fa-trash"></i> Remove Process
                    </button>
                </div>
                <div class="col-lg-2 d-flex align-items-end justify-content-end">
                    <button type="button" class="btn btn-success btn-sm heat-add-machine">
                        <i class="fa-solid fa-plus"></i> Add Machine
                    </button>
                </div>
            </div>
            <div class="machine-rows">
                ${createMachineRow(processIndex)}
            </div>
        `;

  document.getElementById("component-containers").appendChild(container);
}

function addMachine(button) {
  const card = button.closest(".component-container");
  const machineRows = card.querySelector(".machine-rows");
  const processIndex = Array.from(
    document.querySelectorAll(".component-container"),
  ).indexOf(card);

  const newRow = document.createElement("div");
  newRow.innerHTML = createMachineRow(processIndex);
  machineRows.appendChild(newRow.firstElementChild);
}

function removeMachine(button) {
  const machineRows = button.closest(".machine-rows");
  const rows = machineRows.querySelectorAll(".machine-row");

  if (rows.length > 1) {
    button.closest(".machine-row").remove();
  } else {
    Swal.fire({
      icon: "warning",
      title: "Required!",
      text: "At least one machine entry is required.",
    });
  }
}

function removeContainer(button) {
  const containers = document.querySelectorAll(".component-container");
  if (containers.length > 1) {
    button.closest(".component-container").remove();

    document.querySelectorAll(".component-container").forEach((card, index) => {
      card.querySelector("input[name='serial_no[]']").value = index + 1;

      card.querySelectorAll(".machine-row input, .machine-row select").forEach((field) => {
        const base = field.name.split("_")[0];
        field.name = `${base}_${index}[]`;
      });
    });
  } else {
    Swal.fire({
      icon: "warning",
      title: "Required!",
      text: "At least one process entry is required.",
    });
  }
}

document.addEventListener("DOMContentLoaded", function () {
  HEAT_MACHINES = readMachines();

  document
    .querySelector(".heat-add-process")
    ?.addEventListener("click", function () {
      addProcess();
    });

  const roots = document.getElementById("component-containers");
  roots?.addEventListener("click", function (e) {
    const rm = e.target.closest(".heat-remove-machine");
    if (rm) {
      removeMachine(rm);
      return;
    }
    const rc = e.target.closest(".heat-remove-container");
    if (rc) {
      removeContainer(rc);
      return;
    }
    const am = e.target.closest(".heat-add-machine");
    if (am) {
      addMachine(am);
    }
  });

  addProcess();
});

document.getElementById("projectForm")?.addEventListener("submit", function (event) {
  event.preventDefault();

  const processes = [];
  const processContainers = document.querySelectorAll(".component-container");

  for (const container of processContainers) {
    const serialInput = container.querySelector("input[name='serial_no[]']");
    const processInput = container.querySelector("input[name='process_name[]']");

    if (!serialInput || !processInput) {
      console.error("Missing process inputs.");
      return;
    }

    const serial_no = serialInput.value;
    const process_name = processInput.value;

    const machineRows = container.querySelectorAll(".machine-row");
    const machines = [];

    for (const row of machineRows) {
      const machine_name_input = row.querySelector("select[name^='machine_name_']");
      const capacity_kg_input = row.querySelector("input[name^='capacity_kg_']");
      const status_input = row.querySelector("select[name^='status_']");

      if (!machine_name_input || !capacity_kg_input || !status_input) {
        console.error("Missing machine fields.");
        return;
      }

      machines.push({
        machine_name: machine_name_input.value,
        capacity_kg: capacity_kg_input.value,
        status: status_input.value,
      });
    }

    processes.push({
      serial_no,
      process_name,
      machines,
    });
  }

  Swal.fire({
    title: "Confirm Submission",
    text: "Are you sure you want to submit this heat treatment process?",
    icon: "question",
    showCancelButton: true,
    confirmButtonText: "Yes, Submit",
    cancelButtonText: "Cancel",
  }).then((result) => {
    if (result.isConfirmed) {
      fetch(URL_SUBMIT, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": document.querySelector("[name=csrfmiddlewaretoken]").value,
        },
        body: JSON.stringify({
          heat_data: processes,
        }),
      })
        .then((response) => {
          if (!response.ok) throw new Error("Network response was not ok");
          return response.json();
        })
        .then((data) => {
          Swal.fire("Success!", data.message || "Data saved!", "success");
        })
        .catch((error) => {
          Swal.fire("Error!", "There was a problem saving the data.", "error");
          console.error("Error:", error);
        });
    }
  });
});
