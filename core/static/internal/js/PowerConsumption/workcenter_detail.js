function readJsonScript(id) {
  const el = document.getElementById(id);
  if (!el) return [];
  return JSON.parse(el.textContent);
}

const hourLabels = readJsonScript("wc-hour-labels");
const hourValues = readJsonScript("wc-hour-values");
const dateLabels = readJsonScript("wc-date-labels");
const dateValues = readJsonScript("wc-date-values");

Highcharts.chart("hourChart", {
  chart: { type: "column" },
  title: { text: "" },
  xAxis: { categories: hourLabels },
  yAxis: { title: { text: "Wh" } },
  series: [
    {
      name: "Hourly Usage",
      data: hourValues,
    },
  ],
});

Highcharts.chart("dateChart", {
  chart: { type: "line" },
  title: { text: "" },
  xAxis: { categories: dateLabels },
  yAxis: { title: { text: "Wh" } },
  series: [
    {
      name: "Daily Usage",
      data: dateValues,
    },
  ],
});
