(function () {
  "use strict";

  var modalEl = document.getElementById("categoryModal");
  var categorySelect = document.getElementById("categorySelect");
  var enableCheckbox = document.getElementById("enableCheckbox");
  var modalMachineId = document.getElementById("modalMachineId");
  var saveBtn = document.getElementById("saveCategoryBtn");

  var categoryUrl = window.machineCategoryUrl || "/edit-machine-category/";
  var categoryCsrf = window.machineCategoryCsrf || getCookie("csrftoken");
  var statusUrl = window.machineStatusUrl || "/machine-enabled/";
  var statusCsrf = window.machineStatusCsrf || getCookie("csrftoken");

  var currentSerial = "";
  var currentMachineId = "";
  var currentEditBtn = null;
  var currentRowCb = null;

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

  function parseSaveResponse() {
    return function (response) {
      return response.text().then(function (text) {
        var data = {};
        if (text) {
          try {
            data = JSON.parse(text);
          } catch (error) {
            console.error("Server response was not valid JSON:", text);
            data = { message: "Invalid server response." };
          }
        }
        return {
          ok: response.ok,
          status: response.status,
          data: data,
        };
      });
    };
  }

  function saveCategory(category) {
    var formData = new FormData();
    formData.append("serial_number", currentSerial);
    formData.append("machine_id", currentMachineId);
    formData.append("category", category);
    formData.append("csrfmiddlewaretoken", categoryCsrf);

    return fetch(categoryUrl, {
      method: "POST",
      headers: { "X-CSRFToken": categoryCsrf },
      body: formData,
      credentials: "same-origin",
    })
      .then(parseSaveResponse())
      .then(function (result) {
        if (!result.ok || result.data.status !== "success") {
          alert(result.data.message || "Error saving category.");
          return null;
        }
        return result;
      });
  }

  function saveEnabled(enabled) {
    var formData = new FormData();
    formData.append("serial_number", currentSerial);
    formData.append("machine_id", currentMachineId);
    formData.append("enabled", enabled);
    formData.append("csrfmiddlewaretoken", statusCsrf);

    return fetch(statusUrl, {
      method: "POST",
      headers: { "X-CSRFToken": statusCsrf },
      body: formData,
      credentials: "same-origin",
    })
      .then(parseSaveResponse())
      .then(function (result) {
        if (!result.ok || result.data.status !== "success") {
          alert(result.data.message || "Error saving status.");
          return null;
        }
        return result;
      });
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

  function updateEnabledCell(enabled) {
    if (!currentEditBtn) {
      return;
    }
    currentEditBtn.setAttribute("data-enabled", enabled);

    if (currentRowCb) {
      currentRowCb.checked = enabled;
    }

    var row = currentEditBtn.closest("tr");
    if (row) {
      var cb = row.querySelector(".enable-cell input.enable-toggle");
      if (cb) {
        cb.checked = enabled;
      }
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

  function fillFromButton(btn) {
    if (!btn) {
      return;
    }
    currentEditBtn = btn;
    currentSerial = btn.getAttribute("data-serial") || "";
    currentMachineId = btn.getAttribute("data-id") || "";
    currentRowCb = null;

    var row = btn.closest("tr");
    if (row) {
      var colCb = row.querySelector(".enable-cell input.enable-toggle");
      if (colCb) {
        currentRowCb = colCb;
      }
    }

    var enabledVal = btn.getAttribute("data-enabled");
    var enabledState = enabledVal === null ? true : enabledVal === "true";
    if (enableCheckbox) {
      enableCheckbox.checked = enabledState;
    }

    if (modalMachineId) {
      modalMachineId.textContent = currentSerial;
    }
    setSelectValue(categorySelect, btn.getAttribute("data-category") || "");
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
      var enabled = enableCheckbox ? enableCheckbox.checked : null;

      if (!category && enabled === null) {
        return;
      }

      var tasks = [];
      var categoryResult = null;

      if (enabled !== null) {
        tasks.push(
          saveEnabled(enabled).then(function (res) {
            if (res) {
              updateEnabledCell(
                res.data.enabled !== undefined ? res.data.enabled : enabled,
              );
            }
          }),
        );
      }

      if (category) {
        tasks.push(
          saveCategory(category).then(function (res) {
            categoryResult = res;
          }),
        );
      }

      saveBtn.disabled = true;

      Promise.all(tasks)
        .then(function () {
          hideModal();
        })
        .catch(function (error) {
          console.error("Save request failed:", error);
          alert("Request failed.");
        })
        .finally(function () {
          saveBtn.disabled = false;
        });
    });
  }

  function attachColumnToggle() {
    document.addEventListener("change", function (event) {
      var cb = event.target;
      if (!cb.classList.contains("enable-toggle")) {
        return;
      }

      var machineId = cb.getAttribute("data-id") || "";
      var serial = cb.getAttribute("data-serial") || "";
      var enabled = cb.checked;

      var formData = new FormData();
      formData.append("machine_id", machineId);
      formData.append("serial_number", serial);
      formData.append("enabled", enabled);
      formData.append("csrfmiddlewaretoken", statusCsrf);

      fetch(statusUrl, {
        method: "POST",
        headers: { "X-CSRFToken": statusCsrf },
        body: formData,
        credentials: "same-origin",
      })
        .then(parseSaveResponse())
        .then(function (result) {
          if (!result.ok || result.data.status !== "success") {
            cb.checked = !enabled;
            alert(result.data.message || "Error saving status.");
          }
        })
        .catch(function (error) {
          cb.checked = !enabled;
          console.error("Status save request failed:", error);
          alert("Request failed.");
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
  attachColumnToggle();
})();
