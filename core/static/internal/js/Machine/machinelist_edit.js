(function () {
  "use strict";

  var modalEl = document.getElementById("categoryModal");
  var categorySelect = document.getElementById("categorySelect");
  var modalMachineId = document.getElementById("modalMachineId");
  var saveBtn = document.getElementById("saveCategoryBtn");
  var currentSerial = "";
  var currentMachineId = "";
  var currentEditBtn = null;

  function getCookie(name) {
    var cookieValue = null;
    if (document.cookie && document.cookie !== "") {
      var cookies = document.cookie.split(";");
      for (var i = 0; i < cookies.length; i++) {
        var cookie = cookies[i].trim();
        if (cookie.substring(0, name.length + 1) === name + "=") {
          cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
          break;
        }
      }
    }
    return cookieValue;
  }

  function setSelectValue(selectEl, value) {
    var options = selectEl.options;
    for (var i = 0; i < options.length; i++) {
      if (options[i].value === value) {
        selectEl.selectedIndex = i;
        return;
      }
    }
    selectEl.selectedIndex = 0;
  }

  function fillFromButton(btn) {
    if (!btn) {
      return;
    }
    currentEditBtn = btn;
    currentSerial = btn.getAttribute("data-serial") || "";
    currentMachineId = btn.getAttribute("data-id") || "";
    if (modalMachineId) {
      modalMachineId.textContent = currentSerial;
    }
    setSelectValue(categorySelect, btn.getAttribute("data-category") || "");
  }

  function updateCategoryCell(category) {
    if (!currentEditBtn) {
      return;
    }

    currentEditBtn.setAttribute("data-category", category);

    var row = currentEditBtn.closest("tr");
    if (!row) {
      return;
    }

    var cell = row.querySelector(".category-cell");
    if (cell) {
      cell.textContent = category;
    }

    var dtApi = window.jQuery && jQuery.fn && jQuery.fn.DataTable;
    if (
      cell &&
      dtApi &&
      typeof dtApi.isDataTable === "function" &&
      dtApi.isDataTable("#machineTable")
    ) {
      jQuery("#machineTable").DataTable().cell(cell).data(category);
    }
  }

  function hideModal() {
    if (typeof bootstrap !== "undefined" && modalEl) {
      var modalInstance =
        bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
      modalInstance.hide();
      return;
    }
    if (modalEl) {
      modalEl.classList.remove("show");
      modalEl.style.display = "none";
      document.body.classList.remove("modal-open");
    }
  }

  function attachSaveButton() {
    if (!saveBtn) {
      return;
    }

    saveBtn.addEventListener("click", function () {
      if (!currentSerial && !currentMachineId) {
        alert("Machine ID is missing.");
        return;
      }

      var category = categorySelect.value;
      if (!category) {
        alert("Please select a category.");
        return;
      }

      var csrfToken = window.machineCategoryCsrf || getCookie("csrftoken");
      var formData = new FormData();
      formData.append("serial_number", currentSerial);
      formData.append("machine_id", currentMachineId);
      formData.append("category", category);
      formData.append("csrfmiddlewaretoken", csrfToken);

      var url = window.machineCategoryUrl || "/edit-machine-category/";

      saveBtn.disabled = true;

      fetch(url, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrfToken,
        },
        body: formData,
        credentials: "same-origin",
      })
        .then(function (response) {
          return response.text().then(function (text) {
            var data = {};
            if (text) {
              try {
                data = JSON.parse(text);
              } catch (error) {
                console.error(
                  "Category save response was not valid JSON:",
                  text,
                );
                data = { message: "Invalid server response." };
              }
            }

            return {
              ok: response.ok,
              status: response.status,
              data: data,
            };
          });
        })
        .then(function (result) {
          if (!result.ok || result.data.status !== "success") {
            alert(result.data.message || "Error saving category.");
            return;
          }

          updateCategoryCell(result.data.category || category);
          hideModal();
        })
        .catch(function (error) {
          console.error("Category save request failed:", error);
          alert("Request failed.");
        })
        .finally(function () {
          saveBtn.disabled = false;
        });
    });
  }

  if (modalEl) {
    modalEl.addEventListener("show.bs.modal", function (event) {
      fillFromButton(event.relatedTarget);
    });

    modalEl.addEventListener("hidden.bs.modal", function () {
      categorySelect.selectedIndex = 0;
    });
  }

  document.addEventListener("click", function (event) {
    var btn = event.target.closest(".btn-edit-category");
    if (!btn) {
      return;
    }
    fillFromButton(btn);
  });

  attachSaveButton();
})();
