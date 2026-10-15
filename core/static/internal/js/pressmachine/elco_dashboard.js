(function () {
  "use strict";

  const meta = document.getElementById("elco-meta");
  if (!meta || typeof Highcharts === "undefined") return;

  const form = document.getElementById("elco-filters");
  const machineSelect = document.getElementById("elco-machine");
  const startDate = document.getElementById("elco-start-date");
  const endDate = document.getElementById("elco-end-date");
  const errorEl = document.getElementById("elco-error");
  const activityNote = document.getElementById("elco-activity-note");
  const charts = {};
  let machineOptions = [];

  function showError(message) {
    errorEl.textContent = message || "";
    errorEl.classList.toggle("d-none", !message);
  }

  function setMachineOptions(names, selected) {
    machineOptions = names || [];
    const current = selected || machineSelect.value;
    machineSelect.replaceChildren();
    const allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = "All machines";
    machineSelect.appendChild(allOption);

    machineOptions.forEach(function (name) {
      const option = document.createElement("option");
      option.value = name;
      option.textContent = name;
      machineSelect.appendChild(option);
    });
    machineSelect.value = current;
  }

  function renderColumn(id, chartKey, categories, values) {
    if (charts[chartKey]) charts[chartKey].destroy();
    charts[chartKey] = Highcharts.chart(id, {
      chart: { type: "column", backgroundColor: "transparent" },
      title: { text: null },
      credits: { enabled: false },
      xAxis: { categories: categories },
      yAxis: { min: 0, title: { text: "Strokes" } },
      tooltip: { valueDecimals: 0 },
      series: [{ name: "Strokes", data: values }],
    });
  }

  function renderMinuteChart(points) {
    if (charts.minute) charts.minute.destroy();
    charts.minute = Highcharts.chart("elco-minute-chart", {
      chart: { type: "line", backgroundColor: "transparent" },
      title: { text: null },
      credits: { enabled: false },
      xAxis: { type: "datetime", title: { text: "Time" } },
      yAxis: { min: 0, title: { text: "Strokes per minute" } },
      tooltip: {
        xDateFormat: "%Y-%m-%d %H:%M",
        pointFormat: "{point.y} strokes",
      },
      series: [{ name: "Strokes per minute", data: points }],
    });
  }

  async function loadDashboard() {
    showError("");
    const params = new URLSearchParams({
      start_date: startDate.value,
      end_date: endDate.value,
      machine_name: machineSelect.value,
    });
    try {
      const response = await fetch(
        meta.dataset.apiUrl + "?" + params.toString(),
        {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        },
      );
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.error || "Could not load ELCO dashboard.");
      }

      setMachineOptions(payload.machines, payload.selected_machine);
      document.getElementById("elco-machine-label").textContent =
        payload.selected_machine || "All machines";
      document.getElementById("elco-latest-strokes").textContent = Number(
        payload.latest_stroke_count || 0,
      ).toLocaleString();
      document.getElementById("elco-total-strokes").textContent = Number(
        payload.total_stroke_count || 0,
      ).toLocaleString();
      activityNote.classList.toggle(
        "d-none",
        payload.reading_count === 0 || payload.total_stroke_count > 0,
      );
      activityNote.textContent =
        "Found " +
        Number(payload.reading_count || 0).toLocaleString() +
        " machine readings, but stroke counter did not rise in this period. Charts show zero strokes. Current counter: " +
        Number(payload.latest_stroke_count || 0).toLocaleString() +
        ".";

      const timing = payload.day_timing;
      document.getElementById("elco-day-timing").textContent =
        timing.start +
        " to " +
        timing.end +
        " (" +
        timing.duration_minutes.toLocaleString() +
        " min)";

      renderColumn(
        "elco-shift-chart",
        "shift",
        payload.shift_chart.categories,
        payload.shift_chart.values,
      );
      renderColumn(
        "elco-hour-chart",
        "hour",
        payload.hourly_chart.categories,
        payload.hourly_chart.values,
      );
      renderMinuteChart(payload.minute_chart);
    } catch (error) {
      showError(error.message || "Could not load ELCO dashboard.");
    }
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    loadDashboard();
  });

  loadDashboard();
})();
