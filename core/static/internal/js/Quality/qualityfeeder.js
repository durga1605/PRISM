(function () {
  const meta = document.getElementById("qualityfeeder-meta")?.dataset || {};
  const URL_FILTER = meta.urlFilter || "";
  const URL_APPROVE = meta.urlApprove || "";
  const URL_LOOKUPS = meta.urlLookups || "";
  // Application login employee code only (never DB operator_id)
  let LOGIN_EMPNO = (meta.loginEmpno || "").trim();

  const ALWAYS_REQUIRED = [
    "EMPNO",
    "PLANT",
    "PARTNO",
    "MATERIAL",
    "WONO",
    "DATE",
    "MATERIAL_DESCRIPTION",
    "OKQTY",
    "QTU",
  ];

  // Always editable when row is not Approved (clear QA entry fields)
  const ALWAYS_EDITABLE_WHEN_OPEN = new Set([
    "LOCATION",
    "TYPE",
    "DEF",
    "CAUSE",
    "REASON",
    "CFLAG",
    "QTU",
    "REWORK",
  ]);

  const sapLookupsCache = {};
  const lookupsInFlight = {};
  const lookupsAttempted = {};

  function formatEmpno(raw) {
    const v = String(raw || "").trim();
    if (!v) return "";
    return v.length >= 6 ? v.slice(-6) : v.padStart(6, "0");
  }

  function resolveLoginEmpno(trace) {
    // Prefer session login from meta / filter / row.login_empno — never operator_id
    const fromMeta = formatEmpno(LOGIN_EMPNO);
    if (fromMeta) return fromMeta;
    const fromRow = formatEmpno(trace && trace.login_empno);
    if (fromRow) {
      LOGIN_EMPNO = String(trace.login_empno || "").trim();
      return fromRow;
    }
    return "";
  }

  function flattenTrace(trace) {
    const isApproved = (trace.status || "") === "Approved";
    const totalRejected =
      trace.total_rejected != null
        ? Number(trace.total_rejected)
        : Number(trace.rejected_count || 0);
    const loginEmp = resolveLoginEmpno(trace);

    const row = {
      machine_id: trace.machine_id || "",
      work_order: trace.work_order || "",
      sap_plant_code: trace.sap_plant_code || "",
      material_code: trace.material_code || "",
      machine_description: trace.machine_description || "",
      wo_qty: trace.wo_qty || 0,
      partial_qty: trace.partial_qty || 0,
      rejected_count: trace.rejected_count || 0,
      total_rejected: totalRejected,
      status: trace.status || "",
      timestamp: trace.timestamp || "",
      is_approved: isApproved,
      login_empno: loginEmp,
      REJECTION: String(totalRejected),
      REWORK: "0",
      EMPNO: loginEmp,
    };

    (trace.sap_fields || []).forEach(function (field) {
      if (field.name === "EMPNO") {
        // Never take EMPNO from DB / sap_fields
        return;
      }
      row[field.name] = field.value != null ? String(field.value) : "";
      row["_edit_" + field.name] = !!(field.editable && !isApproved);
      if (field.is_rework) {
        row.REWORK = field.value != null ? String(field.value) : "0";
      }
      if (field.is_rejection) {
        row.REJECTION =
          field.value != null ? String(field.value) : String(totalRejected);
      }
    });

    row.EMPNO = loginEmp || resolveLoginEmpno(trace);
    const rework = parseInt(row.REWORK, 10) || 0;
    row.REJECTION = String(Math.max(totalRejected - rework, 0));
    if (!row.QTU) row.QTU = totalRejected > 0 ? "REJECTION" : "OK";
    if (row.CFLAG == null || row.CFLAG === undefined) row.CFLAG = "";

    return row;
  }

  function isCflagFetchMode(data) {
    return !(data.CFLAG || "").trim();
  }

  function shouldFetchSapLookups(data) {
    if (!needsSapLookups(data)) return false;
    return isCflagFetchMode(data);
  }

  function lookupCacheKey(data) {
    return [
      data.PLANT || data.sap_plant_code || "",
      data.MATERIAL || data.material_code || "",
      data.WONO || data.work_order || "",
      data.QTU || "",
    ].join("|");
  }

  function lookupValuesForField(data, field) {
    const items = lookupItems(data, field);
    if (!items.length) return null;
    const values = {};
    items.forEach(function (item) {
      values[item.value] = item.label || item.value;
    });
    return values;
  }

  function needsSapLookups(data) {
    const qtu = (data.QTU || "").toUpperCase();
    return qtu === "REJECTION" || qtu === "REWORK";
  }

  function buildLookupPostData(data) {
    return {
      EMPNO: formatEmpno(LOGIN_EMPNO),
      PLANT: data.PLANT || data.sap_plant_code || "",
      LOCATION: data.LOCATION || "",
      TYPE: data.TYPE || "",
      PARTNO: data.PARTNO || "",
      MATERIAL: data.MATERIAL || data.material_code || "",
      WONO: data.WONO || data.work_order || "",
      DATE: data.DATE || "",
      MATERIAL_DESCRIPTION:
        data.MATERIAL_DESCRIPTION || data.machine_description || "",
      QUALITY: data.QUALITY || String(data.wo_qty || ""),
      OKQTY: data.OKQTY || "",
      QTU: data.QTU || "",
      REJREW: data.REWORK || data.REJECTION || "0",
      CFLAG: "",
      DEF: "",
      CAUSE: "",
      REASON: "",
    };
  }

  function fetchSapLookupsForRow(row, options) {
    const opts = options || {};
    const data = row.getData();
    if (!shouldFetchSapLookups(data)) return Promise.resolve(null);

    const key = lookupCacheKey(data);
    if (Object.prototype.hasOwnProperty.call(sapLookupsCache, key)) {
      lookupsAttempted[key] = true;
      return Promise.resolve(sapLookupsCache[key]);
    }
    if (lookupsInFlight[key]) return lookupsInFlight[key];

    lookupsInFlight[key] = $.ajax({
      url: URL_LOOKUPS,
      type: "POST",
      data: buildLookupPostData(data),
      dataType: "json",
      timeout: 90000,
      headers: { "X-CSRFToken": getCSRFToken() },
    })
      .then(function (resp) {
        sapLookupsCache[key] = resp.lookups || {};
        lookupsAttempted[key] = true;
        reformatRowsForLookupKey(key);
        return sapLookupsCache[key];
      })
      .catch(function (xhr) {
        lookupsAttempted[key] = true;
        const msg =
          (xhr.responseJSON && xhr.responseJSON.error) ||
          (xhr.statusText === "timeout"
            ? "SAP lookup timed out."
            : "Could not load DEF/CAUSE/REASON from SAP.");
        if (!opts.silent && typeof Swal !== "undefined" && !Swal.isVisible()) {
          Swal.fire({
            icon: "warning",
            title: "SAP lookup",
            text: msg + " You can still type codes manually.",
          });
        }
        sapLookupsCache[key] = {};
        reformatRowsForLookupKey(key);
        return sapLookupsCache[key];
      })
      .always(function () {
        delete lookupsInFlight[key];
      });

    return lookupsInFlight[key];
  }

  function isRowEditable(data) {
    return !data.is_approved && data.status !== "Approved";
  }

  function canEditField(cell, fieldName) {
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) return false;
    if (
      fieldName === "EMPNO" ||
      fieldName === "QUALITY" ||
      fieldName === "REJECTION"
    ) {
      return false;
    }
    if (ALWAYS_EDITABLE_WHEN_OPEN.has(fieldName)) return true;
    if (data["_edit_" + fieldName]) return true;
    // DB-filled fields that were marked editable empty
    return false;
  }

  function validateRow(data) {
    const missing = [];
    ALWAYS_REQUIRED.forEach(function (name) {
      if (!(data[name] || "").toString().trim()) missing.push(name);
    });
    const qtu = (data.QTU || "").toUpperCase();
    if (qtu === "REJECTION" || qtu === "REWORK") {
      ["DEF", "CAUSE", "REASON"].forEach(function (name) {
        if (!(data[name] || "").toString().trim()) missing.push(name);
      });
    }
    return Array.from(new Set(missing));
  }

  function readonlyFormatter(cell) {
    const val = cell.getValue();
    const text = val == null || val === "" ? "—" : String(val);
    return `<span class="qf-readonly">${text}</span>`;
  }

  function isLookupLoading(data) {
    return !!lookupsInFlight[lookupCacheKey(data)];
  }

  function lookupItems(data, field) {
    return (sapLookupsCache[lookupCacheKey(data)] || {})[field] || [];
  }

  function reformatRowsForLookupKey(key) {
    table.getRows().forEach(function (row) {
      if (lookupCacheKey(row.getData()) === key) {
        row.reformat();
      }
    });
  }

  function lookupPlaceholder(data, field) {
    if (!isCflagFetchMode(data)) {
      return "Set CFLAG blank to load SAP list";
    }
    const key = lookupCacheKey(data);
    if (isLookupLoading(data)) return "Loading SAP codes…";
    if (!lookupsAttempted[key]) return "Click to load " + field;
    const items = lookupItems(data, field);
    if (items.length) return "Select " + field + " ▾";
    return "Type " + field + " code";
  }

  function lookupFormatter(cell, field) {
    const val = cell.getValue();
    const text = val == null || val === "" ? "" : String(val);
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) {
      return readonlyFormatter(cell);
    }
    if (text) {
      return `<span class="qf-editable" title="Click to change">${text}</span>`;
    }
    const hint = lookupPlaceholder(data, field);
    return `<span class="qf-editable" title="Click to select">${hint ? `<em class="qf-placeholder">${hint}</em>` : ""}</span>`;
  }

  function editableHintFormatter(cell) {
    const val = cell.getValue();
    const text = val == null || val === "" ? "" : String(val);
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) {
      return `<span class="qf-readonly">${text || "—"}</span>`;
    }
    const placeholder = text ? "" : "click to edit";
    return `<span class="qf-editable" title="Click to edit">${text || `<em class="qf-placeholder">${placeholder}</em>`}</span>`;
  }

  function columnCss(cell) {
    const field = cell.getField();
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) return "qf-cell-locked";
    if (field === "EMPNO" || field === "QUALITY" || field === "REJECTION") {
      return "qf-cell-locked";
    }
    if (
      ALWAYS_EDITABLE_WHEN_OPEN.has(field) ||
      data["_edit_" + field] ||
      field === "PLANT" ||
      field === "PARTNO" ||
      field === "MATERIAL" ||
      field === "WONO" ||
      field === "DATE" ||
      field === "MATERIAL_DESCRIPTION" ||
      field === "OKQTY"
    ) {
      // Only highlight if canEditField would allow
      try {
        if (canEditField(cell, field)) return "qf-cell-editable";
      } catch (e) {
        /* ignore */
      }
    }
    return "qf-cell-locked";
  }

  function cflagFormatter(cell) {
    const val = (cell.getValue() || "").trim();
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) {
      return readonlyFormatter(cell);
    }
    if (!val) {
      return `<span class="qf-editable" title="Leave blank to fetch DEF/CAUSE/REASON from SAP"><em class="qf-placeholder">blank → fetch</em></span>`;
    }
    return `<span class="qf-editable" title="S = save to SAP">${val}</span>`;
  }

  function makeLookupCol(title, field, width) {
    return {
      title: title,
      field: field,
      width: width,
      editor: function (cell) {
        const items = lookupItems(cell.getRow().getData(), field);
        return items.length ? "list" : "input";
      },
      editorParams: function (cell) {
        const data = cell.getRow().getData();
        const values = lookupValuesForField(data, field);
        if (!values) return {};
        return {
          values: values,
          autocomplete: true,
          listOnEmpty: true,
        };
      },
      editable: function (cell) {
        return canEditField(cell, field);
      },
      formatter: function (cell) {
        return lookupFormatter(cell, field);
      },
      cellClick: function (e, cell) {
        if (!canEditField(cell, field)) return;
        const row = cell.getRow();
        if (!shouldFetchSapLookups(row.getData())) return;
        const key = lookupCacheKey(row.getData());
        if (Object.prototype.hasOwnProperty.call(sapLookupsCache, key)) return;
        e.stopPropagation();
        fetchSapLookupsForRow(row).always(function () {
          cell.edit(true);
        });
      },
      cssClass: "qf-col",
    };
  }

  function makeTextCol(title, field, width, alwaysCheckEdit) {
    return {
      title: title,
      field: field,
      width: width,
      editor: "input",
      editable: function (cell) {
        return canEditField(cell, field);
      },
      formatter: function (cell) {
        if (canEditField(cell, field)) return editableHintFormatter(cell);
        return readonlyFormatter(cell);
      },
      cssClass: "qf-col",
    };
  }

  const table = new Tabulator("#qualityFeederTable", {
    renderVertical: "basic",
    height: false,
    layout: "fitDataStretch",
    pagination: "local",
    paginationSize: 10,
    paginationSizeSelector: [10, 25, 50],
    placeholder: "No Quality Feeder records",
    columns: [
      {
        title: "MACHINE",
        field: "machine_id",
        width: 110,
        formatter: readonlyFormatter,
      },
      {
        title: "EMPNO",
        field: "EMPNO",
        width: 90,
        editable: false,
        formatter: readonlyFormatter,
        cssClass: "qf-cell-locked",
      },
      makeTextCol("PLANT", "PLANT", 80),
      // makeTextCol("LOCATION", "LOCATION", 100),
      // makeTextCol("TYPE", "TYPE", 100),
      makeTextCol("PARTNO", "PARTNO", 110),
      makeTextCol("MATERIAL", "MATERIAL", 130),
      makeTextCol("WONO", "WONO", 120),
      makeTextCol("DATE", "DATE", 100),
      makeTextCol("MATERIAL_DESCRIPTION", "MATERIAL_DESCRIPTION", 180),
      {
        title: "QUALITY",
        field: "QUALITY",
        width: 90,
        hozAlign: "center",
        editable: false,
        formatter: readonlyFormatter,
      },
      {
        title: "OKQTY",
        field: "OKQTY",
        width: 80,
        hozAlign: "center",
        editor: "number",
        editable: function (cell) {
          return canEditField(cell, "OKQTY");
        },
        formatter: function (cell) {
          if (canEditField(cell, "OKQTY")) return editableHintFormatter(cell);
          return readonlyFormatter(cell);
        },
      },
      {
        title: "REJECTION",
        field: "REJECTION",
        width: 100,
        hozAlign: "center",
        editable: false,
        formatter: readonlyFormatter,
      },
      {
        title: "REWORK",
        field: "REWORK",
        width: 100,
        hozAlign: "center",
        editor: "number",
        editorParams: { min: 0 },
        editable: function (cell) {
          return canEditField(cell, "REWORK");
        },
        formatter: function (cell) {
          if (canEditField(cell, "REWORK")) return editableHintFormatter(cell);
          return readonlyFormatter(cell);
        },
      },
      {
        title: "QTU",
        field: "QTU",
        width: 120,
        editor: "list",
        editorParams: {
          values: ["OK", "REJECTION", "REWORK"],
        },
        editable: function (cell) {
          return canEditField(cell, "QTU");
        },
        formatter: function (cell) {
          if (canEditField(cell, "QTU")) return editableHintFormatter(cell);
          return readonlyFormatter(cell);
        },
      },
      {
        title: "CFLAG",
        field: "CFLAG",
        width: 110,
        editor: "input",
        editable: function (cell) {
          return canEditField(cell, "CFLAG");
        },
        formatter: cflagFormatter,
        cssClass: "qf-col",
      },
      makeLookupCol("DEF", "DEF", 120),
      makeLookupCol("CAUSE", "CAUSE", 120),
      makeLookupCol("REASON", "REASON", 160),
      {
        title: "Status",
        field: "status",
        width: 120,
        hozAlign: "center",
        headerSort: false,
        formatter: function (cell) {
          const data = cell.getRow().getData();
          if (data.is_approved || data.status === "Approved") {
            return `<button type="button" class="btn btn-secondary btn-sm" disabled>Approved</button>`;
          }
          return `<button type="button" class="btn btn-success btn-sm action-approve">Approval</button>`;
        },
        cellClick: function (e, cell) {
          if (!e.target.classList.contains("action-approve")) return;
          handleApprove(cell.getRow());
        },
      },
    ],
  });

  // Paint editable vs locked after render
  table.on("dataProcessed", function () {
    table.getRows().forEach(function (row) {
      row.getCells().forEach(function (cell) {
        const el = cell.getElement();
        if (!el) return;
        el.classList.remove("qf-cell-editable", "qf-cell-locked");
        const field = cell.getField();
        if (!field || field === "status" || field === "machine_id") return;
        const cls = columnCss(cell);
        el.classList.add(cls);
      });
    });
  });

  function syncRejectionFromRework(row, reworkRaw, options) {
    const opts = options || {};
    const data = row.getData();
    const total = parseInt(data.total_rejected, 10) || 0;
    let rework = parseInt(reworkRaw, 10);
    if (isNaN(rework) || rework < 0) rework = 0;
    let capped = false;
    if (rework > total) {
      rework = total;
      capped = true;
    }
    const rejection = String(Math.max(total - rework, 0));
    data.REJECTION = rejection;
    if (opts.commit) {
      data.REWORK = String(rework);
    }
    const rejCell = row.getCell("REJECTION");
    if (rejCell) {
      const rejEl = rejCell.getElement();
      if (rejEl) {
        const span = rejEl.querySelector(".qf-readonly");
        if (span) span.textContent = rejection;
        else rejEl.textContent = rejection;
      }
    }
    return {
      rework: rework,
      rejection: rejection,
      capped: capped,
      total: total,
    };
  }

  function alertReworkOverflow(total) {
    if (typeof Swal === "undefined" || Swal.isVisible()) return;
    Swal.fire({
      icon: "error",
      title: "Invalid Input",
      text: "REWORK cannot be greater than rejection qty (" + total + ")!",
    });
  }

  // Live-update REJECTION + immediate Swal while typing in REWORK
  table.on("cellEditing", function (cell) {
    if (cell.getField() !== "REWORK") return;
    setTimeout(function () {
      const input =
        cell.getElement() && cell.getElement().querySelector("input");
      if (!input || input.dataset.qfLiveBound) return;
      input.dataset.qfLiveBound = "1";
      const row = cell.getRow();
      let overflowAlerted = false;

      const onLive = function () {
        const total = parseInt(row.getData().total_rejected, 10) || 0;
        const typed = parseInt(input.value, 10);
        const over = !isNaN(typed) && typed > total;

        const result = syncRejectionFromRework(row, input.value, {
          commit: false,
        });

        if (over) {
          input.value = String(result.rework);
          if (!overflowAlerted) {
            overflowAlerted = true;
            alertReworkOverflow(total);
          }
        } else {
          overflowAlerted = false;
        }
      };

      input.addEventListener("input", onLive);
      input.addEventListener("keyup", onLive);
      input.addEventListener("change", onLive);
      onLive();
    }, 0);
  });

  table.on("cellEdited", function (cell) {
    const field = cell.getField();
    const row = cell.getRow();
    const data = row.getData();

    if (field === "REWORK") {
      const raw = parseInt(cell.getValue(), 10);
      const total = parseInt(data.total_rejected, 10) || 0;
      const wasOver = !isNaN(raw) && raw > total;
      const result = syncRejectionFromRework(row, cell.getValue(), {
        commit: true,
      });
      // Only alert on commit if live handler did not already (e.g. spinner)
      if (wasOver && (typeof Swal === "undefined" || !Swal.isVisible())) {
        alertReworkOverflow(result.total);
      }
      row.update({
        REWORK: String(result.rework),
        REJECTION: result.rejection,
      });
    }

    if (field === "QTU") {
      const qtu = String(cell.getValue() || "").toUpperCase();
      if (qtu === "OK") {
        row.update({ DEF: "", CAUSE: "", REASON: "" });
      } else if (shouldFetchSapLookups(row.getData())) {
        fetchSapLookupsForRow(row);
      }
    }

    if (field === "CFLAG") {
      const key = lookupCacheKey(row.getData());
      delete lookupsAttempted[key];
      delete sapLookupsCache[key];
      if (shouldFetchSapLookups(row.getData())) {
        fetchSapLookupsForRow(row);
      } else {
        row.reformat();
      }
    }

    // EMPNO must always stay login empno
    if (data.EMPNO !== formatEmpno(LOGIN_EMPNO)) {
      row.update({ EMPNO: formatEmpno(LOGIN_EMPNO) });
    }
  });

  function setTableData(rows) {
    const flat = (rows || []).map(flattenTrace);
    table.setData(flat);
  }

  function loadFilter() {
    $("#loading").removeClass("d-none");
    $.ajax({
      url: URL_FILTER,
      type: "POST",
      data: $("#filterForm").serialize(),
      dataType: "json",
      headers: { "X-CSRFToken": getCSRFToken() },
      success: function (data) {
        if (data.login_empno) {
          LOGIN_EMPNO = String(data.login_empno).trim();
        }
        setTableData(data.wipreport || []);
      },
      error: function () {
        Swal.fire({
          icon: "error",
          title: "Error",
          text: "Error occurred while loading data.",
        });
      },
      complete: function () {
        $("#loading").addClass("d-none");
      },
    });
  }

  function handleApprove(tabRow, options) {
    const opts = options || {};
    const data = tabRow.getData();
    if (data.is_approved || data.status === "Approved") return;

    const total = parseInt(data.total_rejected, 10) || 0;
    let rework = parseInt(data.REWORK, 10) || 0;
    if (rework > total) rework = total;
    const rejection = Math.max(total - rework, 0);
    tabRow.update({
      REWORK: String(rework),
      REJECTION: String(rejection),
      EMPNO: formatEmpno(LOGIN_EMPNO),
    });
    const latest = tabRow.getData();
    latest.EMPNO = formatEmpno(LOGIN_EMPNO);

    if (!opts.skipLookupFetch && shouldFetchSapLookups(latest)) {
      const key = lookupCacheKey(latest);
      if (!sapLookupsCache[key]) {
        if (lookupsInFlight[key]) {
          lookupsInFlight[key].always(function () {
            handleApprove(tabRow, { skipLookupFetch: true });
          });
          return;
        }
        Swal.fire({
          icon: "info",
          title: "Loading SAP codes",
          text: "Fetching DEF/CAUSE/REASON from SAP…",
          allowOutsideClick: false,
          didOpen: function () {
            Swal.showLoading();
          },
        });
        fetchSapLookupsForRow(tabRow).always(function () {
          Swal.close();
          handleApprove(tabRow, { skipLookupFetch: true });
        });
        return;
      }
    }

    const missing = validateRow(latest);
    if (missing.length) {
      Swal.fire({
        icon: "error",
        title: "Missing SAP fields",
        text: "Enter required fields before posting: " + missing.join(", "),
      });
      return;
    }

    if (!latest.work_order && !latest.WONO) {
      Swal.fire({ icon: "error", title: "Error", text: "Missing work order." });
      return;
    }
    if (!latest.machine_id) {
      Swal.fire({ icon: "error", title: "Error", text: "Missing machine." });
      return;
    }
    if (!latest.EMPNO) {
      Swal.fire({
        icon: "error",
        title: "Error",
        text: "Login employee code (EMPNO) missing. Please re-login.",
      });
      return;
    }

    Swal.fire({
      title: "Are you sure?",
      text: `QTU=${latest.QTU}. Rework=${latest.REWORK}, Rejection=${latest.REJECTION}. Post to SAP?`,
      icon: "question",
      showCancelButton: true,
      confirmButtonColor: "#3085d6",
      cancelButtonColor: "#d33",
      confirmButtonText: "Yes, post to SAP",
      cancelButtonText: "Cancel",
    }).then(function (result) {
      if (!result.isConfirmed) return;

      $("#loading").removeClass("d-none");
      const postData = {
        work_order: latest.work_order || latest.WONO,
        plant: latest.sap_plant_code || latest.PLANT,
        machine_id: latest.machine_id,
        material: latest.material_code || latest.MATERIAL,
        date: (latest.timestamp || "").substring(0, 10) || latest.DATE,
        description: latest.machine_description || latest.MATERIAL_DESCRIPTION,
        rejected_count: latest.rejected_count,
        total_rejected: latest.total_rejected,
        wo_qty: latest.wo_qty,
        partial_qty: latest.partial_qty,
        EMPNO: formatEmpno(LOGIN_EMPNO),
        PLANT: latest.PLANT,
        LOCATION: latest.LOCATION || "",
        TYPE: latest.TYPE || "",
        PARTNO: latest.PARTNO,
        MATERIAL: latest.MATERIAL,
        WONO: latest.WONO,
        DATE: latest.DATE,
        MATERIAL_DESCRIPTION: latest.MATERIAL_DESCRIPTION,
        QUALITY: latest.QUALITY || "",
        OKQTY: latest.OKQTY,
        REJECTION: latest.REJECTION,
        REWORK: latest.REWORK,
        QTU: latest.QTU,
        DEF: latest.DEF || "",
        CAUSE: latest.CAUSE || "",
        REASON: latest.REASON || "",
        CFLAG: (latest.CFLAG || "").trim().toUpperCase() || "S",
      };

      $.ajax({
        url: URL_APPROVE,
        type: "POST",
        data: postData,
        headers: { "X-CSRFToken": getCSRFToken() },
        success: function (response) {
          Swal.fire({
            icon: "success",
            title: "Success",
            text: response.message || "Approval successful!",
            timer: 2000,
            showConfirmButton: false,
          });
          tabRow.update({ status: "Approved", is_approved: true });
          setTimeout(loadFilter, 1500);
        },
        error: function (xhr) {
          Swal.fire({
            icon: "error",
            title: "Error",
            text:
              (xhr.responseJSON && xhr.responseJSON.error) ||
              "Error while approving.",
          });
        },
        complete: function () {
          $("#loading").addClass("d-none");
        },
      });
    });
  }

  $(document).ready(function () {
    try {
      const initialEl = document.getElementById("qualityfeeder-initial-data");
      const initial = initialEl ? JSON.parse(initialEl.textContent) : [];
      setTableData(initial);
    } catch (e) {
      setTableData([]);
    }

    $("#filterBtn").on("click", loadFilter);
    $("#clearBtn").on("click", function () {
      $("#filterForm")[0].reset();
      loadFilter();
    });
  });
})();
