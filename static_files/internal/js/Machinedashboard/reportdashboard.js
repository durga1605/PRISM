/* ================= DATA BOOTSTRAP ================= */
const _meta = document.getElementById("reportdashboard-meta").dataset;
const REPORT_URL = _meta.urlReport;

function _getJSON(id) {
    const el = document.getElementById(id);
    if (!el) return [];
    try {
        return JSON.parse(el.textContent);
    } catch (e) {
        return [];
    }
}

const INITIAL_DAILY_DATA = _getJSON("initial_daily_data_json");
const INITIAL_DOWNTIME_DATA = _getJSON("initial_downtime_data_json");
const INITIAL_DOWNTIME_BY_REASON = _getJSON("initial_downtime_by_reason_json");

let productionChart, strokeChart, downtimeChart, downtimeReasonsChart;
let filterForm;

function formatDuration(mins) {
    if (mins === null || mins === undefined) return "";
    const m = Math.round(mins);
    if (m < 60) return `${m} mins`;
    return `${(m / 60).toFixed(1)} hrs`;
}

function debounce(fn, delay = 500) {
    let t;
    return (...args) => {
        clearTimeout(t);
        t = setTimeout(() => fn(...args), delay);
    };
}

function renderCharts(daily, downtime, reasons) {
    renderProductionChart(daily);
    renderStrokeChart(daily);
    renderDowntimeCharts(downtime, reasons);
}

function renderProductionChart(data) {
    const dates = data.map(d => d._id.date);
    const good = data.map(d => Math.max((d.total_production || 0) - (d.total_rejected || 0), 0));
    const rejected = data.map(d => d.total_rejected || 0);

    if (data.length === 0) {
        productionChart?.destroy();
        productionChart = Highcharts.chart('datewise_chart', {
            chart: { type: 'column', height: 350 },
            title: { text: 'Daily Production - No Data Available' },
            series: []
        });
        return;
    }

    productionChart?.destroy();
    productionChart = Highcharts.chart('datewise_chart', {
        chart: { type: 'column', height: 350 },
        title: { text: 'Daily Production' },
        xAxis: { categories: dates },
        yAxis: { title: { text: 'Units' } },
        plotOptions: {
            column: { stacking: 'normal', dataLabels: { enabled: false } }
        },
        tooltip: { shared: true },
        series: [
            { name: 'Production', data: good, color: '#2b908f' },
            { name: 'Rejected', data: rejected, color: '#f45b5b' }
        ]
    });
}

function renderStrokeChart(data) {
    const dates = data.map(d => d._id.date);
    const strokes = data.map(d => d.total_stroke || 0);

    if (data.length === 0) {
        strokeChart?.destroy();
        strokeChart = Highcharts.chart('stroke_chart', {
            chart: { type: 'line', height: 300 },
            title: { text: 'Stroke Count - No Data Available' },
            series: []
        });
        return;
    }

    strokeChart?.destroy();
    strokeChart = Highcharts.chart('stroke_chart', {
        chart: { type: 'line', height: 300 },
        title: { text: 'Stroke Count' },
        xAxis: { categories: dates },
        yAxis: { title: { text: 'Stroke Count' } },
        plotOptions: {
            line: { marker: { enabled: true } }
        },
        series: [{ name: 'Stroke Count', data: strokes }]
    });
}

