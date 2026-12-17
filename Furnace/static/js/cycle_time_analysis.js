/* global document, window, URL, AbortController, clearTimeout, setTimeout, fetch, Number, Math, String */
"use strict";

document.addEventListener("DOMContentLoaded", function () {
  var meta = document.getElementById("cycle-time-meta").dataset;
  var API_URL = meta.urlApi;
  var PLANT_CODE = meta.plantCode || "";
  var DEFAULT_MONTH = meta.defaultMonth || "";

  var monthFilter = document.getElementById("monthFilter");
  var machineFilter = document.getElementById("machineFilter");
  var totalMinutes = document.getElementById("totalMinutes");
  var avgCycle = document.getElementById("avgCycle");
  var statusNote = document.getElementById("statusNote");
  var scaleMaxLabel = document.getElementById("scaleMaxLabel");
  var trendList = document.getElementById("trendList");
  var heatmapHead = document.getElementById("heatmapHead");
  var heatmapBody = document.getElementById("heatmapBody");
  var detailRows = document.getElementById("detailRows");
  var targetGrid = document.getElementById("targetGrid");
  var modal = document.getElementById("cycleDetailModal");
  var modalTitle = document.getElementById("detailModalTitle");
  var modalRows = document.getElementById("detailModalRows");
  var modalClose = document.getElementById("detailModalClose");

  var rowCache = [];
  var targetInputs = {};

  function esc(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function getTargets() {
    var targets = {};
    Object.keys(targetInputs).forEach(function (machine) {
      var val = parseFloat(targetInputs[machine].value);
      targets[machine] = Number.isFinite(val) && val > 0 ? val : 600;
    });
    return targets;
  }

  function fillMachines(machines, selected) {
    var current = selected || machineFilter.value || "ALL";
    var seeded = Array.from(machineFilter.options)
      .map(function (o) {
        return o.value;
      })
      .filter(function (v) {
        return v && v !== "ALL";
      });
    if (!seeded.length) {
      var opts = ['<option value="ALL">All</option>'];
      (machines || []).forEach(function (m) {
        opts.push('<option value="' + esc(m) + '">' + esc(m) + "</option>");
      });
      machineFilter.innerHTML = opts.join("");
    }
    var found = Array.from(machineFilter.options).some(function (o) {
      return o.value === current;
    });
    machineFilter.value = found ? current : "ALL";
  }

  function renderTargetInputs(machines, defaultTargets) {
    targetInputs = {};
    var seeded = Array.from(machineFilter.options)
      .map(function (o) {
        return o.value;
      })
      .filter(function (v) {
        return v && v !== "ALL";
      });
    var list = seeded.length ? seeded : machines || [];
    if (!list.length) {
      targetGrid.innerHTML = "";
      return;
    }
    var html = list.map(function (m) {
      var def = (defaultTargets && defaultTargets[m]) || 600;
      return (
        '<div class="target-field">' +
        "<label>" +
        esc(m) +
        "</label>" +
        '<input type="number" min="1" step="1" data-machine="' +
        esc(m) +
        '" value="' +
        esc(def) +
        '">' +
        "</div>"
      );
    });
    targetGrid.innerHTML = html.join("");
    targetGrid.querySelectorAll("input[data-machine]").forEach(function (inp) {
      targetInputs[inp.dataset.machine] = inp;
    });
  }

  function renderTrend(daily, scaleMax) {
    scaleMaxLabel.textContent = (scaleMax || 0) + " min";
    if (!daily || !daily.length) {
      trendList.innerHTML = '<div class="empty-note">No daily data.</div>';
      return;
    }
    trendList.innerHTML = daily
      .map(function (d) {
        var width = d.width_pct || 2;
        return (
          '<div class="trend-row">' +
          '<span class="trend-date">' +
          esc(d.label) +
          "</span>" +
          '<div class="trend-track">' +
          '<div class="trend-fill" style="width:' +
          width +
          '%"></div>' +
          "</div>" +
          '<span class="trend-value">A: ' +
          esc(d.avg_min) +
          "m</span>" +
          "</div>"
        );
      })
      .join("");
  }

  function renderHeatmap(heatmap) {
    var dates = (heatmap && heatmap.dates) || [];
    var machines = (heatmap && heatmap.machines) || [];
    var cells = (heatmap && heatmap.cells) || {};

    if (!dates.length || !machines.length) {
      heatmapHead.innerHTML = "";
      heatmapBody.innerHTML =
        '<tr><td class="empty-note">No heatmap data.</td></tr>';
      return;
    }

    heatmapHead.innerHTML =
      "<tr><th>Machine</th>" +
      dates
        .map(function (d) {
          return "<th>" + esc(d.label) + "</th>";
        })
        .join("") +
      "</tr>";

    heatmapBody.innerHTML = machines
      .map(function (machine) {
        var tds = dates
          .map(function (d) {
            var cell = cells[machine + "|" + d.date_key] || {
              label: "-",
              tone: "gray",
            };
            return (
              '<td class="heat-cell heat-' +
              esc(cell.tone || "gray") +
              '">' +
              esc(cell.label) +
              "</td>"
            );
          })
          .join("");
        return (
          '<tr><td class="machine-col">' +
          esc(machine) +
          "</td>" +
          tds +
          "</tr>"
        );
      })
      .join("");
  }

  function renderRows(rows) {
    rowCache = rows || [];
    if (!rowCache.length) {
      detailRows.innerHTML =
        '<tr><td colspan="7" class="empty-note">No data for selected filters.</td></tr>';
      return;
    }
    detailRows.innerHTML = rowCache
      .map(function (row, idx) {
        var attClass = row.tone === "green" ? "att-green" : "att-red";
        var varClass = row.variance_min >= 0 ? "att-green" : "att-red";
        return (
          "<tr>" +
          "<td>" +
          esc(row.date) +
          "</td>" +
          "<td>" +
          esc(row.machine) +
          "</td>" +
          '<td><button class="btn-mini" type="button" data-row-idx="' +
          idx +
          '">' +
          esc(row.cycles) +
          " Details</button></td>" +
          "<td>" +
          esc(row.avg_cycle_min) +
          "</td>" +
          "<td>" +
          esc(row.target_min) +
          "</td>" +
          '<td class="' +
          attClass +
          '">' +
          esc(row.attainment_pct) +
          "%</td>" +
          '<td class="' +
          varClass +
          '">' +
          esc(row.variance_min) +
          "</td>" +
          "</tr>"
        );
      })
      .join("");
  }

  function openDetails(idx) {
    var row = rowCache[idx];
    if (!row) return;
    modalTitle.textContent = row.date + " \u00b7 " + row.machine;
    var details = row.details || [];
    modalRows.innerHTML = details.length
      ? details
          .map(function (d) {
            return (
              "<tr>" +
              "<td>" +
              esc(d.charge_no) +
              "</td>" +
              "<td>" +
              esc(d.start) +
              "</td>" +
              "<td>" +
              esc(d.end) +
              "</td>" +
              "<td>" +
              esc(d.duration_min) +
              "</td>" +
              "</tr>"
            );
          })
          .join("")
      : '<tr><td colspan="4">No cycle details.</td></tr>';
    modal.hidden = false;
  }

  function closeModal() {
    modal.hidden = true;
  }

  function loadData() {
    statusNote.textContent = "(loading) fetching heat_treatment\u2026";
    var payload = {
      month: monthFilter.value || DEFAULT_MONTH,
      machine: machineFilter.value || "ALL",
      targets: getTargets(),
    };

    var controller = new AbortController();
    var timeoutId = setTimeout(function () {
      controller.abort();
    }, 120000);
    var url = new URL(API_URL, window.location.origin);
    if (PLANT_CODE) {
      url.searchParams.set("plant_code", PLANT_CODE);
    }

    fetch(url.toString(), {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": meta.csrfToken || "",
        "X-Requested-With": "XMLHttpRequest",
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
      credentials: "same-origin",
    })
      .then(function (response) {
        clearTimeout(timeoutId);
        return response.json().then(function (data) {
          return { ok: response.ok, data: data };
        });
      })
      .then(function (result) {
        if (!result.ok || result.data.error) {
          throw new Error(result.data.error || "Failed to load analysis");
        }
        var data = result.data;
        var summary = data.summary || {};

        totalMinutes.textContent = summary.total_minutes || 0;
        avgCycle.textContent = summary.avg_cycle_min || 0;

        fillMachines(data.machines || [], payload.machine);
        renderTargetInputs(data.machines || [], data.targets || {});
        renderTrend(data.daily || [], data.scale_max || 0);
        renderHeatmap(data.heatmap || {});
        renderRows(data.rows || []);

        statusNote.textContent =
          "(done) month=" +
          data.month +
          " cycles=" +
          (summary.total_cycles || 0) +
          " avg=" +
          (summary.avg_cycle_min || 0) +
          " min";
      })
      .catch(function (error) {
        clearTimeout(timeoutId);
        var msg =
          error.name === "AbortError"
            ? "Request timeout after 120s."
            : error.message;
        statusNote.textContent = "(failed) " + msg;
        trendList.innerHTML = "";
        heatmapHead.innerHTML = "";
        heatmapBody.innerHTML = "";
        detailRows.innerHTML = "";
      });
  }

  detailRows.addEventListener("click", function (event) {
    var btn = event.target.closest("[data-row-idx]");
    if (!btn) return;
    openDetails(Number(btn.dataset.rowIdx));
  });

  modalClose.addEventListener("click", closeModal);
  modal.addEventListener("click", function (event) {
    if (event.target === modal) closeModal();
  });

  monthFilter.addEventListener("change", loadData);
  machineFilter.addEventListener("change", loadData);

  if (!monthFilter.value && DEFAULT_MONTH) {
    monthFilter.value = DEFAULT_MONTH;
  }

  loadData();
});
