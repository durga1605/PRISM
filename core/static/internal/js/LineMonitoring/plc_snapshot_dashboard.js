(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const root = document.getElementById("plcDashboard");
  if (!root) return;

  const form = document.getElementById("plcFilters");
  const machineSelect = document.getElementById("plcMachine");
  const dateInput = document.getElementById("plcBusinessDate");
  const shiftSelect = document.getElementById("plcShift");
  const periodTabs = Array.from(root.querySelectorAll(".plc-period-tab"));
  const customRange = document.getElementById("plcCustomRange");
  const startDateInput = document.getElementById("plcStartDate");
  const endDateInput = document.getElementById("plcEndDate");
  const applyRangeButton = document.getElementById("plcApplyRange");
  const periodSummary = document.getElementById("plcPeriodSummary");
  const loadButton = form.querySelector("button[type='submit']");
  const refreshStatus = document.getElementById("plcRefreshStatus");
  const errorNotice = document.getElementById("plcErrorNotice");
  const e = document.getElementById("plcEmptyNotice");
  const circumference = 2 * Math.PI * 82;
  const refreshMs = Math.max(Number(root.dataset.refreshMs) || 15000, 5000);
  let requestActive = false;
  let refreshQueued = false;

  function byId(id) {
    return document.getElementById(id);
  }

  function setText(id, value) {
    const node = byId(id);
    if (node) node.textContent = value == null ? "—" : String(value);
  }

  function formatNumber(value, decimals) {
    const number = Number(value);
    return Number.isFinite(number) ? number.toFixed(decimals || 0) : "0";
  }

  function svgNode(name, attributes, text) {
    const node = document.createElementNS(SVG_NS, name);
    Object.keys(attributes || {}).forEach(function (key) {
      node.setAttribute(key, String(attributes[key]));
    });
    if (text != null) node.textContent = String(text);
    return node;
  }

  function clearSvg(svg) {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
  }

  function renderHourlyChart(hourlyCounts, hourlyLabels) {
    const svg = byId("plcHourlyChart");
    clearSvg(svg);

    const width = 720;
    const height = 260;
    const left = 48;
    const right = 704;
    const top = 18;
    const bottom = 220;
    const counts = Array.isArray(hourlyCounts) ? hourlyCounts : [];
    const maxCount = Math.max.apply(
      null,
      counts
        .map(function (count) {
          return Math.max(0, Number(count) || 0);
        })
        .concat([1]),
    );
    const ticks = [0, Math.ceil(maxCount / 2), maxCount];
    const plotHeight = bottom - top;

    ticks.forEach(function (tick) {
      const y = bottom - (tick / maxCount) * plotHeight;
      svg.appendChild(
        svgNode("line", {
          class: "plc-chart-gridline",
          x1: left,
          y1: y,
          x2: right,
          y2: y,
        }),
      );
      svg.appendChild(
        svgNode(
          "text",
          { class: "plc-chart-y-label", x: left - 8, y: y + 4 },
          tick,
        ),
      );
    });
    svg.appendChild(
      svgNode("line", {
        class: "plc-chart-axis",
        x1: left,
        y1: bottom,
        x2: right,
        y2: bottom,
      }),
    );

    const labels = Array.isArray(hourlyLabels) ? hourlyLabels : [];
    const bucketCount = Math.max(counts.length, 1);
    const step = (right - left) / bucketCount;
    counts.forEach(function (rawCount, hour) {
      const count = Math.max(0, Number(rawCount) || 0);
      const barHeight = (count / maxCount) * plotHeight;
      const x = left + hour * step + step * 0.2;
      const y = bottom - barHeight;
      const bar = svgNode("rect", {
        class: "plc-hour-bar",
        x: x,
        y: y,
        width: step * 0.6,
        height: barHeight,
        rx: 3,
      });
      bar.appendChild(
        svgNode(
          "title",
          {},
          (labels[hour] || String(hour).padStart(2, "0") + ":00") +
            " — " +
            count,
        ),
      );
      svg.appendChild(bar);
      if (count > 0) {
        svg.appendChild(
          svgNode(
            "text",
            {
              class: "plc-chart-value",
              x: left + hour * step + step / 2,
              y: Math.max(top + 12, y - 6),
            },
            count,
          ),
        );
      }
      const labelStride = Math.max(1, Math.ceil(bucketCount / 12));
      if (hour % labelStride === 0 || hour === bucketCount - 1) {
        svg.appendChild(
          svgNode(
            "text",
            {
              class: "plc-chart-label",
              x: left + hour * step + step / 2,
              y: 242,
            },
            labels[hour] || String(hour).padStart(2, "0") + ":00",
          ),
        );
      }
    });

    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  }

  function renderRuntimeChart(machine) {
    const runtime = Math.max(
      0,
      Number(machine && machine.run_time_seconds) || 0,
    );
    const idle = Math.max(0, Number(machine && machine.idle_time_seconds) || 0);
    const total = runtime + idle;
    const percent = total ? (runtime / total) * 100 : 0;
    const arc = byId("plcRuntimeArc");
    arc.setAttribute("stroke-dasharray", String(circumference));
    arc.setAttribute(
      "stroke-dashoffset",
      String(circumference * (1 - percent / 100)),
    );
    setText("plcRuntimePercent", total ? Math.round(percent) + "%" : "—");
    setText("plcRunLegend", formatNumber(runtime, 2) + " s");
    setText("plcIdleLegend", formatNumber(idle, 2) + " s");
  }

  function renderCycleChart(cycleTrend) {
    const svg = byId("plcCycleChart");
    clearSvg(svg);
    const points = Array.isArray(cycleTrend)
      ? cycleTrend.filter(function (point) {
          return Number.isFinite(Number(point.cycle_time_seconds));
        })
      : [];
    const width = 720;
    const height = 260;
    const left = 50;
    const right = 704;
    const top = 20;
    const bottom = 220;
    const values = points.map(function (point) {
      return Number(point.cycle_time_seconds);
    });
    const maxValue = Math.max.apply(null, values.concat([1]));
    const minValue = Math.min.apply(null, values.concat([0]));
    const range = Math.max(maxValue - minValue, 1);
    const yMin = Math.max(0, minValue - range * 0.1);
    const yMax = maxValue + range * 0.1;
    const yRange = Math.max(yMax - yMin, 1);
    const ticks = [yMin, (yMin + yMax) / 2, yMax];

    ticks.forEach(function (tick) {
      const y = bottom - ((tick - yMin) / yRange) * (bottom - top);
      svg.appendChild(
        svgNode("line", {
          class: "plc-chart-gridline",
          x1: left,
          y1: y,
          x2: right,
          y2: y,
        }),
      );
      svg.appendChild(
        svgNode(
          "text",
          { class: "plc-chart-y-label", x: left - 8, y: y + 4 },
          formatNumber(tick, 1),
        ),
      );
    });
    svg.appendChild(
      svgNode("line", {
        class: "plc-chart-axis",
        x1: left,
        y1: bottom,
        x2: right,
        y2: bottom,
      }),
    );

    if (points.length) {
      const positions = points.map(function (point, index) {
        const x =
          points.length === 1
            ? (left + right) / 2
            : left + (index / (points.length - 1)) * (right - left);
        const y =
          bottom -
          ((Number(point.cycle_time_seconds) - yMin) / yRange) * (bottom - top);
        return { x: x, y: y, point: point };
      });
      svg.appendChild(
        svgNode("polyline", {
          class: "plc-cycle-line",
          points: positions
            .map(function (point) {
              return point.x + "," + point.y;
            })
            .join(" "),
        }),
      );
      positions.forEach(function (position, index) {
        const dot = svgNode("circle", {
          class: "plc-cycle-point",
          cx: position.x,
          cy: position.y,
          r: 3.5,
        });
        dot.appendChild(
          svgNode(
            "title",
            {},
            position.point.timestamp.slice(11, 16) +
              " — " +
              formatNumber(position.point.cycle_time_seconds, 2) +
              " s",
          ),
        );
        svg.appendChild(dot);
        const valueStride = Math.max(1, Math.ceil(positions.length / 14));
        if (index % valueStride === 0 || index === positions.length - 1) {
          svg.appendChild(
            svgNode(
              "text",
              {
                class: "plc-chart-value plc-chart-value-cycle",
                x: position.x,
                y: Math.max(top + 12, position.y - 8),
              },
              formatNumber(position.point.cycle_time_seconds, 1),
            ),
          );
        }
        if (index === 0 || index === positions.length - 1 || index % 4 === 0) {
          svg.appendChild(
            svgNode(
              "text",
              { class: "plc-chart-label", x: position.x, y: 242 },
              position.point.timestamp.slice(11, 16),
            ),
          );
        }
      });
    } else {
      svg.appendChild(
        svgNode(
          "text",
          { class: "plc-chart-label", x: (left + right) / 2, y: 125 },
          "No cycle data",
        ),
      );
    }

    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
  }

  function setFlag(id, active, isError, inactiveLabel) {
    const node = byId(id);
    if (!node) return;
    node.textContent = active ? "Active" : inactiveLabel || "Inactive";
    node.classList.toggle("is-active", Boolean(active));
    node.classList.toggle("is-error", Boolean(active && isError));
  }

  function formatSnapshotTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    return new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(date);
  }

  function formatMachineTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return new Intl.DateTimeFormat("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(date);
  }

  function updateMachineOptions(options, selected) {
    const names = ["__all__"].concat(Array.isArray(options) ? options : []);
    const currentOptions = Array.from(machineSelect.options).map(
      function (option) {
        return option.value;
      },
    );
    const sameOptions =
      names.length === currentOptions.length &&
      names.every(function (name, index) {
        return name === currentOptions[index];
      });
    if (!sameOptions) {
      while (machineSelect.firstChild)
        machineSelect.removeChild(machineSelect.firstChild);
      names.forEach(function (name) {
        machineSelect.add(
          new Option(name === "__all__" ? "All Machines" : name, name),
        );
      });
    }
    machineSelect.value = selected || "";
    machineSelect.disabled = names.length === 0;
  }

  function renderDashboard(payload) {
    const machine = payload.machine;
    updateMachineOptions(payload.machine_options, payload.selected_machine);
    dateInput.value = payload.production_date || dateInput.value;
    shiftSelect.value = payload.selected_shift || "all";

    setText(
      "plcMachineName",
      machine ? machine.machine_name : "No machine data",
    );
    setText("plcProductionCount", machine ? machine.production_count : "—");
    setText("plcStatusProduction", machine ? machine.production_count : "—");
    setText(
      "plcRunTime",
      machine ? formatNumber(machine.run_time_seconds, 2) : "—",
    );
    setText(
      "plcStatusRunTime",
      machine ? formatNumber(machine.run_time_seconds, 2) : "—",
    );
    setText(
      "plcIdleTime",
      machine ? formatNumber(machine.idle_time_seconds, 2) : "—",
    );
    setText(
      "plcStatusIdleTime",
      machine ? formatNumber(machine.idle_time_seconds, 2) : "—",
    );
    setText(
      "plcCycleTime",
      machine ? formatNumber(machine.cycle_time_seconds, 2) : "—",
    );
    const cobotCycleTimes = Array.isArray(machine && machine.cobot_cycle_times)
      ? machine.cobot_cycle_times
      : [];
    setText(
      "plcCobotKpiTime",
      cobotCycleTimes.length
        ? cobotCycleTimes
            .map(function (item) {
              return (
                item.machine_name +
                ": " +
                formatNumber(item.cycle_time_per_part, 2) +
                " sec"
              );
            })
            .join(" · ")
        : "—",
    );
    setText(
      "plcDetailMachine",
      machine ? machine.machine_name : "No machine data",
    );
    setText(
      "plcJobStatus",
      machine
        ? machine.cnc_job_complete
          ? "Complete"
          : "In Progress"
        : "No Data",
    );
    setText("plcAlarmCount", machine ? machine.alarm_count : "—");
    setText("plcSource", payload.source || "Unavailable");
    setText("plcIp", payload.plc_ip || "—");
    setText(
      "plcSnapshotTime",
      machine ? formatSnapshotTime(machine.snapshot_time) : "—",
    );
    setText(
      "plcCycleStart",
      machine ? formatMachineTime(machine.cycle_start_time_ist) : "—",
    );
    setText(
      "plcCycleStop",
      machine ? formatMachineTime(machine.cycle_stop_time_ist) : "—",
    );
    setText(
      "plcCurrentCycleStart",
      machine ? formatMachineTime(machine.current_cycle_start_time_ist) : "—",
    );

    const status = byId("plcMachineStatus");
    status.textContent = machine ? machine.status : "No Data";
    status.className =
      "plc-status " +
      (machine &&
      ["running", "idle", "stopped", "alarm"].includes(machine.status_class)
        ? machine.status_class
        : "unknown");
    setFlag("plcBusyFlag", machine && machine.cnc_busy, false);
    setFlag("plcStopFlag", machine && machine.cnc_stop, true);
    setFlag("plcErrorFlag", machine && machine.cnc_error, true, "Clear");
    byId("plcEmptyNotice").hidden = Boolean(machine);

    renderHourlyChart(payload.hourly_counts, payload.hourly_labels);
    renderRuntimeChart(machine);
    renderCycleChart(payload.cycle_trend);
  }

  function localIsoDate(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    return year + "-" + month + "-" + day;
  }

  function setPeriodSummary(label, start, end) {
    const startText = start || dateInput.value;
    const endText = end || startText;
    periodSummary.textContent =
      "Selected period: " +
      (endText === startText ? startText : startText + " to " + endText) +
      " (" +
      label +
      ")";
  }

  function activatePeriod(period, label) {
    periodTabs.forEach(function (tab) {
      tab.classList.toggle("is-active", tab.dataset.period === period);
    });
  }

  periodTabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      const period = tab.dataset.period;
      const today = new Date();
      const selected = new Date(today.getTime());

      if (period === "custom") {
        activatePeriod(period, "Custom Range");
        customRange.hidden = false;
        startDateInput.value = dateInput.value;
        endDateInput.value = dateInput.value;
        return;
      }

      customRange.hidden = true;
      if (period === "yesterday") {
        selected.setDate(selected.getDate() - 1);
        dateInput.value = localIsoDate(selected);
        endDateInput.value = dateInput.value;
        setPeriodSummary("Yesterday", dateInput.value);
      } else if (period === "7days") {
        const start = new Date(today.getTime());
        start.setDate(start.getDate() - 6);
        dateInput.value = localIsoDate(start);
        endDateInput.value = localIsoDate(today);
        setPeriodSummary("Last 7 Days", dateInput.value, endDateInput.value);
      } else if (period === "month") {
        const start = new Date(today.getFullYear(), today.getMonth(), 1);
        dateInput.value = localIsoDate(start);
        endDateInput.value = localIsoDate(today);
        setPeriodSummary("This Month", dateInput.value, endDateInput.value);
      } else if (period === "year") {
        const start = new Date(today.getFullYear(), 0, 1);
        dateInput.value = localIsoDate(start);
        endDateInput.value = localIsoDate(today);
        setPeriodSummary("This Year", dateInput.value, endDateInput.value);
      } else {
        dateInput.value = localIsoDate(selected);
        endDateInput.value = dateInput.value;
        setPeriodSummary(
          period === "shift" ? "Current Shift" : "Today",
          dateInput.value,
        );
      }

      activatePeriod(period, tab.textContent.trim());
      loadDashboard();
    });
  });

  applyRangeButton.addEventListener("click", function () {
    if (!startDateInput.value || !endDateInput.value) return;
    if (startDateInput.value > endDateInput.value) {
      errorNotice.textContent = "Start date cannot be later than end date.";
      errorNotice.hidden = false;
      return;
    }
    errorNotice.hidden = true;
    dateInput.value = startDateInput.value;
    setPeriodSummary("Custom Range", startDateInput.value, endDateInput.value);
    loadDashboard();
  });

  function updatePageUrl() {
    const params = new URLSearchParams();
    if (machineSelect.value) params.set("machine", machineSelect.value);
    if (dateInput.value) params.set("date", dateInput.value);
    if (shiftSelect.value) params.set("shift", shiftSelect.value);
    if (endDateInput.value && endDateInput.value !== dateInput.value) {
      params.set("end_date", endDateInput.value);
    }
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      window.location.pathname + (query ? "?" + query : ""),
    );
  }

  async function loadDashboard() {
    if (requestActive) {
      refreshQueued = true;
      return;
    }
    requestActive = true;
    loadButton.disabled = true;
    errorNotice.hidden = true;
    refreshStatus.textContent = "Loading machine data…";
    const params = new URLSearchParams();
    if (machineSelect.value) params.set("machine", machineSelect.value);
    if (dateInput.value) params.set("date", dateInput.value);
    if (shiftSelect.value) params.set("shift", shiftSelect.value);
    if (endDateInput.value && endDateInput.value !== dateInput.value) {
      params.set("end_date", endDateInput.value);
    }
    const separator = root.dataset.apiUrl.includes("?") ? "&" : "?";
    try {
      const response = await fetch(
        root.dataset.apiUrl + separator + params.toString(),
        {
          method: "GET",
          headers: { Accept: "application/json" },
          credentials: "same-origin",
          cache: "no-store",
        },
      );
      const result = await response.json();
      if (!response.ok || !result.success || !result.dashboard) {
        throw new Error(result.error || "Could not load machine data.");
      }
      renderDashboard(result.dashboard);
      setText(
        "plcUpdatedAt",
        formatSnapshotTime(result.dashboard.refreshed_at),
      );
      refreshStatus.textContent = "Live updates every 15 seconds";
      updatePageUrl();
    } catch (error) {
      refreshStatus.textContent =
        "Refresh failed. Showing last successful data.";
      errorNotice.textContent = error.message || "Could not load machine data.";
      errorNotice.hidden = false;
    } finally {
      requestActive = false;
      loadButton.disabled = false;
      if (refreshQueued) {
        refreshQueued = false;
        loadDashboard();
      }
    }
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    loadDashboard();
  });

  loadDashboard();
  window.setInterval(function () {
    if (!document.hidden) loadDashboard();
  }, refreshMs);
})();
