document.addEventListener("DOMContentLoaded", () => {
  const root = document.getElementById("cmbaf-dashboard");
  const api = root.dataset.apiUrl;
  const params = [
    "COF",
    "CPPV",
    "CPSV",
    "DPOINT",
    "HFBELT",
    "LEVELLERPV",
    "MVOLT",
    "PROPTEMP",
  ];
  const groups = [
    [
      "DRYING",
      [
        ["CP", "CPPV", "CPSV"],
        ["Dry Temperature", "DRYTEMPPV", "DRYTEMPSV"],
        ["Dry Conveyor", "DRYCONPV", "DRYCONSV"],
      ],
    ],
    [
      "FW",
      [
        ["FW Temperature", "FWTEMPPV", "FWTEMPSV"],
        ["FW Conveyor", "FWCONPV", "FWCONSV"],
      ],
    ],
    [
      "HF",
      [
        ["HF Conveyor", "HFCONPV", "HFCONSV"],
        ["HF Zone 1 Temp", "HFZ1TEMPPV", "HFZ1TEMPSV"],
        ["HF Zone 2 Temp", "HFZ2TEMPPV", "HFZ2TEMPSV"],
        ["HF Zone 3 Temp", "HFZ3TEMPPV", "HFZ3TEMPSV"],
      ],
    ],
    [
      "QUENCH / Q ZONE",
      [
        ["Q1 Temp", "Q1TEMPPV", "Q1TEMPSV"],
        ["Q2 Temp", "Q2TEMPPV", "Q2TEMPSV"],
        ["QCONT Temp", "QCONTEMPPV", "QCONTEMPSV"],
        ["Quench Conveyor", "QUENCONPV", "QUENCONSV"],
      ],
    ],
    [
      "RW",
      [
        ["RW Temperature", "RWTEMPPV", "RWTEMPSV"],
        ["RW Conveyor", "RWCONPV", "RWCONSV"],
      ],
    ],
  ];
  const chartColors = [
    "#38bdf8",
    "#a78bfa",
    "#f472b6",
    "#fb923c",
    "#facc15",
    "#4ade80",
    "#2dd4bf",
    "#818cf8",
    "#e879f9",
    "#f87171",
    "#a3e635",
    "#22d3ee",
    "#c084fc",
    "#fb7185",
    "#34d399",
  ];
  const colorByPv = new Map();
  let chartIndex = 0;
  groups.forEach(([, items]) =>
    items.forEach(([, pv]) =>
      colorByPv.set(pv, chartColors[chartIndex++ % chartColors.length]),
    ),
  );
  document.getElementById("cmbaf-kpis").innerHTML = params
    .map(
      (p) =>
        `<article class="cmbaf-kpi"><b>${p}</b><strong id="cm-${p}">Loading...</strong></article>`,
    )
    .join("");
  document.getElementById("cmbaf-sections").innerHTML = groups
    .map(
      ([title, items]) =>
        `<section class="cmbaf-section"><h2>${title}</h2>${items.map(([label, pv, sv]) => `<article class="cmbaf-chart"><button class="cmbaf-expand" type="button" data-pv="${pv}" data-sv="${sv}" data-title="${label}" aria-label="Open ${label}">&#8599;</button><h3>${label}</h3><div id="chart-${pv}" class="cmbaf-loading">Loading chart data...</div></article>`).join("")}</section>`,
    )
    .join("");
  const charts = {};
  let lastData = { trends: {} };
  let modalChart = null;
  const pickerOptions = {
    enableTime: true,
    dateFormat: "Y-m-d\\TH:i",
    time_24hr: true,
    allowInput: true,
  };
  const fromPicker = flatpickr("#cmbaf-from", pickerOptions);
  const toPicker = flatpickr("#cmbaf-to", pickerOptions);
  const machineSelect = document.getElementById("cmbaf-machine");
  const themeButton = document.getElementById("cmbaf-theme");
  const modalThemeButton = document.getElementById("cmbaf-modal-theme");
  const modal = document.getElementById("cmbaf-chart-modal");
  const chartTheme = () => {
    const light = root.classList.contains("light");
    return {
      light,
      text: light ? "#475569" : "#94a3b8",
      grid: light ? "rgba(15, 23, 42, 0.12)" : "rgba(148, 163, 184, 0.16)",
    };
  };
  function applyModalTheme() {
    const theme = chartTheme();
    modal.classList.toggle("light", theme.light);
    if (!modalChart) return;
    modalChart.update(
      {
        xAxis: {
          labels: { style: { color: theme.text } },
          gridLineColor: theme.grid,
        },
        yAxis: {
          labels: { style: { color: theme.text } },
          gridLineColor: theme.grid,
        },
        legend: { itemStyle: { color: theme.text } },
      },
      true,
      true,
    );
  }
  if (localStorage.getItem("cmbaf-theme") === "light")
    root.classList.add("light");
  function updateThemeButtons() {
    const label = root.classList.contains("light") ? "Dark" : "Light";
    themeButton.textContent = label;
    modalThemeButton.textContent = label;
  }
  function toggleTheme() {
    root.classList.toggle("light");
    const light = root.classList.contains("light");
    localStorage.setItem("cmbaf-theme", light ? "light" : "dark");
    updateThemeButtons();
    applyModalTheme();
  }
  updateThemeButtons();
  themeButton.addEventListener("click", toggleTheme);
  modalThemeButton.addEventListener("click", toggleTheme);
  const toMs = (x) => {
    const n = Number(x);
    return Number.isFinite(n) ? n : Date.parse(x);
  };
  function draw(pv, sv, data) {
    const el = document.getElementById(`chart-${pv}`);
    if (!el || typeof Highcharts === "undefined") return;
    const color = colorByPv.get(pv);
    const series = [pv, sv].map((name, i) => ({
      name,
      data: (data[name] || []).map((p) => [toMs(p.x), p.y]),
      color,
      dashStyle: i ? "ShortDash" : "Solid",
      marker: { enabled: false },
    }));
    const theme = chartTheme();
    const from = document.getElementById("cmbaf-from").value;
    const to = document.getElementById("cmbaf-to").value;
    const axis = {
      type: "datetime",
      labels: { style: { color: theme.text, fontSize: "9px" } },
      gridLineColor: theme.grid,
    };
    if (from && to) {
      axis.min = Date.parse(from);
      axis.max = Date.parse(to);
    }
    if (charts[pv]) {
      charts[pv].xAxis[0].setExtremes(axis.min, axis.max, false);
      series.forEach((s, i) => charts[pv].series[i].setData(s.data, false));
      charts[pv].redraw();
      return;
    }
    el.classList.remove("cmbaf-loading");
    charts[pv] = Highcharts.chart(el, {
      chart: { backgroundColor: "transparent", height: 165 },
      title: { text: null },
      credits: { enabled: false },
      time: { timezone: "Asia/Kolkata" },
      xAxis: axis,
      yAxis: {
        title: { text: null },
        labels: { style: { color: theme.text, fontSize: "9px" } },
        gridLineColor: theme.grid,
      },
      legend: { itemStyle: { color: theme.text, fontSize: "9px" } },
      series,
    });
  }
  function openChart(button) {
    const pv = button.dataset.pv;
    const sv = button.dataset.sv;
    const theme = chartTheme();
    const from = Date.parse(document.getElementById("cmbaf-from").value);
    const to = Date.parse(document.getElementById("cmbaf-to").value);
    const format = (value) =>
      new Date(value).toLocaleString("en-IN", {
        timeZone: "Asia/Kolkata",
        dateStyle: "medium",
        timeStyle: "short",
      });
    document.getElementById("cmbaf-modal-title").textContent =
      button.dataset.title;
    document.getElementById("cmbaf-modal-window").textContent =
      `${format(from)} IST to ${format(to)} IST`;
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
    modal.classList.toggle("light", theme.light);
    if (modalChart) modalChart.destroy();
    const modalContainer = document.getElementById("cmbaf-modal-chart");
    modalContainer.innerHTML = "";
    modalChart = Highcharts.chart("cmbaf-modal-chart", {
      chart: { backgroundColor: "transparent" },
      title: { text: null },
      credits: { enabled: false },
      time: { timezone: "Asia/Kolkata" },
      xAxis: {
        type: "datetime",
        min: from,
        max: to,
        labels: { style: { color: theme.text } },
        gridLineColor: theme.grid,
      },
      yAxis: {
        title: { text: null },
        labels: { style: { color: theme.text } },
        gridLineColor: theme.grid,
      },
      legend: { itemStyle: { color: theme.text } },
      series: [pv, sv].map((name, i) => ({
        name,
        data: (lastData.trends[name] || []).map((p) => [toMs(p.x), p.y]),
        color: colorByPv.get(pv),
        dashStyle: i ? "ShortDash" : "Solid",
        marker: { enabled: false },
      })),
    });
  }
  document
    .querySelectorAll(".cmbaf-expand")
    .forEach((button) =>
      button.addEventListener("click", () => openChart(button)),
    );
  document.getElementById("cmbaf-modal-close").addEventListener("click", () => {
    const modal = document.getElementById("cmbaf-chart-modal");
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    if (modalChart) {
      modalChart.destroy();
      modalChart = null;
    }
    document.getElementById("cmbaf-modal-chart").innerHTML = "";
  });

  async function load() {
    document.getElementById("cmbaf-state").textContent = "Loading...";
    document
      .querySelectorAll(".cmbaf-kpi strong")
      .forEach((e) => (e.textContent = "Loading..."));
    const qs = new URLSearchParams();
    const from = document.getElementById("cmbaf-from").value;
    const to = document.getElementById("cmbaf-to").value;
    const machine = machineSelect?.value;
    if (from) qs.set("from", new Date(from).toISOString());
    if (to) qs.set("to", new Date(to).toISOString());
    if (machine) qs.set("machine", machine);
    try {
      const res = await fetch(`${api}?${qs}`, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      lastData = data;
      params.forEach((p) => {
        const el = document.getElementById(`cm-${p}`);
        if (el) el.textContent = data.parameters[p] ?? "-";
      });
      groups.forEach(([, items]) =>
        items.forEach(([, pv, sv]) => draw(pv, sv, data.trends || {})),
      );
      document.getElementById("cmbaf-state").textContent = "Live";
    } catch (err) {
      document.getElementById("cmbaf-state").textContent = "Data error";
      document
        .querySelectorAll(".cmbaf-kpi strong")
        .forEach((e) => (e.textContent = "Error"));
      document.querySelectorAll(".cmbaf-chart > div").forEach((e) => {
        e.className = "cmbaf-loading";
        e.textContent = "Data error";
      });
    }
  }
  document.getElementById("cmbaf-load").addEventListener("click", load);
  const now = new Date();
  const start = new Date(now);
  start.setHours(8, 0, 0, 0);
  if (now < start) start.setDate(start.getDate() - 1);
  const localInput = (date) => {
    const offset = date.getTimezoneOffset() * 60000;
    return new Date(date.getTime() - offset).toISOString().slice(0, 16);
  };
  fromPicker.setDate(start, false);
  toPicker.setDate(now, false);
  requestAnimationFrame(load);
});
