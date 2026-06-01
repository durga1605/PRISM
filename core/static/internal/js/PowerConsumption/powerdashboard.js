const _pd = document.getElementById("power-dashboard-meta").dataset;
const URL_MACHINE = _pd.urlMachine;
const URL_HOURLY = _pd.urlHourly;
const URL_DAILY = _pd.urlDaily;
const URL_SECONDS = _pd.urlSeconds;

function dateFilterEl() {
  return document.getElementById("dateFilter");
}

let machineChart, hourChart, dateChart;
let machineWiseRaw = [];
let hourlyData = {};
let currentMachine = "ALL";
let liveTimer = null;

function buildMachineButtons(names) {
  const box = document.getElementById("machineSelector");
  box.innerHTML = "";

  const allBtn = document.createElement("button");
  allBtn.className = "machine-btn active";
  allBtn.textContent = "All Machines";
  allBtn.onclick = () => {
    setActive(allBtn);
    currentMachine = "ALL";
    updateMachineChartAll();
  };
  box.appendChild(allBtn);

  names.forEach((name) => {
    const b = document.createElement("button");
    b.className = "machine-btn";
    b.textContent = name;

    b.onclick = () => {
      setActive(b);
      currentMachine = name;
      updateMachineChartSingle(name);
      updateHourlyChart(name);
      updateKPIFromMachine(name);
    };

    box.appendChild(b);
  });
}

function setActive(btn) {
  document
    .querySelectorAll(".machine-btn")
    .forEach((x) => x.classList.remove("active"));
  btn.classList.add("active");
}

function updateMachineChartAll() {
  const cats = machineWiseRaw.map((m) => m.name);
  const vals = machineWiseRaw.map((m) => Number(m.y) || 0);

  if (!machineChart) {
    machineChart = Highcharts.chart("powerChart", {
      chart: { type: "column" },
      title: { text: "Machine-wise Consumption", align: "left" },
      xAxis: { categories: cats },
      yAxis: { title: { text: "kWh" } },
      series: [
        {
          name: "All Machines",
          data: vals,
        },
      ],
    });
  } else {
    machineChart.update({
      xAxis: { categories: cats },
      series: [{ name: "All Machines", data: vals }],
    });
  }
}

function updateMachineChartSingle(name) {
  const m = machineWiseRaw.find((x) => x.name === name);
  if (!m) return;

  if (!machineChart) return;

  machineChart.update({
    xAxis: { categories: [name] },
    series: [
      {
        name: name,
        data: [Number(m.y) || 0],
      },
    ],
  });
}

function loadMachine(date) {
  fetch(`${URL_MACHINE}?start=${date}&end=${date}`)
    .then((r) => r.json())
    .then((d) => {
      machineWiseRaw = d.machines || [];

      buildMachineButtons(machineWiseRaw.map((m) => m.name));

      if (currentMachine === "ALL") {
        updateMachineChartAll();

        document.getElementById("todayUsage").textContent =
          (Number(d.total_today) || 0) + " Units";

        document.getElementById("kvarVal").textContent =
          (Number(d.total_KVAR) || 0) + " KVA";

        document.getElementById("kvarhVal").textContent =
          (Number(d.total_KVARH) || 0) + " KVARh";

        document.getElementById("pfVal").textContent = Number(
          d.avg_pf || 0,
        ).toFixed(2);
      } else {
        updateMachineChartSingle(currentMachine);
        updateKPIFromMachine(currentMachine);
      }
    });
}

function loadHourly(date) {
  fetch(`${URL_HOURLY}?day=${date}`)
    .then((r) => r.json())
    .then((d) => {
      hourlyData = d;
    });
}

function updateKPIFromMachine(name) {
  const m = machineWiseRaw.find((x) => x.name === name);
  if (!m) return;

  document.getElementById("todayUsage").textContent =
    (Number(m.y) || 0) + " Units";

  document.getElementById("kvarVal").textContent =
    (Number(m.kva) || 0) + " KVA";

  document.getElementById("kvarhVal").textContent =
    (Number(m.kvarh) || 0) + " KVARh";

  document.getElementById("pfVal").textContent = Number(m.pf || 0).toFixed(2);
}

function updateHourlyChart(name) {
  if (!hourlyData.machine_hours) return;

  const vals = hourlyData.machine_hours[name] || [];

  if (!hourChart) {
    hourChart = Highcharts.chart("hourChart", {
      chart: { type: "column" },
      xAxis: { categories: hourlyData.hour_labels },
      yAxis: { title: { text: "kWh" } },
      series: [{ name: name, data: vals }],
    });
  } else {
    hourChart.update({
      series: [{ name: name, data: vals }],
    });
  }
}

function loadDaily(date) {
  fetch(`${URL_DAILY}?start=${date}&end=${date}`)
    .then((r) => r.json())
    .then((d) => {
      dateChart = Highcharts.chart("dateChart", {
        chart: { type: "line" },
        xAxis: { categories: d.daily_labels },
        yAxis: { title: { text: "kWh" } },
        series: [{ name: "Daily Usage", data: d.daily_values }],
      });
    });
}

function loadLiveTable() {
  const date = dateFilterEl().value;

  fetch(`${URL_SECONDS}?day=${date}`)
    .then((r) => r.json())
    .then((d) => {
      const tableBody = document.getElementById("livePowerTable");
      tableBody.innerHTML = "";

      const data = d.machine_data || {};
      let machine = currentMachine;

      if (machine === "ALL" || !data[machine]) {
        machine = Object.keys(data)[0];
      }

      if (!machine || !data[machine]?.length) {
        tableBody.innerHTML = `
                    <tr>
                        <td colspan="7" class="text-center text-muted">
                            No live data available
                        </td>
                    </tr>`;
        return;
      }

      const lastIndex = data[machine].length - 1;
      const row = data[machine][lastIndex];
      const timeLabel = row.time;

      tableBody.innerHTML = `
        <tr>
            <td>${timeLabel}</td>
            <td>${row.wh_received ?? 0}</td>
            <td>${row.kw ?? 0}</td>
            <td>${row.kva ?? 0}</td>
            <td>${row.kvarh ?? 0}</td>
            <td>${row.kvar ?? 0}</td>
            <td>${row.pf ?? 0}</td>
        </tr>`;
    });
}

function refreshAllLive() {
  const d = dateFilterEl().value;
  loadMachine(d);
  loadLiveTable();
}

function startLiveRefresh() {
  if (liveTimer) clearInterval(liveTimer);
  refreshAllLive();
  liveTimer = setInterval(refreshAllLive, 30000);
}

document.addEventListener("DOMContentLoaded", () => {
  const df = dateFilterEl();
  const today = new Date().toISOString().slice(0, 10);
  df.value = today;

  loadMachine(today);
  loadHourly(today);
  loadDaily(today);
  startLiveRefresh();

  df.addEventListener("change", () => {
    const d = df.value;
    loadMachine(d);
    loadHourly(d);
    loadDaily(d);
    startLiveRefresh();
  });
});
