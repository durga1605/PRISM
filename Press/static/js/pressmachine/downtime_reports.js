/**
 * DownTime Reports — 4 tabs from PMS_unplanneddowntime
 */
(function () {
  "use strict";

  var meta = document.getElementById("dt-meta");
  if (!meta) return;

  var API = meta.dataset.apiUrl;
  var filtersUrl = meta.dataset.filtersUrl;
  var exportUrl = meta.dataset.exportUrl;
  var defaultFrom = meta.dataset.defaultFrom;
  var defaultTo = meta.dataset.defaultTo;

  var currentReport = "downtime_statics";
  var charts = {};
  var chartPages = { reason: 1, employee: 1, day: 1 };
  var chartStore = { reason: null, employee: null, day: null };
  var dataTable = null;

  var FILTER_MAP = {
    downtime_statics: [
      "range",
      "shift_group",
      "shift",
      "reason",
      "machine",
      "employee",
    ],
    downtime_report: [
      "range",
      "shift_group",
      "shift",
      "machine",
      "reason",
      "employee",
      "work_order",
    ],
    downtime_single_day: [
      "single_date",
      "shift_group",
      "shift",
      "machine",
      "reason",
      "employee",
    ],
    downtime_hour_basic: [
      "range",
      "shift_group",
      "shift",
      "machine",
      "work_order",
      "reason",
      "hour_time",
      "employee",
    ],
  };

  var HC = {
    chart: { backgroundColor: "transparent" },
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

  function qs(params) {
    var parts = [];
    Object.keys(params).forEach(function (k) {
      if (params[k] !== undefined && params[k] !== null && params[k] !== "") {
        parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(params[k]));
      }
    });
    return parts.join("&");
  }

  function filterParams() {
    var from = document.getElementById("dt-from").value;
    var to = document.getElementById("dt-to").value;
    if (
      currentReport === "downtime_single_day" ||
      currentReport === "downtime_statics"
    ) {
      /* statics uses range; single day uses one date */
    }
    if (currentReport === "downtime_single_day") {
      to = from;
    }
    return {
      report: currentReport,
      from_date: from,
      to_date: to,
      shift: document.getElementById("dt-shift").value,
      machine: document.getElementById("dt-machine").value,
      reason: document.getElementById("dt-reason").value,
      employee: document.getElementById("dt-employee").value,
      work_order: document.getElementById("dt-wo").value,
      from_time: document.getElementById("dt-from-time").value,
      to_time: document.getElementById("dt-to-time").value,
    };
  }

  function setStatus(text, ok) {
    var el = document.getElementById("dt-status");
    el.textContent = text;
    el.className = "dt-status" + (ok === false ? " dt-status--err" : "");
  }

  function showError(msg) {
    var el = document.getElementById("dt-error");
    if (!msg) {
      el.classList.add("d-none");
      el.textContent = "";
      return;
    }
    el.textContent = msg;
    el.classList.remove("d-none");
  }

  function fillSelect(id, values, placeholder) {
    var sel = document.getElementById(id);
    var prev = sel.value;
    sel.innerHTML = "";
    var opt0 = document.createElement("option");
    opt0.value = "";
    opt0.textContent = placeholder || "All";
    sel.appendChild(opt0);
    (values || []).forEach(function (v) {
      var opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      if (v === prev) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function applyFilterVisibility() {
    var show = FILTER_MAP[currentReport] || FILTER_MAP.downtime_statics;
    document.querySelectorAll(".dt-f").forEach(function (el) {
      var keys = (el.getAttribute("data-show") || "").split(/\s+/);
      var on = keys.some(function (k) {
        return show.indexOf(k) !== -1;
      });
      el.classList.toggle("d-none", !on);
    });

    document
      .getElementById("dt-statics-panel")
      .classList.toggle("d-none", currentReport !== "downtime_statics");
    document
      .getElementById("dt-chart-panel")
      .classList.toggle("d-none", currentReport !== "downtime_single_day");
    document
      .getElementById("dt-table-card")
      .classList.toggle(
        "d-none",
        currentReport !== "downtime_report" &&
          currentReport !== "downtime_hour_basic",
      );
  }

  function fillShiftSelect(shiftOptions) {
    var shiftSel = document.getElementById("dt-shift");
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
    delete params.reason;
    delete params.employee;
    delete params.work_order;
    return fetch(filtersUrl + "?" + qs(params), { credentials: "same-origin" })
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        fillShiftSelect(data.shift_options);
        fillSelect("dt-machine", data.machines, "Select machine");
        fillSelect("dt-reason", data.reasons, "Select Reason");
        fillSelect("dt-employee", data.employees, "Select employee");
        fillSelect("dt-wo", data.work_orders, "Select work order");
      })
      .catch(function () {});
  }

  function minsLabel(m) {
    var n = Math.max(0, Math.round(Number(m) || 0));
    var h = Math.floor(n / 60);
    var mm = n % 60;
    return h + "h " + mm + "m";
  }

  function destroyChart(key) {
    if (charts[key]) {
      charts[key].destroy();
      charts[key] = null;
    }
  }

  function paginate(categories, values, labels, chartKey, pageSize) {
    pageSize = pageSize || 10;
    var page = chartPages[chartKey] || 1;
    var total = categories.length;
    var totalPages = Math.max(1, Math.ceil(total / pageSize));
    if (page > totalPages) page = totalPages;
    chartPages[chartKey] = page;
    var start = (page - 1) * pageSize;
    var end = Math.min(start + pageSize, total);
    return {
      categories: categories.slice(start, end),
      values: values.slice(start, end),
      labels: (labels || []).slice(start, end),
      info:
        total === 0 ? "0 - 0 of 0" : start + 1 + " - " + end + " of " + total,
      page: page,
      totalPages: totalPages,
    };
  }

  function updatePager(chartKey, slice) {
    var infoId =
      chartKey === "reason"
        ? "dt-reason-page-info"
        : chartKey === "employee"
          ? "dt-emp-page-info"
          : "dt-day-page-info";
    document.getElementById(infoId).textContent = slice.info;
    document
      .querySelectorAll('.dt-page-num[data-chart="' + chartKey + '"]')
      .forEach(function (el) {
        el.textContent = String(slice.page);
      });
    document
      .querySelectorAll('.dt-page-prev[data-chart="' + chartKey + '"]')
      .forEach(function (btn) {
        btn.disabled = slice.page <= 1;
      });
    document
      .querySelectorAll('.dt-page-next[data-chart="' + chartKey + '"]')
      .forEach(function (btn) {
        btn.disabled = slice.page >= slice.totalPages;
      });
  }

  function renderReasonBar(data, totalLabel) {
    document.getElementById("dt-statics-total").textContent = totalLabel || "—";
    chartStore.reason = data;
    var pageSize =
      Number(
        document.querySelector('.dt-page-size[data-chart="reason"]').value,
      ) || 10;
    var slice = paginate(
      data.categories || [],
      data.values || [],
      data.labels || [],
      "reason",
      pageSize,
    );
    destroyChart("reason");
    if (!slice.categories.length) {
      document.getElementById("chart-dt-reason").innerHTML =
        '<div class="dt-empty-chart">No downtime data</div>';
      updatePager("reason", slice);
      return;
    }
    charts.reason = Highcharts.chart(
      "chart-dt-reason",
      Highcharts.merge(HC, {
        chart: { type: "column", height: 360 },
        xAxis: {
          categories: slice.categories,
          title: { text: data.x_title || "Work Orders" },
          labels: { rotation: -20, style: { fontSize: "10px" } },
        },
        yAxis: {
          min: 0,
          title: { text: data.y_title || "Duration (hrs:min)" },
          labels: {
            formatter: function () {
              return minsLabel(this.value);
            },
          },
        },
        legend: { enabled: false },
        plotOptions: {
          column: {
            color: "#7dd3fc",
            dataLabels: {
              enabled: true,
              formatter: function () {
                return slice.labels[this.point.index] || minsLabel(this.y);
              },
              style: { fontSize: "10px", textOutline: "none" },
            },
          },
        },
        series: [{ name: "Duration", data: slice.values }],
        tooltip: {
          pointFormatter: function () {
            return "<b>" + minsLabel(this.y) + "</b>";
          },
        },
      }),
    );
    updatePager("reason", slice);
  }

  function renderEmployeeStacked(data, totalLabel) {
    document.getElementById("dt-emp-total").textContent = totalLabel || "—";
    chartStore.employee = data;
    var pageSize =
      Number(
        document.querySelector('.dt-page-size[data-chart="employee"]').value,
      ) || 10;
    var cats = data.categories || [];
    var series = data.series || [];
    var slice = paginate(
      cats,
      cats.map(function () {
        return 0;
      }),
      [],
      "employee",
      pageSize,
    );
    var start = (slice.page - 1) * pageSize;
    var end = Math.min(start + pageSize, cats.length);
    var pageCats = cats.slice(start, end);

    destroyChart("employee");
    if (!pageCats.length || !series.length) {
      document.getElementById("chart-dt-employee").innerHTML =
        '<div class="dt-empty-chart">No employee downtime data</div>';
      updatePager("employee", {
        info: "0 - 0 of 0",
        page: 1,
        totalPages: 1,
      });
      return;
    }

    var pageSeries = series.map(function (s) {
      return {
        name: s.name,
        color: s.color,
        data: (s.data || []).slice(start, end),
        dataLabels: {
          enabled: true,
          style: { fontSize: "8px", color: "#fff", textOutline: "none" },
          formatter: function () {
            if (!this.y) return "";
            var lbls = s.labels || [];
            return lbls[start + this.point.index] || minsLabel(this.y);
          },
        },
      };
    });

    charts.employee = Highcharts.chart(
      "chart-dt-employee",
      Highcharts.merge(HC, {
        chart: { type: "column", height: 420 },
        xAxis: {
          categories: pageCats,
          title: { text: data.x_title || "Employee" },
          labels: { rotation: -15, style: { fontSize: "9px" } },
        },
        yAxis: {
          min: 0,
          title: { text: data.y_title || "Duration (hrs:min)" },
          labels: {
            formatter: function () {
              return minsLabel(this.value);
            },
          },
        },
        legend: { align: "center", verticalAlign: "bottom" },
        plotOptions: { column: { stacking: "normal", borderWidth: 0 } },
        series: pageSeries,
        tooltip: {
          shared: true,
          formatter: function () {
            var s = "<b>" + this.x + "</b>";
            (this.points || []).forEach(function (p) {
              if (p.y) s += "<br/>" + p.series.name + ": " + minsLabel(p.y);
            });
            return s;
          },
        },
      }),
    );
    updatePager("employee", {
      info:
        cats.length === 0
          ? "0 - 0 of 0"
          : start + 1 + " - " + end + " of " + cats.length,
      page: slice.page,
      totalPages: Math.max(1, Math.ceil(cats.length / pageSize)),
    });
  }

  function renderSingleDayChart(data, totalLabel) {
    document.getElementById("dt-day-total").textContent = totalLabel || "—";
    chartStore.day = data;
    var pageSize =
      Number(document.querySelector('.dt-page-size[data-chart="day"]').value) ||
      10;
    var slice = paginate(
      data.categories || [],
      data.values || [],
      data.labels || [],
      "day",
      pageSize,
    );
    destroyChart("day");
    if (!slice.categories.length) {
      document.getElementById("chart-dt-single-day").innerHTML =
        '<div class="dt-empty-chart">No downtime data</div>';
      updatePager("day", slice);
      return;
    }
    charts.day = Highcharts.chart(
      "chart-dt-single-day",
      Highcharts.merge(HC, {
        chart: { type: "column", height: 400 },
        xAxis: {
          categories: slice.categories,
          title: { text: data.x_title || "Machines" },
          labels: { rotation: -25, style: { fontSize: "10px" } },
        },
        yAxis: {
          min: 0,
          title: { text: data.y_title || "Duration (Minutes)" },
          labels: {
            formatter: function () {
              return minsLabel(this.value);
            },
          },
        },
        legend: { enabled: false },
        plotOptions: {
          column: {
            color: "#38bdf8",
            dataLabels: {
              enabled: true,
              formatter: function () {
                return slice.labels[this.point.index] || minsLabel(this.y);
              },
              style: { fontSize: "10px", textOutline: "none" },
            },
          },
        },
        series: [{ name: "Duration", data: slice.values }],
        tooltip: {
          pointFormatter: function () {
            return "<b>" + minsLabel(this.y) + "</b>";
          },
        },
      }),
    );
    updatePager("day", slice);
  }

  function destroyTable() {
    if (window.jQuery && jQuery.fn.DataTable) {
      var $t = jQuery("#dt-table");
      if (jQuery.fn.DataTable.isDataTable($t)) {
        $t.DataTable().clear().destroy();
      }
    }
    dataTable = null;
    document.getElementById("dt-table").innerHTML =
      "<thead></thead><tbody></tbody>";
  }

  function renderTable(title, headers, rows) {
    destroyTable();
    document.getElementById("dt-table-title").textContent = title || "Report";
    var empty = document.getElementById("dt-empty");
    var thead = document.querySelector("#dt-table thead");
    var tbody = document.querySelector("#dt-table tbody");
    var hr = document.createElement("tr");
    (headers || []).forEach(function (h) {
      var th = document.createElement("th");
      th.textContent = h;
      hr.appendChild(th);
    });
    thead.appendChild(hr);

    if (!rows || !rows.length) {
      empty.classList.remove("d-none");
      document.getElementById("dt-count").textContent = "0 rows";
      return;
    }
    empty.classList.add("d-none");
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
    document.getElementById("dt-count").textContent = rows.length + " rows";

    if (window.jQuery && jQuery.fn.DataTable) {
      dataTable = jQuery("#dt-table").DataTable({
        pageLength: 10,
        lengthMenu: [10, 25, 50],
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

  function applyData(data) {
    if (data.view === "statics") {
      renderReasonBar(data.reason_chart || {}, data.total_label);
      renderEmployeeStacked(data.employee_chart || {}, data.total_label);
      return;
    }
    if (data.view === "chart") {
      renderSingleDayChart(data.chart || {}, data.total_label);
      return;
    }
    renderTable(data.title, data.headers, data.rows);
  }

  function loadReport() {
    setStatus("Loading…");
    showError("");
    applyFilterVisibility();
    return fetch(API + "?" + qs(filterParams()), { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("Load failed");
        return r.json();
      })
      .then(function (data) {
        if (!data.ok) throw new Error(data.error || "No data");
        applyData(data);
        setStatus("Loaded");
      })
      .catch(function (err) {
        setStatus("Error", false);
        showError(err.message || "Failed to load");
      });
  }

  document.querySelectorAll("#dtTabs .dt-tab").forEach(function (btn) {
    btn.addEventListener("click", function () {
      currentReport = btn.getAttribute("data-report");
      document.querySelectorAll("#dtTabs .dt-tab").forEach(function (b) {
        b.classList.remove("active");
      });
      btn.classList.add("active");
      chartPages = { reason: 1, employee: 1, day: 1 };
      applyFilterVisibility();
      loadFilters().then(loadReport);
    });
  });

  document
    .getElementById("dt-filters")
    .addEventListener("submit", function (e) {
      e.preventDefault();
      chartPages = { reason: 1, employee: 1, day: 1 };
      loadFilters().then(loadReport);
    });

  document.getElementById("dt-reset").addEventListener("click", function () {
    document.getElementById("dt-from").value = defaultFrom;
    document.getElementById("dt-to").value = defaultTo;
    document.getElementById("dt-shift").value = "ALL";
    document.getElementById("dt-machine").value = "";
    document.getElementById("dt-reason").value = "";
    document.getElementById("dt-employee").value = "";
    document.getElementById("dt-wo").value = "";
    document.getElementById("dt-from-time").value = "00:00";
    document.getElementById("dt-to-time").value = "23:59";
    currentReport = "downtime_statics";
    document.querySelectorAll("#dtTabs .dt-tab").forEach(function (b) {
      b.classList.toggle(
        "active",
        b.getAttribute("data-report") === "downtime_statics",
      );
    });
    loadFilters().then(loadReport);
  });

  document.querySelectorAll(".dt-excel").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var source = btn.getAttribute("data-source") || "";
      var params = filterParams();
      if (source) params.source = source;
      window.location.href = exportUrl + "?" + qs(params);
    });
  });

  document.querySelectorAll(".dt-page-prev").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var key = btn.getAttribute("data-chart");
      chartPages[key] = Math.max(1, (chartPages[key] || 1) - 1);
      if (key === "reason" && chartStore.reason) {
        renderReasonBar(
          chartStore.reason,
          document.getElementById("dt-statics-total").textContent,
        );
      } else if (key === "employee" && chartStore.employee) {
        renderEmployeeStacked(
          chartStore.employee,
          document.getElementById("dt-emp-total").textContent,
        );
      } else if (key === "day" && chartStore.day) {
        renderSingleDayChart(
          chartStore.day,
          document.getElementById("dt-day-total").textContent,
        );
      }
    });
  });

  document.querySelectorAll(".dt-page-next").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var key = btn.getAttribute("data-chart");
      chartPages[key] = (chartPages[key] || 1) + 1;
      if (key === "reason" && chartStore.reason) {
        renderReasonBar(
          chartStore.reason,
          document.getElementById("dt-statics-total").textContent,
        );
      } else if (key === "employee" && chartStore.employee) {
        renderEmployeeStacked(
          chartStore.employee,
          document.getElementById("dt-emp-total").textContent,
        );
      } else if (key === "day" && chartStore.day) {
        renderSingleDayChart(
          chartStore.day,
          document.getElementById("dt-day-total").textContent,
        );
      }
    });
  });

  document.querySelectorAll(".dt-page-size").forEach(function (sel) {
    sel.addEventListener("change", function () {
      var key = sel.getAttribute("data-chart");
      chartPages[key] = 1;
      if (key === "reason" && chartStore.reason) {
        renderReasonBar(
          chartStore.reason,
          document.getElementById("dt-statics-total").textContent,
        );
      } else if (key === "employee" && chartStore.employee) {
        renderEmployeeStacked(
          chartStore.employee,
          document.getElementById("dt-emp-total").textContent,
        );
      } else if (key === "day" && chartStore.day) {
        renderSingleDayChart(
          chartStore.day,
          document.getElementById("dt-day-total").textContent,
        );
      }
    });
  });

  [
    "dt-from",
    "dt-to",
    "dt-shift",
    "dt-machine",
    "dt-reason",
    "dt-employee",
    "dt-wo",
    "dt-from-time",
    "dt-to-time",
  ].forEach(function (id) {
    var el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", function () {
        loadFilters().then(loadReport);
      });
    }
  });

  applyFilterVisibility();
  loadFilters().then(loadReport);
})();
