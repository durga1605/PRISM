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

  function bindExportButtons(mode) {
    var csvButton = document.getElementById("exportCSV");
    var excelButton = document.getElementById("exportExcel");
    var pdfButton = document.getElementById("exportPDF");

    if (csvButton) {
      csvButton.onclick = function () {
        window.exportLogsToCSV(mode);
      };
    }
    if (excelButton) {
      excelButton.onclick = function () {
        window.exportLogsToExcel(mode);
      };
    }
    if (pdfButton) {
      pdfButton.onclick = function () {
        window.exportLogsToPDF(mode);
      };
    }
  }

  function levelBadgeNode(lv) {
    var cls = "bg-secondary";
    if (lv === "SUCCESS") cls = "bg-success";
    else if (lv === "ERROR") cls = "bg-danger";
    else if (lv === "WARNING") cls = "bg-warning";
    else if (lv === "INFO") cls = "bg-info";
    var span = document.createElement("span");
    span.className = "badge " + cls;
    span.textContent = lv || "UNKNOWN";
    return span;
  }

  function setText(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  function init() {
    var cfg = document.getElementById("logsPage");
    if (!cfg) return;

    var mode = cfg.getAttribute("data-logs-mode") || "prism";
    var tableId = cfg.getAttribute("data-logs-table") || "logsTable";
    var url = cfg.getAttribute("data-logs-url") || "";
    var form = document.getElementById("logFilterForm");
    var tableEl = document.getElementById(tableId);
    if (!form || !tableEl || !url) return;

    var emptyMsg = document.getElementById("emptyMsg");
    var tableWrap = document.getElementById("logsTableWrap");
    var resetBtn = document.getElementById("resetFilter");
    var applyBtn = document.getElementById("applyFilter");
    var moduleSelect = form.elements.module;

    var defaultStart = form.elements.start_date.value;
    var defaultEnd = form.elements.end_date.value;

    var isInitialLoad = true;

    function exportToCSV(mode) {
      var filename =
        mode === "operator" ? "operator_buddy_logs.csv" : "prism_logs.csv";
      if (!currentLogsData || currentLogsData.length === 0) {
        alert("No data to export. Please apply filters first.");
        return;
      }
      var headers = [];
      var columnDefs =
        mode === "operator"
          ? [
              { data: "timestamp_display", title: "Timestamp" },
              { data: "module", title: "Module" },
              { data: "method", title: "Method" },
              { data: "level_name", title: "Level" },
              { data: "plant_code", title: "Plant Code" },
              { data: "ip_address", title: "IP Address" },
              { data: "message", title: "Message" },
              { data: "path", title: "Path" },
            ]
          : [
              { data: "timestamp_display", title: "Timestamp" },
              { data: "module", title: "Module" },
              { data: "method", title: "Method" },
              { data: "level_name", title: "Level" },
              { data: "plant_code", title: "Plant Code" },
              { data: "ip_address", title: "IP Address" },
              { data: "username", title: "User" },
              { data: "message", title: "Message" },
              { data: "path", title: "Path" },
            ];
      columnDefs.forEach(function (col) {
        headers.push(col.title);
      });
      var csvContent = [headers.join(",")];
      currentLogsData.forEach(function (row) {
        var rowData = [];
        columnDefs.forEach(function (col) {
          var val = row[col.data] || "";
          val = String(val).replace(/"/g, '""');
          if (
            val.indexOf(",") > -1 ||
            val.indexOf('"') > -1 ||
            val.indexOf("\n") > -1
          ) {
            val = '"' + val + '"';
          }
          rowData.push(val);
        });
        csvContent.push(rowData.join(","));
      });
      var blob = new Blob([csvContent.join("\n")], {
        type: "text/csv;charset=utf-8;",
      });
      var link = document.createElement("a");
      var url = URL.createObjectURL(blob);
      link.setAttribute("href", url);
      link.setAttribute("download", filename);
      link.style.visibility = "hidden";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    }

    function exportToExcel(mode) {
      var filename =
        mode === "operator" ? "operator_buddy_logs.xlsx" : "prism_logs.xlsx";
      if (!currentLogsData || currentLogsData.length === 0) {
        alert("No data to export. Please apply filters first.");
        return;
      }
      var headers = [];
      var columnDefs =
        mode === "operator"
          ? [
              { data: "timestamp_display", title: "Timestamp" },
              { data: "module", title: "Module" },
              { data: "method", title: "Method" },
              { data: "level_name", title: "Level" },
              { data: "plant_code", title: "Plant Code" },
              { data: "ip_address", title: "IP Address" },
              { data: "message", title: "Message" },
              { data: "path", title: "Path" },
            ]
          : [
              { data: "timestamp_display", title: "Timestamp" },
              { data: "module", title: "Module" },
              { data: "method", title: "Method" },
              { data: "level_name", title: "Level" },
              { data: "plant_code", title: "Plant Code" },
              { data: "ip_address", title: "IP Address" },
              { data: "username", title: "User" },
              { data: "message", title: "Message" },
              { data: "path", title: "Path" },
            ];
      columnDefs.forEach(function (col) {
        headers.push(col.title);
      });
      var wsData = [headers];
      currentLogsData.forEach(function (row) {
        var rowData = [];
        columnDefs.forEach(function (col) {
          rowData.push(row[col.data] || "");
        });
        wsData.push(rowData);
      });
      var wb = XLSX.utils.book_new();
      var ws = XLSX.utils.aoa_to_sheet(wsData);
      wb.SheetNames.push("Logs");
      wb.Sheets["Logs"] = ws;
      XLSX.writeFile(wb, filename, {
        bookType: "xlsx",
        bookSST: false,
        cellStyles: true,
        compression: true,
      });
    }

    function cell(text, className) {
      var td = document.createElement("td");
      if (className) td.className = className;
      var str = text === null || text === undefined ? "-" : String(text);
      td.textContent = str;
      if (str.length > 80) {
        td.title = str;
        td.style.cursor = "help";
        td.setAttribute("data-full", str);
        td.addEventListener("click", function () {
          if (td.classList.contains("expanded")) {
            td.textContent = str.slice(0, 80) + "…";
            td.classList.remove("expanded");
          } else {
            td.textContent = td.getAttribute("data-full");
            td.classList.add("expanded");
          }
        });
      }
      return td;
    }

    function buildRow(log) {
      var tr = document.createElement("tr");
      var levelTd = document.createElement("td");
      levelTd.appendChild(levelBadgeNode(log.level_name));
      if (mode === "operator") {
        tr.appendChild(cell(log.timestamp_display));
        tr.appendChild(cell(log.module));
        tr.appendChild(cell(log.method));
        tr.appendChild(levelTd);
        tr.appendChild(cell(log.plant_code));
        tr.appendChild(cell(log.ip_address));
        tr.appendChild(cell(log.message, "log-message"));
        tr.appendChild(cell(log.path, "log-path"));
      } else {
        tr.appendChild(cell(log.timestamp_display));
        tr.appendChild(cell(log.module));
        tr.appendChild(cell(log.method));
        tr.appendChild(levelTd);
        tr.appendChild(cell(log.plant_code));
        tr.appendChild(cell(log.ip_address));
        tr.appendChild(cell(log.username));
        tr.appendChild(cell(log.message, "log-message"));
        tr.appendChild(cell(log.path, "log-path"));
      }
      return tr;
    }

    function updateSummary(rows) {
      var error = 0,
        warning = 0,
        info = 0,
        success = 0;
      rows.forEach(function (r) {
        if (r.level_name === "ERROR") error++;
        else if (r.level_name === "WARNING") warning++;
        else if (r.level_name === "INFO") info++;
        else if (r.level_name === "SUCCESS") success++;
      });
      setText("statTotal", rows.length);
      setText("statError", error);
      setText("statWarning", warning);
      setText("statInfo", info);
      setText("statSuccess", success);
    }

    function setEmpty(isEmpty) {
      if (emptyMsg) emptyMsg.classList.toggle("is-active", isEmpty);
      if (tableWrap) tableWrap.classList.toggle("is-empty", isEmpty);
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

        var columns =
          mode === "operator"
            ? [
                { data: "timestamp_display", title: "Timestamp" },
                { data: "module", title: "Module" },
                { data: "method", title: "Method" },
                {
                  data: "level_name",
                  title: "Level",
                  render: function (data) {
                    var cls = "bg-secondary";
                    if (data === "SUCCESS") cls = "bg-success";
                    else if (data === "ERROR") cls = "bg-danger";
                    else if (data === "WARNING") cls = "bg-warning";
                    else if (data === "INFO") cls = "bg-info";
                    return (
                      '<span class="badge ' +
                      cls +
                      '">' +
                      (data || "UNKNOWN") +
                      "</span>"
                    );
                  },
                },
                { data: "plant_code", title: "Plant Code" },
                { data: "ip_address", title: "IP Address" },
                {
                  data: "message",
                  title: "Message",
                  className: "log-message",
                },
                {
                  data: "path",
                  title: "Path",
                  className: "log-path",
                },
              ]
            : [
                { data: "timestamp_display", title: "Timestamp" },
                { data: "module", title: "Module" },
                { data: "method", title: "Method" },
                {
                  data: "level_name",
                  title: "Level",
                  render: function (data) {
                    var cls = "bg-secondary";
                    if (data === "SUCCESS") cls = "bg-success";
                    else if (data === "ERROR") cls = "bg-danger";
                    else if (data === "WARNING") cls = "bg-warning";
                    else if (data === "INFO") cls = "bg-info";
                    return (
                      '<span class="badge ' +
                      cls +
                      '">' +
                      (data || "UNKNOWN") +
                      "</span>"
                    );
                  },
                },
                { data: "plant_code", title: "Plant Code" },
                { data: "ip_address", title: "IP Address" },
                { data: "username", title: "User" },
                {
                  data: "message",
                  title: "Message",
                  className: "log-message",
                },
                {
                  data: "path",
                  title: "Path",
                  className: "log-path",
                },
              ];

        dt = $(tableEl).DataTable({
          data: logs,
          columns: columns,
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
                updateSummary(data);
                setEmpty(data.length === 0);
              }
            } catch (e) {
              console.warn("drawCallback error:", e);
            }
          },
        });

        setEmpty(logs.length === 0);
      } catch (err) {
        console.error("DataTable initialization failed:", err);
        setEmpty(true);
        if (!isInitialLoad) {
          window.alert("Unable to load logs. Please try again.");
        }
      }
    }

    function updateModuleOptions(modules) {
      if (!moduleSelect || !Array.isArray(modules)) return;
      var selected = moduleSelect.value;
      moduleSelect.innerHTML = '<option value="">All modules</option>';
      modules
        .map(function (module) {
          return String(module || "").trim();
        })
        .filter(Boolean)
        .filter(function (module, index, list) {
          return list.indexOf(module) === index;
        })
        .sort(function (a, b) {
          return a.localeCompare(b);
        })
        .forEach(function (module) {
          var option = document.createElement("option");
          option.value = module;
          option.textContent = module;
          moduleSelect.appendChild(option);
        });
      if (
        Array.from(moduleSelect.options).some(function (option) {
          return option.value === selected;
        })
      ) {
        moduleSelect.value = selected;
      } else {
        moduleSelect.value = "";
      }
    }

    function currentParams() {
      var params = new URLSearchParams();
      params.append("ajax", "1");
      new FormData(form).forEach(function (value, key) {
        if (key) params.append(key, value);
      });
      return params;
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

      if (applyBtn) {
        applyBtn.disabled = true;
        applyBtn.textContent = "Loading...";
      }
      var separator = url.indexOf("?") === -1 ? "?" : "&";
      var fetchUrl = url + separator + currentParams().toString();
      console.log("Fetching URL:", fetchUrl);
      fetch(fetchUrl, {
        headers: { Accept: "application/json" },
        credentials: "same-origin",
      })
        .then(function (response) {
          console.log("Response status:", response.status, response.statusText);
          console.log("Response headers:", [...response.headers.entries()]);
          if (response.redirected) {
            console.error("Request was redirected to:", response.url);
            throw new Error("Session expired - redirected to login");
          }
          if (!response.ok)
            throw new Error(
              "HTTP " + response.status + " " + response.statusText,
            );
          var contentType = response.headers.get("content-type");
          if (contentType && !contentType.includes("application/json")) {
            return response.text().then(function (text) {
              console.error("Non-JSON response:", text.substring(0, 500));
              throw new Error(
                "Server returned non-JSON response (check console)",
              );
            });
          }
          return response.json();
        })
        .then(function (resp) {
          console.log("API Response:", resp);
          if (resp && resp.status === "success" && Array.isArray(resp.logs)) {
            initDataTable(resp.logs);
            updateModuleOptions(resp.modules);
          } else if (resp && resp.status === "error") {
            console.error("API Error:", resp.error);
            throw new Error(resp.error || "Unknown error");
          } else {
            console.warn("Unexpected response format:", resp);
            // Try to handle anyway if logs exists
            if (resp && Array.isArray(resp.logs)) {
              initDataTable(resp.logs);
              updateModuleOptions(resp.modules || []);
            } else {
              initDataTable([]);
              updateModuleOptions([]);
            }
          }
        })
        .catch(function (err) {
          console.error("Fetch error:", err);
          // Show error in the table area for visibility
          var tbody = tableEl.querySelector("tbody");
          if (tbody && isInitialLoad) {
            tbody.innerHTML =
              '<tr><td colspan="9" class="text-center text-danger">Error loading logs: ' +
              (err.message || err) +
              '. <button class="btn btn-sm btn-link" onclick="location.reload()">Retry</button></td></tr>';
          }
          if (!isInitialLoad) {
            window.alert("Unable to load logs: " + (err.message || err));
          } else {
            console.warn("Initial log load failed, will retry on filter");
            setTimeout(function () {
              if (isInitialLoad) {
                console.log("Retrying initial load...");
                bindExportButtons(mode);
                applyFilter();
              }
            }, 500);
          }
        })
        .finally(function () {
          isInitialLoad = false;
          if (applyBtn) {
            applyBtn.disabled = false;
            applyBtn.textContent = "Apply filters";
          }
        });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      applyFilter();
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        form.elements.start_date.value = defaultStart;
        form.elements.end_date.value = defaultEnd;
        form.elements.level.value = "ALL";
        form.elements.module.value = "";
        form.elements.search.value = "";
        applyFilter();
      });
    }

    bindExportButtons(mode);
    applyFilter();
  }

  window.exportLogsToCSV = function (mode) {
    var exportRows = getExportRows();
    if (!exportRows || exportRows.length === 0) {
      alert("No data to export. Please apply filters first.");
      return;
    }
    var filename =
      mode === "operator" ? "operator_buddy_logs.csv" : "prism_logs.csv";
    var headers = [];
    var columnDefs =
      mode === "operator"
        ? [
            { data: "timestamp_display", title: "Timestamp" },
            { data: "module", title: "Module" },
            { data: "method", title: "Method" },
            { data: "level_name", title: "Level" },
            { data: "plant_code", title: "Plant Code" },
            { data: "ip_address", title: "IP Address" },
            { data: "message", title: "Message" },
            { data: "path", title: "Path" },
          ]
        : [
            { data: "timestamp_display", title: "Timestamp" },
            { data: "module", title: "Module" },
            { data: "method", title: "Method" },
            { data: "level_name", title: "Level" },
            { data: "plant_code", title: "Plant Code" },
            { data: "ip_address", title: "IP Address" },
            { data: "username", title: "User" },
            { data: "message", title: "Message" },
            { data: "path", title: "Path" },
          ];
    columnDefs.forEach(function (col) {
      headers.push(col.title);
    });
    var csvContent = [headers.join(",")];
    exportRows.forEach(function (row) {
      var rowData = [];
      columnDefs.forEach(function (col) {
        var val = row[col.data] || "";
        val = String(val).replace(/"/g, '""');
        if (
          val.indexOf(",") > -1 ||
          val.indexOf('"') > -1 ||
          val.indexOf("\n") > -1
        ) {
          val = '"' + val + '"';
        }
        rowData.push(val);
      });
      csvContent.push(rowData.join(","));
    });
    var blob = new Blob(["\uFEFF" + csvContent.join("\n")], {
      type: "text/csv;charset=utf-8;",
    });
    var link = document.createElement("a");
    var url = URL.createObjectURL(blob);
    link.setAttribute("href", url);
    link.setAttribute("download", filename);
    link.style.visibility = "hidden";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  window.exportLogsToExcel = function (mode) {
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
    var filename =
      mode === "operator" ? "operator_buddy_logs.xlsx" : "prism_logs.xlsx";
    var headers = [];
    var columnDefs =
      mode === "operator"
        ? [
            { data: "timestamp_display", title: "Timestamp" },
            { data: "module", title: "Module" },
            { data: "method", title: "Method" },
            { data: "level_name", title: "Level" },
            { data: "plant_code", title: "Plant Code" },
            { data: "ip_address", title: "IP Address" },
            { data: "message", title: "Message" },
            { data: "path", title: "Path" },
          ]
        : [
            { data: "timestamp_display", title: "Timestamp" },
            { data: "module", title: "Module" },
            { data: "method", title: "Method" },
            { data: "level_name", title: "Level" },
            { data: "plant_code", title: "Plant Code" },
            { data: "ip_address", title: "IP Address" },
            { data: "username", title: "User" },
            { data: "message", title: "Message" },
            { data: "path", title: "Path" },
          ];
    columnDefs.forEach(function (col) {
      headers.push(col.title);
    });
    var reportTitle =
      mode === "operator" ? "OPERATOR BUDDY LOGS" : "PRISM LOGS";
    var generatedAt = new Date().toLocaleString();
    var wsData = [
      [reportTitle],
      ["Generated: " + generatedAt],
      ["Records: " + exportRows.length],
      [],
      headers,
    ];
    exportRows.forEach(function (row) {
      var rowData = [];
      columnDefs.forEach(function (col) {
        rowData.push(row[col.data] || "");
      });
      wsData.push(rowData);
    });
    var wb = XLSX.utils.book_new();
    var ws = XLSX.utils.aoa_to_sheet(wsData);
    var lastCol = XLSX.utils.encode_col(columnDefs.length - 1);
    ws["!merges"] = [
      { s: { r: 0, c: 0 }, e: { r: 0, c: columnDefs.length - 1 } },
      { s: { r: 1, c: 0 }, e: { r: 1, c: columnDefs.length - 1 } },
      { s: { r: 2, c: 0 }, e: { r: 2, c: columnDefs.length - 1 } },
    ];
    ws["!autofilter"] = {
      ref: "A5:" + lastCol + wsData.length,
    };
    ws["!cols"] = columnDefs.map(function (col) {
      var width = col.title === "Message" || col.title === "Path" ? 45 : 22;
      return { wch: width };
    });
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

    var headerStyle = {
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
    var titleStyle = {
      font: { bold: true, sz: 16, color: { rgb: "FFFFFF" } },
      fill: { fgColor: { rgb: "1F4E78" }, patternType: "solid" },
      alignment: { horizontal: "center", vertical: "center" },
    };
    var metaStyle = {
      font: { color: { rgb: "44546A" }, italic: true },
      fill: { fgColor: { rgb: "D9EAF7" }, patternType: "solid" },
      alignment: { horizontal: "left", vertical: "center" },
    };
    for (var titleCol = 0; titleCol < columnDefs.length; titleCol++) {
      var titleAddress = XLSX.utils.encode_cell({ r: 0, c: titleCol });
      if (!ws[titleAddress]) {
        ws[titleAddress] = { t: "s", v: "" };
      }
      ws[titleAddress].s = titleStyle;
    }
    ws["A2"].s = metaStyle;
    ws["A3"].s = metaStyle;
    for (var c = 0; c < columnDefs.length; c++) {
      var headerCell = XLSX.utils.encode_cell({ r: 4, c: c });
      if (ws[headerCell]) ws[headerCell].s = headerStyle;
    }
    for (var r = 5; r < wsData.length; r++) {
      for (var c2 = 0; c2 < columnDefs.length; c2++) {
        var cellAddress = XLSX.utils.encode_cell({ r: r, c: c2 });
        if (!ws[cellAddress]) continue;
        ws[cellAddress].s = {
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
    wb.SheetNames.push("Logs");
    wb.Sheets["Logs"] = ws;
    XLSX.writeFile(wb, filename);
  };

  window.exportLogsToPDF = function (mode) {
    var exportRows = getExportRows();
    if (!exportRows || exportRows.length === 0) {
      alert("No data to export. Please apply filters first.");
      return;
    }
    var filename =
      mode === "operator" ? "operator_buddy_logs.pdf" : "prism_logs.pdf";
    var headers = [];
    var columnDefs =
      mode === "operator"
        ? [
            { data: "timestamp_display", title: "Timestamp" },
            { data: "module", title: "Module" },
            { data: "method", title: "Method" },
            { data: "level_name", title: "Level" },
            { data: "plant_code", title: "Plant Code" },
            { data: "ip_address", title: "IP Address" },
            { data: "message", title: "Message" },
            { data: "path", title: "Path" },
          ]
        : [
            { data: "timestamp_display", title: "Timestamp" },
            { data: "module", title: "Module" },
            { data: "method", title: "Method" },
            { data: "level_name", title: "Level" },
            { data: "plant_code", title: "Plant Code" },
            { data: "ip_address", title: "IP Address" },
            { data: "username", title: "User" },
            { data: "message", title: "Message" },
            { data: "path", title: "Path" },
          ];
    columnDefs.forEach(function (col) {
      headers.push(col.title);
    });
    var body = [];
    exportRows.forEach(function (row) {
      var rowData = [];
      columnDefs.forEach(function (col) {
        rowData.push(row[col.data] || "");
      });
      body.push(rowData);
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
    doc.text(
      mode === "operator" ? "OPERATOR BUDDY LOGS" : "PRISM LOGS",
      14,
      12,
    );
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
      tableWidth: "auto",
      theme: "grid",
      didParseCell: function (data) {
        if (data.section === "body" && headers[data.column.index] === "Level") {
          var level = String(data.cell.raw || "").toUpperCase();
          if (level === "ERROR") data.cell.styles.textColor = [220, 38, 38];
          else if (level === "WARNING")
            data.cell.styles.textColor = [180, 83, 9];
          else if (level === "SUCCESS")
            data.cell.styles.textColor = [22, 163, 74];
          else if (level === "INFO")
            data.cell.styles.textColor = [14, 165, 233];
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
    doc.save(filename);
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
