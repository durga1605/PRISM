/**
 * Press Production Reports — table UI matching uploaded format.
 * CSP-safe (no inline handlers).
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
  var currentMain = "production";
  var dataTable = null;
  var lastHeaders = [];
  var form = document.getElementById("pr-filters");
  var statusEl = document.getElementById("pr-status");
  var errorEl = document.getElementById("pr-error");
  var emptyEl = document.getElementById("pr-empty");
  var titleEl = document.getElementById("pr-table-title");
  var countEl = document.getElementById("pr-count");
  var subTabs = document.getElementById("prSubTabs");
  var columnsSel = document.getElementById("pr-columns");

  /** Which filter groups show for each main tab */
  var FILTER_MAP = {
    production: [
      "range",
      "shift_group",
      "shift",
      "machine",
      "work_order",
      "employee",
    ],
    cycle: ["cycle", "shift_group", "shift", "machine", "work_order"],
    work: [
      "range",
      "shift_group",
      "shift",
      "machine",
      "employee",
      "work_order",
      "work_status",
    ],
    workorder_plan: ["range", "shift_group", "shift", "work_order"],
    workflow: ["range", "shift_group", "shift", "work_order"],
    performance: ["range", "shift_group", "shift", "work_order"],
    consumption: ["range", "shift_group", "shift", "work_order"],
    insights: ["range", "insights", "machine", "employee", "work_order"],
    comparative: ["range", "comparative"],
  };

  var TOTAL_COLS = {
    production_single_day: {
      planned: 5,
      production: 6,
      verified: 9,
      difference: 10,
    },
  };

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
    var fromEl = document.getElementById("pr-from");
    var toEl = document.getElementById("pr-to");
    var dateEl = document.getElementById("pr-date");
    var from = fromEl.value;
    var to = toEl.value;
    if (currentReport === "cycle" && dateEl && dateEl.value) {
      from = dateEl.value;
      to = dateEl.value;
    }
    return {
      from_date: from,
      to_date: to,
      date: dateEl ? dateEl.value : "",
      shift: document.getElementById("pr-shift").value,
      machine: document.getElementById("pr-machine").value,
      work_order: document.getElementById("pr-wo").value,
      employee: document.getElementById("pr-emp").value,
      work_status: document.getElementById("pr-work-status").value,
      handling: document.getElementById("pr-handling").value,
      comparison1: document.getElementById("pr-cmp1").value,
      comparison2: document.getElementById("pr-cmp2").value,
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

  function fillSelect(sel, values, placeholder) {
    var prev = sel.value;
    sel.innerHTML = "";
    var all = document.createElement("option");
    all.value = "";
    all.textContent = placeholder || "All";
    sel.appendChild(all);
    (values || []).forEach(function (v) {
      var opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      if (v === prev) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function applyFilterVisibility() {
    var show = FILTER_MAP[currentMain] || FILTER_MAP.production;
    document.querySelectorAll(".pr-f").forEach(function (el) {
      var key = el.getAttribute("data-show");
      var on = show.indexOf(key) !== -1;
      el.classList.toggle("d-none", !on);
    });
    // Cycle: single date instead of range
    if (currentMain === "cycle") {
      document
        .querySelectorAll('.pr-f[data-show="range"]')
        .forEach(function (el) {
          el.classList.add("d-none");
        });
      document
        .querySelectorAll('.pr-f[data-show="cycle"]')
        .forEach(function (el) {
          el.classList.remove("d-none");
        });
    }
  }

  function loadFilters() {
    var params = filterParams();
    delete params.machine;
    delete params.work_order;
    delete params.employee;
    delete params.report;
    delete params.work_status;
    delete params.handling;
    delete params.comparison1;
    delete params.comparison2;
    return fetch(filtersUrl + "?" + qs(params), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("Filter load failed");
        return r.json();
      })
      .then(function (data) {
        fillSelect(
          document.getElementById("pr-machine"),
          data.machines,
          "Select machine",
        );
        fillSelect(
          document.getElementById("pr-wo"),
          data.work_orders,
          "Select work order",
        );
        fillSelect(
          document.getElementById("pr-emp"),
          data.employees,
          "Select employee",
        );
      })
      .catch(function () {
        /* keep existing options */
      });
  }

  function toNum(v) {
    if (v === null || v === undefined || v === "-" || v === "") return 0;
    var n = Number(v);
    return isNaN(n) ? 0 : n;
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
    table.innerHTML = "<thead></thead><tbody></tbody><tfoot></tfoot>";
  }

  function syncColumnPicker(headers) {
    if (!columnsSel) return;
    var prev = {};
    Array.prototype.forEach.call(columnsSel.options, function (opt) {
      prev[opt.value] = opt.selected;
    });
    columnsSel.innerHTML = "";
    (headers || []).forEach(function (h, idx) {
      if (idx === 0) return; // keep S.No always
      var opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = h;
      opt.selected = prev[String(idx)] !== false;
      columnsSel.appendChild(opt);
    });
  }

  function visibleColumnIndexes(headers) {
    if (currentMain !== "insights" || !columnsSel) {
      return headers.map(function (_, i) {
        return i;
      });
    }
    var selected = Array.prototype.filter
      .call(columnsSel.options, function (o) {
        return o.selected;
      })
      .map(function (o) {
        return Number(o.value);
      });
    if (!selected.length) {
      return headers.map(function (_, i) {
        return i;
      });
    }
    return [0].concat(selected).sort(function (a, b) {
      return a - b;
    });
  }

  function buildFooter(headers, rows, visible) {
    var map = TOTAL_COLS[currentReport];
    if (!map || !rows || !rows.length) return null;
    var foot = headers.map(function () {
      return "";
    });
    foot[0] = "Total";
    Object.keys(map).forEach(function (key) {
      var idx = map[key];
      var sum = 0;
      rows.forEach(function (row) {
        sum += toNum(row[idx]);
      });
      foot[idx] = Math.round(sum);
    });
    return visible.map(function (i) {
      return foot[i] || "";
    });
  }

  function renderTable(headers, rows) {
    destroyTable();
    lastHeaders = headers || [];
    if (currentMain === "insights") {
      syncColumnPicker(lastHeaders);
    }
    var visible = visibleColumnIndexes(lastHeaders);
    var thead = document.querySelector("#pr-table thead");
    var tbody = document.querySelector("#pr-table tbody");
    var tfoot = document.querySelector("#pr-table tfoot");
    var hr = document.createElement("tr");
    visible.forEach(function (i) {
      var th = document.createElement("th");
      th.textContent = lastHeaders[i] || "";
      hr.appendChild(th);
    });
    if (!visible.length) {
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
      visible.forEach(function (i) {
        var td = document.createElement("td");
        var cell = row[i];
        td.textContent =
          cell === null || cell === undefined ? "-" : String(cell);
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });

    var footVals = buildFooter(lastHeaders, rows, visible);
    if (footVals) {
      var fr = document.createElement("tr");
      footVals.forEach(function (v) {
        var td = document.createElement("td");
        td.innerHTML = v !== "" ? "<strong>" + v + "</strong>" : "";
        fr.appendChild(td);
      });
      tfoot.appendChild(fr);
    }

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
          emptyTable: "No data found.",
          info: "_START_ - _END_ of _TOTAL_",
          lengthMenu: "_MENU_ / page",
        },
      });
    }
  }

  function loadReport() {
    setStatus("Loading…");
    showError("");
    applyFilterVisibility();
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
        showError(err.message || "Failed to load");
      });
  }

  function setMainTab(main, report) {
    currentMain = main;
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
    applyFilterVisibility();
  }

  document.querySelectorAll("#prMainTabs .nav-link").forEach(function (btn) {
    btn.addEventListener("click", function () {
      setMainTab(
        btn.getAttribute("data-main"),
        btn.getAttribute("data-report"),
      );
      loadFilters().then(loadReport);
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
    document.getElementById("pr-date").value = defaultTo;
    document.getElementById("pr-shift").value = "ALL";
    document.getElementById("pr-machine").value = "";
    document.getElementById("pr-wo").value = "";
    document.getElementById("pr-emp").value = "";
    document.getElementById("pr-work-status").value = "";
    document.getElementById("pr-handling").value = "with";
    document.getElementById("pr-cmp1").value = "Operator";
    document.getElementById("pr-cmp2").value = "Loss";
    setMainTab("production", "production_single_day");
    loadFilters().then(loadReport);
  });

  document.getElementById("pr-download").addEventListener("click", function () {
    window.location.href = exportUrl + "?" + qs(filterParams());
  });

  setMainTab("production", "production_single_day");
  loadFilters().then(loadReport);
})();
