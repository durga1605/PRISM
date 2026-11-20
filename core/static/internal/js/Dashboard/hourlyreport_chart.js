(function () {
  "use strict";

  const chartElement = document.getElementById("hourlyChart");
  const emptyState = document.getElementById("hourlyChartEmpty");
  const exportButtons = document.querySelectorAll("[data-hourly-chart-export]");
  const machineSelect = document.getElementById("hourlyChartMachine");
  const applyFiltersButton = document.getElementById("hourlyChartApplyFilters");
  const dateInput = document.getElementById("hourlyChartDate");
  const shiftSelect = document.getElementById("hourlyChartShift");
  const partSelect = document.getElementById("hourlyChartPart");
  const partNotice = document.getElementById("hourlyChartPartNotice");
  const loading = document.getElementById("hourlyChartLoading");
  const error = document.getElementById("hourlyChartError");
  const summaryMachines = document.getElementById("hourlySummaryMachines");
  const summaryProduction = document.getElementById("hourlySummaryProduction");
  const summaryAverage = document.getElementById("hourlySummaryAverage");
  const summaryPeriod = document.getElementById("hourlySummaryPeriod");
  const meta = document.getElementById("hourly-meta")?.dataset || {};
  const chartUrl = meta.urlHourlyChart || "";
  let chart = null;
  let activeController = null;
  let activeRequestKey = "";
  let lastRenderedFilterKey = "";
  let lastRenderedAt = 0;
  const FILTER_CACHE_TTL_MS = 30000;
  const machineChartColors = [
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#55a8ff"],
        [1, "#1761df"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#ffbd4a"],
        [1, "#f07818"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#48dc91"],
        [1, "#0b9a62"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#bd83ff"],
        [1, "#773fd0"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#ff83b5"],
        [1, "#df347c"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#45d9e8"],
        [1, "#078aa8"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#ff9271"],
        [1, "#e34d3d"],
      ],
    },
    {
      linearGradient: { x1: 0, y1: 0, x2: 0, y2: 1 },
      stops: [
        [0, "#8198ff"],
        [1, "#4957c8"],
      ],
    },
  ];
  let exportInProgress = false;
  let machineSlimSelect = null;
  let shiftSlimSelect = null;
  let partSlimSelect = null;
  let shiftOptionsLoaded = false;
  let filterOptionsLoaded = false;
  const programmaticFilters = new Set();
  const programmaticFilterVersions = {};
  const lastFilterValues = {
    machine: machineSelect?.multiple
      ? getSelectedValues(machineSelect)
      : machineSelect?.value || "",
    shift: shiftSelect?.value || "",
    part: partSelect?.value || "",
  };

  if (machineSelect && window.SlimSelect) {
    machineSlimSelect = new window.SlimSelect({
      select: machineSelect,
      settings: {
        showSearch: true,
        closeOnSelect: false,
        placeholderText: "Select machine(s)",
      },
      events: {
        afterChange: function () {
          if (!programmaticFilters.has("machine")) {
            handleFilterChange("machine", machineSelect);
          }
        },
      },
    });
  }

  if (shiftSelect && window.SlimSelect) {
    shiftSlimSelect = new window.SlimSelect({
      select: shiftSelect,
      settings: {
        showSearch: true,
        placeholderText: "Select Shift",
      },
      events: {
        afterChange: function () {
          if (!programmaticFilters.has("shift")) {
            handleFilterChange("shift", shiftSelect);
          }
        },
      },
    });
  }

  if (partSelect && window.SlimSelect) {
    partSlimSelect = new window.SlimSelect({
      select: partSelect,
      events: {
        afterChange: function () {
          if (!programmaticFilters.has("part")) {
            handleFilterChange("part", partSelect);
          }
        },
      },
    });
  }

  function setSelectData(
    select,
    slimSelect,
    options,
    selectedValue,
    filterName,
  ) {
    const requestedValues = Array.isArray(selectedValue)
      ? selectedValue
      : selectedValue
        ? [selectedValue]
        : [];
    const availableValues = new Set(
      options.map(function (option) {
        return option.value;
      }),
    );
    const matchingValues = requestedValues.filter(function (value) {
      return availableValues.has(value);
    });
    const value = select.multiple
      ? matchingValues.length
        ? matchingValues
        : options[0]?.value
          ? [options[0].value]
          : []
      : matchingValues[0] || options[0]?.value || "";

    if (filterName) {
      programmaticFilters.add(filterName);
      programmaticFilterVersions[filterName] =
        (programmaticFilterVersions[filterName] || 0) + 1;
    }
    const updateVersion = filterName
      ? programmaticFilterVersions[filterName]
      : null;
    try {
      if (slimSelect) {
        slimSelect.setData(options);
        slimSelect.setSelected(value, false);
      } else {
        select.replaceChildren();
        options.forEach(function (option) {
          const element = document.createElement("option");
          element.value = option.value;
          element.textContent = option.text;
          select.appendChild(element);
        });
        select.value = value;
      }
    } finally {
      if (filterName) {
        window.setTimeout(function () {
          if (programmaticFilterVersions[filterName] === updateVersion) {
            programmaticFilters.delete(filterName);
          }
        }, 0);
      }
    }

    if (filterName) {
      lastFilterValues[filterName] = select.multiple
        ? getSelectedValues(select)
        : select.value;
    }
  }

  function getSelectedValues(select) {
    return Array.from(select.selectedOptions).map(function (option) {
      return option.value;
    });
  }

  function getFilterKey() {
    return JSON.stringify([
      dateInput?.value || "",
      shiftSelect?.value || "fullday",
      partSelect?.value || "",
      machineSelect ? getSelectedValues(machineSelect) : [],
    ]);
  }

  function setLoading(isLoading) {
    if (loading) {
      loading.classList.toggle("d-none", !isLoading);
    }
  }

  function setExportLoading(isLoading) {
    exportInProgress = isLoading;
    exportButtons.forEach(function (button) {
      button.disabled = isLoading;
    });
  }

  function updateSummary(data) {
    const total = Number(data.total_count) || 0;
    const machineCount = Array.isArray(data.machines)
      ? data.machines.length
      : 0;
    const intervals = Array.isArray(data.time_intervals)
      ? data.time_intervals.length
      : (data.categories || []).length;
    const average = intervals ? Math.round(total / intervals) : 0;
    const date = data.date || dateInput?.value || "—";
    const shift =
      shiftSelect?.selectedOptions?.[0]?.textContent?.trim() || "Full Day";

    if (summaryMachines) {
      summaryMachines.textContent = machineCount.toLocaleString();
    }
    if (summaryProduction) {
      summaryProduction.textContent = total.toLocaleString();
    }
    if (summaryAverage) {
      summaryAverage.textContent = average.toLocaleString();
    }
    if (summaryPeriod) {
      summaryPeriod.textContent = date + " (" + shift + ")";
    }
  }

  function showError(message) {
    if (error) {
      error.textContent = message || "";
      error.classList.toggle("d-none", !message);
    }
  }

  function updateShiftOptions(options) {
    const selected = shiftSelect.value;
    const normalized = options.map(function (option) {
      return {
        value: String(option.value),
        text: option.text,
      };
    });
    setSelectData(shiftSelect, shiftSlimSelect, normalized, selected, "shift");
  }

  function createChart() {
    if (chart) {
      chart.reflow();
      return;
    }

    if (!window.Highcharts) {
      if (emptyState) {
        emptyState.textContent = "The chart library is unavailable.";
      }
      console.error(
        "Hourly chart could not be created: Highcharts is unavailable.",
      );
      return;
    }

    chart = window.Highcharts.chart(chartElement, {
      chart: {
        type: "column",
        backgroundColor: "transparent",
        height: 380,
        reflow: true,
        style: {
          fontFamily: "inherit",
        },
        events: {
          render: function () {
            const hasData = this.series.some(function (series) {
              return (
                series.options.custom?.hourlyMachineSeries &&
                series.points.some(function (point) {
                  return (
                    typeof point.y === "number" &&
                    Number.isFinite(point.y) &&
                    point.y > 0
                  );
                })
              );
            });

            if (emptyState) {
              emptyState.classList.toggle("d-none", hasData);
            }
          },
        },
      },
      title: {
        text: null,
      },
      xAxis: {
        categories: [],
        title: {
          text: "Hours",
          style: {
            color: "#6c757d",
            fontWeight: "600",
          },
        },
        labels: {
          style: {
            color: "#6c757d",
            fontSize: "12px",
          },
        },
        lineColor: "#dee2e6",
        tickColor: "#dee2e6",
      },
      yAxis: [
        {
          min: 0,
          allowDecimals: false,
          title: {
            text: "Units Produced",
            style: {
              color: "#6c757d",
              fontWeight: "600",
            },
          },
          labels: {
            style: {
              color: "#6c757d",
              fontSize: "12px",
            },
          },
          gridLineColor: "#e5e7eb",
          gridLineWidth: 1,
        },
        {
          min: 0,
          allowDecimals: false,
          opposite: true,
          title: {
            text: "Operators",
            style: {
              color: "#6c757d",
              fontWeight: "600",
            },
          },
          labels: {
            style: {
              color: "#6c757d",
              fontSize: "12px",
            },
          },
          gridLineWidth: 0,
          visible: false,
        },
      ],
      legend: {
        enabled: true,
        align: "center",
        verticalAlign: "bottom",
        itemStyle: {
          color: "#334155",
          fontSize: "12px",
          fontWeight: "500",
        },
        symbolRadius: 3,
      },
      tooltip: {
        enabled: false,
      },
      plotOptions: {
        column: {
          borderWidth: 0,
          grouping: true,
          groupPadding: 0.12,
          pointPadding: 0.04,
        },
      },
      series: [],
      exporting: {
        enabled: true,
        buttons: {
          contextButton: {
            align: "right",
            verticalAlign: "top",
          },
        },
      },
      credits: {
        enabled: false,
      },
      accessibility: {
        enabled: false,
      },
      responsive: {
        rules: [
          {
            condition: {
              maxWidth: 575,
            },
            chartOptions: {
              chart: {
                height: 320,
              },
              xAxis: {
                labels: {
                  style: {
                    fontSize: "10px",
                  },
                },
              },
            },
          },
        ],
      },
    });
  }

  async function loadChart(changedFilter) {
    if (!chart || !machineSelect || !dateInput || !shiftSelect || !partSelect) {
      return;
    }

    if (!chartUrl) {
      showError("Hourly chart data URL is unavailable.");
      return;
    }

    const requestKey = getFilterKey();
    if (
      requestKey === activeRequestKey ||
      (requestKey === lastRenderedFilterKey &&
        Date.now() - lastRenderedAt < FILTER_CACHE_TTL_MS)
    ) {
      return;
    }

    if (activeController) {
      activeController.abort();
    }

    const controller = new AbortController();
    activeController = controller;
    activeRequestKey = requestKey;
    let timedOut = false;
    const timeoutId = window.setTimeout(function () {
      timedOut = true;
      controller.abort();
    }, 30000);
    const params = new URLSearchParams({
      date: dateInput.value,
      shift: shiftSelect.value || "fullday",
    });
    getSelectedValues(machineSelect).forEach(function (machine) {
      params.append("machine", machine);
    });
    if (partSelect.value) {
      params.set("part_number", partSelect.value);
    }
    if (changedFilter) {
      params.set("changed_filter", changedFilter);
    } else if (filterOptionsLoaded) {
      params.set("changed_filter", "tab");
    }

    showError("");
    setLoading(true);

    try {
      const response = await fetch(chartUrl + "?" + params.toString(), {
        credentials: "same-origin",
        cache: "no-store",
        signal: controller.signal,
        headers: {
          Accept: "application/json",
        },
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "Failed to load hourly chart.");
      }
      if (controller.signal.aborted || activeController !== controller) {
        return;
      }

      if (!shiftOptionsLoaded && Array.isArray(data.shift_options)) {
        updateShiftOptions(data.shift_options);
        shiftOptionsLoaded = true;
      }
      if (Array.isArray(data.part_numbers)) {
        filterOptionsLoaded = true;
        const parts = data.part_numbers.map(function (part) {
          return { text: part, value: part };
        });
        setSelectData(
          partSelect,
          partSlimSelect,
          [{ text: "All Part Numbers", value: "" }, ...parts],
          data.part_number || "",
          "part",
        );
        if (partNotice) {
          partNotice.textContent = data.part_filter_message || "";
        }
      }
      if (Array.isArray(data.machine_options)) {
        const machines = data.machine_options.map(function (name) {
          return { text: name, value: name };
        });
        const requestedMachines = Array.isArray(data.machines)
          ? data.machines
          : [];
        setSelectData(
          machineSelect,
          machineSlimSelect,
          machines.length
            ? machines
            : [
                {
                  text: "No machines available",
                  value: "",
                  disabled: true,
                },
              ],
          requestedMachines.length
            ? requestedMachines
            : machines.map(function (machine) {
                return machine.value;
              }),
          "machine",
        );
        if (!requestedMachines.length && machines.length) {
          window.setTimeout(function () {
            loadChart("filter");
          }, 0);
          return;
        }
      }

      chart.xAxis[0].setCategories(data.categories || [], false);
      chart.series
        .filter(function (series) {
          return series.options.custom?.hourlyMachineSeries;
        })
        .forEach(function (series) {
          series.remove(false);
        });
      Object.entries(data.machine_values || {}).forEach(function (
        [machine, values],
        index,
      ) {
        chart.addSeries(
          {
            name: machine,
            type: "column",
            yAxis: 0,
            color: machineChartColors[index % machineChartColors.length],
            data: values,
            dataLabels: {
              enabled: true,
              allowOverlap: false,
              formatter: function () {
                return typeof this.y === "number" &&
                  Number.isFinite(this.y) &&
                  this.y > 0
                  ? String(this.y)
                  : null;
              },
              style: {
                color: "#334155",
                fontSize: "10px",
                fontWeight: "600",
                textOutline: "2px #ffffff",
              },
            },
            custom: {
              hourlyMachineSeries: true,
            },
          },
          false,
        );
      });

      if (data.operator_data_available && data.operators?.length) {
        chart.yAxis[1].update({ visible: true }, false);
        const operatorSeries = chart.series.find(function (series) {
          return series.options.id === "hourly-operators";
        });
        if (!operatorSeries) {
          chart.addSeries(
            {
              id: "hourly-operators",
              name: "Active Operators",
              type: "line",
              yAxis: 1,
              color: "#198754",
              marker: {
                enabled: true,
                symbol: "circle",
              },
              dataLabels: {
                enabled: true,
                format: "{y}",
                style: {
                  color: "#198754",
                  textOutline: "none",
                },
              },
              data: data.operators,
            },
            false,
          );
        } else {
          operatorSeries.setData(data.operators, false);
        }
      } else {
        const operatorSeries = chart.series.find(function (series) {
          return series.options.id === "hourly-operators";
        });
        if (operatorSeries) {
          operatorSeries.remove(false);
        }
        chart.yAxis[1].update({ visible: false }, false);
      }
      updateSummary(data);
      chart.redraw(false);
      lastRenderedFilterKey = getFilterKey();
      lastRenderedAt = Date.now();
    } catch (requestError) {
      if (activeController === controller) {
        if (requestError.name === "AbortError" && timedOut) {
          showError("Hourly chart request timed out. Please try again.");
        } else if (requestError.name !== "AbortError") {
          console.error("Hourly chart loading failed:", requestError);
          showError(requestError.message || "Failed to load hourly chart.");
        }
      }
    } finally {
      window.clearTimeout(timeoutId);
      if (activeController === controller) {
        activeController = null;
        activeRequestKey = "";
        setLoading(false);
      }
    }
  }

  async function fetchChartExportData(filters) {
    const params = new URLSearchParams({
      date: filters.date,
      shift: filters.shift || "fullday",
      changed_filter: "filter",
    });
    filters.machines.forEach(function (machine) {
      params.append("machine", machine);
    });
    if (filters.partNumber) {
      params.set("part_number", filters.partNumber);
    }

    const controller = new AbortController();
    const timeoutId = window.setTimeout(function () {
      controller.abort();
    }, 30000);
    let data;
    try {
      const response = await fetch(chartUrl + "?" + params.toString(), {
        credentials: "same-origin",
        cache: "no-store",
        signal: controller.signal,
        headers: {
          Accept: "application/json",
        },
      });
      data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || "Failed to load hourly chart data.");
      }
    } catch (requestError) {
      if (requestError.name === "AbortError") {
        throw new Error("Hourly chart PDF data request timed out.");
      }
      throw requestError;
    } finally {
      window.clearTimeout(timeoutId);
    }
    if (
      !Array.isArray(data.machines) ||
      filters.machines.some(function (machine) {
        return !data.machines.includes(machine);
      })
    ) {
      throw new Error("The chart response did not match selected machines.");
    }
    if (data.date !== filters.date) {
      throw new Error(
        "The chart response date did not match the selected date.",
      );
    }
    if (data.part_number !== filters.partNumber) {
      throw new Error(
        "The selected part number is no longer available. " +
          "Refresh the chart and try again.",
      );
    }
    if (
      !Array.isArray(data.time_intervals) ||
      !Array.isArray(data.categories) ||
      !Array.isArray(data.values) ||
      !data.machine_values ||
      typeof data.machine_values !== "object"
    ) {
      throw new Error("Hourly chart response is missing interval data.");
    }
    filters.machines.forEach(function (machine) {
      if (
        !Array.isArray(data.machine_values[machine]) ||
        data.machine_values[machine].length !== data.time_intervals.length
      ) {
        throw new Error(
          "Hourly chart response is missing production data for " +
            machine +
            ".",
        );
      }
    });
    return data;
  }

  function buildExportTable(filters, chartData) {
    const intervals = chartData.time_intervals;
    let hasProduction = false;
    const hourlyTotals = intervals.map(function () {
      return 0;
    });
    const body = filters.machines.map(function (machine) {
      const valuesByInterval = chartData.machine_values[machine].map(
        function (rawValue, index) {
          const value = Number(rawValue);
          if (!Number.isFinite(value) || value < 0) {
            throw new Error(
              "Invalid production quantity returned for " + machine + ".",
            );
          }
          hasProduction = hasProduction || value > 0;
          hourlyTotals[index] += value;
          return value;
        },
      );
      const actualQuantity = valuesByInterval.reduce(function (total, value) {
        return total + value;
      }, 0);

      return [
        machine,
        filters.shiftLabel,
        filters.partNumber,
        "",
        ...valuesByInterval,
        "",
        actualQuantity,
        "",
      ];
    });
    if (!hasProduction) {
      throw new Error(
        "No production data is available for the selected filters.",
      );
    }
    const actualTotal = hourlyTotals.reduce(function (total, value) {
      return total + value;
    }, 0);
    body.push(["TOTAL", "", "", "", ...hourlyTotals, "", actualTotal, ""]);
    return {
      headers: [
        "Machine name",
        "Shift",
        "Part number",
        "Hourly target",
        ...intervals,
        "Planned qty.",
        "Actual qty.",
        "Gap %",
      ],
      body: body,
    };
  }

  async function loadLogoData(url) {
    if (!url) {
      return null;
    }

    const response = await fetch(url, { credentials: "same-origin" });
    if (!response.ok) {
      throw new Error("Unable to load report logo: " + url);
    }
    const blob = await response.blob();
    return new Promise(function (resolve, reject) {
      const reader = new FileReader();
      reader.onload = function () {
        resolve(reader.result);
      };
      reader.onerror = function () {
        reject(new Error("Unable to read report logo: " + url));
      };
      reader.readAsDataURL(blob);
    });
  }

  async function exportChartPdf(filters) {
    if (!filters.machines.length) {
      showError("Select at least one machine before exporting the PDF.");
      return;
    }
    if (!filters.partNumber) {
      showError("Select a part number before exporting the PDF.");
      return;
    }
    if (!chartUrl) {
      showError("Hourly chart data URL is unavailable.");
      return;
    }
    if (typeof window.jspdf?.jsPDF !== "function") {
      showError("PDF export unavailable. Missing jsPDF library.");
      return;
    }

    if (exportInProgress) {
      return;
    }
    setExportLoading(true);
    showError("");
    try {
      const chartData = await fetchChartExportData(filters);
      const intervals = chartData.time_intervals;
      const exportTable = buildExportTable(filters, chartData);

      const { jsPDF } = window.jspdf;
      const doc = new jsPDF({
        orientation: "landscape",
        unit: "pt",
        format: "a3",
      });
      if (typeof doc.autoTable !== "function") {
        throw new Error("PDF table library is unavailable.");
      }

      const body = exportTable.body;
      const headers = exportTable.headers;
      const pageWidth = doc.internal.pageSize.getWidth();
      const pageHeight = doc.internal.pageSize.getHeight();
      const margin = 18;
      const fixedWidths = {
        0: 78,
        1: 66,
        2: 76,
        3: 50,
        [4 + intervals.length]: 58,
        [5 + intervals.length]: 58,
        [6 + intervals.length]: 42,
      };
      const fixedWidthTotal = Object.keys(fixedWidths).reduce(function (
        total,
        index,
      ) {
        return total + fixedWidths[index];
      }, 0);
      const intervalWidth = intervals.length
        ? Math.max(
            24,
            Math.min(
              44,
              (pageWidth - margin * 2 - fixedWidthTotal) / intervals.length,
            ),
          )
        : 0;
      const selectedShift = filters.shiftLabel;
      const generatedAt = new Date().toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
      });
      const logoUrls = [meta.logoLeft || "", meta.logoRight || ""];
      const logoData = await Promise.all(
        logoUrls.map(function (url) {
          return loadLogoData(url).catch(function (logoError) {
            console.warn(logoError.message);
            return null;
          });
        }),
      );
      const logoWidth = 62;
      const logoHeight = 24;
      const headerBottom = 70;
      const fixedColumnStyles = Object.fromEntries(
        Object.entries(fixedWidths).map(function ([index, width]) {
          return [index, { cellWidth: width }];
        }),
      );

      function drawPageHeader() {
        if (logoData[0]) {
          doc.addImage(logoData[0], "PNG", margin, 12, logoWidth, logoHeight);
        }
        if (logoData[1]) {
          doc.addImage(
            logoData[1],
            "PNG",
            pageWidth - margin - logoWidth,
            12,
            logoWidth,
            logoHeight,
          );
        }
        doc.setFont("helvetica", "bold");
        doc.setFontSize(15);
        doc.setTextColor(39, 55, 111);
        doc.text("HOURLY MACHINE REPORT", pageWidth / 2, 28, {
          align: "center",
        });
        doc.setFont("helvetica", "normal");
        doc.setFontSize(8);
        doc.setTextColor(80);
        doc.text("Generated: " + generatedAt, pageWidth / 2, 43, {
          align: "center",
        });
        doc.text(
          "Date: " + filters.date + "     Shift: " + selectedShift,
          pageWidth / 2,
          56,
          { align: "center" },
        );
        doc.setFontSize(7);
        doc.setTextColor(100);
        doc.text(
          "Part number filters machine eligibility; hourly quantities are machine-level.",
          pageWidth / 2,
          68,
          { align: "center" },
        );
      }

      drawPageHeader();
      doc.autoTable({
        startY: headerBottom + 8,
        head: [headers],
        body: body,
        theme: "grid",
        tableWidth: "auto",
        styles: {
          font: "helvetica",
          fontSize: 6,
          cellPadding: 2,
          halign: "center",
          valign: "middle",
          overflow: "linebreak",
          lineColor: [205, 210, 218],
          lineWidth: 0.35,
        },
        headStyles: {
          fillColor: [145, 22, 22],
          textColor: 255,
          fontStyle: "bold",
          halign: "center",
          minCellHeight: 20,
        },
        didParseCell: function (data) {
          if (data.section === "body" && data.row.index === body.length - 1) {
            data.cell.styles.fontStyle = "bold";
            data.cell.styles.fillColor = [245, 225, 225];
          }
        },
        columnStyles: Object.assign(
          {},
          fixedColumnStyles,
          Object.fromEntries(
            intervals.map(function (_interval, index) {
              return [index + 4, { cellWidth: intervalWidth }];
            }),
          ),
          { 0: { halign: "left", fontStyle: "bold", cellWidth: 78 } },
        ),
        alternateRowStyles: { fillColor: [245, 247, 250] },
        didDrawPage: function () {
          if (doc.internal.getCurrentPageInfo().pageNumber > 1) {
            drawPageHeader();
          }
          doc.setFontSize(7);
          doc.setTextColor(130);
          doc.text(
            "Page " +
              doc.internal.getCurrentPageInfo().pageNumber +
              " of " +
              doc.internal.getNumberOfPages(),
            pageWidth / 2,
            pageHeight - 10,
            { align: "center" },
          );
        },
        margin: {
          left: margin,
          right: margin,
          top: headerBottom + 8,
          bottom: 24,
        },
      });

      doc.save("hourly_machine_chart_report.pdf");
    } catch (exportError) {
      console.error("Hourly chart PDF export failed:", exportError);
      showError(exportError.message || "Failed to generate hourly chart PDF.");
    } finally {
      setExportLoading(false);
    }
  }

  async function exportChartExcel(filters) {
    if (!filters.machines.length) {
      showError("Select at least one machine before exporting Excel.");
      return;
    }
    if (!filters.partNumber) {
      showError("Select a part number before exporting Excel.");
      return;
    }
    if (!chartUrl) {
      showError("Hourly chart data URL is unavailable.");
      return;
    }
    const xlsx = window.XLSX;
    if (!xlsx?.utils || typeof xlsx.writeFile !== "function") {
      showError("Excel export unavailable. Missing XLSX library.");
      return;
    }
    if (exportInProgress) {
      return;
    }

    setExportLoading(true);
    showError("");
    try {
      const chartData = await fetchChartExportData(filters);
      const exportTable = buildExportTable(filters, chartData);
      const rows = [
        ["HOURLY MACHINE REPORT"],
        [
          "Generated",
          new Date().toLocaleString("en-IN", {
            timeZone: "Asia/Kolkata",
          }),
        ],
        ["Date", filters.date, "Shift", filters.shiftLabel],
        [],
        exportTable.headers,
        ...exportTable.body,
      ];
      const worksheet = xlsx.utils.aoa_to_sheet(rows);
      const workbook = xlsx.utils.book_new();
      xlsx.utils.book_append_sheet(
        workbook,
        worksheet,
        "Hourly Machine Report",
      );
      xlsx.writeFile(workbook, "hourly_machine_chart_report.xlsx");
    } catch (exportError) {
      console.error("Hourly chart Excel export failed:", exportError);
      showError(
        exportError.message || "Failed to generate hourly chart Excel file.",
      );
    } finally {
      setExportLoading(false);
    }
  }

  if (dateInput && window.flatpickr) {
    window.flatpickr(dateInput, {
      dateFormat: "Y-m-d",
      maxDate: "today",
      onChange: function () {
        loadChart("date");
      },
    });
  }

  function handleFilterChange(filterName, select) {
    if (select.multiple) {
      const values = getSelectedValues(select);
      const previousValues = lastFilterValues[filterName] || [];
      if (
        values.length === previousValues.length &&
        values.every(function (value, index) {
          return value === previousValues[index];
        })
      ) {
        return;
      }
      lastFilterValues[filterName] = values;
      loadChart(filterName);
      return;
    }
    if (select.value === lastFilterValues[filterName]) {
      return;
    }
    lastFilterValues[filterName] = select.value;
    loadChart(filterName);
  }

  if (machineSelect) {
    if (!machineSlimSelect) {
      machineSelect.addEventListener("change", function () {
        handleFilterChange("machine", machineSelect);
      });
    }
  }

  if (shiftSelect) {
    if (!shiftSlimSelect) {
      shiftSelect.addEventListener("change", function () {
        handleFilterChange("shift", shiftSelect);
      });
    }
  }

  if (partSelect) {
    if (!partSlimSelect) {
      partSelect.addEventListener("change", function () {
        handleFilterChange("part", partSelect);
      });
    }
  }

  if (applyFiltersButton) {
    applyFiltersButton.addEventListener("click", function () {
      loadChart("filter");
    });
  }

  exportButtons.forEach(function (button) {
    button.addEventListener("click", function () {
      document.dispatchEvent(
        new window.CustomEvent("hourlychart:export", {
          detail: {
            format: button.dataset.hourlyChartExport,
            chart: chart,
            filters: {
              partNumber: partSelect?.value || "",
              machines: machineSelect ? getSelectedValues(machineSelect) : [],
              date: dateInput?.value || "",
              shift: shiftSelect?.value || "",
            },
          },
        }),
      );
    });
  });

  document.addEventListener("hourlychart:export", function (event) {
    if (!["pdf", "excel"].includes(event.detail?.format)) {
      return;
    }
    const filters = event.detail.filters;
    const selectedShiftLabel =
      shiftSelect?.selectedOptions?.[0]?.textContent?.trim() || filters.shift;
    const exportFilters = {
      date: filters.date,
      shift: filters.shift,
      shiftLabel: selectedShiftLabel,
      partNumber: filters.partNumber,
      machines: filters.machines,
    };
    if (event.detail.format === "pdf") {
      exportChartPdf(exportFilters);
    } else {
      exportChartExcel(exportFilters);
    }
  });

  document.addEventListener("shown.bs.tab", function (event) {
    if (event.target && event.target.id === "hourly-chart-tab") {
      createChart();
      loadChart(false);
    }
  });

  if (
    document.getElementById("hourly-chart-tab")?.classList.contains("active")
  ) {
    createChart();
  }
})();
