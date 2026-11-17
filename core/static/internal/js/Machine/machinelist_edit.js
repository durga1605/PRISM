(function () {
  "use strict";

  var modalEl = document.getElementById("categoryModal");
  var categorySelect = document.getElementById("categorySelect");
  var enableCheckbox = document.getElementById("enableCheckbox");
  var lineSelect = document.getElementById("lineSelect");
  var cellIdSelect = document.getElementById("cellIdSelect");
  var ipAddressInput = document.getElementById("ipAddressInput");
  var interlockSecondsInput = document.getElementById("interlockSecondsInput");
  var modalMachineId = document.getElementById("modalMachineId");
  var saveBtn = document.getElementById("saveCategoryBtn");

  var categoryUrl = window.machineCategoryUrl || "/edit-machine-category/";
  var categoryCsrf = window.machineCategoryCsrf || getCookie("csrftoken");
  var statusUrl = window.machineStatusUrl || "/machine-enabled/";
  var statusCsrf = window.machineStatusCsrf || getCookie("csrftoken");
  var lineUrl = window.machineLineUrl || "/update-machine-line/";
  var lineCsrf = window.machineLineCsrf || getCookie("csrftoken");
  var lineListUrl = window.machineLineListUrl || "/api/line-master/";
  var machineEditUrl = window.machineEditUrl || "/edit-machine/";
  var machineEditCsrf = window.machineEditCsrf || getCookie("csrftoken");

  var currentSerial = "";
  var currentMachineId = "";
  var currentEditBtn = null;
  var currentRowCb = null;
  var currentLine = "";
  var currentCellId = "";
  var currentIpAddress = "";
  var currentInterlockSeconds = "";
  var lineOptionsLoaded = false;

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

  function saveMachineDetails(ipAddress, interlockSeconds, cellId) {
    var formData = new FormData();
    formData.append("serial_number", currentSerial);
    formData.append("machine_id", currentMachineId);
    formData.append("ip_address", ipAddress);
    formData.append("interlock_seconds", interlockSeconds);
    formData.append("cell_id", cellId);
    formData.append("csrfmiddlewaretoken", machineEditCsrf);

    return fetch(machineEditUrl, {
      method: "POST",
      headers: { "X-CSRFToken": machineEditCsrf },
      body: formData,
      credentials: "same-origin",
    })
      .then(parseSaveResponse())
      .then(function (result) {
        if (!result.ok || result.data.status !== "success") {
          throw new Error(
            result.data.message || "Error saving machine details.",
          );
        }
        return result;
      });
  }

  function updateMachineDetails(ipAddress, interlockSeconds, cellId) {
    if (!currentEditBtn) {
      return;
    }
    currentEditBtn.setAttribute("data-ip-address", ipAddress);
    currentEditBtn.setAttribute("data-interlock-seconds", interlockSeconds);
    currentEditBtn.setAttribute("data-cell-id", cellId);

    var row = currentEditBtn.closest("tr");
    if (!row) {
      return;
    }
    var ipCell = row.querySelector(".ip-address-cell");
    var interlockCell = row.querySelector(".interlock-seconds-cell");
    if (ipCell) {
      ipCell.textContent = ipAddress || "-";
    }
    if (interlockCell) {
      interlockCell.textContent = interlockSeconds || "-";
    }

    var dtApi = window.jQuery && jQuery.fn && jQuery.fn.DataTable;
    if (
      dtApi &&
      typeof dtApi.isDataTable === "function" &&
      dtApi.isDataTable("#machineTable")
    ) {
      var dataTable = jQuery("#machineTable").DataTable();
      if (ipCell) {
        dataTable.cell(ipCell).data(ipAddress || "-");
      }
      if (interlockCell) {
        dataTable
          .cell(interlockCell)
          .data(interlockSeconds || "-")
          .draw(false);
      }
    }
  }

  function setSelectValue(selectEl, value) {
    if (!selectEl) {
      return;
    }
    var options = selectEl.options;
    for (var i = 0; i < options.length; i++) {
      if (options[i].value === value) {
        selectEl.selectedIndex = i;
        return;
      }
    }
    selectEl.selectedIndex = 0;
  }

  // Apply the machine's saved line to the dropdown. If the saved line is no
  // longer present in PMS_line_master, keep it visible as an option so the
  // stored value is not silently lost.
  function applyCurrentLine() {
    if (!lineSelect) {
      return;
    }
    if (!currentLine) {
      lineSelect.selectedIndex = 0;
      return;
    }
    var found = false;
    for (var i = 0; i < lineSelect.options.length; i++) {
      if (lineSelect.options[i].value === currentLine) {
        found = true;
        break;
      }
    }
    if (!found) {
      var opt = document.createElement("option");
      opt.value = currentLine;
      opt.textContent = currentLine;
      lineSelect.appendChild(opt);
    }
    setSelectValue(lineSelect, currentLine);
  }

  function applyCurrentCellId() {
    if (!cellIdSelect) {
      return;
    }
    if (!currentCellId) {
      cellIdSelect.selectedIndex = 0;
      return;
    }
    var found = false;
    for (var i = 0; i < cellIdSelect.options.length; i++) {
      if (cellIdSelect.options[i].value === currentCellId) {
        found = true;
        break;
      }
    }
    if (!found) {
      var opt = document.createElement("option");
      opt.value = currentCellId;
      opt.textContent = currentCellId;
      cellIdSelect.appendChild(opt);
    }
    setSelectValue(cellIdSelect, currentCellId);
  }

  // The Edit Machine template ships the Line dropdown right below the Enable
  // checkbox. If the server is still serving a cached copy of the template
  // that predates it, create the control here so it is always available.
  // Idempotent: an existing #lineSelect is reused, never duplicated.
  function ensureLineSelect() {
    if (lineSelect) {
      return lineSelect;
    }
    var existing = document.getElementById("lineSelect");
    if (existing) {
      lineSelect = existing;
      return lineSelect;
    }

    var enableCheckboxEl = document.getElementById("enableCheckbox");
    var anchor = enableCheckboxEl
      ? enableCheckboxEl.closest(".form-check")
      : null;
    if (!anchor || !anchor.parentNode) {
      return null;
    }

    var label = document.createElement("label");
    label.setAttribute("for", "lineSelect");
    label.className = "form-label mt-2";
    label.textContent = "Line";

    var select = document.createElement("select");
    select.id = "lineSelect";
    select.className = "form-select";
    var placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Select Line";
    select.appendChild(placeholder);

    anchor.insertAdjacentElement("afterend", select);
    select.insertAdjacentElement("beforebegin", label);

    lineSelect = select;
    return lineSelect;
  }

  // Load line names from PMS_line_master into the Line dropdown.
  function loadLineOptions() {
    if (!ensureLineSelect()) {
      return Promise.resolve();
    }
    return fetch(lineListUrl, {
      headers: { "X-Requested-With": "XMLHttpRequest" },
      credentials: "same-origin",
    })
      .then(function (resp) {
        return resp.json();
      })
      .then(function (data) {
        if (!data || !data.success || !data.lines) {
          return;
        }
        lineSelect.innerHTML = '<option value="">Select Line</option>';
        data.lines.forEach(function (line) {
          if (!line || !line.line_name) {
            return;
          }
          var opt = document.createElement("option");
          opt.value = line.line_name;
          opt.textContent = line.line_name;
          lineSelect.appendChild(opt);
        });
        lineOptionsLoaded = true;
        applyCurrentLine();
      })
      .catch(function (error) {
        console.error("Line list fetch failed:", error);
      });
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
          throw new Error(result.data.message || "Error saving category.");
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
          throw new Error(result.data.message || "Error saving status.");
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

  function saveLine(line) {
    var formData = new FormData();
    formData.append("serial_number", currentSerial);
    formData.append("machine_id", currentMachineId);
    formData.append("line", line);
    formData.append("csrfmiddlewaretoken", lineCsrf);

    return fetch(lineUrl, {
      method: "POST",
      headers: { "X-CSRFToken": lineCsrf },
      body: formData,
      credentials: "same-origin",
    })
      .then(parseSaveResponse())
      .then(function (result) {
        if (!result.ok || result.data.status !== "success") {
          // Reject so the modal stays open and the user can pick another line.
          throw new Error(result.data.message || "Error saving line.");
        }
        return result;
      });
  }

  // The Line dropdown value is written to the machine's line field, so only
  // the Line data attribute is refreshed. The Machine ID (serial_number)
  // stays unchanged.
  function updateMachineIdCell(line) {
    if (!currentEditBtn) {
      return;
    }

    currentEditBtn.setAttribute("data-line", line);
    currentLine = line;

    var row = currentEditBtn.closest("tr");
    if (!row) {
      return;
    }

    var cell = row.querySelector(".machine-id-cell");
    if (cell) {
      cell.textContent = line;
    }

    var dtApi = window.jQuery && jQuery.fn && jQuery.fn.DataTable;
    if (
      cell &&
      dtApi &&
      typeof dtApi.isDataTable === "function" &&
      dtApi.isDataTable("#machineTable")
    ) {
      jQuery("#machineTable").DataTable().cell(cell).data(line).draw(false);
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

    currentLine = btn.getAttribute("data-line") || "";
    currentCellId = btn.getAttribute("data-cell-id") || "";
    currentIpAddress = btn.getAttribute("data-ip-address") || "";
    currentInterlockSeconds = btn.getAttribute("data-interlock-seconds") || "";
    if (ipAddressInput) {
      ipAddressInput.value = currentIpAddress;
    }
    if (interlockSecondsInput) {
      interlockSecondsInput.value = currentInterlockSeconds;
    }
    if (ensureLineSelect() && lineOptionsLoaded) {
      applyCurrentLine();
    }
    applyCurrentCellId();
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
      var line = lineSelect ? lineSelect.value : "";
      var cellId = cellIdSelect ? cellIdSelect.value : "";
      var ipAddress = ipAddressInput ? ipAddressInput.value.trim() : "";
      var interlockSeconds = interlockSecondsInput
        ? interlockSecondsInput.value.trim()
        : "";

      if (
        !category &&
        enabled === null &&
        !line &&
        cellId === currentCellId &&
        ipAddress === currentIpAddress &&
        interlockSeconds === currentInterlockSeconds
      ) {
        return;
      }

      var tasks = [];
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

      if (
        cellId !== currentCellId ||
        ipAddress !== currentIpAddress ||
        interlockSeconds !== currentInterlockSeconds
      ) {
        if (cellId !== currentCellId) {
          console.info(
            "Saving cell_id '%s' for machine '%s'",
            cellId,
            currentSerial || currentMachineId,
          );
        }
        tasks.push(
          saveMachineDetails(ipAddress, interlockSeconds, cellId).then(
            function () {
              currentIpAddress = ipAddress;
              currentInterlockSeconds = interlockSeconds;
              currentCellId = cellId;
              updateMachineDetails(ipAddress, interlockSeconds, cellId);
            },
          ),
        );
      }

      if (category) {
        tasks.push(saveCategory(category));
      }

      if (line && line !== currentLine) {
        tasks.push(
          saveLine(line).then(function (res) {
            if (res && res.data.serial_number) {
              updateMachineIdCell(res.data.serial_number);
            } else if (res) {
              updateMachineIdCell(line);
            }
          }),
        );
      }

      saveBtn.disabled = true;

      Promise.all(tasks)
        .then(function () {
          hideModal();
          window.location.reload();
        })
        .catch(function (error) {
          console.error("Save request failed:", error);
          alert((error && error.message) || "Request failed.");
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
      if (lineSelect) {
        lineSelect.selectedIndex = 0;
      }
      if (cellIdSelect) {
        cellIdSelect.selectedIndex = 0;
      }
      if (ipAddressInput) {
        ipAddressInput.value = "";
      }
      if (interlockSecondsInput) {
        interlockSecondsInput.value = "";
      }
      currentLine = "";
      currentCellId = "";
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
  loadLineOptions();
})();
