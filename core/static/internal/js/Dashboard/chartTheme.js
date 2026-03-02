const ChartThemeManager = {
    isDarkMode: false,

    init() {
        this.detectTheme();
        this.applyTheme(this.isDarkMode);
        this.observeThemeChanges();
    },

    detectTheme() {
        const htmlAttr = document.documentElement.getAttribute("data-bs-theme");
        const bodyClass = document.body.classList.contains("dark-mode");
        this.isDarkMode = htmlAttr === "dark" || bodyClass;
    },

    observeThemeChanges() {
        // Listen for custom theme change events
        document.addEventListener("themeChanged", (e) => {
            this.isDarkMode = e.detail.isDark;
            this.applyTheme(this.isDarkMode);
            setTimeout(() => {
                window.dispatchEvent(new Event("chartsRefresh"));
            }, 100);
        });

        // Watch for attribute changes on html element
        const observer = new MutationObserver(() => {
            this.detectTheme();
            this.applyTheme(this.isDarkMode);
            window.dispatchEvent(new Event("chartsRefresh"));
        });

        observer.observe(document.documentElement, {
            attributes: true,
            attributeFilter: ["data-bs-theme", "class"],
        });
    },

    applyTheme(isDark) {
        if (isDark) {
            Highcharts.setOptions({
                chart: {
                    backgroundColor: "#1a1a1a",
                    style: {
                        fontFamily: '"Segoe UI", sans-serif',
                        color: "#ffffff",
                    },
                },
                colors: [
                    "#00ff7f",
                    "#00d4ff",
                    "#0099cc",
                    "#ffaa00",
                    "#ff6b6b",
                    "#c084fc",
                    "#ff1493",
                    "#00bfff",
                ],
                title: {
                    style: {
                        color: "#ffffff",
                        fontSize: "16px",
                        fontWeight: "bold",
                    },
                },
                subtitle: { style: { color: "#cccccc", fontSize: "13px" } },
                xAxis: {
                    gridLineColor: "#333333",
                    labels: { style: { color: "#cccccc", fontSize: "12px" } },
                    title: { style: { color: "#ffffff", fontSize: "13px" } },
                    lineColor: "#444444",
                },
                yAxis: {
                    gridLineColor: "#333333",
                    labels: { style: { color: "#cccccc", fontSize: "12px" } },
                    title: { style: { color: "#ffffff", fontSize: "13px" } },
                },
                legend: {
                    itemStyle: { color: "#cccccc", fontSize: "12px" },
                    itemHoverStyle: { color: "#ffffff" },
                    backgroundColor: "rgba(26, 26, 26, 0.8)",
                    borderColor: "#444444",
                },
                tooltip: {
                    backgroundColor: "#2a2a2a",
                    borderColor: "#555555",
                    style: { color: "#ffffff", fontSize: "12px" },
                    headerFormat:
                        '<span style="font-size:12px"><b>{point.key}</b></span><br/>',
                    pointFormat:
                        '<span style="color:{series.color}">{series.name}: <b>{point.y}</b></span><br/>',
                },
                plotOptions: {
                    series: {
                        dataLabels: {
                            color: "#ffffff",
                            fontSize: "11px",
                        },
                    },
                },
            });
        } else {
            Highcharts.setOptions({
                chart: {
                    backgroundColor: "#ffffff",
                    style: {
                        fontFamily: '"Segoe UI", sans-serif',
                        color: "#000000",
                    },
                },
                colors: [
                    "#00ff7f",
                    "#0066cc",
                    "#0099ff",
                    "#ffaa00",
                    "#ff6666",
                    "#cc66ff",
                    "#ff1493",
                    "#00bfff",
                ],
                title: {
                    style: {
                        color: "#000000",
                        fontSize: "16px",
                        fontWeight: "bold",
                    },
                },
                subtitle: { style: { color: "#666666", fontSize: "13px" } },
                xAxis: {
                    gridLineColor: "#e0e0e0",
                    labels: { style: { color: "#666666", fontSize: "12px" } },
                    title: { style: { color: "#000000", fontSize: "13px" } },
                    lineColor: "#cccccc",
                },
                yAxis: {
                    gridLineColor: "#e0e0e0",
                    labels: { style: { color: "#666666", fontSize: "12px" } },
                    title: { style: { color: "#000000", fontSize: "13px" } },
                },
                legend: {
                    itemStyle: { color: "#666666", fontSize: "12px" },
                    itemHoverStyle: { color: "#000000" },
                    backgroundColor: "rgba(255, 255, 255, 0.95)",
                    borderColor: "#cccccc",
                },
                tooltip: {
                    backgroundColor: "#f5f5f5",
                    borderColor: "#cccccc",
                    style: { color: "#000000", fontSize: "12px" },
                    headerFormat:
                        '<span style="font-size:12px"><b>{point.key}</b></span><br/>',
                    pointFormat:
                        '<span style="color:{series.color}">{series.name}: <b>{point.y}</b></span><br/>',
                },
                plotOptions: {
                    series: {
                        dataLabels: {
                            color: "#000000",
                            fontSize: "11px",
                        },
                    },
                },
            });
        }
    },
};

// Initialize when DOM is ready
if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () =>
        ChartThemeManager.init()
    );
} else {
    ChartThemeManager.init();
}
