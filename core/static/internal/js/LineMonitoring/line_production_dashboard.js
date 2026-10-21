/* ============================================================
   Production Monitoring Dashboard — JavaScript
   Scoped to .production-monitor-dashboard.
   Demo data UI only; real data integration is a separate phase.
   ============================================================ */

(function () {
    "use strict";

    var lineName = window.pmLineName || "";
    var isDemoData = window.pmIsDemoData === true;
    var hourlyLabels = window.pmHourlyLabels || [];
    var hourlyUnits = window.pmHourlyUnits || [];
    var hourlyOperators = window.pmHourlyOperators || [];

    var charts = {};

    // ---------- Live clock ----------
    function updateClock() {
        var now = new Date();
        var timeStr = now.toLocaleTimeString("en-US", {
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
            hour12: true,
        });
        var dateStr = now.toLocaleDateString("en-US", {
            day: "2-digit",
            month: "short",
            year: "numeric",
        });
        var clockEl = document.getElementById("pmClock");
        var dateEl = document.getElementById("pmDate");
        if (clockEl) clockEl.textContent = timeStr;
        if (dateEl) dateEl.textContent = dateStr;
    }
    updateClock();
    setInterval(updateClock, 1000);

    // ---------- Filter change handlers (demo only) ----------
    var filterSelects = document.querySelectorAll(".pm-filter-select");
    filterSelects.forEach(function (select) {
        select.addEventListener("change", function () {
            console.log(
                "[Production Monitor Demo] Filter changed:",
                this.id,
                "=",
                this.value,
            );
            // Real data fetching would go here once connected to a data source.
            // Currently this is a UI-only placeholder for review.
        });
    });

    // ---------- Charts (Chart.js, if available) ----------
    function tryDrawCharts() {
        if (typeof Chart === "undefined") {
            console.warn(
                "[Production Monitor Demo] Chart.js not loaded; skipping charts.",
            );
            return;
        }

        // Hourly Production bar chart
        var hourlyCtx = document.getElementById("pmHourlyChart");
        if (hourlyCtx && hourlyLabels.length && hourlyUnits.length) {
            charts.hourly = new Chart(hourlyCtx.getContext("2d"), {
                type: "bar",
                data: {
                    labels: hourlyLabels,
                    datasets: [
                        {
                            label: "Units Produced",
                            data: hourlyUnits,
                            backgroundColor: "#4cc9f0",
                            borderColor: "#0a192f",
                            borderWidth: 1,
                            borderRadius: 4,
                        },
                        {
                            label: "Active Operators",
                            data: hourlyOperators,
                            type: "line",
                            borderColor: "#06d6a0",
                            borderWidth: 2,
                            pointBackgroundColor: "#06d6a0",
                            pointRadius: 3,
                            fill: false,
                            tension: 0.3,
                            yAxisID: "y1",
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: {
                        legend: {
                            labels: { color: "#a9c4db", font: { size: 11 } },
                        },
                        title: { display: false },
                    },
                    scales: {
                        x: {
                            ticks: { color: "#7ea0c8", font: { size: 10 } },
                            grid: { color: "#1a3a5c" },
                        },
                        y: {
                            beginAtZero: true,
                            ticks: { color: "#7ea0c8", font: { size: 10 } },
                            grid: { color: "#1a3a5c" },
                        },
                        y1: {
                            position: "right",
                            beginAtZero: true,
                            ticks: { color: "#7ea0c8", font: { size: 10 } },
                            grid: { drawOnChartArea: false },
                        },
                    },
                },
            });
        }

        // Production Summary doughnut chart
        var doughnutCtx = document.getElementById("pmDoughnutChart");
        if (doughnutCtx) {
            charts.doughnut = new Chart(doughnutCtx.getContext("2d"), {
                type: "doughnut",
                data: {
                    labels: [
                        "AB-1001",
                        "CD-3001",
                        "EF-4001",
                        "XY-5001",
                        "Others",
                    ],
                    datasets: [
                        {
                            data: [930, 745, 410, 365, 395],
                            backgroundColor: [
                                "#06d6a0",
                                "#4cc9f0",
                                "#f72585",
                                "#7209b7",
                                "#4361ee",
                            ],
                            borderColor: "#0a192f",
                            borderWidth: 2,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: "70%",
                    plugins: {
                        legend: {
                            position: "bottom",
                            labels: {
                                color: "#a9c4db",
                                font: { size: 10 },
                                padding: 12,
                            },
                        },
                        tooltip: {
                            callbacks: {
                                label: function (ctx) {
                                    return (
                                        ctx.label + ": " + ctx.parsed + " units"
                                    );
                                },
                            },
                        },
                    },
                },
            });
        }
    }

    tryDrawCharts();

    // Expose for debugging
    window.pmDemo = { lineName: lineName, isDemoData: isDemoData };
})();
