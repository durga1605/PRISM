/**
 * Shared Single-Report chart renderer.
 *
 * Renders every furnace channel (Temp, CP, Oil, Agitator, RPM, Alarms) on one
 * combined multi-axis Highcharts chart, plus Excel / PNG / Print exports.
 *
 * Consumed by:
 *   - Furnace/furnace_trend_dashboard.js  (trend-dashboard "Single Report" modal)
 *   - Furnace/charge_analysis.js          (charge row "Charge Single Report" modal)
 *
 * Expected `payload` shape (same as the furnace trend dashboard data API):
 *   { window: { start, end, start_ms, end_ms }, charts: [ { key, title, unit, series: [{name,data,color,dashStyle}] } ] }
 */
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

  // key, label, yAxis (0=temp, 1=cp, 2=oil, 3=speed), color, dash, matchName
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
    var isDark = !(modalEl && modalEl.classList && modalEl.classList.contains("theme-light"));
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

  function windowBounds(data) {
    var startMs = Number(data && data.window && data.window.start_ms);
    var endMs = Number(data && data.window && data.window.end_ms);
    if (isFinite(startMs) && isFinite(endMs) && endMs > startMs) {
      return { startMs: startMs, endMs: endMs };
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
      return cfg.dash === "Dash" ? s.dashStyle === "Dash" : s.dashStyle !== "Dash";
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
      return s && s.name && s.name.toLowerCase().includes(firstWord) && dashOk(s);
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
      var bounds = windowBounds(data);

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
          '<p class="chart-empty" style="padding:3rem;text-align:center;">' +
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
      var modalBody = container.closest(".single-report-modal-body") || document.body;
      var chartH = Math.max(
        440,
        (modalBody.clientHeight || window.innerHeight * 0.72) - 180,
      );
      var theme = getChartTheme(modalEl);
      var textColor = theme.text;
      var gridColor = theme.grid;

      var yAxes = [
        {
          title: { text: "Temperature (°C)", style: { color: "#f5a623", fontSize: "10px" } },
          labels: { style: { color: "#f5a623", fontSize: "10px" } },
          gridLineColor: gridColor,
          opposite: false,
        },
        {
          title: { text: "CP (%)", style: { color: "#26d07c", fontSize: "10px" } },
          labels: { style: { color: "#26d07c", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: true,
          min: 0,
          max: 1.5,
        },
        {
          title: { text: "Oil Temp (°C)", style: { color: "#22d3ee", fontSize: "10px" } },
          labels: { style: { color: "#22d3ee", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: false,
        },
        {
          title: { text: "Speed (RPM)", style: { color: "#a78bfa", fontSize: "10px" } },
          labels: { style: { color: "#a78bfa", fontSize: "10px" } },
          gridLineWidth: 0,
          opposite: true,
        },
        {
          title: { text: "Alarm", style: { color: "#f87171", fontSize: "10px" } },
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
        labels: { style: { color: textColor, fontSize: "10px" } },
        gridLineColor: gridColor,
        lineColor: gridColor,
      };
      if (bounds.startMs != null) xAxis.min = bounds.startMs;
      if (bounds.endMs != null) xAxis.max = bounds.endMs;

      state.chart = global.Highcharts.chart(container, {
        chart: {
          type: "line",
          backgroundColor: "transparent",
          height: chartH,
          spacing: [12, 16, 8, 8],
        },
        title: { text: null },
        credits: { enabled: false },
        exporting: { enabled: false },
        accessibility: { enabled: true },
        time: { timezoneOffset: IST_OFFSET_MIN },
        legend: {
          enabled: true,
          itemStyle: { color: textColor, fontSize: "10px", fontWeight: "normal" },
          layout: "horizontal",
          align: "center",
          verticalAlign: "bottom",
        },
        xAxis: xAxis,
        yAxis: yAxes,
        tooltip: {
          shared: true,
          backgroundColor: theme.tooltipBg,
          style: { color: theme.tooltipText, fontSize: "11px" },
        },
        series: seriesData,
        plotOptions: { series: { states: { hover: { lineWidthPlus: 0 } } } },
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
      seriesData.forEach(function (s) {
        var td = seriesRow.insertCell();
        td.className = "srlt-series-cell";
        td.style.setProperty("--series-color", s.color);

        var swatch = document.createElement("span");
        swatch.className = "srlt-swatch" + (s.dashStyle === "Dash" ? " srlt-swatch--dash" : "");
        swatch.style.borderTopColor = s.color;

        var label = document.createElement("span");
        label.className = "srlt-label";
        var last = s.data && s.data.length ? s.data[s.data.length - 1][1] : null;
        label.textContent = s.name + (last != null ? " " + last.toFixed(2) : "");

        td.appendChild(swatch);
        td.appendChild(label);
        td.style.color = s.color;
      });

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
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" style="margin-right:4px;vertical-align:-1px"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg> ' +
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
        var svgStr = state.chart.getSVG({ chart: { backgroundColor: "#0b1220" } });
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
        alert("Image export failed: " + (err && err.message ? err.message : err));
      }
    }

    function downloadExcel() {
      if (!state.seriesData.length) return;
      var XLSX = global.XLSX;
      if (!XLSX) {
        alert("Excel library not loaded. Check your internet connection.");
        return;
      }

      var meta = state.meta || {};
      var seriesData = state.seriesData;

      var allTsSet = new Set();
      seriesData.forEach(function (s) {
        s.data.forEach(function (pt) {
          allTsSet.add(pt[0]);
        });
      });
      var allTs = Array.from(allTsSet).sort(function (a, b) {
        return a - b;
      });

      var seriesNames = seriesData.map(function (s) {
        return s.name;
      });
      var seriesMap = {};
      seriesData.forEach(function (s) {
        seriesMap[s.name] = new Map(s.data.map(function (pt) {
          return [pt[0], pt[1]];
        }));
      });

      // Sheet 1: Report Info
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
        ["Generated", new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" }) + " IST"],
      ];
      var wsInfo = XLSX.utils.aoa_to_sheet(infoRows);
      wsInfo["!cols"] = [{ wch: 18 }, { wch: 30 }];

      // Sheet 2: Time-series data
      var header = ["Timestamp (IST)", "Date", "Time"].concat(seriesNames);
      var dataRows = allTs.map(function (ts) {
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
        var datePart = dt.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
        var timePart = dt.toLocaleTimeString("en-GB", {
          timeZone: "Asia/Kolkata",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
          hour12: false,
        });
        var vals = seriesNames.map(function (name) {
          var v = seriesMap[name] && seriesMap[name].get(ts);
          return v != null ? Math.round(v * 1000) / 1000 : "";
        });
        return [istStr, datePart, timePart].concat(vals);
      });

      var wsData = XLSX.utils.aoa_to_sheet([header].concat(dataRows));
      var headerRange = XLSX.utils.decode_range(wsData["!ref"] || "A1");
      for (var c = headerRange.s.c; c <= headerRange.e.c; c++) {
        var addr = XLSX.utils.encode_cell({ r: 0, c: c });
        if (!wsData[addr]) continue;
        wsData[addr].s = { font: { bold: true }, fill: { fgColor: { rgb: "1A2230" } } };
      }

      var colWidths = [{ wch: 22 }, { wch: 12 }, { wch: 10 }];
      seriesNames.forEach(function () {
        colWidths.push({ wch: 14 });
      });
      wsData["!cols"] = colWidths;
      wsData["!freeze"] = { xSplit: 0, ySplit: 1 };

      var wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, wsInfo, "Report Info");
      XLSX.utils.book_append_sheet(wb, wsData, "Time Series Data");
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
