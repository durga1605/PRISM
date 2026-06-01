document.addEventListener("DOMContentLoaded", function () {
  const meta = document.getElementById("user-add-meta")?.dataset;
  const workordersUrl = meta?.urlWorkorders || "";

  const workorderForm = document.getElementById("workorder-form");
  const statusDiv = document.getElementById("workorder-status");

  function showStatus(message, isSuccess) {
    if (!statusDiv) return;
    statusDiv.textContent = message;
    statusDiv.style.color = isSuccess ? "green" : "red";
  }

  if (workorderForm) {
    workorderForm.addEventListener("submit", function (e) {
      e.preventDefault();

      const workOrderNumber = document.getElementById("workorder-number")?.value;
      const partNumber = document.getElementById("part-number")?.value;
      const quantity = document.getElementById("quantity")?.value;
      const description = document.getElementById("description")?.value;

      if (!workOrderNumber || !partNumber || !quantity || !description) {
        showStatus("Please fill out all fields.", false);
        return;
      }

      const workOrderData = {
        work_order_number: workOrderNumber,
        part_number: partNumber,
        quantity: quantity,
        description: description,
      };

      if (!workordersUrl) return;

      fetch(workordersUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(workOrderData),
      })
        .then((response) => response.json())
        .then((data) => {
          if (data.success) {
            showStatus("Work Order saved successfully!", true);
            workorderForm.reset();
          } else {
            showStatus("Error saving Work Order. Please try again.", false);
          }
        })
        .catch((error) => {
          showStatus("Error: " + error.message, false);
        });
    });
  }

  const fileInput = document.querySelector(".file-upload");
  const profilePics = document.querySelectorAll(".profile-pic");

  if (fileInput) {
    fileInput.addEventListener("change", function (event) {
      const file = event.target.files[0];
      if (file) {
        const reader = new FileReader();
        reader.onload = function (e) {
          profilePics.forEach((img) => (img.src = e.target.result));
        };
        reader.readAsDataURL(file);
      }
    });
  }

  const form = document.querySelector("form");
  if (form) {
    form.addEventListener("submit", function (event) {
      const requiredFields = form.querySelectorAll("input[required], select[required]");
      let isValid = true;

      requiredFields.forEach((field) => {
        if (!field.value.trim()) {
          isValid = false;
          field.classList.add("is-invalid");
          field.nextElementSibling?.classList.add("text-danger");
        } else {
          field.classList.remove("is-invalid");
          field.nextElementSibling?.classList.remove("text-danger");
        }
      });

      if (!isValid) {
        event.preventDefault();
      }
    });
  }

  const plantDropdown = document.querySelector("select[name='type']");
  if (plantDropdown) {
    const plants = [
      { id: 1, name: "Plant A" },
      { id: 2, name: "Plant B" },
      { id: 3, name: "Plant C" },
    ];

    plants.forEach((plant) => {
      const option = document.createElement("option");
      option.value = plant.id;
      option.textContent = plant.name;
      plantDropdown.appendChild(option);
    });
  }

  const passwordFields = document.querySelectorAll("input[type='password']");
  passwordFields.forEach((passwordField) => {
    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.textContent = "Show";
    toggleBtn.classList.add("btn", "btn-sm", "btn-outline-secondary", "ms-2");

    passwordField.parentNode.appendChild(toggleBtn);

    toggleBtn.addEventListener("click", function () {
      if (passwordField.type === "password") {
        passwordField.type = "text";
        toggleBtn.textContent = "Hide";
      } else {
        passwordField.type = "password";
        toggleBtn.textContent = "Show";
      }
    });
  });

  const twoFactorCheckbox = document.getElementById("flexCheckChecked");
  if (twoFactorCheckbox) {
    twoFactorCheckbox.addEventListener("change", function () {
      if (this.checked) {
        alert("Two-Factor Authentication Enabled.");
      }
    });
  }
});
