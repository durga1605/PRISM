(function () {
  "use strict";

  var dt = null;
  var currentLogsData = [];

  function getExportRows() {
    if (dt && typeof dt.rows === "function") {
      return dt.rows({ search: "applied" }).data().toArray();
    }
    return currentLogsData || [];
  }

  function bindExportButtons() {
    var csvButton = document.getElementById("exportCSV");
    var excelButton = document.getElementById("exportExcel");
    var pdfButton = document.getElementById("exportPDF");

    if (csvButton) csvButton.onclick = window.exportMqttLogsToCSV;
    if (excelButton) excelButton.onclick = window.exportMqttLogsToExcel;
    if (pdfButton) pdfButton.onclick = window.exportMqttLogsToPDF;
  }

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

  function init() {
    var page = document.getElementById("mqttLogsPage");
    var form = document.getElementById("mqttLogFilterForm");
    var table = document.getElementById("kpmMqttLogsTable");
    if (!page || !form || !table) return;

    var url = page.getAttribute("data-logs-url");
    var applyButton = document.getElementById("mqttApplyFilter");
    var resetButton = document.getElementById("mqttResetFilter");
    var defaultStart = form.elements.start_date.value;
    var defaultEnd = form.elements.end_date.value;

    var isInitialLoad = true;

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

    function initDataTable(logs) {
      currentLogsData = logs || [];
      if (typeof $ === "undefined" || !$.fn.DataTable) {
        console.warn("DataTables not ready, retrying...");
        setTimeout(function () {
          initDataTable(logs);
        }, 100);
        return;
      }

      try {
        if (dt) {
          dt.clear();
          dt.rows.add(logs);
          dt.draw();
          return;
        }

        dt = $(table).DataTable({
          data: logs,
          columns: [
            { data: "created_at", title: "Timestamp" },
            { data: "machine_id", title: "Machine" },
            { data: "signal", title: "Signal" },
            { data: "command", title: "Command" },
            {
              data: "status",
              title: "Status",
              render: function (data) {
                var normalized = String(data || "").toUpperCase();
                var cls = "bg-secondary";
                if (normalized === "SENT" || normalized === "SUCCESS")
                  cls = "bg-success";
                else if (normalized === "FAILED" || normalized === "ERROR")
                  cls = "bg-danger";
                else if (normalized === "WARNING") cls = "bg-warning";
                return (
                  '<span class="badge ' + cls + '">' + (data || "-") + "</span>"
                );
              },
            },
            { data: "topic", title: "Topic" },
            { data: "broker", title: "Broker" },
            { data: "source", title: "Source" },
            { data: "reason", title: "Reason" },
            {
              data: "request_payload",
              title: "Payload",
              render: function (data) {
                if (data && typeof data === "object")
                  data = JSON.stringify(data);
                return data || "-";
              },
            },
          ],
          scrollX: true,
          scrollCollapse: true,
          pageLength: 25,
          lengthMenu: [
            [10, 25, 50, 100],
            [10, 25, 50, 100],
          ],
          paging: true,
          searching: true,
          ordering: true,
          order: [[0, "desc"]],
          info: true,
          autoWidth: false,
          responsive: false,
          language: {
            search: "_INPUT_",
            searchPlaceholder: "Search...",
            lengthMenu: "_MENU_ records per page",
            info: "Showing _START_ to _END_ of _TOTAL_ entries",
            paginate: {
              first: "First",
              last: "Last",
              next: "Next",
              previous: "Previous",
            },
          },
          dom:
            '<"row"<"col-sm-12 col-md-6"l><"col-sm-12 col-md-6"f>>' +
            '<"row"<"col-sm-12"tr>>' +
            '<"row"<"col-sm-12 col-md-5"i><"col-sm-12 col-md-7"p>>',
          initComplete: function () {
            var api = this.api();
            api.columns.adjust();
          },
          drawCallback: function () {
            try {
              var api = this.api();
              api.columns.adjust();
              if (api && typeof api.rows === "function") {
                var data = api.rows({ search: "applied" }).data().toArray();
                var sent = 0;
                data.forEach(function (log) {
                  if (String(log.status || "").toUpperCase() === "SENT") sent++;
                });
                setText("mqttStatTotal", data.length);
                setText("mqttStatSent", sent);
                setText("mqttStatOther", data.length - sent);
                document
                  .getElementById("mqttLogsTableWrap")
                  .classList.toggle("is-empty", data.length === 0);
                document
                  .getElementById("mqttEmptyMsg")
                  .classList.toggle("is-active", data.length === 0);
              }
            } catch (e) {
              console.warn("MQTT drawCallback error:", e);
            }
          },
        });

        document
          .getElementById("mqttLogsTableWrap")
          .classList.toggle("is-empty", logs.length === 0);
        document
          .getElementById("mqttEmptyMsg")
          .classList.toggle("is-active", logs.length === 0);
      } catch (err) {
        console.error("DataTable initialization failed:", err);
        document
          .getElementById("mqttLogsTableWrap")
          .classList.toggle("is-empty", true);
        document
          .getElementById("mqttEmptyMsg")
          .classList.toggle("is-active", true);
        if (!isInitialLoad) {
          window.alert("Unable to load KPM MQTT logs. Please try again.");
        }
      }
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
          console.log("MQTT API Response:", response);
          var logs = response.logs || [];
          initDataTable(logs);
          updateOptions("machine", response.machines);
          updateOptions("status", response.statuses);
          updateOptions("command", response.commands);
        })
        .catch(function (err) {
          console.error("MQTT Fetch error:", err);
          if (!isInitialLoad) {
            window.alert(
              "Unable to load KPM MQTT logs: " + (err.message || err),
            );
          } else {
            console.warn("Initial MQTT log load failed, will retry on filter");
            setTimeout(function () {
              if (isInitialLoad) {
                console.log("Retrying initial MQTT load...");
                bindExportButtons();
                applyFilter();
              }
            }, 500);
          }
        })
        .finally(function () {
          isInitialLoad = false;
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
    bindExportButtons();
    applyFilter();
  }

  window.exportMqttLogsToCSV = function () {
    var exportRows = getExportRows();
    if (!exportRows || exportRows.length === 0) {
      alert("No data to export. Please apply filters first.");
      return;
    }
    var headers = [
      "Timestamp",
      "Machine",
      "Signal",
      "Command",
      "Status",
      "Topic",
      "Broker",
      "Source",
      "Reason",
      "Payload",
    ];
    var csvContent = [headers.join(",")];
    exportRows.forEach(function (row) {
      var rowData = [
        row.created_at || "",
        row.machine_id || "",
        row.signal || "",
        row.command || "",
        row.status || "",
        row.topic || "",
        row.broker || "",
        row.source || "",
        row.reason || "",
        typeof row.request_payload === "object"
          ? JSON.stringify(row.request_payload)
          : row.request_payload || "",
      ];
      var escapedData = rowData.map(function (val) {
        val = String(val).replace(/"/g, '""');
        if (
          val.indexOf(",") > -1 ||
          val.indexOf('"') > -1 ||
          val.indexOf("\n") > -1
        ) {
          val = '"' + val + '"';
        }
        return val;
      });
      csvContent.push(escapedData.join(","));
    });
    var blob = new Blob(["\uFEFF" + csvContent.join("\n")], {
      type: "text/csv;charset=utf-8;",
    });
    var link = document.createElement("a");
    var url = URL.createObjectURL(blob);
    link.setAttribute("href", url);
    link.setAttribute("download", "kpm_mqtt_logs.csv");
    link.style.visibility = "hidden";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  window.exportMqttLogsToExcel = function () {
    var exportRows = getExportRows();
    if (!exportRows || exportRows.length === 0) {
      alert("No data to export. Please apply filters first.");
      return;
    }
    if (typeof XLSX === "undefined") {
      alert(
        "Excel export library is not loaded. Please refresh and try again.",
      );
      return;
    }
    var headers = [
      "Timestamp",
      "Machine",
      "Signal",
      "Command",
      "Status",
      "Topic",
      "Broker",
      "Source",
      "Reason",
      "Payload",
    ];
    var wsData = [
      ["KPM MQTT LOGS"],
      ["Generated: " + new Date().toLocaleString()],
      ["Records: " + exportRows.length],
      [],
      headers,
    ];
    exportRows.forEach(function (row) {
      wsData.push([
        row.created_at || "",
        row.machine_id || "",
        row.signal || "",
        row.command || "",
        row.status || "",
        row.topic || "",
        row.broker || "",
        row.source || "",
        row.reason || "",
        typeof row.request_payload === "object"
          ? JSON.stringify(row.request_payload)
          : row.request_payload || "",
      ]);
    });
    var wb = XLSX.utils.book_new();
    var ws = XLSX.utils.aoa_to_sheet(wsData);
    ws["!merges"] = [
      { s: { r: 0, c: 0 }, e: { r: 0, c: 9 } },
      { s: { r: 1, c: 0 }, e: { r: 1, c: 9 } },
      { s: { r: 2, c: 0 }, e: { r: 2, c: 9 } },
    ];
    ws["!autofilter"] = { ref: "A5:J" + wsData.length };
    ws["!cols"] = [
      { wch: 24 },
      { wch: 18 },
      { wch: 18 },
      { wch: 18 },
      { wch: 12 },
      { wch: 30 },
      { wch: 20 },
      { wch: 18 },
      { wch: 30 },
      { wch: 45 },
    ];
    ws["!freeze"] = {
      xSplit: 0,
      ySplit: 5,
      topLeftCell: "A6",
      activePane: "bottomLeft",
      state: "frozen",
    };
    ws["!views"] = [{ state: "frozen", ySplit: 5, topLeftCell: "A6" }];
    ws["!rows"] = [
      { hpt: 28 },
      { hpt: 20 },
      { hpt: 20 },
      { hpt: 8 },
      { hpt: 24 },
    ];
    ws["A1"].s = {
      font: { bold: true, sz: 16, color: { rgb: "FFFFFF" } },
      fill: { fgColor: { rgb: "1F4E78" }, patternType: "solid" },
      alignment: { horizontal: "center", vertical: "center" },
    };
    for (var titleCol = 1; titleCol < headers.length; titleCol++) {
      var titleAddress = XLSX.utils.encode_cell({ r: 0, c: titleCol });
      if (!ws[titleAddress]) {
        ws[titleAddress] = { t: "s", v: "" };
      }
      ws[titleAddress].s = {
        font: { bold: true, sz: 16, color: { rgb: "FFFFFF" } },
        fill: { fgColor: { rgb: "1F4E78" }, patternType: "solid" },
        alignment: { horizontal: "center", vertical: "center" },
      };
    }
    ws["A2"].s = {
      font: { color: { rgb: "44546A" }, italic: true },
      fill: { fgColor: { rgb: "D9EAF7" }, patternType: "solid" },
    };
    ws["A3"].s = {
      font: { color: { rgb: "44546A" }, italic: true },
      fill: { fgColor: { rgb: "D9EAF7" }, patternType: "solid" },
    };
    var mqttHeaderStyle = {
      font: { bold: true, sz: 11, color: { rgb: "FFFFFF" } },
      fill: { fgColor: { rgb: "1F4E78" }, patternType: "solid" },
      alignment: {
        horizontal: "center",
        vertical: "center",
        wrapText: true,
      },
      border: {
        top: { style: "medium", color: { rgb: "17365D" } },
        bottom: { style: "medium", color: { rgb: "17365D" } },
        left: { style: "thin", color: { rgb: "FFFFFF" } },
        right: { style: "thin", color: { rgb: "FFFFFF" } },
      },
    };
    for (var c = 0; c < headers.length; c++) {
      var mqttHeader = XLSX.utils.encode_cell({ r: 4, c: c });
      if (ws[mqttHeader]) ws[mqttHeader].s = mqttHeaderStyle;
    }
    for (var r = 5; r < wsData.length; r++) {
      for (var c2 = 0; c2 < headers.length; c2++) {
        var address = XLSX.utils.encode_cell({ r: r, c: c2 });
        if (!ws[address]) continue;
        ws[address].s = {
          alignment: { vertical: "top", wrapText: true },
          fill: {
            fgColor: { rgb: r % 2 === 0 ? "F7F9FC" : "FFFFFF" },
            patternType: "solid",
          },
          border: {
            bottom: { style: "hair", color: { rgb: "D9E2F3" } },
          },
        };
      }
    }
    wb.SheetNames.push("MQTT Logs");
    wb.Sheets["MQTT Logs"] = ws;
    XLSX.writeFile(wb, "kpm_mqtt_logs.xlsx", {
      bookType: "xlsx",
      bookSST: false,
      cellStyles: true,
      compression: true,
    });
  };

  window.exportMqttLogsToPDF = function () {
    var exportRows = getExportRows();
    if (!exportRows || exportRows.length === 0) {
      alert("No data to export. Please apply filters first.");
      return;
    }
    var headers = [
      "Timestamp",
      "Machine",
      "Signal",
      "Command",
      "Status",
      "Topic",
      "Broker",
      "Source",
      "Reason",
      "Payload",
    ];
    var body = [];
    exportRows.forEach(function (row) {
      body.push([
        row.created_at || "",
        row.machine_id || "",
        row.signal || "",
        row.command || "",
        row.status || "",
        row.topic || "",
        row.broker || "",
        row.source || "",
        row.reason || "",
        typeof row.request_payload === "object"
          ? JSON.stringify(row.request_payload)
          : row.request_payload || "",
      ]);
    });
    var jsPDF = window.jspdf && window.jspdf.jsPDF;
    if (typeof jsPDF !== "function") {
      alert("PDF export library is not loaded. Please refresh and try again.");
      return;
    }
    var doc = new jsPDF("l", "mm", "a4");
    doc.setFillColor(31, 78, 121);
    doc.rect(0, 0, 297, 18, "F");
    doc.setTextColor(255, 255, 255);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(16);
    doc.text("KPM MQTT LOGS", 14, 12);
    doc.setTextColor(70, 84, 104);
    doc.setFont("helvetica", "normal");
    doc.setFontSize(8);
    doc.text("Generated: " + new Date().toLocaleString(), 14, 23);
    doc.text("Records: " + exportRows.length, 245, 23);
    if (typeof doc.autoTable !== "function") {
      alert("PDF table library is not loaded. Please refresh and try again.");
      return;
    }
    doc.autoTable({
      head: [headers],
      body: body,
      startY: 28,
      margin: { left: 8, right: 8, top: 26, bottom: 14 },
      styles: {
        fontSize: 7,
        cellPadding: 2,
        valign: "middle",
        overflow: "linebreak",
        textColor: [51, 65, 85],
      },
      headStyles: {
        fillColor: [47, 117, 181],
        textColor: [255, 255, 255],
        fontStyle: "bold",
        halign: "center",
      },
      alternateRowStyles: { fillColor: [245, 247, 250] },
      showHead: "everyPage",
      theme: "grid",
      didParseCell: function (data) {
        if (
          data.section === "body" &&
          headers[data.column.index] === "Status"
        ) {
          var status = String(data.cell.raw || "").toUpperCase();
          if (status === "ERROR" || status === "FAILED")
            data.cell.styles.textColor = [220, 38, 38];
          else if (status === "WARNING")
            data.cell.styles.textColor = [180, 83, 9];
          else if (status === "SUCCESS" || status === "SENT")
            data.cell.styles.textColor = [22, 163, 74];
          data.cell.styles.fontStyle = "bold";
        }
      },
      didDrawPage: function () {
        var pageSize = doc.internal.pageSize;
        var pageHeight = pageSize.getHeight();
        var pageWidth = pageSize.getWidth();
        doc.setDrawColor(203, 213, 225);
        doc.line(8, pageHeight - 10, pageWidth - 8, pageHeight - 10);
        doc.setFont("helvetica", "normal");
        doc.setFontSize(8);
        doc.setTextColor(100, 116, 139);
        doc.text(
          "Page " + doc.internal.getNumberOfPages(),
          pageWidth - 8,
          pageHeight - 6,
          { align: "right" },
        );
      },
    });
    doc.save("kpm_mqtt_logs.pdf");
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
