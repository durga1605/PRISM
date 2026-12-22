(function () {
  "use strict";

  var PAGE_SIZE = 25;

  function setText(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  function statusBadge(status) {
    var span = document.createElement("span");
    var normalized = String(status || "").toUpperCase();
    var cls = "bg-secondary";
    if (normalized === "SENT" || normalized === "SUCCESS") cls = "bg-success";
    else if (normalized === "FAILED" || normalized === "ERROR")
      cls = "bg-danger";
    else if (normalized === "WARNING") cls = "bg-warning";
    span.className = "badge " + cls;
    span.textContent = status || "-";
    return span;
  }

  function cell(value) {
    var td = document.createElement("td");
    var text = value === null || value === undefined ? "-" : String(value);
    td.textContent = text;
    if (text.length > 80) {
      td.textContent = text.slice(0, 80) + "...";
      td.title = text;
    }
    return td;
  }

  function init() {
    var page = document.getElementById("mqttLogsPage");
    var form = document.getElementById("mqttLogFilterForm");
    var table = document.getElementById("kpmMqttLogsTable");
    if (!page || !form || !table) return;

    var url = page.getAttribute("data-logs-url");
    var tbody = table.querySelector("tbody");
    var applyButton = document.getElementById("mqttApplyFilter");
    var resetButton = document.getElementById("mqttResetFilter");
    var prevButton = document.getElementById("mqttPrevPage");
    var nextButton = document.getElementById("mqttNextPage");
    var logs = [];
    var currentPage = 0;
    var defaultStart = form.elements.start_date.value;
    var defaultEnd = form.elements.end_date.value;

    function updateOptions(name, values) {
      var select = form.elements[name];
      if (!select || !Array.isArray(values)) return;
      var selected = select.value;
      var labels = {
        machine: "All machines",
        status: "All statuses",
        command: "All commands",
      };
      select.innerHTML = '<option value="">' + labels[name] + "</option>";
      values.forEach(function (value) {
        var option = document.createElement("option");
        option.value = value;
        option.textContent = value;
        select.appendChild(option);
      });
      if (
        Array.from(select.options).some(function (option) {
          return option.value === selected;
        })
      ) {
        select.value = selected;
      }
    }

    function render() {
      var totalPages = Math.max(1, Math.ceil(logs.length / PAGE_SIZE));
      if (currentPage > totalPages - 1) currentPage = totalPages - 1;
      var start = currentPage * PAGE_SIZE;
      var pageLogs = logs.slice(start, start + PAGE_SIZE);
      tbody.innerHTML = "";

      pageLogs.forEach(function (log) {
        var tr = document.createElement("tr");
        tr.appendChild(cell(log.created_at));
        tr.appendChild(cell(log.machine_id));
        tr.appendChild(cell(log.signal));
        tr.appendChild(cell(log.command));
        var statusTd = document.createElement("td");
        statusTd.appendChild(statusBadge(log.status));
        tr.appendChild(statusTd);
        tr.appendChild(cell(log.topic));
        tr.appendChild(cell(log.broker));
        tr.appendChild(cell(log.source));
        tr.appendChild(cell(log.reason));
        var payload = log.request_payload;
        if (payload && typeof payload === "object")
          payload = JSON.stringify(payload);
        tr.appendChild(cell(payload));
        tbody.appendChild(tr);
      });

      var sent = 0;
      logs.forEach(function (log) {
        if (String(log.status || "").toUpperCase() === "SENT") sent++;
      });
      setText("mqttStatTotal", logs.length);
      setText("mqttStatSent", sent);
      setText("mqttStatOther", logs.length - sent);
      setText(
        "mqttLogsInfo",
        logs.length
          ? "Showing " +
              (start + 1) +
              "-" +
              (start + pageLogs.length) +
              " of " +
              logs.length
          : "No logs",
      );
      prevButton.disabled = currentPage <= 0;
      nextButton.disabled = currentPage >= totalPages - 1;
      document
        .getElementById("mqttLogsTableWrap")
        .classList.toggle("is-empty", logs.length === 0);
      document
        .getElementById("mqttLogsPager")
        .classList.toggle("is-empty", logs.length === 0);
      document
        .getElementById("mqttEmptyMsg")
        .classList.toggle("is-active", logs.length === 0);
    }

    function applyFilter() {
      var start = form.elements.start_date.value;
      var end = form.elements.end_date.value;
      if (start && end && start > end) {
        window.alert(
          "The 'From' date and time cannot be after the 'To' date and time.",
        );
        return;
      }
      var params = new URLSearchParams();
      params.append("ajax", "1");
      new FormData(form).forEach(function (value, key) {
        if (key) params.append(key, value);
      });
      applyButton.disabled = true;
      applyButton.textContent = "Loading...";
      var separator = url.indexOf("?") === -1 ? "?" : "&";
      fetch(url + separator + params.toString(), {
        headers: { Accept: "application/json" },
      })
        .then(function (response) {
          if (!response.ok) throw new Error("HTTP " + response.status);
          return response.json();
        })
        .then(function (response) {
          logs = response.logs || [];
          currentPage = 0;
          updateOptions("machine", response.machines);
          updateOptions("status", response.statuses);
          updateOptions("command", response.commands);
          render();
        })
        .catch(function () {
          window.alert("Unable to load KPM MQTT logs.");
        })
        .finally(function () {
          applyButton.disabled = false;
          applyButton.textContent = "Apply filters";
        });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      applyFilter();
    });
    resetButton.addEventListener("click", function () {
      form.elements.start_date.value = defaultStart;
      form.elements.end_date.value = defaultEnd;
      form.elements.machine.value = "";
      form.elements.status.value = "";
      form.elements.command.value = "";
      form.elements.search.value = "";
      applyFilter();
    });
    prevButton.addEventListener("click", function () {
      if (currentPage > 0) {
        currentPage -= 1;
        render();
      }
    });
    nextButton.addEventListener("click", function () {
      var totalPages = Math.max(1, Math.ceil(logs.length / PAGE_SIZE));
      if (currentPage < totalPages - 1) {
        currentPage += 1;
        render();
      }
    });
    applyFilter();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
