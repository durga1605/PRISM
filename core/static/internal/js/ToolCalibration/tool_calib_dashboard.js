(function () {
  const dataEl = document.getElementById("tc-dashboard-data");
  if (!dataEl || typeof Highcharts === "undefined") return;

  let boot;
  try {
    boot = JSON.parse(dataEl.textContent);
  } catch (e) {
    return;
  }

  const meta = document.getElementById("tc-dash-meta")?.dataset || {};

  Highcharts.chart("yearPlanChart", {
    chart: { type: "column", animation: true },
    title: { text: null },
    xAxis: {
      categories: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    },
    yAxis: {
      min: 0,
      title: { text: "Scheduled Tools" },
    },
    plotOptions: {
      column: {
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "12px",
            fontWeight: "bold",
            color: "#333",
          },
        },
        animation: {
          duration: 1000,
        },
      },
    },
    series: [
      {
        name: "Scheduled",
        data: boot.yearPlan,
        color: "#FF6B6B",
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "12px",
            fontWeight: "bold",
            color: "#333",
          },
        },
      },
    ],
  });

  const currentMonthData = boot.currentChart || [];
  const filteredCurrentData = currentMonthData.filter((item) => item.y > 0);
  const currentCategories = filteredCurrentData.map((item) => item.name);
  const currentData = filteredCurrentData.map((item) => item.y);

  Highcharts.chart("currentMonthChart", {
    chart: { type: "column", animation: true },
    title: { text: null },
    xAxis: {
      categories: currentCategories,
    },
    yAxis: {
      min: 0,
      title: { text: "Count" },
    },
    plotOptions: {
      column: {
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "14px",
            fontWeight: "bold",
            color: "#333",
          },
        },
        animation: {
          duration: 1000,
        },
      },
    },
    series: [
      {
        name: "Current Month",
        data: currentData,
        color: "#4ECDC4",
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "14px",
            fontWeight: "bold",
            color: "#333",
          },
        },
      },
    ],
  });

  Highcharts.chart("last12Chart", {
    chart: { type: "column", animation: true },
    title: { text: null },
    xAxis: {
      categories: boot.monthLabels,
    },
    yAxis: {
      min: 0,
      title: { text: "Count" },
    },
    tooltip: { shared: true },
    plotOptions: {
      column: {
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "11px",
            fontWeight: "bold",
            color: "#333",
          },
        },
        animation: {
          duration: 1000,
        },
      },
    },
    series: [
      {
        name: "Scheduled",
        data: boot.scheduledData,
        color: "#45B7D1",
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "11px",
            fontWeight: "bold",
            color: "#333",
          },
        },
      },
      {
        name: "Completed",
        data: boot.completedData,
        color: "#96CEB4",
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "11px",
            fontWeight: "bold",
            color: "#333",
          },
        },
      },
    ],
  });

  const toolFixtureCategories = ["Tools", "Fixtures"];
  const toolFixtureData = [boot.toolCount, boot.fixtureCount];
  const filteredToolFixtureCategories = [];
  const filteredToolFixtureData = [];
  for (let i = 0; i < toolFixtureCategories.length; i++) {
    if (toolFixtureData[i] > 0) {
      filteredToolFixtureCategories.push(toolFixtureCategories[i]);
      filteredToolFixtureData.push(toolFixtureData[i]);
    }
  }

  Highcharts.chart("toolFixtureChart", {
    chart: { type: "column", animation: true },
    title: { text: null },
    xAxis: {
      categories: filteredToolFixtureCategories,
    },
    yAxis: {
      min: 0,
      title: { text: "Count" },
    },
    plotOptions: {
      column: {
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "14px",
            fontWeight: "bold",
            color: "#333",
          },
        },
        animation: {
          duration: 1000,
        },
      },
    },
    series: [
      {
        name: "Count",
        data: filteredToolFixtureData,
        color: "#FECA57",
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "14px",
            fontWeight: "bold",
            color: "#333",
          },
        },
      },
    ],
  });

  const vendorInhouseCategories = ["Tools", "Fixtures"];
  const inhouseData = [boot.inhouseTools, boot.inhouseFixtures];
  const vendorData = [boot.vendorTools, boot.vendorFixtures];
  const filteredVendorInhouseCategories = [];
  const filteredInhouseData = [];
  const filteredVendorData = [];
  for (let i = 0; i < vendorInhouseCategories.length; i++) {
    if (inhouseData[i] > 0 || vendorData[i] > 0) {
      filteredVendorInhouseCategories.push(vendorInhouseCategories[i]);
      filteredInhouseData.push(inhouseData[i]);
      filteredVendorData.push(vendorData[i]);
    }
  }

  Highcharts.chart("vendorInhouseChart", {
    chart: { type: "column", animation: true },
    title: { text: null },
    xAxis: {
      categories: filteredVendorInhouseCategories,
    },
    yAxis: {
      min: 0,
      title: { text: "Count" },
    },
    plotOptions: {
      column: {
        dataLabels: {
          enabled: true,
          inside: false,
          style: {
            fontSize: "14px",
            fontWeight: "bold",
            color: "#333",
          },
        },
        animation: {
          duration: 1000,
        },
      },
    },
    series: [
      {
        name: "Inhouse",
        data: filteredInhouseData,
        color: "#48CAE4",
      },
      {
        name: "Vendor",
        data: filteredVendorData,
        color: "#FF6B6B",
      },
    ],
  });

  const bind = (id, url) => {
    const node = document.getElementById(id);
    if (node && url) {
      node.addEventListener("click", function () {
        window.location.href = url;
      });
    }
  };

  bind("due-soon-card", meta.urlToolListDueSoon);
  bind("overdue-card", meta.urlToolListOverdue);
  bind("scheduled-card", meta.urlToolListScheduled);
  bind("completed-card", meta.urlCompletedCalibrations);
  bind("service-card", meta.urlServiceCalibrations);
  bind("reject-card", meta.urlRejectCalibrations);
})();
