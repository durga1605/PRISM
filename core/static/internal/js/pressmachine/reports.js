/**
 * Press Production Reports — row 1 = DataTable reports, row 2 = Highcharts.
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
  var chartObj = null;
  var form = document.getElementById("pr-filters");
  var statusEl = document.getElementById("pr-status");
  var errorEl = document.getElementById("pr-error");
  var emptyEl = document.getElementById("pr-empty");
  var chartEmptyEl = document.getElementById("pr-chart-empty");
  var titleEl = document.getElementById("pr-table-title");
  var chartTitleEl = document.getElementById("pr-chart-title");
  var countEl = document.getElementById("pr-count");
  var totalsEl = document.getElementById("pr-chart-totals");
  var subTabs = document.getElementById("prSubTabs");
  var chartCard = document.getElementById("pr-chart-card");
  var tableCard = document.getElementById("pr-table-card");

  var CHART_REPORTS = {
    production_single_day: true,
    production_part_stroke: true,
    production_part_date: true,
    production_machine_part: true,
    production_part_spm: true,
    production_hour_stroke: true,
  };

  function isChartMode() {
    return currentMain === "production" && CHART_REPORTS[currentReport];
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
    table.innerHTML = "<thead></thead><tbody></tbody>";
  }

  function destroyChart() {
    if (chartObj) {
      chartObj.destroy();
      chartObj = null;
    }
  }

  function setViewMode() {
    var chart = isChartMode();
    chartCard.classList.toggle("d-none", !chart);
    tableCard.classList.toggle("d-none", chart);
    if (chart) {
      destroyTable();
    } else {
      destroyChart();
      totalsEl.innerHTML = "";
    }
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

  function aggregateMap(rows, keyIdx, valueIdx) {
    var map = {};
    (rows || []).forEach(function (row) {
      var key = String(row[keyIdx] || "-");
      map[key] = (map[key] || 0) + toNum(row[valueIdx]);
    });
    return map;
  }

  function sortedPairs(map, limit) {
    return Object.keys(map)
      .map(function (k) {
        return { name: k, y: map[k] };
      })
      .sort(function (a, b) {
        return b.y - a.y;
      })
      .slice(0, limit || 25);
  }

  function buildChartSeries(report, rows) {
    var categories = [];
    var series = [];
    var totals = { planned: 0, production: 0, strokes: 0 };

    if (report === "production_single_day") {
      var plannedMap = {};
      var prodMap = {};
      rows.forEach(function (row) {
        var m = String(row[2] || "-");
        plannedMap[m] = (plannedMap[m] || 0) + toNum(row[5]);
        prodMap[m] = (prodMap[m] || 0) + toNum(row[6]);
        totals.planned += toNum(row[5]);
        totals.production += toNum(row[6]);
      });
      var machines = Object.keys(prodMap).sort(function (a, b) {
        return prodMap[b] - prodMap[a];
      });
      categories = machines;
      series = [
        {
          name: "Production Quantity",
          data: machines.map(function (m) {
            return prodMap[m];
          }),
          color: "#5B9BD5",
        },
        {
          name: "Planned Quantity",
          data: machines.map(function (m) {
            return plannedMap[m] || 0;
          }),
          color: "#ED7D31",
        },
      ];
      return {
        categories: categories,
        series: series,
        totals: totals,
        xTitle: "Machines",
        yTitle: "Quantity",
      };
    }

    if (report === "production_part_stroke") {
      var strokeMap = aggregateMap(rows, 1, 3);
      var pairs = sortedPairs(strokeMap, 20);
      pairs.forEach(function (p) {
        totals.strokes += p.y;
      });
      return {
        categories: pairs.map(function (p) {
          return p.name;
        }),
        series: [
          {
            name: "Stroke Count",
            data: pairs.map(function (p) {
              return p.y;
            }),
            color: "#5B9BD5",
          },
        ],
        totals: totals,
        xTitle: "Work / Part",
        yTitle: "Strokes",
      };
    }

    if (report === "production_part_date") {
      var dateMap = aggregateMap(rows, 1, 4);
      var datePairs = sortedPairs(dateMap, 31).reverse();
      datePairs.forEach(function (p) {
        totals.production += p.y;
      });
      return {
        categories: datePairs.map(function (p) {
          return p.name;
        }),
        series: [
          {
            name: "Production Quantity",
            data: datePairs.map(function (p) {
              return p.y;
            }),
            color: "#5B9BD5",
          },
        ],
        totals: totals,
        xTitle: "Date",
        yTitle: "Quantity",
      };
    }

    if (report === "production_machine_part") {
      var mpMap = {};
      rows.forEach(function (row) {
        var key = String(row[1] || "-") + " / " + String(row[2] || "-");
        mpMap[key] = (mpMap[key] || 0) + toNum(row[4]);
        totals.production += toNum(row[4]);
        totals.planned += toNum(row[3]);
      });
      var mpPairs = sortedPairs(mpMap, 20);
      return {
        categories: mpPairs.map(function (p) {
          return p.name;
        }),
        series: [
          {
            name: "Production Quantity",
            data: mpPairs.map(function (p) {
              return p.y;
            }),
            color: "#5B9BD5",
          },
        ],
        totals: totals,
        xTitle: "Machine / Part",
        yTitle: "Quantity",
      };
    }

    if (report === "production_part_spm") {
      var spmMap = {};
      rows.forEach(function (row) {
        var key = String(row[1] || "-");
        var spm = toNum(row[5]);
        if (!spmMap[key] || spm > spmMap[key]) spmMap[key] = spm;
      });
      var spmPairs = sortedPairs(spmMap, 20);
      return {
        categories: spmPairs.map(function (p) {
          return p.name;
        }),
        series: [
          {
            name: "SPM",
            data: spmPairs.map(function (p) {
              return p.y;
            }),
            color: "#70AD47",
          },
        ],
        totals: totals,
        xTitle: "Work / Part",
        yTitle: "SPM",
      };
    }

    if (report === "production_hour_stroke") {
      var hourMap = aggregateMap(rows, 2, 4);
      var hours = Object.keys(hourMap).sort();
      hours.forEach(function (h) {
        totals.strokes += hourMap[h];
      });
      return {
        categories: hours,
        series: [
          {
            name: "Stroke Count",
            data: hours.map(function (h) {
              return hourMap[h];
            }),
            color: "#5B9BD5",
          },
        ],
        totals: totals,
        xTitle: "Hour",
        yTitle: "Strokes",
      };
    }

    return {
      categories: [],
      series: [],
      totals: totals,
      xTitle: "",
      yTitle: "",
    };
  }

  function renderChartTotals(totals) {
    var parts = [];
    if (totals.planned) {
      parts.push(
        '<span class="pr-tot"><i class="pr-dot pr-dot--planned"></i>Total Planned quantity <b>' +
          Math.round(totals.planned) +
          "</b></span>",
      );
    }
    if (totals.production) {
      parts.push(
        '<span class="pr-tot"><i class="pr-dot pr-dot--prod"></i>Total Production quantity <b>' +
          Math.round(totals.production) +
          "</b></span>",
      );
    }
    if (totals.strokes) {
      parts.push(
        '<span class="pr-tot"><i class="pr-dot pr-dot--stroke"></i>Total Strokes <b>' +
          Math.round(totals.strokes) +
          "</b></span>",
      );
    }
    totalsEl.innerHTML = parts.join("");
  }

  function renderChart(report, title, rows) {
    destroyChart();
    if (!window.Highcharts) {
      showError("Chart library failed to load.");
      return;
    }
    if (!rows || !rows.length) {
      chartEmptyEl.classList.remove("d-none");
      document.getElementById("pr-chart").innerHTML = "";
      totalsEl.innerHTML = "";
      return;
    }
    chartEmptyEl.classList.add("d-none");
    var built = buildChartSeries(report, rows);
    renderChartTotals(built.totals);
    chartTitleEl.textContent = title || "Chart";

    chartObj = Highcharts.chart("pr-chart", {
      chart: { type: "column", height: 420 },
      title: { text: null },
      xAxis: {
        categories: built.categories,
        title: { text: built.xTitle },
        labels: { rotation: built.categories.length > 8 ? -35 : 0 },
      },
      yAxis: {
        min: 0,
        title: { text: built.yTitle || "Value" },
      },
      legend: { enabled: built.series.length > 1 },
      tooltip: { shared: true },
      plotOptions: {
        column: {
          borderWidth: 0,
          dataLabels: {
            enabled: true,
            style: { fontSize: "10px", fontWeight: "600", textOutline: "none" },
          },
        },
      },
      series: built.series,
      credits: { enabled: false },
    });
  }

  function loadReport() {
    setStatus("Loading…");
    showError("");
    setViewMode();
    var params = filterParams();
    return fetch(apiUrl + "?" + qs(params), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("Report load failed");
        return r.json();
      })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || "No data");
        if (isChartMode()) {
          var chartTitle = (data.title || "Chart").replace(/Report$/i, "Chart");
          chartTitleEl.textContent = chartTitle;
          renderChart(currentReport, chartTitle, data.rows);
        } else {
          titleEl.textContent = data.title || "Report";
          renderTable(data.headers, data.rows);
        }
        setStatus("Loaded");
      })
      .catch(function (err) {
        if (isChartMode()) {
          renderChart(currentReport, "Chart", []);
        } else {
          renderTable([], []);
        }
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
    setViewMode();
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
