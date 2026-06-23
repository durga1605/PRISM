(function () {
  function getCsrf() {
    var el = document.getElementById("csrfToken");
    return el ? el.value : "";
  }

  function getRoot() {
    return document.querySelector(".role-module-settings-page");
  }

  function getPlantCode() {
    var root = getRoot();
    return root ? root.getAttribute("data-plant-code") || "" : "";
  }

  function getSelectedRoleId() {
    var select = document.getElementById("roleModuleSelect");
    return select ? select.value : "";
  }

  function setStatus(card, enabled) {
    var status = card.querySelector(".module-settings-status");
    if (!status) {
      return;
    }
    status.textContent = enabled
      ? "Enabled for this role"
      : "Hidden for this role";
    status.classList.toggle("text-success", enabled);
    status.classList.toggle("text-secondary", !enabled);
  }

  function renderModules(modules) {
    var grid = document.getElementById("roleModuleSettingsGrid");
    if (!grid) {
      return;
    }

    grid.innerHTML = "";

    if (!modules || !modules.length) {
      grid.innerHTML =
        '<div class="col-12"><p class="text-muted">No modules configured.</p></div>';
      return;
    }

    modules.forEach(function (mod) {
      var col = document.createElement("div");
      col.className = "col-sm-6 col-md-4 col-lg-3";

      var enabled = !!mod.enabled;
      var statusClass = enabled ? "text-success" : "text-secondary";
      var statusText = enabled
        ? "Enabled for this role"
        : "Hidden for this role";
      var checked = enabled ? " checked" : "";

      col.innerHTML =
        '<div class="card module-settings-card h-100 shadow-sm border-0" data-module-key="' +
        mod.key +
        '">' +
        '<div class="card-body d-flex flex-column">' +
        '<div class="d-flex justify-content-between align-items-start gap-2 mb-2">' +
        "<div>" +
        '<h6 class="mb-1 fw-semibold module-settings-label">' +
        mod.label +
        "</h6>" +
        '<p class="mb-0 text-muted small">Code : ' +
        mod.code +
        "</p>" +
        "</div>" +
        '<div class="form-check form-switch module-settings-switch">' +
        '<input class="form-check-input role-module-toggle" type="checkbox" role="switch"' +
        ' id="role-mod-' +
        mod.key +
        '" data-module-key="' +
        mod.key +
        '"' +
        checked +
        ">" +
        "</div>" +
        "</div>" +
        '<p class="mt-auto mb-0 small module-settings-status ' +
        statusClass +
        '">' +
        statusText +
        "</p>" +
        "</div>" +
        "</div>";

      grid.appendChild(col);
    });

    bindToggleHandlers();
  }

  function loadModulesForRole(roleId) {
    var root = getRoot();
    if (!root || !roleId) {
      return;
    }

    var listUrl = root.getAttribute("data-api-list");
    if (!listUrl) {
      return;
    }

    var url = listUrl + "?role_id=" + encodeURIComponent(roleId);

    fetch(url, {
      method: "GET",
      headers: {
        "X-CSRFToken": getCsrf(),
      },
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, data: data };
        });
      })
      .then(function (result) {
        if (!result.ok) {
          alert(result.data.error || "Could not load role modules");
          return;
        }

        var roleNameEl = document.getElementById("roleModuleName");
        if (roleNameEl) {
          roleNameEl.textContent = result.data.role_name || roleId;
        }

        renderModules(result.data.modules || []);
      })
      .catch(function () {
        alert("Network error");
      });
  }

  function bindToggleHandlers() {
    document.querySelectorAll(".role-module-toggle").forEach(function (input) {
      input.addEventListener("change", function () {
        var key = input.getAttribute("data-module-key");
        var enabled = input.checked;
        var card = input.closest(".module-settings-card");
        var root = getRoot();
        var url = root ? root.getAttribute("data-api-toggle") : "";
        var roleId = getSelectedRoleId();

        input.disabled = true;

        fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCsrf(),
          },
          body: JSON.stringify({
            module_key: key,
            enabled: enabled,
            role_id: roleId,
            plant_code: getPlantCode(),
          }),
        })
          .then(function (res) {
            return res.json().then(function (data) {
              return { ok: res.ok, data: data };
            });
          })
          .then(function (result) {
            if (!result.ok) {
              input.checked = !enabled;
              alert(result.data.error || "Could not update module");
              return;
            }
            if (card) {
              setStatus(card, enabled);
            }
          })
          .catch(function () {
            input.checked = !enabled;
            alert("Network error");
          })
          .finally(function () {
            input.disabled = false;
          });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    bindToggleHandlers();

    var select = document.getElementById("roleModuleSelect");
    if (select) {
      select.addEventListener("change", function () {
        loadModulesForRole(select.value);
      });
    }
  });
})();
