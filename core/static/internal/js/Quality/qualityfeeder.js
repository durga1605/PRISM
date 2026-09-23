(function () {
  const meta = document.getElementById("qualityfeeder-meta")?.dataset || {};
  const URL_FILTER = meta.urlFilter || "";
  const URL_APPROVE = meta.urlApprove || "";
  const URL_LOOKUPS = meta.urlLookups || "";
  const IS_BOSCH_PLANT = meta.boschPlant === "true";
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
    "EMPNO",
    "LOCATION",
    // "TYPE",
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
    return String(raw || "").trim();
  }

  function todaySapDate() {
    const d = new Date();
    const dd = String(d.getDate()).padStart(2, "0");
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const yyyy = d.getFullYear();
    return dd + "." + mm + "." + yyyy;
  }

  function getFilterLocation() {
    return String($("#qf_location").val() || "").trim();
  }

  function resolveRowLocation(data) {
    return (
      getFilterLocation() || String((data && data.LOCATION) || "").trim() || ""
    );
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
    const opOkQty =
      trace.ok_qty != null
        ? Number(trace.ok_qty)
        : Number(trace.production_count || 0);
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
      OP_OKQTY: String(opOkQty),
      OP_REJECTION: String(totalRejected),
      REJECTION: String(totalRejected),
      REWORK: "0",
      EMPNO: loginEmp,
      MATNR: String(trace.MATNR || trace.PARTNO || trace.material_code || ""),
      WONUM: String(trace.WONUM || trace.WONO || trace.work_order || ""),
      DATUM: String(trace.DATUM || trace.DATE || trace.timestamp || ""),
      MAKTX: String(
        trace.MAKTX ||
          trace.MATERIAL_DESCRIPTION ||
          trace.machine_description ||
          "",
      ),
      INSME: String(trace.INSME || trace.ok_qty || "0"),
      OKQTY: String(trace.INSME || trace.OKQTY || trace.ok_qty || "0"),
    };

    (trace.sap_fields || []).forEach(function (field) {
      if (field.name === "OKQTY") {
        // Operator OK qty already in OP_OKQTY; SAP OKQTY is auto-calc
        return;
      }
      row[field.name] = field.value != null ? String(field.value) : "";
      row["_edit_" + field.name] = !!(field.editable && !isApproved);
      if (field.is_rework) {
        row.REWORK = field.value != null ? String(field.value) : "0";
      }
      if (field.is_rejection) {
        // Keep operator rejection on OP_REJECTION; REJECTION used for SAP balance
        row.OP_REJECTION =
          field.value != null ? String(field.value) : String(totalRejected);
      }
    });

    row.EMPNO =
      (row.EMPNO || "").trim() || loginEmp || resolveLoginEmpno(trace);
    if (!row.QTU && trace.source !== "SAP") {
      row.QTU = totalRejected > 0 ? "REJECTION" : "OK";
    }
    if (row.CFLAG == null || row.CFLAG === undefined) row.CFLAG = "";
    if (!row.QUALITY) row.QUALITY = String(row.wo_qty || "");
    if (trace.source === "SAP" && row.INSME) row.QUALITY = String(row.INSME);
    if (!row.PLANT) row.PLANT = String(row.sap_plant_code || "");
    if (!row.MATERIAL) row.MATERIAL = String(row.material_code || "");
    // Default LOCATION to 2000 (filter can override). Field remains editable.
    row.LOCATION = String(
      getFilterLocation() || trace.location || trace.LOCATION || "",
    ).trim();
    if (!row.LOCATION) row.LOCATION = "2000";
    row.DATE = String(
      row.DATE || trace.DATE || trace.date || trace.timestamp || "",
    ).trim();
    if (!row.DATE) row.DATE = todaySapDate();

    // QA REJ/REW — independent of operator rejection; default 0
    let rejRew = parseInt(row.REWORK, 10);
    if (isNaN(rejRew) || rejRew < 0) rejRew = 0;
    const quality = parseInt(row.QUALITY || row.wo_qty, 10) || 0;
    if (quality > 0 && rejRew > quality) rejRew = quality;
    row.REWORK = String(rejRew);
    row.REJECTION = String(rejRew);
    if (trace.source !== "SAP") row.OKQTY = calcOkQty(row);

    return row;
  }

  function calcOkQty(data) {
    const quality =
      parseInt(data.INSME || data.OKQTY || data.QUALITY || data.wo_qty, 10) ||
      0;
    const rejRew = parseInt(data.REWORK, 10) || 0;
    return String(Math.max(quality - rejRew, 0));
  }

  function isCflagFetchMode(data) {
    return !(data.CFLAG || "").trim();
  }

  function shouldFetchSapLookups(data) {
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
    const qtu = (data.QTU || "REJECTION").toUpperCase();
    let rejrew = "0";
    if (qtu === "REWORK" || qtu === "REJECTION") {
      rejrew = String(data.REWORK != null ? data.REWORK : "0");
    }
    return {
      EMPNO: formatEmpno(data.EMPNO || LOGIN_EMPNO),
      PLANT: data.PLANT || data.sap_plant_code || "",
      LOCATION: resolveRowLocation(data),
      TYPE: data.TYPE || "",
      PARTNO: data.PARTNO || "",
      MATERIAL: data.MATERIAL || data.material_code || "",
      WONO: data.WONO || data.work_order || "",
      DATE: todaySapDate(),
      MATERIAL_DESCRIPTION:
        data.MATERIAL_DESCRIPTION || data.machine_description || "",
      QUALITY: data.QUALITY || String(data.wo_qty || ""),
      OKQTY: data.OKQTY || "",
      QTU: qtu,
      REJREW: rejrew,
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
      timeout: 45000,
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
        reformatRowsForLookupKey(key);
      });

    reformatRowsForLookupKey(key);
    return lookupsInFlight[key];
  }

  function isRowEditable(data) {
    return !data.is_approved && data.status !== "Approved";
  }

  function canEditField(cell, fieldName) {
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) return false;
    if (
      fieldName === "QUALITY" ||
      fieldName === "OKQTY" ||
      fieldName === "REJECTION" ||
      fieldName === "OP_OKQTY" ||
      fieldName === "OP_REJECTION"
    ) {
      return false;
    }
    if (ALWAYS_EDITABLE_WHEN_OPEN.has(fieldName)) return true;
    if (data["_edit_" + fieldName]) return true;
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
      const rejRew = parseInt(data.REWORK, 10) || 0;
      if (rejRew <= 0) missing.push("REWORK");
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
    if (isLookupLoading(data)) return "";
    if (!lookupsAttempted[key]) return "Click to load " + field;
    const items = lookupItems(data, field);
    if (items.length) return "Select " + field + " ▾";
    return "Type " + field + " code";
  }

  function lookupLoadingHtml() {
    return (
      `<span class="qf-editable qf-lookup-loading" title="Loading from SAP">` +
      `<span class="qf-spinner" aria-hidden="true"></span>` +
      `<em class="qf-placeholder">Loading…</em></span>`
    );
  }

  function lookupFormatter(cell, field) {
    const val = cell.getValue();
    const text = val == null || val === "" ? "" : String(val);
    const data = cell.getRow().getData();
    if (!isRowEditable(data)) {
      return readonlyFormatter(cell);
    }
    if (isLookupLoading(data)) {
      return lookupLoadingHtml();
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
    if (
      field === "QUALITY" ||
      field === "OKQTY" ||
      field === "REJECTION" ||
      field === "OP_OKQTY" ||
      field === "OP_REJECTION"
    ) {
      return "qf-cell-locked";
    }
    if (
      ALWAYS_EDITABLE_WHEN_OPEN.has(field) ||
      data["_edit_" + field] ||
      field === "PLANT" ||
      field === "PARTNO" ||
      field === "MATERIAL" ||
      field === "WONO" ||
      field === "MATERIAL_DESCRIPTION"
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
      editor: "list",
      editorParams: function (cell) {
        const values = lookupValuesForField(cell.getRow().getData(), field);
        return {
          values: values || true,
          autocomplete: true,
          listOnEmpty: true,
          freetext: true,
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
          row.reformat();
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
    layout: "fitData",
    columnDefaults: {
      headerWordWrap: false,
      headerHozAlign: "center",
      resizable: true,
    },
    pagination: "local",
    paginationSize: 10,
    paginationSizeSelector: [10, 25, 50],
    placeholder: "No Quality Feeder records",
    columns: [
      {
        title: "MATERIAL NO",
        field: "MATNR",
        width: 150,
        formatter: readonlyFormatter,
      },
      // makeTextCol("EMPNO", "EMPNO", 90),
      // makeTextCol("PLANT", "PLANT", 80),
      // makeTextCol("LOCATION", "LOCATION", 100),
      // makeTextCol("PARTNO", "PARTNO", 110),
      // makeTextCol("MATERIAL", "MATERIAL", 130),
      {
        title: "WONUM",
        field: "WONUM",
        width: 120,
        formatter: readonlyFormatter,
      },
      {
        title: "DATE",
        field: "DATUM",
        width: 100,
        formatter: readonlyFormatter,
      },
      {
        title: "MATERIAL DESCRIPTION",
        field: "MAKTX",
        width: 220,
        formatter: readonlyFormatter,
      },
      {
        title: "QUALITY",
        field: "QUALITY",
        width: 90,
        hozAlign: "center",
        editable: false,
        formatter: readonlyFormatter,
      },
      // {
      //   title: "OP REJ",
      //   field: "OP_REJECTION",
      //   width: 90,
      //   hozAlign: "center",
      //   editable: false,
      //   formatter: readonlyFormatter,
      //   cssClass: "qf-cell-locked",
      //   headerTooltip: "Operator rejection qty from DB (not editable)",
      // },
      {
        title: "OKQTY",
        field: "OKQTY",
        width: 80,
        hozAlign: "center",
        editable: false,
        formatter: readonlyFormatter,
        cssClass: "qf-cell-locked",
        headerTooltip: "Auto: QUALITY − REJ/REW",
      },
      {
        title: "REJ/REW",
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
        headerTooltip:
          "Quality rejection/rework qty for SAP (not tied to OP REJ)",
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

  // Mouse wheel up/down → horizontal scroll on panel; header stays sticky
  function bindHorizontalWheelScroll() {
    const panel = document.querySelector(".qualityfeeder-table-panel");
    if (!panel || panel.dataset.qfWheelBound) return;
    panel.dataset.qfWheelBound = "1";
    panel.addEventListener(
      "wheel",
      function (e) {
        if (e.deltaY === 0) return;
        const canScrollX = panel.scrollWidth > panel.clientWidth + 1;
        if (!canScrollX) return;
        panel.scrollLeft += e.deltaY;
        e.preventDefault();
      },
      { passive: false },
    );
  }

  table.on("tableBuilt", bindHorizontalWheelScroll);
  table.on("dataProcessed", bindHorizontalWheelScroll);
  table.on("renderComplete", bindHorizontalWheelScroll);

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
    const quality =
      parseInt(data.INSME || data.OKQTY || data.QUALITY || data.wo_qty, 10) ||
      0;
    let rework = parseInt(reworkRaw, 10);
    if (isNaN(rework) || rework < 0) rework = 0;
    let capped = false;
    // Cap only vs WO/quality qty — not vs operator rejection
    const maxAllowed = quality > 0 ? quality : Number.MAX_SAFE_INTEGER;
    if (quality > 0 && rework > maxAllowed) {
      rework = maxAllowed;
      capped = true;
    }
    if (opts.commit) {
      data.REWORK = String(rework);
    }
    // QA qty for SAP (not OP rej − QA)
    const rejection = String(rework);
    data.REJECTION = rejection;
    const okQty = calcOkQty({
      INSME: data.INSME,
      OKQTY: data.OKQTY,
      QUALITY: data.QUALITY,
      wo_qty: data.wo_qty,
      REWORK: String(rework),
    });
    data.OKQTY = okQty;

    const okCell = row.getCell("OKQTY");
    if (okCell) {
      const okEl = okCell.getElement();
      if (okEl) {
        const span = okEl.querySelector(".qf-readonly");
        if (span) span.textContent = okQty;
        else okEl.textContent = okQty;
      }
    }
    return {
      rework: rework,
      rejection: rejection,
      okQty: okQty,
      capped: capped,
      maxAllowed: maxAllowed,
    };
  }

  function alertReworkOverflow(maxAllowed) {
    if (typeof Swal === "undefined" || Swal.isVisible()) return;
    Swal.fire({
      icon: "error",
      title: "Invalid Input",
      text: "REJ/REW cannot be greater than quality qty (" + maxAllowed + ")!",
    });
  }

  // Live-update OKQTY while typing REJ/REW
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
        const data = row.getData();
        const quality =
          parseInt(
            data.INSME || data.OKQTY || data.QUALITY || data.wo_qty,
            10,
          ) || 0;
        const maxAllowed = quality > 0 ? quality : Number.MAX_SAFE_INTEGER;
        const typed = parseInt(input.value, 10);
        const over = quality > 0 && !isNaN(typed) && typed > maxAllowed;

        const result = syncRejectionFromRework(row, input.value, {
          commit: false,
        });

        if (over) {
          input.value = String(result.rework);
          if (!overflowAlerted) {
            overflowAlerted = true;
            alertReworkOverflow(maxAllowed);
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
      const quality =
        parseInt(data.INSME || data.OKQTY || data.QUALITY || data.wo_qty, 10) ||
        0;
      const maxAllowed = quality > 0 ? quality : Number.MAX_SAFE_INTEGER;
      const raw = parseInt(cell.getValue(), 10);
      const wasOver = quality > 0 && !isNaN(raw) && raw > maxAllowed;
      const result = syncRejectionFromRework(row, cell.getValue(), {
        commit: true,
      });
      if (wasOver && (typeof Swal === "undefined" || !Swal.isVisible())) {
        alertReworkOverflow(result.maxAllowed);
      }
      row.update({
        REWORK: String(result.rework),
        REJECTION: result.rejection,
        OKQTY: result.okQty,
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
  });

  function setTableData(rows) {
    const flat = (rows || []).map(flattenTrace);
    table.setData(flat);
  }

  function hasFetchInputs() {
    const required = [
      "#qf_empno",
      "#qf_plant",
      "#qf_partno",
      "#qf_bapi_location",
    ];
    const missing = required.some(function (selector) {
      return !String($(selector).val() || "").trim();
    });
    const plant = String($("#qf_plant").val() || "").trim();
    if (
      missing ||
      (!IS_BOSCH_PLANT && !String($("#qf_type").val() || "").trim())
    ) {
      Swal.fire({
        icon: "warning",
        title: "Missing SAP input",
        text: IS_BOSCH_PLANT
          ? "Enter EMPNO, PLANT, LOCATION and PARTNO."
          : "Enter EMPNO, PLANT, TYPE, LOCATION and PARTNO.",
      });
      return;
    }
    return true;
  }

  function loadRecords(applyFilters) {
    if (!hasFetchInputs()) return;
    $("#loading").removeClass("d-none");
    let formData = $("#filterForm").serializeArray();
    if (!applyFilters) {
      formData = formData.filter(function (item) {
        return !["start_date", "end_date", "work_order", "location"].includes(
          item.name,
        );
      });
    }
    $.ajax({
      url: URL_FILTER,
      type: "POST",
      data: formData,
      dataType: "json",
      headers: { "X-CSRFToken": getCSRFToken() },
      success: function (data) {
        if (data.login_empno) {
          LOGIN_EMPNO = String(data.login_empno).trim();
        }
        setTableData(data.wipreport || []);
      },
      error: function () {
        const response = arguments[2];
        let message = "Error occurred while loading data.";
        if (response && response.responseJSON && response.responseJSON.error) {
          message = response.responseJSON.error;
        }
        Swal.fire({
          icon: "error",
          title: "Error",
          text: message,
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

    let rework = parseInt(data.REWORK, 10) || 0;
    const quality =
      parseInt(data.INSME || data.OKQTY || data.QUALITY || data.wo_qty, 10) ||
      0;
    if (quality > 0 && rework > quality) rework = quality;
    const okQty = calcOkQty({
      INSME: data.INSME,
      OKQTY: data.OKQTY,
      QUALITY: data.QUALITY,
      wo_qty: data.wo_qty,
      REWORK: String(rework),
    });
    tabRow.update({
      REWORK: String(rework),
      REJECTION: String(rework),
      OKQTY: okQty,
    });
    const latest = tabRow.getData();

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
    if (!latest.EMPNO) {
      Swal.fire({
        icon: "error",
        title: "Error",
        text: "Login employee code (EMPNO) missing. Please re-login.",
      });
      return;
    }

    const location = resolveRowLocation(latest);
    if (!location) {
      Swal.fire({
        icon: "error",
        title: "Error",
        text: "Enter the Storage Location (top filter bar).",
      });
      $("#qf_location").trigger("focus");
      return;
    }
    tabRow.update({ LOCATION: location });

    Swal.fire({
      title: "Are you sure?",
      text: `QTU=${latest.QTU}. OKQTY=${latest.OKQTY}, REJ/REW=${latest.REWORK}. Post to SAP?`,
      icon: "question",
      showCancelButton: true,
      confirmButtonColor: "#3085d6",
      cancelButtonColor: "#d33",
      confirmButtonText: "Yes, post to SAP",
      cancelButtonText: "Cancel",
    }).then(function (result) {
      if (!result.isConfirmed) return;

      $("#loading").removeClass("d-none");
      const qtuUpper = String(latest.QTU || "").toUpperCase();
      const rejRewQty = latest.REWORK || "0";
      const postData = {
        work_order: latest.work_order || latest.WONO,
        plant: latest.sap_plant_code || latest.PLANT,
        machine_id: latest.machine_id || "",
        material: latest.material_code || latest.MATERIAL,
        date: todaySapDate(),
        description: latest.machine_description || latest.MATERIAL_DESCRIPTION,
        rejected_count: latest.rejected_count,
        total_rejected: latest.total_rejected || latest.OP_REJECTION,
        wo_qty: latest.wo_qty,
        partial_qty: latest.partial_qty,
        EMPNO: formatEmpno(latest.EMPNO || LOGIN_EMPNO),
        PLANT: latest.PLANT || latest.sap_plant_code || "",
        LOCATION: location,
        TYPE: latest.TYPE || "",
        PARTNO: latest.PARTNO,
        MATERIAL: latest.MATERIAL || latest.material_code || "",
        WONO: latest.WONO,
        DATE: todaySapDate(),
        MATERIAL_DESCRIPTION: latest.MATERIAL_DESCRIPTION,
        QUALITY: latest.QUALITY || "",
        OKQTY: latest.OKQTY,
        REJECTION: rejRewQty,
        REWORK: rejRewQty,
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
          const fromSap = !!(response && response.from_sap);
          Swal.fire({
            icon: "success",
            title: fromSap ? "SAP Success" : "Success",
            text: response.message || "Approval successful!",
            timer: 2500,
            showConfirmButton: false,
          });
          tabRow.update({ status: "Approved", is_approved: true });
          setTimeout(loadFilter, 1500);
        },
        error: function (xhr) {
          const res = (xhr && xhr.responseJSON) || {};
          const fromSap = !!res.from_sap;
          Swal.fire({
            icon: "error",
            title: fromSap ? "SAP Error" : "Error",
            text: res.error || "Error while approving.",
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

    $("#fetchBtn").on("click", function () {
      loadRecords(false);
    });
    $("#filterBtn").on("click", function () {
      loadRecords(true);
    });
    $("#clearBtn").on("click", function () {
      const sapInputs = {
        EMPNO: $("#qf_empno").val(),
        PLANT: $("#qf_plant").val(),
        PARTNO: $("#qf_partno").val(),
        TYPE: $("#qf_type").val(),
        LOCATION: $("#qf_bapi_location").val(),
      };
      const keptLocation = getFilterLocation();
      $("#filterForm")[0].reset();
      $("#qf_empno").val(sapInputs.EMPNO);
      $("#qf_plant").val(sapInputs.PLANT);
      $("#qf_partno").val(sapInputs.PARTNO);
      $("#qf_type").val(sapInputs.TYPE);
      $("#qf_bapi_location").val(sapInputs.LOCATION);
      $("#qf_location").val(keptLocation);
      table.clearData();
    });
  });
})();
