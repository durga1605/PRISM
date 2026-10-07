/* Isolated external file - CSP safe: no inline handlers, no eval, no new Function */

(function () {
  "use strict";

  var API_DASHBOARD_URL = "/fanuc/api/dashboard/";
  var API_CELLS_URL = "/fanuc/api/machines/";

  var cellSelect = document.getElementById("fanuc-cell-select");
  var machineSelect = document.getElementById("fanuc-machine-select");
  var timeBalanceMachineSelect = document.getElementById(
    "fanuc-time-balance-machine",
  );
  var timeBalanceFilterButton = document.getElementById(
    "fanuc-time-balance-filter",
  );
  var shiftSelect = document.getElementById("fanuc-shift-select");
  var dateInput = document.getElementById("fanuc-date");
  var filterBtn = document.getElementById("fanuc-filter-btn");
  var summaryContainer = document.getElementById("fanuc-summary");
  var loadingEl = document.getElementById("fanuc-loading");
  var errorEl = document.getElementById("fanuc-error");
  var csrfInput = document.querySelector(
    "#fanuc-csrf-form input[name='csrfmiddlewaretoken']",
  );

  var initialMachineInput = document.getElementById("fanuc-initial-machine");
  var initialCellInput = document.getElementById("fanuc-initial-cell");
  var selectedMachine = initialMachineInput
    ? initialMachineInput.value.trim()
    : "";
  var selectedCell = initialCellInput ? initialCellInput.value.trim() : "";
  var machineLoadRequest = 0;
  var timeBalanceRequest = 0;
  var dashboardLoadRequest = 0;

  var chartInstances = {};

  function setLoading(show) {
    if (!loadingEl) return;
    loadingEl.classList.toggle("d-none", !show);
    if (filterBtn) filterBtn.disabled = show;
  }

  function showError(message) {
    if (!errorEl) return;
    errorEl.textContent = message;
    errorEl.classList.remove("d-none");
  }

  function hideError() {
    if (!errorEl) return;
    errorEl.classList.add("d-none");
  }

  function setChartsLoading() {
    var charts = document.querySelectorAll(".fanuc-chart");
    for (var i = 0; i < charts.length; i++) {
      charts[i].classList.add("is-loading");
      charts[i].classList.remove("is-empty", "is-error");
    }
  }

  function initializeEmptyCharts() {
    var emptySummary = {
      runtime_seconds: 0,
      downtime_seconds: 0,
      idle_seconds: 0,
    };
    renderTimeBalanceChart(emptySummary);
    renderMachineProductionChart([]);
    renderHourlyChart([]);
    renderMachineStackChart([]);
    renderShiftSummaryChart([]);
    renderShiftProductionChart([]);
    renderReasonChart([]);

    var charts = document.querySelectorAll(".fanuc-chart");
    for (var i = 0; i < charts.length; i++) {
      charts[i].classList.remove("is-loading");
      charts[i].classList.add("is-empty");
    }
  }

  function setChartState(id, state) {
    var chart = document.getElementById(id);
    if (!chart) return;
    chart.classList.remove("is-loading", "is-empty", "is-error");
    if (state) chart.classList.add(state);
  }

  function renderChartsSequentially(steps, index, requestId) {
    if (requestId !== dashboardLoadRequest) return;
    if (index >= steps.length) {
      setLoading(false);
      return;
    }

    window.requestAnimationFrame(function () {
      var step = steps[index];
      try {
        if (requestId !== dashboardLoadRequest) return;
        if (!step.hasData) {
          step.renderEmpty();
          setChartState(step.id, "is-empty");
        } else {
          setChartState(step.id, "");
          step.render();
        }
      } catch (err) {
        console.error("FANUC chart render error:", step.id, err);
        setChartState(step.id, "is-error");
        showError("A dashboard chart could not be rendered.");
      }
      renderChartsSequentially(steps, index + 1, requestId);
    });
  }

  function postForm(url, fields) {
    var body = new URLSearchParams();
    for (var key in fields) {
      if (Object.prototype.hasOwnProperty.call(fields, key)) {
        body.append(key, fields[key]);
      }
    }

    return fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        "X-CSRFToken": csrfInput ? csrfInput.value : "",
      },
      body: body.toString(),
      credentials: "same-origin",
    });
  }

  function formatDuration(seconds) {
    var total = Math.max(0, Math.round(seconds || 0));
    if (total < 60) {
      return total + "s";
    }
    if (total < 3600) {
      return Math.floor(total / 60) + "m";
    }
    var hours = Math.floor(total / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    return hours + "h" + (minutes ? " " + minutes + "m" : "");
  }

  function statusLabel(status) {
    if (!status || status === "NO DATA") return "No Data";
    var map = {
      OPERATE: "Running",
      STOP: "Stopped",
      ALARM: "Alarm",
      DISCONNECT: "Disconnected",
      SUSPEND: "Suspended",
    };
    return map[status.toUpperCase()] || status;
  }

  function statusClass(status) {
    var key = (status || "unknown").toLowerCase();
    if (key === "operate") return "fanuc-status-operate";
    if (key === "disconnect") return "fanuc-status-disconnect";
    if (key === "stop") return "fanuc-status-stop";
    if (key === "alarm") return "fanuc-status-alarm";
    if (key === "suspend") return "fanuc-status-suspend";
    return "fanuc-status-unknown";
  }

  function destroyChart(id) {
    if (chartInstances[id]) {
      chartInstances[id].destroy();
      delete chartInstances[id];
    }
  }

  function timeAxisOptions() {
    return {
      min: 0,
      title: { text: null },
      labels: {
        formatter: function () {
          return formatDuration(this.value);
        },
      },
    };
  }

  function timeTooltipOptions() {
    return {
      formatter: function () {
        return (
          escapeHtml(this.series.name) +
          ": <b>" +
          formatDuration(this.y) +
          "</b>"
        );
      },
    };
  }

  function durationDataLabelsOptions(fontSize) {
    return {
      enabled: true,
      allowOverlap: true,
      formatter: function () {
        return this.y > 0 ? formatDuration(this.y) : null;
      },
      style: {
        color: "#344054",
        fontSize: fontSize || "9px",
        fontWeight: "600",
        textOutline: "none",
      },
    };
  }

  function quantityDataLabelsOptions() {
    return {
      enabled: true,
      allowOverlap: true,
      formatter: function () {
        return this.y > 0 ? this.y : null;
      },
      style: {
        color: "#344054",
        fontSize: "10px",
        fontWeight: "600",
        textOutline: "none",
      },
    };
  }

  function renderSummary(summary) {
    if (!summaryContainer || !summary) return;
    var items = [
      {
        label: "Total FANUC Machines",
        value: (summary.total_machines || 0).toString(),
      },
      {
        label: "Production Count",
        value: (summary.production_quantity || 0).toString(),
      },
      {
        label: "Running Machines",
        value: (summary.running_machines || 0).toString(),
      },
      {
        label: "Run Time",
        value: formatDuration(summary.runtime_seconds),
      },
      {
        label: "Idle Time",
        value: formatDuration(summary.idle_seconds),
      },
      {
        label: "Downtime Duration",
        value: formatDuration(summary.downtime_seconds),
      },
    ];

    var html = "";
    for (var i = 0; i < items.length; i++) {
      html +=
        '<div class="fanuc-summary-card">' +
        '    <div class="fanuc-summary-value">' +
        items[i].value +
        "</div>" +
        '    <div class="fanuc-summary-label">' +
        items[i].label +
        "</div>" +
        "</div>";
    }
    summaryContainer.innerHTML = html;
  }

  function renderMachineTable(machines) {
    var tbody = document.querySelector("#fanuc-machine-table tbody");
    if (!tbody) return;
    if (!machines || machines.length === 0) {
      tbody.innerHTML =
        '<tr><td colspan="8" class="text-center text-muted">No FANUC machines found.</td></tr>';
      return;
    }

    var html = "";
    for (var i = 0; i < machines.length; i++) {
      var m = machines[i];
      var statusText = m.status ? m.status.toUpperCase() : "NO DATA";
      html +=
        "<tr>" +
        "  <td>" +
        escapeHtml(m.machine_name) +
        "</td>" +
        "  <td>" +
        escapeHtml(m.cell_id || "-") +
        "</td>" +
        '  <td><span class="fanuc-status ' +
        statusClass(statusText) +
        '">' +
        escapeHtml(statusLabel(statusText)) +
        "</span></td>" +
        "  <td>" +
        formatDuration(m.scheduled_working_seconds) +
        "</td>" +
        "  <td>" +
        formatDuration(m.runtime_seconds) +
        "</td>" +
        "  <td>" +
        formatDuration(m.downtime_seconds) +
        "</td>" +
        "  <td>" +
        formatDuration(m.idle_seconds) +
        "</td>" +
        "  <td>" +
        (m.parts || 0).toString() +
        "</td>" +
        "</tr>";
    }
    tbody.innerHTML = html;
  }

  function renderTimeBalanceChart(summary) {
    destroyChart("fanuc-time-balance");
    var ctx = document.getElementById("fanuc-time-balance-chart");
    if (!ctx || !summary) return;

    chartInstances["fanuc-time-balance"] = Highcharts.chart(ctx, {
      chart: { type: "pie" },
      title: { text: null },
      legend: {
        enabled: true,
        align: "right",
        verticalAlign: "middle",
        layout: "vertical",
        itemStyle: { fontSize: "10px" },
      },
      tooltip: {
        formatter: function () {
          return (
            '<span style="color:' +
            this.point.color +
            '">\u25CF</span> ' +
            escapeHtml(this.point.name) +
            ": <b>" +
            formatDuration(this.point.y) +
            "</b><br/>"
          );
        },
      },
      plotOptions: {
        pie: {
          innerSize: "55%",
          allowPointSelect: true,
          cursor: "pointer",
          dataLabels: {
            enabled: true,
            allowOverlap: true,
            distance: 14,
            formatter: function () {
              return this.y > 0
                ? this.point.name + ": " + formatDuration(this.y)
                : null;
            },
            style: {
              color: "#344054",
              fontSize: "10px",
              fontWeight: "600",
              textOutline: "none",
            },
          },
        },
      },
      series: [
        {
          name: "Seconds",
          colorByPoint: true,
          data: [
            {
              name: "Runtime",
              y: summary.runtime_seconds || 0,
              color: "#58c43b",
            },
            {
              name: "Downtime",
              y: summary.downtime_seconds || 0,
              color: "#ffb900",
            },
            {
              name: "Idle Time",
              y: summary.idle_seconds || 0,
              color: "#087da8",
            },
          ],
        },
      ],
    });
  }

  function renderReasonChart(downtimeByReason) {
    destroyChart("fanuc-reason");
    var ctx = document.getElementById("fanuc-reason-chart");
    if (!ctx || !downtimeByReason) return;

    var data = [];
    for (var i = 0; i < downtimeByReason.length; i++) {
      data.push({
        name: downtimeByReason[i].reason,
        y: downtimeByReason[i].duration_seconds,
      });
    }

    chartInstances["fanuc-reason"] = Highcharts.chart(ctx, {
      chart: { type: "pie" },
      title: { text: null },
      tooltip: {
        formatter: function () {
          return (
            escapeHtml(this.point.name) +
            ": <b>" +
            formatDuration(this.point.y) +
            "</b>"
          );
        },
      },
      plotOptions: {
        pie: {
          allowPointSelect: true,
          cursor: "pointer",
          dataLabels: {
            enabled: true,
            allowOverlap: true,
            distance: 14,
            formatter: function () {
              return this.y > 0
                ? this.point.name + ": " + formatDuration(this.y)
                : null;
            },
            style: {
              color: "#344054",
              fontSize: "10px",
              fontWeight: "600",
              textOutline: "none",
            },
          },
        },
      },
      series: [
        {
          name: "Seconds",
          colorByPoint: true,
          data: data,
        },
      ],
    });
  }

  function renderMachineStackChart(machines) {
    destroyChart("fanuc-machine-stack");
    var ctx = document.getElementById("fanuc-machine-stack-chart");
    if (!ctx || !machines) return;

    var categories = [];
    var runtime = [];
    var downtime = [];
    var idle = [];
    for (var i = 0; i < machines.length; i++) {
      var m = machines[i];
      categories.push(m.machine_name);
      runtime.push(m.runtime_seconds || 0);
      downtime.push(m.downtime_seconds || 0);
      idle.push(m.idle_seconds || 0);
    }

    chartInstances["fanuc-machine-stack"] = Highcharts.chart(ctx, {
      chart: { type: "column" },
      title: { text: null },
      xAxis: { categories: categories },
      yAxis: timeAxisOptions(),
      tooltip: timeTooltipOptions(),
      plotOptions: {
        column: {
          stacking: "normal",
          dataLabels: durationDataLabelsOptions("8px"),
        },
      },
      series: [
        { name: "Runtime", data: runtime, color: "#22c55e" },
        { name: "Downtime", data: downtime, color: "#ef4444" },
        { name: "Idle", data: idle, color: "#eab308" },
      ],
    });
  }

  function renderHourlyChart(hourly) {
    destroyChart("fanuc-hourly");
    var ctx = document.getElementById("fanuc-hourly-chart");
    if (!ctx || !hourly) return;

    var categories = [];
    var data = [];
    for (var i = 0; i < hourly.length; i++) {
      categories.push(hourly[i].hour);
      data.push(hourly[i].quantity || 0);
    }

    chartInstances["fanuc-hourly"] = Highcharts.chart(ctx, {
      chart: { type: "column" },
      title: { text: null },
      xAxis: { categories: categories },
      yAxis: { min: 0, title: { text: null } },
      plotOptions: { column: { dataLabels: quantityDataLabelsOptions() } },
      series: [
        {
          name: "Production",
          data: data,
          color: "#3b82f6",
        },
      ],
    });
  }

  function renderShiftProductionChart(shiftSummary) {
    destroyChart("fanuc-shift-production");
    var ctx = document.getElementById("fanuc-shift-production-chart");
    if (!ctx || !shiftSummary) return;

    var categories = [];
    var data = [];
    for (var i = 0; i < shiftSummary.length; i++) {
      categories.push(shiftSummary[i].name);
      data.push(shiftSummary[i].production_quantity || 0);
    }

    chartInstances["fanuc-shift-production"] = Highcharts.chart(ctx, {
      chart: { type: "column" },
      title: { text: null },
      xAxis: { categories: categories },
      yAxis: { min: 0, title: { text: null } },
      plotOptions: { column: { dataLabels: quantityDataLabelsOptions() } },
      series: [
        {
          name: "Production",
          data: data,
          color: "#3b82f6",
        },
      ],
    });
  }

  function renderMachineProductionChart(machines) {
    destroyChart("fanuc-machine-production");
    var ctx = document.getElementById("fanuc-machine-production-chart");
    if (!ctx || !machines) return;

    var categories = [];
    var data = [];
    for (var i = 0; i < machines.length; i++) {
      categories.push(machines[i].machine_name);
      data.push(machines[i].parts || 0);
    }

    chartInstances["fanuc-machine-production"] = Highcharts.chart(ctx, {
      chart: { type: "column" },
      title: { text: null },
      xAxis: { categories: categories },
      yAxis: { min: 0, title: { text: null } },
      plotOptions: { column: { dataLabels: quantityDataLabelsOptions() } },
      series: [
        {
          name: "Production",
          data: data,
          color: "#3b82f6",
        },
      ],
    });
  }

  function renderShiftSummaryChart(shiftSummary) {
    destroyChart("fanuc-shift-summary");
    var ctx = document.getElementById("fanuc-shift-summary-chart");
    if (!ctx || !shiftSummary) return;

    var categories = [];
    var runtime = [];
    var downtime = [];
    var idle = [];
    for (var i = 0; i < shiftSummary.length; i++) {
      var s = shiftSummary[i];
      categories.push(s.name);
      runtime.push(s.runtime_seconds || 0);
      downtime.push(s.downtime_seconds || 0);
      idle.push(s.idle_seconds || 0);
    }

    chartInstances["fanuc-shift-summary"] = Highcharts.chart(ctx, {
      chart: { type: "column" },
      title: { text: null },
      xAxis: { categories: categories },
      yAxis: timeAxisOptions(),
      tooltip: timeTooltipOptions(),
      plotOptions: {
        column: {
          stacking: "normal",
          dataLabels: durationDataLabelsOptions("8px"),
        },
      },
      series: [
        { name: "Runtime", data: runtime, color: "#22c55e" },
        { name: "Downtime", data: downtime, color: "#ef4444" },
        { name: "Idle", data: idle, color: "#eab308" },
      ],
    });
  }

  function escapeHtml(text) {
    var div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  function updateReportTitles() {
    if (!dateInput || !dateInput.value) return;
    var dateParts = dateInput.value.split("-");
    var displayDate =
      dateParts.length === 3
        ? dateParts[2] + "-" + dateParts[1] + "-" + dateParts[0]
        : dateInput.value;
    var titles = document.querySelectorAll("[data-report-title]");
    for (var i = 0; i < titles.length; i++) {
      titles[i].textContent =
        titles[i].getAttribute("data-report-title") + " (" + displayDate + ")";
    }
  }

  function loadMachines() {
    var requestId = ++machineLoadRequest;
    var requestedCell =
      cellSelect && cellSelect.value ? cellSelect.value : selectedCell;
    if (machineSelect) machineSelect.disabled = true;
    postForm(API_CELLS_URL, { cell: requestedCell })
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load machines");
        return res.json();
      })
      .then(function (data) {
        if (requestId !== machineLoadRequest || !machineSelect || !cellSelect) {
          return;
        }
        if (!data || !data.machines) {
          throw new Error("Invalid machine list response");
        }

        var cellFragment = document.createDocumentFragment();
        var allCellsOption = document.createElement("option");
        allCellsOption.value = "";
        allCellsOption.textContent = "All Cells";
        cellFragment.appendChild(allCellsOption);
        for (var c = 0; c < (data.cells || []).length; c++) {
          var cellOption = document.createElement("option");
          cellOption.value = data.cells[c];
          cellOption.textContent = data.cells[c];
          cellFragment.appendChild(cellOption);
        }
        cellSelect.innerHTML = "";
        cellSelect.appendChild(cellFragment);
        if (selectedCell && (data.cells || []).indexOf(selectedCell) !== -1) {
          cellSelect.value = selectedCell;
        } else {
          selectedCell = "";
        }

        var current = selectedMachine;
        var fragment = document.createDocumentFragment();
        var option = document.createElement("option");
        option.value = "";
        option.textContent = "All FANUC Machines";
        fragment.appendChild(option);

        for (var i = 0; i < data.machines.length; i++) {
          var opt = document.createElement("option");
          opt.value = data.machines[i].machine_name;
          opt.textContent = data.machines[i].machine_name;
          fragment.appendChild(opt);
        }

        machineSelect.innerHTML = "";
        machineSelect.appendChild(fragment);

        if (
          current &&
          data.machines.some(function (m) {
            return m.machine_name === current;
          })
        ) {
          machineSelect.value = current;
        } else if (current) {
          selectedMachine = "";
        }
        machineSelect.disabled = false;

        if (timeBalanceMachineSelect) {
          var balanceCurrent = timeBalanceMachineSelect.value;
          var balanceFragment = document.createDocumentFragment();
          var balancePlaceholder = document.createElement("option");
          balancePlaceholder.value = "";
          balancePlaceholder.textContent = "Select machine";
          balanceFragment.appendChild(balancePlaceholder);
          for (var b = 0; b < data.machines.length; b++) {
            var balanceOption = document.createElement("option");
            balanceOption.value = data.machines[b].machine_name;
            balanceOption.textContent = data.machines[b].machine_name;
            balanceFragment.appendChild(balanceOption);
          }
          timeBalanceMachineSelect.innerHTML = "";
          timeBalanceMachineSelect.appendChild(balanceFragment);

          var balanceNames = data.machines.map(function (item) {
            return item.machine_name;
          });
          if (balanceCurrent && balanceNames.indexOf(balanceCurrent) !== -1) {
            timeBalanceMachineSelect.value = balanceCurrent;
          } else if (current && balanceNames.indexOf(current) !== -1) {
            timeBalanceMachineSelect.value = current;
          } else if (balanceNames.length) {
            timeBalanceMachineSelect.value = balanceNames[0];
          }
          timeBalanceMachineSelect.disabled = balanceNames.length === 0;
          loadTimeBalance();
        }
      })
      .catch(function (err) {
        if (requestId === machineLoadRequest && machineSelect) {
          machineSelect.disabled = false;
        }
        console.error("FANUC machine list error:", err);
        showError(err.message || "Failed to load machine list");
      });
  }

  function loadShifts() {
    var fields = { shifts_only: "1" };
    if (dateInput && dateInput.value) {
      fields.date = dateInput.value;
    }
    postForm(API_DASHBOARD_URL, fields)
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load shifts");
        return res.json();
      })
      .then(function (data) {
        if (!shiftSelect || !data || !data.shifts) return;
        var current = shiftSelect.value;
        var fragment = document.createDocumentFragment();
        var option = document.createElement("option");
        option.value = "";
        option.textContent = "All Shifts";
        fragment.appendChild(option);

        for (var i = 0; i < data.shifts.length; i++) {
          var opt = document.createElement("option");
          opt.value = data.shifts[i].name;
          opt.textContent = data.shifts[i].name;
          fragment.appendChild(opt);
        }

        shiftSelect.innerHTML = "";
        shiftSelect.appendChild(fragment);

        if (current) {
          shiftSelect.value = current;
        }
      })
      .catch(function () {
        /* ignore shift load errors */
      });
  }

  function loadTimeBalance() {
    var requestId = ++timeBalanceRequest;
    var machine = timeBalanceMachineSelect
      ? timeBalanceMachineSelect.value
      : "";
    var chart = document.getElementById("fanuc-time-balance-chart");
    if (!machine || !chart) {
      renderTimeBalanceChart({
        runtime_seconds: 0,
        downtime_seconds: 0,
        idle_seconds: 0,
      });
      setChartState("fanuc-time-balance-chart", "is-empty");
      return;
    }

    var params = { machine: machine };
    var cell = cellSelect && cellSelect.value ? cellSelect.value : selectedCell;
    if (cell) params.cell = cell;
    if (dateInput && dateInput.value) params.date = dateInput.value;
    if (shiftSelect && shiftSelect.value) params.shift = shiftSelect.value;

    chart.classList.add("is-loading");
    chart.classList.remove("is-empty", "is-error");
    postForm(API_DASHBOARD_URL, params)
      .then(function (res) {
        if (!res.ok)
          throw new Error("Time balance fetch failed: " + res.status);
        return res.json();
      })
      .then(function (data) {
        if (requestId !== timeBalanceRequest) return;
        if (data.error) throw new Error(data.error);
        var summary = data.summary;
        if (!summary) throw new Error("Invalid time balance response");
        var hasData =
          summary.runtime_seconds > 0 ||
          summary.downtime_seconds > 0 ||
          summary.idle_seconds > 0;
        renderTimeBalanceChart(summary);
        setChartState("fanuc-time-balance-chart", hasData ? "" : "is-empty");
      })
      .catch(function (err) {
        if (requestId !== timeBalanceRequest) return;
        setChartState("fanuc-time-balance-chart", "is-error");
        console.error("FANUC time balance error:", err);
        showError(err.message || "Failed to load time balance");
      });
  }

  function loadDashboard() {
    var requestId = ++dashboardLoadRequest;
    setLoading(true);
    setChartsLoading();
    hideError();

    var params = {};
    if (dateInput && dateInput.value) {
      params.date = dateInput.value;
    }
    var cell = cellSelect && cellSelect.value ? cellSelect.value : selectedCell;
    if (cell) {
      params.cell = cell;
    }
    var machine =
      machineSelect && machineSelect.value
        ? machineSelect.value
        : selectedMachine;
    if (machine) {
      params.machine = machine;
    }
    if (shiftSelect && shiftSelect.value) {
      params.shift = shiftSelect.value;
    }

    postForm(API_DASHBOARD_URL, params)
      .then(function (res) {
        if (!res.ok) throw new Error("Dashboard fetch failed: " + res.status);
        return res.json();
      })
      .then(function (data) {
        if (requestId !== dashboardLoadRequest) return;
        console.log("FANUC dashboard data:", data);
        if (data.error) {
          setChartsLoading();
          var charts = document.querySelectorAll(".fanuc-chart");
          for (var c = 0; c < charts.length; c++) {
            charts[c].classList.remove("is-loading");
            charts[c].classList.add("is-empty");
          }
          setLoading(false);
          showError(data.error);
          return;
        }

        var machines = data.machines || [];

        renderSummary(data.summary);
        renderMachineTable(machines);
        var reasons = data.downtime_by_reason || [];
        var hourly = data.hourly_production || [];
        var shifts = data.shift_summary || [];
        loadTimeBalance();
        renderChartsSequentially(
          [
            {
              id: "fanuc-machine-production-chart",
              hasData: machines.length > 0,
              renderEmpty: function () {
                renderMachineProductionChart([]);
              },
              render: function () {
                renderMachineProductionChart(machines);
              },
            },
            {
              id: "fanuc-hourly-chart",
              hasData: hourly.length > 0,
              renderEmpty: function () {
                renderHourlyChart([]);
              },
              render: function () {
                renderHourlyChart(hourly);
              },
            },
            {
              id: "fanuc-machine-stack-chart",
              hasData: machines.length > 0,
              renderEmpty: function () {
                renderMachineStackChart([]);
              },
              render: function () {
                renderMachineStackChart(machines);
              },
            },
            {
              id: "fanuc-shift-summary-chart",
              hasData: shifts.length > 0,
              renderEmpty: function () {
                renderShiftSummaryChart([]);
              },
              render: function () {
                renderShiftSummaryChart(shifts);
              },
            },
            {
              id: "fanuc-shift-production-chart",
              hasData: (data.shift_production || []).length > 0,
              renderEmpty: function () {
                renderShiftProductionChart([]);
              },
              render: function () {
                renderShiftProductionChart(data.shift_production || []);
              },
            },
            {
              id: "fanuc-reason-chart",
              hasData: reasons.length > 0,
              renderEmpty: function () {
                renderReasonChart([]);
              },
              render: function () {
                renderReasonChart(reasons);
              },
            },
          ],
          0,
          requestId,
        );
      })
      .catch(function (err) {
        if (requestId !== dashboardLoadRequest) return;
        var charts = document.querySelectorAll(".fanuc-chart");
        for (var i = 0; i < charts.length; i++) {
          charts[i].classList.remove("is-loading");
          charts[i].classList.add("is-empty");
        }
        setLoading(false);
        console.error("FANUC dashboard error:", err);
        showError(err.message || "Failed to load dashboard data");
      });
  }

  function init() {
    updateReportTitles();
    if (window.Highcharts) {
      Highcharts.setOptions({
        chart: { style: { fontFamily: "Arial, sans-serif" } },
        legend: { itemStyle: { fontSize: "8px" } },
        xAxis: { labels: { style: { fontSize: "8px" } } },
        yAxis: { labels: { style: { fontSize: "8px" } } },
      });
      initializeEmptyCharts();
    }
    loadMachines();
    loadShifts();
    loadDashboard();

    if (machineSelect) {
      machineSelect.addEventListener("change", function () {
        selectedMachine = machineSelect.value;
      });
    }
    if (timeBalanceMachineSelect) {
      timeBalanceMachineSelect.addEventListener("change", loadTimeBalance);
    }
    if (timeBalanceFilterButton && timeBalanceMachineSelect) {
      timeBalanceFilterButton.addEventListener("click", function () {
        timeBalanceMachineSelect.focus();
      });
    }
    if (cellSelect) {
      cellSelect.addEventListener("change", function () {
        selectedCell = cellSelect.value;
        selectedMachine = "";
        if (machineSelect) machineSelect.value = "";
        loadMachines();
      });
    }
    if (filterBtn) {
      filterBtn.addEventListener("click", function () {
        updateReportTitles();
        if (history.replaceState) {
          var query = [];
          var machine =
            machineSelect && machineSelect.value
              ? machineSelect.value
              : selectedMachine;
          if (machine) {
            query.push("machine=" + encodeURIComponent(machine));
          }
          var cell =
            cellSelect && cellSelect.value ? cellSelect.value : selectedCell;
          if (cell) {
            query.push("cell=" + encodeURIComponent(cell));
          }
          if (dateInput && dateInput.value) {
            query.push("date=" + encodeURIComponent(dateInput.value));
          }
          if (shiftSelect && shiftSelect.value) {
            query.push("shift=" + encodeURIComponent(shiftSelect.value));
          }
          if (query.length) {
            history.replaceState(
              null,
              "",
              "/fanuc/dashboard/?" + query.join("&"),
            );
          } else {
            history.replaceState(null, "", "/fanuc/dashboard/");
          }
        }
        loadShifts();
        loadDashboard();
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