function renderDowntimeCharts(data, reasons) {

    const dates = data.map(d => d._id.date);
    const mins = data.map(d => d.total_downtime_minutes);

    const byDate = {};
    reasons.forEach(r => {
        byDate[r.date] = byDate[r.date] || [];
        byDate[r.date].push(r);
    });

    downtimeReasonsChart?.destroy();
    downtimeReasonsChart = Highcharts.chart('downtime_reasons_chart', {
        chart: { type: 'bar', height: 300 },
        title: { text: reasons.length > 0 ? 'Downtime Reasons' : 'No Data Available' },
        xAxis: { categories: [] },
        plotOptions: {
            bar: {
                dataLabels: {
                    enabled: true,
                    formatter: function () {
                        return formatDuration(this.y);
                    }
                }
            }
        },
        tooltip: {
            formatter: function () {
                return `<b>${this.x}</b>: ${formatDuration(this.y)}`;
            }
        },
        series: [{ data: [] }]
    });

    if (data.length === 0) {
        downtimeChart?.destroy();
        downtimeChart = Highcharts.chart('downtime_chart', {
            chart: { type: 'column', height: 300 },
            title: { text: 'Downtime - No Data Available' },
            series: []
        });
        return;
    }

    downtimeChart?.destroy();
    downtimeChart = Highcharts.chart('downtime_chart', {
        chart: { type: 'column', height: 300 },
        title: { text: 'Downtime (Minutes)' },
        xAxis: { categories: dates },
        plotOptions: {
            column: {
                cursor: 'pointer',
                dataLabels: {
                    enabled: true,
                    formatter: function () {
                        return formatDuration(this.y);
                    }
                },
                point: {
                    events: {
                        click() {
                            const r = byDate[this.category] || [];
                            downtimeReasonsChart.update({
                                title: { text: 'Downtime Reasons - ' + this.category },
                                xAxis: { categories: r.map(x => x.reason_name) },
                                series: [{ data: r.map(x => x.total_minutes) }]
                            });
                        }
                    }
                }
            }
        },
        tooltip: {
            formatter: function () {
                return `<b>${this.x}</b>: ${formatDuration(this.y)}`;
            }
        },
        series: [{ data: mins }]
    });
}

function loadDashboardData() {
    const spinner = document.getElementById('loadingSpinner');
    spinner.classList.remove('d-none');

    const fd = new FormData(filterForm);

    console.log("Filter form data:");
    for (let [key, value] of fd.entries()) {
        console.log(`  ${key}: ${value}`);
    }

    fetch(REPORT_URL, {
        method: "POST",
        headers: { "X-Requested-With": "XMLHttpRequest" },
        body: fd
    })
        .then(r => {
            if (!r.ok) throw new Error('Network error: ' + r.status);
            return r.json();
        })
        .then(d => {
            console.log('AJAX Response - daily_data:', d.daily_data);
            console.log('AJAX Response - downtime_data:', d.downtime_data);
            console.log('AJAX Response - downtime_by_reason:', d.downtime_by_reason);
            renderCharts(d.daily_data, d.downtime_data, d.downtime_by_reason);
        })
        .catch(err => {
            console.error('Error loading data:', err);
        })
        .finally(() => spinner.classList.add('d-none'));
}

document.addEventListener('DOMContentLoaded', () => {
    filterForm = document.getElementById('filterForm');
    const startEl = document.getElementById('start_date');
    const startTimeEl = document.getElementById('start_time');
    const endEl = document.getElementById('end_date');
    const endTimeEl = document.getElementById('end_time');
    const shiftEl = document.getElementById('shift');
    const machineEl = document.getElementById('machine');
    const clearBtn = document.getElementById('clearFilter');

    renderCharts(INITIAL_DAILY_DATA, INITIAL_DOWNTIME_DATA, INITIAL_DOWNTIME_BY_REASON);

    filterForm.onsubmit = e => {
        e.preventDefault();
        loadDashboardData();
    };

    const debouncedLoad = debounce(loadDashboardData, 500);

    startEl.addEventListener('change', debouncedLoad);
    startTimeEl.addEventListener('change', debouncedLoad);
    endEl.addEventListener('change', debouncedLoad);
    endTimeEl.addEventListener('change', debouncedLoad);
    shiftEl.addEventListener('change', debouncedLoad);
    machineEl.addEventListener('change', debouncedLoad);

    clearBtn.onclick = () => {
        startEl.value = startTimeEl.value = endEl.value = endTimeEl.value = shiftEl.value = machineEl.value = '';
        loadDashboardData();
    };
});
