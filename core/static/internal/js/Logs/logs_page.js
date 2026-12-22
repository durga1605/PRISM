(function () {
  "use strict";

  var PAGE_SIZE = 25;

  function levelBadgeNode(lv) {
    var cls = "bg-secondary";
    if (lv === "SUCCESS") cls = "bg-success";
    else if (lv === "ERROR") cls = "bg-danger";
    else if (lv === "WARNING") cls = "bg-warning";
    else if (lv === "INFO") cls = "bg-info";
    var span = document.createElement("span");
    span.className = "badge " + cls;
    span.textContent = lv || "UNKNOWN";
    return span;
  }

  function setText(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  function init() {
    var cfg = document.getElementById("logsPage");
    if (!cfg) return;

    var mode = cfg.getAttribute("data-logs-mode") || "prism";
    var tableId = cfg.getAttribute("data-logs-table") || "logsTable";
    var url = cfg.getAttribute("data-logs-url") || "";
    var form = document.getElementById("logFilterForm");
    var tableEl = document.getElementById(tableId);
    if (!form || !tableEl || !url) return;

    var emptyMsg = document.getElementById("emptyMsg");
    var tableWrap = document.getElementById("logsTableWrap");
    var pager = document.getElementById("logsPager");
    var resetBtn = document.getElementById("resetFilter");
    var prevBtn = document.getElementById("prevPage");
    var nextBtn = document.getElementById("nextPage");
    var infoEl = document.getElementById("logsInfo");
    var applyBtn = document.getElementById("applyFilter");
    var moduleSelect = form.elements.module;

    var defaultStart = form.elements.start_date.value;
    var defaultEnd = form.elements.end_date.value;

    var allLogs = [];
    var currentPage = 0;
    var totalPages = 1;

    function cell(text, className) {
      var td = document.createElement("td");
      if (className) td.className = className;
      var str = text === null || text === undefined ? "-" : String(text);
      td.textContent = str;
      if (str.length > 80) {
        td.title = str;
        td.style.cursor = "help";
        td.setAttribute("data-full", str);
        td.addEventListener("click", function () {
          if (td.classList.contains("expanded")) {
            td.textContent = str.slice(0, 80) + "…";
            td.classList.remove("expanded");
          } else {
            td.textContent = td.getAttribute("data-full");
            td.classList.add("expanded");
          }
        });
      }
      return td;
    }

    function buildRow(log) {
      var tr = document.createElement("tr");
      var levelTd = document.createElement("td");
      levelTd.appendChild(levelBadgeNode(log.level_name));
      if (mode === "operator") {
        tr.appendChild(cell(log.timestamp_display));
        tr.appendChild(cell(log.module));
        tr.appendChild(cell(log.method));
        tr.appendChild(levelTd);
        tr.appendChild(cell(log.plant_code));
        tr.appendChild(cell(log.ip_address));
        tr.appendChild(cell(log.message, "log-message"));
        tr.appendChild(cell(log.path, "log-path"));
      } else {
        tr.appendChild(cell(log.timestamp_display));
        tr.appendChild(cell(log.module));
        tr.appendChild(cell(log.method));
        tr.appendChild(levelTd);
        tr.appendChild(cell(log.plant_code));
        tr.appendChild(cell(log.ip_address));
        tr.appendChild(cell(log.username));
        tr.appendChild(cell(log.message, "log-message"));
        tr.appendChild(cell(log.path, "log-path"));
      }
      return tr;
    }

    function updateSummary(rows) {
      var error = 0,
        warning = 0,
        info = 0,
        success = 0;
      rows.forEach(function (r) {
        if (r.level_name === "ERROR") error++;
        else if (r.level_name === "WARNING") warning++;
        else if (r.level_name === "INFO") info++;
        else if (r.level_name === "SUCCESS") success++;
      });
      setText("statTotal", rows.length);
      setText("statError", error);
      setText("statWarning", warning);
      setText("statInfo", info);
      setText("statSuccess", success);
    }

    function setEmpty(isEmpty) {
      if (emptyMsg) emptyMsg.classList.toggle("is-active", isEmpty);
      if (tableWrap) tableWrap.classList.toggle("is-empty", isEmpty);
      if (pager) pager.classList.toggle("is-empty", isEmpty);
    }

    function render() {
      totalPages = Math.max(1, Math.ceil(allLogs.length / PAGE_SIZE));
      if (currentPage > totalPages - 1) currentPage = totalPages - 1;
      if (currentPage < 0) currentPage = 0;
      var start = currentPage * PAGE_SIZE;
      var pageLogs = allLogs.slice(start, start + PAGE_SIZE);
      var tbody = tableEl.querySelector("tbody");
      tbody.innerHTML = "";
      pageLogs.forEach(function (log) {
        tbody.appendChild(buildRow(log));
      });
      if (infoEl) {
        if (allLogs.length === 0) infoEl.textContent = "No logs";
        else
          infoEl.textContent =
            "Showing " +
            (start + 1) +
            "-" +
            (start + pageLogs.length) +
            " of " +
            allLogs.length;
      }
      if (prevBtn) prevBtn.disabled = currentPage <= 0;
      if (nextBtn) nextBtn.disabled = currentPage >= totalPages - 1;
      updateSummary(allLogs);
      setEmpty(allLogs.length === 0);
    }

    function currentParams() {
      var params = new URLSearchParams();
      params.append("ajax", "1");
      new FormData(form).forEach(function (value, key) {
        if (key) params.append(key, value);
      });
      return params;
    }

    function updateModuleOptions(modules) {
      if (!moduleSelect || !Array.isArray(modules)) return;
      var selected = moduleSelect.value;
      moduleSelect.innerHTML = '<option value="">All modules</option>';
      modules
        .map(function (module) {
          return String(module || "").trim();
        })
        .filter(Boolean)
        .filter(function (module, index, list) {
          return list.indexOf(module) === index;
        })
        .sort(function (a, b) {
          return a.localeCompare(b);
        })
        .forEach(function (module) {
          var option = document.createElement("option");
          option.value = module;
          option.textContent = module;
          moduleSelect.appendChild(option);
        });
      if (
        Array.from(moduleSelect.options).some(function (option) {
          return option.value === selected;
        })
      ) {
        moduleSelect.value = selected;
      } else {
        moduleSelect.value = "";
      }
    }

    function applyFilter() {
      var start = form.elements.start_date.value;
      var end = form.elements.end_date.value;
      if (start && end && start > end) {
        window.alert(
          "The 'From' date and time cannot be after the 'To' date and time.",
        );
        return;
      }

      if (applyBtn) {
        applyBtn.disabled = true;
        applyBtn.textContent = "Loading...";
      }
      var separator = url.indexOf("?") === -1 ? "?" : "&";
      fetch(url + separator + currentParams().toString(), {
        headers: { Accept: "application/json" },
      })
        .then(function (response) {
          if (!response.ok) throw new Error("HTTP " + response.status);
          return response.json();
        })
        .then(function (resp) {
          if (resp && resp.logs) {
            allLogs = resp.logs;
            currentPage = 0;
            updateModuleOptions(resp.modules);
            render();
          }
        })
        .catch(function () {
          window.alert("Unable to load logs.");
        })
        .finally(function () {
          if (applyBtn) {
            applyBtn.disabled = false;
            applyBtn.textContent = "Apply filters";
          }
        });
    }

    // Attach listeners before any async work so filtering always works.
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      applyFilter();
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        form.elements.start_date.value = defaultStart;
        form.elements.end_date.value = defaultEnd;
        form.elements.level.value = "ALL";
        form.elements.module.value = "";
        form.elements.search.value = "";
        applyFilter();
      });
    }

    if (prevBtn)
      prevBtn.addEventListener("click", function () {
        if (currentPage > 0) {
          currentPage -= 1;
          render();
        }
      });
    if (nextBtn)
      nextBtn.addEventListener("click", function () {
        if (currentPage < totalPages - 1) {
          currentPage += 1;
          render();
        }
      });

    applyFilter();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
