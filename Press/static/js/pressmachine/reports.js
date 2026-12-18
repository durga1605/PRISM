/**
 * Press Production Reports — charts for production sub-tabs, tables for others.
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

  var currentReport = "production";
  var currentMain = "production";
  var dataTable = null;
  var lastHeaders = [];
  var chartInstance = null;
  var chartData = null;
  var chartPage = 1;

  var form = document.getElementById("pr-filters");
  var statusEl = document.getElementById("pr-status");
  var errorEl = document.getElementById("pr-error");
  var emptyEl = document.getElementById("pr-empty");
  var titleEl = document.getElementById("pr-table-title");
  var countEl = document.getElementById("pr-count");
  var columnsSel = document.getElementById("pr-columns");
  var tableCard = document.getElementById("pr-table-card");
  var chartCard = document.getElementById("pr-chart-card");
  var chartTitleEl = document.getElementById("pr-chart-title");
  var chartSubEl = document.getElementById("pr-chart-sub");
  var chartTotalsEl = document.getElementById("pr-chart-totals");
  var chartEmptyEl = document.getElementById("pr-chart-empty");
  var chartPageInfo = document.getElementById("pr-chart-page-info");
  var chartPageNum = document.getElementById("pr-chart-page-num");
  var chartPrevBtn = document.getElementById("pr-chart-prev");
  var chartNextBtn = document.getElementById("pr-chart-next");
  var chartPageSizeSel = document.getElementById("pr-chart-page-size");

  var PRODUCTION_CHARTS = {
    production_single_day: true,
    production_part_stroke: true,
    production_part_date: true,
    production_machine_part: true,
    production_part_spm: true,
    production_hour_stroke: true,
  };

  /** Filters shown per production sub-report (matches reference UI) */
  var PROD_FILTER_MAP = {
    production_single_day: ["single_date", "shift_group", "shift", "machine"],
    production_part_stroke: ["range", "shift_group", "shift", "part"],
    production_part_date: ["range", "shift_group", "shift", "part"],
    production_machine_part: [
      "range",
      "shift_group",
      "shift",
      "machine",
      "part",
    ],
    production_part_spm: ["single_date", "machine", "spm_time", "part"],
    production_hour_stroke: [
      "single_date",
      "shift_group",
      "shift",
      "machine",
      "part",
    ],
  };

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
    production: {
      planned: 5,
      production: 6,
      verified: 9,
      difference: 10,
    },
  };

  var HC_BASE = {
    chart: { backgroundColor: "transparent", style: { fontFamily: "inherit" } },
    title: { text: null },
    credits: { enabled: false },
    exporting: {
      enabled: true,
      buttons: {
        contextButton: {
          menuItems: [
            "downloadPNG",
            "downloadJPEG",
            "downloadPDF",
            "downloadCSV",
          ],
        },
      },
    },
  };

  function isChartReport() {
    return !!PRODUCTION_CHARTS[currentReport];
  }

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
    if (
      isChartReport() &&
      (currentReport === "production_single_day" ||
        currentReport === "production_hour_stroke" ||
        currentReport === "production_part_spm")
    ) {
      to = from;
    }
    return {
      from_date: from,
      to_date: to,
      date: dateEl ? dateEl.value : "",
      shift: document.getElementById("pr-shift").value,
      machine: document.getElementById("pr-machine").value,
      work_order: document.getElementById("pr-wo").value,
      process: document.getElementById("pr-part").value,
      employee: document.getElementById("pr-emp").value,
      from_time: document.getElementById("pr-from-time").value,
      to_time: document.getElementById("pr-to-time").value,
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
      if (v && typeof v === "object") {
        opt.value = v.id || v.value || "";
        opt.textContent = v.label || v.id || "";
      } else {
        opt.value = v;
        opt.textContent = v;
      }
      if (opt.value === prev) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function applyFilterVisibility() {
    var show;
    if (isChartReport()) {
      show =
        PROD_FILTER_MAP[currentReport] || PROD_FILTER_MAP.production_single_day;
    } else {
      show = FILTER_MAP[currentMain] || FILTER_MAP.production;
    }

    document.querySelectorAll(".pr-f").forEach(function (el) {
      var keys = (el.getAttribute("data-show") || "").split(/\s+/);
      var on = keys.some(function (k) {
        return show.indexOf(k) !== -1;
      });
      el.classList.toggle("d-none", !on);
    });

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

    tableCard.classList.toggle("d-none", isChartReport());
    chartCard.classList.toggle("d-none", !isChartReport());
  }

  function fillShiftSelect(shiftOptions) {
    var shiftSel = document.getElementById("pr-shift");
    if (!shiftOptions || !shiftOptions.length || !shiftSel) return;
    var cur = shiftSel.value;
    shiftSel.innerHTML = "";
    shiftOptions.forEach(function (s) {
      var opt = document.createElement("option");
      opt.value = s.name;
      opt.textContent = s.label || s.name;
      if (s.name === cur) opt.selected = true;
      shiftSel.appendChild(opt);
    });
    if (!shiftSel.value) shiftSel.value = "ALL";
  }

  function loadFilters() {
    var params = filterParams();
    delete params.machine;
    delete params.work_order;
    delete params.employee;
    delete params.process;
    delete params.report;
    delete params.work_status;
    delete params.handling;
    delete params.comparison1;
    delete params.comparison2;
    delete params.from_time;
    delete params.to_time;
    return fetch(filtersUrl + "?" + qs(params), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("Filter load failed");
        return r.json();
      })
      .then(function (data) {
        fillShiftSelect(data.shift_options);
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
          document.getElementById("pr-part"),
          data.processes,
          "Select Part",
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

  function destroyChart() {
    if (chartInstance) {
      chartInstance.destroy();
      chartInstance = null;
    }
    document.getElementById("pr-chart").innerHTML = "";
  }

  function syncColumnPicker(headers) {
    if (!columnsSel) return;
    var prev = {};
    Array.prototype.forEach.call(columnsSel.options, function (opt) {
      prev[opt.value] = opt.selected;
    });
    columnsSel.innerHTML = "";
    (headers || []).forEach(function (h, idx) {
      if (idx === 0) return;
      var opt = document.createElement("option");
      opt.value = String(idx);
      opt.textContent = h;
      opt.selected = prev[String(idx)] !== false;
      columnsSel.appendChild(opt);
    });
  }

  function visibleColumnIndexes(headers) {
    if (currentReport !== "insights" || !columnsSel) {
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
    if (currentReport === "insights") {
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
        searching: false,
        autoWidth: false,
        scrollX: false,
        order: [],
        columnDefs: [{ className: "text-center", targets: "_all" }],
        language: {
          emptyTable: "No data found.",
          info: "_START_ - _END_ of _TOTAL_",
          lengthMenu: "_MENU_ / page",
        },
        drawCallback: function () {
          var api = this.api();
          if (api && api.columns) api.columns.adjust();
        },
      });
    }
  }

  function getChartPageSize() {
    var n = Number(chartPageSizeSel.value) || 25;
    if (currentReport === "production_part_spm") {
      return Number(chartPageSizeSel.value) || 50;
    }
    return n;
  }

  function sliceChartPage(chart) {
    var cats = chart.categories || [];
    var vals = chart.values || [];
    var planned = chart.planned_values || null;
    var pageSize = getChartPageSize();
    var total = cats.length;
    var totalPages = Math.max(1, Math.ceil(total / pageSize));
    if (chartPage > totalPages) chartPage = totalPages;
    if (chartPage < 1) chartPage = 1;
    var start = (chartPage - 1) * pageSize;
    var end = Math.min(start + pageSize, total);
    var slice = {
      categories: cats.slice(start, end),
      values: vals.slice(start, end),
      planned: planned ? planned.slice(start, end) : null,
      total: total,
      start: total ? start + 1 : 0,
      end: end,
      page: chartPage,
      totalPages: totalPages,
    };
    return slice;
  }

  function updateChartPagination(slice) {
    chartPageInfo.textContent =
      slice.total === 0
        ? "0 - 0 of 0"
        : slice.start + " - " + slice.end + " of " + slice.total;
    chartPageNum.textContent = String(slice.page);
    chartPrevBtn.disabled = slice.page <= 1;
    chartNextBtn.disabled = slice.page >= slice.totalPages;
  }

  function drawChart(chart) {
    destroyChart();
    if (!chart || chart.message) {
      chartEmptyEl.classList.remove("d-none");
      chartEmptyEl.textContent = chart.message || "No data found.";
      updateChartPagination({
        total: 0,
        start: 0,
        end: 0,
        page: 1,
        totalPages: 1,
      });
      return;
    }

    var slice = sliceChartPage(chart);
    if (!slice.categories.length) {
      chartEmptyEl.classList.remove("d-none");
      chartEmptyEl.textContent = "No data found.";
      updateChartPagination(slice);
      return;
    }
    chartEmptyEl.classList.add("d-none");

    var series = [
      {
        name: "Production",
        data: slice.values,
        color: "#5b9bd5",
      },
    ];
    if (slice.planned && slice.planned.length) {
      series = [
        { name: "Planned", data: slice.planned, color: "#ed7d31" },
        { name: "Production", data: slice.values, color: "#5b9bd5" },
      ];
    }

    chartInstance = Highcharts.chart(
      "pr-chart",
      Highcharts.merge(HC_BASE, {
        chart: { type: "column", height: 420 },
        xAxis: {
          categories: slice.categories,
          title: { text: chart.x_title || "" },
          labels: { rotation: -25, style: { fontSize: "10px" } },
        },
        yAxis: {
          min: 0,
          title: { text: chart.y_title || "Qty Done" },
        },
        legend: { enabled: series.length > 1 },
        plotOptions: {
          column: {
            borderRadius: 2,
            dataLabels: {
              enabled: true,
              style: {
                fontSize: "10px",
                fontWeight: "600",
                textOutline: "none",
              },
            },
          },
        },
        series: series,
        tooltip: { shared: true },
      }),
    );
    updateChartPagination(slice);
  }

  function renderChartPanel(title, chart) {
    chartData = chart || {};
    chartTitleEl.textContent = title || "Report";
    chartSubEl.textContent =
      "Total Count(" + Number(chart.total || 0).toLocaleString() + ")";
    chartTotalsEl.innerHTML = "";

    if (
      chart.planned_total !== undefined &&
      currentReport === "production_single_day"
    ) {
      chartTotalsEl.innerHTML =
        '<span class="pr-tot"><span class="pr-dot pr-dot--planned"></span>Total Planned quantity <b>' +
        Number(chart.planned_total || 0).toLocaleString() +
        "</b></span>" +
        '<span class="pr-tot"><span class="pr-dot pr-dot--prod"></span>Total Production quantity <b>' +
        Number(chart.total || 0).toLocaleString() +
        "</b></span>";
      chartSubEl.textContent = "";
    }

    if (currentReport === "production_part_spm") {
      chartPageSizeSel.value = "50";
    } else {
      chartPageSizeSel.value = "25";
    }

    chartPage = 1;
    drawChart(chart);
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
        if (data.view === "chart" && data.chart) {
          renderChartPanel(data.title, data.chart);
          setStatus("Loaded");
          return;
        }
        titleEl.textContent = data.title || "Report";
        renderTable(data.headers, data.rows);
        setStatus("Loaded");
      })
      .catch(function (err) {
        if (isChartReport()) {
          renderChartPanel("Report", { categories: [], values: [], total: 0 });
        } else {
          renderTable([], []);
        }
        setStatus("Error", false);
        showError(err.message || "Failed to load");
      });
  }

  function setReport(kind, main, report) {
    currentMain = main || "production";
    currentReport = report;
    document.querySelectorAll(".pr-tab").forEach(function (btn) {
      btn.classList.toggle(
        "active",
        btn.getAttribute("data-report") === currentReport,
      );
    });
    applyFilterVisibility();
  }

  document.querySelectorAll(".pr-tab").forEach(function (btn) {
    btn.addEventListener("click", function () {
      setReport(
        btn.getAttribute("data-kind"),
        btn.getAttribute("data-main"),
        btn.getAttribute("data-report"),
      );
      loadFilters().then(loadReport);
    });
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    chartPage = 1;
    loadFilters().then(loadReport);
  });

  form.querySelectorAll("input, select").forEach(function (el) {
    el.addEventListener("change", function () {
      chartPage = 1;
      loadFilters().then(loadReport);
    });
  });

  document.getElementById("pr-reset").addEventListener("click", function () {
    document.getElementById("pr-from").value = defaultFrom;
    document.getElementById("pr-to").value = defaultTo;
    document.getElementById("pr-date").value = defaultTo;
    document.getElementById("pr-shift").value = "ALL";
    document.getElementById("pr-machine").value = "";
    document.getElementById("pr-wo").value = "";
    document.getElementById("pr-part").value = "";
    document.getElementById("pr-emp").value = "";
    document.getElementById("pr-from-time").value = "00:00";
    document.getElementById("pr-to-time").value = "23:59";
    document.getElementById("pr-work-status").value = "";
    document.getElementById("pr-handling").value = "with";
    document.getElementById("pr-cmp1").value = "Operator";
    document.getElementById("pr-cmp2").value = "Loss";
    setReport("table", "production", "production");
    loadFilters().then(loadReport);
  });

  function downloadExcel() {
    window.location.href = exportUrl + "?" + qs(filterParams());
  }

  var tableDl = document.getElementById("pr-table-download");
  var chartDl = document.getElementById("pr-chart-download");
  if (tableDl) tableDl.addEventListener("click", downloadExcel);
  if (chartDl) chartDl.addEventListener("click", downloadExcel);

  chartPrevBtn.addEventListener("click", function () {
    chartPage -= 1;
    drawChart(chartData);
  });

  chartNextBtn.addEventListener("click", function () {
    chartPage += 1;
    drawChart(chartData);
  });

  chartPageSizeSel.addEventListener("change", function () {
    chartPage = 1;
    drawChart(chartData);
  });

  setReport("table", "production", "production");
  loadFilters().then(loadReport);
})();
