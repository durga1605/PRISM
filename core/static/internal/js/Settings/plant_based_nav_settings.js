(function () {
  var listRequestId = 0;
  var dataCache = new Map();
  var loadingOverlay = null;

  function getRoot() {
    return document.querySelector(".page-settings-page");
  }

  function createLoadingOverlay() {
    if (loadingOverlay) return loadingOverlay;
    loadingOverlay = document.createElement("div");
    loadingOverlay.className = "page-settings-loading-overlay";
    loadingOverlay.innerHTML = '<div class="page-settings-spinner"></div>';
    document.body.appendChild(loadingOverlay);
    return loadingOverlay;
  }

  function showLoading() {
    var overlay = createLoadingOverlay();
    requestAnimationFrame(function () {
      overlay.classList.add("visible");
    });
    document.body.style.overflow = "hidden";
  }

  function hideLoading() {
    if (loadingOverlay) {
      loadingOverlay.classList.remove("visible");
      setTimeout(function () {
        if (loadingOverlay && !loadingOverlay.classList.contains("visible")) {
          document.body.style.overflow = "";
        }
      }, 150);
    }
  }

  function getSelectedRole() {
    var select = document.getElementById("pageSettingsRole");
    return select ? select.value : "";
  }

  function getSelectedModule() {
    var select = document.getElementById("pageSettingsModule");
    return select ? select.value : "";
  }

  function getSelectedCategory() {
    var select = document.getElementById("pageSettingsCategory");
    return select ? select.value : "";
  }

  var filterDebounceTimer = null;

  function filterPages() {
    var grid = document.getElementById("pageSettingsGrid");
    var category = getSelectedCategory();
    if (!grid) {
      return;
    }

    clearTimeout(filterDebounceTimer);
    filterDebounceTimer = setTimeout(function () {
      Array.prototype.forEach.call(grid.children, function (column) {
        if (column.classList.contains("page-settings-column")) {
          column.hidden =
            category !== "" &&
            column.getAttribute("data-category") !== category;
        }
      });
    }, 50);
  }

  function renderModuleOptions(modules, preferredKey) {
    var select = document.getElementById("pageSettingsModule");
    if (!select) {
      return "";
    }

    select.innerHTML = "";
    (modules || []).forEach(function (module) {
      var option = document.createElement("option");
      option.value = module.key;
      option.textContent = module.label;
      select.appendChild(option);
    });

    var preferredExists = (modules || []).some(function (module) {
      return module.key === preferredKey;
    });
    if (preferredExists) {
      select.value = preferredKey;
    } else if (select.options.length) {
      select.selectedIndex = 0;
    }
    select.disabled = select.options.length === 0;
    return select.value;
  }

  function renderCategories(categories, preferredCategory) {
    var field = document.getElementById("pageSettingsCategoryField");
    var select = document.getElementById("pageSettingsCategory");
    if (!field || !select) {
      return;
    }

    select.innerHTML = "";
    (categories || []).forEach(function (category) {
      var option = document.createElement("option");
      option.value = category;
      option.textContent = category;
      select.appendChild(option);
    });

    field.hidden = !categories || categories.length === 0;
    if ((categories || []).indexOf(preferredCategory) >= 0) {
      select.value = preferredCategory;
    } else if (select.options.length) {
      select.selectedIndex = 0;
    }
  }

  function appendEmptyMessage(grid) {
    var empty = document.createElement("div");
    empty.className = "col-12 page-settings-empty";
    var message = document.createElement("p");
    message.className = "text-muted mb-0";
    message.textContent = "No menu pages are configured for this module.";
    empty.appendChild(message);
    grid.appendChild(empty);
  }

  function renderPages(pages) {
    var grid = document.getElementById("pageSettingsGrid");
    if (!grid) {
      return;
    }
    grid.innerHTML = "";

    if (!pages || !pages.length) {
      appendEmptyMessage(grid);
      return;
    }

    pages.forEach(function (page, index) {
      var column = document.createElement("div");
      column.className = "col-sm-6 col-lg-4 col-xl-3 page-settings-column";
      column.setAttribute("data-page-key", page.key);
      column.setAttribute("data-category", page.category || "");

      var card = document.createElement("article");
      card.className = "page-settings-card";

      var heading = document.createElement("div");
      heading.className = "page-settings-card-heading";
      var labelWrapper = document.createElement("div");
      var label = document.createElement("h6");
      label.className = "mb-1 fw-semibold";
      label.textContent = page.label;
      labelWrapper.appendChild(label);

      if (page.category) {
        var category = document.createElement("p");
        category.className = "mb-0 small text-muted";
        category.textContent = page.category;
        labelWrapper.appendChild(category);
      }

      var switchWrapper = document.createElement("div");
      switchWrapper.className = "form-check form-switch mb-0";
      var input = document.createElement("input");
      input.className = "form-check-input page-settings-toggle";
      input.type = "checkbox";
      input.setAttribute("role", "switch");
      input.id = "page-setting-" + index;
      input.setAttribute("data-page-key", page.key);
      input.checked = !!page.enabled;
      switchWrapper.appendChild(input);

      heading.appendChild(labelWrapper);
      heading.appendChild(switchWrapper);

      var status = document.createElement("p");
      status.className =
        "page-settings-status mb-0 small" + (page.enabled ? " is-enabled" : "");
      status.textContent = page.enabled
        ? "Enabled for this role"
        : "Hidden for this role";

      card.appendChild(heading);
      card.appendChild(status);
      column.appendChild(card);
      grid.appendChild(column);
    });
    filterPages();
  }

  function updateRoleName(roleName) {
    var element = document.getElementById("pageSettingsRoleName");
    if (element) {
      element.textContent = roleName || getSelectedRole();
    }
  }

  function updateActiveSidebarPage(pageKey, enabled) {
    var root = getRoot();
    if (
      !root ||
      root.getAttribute("data-current-role-id") !== getSelectedRole()
    ) {
      return;
    }

    var links = document.querySelectorAll("#sidebar-menu a[href]");
    Array.prototype.forEach.call(links, function (link) {
      if (link.getAttribute("href") === pageKey) {
        var pageItem = link.closest("li");
        if (pageItem) {
          pageItem.hidden = !enabled;
        }
      }
    });

    var menu = document.querySelector("#sidebar-menu");
    var submenu = menu
      ? Array.prototype.slice
          .call(menu.querySelectorAll("ul.sub-nav"))
          .reverse()
      : [];
    submenu.forEach(function (list) {
      var parentItem = list.closest("li");
      if (!parentItem) {
        return;
      }
      var childItems = Array.prototype.slice
        .call(list.children)
        .filter(function (child) {
          return child.tagName === "LI";
        });
      if (childItems.length) {
        parentItem.hidden = childItems.every(function (child) {
          return child.hidden;
        });
      }
    });
  }

  function loadSettings(preferredModule, preferredCategory) {
    var root = getRoot();
    var roleId = getSelectedRole();
    var version = root ? root.getAttribute("data-version") : "1";
    if (!root || !roleId) {
      renderModuleOptions([], "");
      renderCategories([], "");
      renderPages([]);
      return;
    }

    var cacheKey = roleId + "|" + version + "|" + (preferredModule || "");
    var cached = dataCache.get(cacheKey);
    if (cached) {
      applyCachedData(cached, preferredModule, preferredCategory);
      return;
    }

    var listUrl = root.getAttribute("data-api-list");
    var requestId = ++listRequestId;
    var query = "?role_id=" + encodeURIComponent(roleId);
    if (preferredModule) {
      query += "&module_key=" + encodeURIComponent(preferredModule);
    }

    var grid = document.getElementById("pageSettingsGrid");
    if (grid) {
      showSkeletonLoaders(grid, 12);
    }
    showLoading();

    fetch(listUrl + query, {
      method: "GET",
      headers: {
        "X-CSRFToken": document.getElementById("csrfToken").value,
      },
    })
      .then(function (response) {
        return response.json().then(function (data) {
          return { ok: response.ok, data: data };
        });
      })
      .then(function (result) {
        hideLoading();
        var grid = document.getElementById("pageSettingsGrid");
        if (grid) {
          removeSkeletonLoaders(grid);
        }
        if (requestId !== listRequestId) {
          return;
        }
        if (!result.ok) {
          alert(result.data.error || "Could not load page settings");
          return;
        }

        dataCache.set(cacheKey, result.data);

        var moduleKey = renderModuleOptions(
          result.data.modules || [],
          preferredModule || getSelectedModule(),
        );
        renderCategories(result.data.categories || [], preferredCategory);
        renderPages(result.data.pages || []);
        updateRoleName(result.data.role_name);

        if (moduleKey && !preferredModule) {
          loadSettings(moduleKey, preferredCategory);
        }
      })
      .catch(function () {
        hideLoading();
        var grid = document.getElementById("pageSettingsGrid");
        if (grid) {
          removeSkeletonLoaders(grid);
        }
        if (requestId === listRequestId) {
          alert("Network error while loading page settings");
        }
      });
  }

  function showSkeletonLoaders(grid, count) {
    grid.classList.add("skeleton-loading");
    grid.innerHTML = "";
    var skeletonCount = count || 12;
    for (var i = 0; i < skeletonCount; i++) {
      var column = document.createElement("div");
      column.className = "col-sm-6 col-lg-4 col-xl-3 page-settings-column";
      var skeleton = document.createElement("div");
      skeleton.className = "page-settings-skeleton";
      skeleton.innerHTML =
        '<div class="skeleton-line medium"></div>' +
        '<div class="skeleton-line short"></div>' +
        '<div class="skeleton-switch"></div>';
      column.appendChild(skeleton);
      grid.appendChild(column);
    }
  }

  function removeSkeletonLoaders(grid) {
    grid.classList.remove("skeleton-loading");
  }

  function applyCachedData(data, preferredModule, preferredCategory) {
    var grid = document.getElementById("pageSettingsGrid");
    if (grid) {
      showSkeletonLoaders(grid, 12);
      showLoading();
      requestAnimationFrame(function () {
        requestAnimationFrame(function () {
          hideLoading();
          removeSkeletonLoaders(grid);
          renderCachedContent(data, preferredModule, preferredCategory);
        });
      });
    } else {
      renderCachedContent(data, preferredModule, preferredCategory);
    }
  }

  function renderCachedContent(data, preferredModule, preferredCategory) {
    var moduleKey = renderModuleOptions(
      data.modules || [],
      preferredModule || getSelectedModule(),
    );
    renderCategories(data.categories || [], preferredCategory);
    renderPages(data.pages || []);
    updateRoleName(data.role_name);

    if (moduleKey && !preferredModule) {
      loadSettings(moduleKey, preferredCategory);
    }
  }

  function updatePage(input) {
    var root = getRoot();
    var toggleUrl = root ? root.getAttribute("data-api-toggle") : "";
    var column = input.closest(".page-settings-column");
    var card = column ? column.querySelector(".page-settings-card") : null;
    var status = column ? column.querySelector(".page-settings-status") : null;
    var enabled = input.checked;

    input.disabled = true;
    if (card) {
      card.classList.add("page-settings-updating");
    }
    fetch(toggleUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": document.getElementById("csrfToken").value,
      },
      body: JSON.stringify({
        role_id: getSelectedRole(),
        module_key: getSelectedModule(),
        page_key: input.getAttribute("data-page-key"),
        enabled: enabled,
        plant_code: root ? root.getAttribute("data-plant-code") : "",
      }),
    })
      .then(function (response) {
        return response.json().then(function (data) {
          return { ok: response.ok, data: data };
        });
      })
      .then(function (result) {
        if (!result.ok) {
          input.checked = !enabled;
          alert(result.data.error || "Could not update page setting");
          return;
        }
        if (status) {
          status.textContent = enabled
            ? "Enabled for this role"
            : "Hidden for this role";
          status.classList.toggle("is-enabled", enabled);
        }
        updateActiveSidebarPage(input.getAttribute("data-page-key"), enabled);
      })
      .catch(function () {
        input.checked = !enabled;
        alert("Network error while updating page setting");
      })
      .finally(function () {
        input.disabled = false;
        if (card) {
          card.classList.remove("page-settings-updating");
        }
      });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var roleSelect = document.getElementById("pageSettingsRole");
    var moduleSelect = document.getElementById("pageSettingsModule");
    var categorySelect = document.getElementById("pageSettingsCategory");
    var grid = document.getElementById("pageSettingsGrid");

    if (roleSelect) {
      roleSelect.addEventListener("change", function () {
        dataCache.clear();
        loadSettings(getSelectedModule(), "");
      });
    }
    if (moduleSelect) {
      moduleSelect.addEventListener("change", function () {
        loadSettings(moduleSelect.value, "");
      });
    }
    if (categorySelect) {
      categorySelect.addEventListener("change", filterPages);
    }
    if (grid) {
      grid.addEventListener("change", function (event) {
        if (event.target.matches(".page-settings-toggle")) {
          updatePage(event.target);
        }
      });
      filterPages();
    }
  });
})();
