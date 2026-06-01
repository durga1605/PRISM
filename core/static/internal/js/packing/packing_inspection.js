const _meta = document.getElementById("packing-inspection-meta").dataset;
const ADD_PACKING_URL = _meta.urlAddPacking;
const CSRF_TOKEN = _meta.csrf;

document.addEventListener("DOMContentLoaded", function () {
  const form = document.getElementById("packing-form");
  const packingContainer = document.getElementById("packing-container");
  const addPackingBtn = document.getElementById("add-packing-btn");
  let packingIndex = 0;

  if (!form || !packingContainer || !addPackingBtn) return;

  addPackingBtn.addEventListener("click", function () {
    packingIndex++;

    const packingGroup = document.createElement("div");
    packingGroup.className = "row packing-group mt-3";
    packingGroup.innerHTML = `
        <div class="col-md-4 mb-2">
          <label>Packing Type</label>
          <input type="text" name="packing_type_${packingIndex}" class="form-control" required>
        </div>
        <div class="col-md-3 mb-2">
          <label>Count</label>
          <input type="number" name="packing_count_${packingIndex}" class="form-control" required>
        </div>
        <div class="col-md-3 mb-2">
          <label>IP Address</label>
          <input type="text" name="packing_ip_${packingIndex}" class="form-control" >
        </div>
        <div class="col-md-2 d-flex align-items-end">
          <button type="button" class="btn btn-danger btn-sm remove-packing">Remove</button>
        </div>
      `;
    packingContainer.appendChild(packingGroup);
  });

  packingContainer.addEventListener("click", function (e) {
    if (e.target.classList.contains("remove-packing")) {
      e.target.closest(".packing-group").remove();
    }
  });

  form.addEventListener("submit", async function (event) {
    event.preventDefault();

    const processName = document.getElementById("category").value;
    if (!processName) {
      Swal.fire("Error", "Please select a process.", "error");
      return;
    }

    const inspectionType = form.querySelector(
      'input[name="inspection_type"]:checked',
    );
    if (!inspectionType) {
      Swal.fire("Error", "Please select an inspection type.", "error");
      return;
    }

    const packings = [];
    const packingGroups = document.querySelectorAll(".packing-group");

    packingGroups.forEach((group) => {
      const typeInput = group.querySelector('input[name^="packing_type_"]');
      const countInput = group.querySelector('input[name^="packing_count_"]');
      const ipInput = group.querySelector('input[name^="packing_ip_"]');
      if (typeInput && countInput) {
        packings.push({
          type: typeInput.value,
          count: countInput.value,
          ip_address: ipInput ? ipInput.value : "",
        });
      }
    });

    if (packings.length === 0) {
      Swal.fire("Error", "Please add at least one packing.", "error");
      return;
    }

    const payload = {
      process_name: processName,
      inspection_type: inspectionType.value,
      packings: packings,
    };
    try {
      const response = await fetch(ADD_PACKING_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": CSRF_TOKEN,
        },
        body: JSON.stringify(payload),
      });

      const result = await response.json();

      if (result.status === "success") {
        Swal.fire({
          title: "Success",
          text: result.message,
          icon: "success",
          timer: 1500,
          showConfirmButton: false,
        }).then(() => {
          window.location.href = result.redirect_url;
        });
      } else {
        Swal.fire("Error", result.message, "error");
      }
    } catch (error) {
      Swal.fire("Error", "Something went wrong.", "error");
    }
  });
});
