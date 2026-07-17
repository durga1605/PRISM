/**
 * Press Production Reports — DataTable, CSP-safe.
 */
(function () {
  "use strict";

  var meta = document.getElementById("pr-meta");
  if (!meta) return;

  var apiUrl = meta.getAttribute("data-api-url");
  var filtersUrl = meta.getAttribute("data-filters-url");
  var exportUrl = meta.getAttribute("data-export-url");
  var defaultFrom = meta.getAttribute("data-default-from");
  var defaultTo = meta.getAttribute("data-default-to");

  var currentReport = "production_single_day";
  var dataTable = null;
  var form = document.getElementById("pr-filters");
  var statusEl = document.getElementById("pr-status");
  var errorEl = document.getElementById("pr-error");
  var emptyEl = document.getElementById("pr-empty");
  var titleEl = document.getElementById("pr-table-title");
  var countEl = document.getElementById("pr-count");
  var subTabs = document.getElementById("prSubTabs");

  function qs(params) {
    var parts = [];
    Object.keys(params).forEach(function (key) {
      if (
        params[key] !== undefined &&
        params[key] !== null &&
        params[key] !== ""
      ) {
        parts.push(
          encodeURIComponent(key) + "=" + encodeURIComponent(params[key]),
        );
      }
    });
    return parts.join("&");
  }

  function filterParams() {
    return {
      from_date: document.getElementById("pr-from").value,
      to_date: document.getElementById("pr-to").value,
      shift: document.getElementById("pr-shift").value,
      machine: document.getElementById("pr-machine").value,
      work_order: document.getElementById("pr-wo").value,
      employee: document.getElementById("pr-emp").value,
      report: currentReport,
    };
  }

  function setStatus(text, ok) {
    statusEl.textContent = text;
    statusEl.className = "pr-status" + (ok === false ? " pr-status--err" : "");
  }

  function showError(msg) {
    if (!msg) {
      errorEl.classList.add("d-none");
      errorEl.textContent = "";
      return;
    }
    errorEl.textContent = msg;
    errorEl.classList.remove("d-none");
  }

  function fillSelect(sel, values, keep) {
    var prev = keep || sel.value;
    sel.innerHTML = "";
    var all = document.createElement("option");
    all.value = "";
    all.textContent = "All";
    sel.appendChild(all);
    (values || []).forEach(function (v) {
      var opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      if (v === prev) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function loadFilters() {
    var params = filterParams();
    delete params.machine;
    delete params.work_order;
    delete params.employee;
    delete params.report;
    return fetch(filtersUrl + "?" + qs(params), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("Filter load failed");
        return r.json();
      })
      .then(function (data) {
        fillSelect(document.getElementById("pr-machine"), data.machines);
        fillSelect(document.getElementById("pr-wo"), data.work_orders);
        fillSelect(document.getElementById("pr-emp"), data.employees);
      })
      .catch(function () {
        /* keep existing options */
      });
  }

  function destroyTable() {
    if (window.jQuery && jQuery.fn.DataTable) {
      var $t = jQuery("#pr-table");
      if (jQuery.fn.DataTable.isDataTable($t)) {
        $t.DataTable().clear().destroy();
      }
    }
    dataTable = null;
    var table = document.getElementById("pr-table");
    table.innerHTML = "<thead></thead><tbody></tbody>";
  }

  function renderTable(headers, rows) {
    destroyTable();
    var thead = document.querySelector("#pr-table thead");
    var tbody = document.querySelector("#pr-table tbody");
    var hr = document.createElement("tr");
    (headers || []).forEach(function (h) {
      var th = document.createElement("th");
      th.textContent = h;
      hr.appendChild(th);
    });
    if (!(headers || []).length) {
      var thEmpty = document.createElement("th");
      thEmpty.textContent = "";
      hr.appendChild(thEmpty);
    }
    thead.appendChild(hr);

    if (!rows || !rows.length) {
      emptyEl.classList.remove("d-none");
      countEl.textContent = "0 rows";
      return;
    }
    emptyEl.classList.add("d-none");
    rows.forEach(function (row) {
      var tr = document.createElement("tr");
      row.forEach(function (cell) {
        var td = document.createElement("td");
        td.textContent =
          cell === null || cell === undefined ? "-" : String(cell);
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    countEl.textContent = rows.length + " rows";

    if (window.jQuery && jQuery.fn.DataTable) {
      dataTable = jQuery("#pr-table").DataTable({
        pageLength: 10,
        lengthMenu: [10, 25, 50, 100],
        ordering: true,
        searching: true,
        scrollX: true,
        autoWidth: false,
        language: {
          emptyTable: "No data for selected filters.",
        },
      });
    }
  }

  function loadReport() {
    setStatus("Loading…");
    showError("");
    var params = filterParams();
    return fetch(apiUrl + "?" + qs(params), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("Report load failed");
        return r.json();
      })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || "No data");
        titleEl.textContent = data.title || "Report";
        renderTable(data.headers, data.rows);
        setStatus("Loaded");
      })
      .catch(function (err) {
        renderTable([], []);
        setStatus("Error", false);
        showError(err.message || "Failed to load report");
      });
  }

  function setMainTab(main, report) {
    document.querySelectorAll("#prMainTabs .nav-link").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-main") === main);
    });
    var isProd = main === "production";
    subTabs.classList.toggle("d-none", !isProd);
    if (isProd) {
      currentReport = report || "production_single_day";
      document.querySelectorAll("#prSubTabs .nav-link").forEach(function (btn) {
        btn.classList.toggle(
          "active",
          btn.getAttribute("data-report") === currentReport,
        );
      });
    } else {
      currentReport = report;
    }
  }

  document.querySelectorAll("#prMainTabs .nav-link").forEach(function (btn) {
    btn.addEventListener("click", function () {
      setMainTab(
        btn.getAttribute("data-main"),
        btn.getAttribute("data-report"),
      );
      loadReport();
    });
  });

  document.querySelectorAll("#prSubTabs .nav-link").forEach(function (btn) {
    btn.addEventListener("click", function () {
      currentReport = btn.getAttribute("data-report");
      document.querySelectorAll("#prSubTabs .nav-link").forEach(function (b) {
        b.classList.remove("active");
      });
      btn.classList.add("active");
      loadReport();
    });
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    loadFilters().then(loadReport);
  });

  document.getElementById("pr-reset").addEventListener("click", function () {
    document.getElementById("pr-from").value = defaultFrom;
    document.getElementById("pr-to").value = defaultTo;
    document.getElementById("pr-shift").value = "ALL";
    document.getElementById("pr-machine").value = "";
    document.getElementById("pr-wo").value = "";
    document.getElementById("pr-emp").value = "";
    setMainTab("production", "production_single_day");
    loadFilters().then(loadReport);
  });

  document.getElementById("pr-download").addEventListener("click", function () {
    window.location.href = exportUrl + "?" + qs(filterParams());
  });

  setMainTab("production", "production_single_day");
  loadFilters().then(loadReport);
})();
