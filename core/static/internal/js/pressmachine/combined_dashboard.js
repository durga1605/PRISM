/**
 * Combined press machine dashboards — tab switch + chart reflow
 */
(function () {
  "use strict";

  const TAB_MAP = {
    "tab-daily": "daily",
    "tab-report": "report",
    "tab-machine": "machine",
  };

  function reflowCharts() {
    if (!window.Highcharts || !Highcharts.charts) return;
    Highcharts.charts.forEach(function (chart) {
      if (chart && chart.reflow) chart.reflow();
    });
  }

  function syncUrl(tabKey) {
    const tab = TAB_MAP[tabKey];
    if (!tab) return;
    const url = new URL(window.location.href);
    url.searchParams.set("tab", tab);
    window.history.replaceState({}, "", url.toString());
  }

  document
    .querySelectorAll('#pmd-tabs [data-bs-toggle="tab"]')
    .forEach(function (btn) {
      btn.addEventListener("shown.bs.tab", function (event) {
        const target = event.target.getAttribute("data-bs-target");
        if (target) syncUrl(target.slice(1));
        window.setTimeout(reflowCharts, 50);
      });
    });

  window.setTimeout(reflowCharts, 300);
})();
