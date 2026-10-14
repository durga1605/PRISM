(function (global) {
  "use strict";

  var IST_OFFSET_MIN = -330;

  var CHART_COLORS = {
    pv: "#f5a623",
    sp: "#e2e8f0",
    cp_pv: "#26d07c",
    agit: "#38bdf8",
    oil: "#22d3ee",
    rpm: "#a78bfa",
    alarm: "#f87171",
    power: "#facc15",
  };

  var SINGLE_REPORT_SERIES = [
    {
      chartKey: "temp",
      seriesName: "Temp PV",
      matchName: "PV",
      yAxis: 0,
      color: "#f5a623",
      dash: "Solid",
    },
    {
      chartKey: "temp",
      seriesName: "Temp SP",
      matchName: "SP",
      yAxis: 0,
      color: "#94a3b8",
      dash: "Dash",
    },
    {
      chartKey: "cp",
      seriesName: "CP PV",
      matchName: "PV",
      yAxis: 1,
      color: "#26d07c",
      dash: "Solid",
    },
    {
      chartKey: "cp",
      seriesName: "CP SP",
      matchName: "SP",
      yAxis: 1,
      color: "#e2e8f0",
      dash: "Dash",
    },
    {
      chartKey: "oil_temp",
      seriesName: "Oil L PV",
      matchName: "Left PV",
      yAxis: 2,
      color: "#22d3ee",
      dash: "Solid",
    },
    {
      chartKey: "oil_temp",
      seriesName: "Oil R PV",
      matchName: "Right PV",
      yAxis: 2,
      color: "#38bdf8",
      dash: "Dash",
    },
    {
      chartKey: "agit",
      seriesName: "Agit PV",
      matchName: "PV",
      yAxis: 3,
      color: "#a78bfa",
      dash: "Solid",
    },
    {
      chartKey: "agit",
      seriesName: "Agit SP",
      matchName: "SP",
      yAxis: 3,
      color: "#7c3aed",
      dash: "Dash",
    },
    {
      chartKey: "rpm",
      seriesName: "RPM",
      matchName: "RPM",
      yAxis: 3,
      color: "#f472b6",
      dash: "Solid",
    },
  ];

  var ALARM_COLORS = ["#f87171", "#fb923c", "#60a5fa", "#4ade80"];

  function getChartTheme(modalEl) {
    var isDark = !(
      modalEl &&
      modalEl.classList &&
      modalEl.classList.contains("theme-light")
    );
    if (isDark) {
      return {
        bg: "transparent",
        text: "#94a3b8",
        grid: "rgba(255, 255, 255, 0.08)",
        tooltipBg: "#1a1f26",
        tooltipText: "#e2e8f0",
      };
    }
    return {
      bg: "transparent",
      text: "#334155",
      grid: "rgba(0, 0, 0, 0.1)",
      tooltipBg: "#ffffff",
      tooltipText: "#0f172a",
    };
  }

  function chartMapFromPayload(charts) {
    var map = {};
    (charts || []).forEach(function (chart) {
      map[chart.key] = chart;
    });
    return map;
  }

  /**
   * Parse "YYYY-MM-DD" + "HH:MM" or "HH:MM:SS" as an IST instant → ms.
   * Uses a fixed +05:30 offset so the result is independent of the
   * browser's local timezone (avoids e.g. UTC mis-interpretation).
   */
  function _istDateTimeToMs(dateStr, timeStr) {
    if (!dateStr) return NaN;
    var t = (timeStr || "00:00:00").slice(0, 8);
    // Pad to HH:MM:SS
    if (t.length === 5) t = t + ":00";
    // "YYYY-MM-DDTHH:MM:SS+05:30" → UTC epoch
    var iso = dateStr + "T" + t + "+05:30";
    return new Date(iso).getTime();
  }

  function windowBounds(data, meta) {
    // 1. Prefer server-supplied ms values (most reliable — already UTC epoch).
    var startMs = Number(data && data.window && data.window.start_ms);
    var endMs = Number(data && data.window && data.window.end_ms);
    if (isFinite(startMs) && isFinite(endMs) && endMs > startMs) {
      return { startMs: startMs, endMs: endMs };
    }
    if (meta && meta.window && meta.window.start_ms && meta.window.end_ms) {
      startMs = Number(meta.window.start_ms);
      endMs = Number(meta.window.end_ms);
      if (isFinite(startMs) && isFinite(endMs) && endMs > startMs) {
        return { startMs: startMs, endMs: endMs };
      }
    }
    // 2. Build from meta.startDate + meta.timeFrom (IST-aware parse).
    if (meta && meta.startDate && meta.timeFrom) {
      startMs = _istDateTimeToMs(meta.startDate, meta.timeFrom);
      endMs = _istDateTimeToMs(
        meta.endDate || meta.startDate,
        meta.timeTo || "23:59:59",
      );
      if (isFinite(startMs) && isFinite(endMs) && endMs > startMs) {
        return { startMs: startMs, endMs: endMs };
      }
    }
    // 3. Last resort: data extent — do NOT add padding so axis stays tight.
    var allX = [];
    var charts = data && data.charts ? data.charts : [];
    charts.forEach(function (ch) {
      (ch.series || []).forEach(function (s) {
        (s.data || []).forEach(function (pt) {
          var x = pt.x != null ? pt.x : Array.isArray(pt) ? pt[0] : null;
          if (isFinite(x)) allX.push(x);
        });
      });
    });
    if (allX.length) {
      allX.sort(function (a, b) {
        return a - b;
      });
      return { startMs: allX[0], endMs: allX[allX.length - 1] };
    }
    return { startMs: undefined, endMs: undefined };
  }

  function waitForModalShown(modalEl) {
    return new Promise(function (resolve) {
      if (!modalEl) {
        resolve();
        return;
      }
      if (modalEl.classList.contains("show")) {
        resolve();
        return;
      }
      modalEl.addEventListener(
        "shown.bs.modal",
        function () {
          resolve();
        },
        { once: true },
      );
    });
  }

  function matchSeries(chartData, cfg) {
    var series = chartData.series || [];
    var dashOk = function (s) {
      return cfg.dash === "Dash"
        ? s.dashStyle === "Dash"
        : s.dashStyle !== "Dash";
    };
    // Prefer an exact matchName match (robust across SP / Right-PV pairs).
    var byName = series.find(function (s) {
      return (
        s &&
        s.name &&
        s.name.toLowerCase() === cfg.matchName.toLowerCase() &&
        dashOk(s)
      );
    });
    if (byName) return byName;
    // Fallbacks: first-word contains match, then index within chartKey+dash group.
    var firstWord = cfg.seriesName.split(" ")[0].toLowerCase();
    var byContains = series.find(function (s) {
      return (
        s && s.name && s.name.toLowerCase().includes(firstWord) && dashOk(s)
      );
    });
    if (byContains) return byContains;
    var group = SINGLE_REPORT_SERIES.filter(function (c) {
      return c.chartKey === cfg.chartKey && c.dash === cfg.dash;
    });
    var idx = group.indexOf(cfg);
    return series[idx];
  }

  /**
   * createSingleReport(config) -> instance
   * config:
   *   containerId, legendId, loadingId,
   *   excelBtnId, imgBtnId, printBtnId,
   *   modalId, titleId, subtitleId, emptyMessage
   */
  function createSingleReport(config) {
    var container = document.getElementById(config.containerId);
    var modalEl = document.getElementById(config.modalId);
    var state = { chart: null, seriesData: [], meta: {}, data: null };

    function $id(id) {
      return document.getElementById(id);
    }

    function setLoading(show) {
      var el = $id(config.loadingId);
      if (el) el.classList.toggle("d-none", !show);
    }

    function _mapPoint(pt) {
      return [pt.x != null ? pt.x : pt[0], pt.y != null ? pt.y : pt[1]];
    }

    function build(data, meta) {
      if (!container) return;
      var Highcharts = global.Highcharts;
      if (!Highcharts) return;

      state.data = data || null;
      state.meta = meta || state.meta || {};
      meta = state.meta;
      if (data && data.window && !meta.window) meta.window = data.window;

      if (state.chart) {
        try {
          state.chart.destroy();
        } catch (_) {}
        state.chart = null;
      }
      container.innerHTML = "";

      var chartMap = chartMapFromPayload(data && data.charts);
      var bounds = windowBounds(data, meta);

      var seriesData = [];
      SINGLE_REPORT_SERIES.forEach(function (cfg) {
        var chartData = chartMap[cfg.chartKey];
        if (!chartData) return;
        var src = matchSeries(chartData, cfg);
        if (!src || !src.data || !src.data.length) return;
        seriesData.push({
          name: cfg.seriesName,
          data: src.data.map(_mapPoint),
          color: cfg.color,
          dashStyle: cfg.dash,
          yAxis: cfg.yAxis,
          lineWidth: 1.5,
          marker: { enabled: false },
        });
      });

      // Alarms on the 5th axis (step, discrete).
      var alarmChart = chartMap["alarms"];
      var alarmSeries = (alarmChart && alarmChart.series) || [];
      alarmSeries.forEach(function (s, i) {
        if (!s.data || !s.data.length) return;
        seriesData.push({
          name: s.name,
          data: s.data.map(_mapPoint),
          color: ALARM_COLORS[i] || ALARM_COLORS[0],
          yAxis: 4,
          step: "left",
          lineWidth: 2,
          marker: { enabled: false },
          dashStyle: "Solid",
        });
      });

      state.seriesData = seriesData;

      if (!seriesData.length) {
        container.innerHTML =
          '<p class="chart-empty">' +
          (config.emptyMessage || "No data available") +
          "</p>";
        disableExport();
        return;
      }

      renderChart(seriesData, bounds, meta);
      buildLegend(data, seriesData, meta);
      enableExport();
    }

    function renderChart(seriesData, bounds, meta) {
      var modalBody =
        container.closest(".single-report-modal-body") || document.body;
      var chartH = Math.max(
        440,
        (modalBody.clientHeight || window.innerHeight * 0.72) - 180,
      );
      var theme = getChartTheme(modalEl);
      var textColor = theme.text;
      var gridColor = theme.grid;

      var yAxes = [
        {
          title: {
            text: "Temperature (°C)",
            style: { color: "#f5a623", fontSize: "10px" },
          },
          labels: { style: { color: "#f5a623", fontSize: "10px" } },
          gridLineColor: gridColor,
          opposite: false,
        },
        {
          title: {
            text: "CP (%)",
            style: { color: "#26d07c", fontSize: "10px" },
          },
          labels: { style: { color: "#26d07c", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: true,
          min: 0,
          max: 1.5,
        },
        {
          title: {
            text: "Oil Temp (°C)",
            style: { color: "#22d3ee", fontSize: "10px" },
          },
          labels: { style: { color: "#22d3ee", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: false,
        },
        {
          title: {
            text: "Speed (RPM)",
            style: { color: "#a78bfa", fontSize: "10px" },
          },
          labels: { style: { color: "#a78bfa", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: true,
        },
        {
          title: {
            text: "Alarm",
            style: { color: "#f87171", fontSize: "10px" },
          },
          labels: { style: { color: "#f87171", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: true,
          min: 0,
          max: 1,
          tickInterval: 1,
          visible: false,
        },
      ];

      var xAxis = {
        type: "datetime",
        ordinal: false,
        startOnTick: false,
        endOnTick: false,
        minPadding: 0,
        maxPadding: 0,
        labels: { style: { color: textColor, fontSize: "10px" } },
        gridLineColor: gridColor,
        lineColor: gridColor,
      };
      if (bounds.startMs != null) xAxis.min = bounds.startMs;
      if (bounds.endMs != null) xAxis.max = bounds.endMs;
      if (bounds.startMs != null && bounds.endMs != null) {
        xAxis.minRange = bounds.endMs - bounds.startMs;
      }

      state.chart = global.Highcharts.chart(container, {
        chart: {
          type: "line",
          backgroundColor: "transparent",
          height: chartH,
          spacing: [12, 16, 8, 8],
          events: {
            mouseOut: resetLegendValues,
          },
        },
        title: { text: null },
        credits: { enabled: false },
        exporting: { enabled: false },
        accessibility: { enabled: false },
        time: { timezoneOffset: IST_OFFSET_MIN },
        legend: {
          enabled: false,
        },
        xAxis: xAxis,
        yAxis: yAxes,
        tooltip: {
          shared: true,
          backgroundColor: theme.tooltipBg,
          style: { color: theme.tooltipText, fontSize: "11px" },
          formatter: function () {
            var points = this.points || [this];
            updateLegendValues(points);
            var chart = points[0].series.chart;
            return chart.tooltip.defaultFormatter.call(this, chart.tooltip);
          },
        },
        series: seriesData,
        plotOptions: {
          series: {
            states: { hover: { lineWidthPlus: 0 } },
          },
        },
      });
    }

    function updateLegendValues(points) {
      var el = $id(config.legendId);
      if (!el) return;
      el.querySelectorAll("[data-series-index]").forEach(function (label) {
        label.textContent = label.dataset.seriesName + " —";
      });
      points.forEach(function (point) {
        var label = el.querySelector(
          '[data-series-index="' + point.series.index + '"]',
        );
        if (!label) return;
        var numericValue = Number(point.y);
        label.textContent =
          label.dataset.seriesName +
          " " +
          (point.y != null && isFinite(numericValue)
            ? numericValue.toFixed(2)
            : "—");
      });
    }

    function resetLegendValues() {
      var el = $id(config.legendId);
      if (!el) return;
      el.querySelectorAll("[data-series-index]").forEach(function (label) {
        label.textContent =
          label.dataset.seriesName + " " + label.dataset.lastValue;
      });
    }

    function buildLegend(data, seriesData, meta) {
      var el = $id(config.legendId);
      if (!el) return;

      var win = (data && data.window) || meta.window || {};
      var table = document.createElement("table");
      table.className = "single-report-legend-table";

      var infoRow = table.insertRow();
      [
        "Charge: " + (meta.chargeno || "—"),
        "Machine: " + (meta.machine || "—"),
        "Window: " + (win.start || "—") + " → " + (win.end || "—") + " IST",
      ].forEach(function (text) {
        var td = infoRow.insertCell();
        td.className = "srlt-info";
        td.textContent = text;
      });

      var seriesRow = table.insertRow();
      var seriesCell = seriesRow.insertCell();
      seriesCell.colSpan = infoRow.cells.length;
      seriesCell.className = "srlt-series-wrap";
      var seriesGrid = document.createElement("div");
      seriesGrid.className = "srlt-series-grid";
      var columns = [];
      var columnByName = Object.create(null);

      seriesData.forEach(function (s, index) {
        var isSetpoint = /\sSP$/i.test(s.name);
        var groupName = s.name.replace(/\s+(?:PV|SP)$/i, "");
        if (columnByName[groupName] == null) {
          columnByName[groupName] = columns.length;
          columns.push(groupName);
        }

        var td = document.createElement("div");
        td.className = "srlt-series-cell";
        td.style.gridColumn = String(columnByName[groupName] + 1);
        td.style.gridRow = isSetpoint ? "1" : "2";
        td.style.setProperty("--series-color", s.color);

        var toggle = document.createElement("label");
        toggle.className = "srlt-toggle";
        var checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.className = "srlt-checkbox";
        checkbox.checked = true;
        checkbox.setAttribute("aria-label", "Show " + s.name);
        checkbox.addEventListener("change", function () {
          var chartSeries = state.chart && state.chart.series[index];
          if (chartSeries) chartSeries.setVisible(checkbox.checked);
        });

        var swatch = document.createElement("span");
        swatch.className =
          "srlt-swatch" + (s.dashStyle === "Dash" ? " srlt-swatch--dash" : "");
        swatch.style.borderTopColor = s.color;

        var label = document.createElement("span");
        label.className = "srlt-label";
        label.dataset.seriesIndex = String(index);
        label.dataset.seriesName = s.name;
        var last =
          s.data && s.data.length ? s.data[s.data.length - 1][1] : null;
        label.dataset.lastValue = last != null ? last.toFixed(2) : "—";
        label.textContent = s.name + " " + label.dataset.lastValue;

        toggle.appendChild(checkbox);
        toggle.appendChild(swatch);
        toggle.appendChild(label);
        td.appendChild(toggle);
        td.style.color = s.color;
        seriesGrid.appendChild(td);
      });

      seriesGrid.style.setProperty(
        "--srlt-column-count",
        String(columns.length),
      );
      seriesCell.appendChild(seriesGrid);

      el.innerHTML = "";
      el.appendChild(table);
    }

    function enableExport() {
      toggleBtn(config.excelBtnId, false);
      toggleBtn(config.imgBtnId, false);
    }
    function disableExport() {
      toggleBtn(config.excelBtnId, true);
      toggleBtn(config.imgBtnId, true);
    }
    function toggleBtn(id, disabled) {
      var btn = $id(id);
      if (!btn) return;
      if (disabled) btn.setAttribute("disabled", "");
      else btn.removeAttribute("disabled");
    }

    function setTitle(titleText, subtitleText) {
      var titleEl = $id(config.titleId);
      if (titleEl) titleEl.textContent = titleText;
      var subEl = $id(config.subtitleId);
      if (subEl) subEl.textContent = subtitleText || "";
    }

    function setMeta(meta) {
      state.meta = meta || state.meta || {};
    }

    function _exportFilename(ext) {
      var meta = state.meta || {};
      var charge = meta.chargeno ? "_" + meta.chargeno : "";
      var date = meta.startDate || "report";
      var prefix = meta.machine || "furnace";
      return prefix + "_single_report" + charge + "_" + date + "." + ext;
    }

    function downloadImage() {
      var btn = $id(config.imgBtnId);
      var resetBtn = function () {
        if (btn) {
          btn.removeAttribute("disabled");
          var label = config.imgBtnLabel || "Image";
          btn.innerHTML =
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" class="sr-btn-icon"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg> ' +
            label;
        }
      };

      if (!state.chart) {
        alert("No chart to export.");
        return;
      }
      if (btn) {
        btn.setAttribute("disabled", "");
        btn.textContent = "Capturing…";
      }

      try {
        var svgStr = state.chart.getSVG({
          chart: { backgroundColor: "#0b1220" },
        });
        var svg = svgStr;
        if (!svg.trim().startsWith("<?xml")) {
          svg = '<?xml version="1.0" encoding="UTF-8"?>\n' + svg;
        }
        if (!svg.includes('xmlns="http://www.w3.org/2000/svg"')) {
          svg = svg.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"');
        }
        svg = svg.replace(/<foreignObject[\s\S]*?<\/foreignObject>/gi, "");

        var svgBase64 = btoa(unescape(encodeURIComponent(svg)));
        var svgUrl = "data:image/svg+xml;base64," + svgBase64;

        var parser = new DOMParser();
        var svgDoc = parser.parseFromString(svg, "image/svg+xml");
        var svgEl = svgDoc.documentElement;
        var svgW = parseFloat(svgEl.getAttribute("width")) || 1200;
        var svgH = parseFloat(svgEl.getAttribute("height")) || 600;
        var scale = 2;

        var canvas = document.createElement("canvas");
        canvas.width = svgW * scale;
        canvas.height = svgH * scale;
        var ctx = canvas.getContext("2d");
        ctx.fillStyle = "#0b1220";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.scale(scale, scale);

        var img = new Image();
        img.onload = function () {
          ctx.drawImage(img, 0, 0);
          canvas.toBlob(function (blob) {
            if (!blob) {
              console.error("Canvas toBlob returned null");
              resetBtn();
              return;
            }
            var a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = _exportFilename("png");
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            setTimeout(function () {
              URL.revokeObjectURL(a.href);
            }, 5000);
            resetBtn();
          }, "image/png");
        };
        img.onerror = function (err) {
          console.error("SVG render failed:", err);
          resetBtn();
          alert("Image export failed — SVG could not be rendered.");
        };
        img.src = svgUrl;
      } catch (err) {
        console.error("Image export failed:", err);
        resetBtn();
        alert(
          "Image export failed: " + (err && err.message ? err.message : err),
        );
      }
    }

    function _build2MinGrid(startMs, endMs) {
      var STEP = 2 * 60 * 1000;
      var buckets = [];
      var MAX = 2000;
      var t = startMs;
      while (t <= endMs && buckets.length < MAX) {
        buckets.push(t);
        t += STEP;
      }
      return buckets;
    }

    function _carryForward(seriesPoints, buckets) {
      var out = new Array(buckets.length).fill(null);
      if (!seriesPoints || !seriesPoints.length) return out;
      var sorted = seriesPoints.slice().sort(function (a, b) {
        return a[0] - b[0];
      });
      var idx = 0;
      var latest = null;
      for (var i = 0; i < buckets.length; i++) {
        var bucket = buckets[i];
        while (idx < sorted.length && sorted[idx][0] <= bucket) {
          latest = sorted[idx][1];
          idx++;
        }
        out[i] = latest;
      }
      return out;
    }

    /* Extract ALL raw tag series from state.data.charts for Excel export.
       Chart only renders named series (Temp PV, CP PV, etc.), but the API
       payload contains every tag (SP5-SP19, SQF3_AGIT_SPEED_PV, etc.).
       This pulls all of them so no column is empty. */
    function _allRawSeriesForExcel() {
      var data = state.data;
      if (!data || !data.charts) return [];
      var seen = {};
      var all = [];
      (data.charts || []).forEach(function (chart) {
        (chart.series || []).forEach(function (s) {
          var key = (s.name || chart.key || "").toString().trim();
          if (!key || seen[key]) return;
          seen[key] = true;
          var pts = (s.data || [])
            .map(function (pt) {
              var x = pt.x != null ? pt.x : Array.isArray(pt) ? pt[0] : null;
              var y = pt.y != null ? pt.y : Array.isArray(pt) ? pt[1] : null;
              return [x, y];
            })
            .filter(function (pt) {
              return pt[0] != null;
            });
          all.push({ name: key, data: pts });
        });
      });
      all.sort(function (a, b) {
        return a.name < b.name ? -1 : a.name > b.name ? 1 : 0;
      });
      return all;
    }

    function downloadExcel() {
      var XLSX = global.XLSX;
      if (!XLSX) {
        alert("Excel library not loaded.");
        return;
      }

      var meta = state.meta || {};

      /* Prefer raw payload series (has every tag); fallback to chart series. */
      var rawSeries = _allRawSeriesForExcel();
      var seriesData = rawSeries.length ? rawSeries : state.seriesData;

      if (!seriesData.length) {
        alert("No data to export.");
        return;
      }

      /* Window bounds from meta/data. */
      var bounds = windowBounds(state.data, meta);
      var startMs = bounds.startMs;
      var endMs = bounds.endMs;

      if (!isFinite(startMs) || !isFinite(endMs)) {
        var allPts = [];
        seriesData.forEach(function (s) {
          s.data.forEach(function (pt) {
            allPts.push(pt[0]);
          });
        });
        if (allPts.length) {
          allPts.sort(function (a, b) {
            return a - b;
          });
          startMs = allPts[0];
          endMs = allPts[allPts.length - 1];
        }
      }

      var buckets =
        isFinite(startMs) && isFinite(endMs)
          ? _build2MinGrid(startMs, endMs)
          : [];

      var seriesNames = seriesData.map(function (s) {
        return s.name;
      });

      var gridMap = {};
      seriesData.forEach(function (s) {
        gridMap[s.name] = _carryForward(s.data, buckets);
      });

      /* Sheet 1: Report Info */
      var win = (meta && meta.window) || {};
      var infoRows = [
        ["Furnace Single Report"],
        [],
        ["Machine", meta.machine || "—"],
        ["Charge No", meta.chargeno || "—"],
        ["Start Date", meta.startDate || "—"],
        ["End Date", meta.endDate || "—"],
        ["From (IST)", meta.timeFrom || "—"],
        ["To (IST)", meta.timeTo || "—"],
        ["Window Start", win.start || "—"],
        ["Window End", win.end || "—"],
        [],
        [
          "Generated",
          new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) +
            " IST",
        ],
      ];
      var wsInfo = XLSX.utils.aoa_to_sheet(infoRows);
      wsInfo["!cols"] = [{ wch: 18 }, { wch: 30 }];

      /* Sheet 2: 2-Min Telemetry Grid */
      var header = ["Timestamp (IST)", "Date", "Time"].concat(seriesNames);
      var dataRows = buckets.map(function (ts, i) {
        var dt = new Date(ts);
        var istStr = dt.toLocaleString("en-IN", {
          timeZone: "Asia/Kolkata",
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: false,
        });
        var datePart = dt.toLocaleDateString("en-CA", {
          timeZone: "Asia/Kolkata",
        });
        var timePart = dt.toLocaleTimeString("en-GB", {
          timeZone: "Asia/Kolkata",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: false,
        });
        var vals = seriesNames.map(function (name) {
          var v = gridMap[name] && gridMap[name][i];
          return v != null ? Math.round(v * 1000) / 1000 : "";
        });
        return [istStr, datePart, timePart].concat(vals);
      });

      var wsData = XLSX.utils.aoa_to_sheet([header].concat(dataRows));
      var colWidths = [{ wch: 22 }, { wch: 12 }, { wch: 10 }];
      seriesNames.forEach(function () {
        colWidths.push({ wch: 14 });
      });
      wsData["!cols"] = colWidths;
      wsData["!freeze"] = { xSplit: 0, ySplit: 1 };

      var wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, wsInfo, "Report Info");
      XLSX.utils.book_append_sheet(wb, wsData, "2 Min Telemetry");
      XLSX.writeFile(wb, _exportFilename("xlsx"));
    }

    function destroy() {
      if (state.chart) {
        try {
          state.chart.destroy();
        } catch (_) {}
        state.chart = null;
      }
      state.seriesData = [];
      state.meta = {};
      state.data = null;
      var c = $id(config.containerId);
      if (c) c.innerHTML = "";
      var l = $id(config.legendId);
      if (l) l.innerHTML = "";
      disableExport();
    }

    return {
      build: build,
      buildChart: build,
      setLoading: setLoading,
      setTitle: setTitle,
      setMeta: setMeta,
      downloadImage: downloadImage,
      downloadExcel: downloadExcel,
      destroy: destroy,
      reload: function () {
        if (state.data) build(state.data, state.meta);
      },
      state: state,
    };
  }

  global.SingleReportChart = {
    create: createSingleReport,
    SINGLE_REPORT_SERIES: SINGLE_REPORT_SERIES,
    CHART_COLORS: CHART_COLORS,
    chartMapFromPayload: chartMapFromPayload,
    windowBounds: windowBounds,
    waitForModalShown: waitForModalShown,
    getChartTheme: getChartTheme,
  };
})(typeof window !== "undefined" ? window : this);
