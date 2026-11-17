(function () {
  "use strict";

  const approveUrl = "/pressmachine/firststage/approve/";
  const lookupUrl = "/pressmachine/firststage/lookup/";
  const masterSaveUrl = "/pressmachine/firststage/master/save/";
  const approvedSortCol = 0;
  let dateCol = -1;

  document.addEventListener("DOMContentLoaded", function () {
    const table = document.getElementById("firststage-table");
    dateCol = table
      ? Array.from(table.querySelectorAll("thead th")).findIndex(
          (header) => header.textContent.trim() === "Date",
        )
      : -1;
    if (table && dateCol >= 0 && window.jQuery && jQuery.fn.DataTable) {
      jQuery(table).DataTable({
        pageLength: 10,
        pagingType: "full_numbers",
        lengthMenu: [
          [10, 25, 50, 100, -1],
          [10, 25, 50, 100, "All"],
        ],
        order: [
          [approvedSortCol, "asc"],
          [dateCol, "asc"],
        ],
        columnDefs: [
          { visible: false, targets: [approvedSortCol] },
          { orderable: false, targets: [9, 11, 13, -1] },
        ],
        scrollX: true,
        dom: '<"row"<"col-md-6"l><"col-md-6"f>>rt<"row"<"col-md-6"i><"col-md-6"p>>',
        language: {
          emptyTable: "No work order entry data available.",
          lengthMenu: "Show _MENU_ entries",
          info: "Showing _START_ to _END_ of _TOTAL_ entries",

          paginate: {
            first: "First",
            previous: "Prev",
            next: "Next",
            last: "Last",
          },
        },
        drawCallback: function () {
          stylePager(this.api());
        },
        initComplete: function () {
          stylePager(this.api());
        },
      });
    }

    const scroller =
      document.querySelector(".dataTables_scrollBody") ||
      document.querySelector(".table-responsive");
    if (scroller) {
      scroller.addEventListener(
        "wheel",
        function (e) {
          if (e.deltaY !== 0) {
            scroller.scrollLeft += e.deltaY;
            e.preventDefault();
          }
        },
        { passive: false },
      );
    }

    if (table) {
      table.addEventListener("click", function (e) {
        const btn = e.target.closest(".wo-approve-btn");
        if (!btn) {
          return;
        }
        const row = btn.closest("tr");
        const ids = rowIds(row, btn);
        confirmApprove(btn, ids);
      });
    }

    setupMaster();
  });

  function setupMaster() {
    const openButton = document.getElementById("open-work-order-master");
    const form = document.getElementById("work-order-master-form");
    const modalElement = document.getElementById("work-order-master-modal");
    if (!openButton || !form || !modalElement) {
      return;
    }

    const modal = window.bootstrap
      ? bootstrap.Modal.getOrCreateInstance(modalElement)
      : null;
    openButton.addEventListener("click", function () {
      resetMasterMode(form);

      // Set current date/time for NEW work order
      setCurrentDateTime(form);

      if (modal) {
        modal.show();
      }
    });

    document.addEventListener("click", function (event) {
      const editButton = event.target.closest(".edit-master-btn");
      if (!editButton) {
        return;
      }
      fillMasterForm(form, editButton.closest("tr"));
      if (modal) {
        modal.show();
      }
    });

    const fetchButton = form.querySelector(".fetch-sap-btn");
    if (fetchButton) {
      fetchButton.addEventListener("click", function () {
        lookupMasterSapDetails(form);
      });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      handleMasterFormSubmit(event);
    });
  }

  window.handleMasterFormSubmit = function (event) {
    if (event && event.preventDefault) {
      event.preventDefault();
    }
    const form = document.getElementById("work-order-master-form");
    if (!form) {
      return false;
    }
    if (!form.checkValidity()) {
      form.reportValidity();
      return false;
    }

    const saveButton = form.querySelector('button[type="submit"]');
    if (saveButton) {
      saveButton.disabled = true;
    }
    showMasterLoading();
    fetch(masterSaveUrl, {
      method: "POST",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: new URLSearchParams(new FormData(form)).toString(),
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, data: data };
        });
      })
      .then(function (result) {
        if (saveButton) {
          saveButton.disabled = false;
        }
        if (!result.ok || !result.data.success) {
          showMasterAlert(false, result.data.error || "Save failed.");
          return;
        }
        form.reset();
        resetMasterMode(form);
        const modalElement = document.getElementById("work-order-master-modal");
        if (modalElement && window.bootstrap) {
          bootstrap.Modal.getOrCreateInstance(modalElement).hide();
        }
        Swal.fire({
          icon: "success",
          title: "Saved",
          text: result.data.message || "Work order saved.",
          confirmButtonColor: "#198754",
        }).then(function () {
          window.location.reload();
        });
      })
      .catch(function () {
        if (saveButton) {
          saveButton.disabled = false;
        }
        showMasterAlert(false, "Save failed. Try again.");
      });
    return false;
  };

  function resetMasterMode(form) {
    form.reset();
    const entryId = form.querySelector("#master-entry-id");
    if (entryId) {
      entryId.value = "";
    }
    const saveButton = form.querySelector('button[type="submit"]');
    if (saveButton) {
      saveButton.textContent = "Save";
    }
    clearSapLookupFields(form);
  }

  function setFieldReadOnlyState(field, isReadOnly) {
    if (!field) {
      return;
    }
    field.readOnly = isReadOnly;
    if (isReadOnly) {
      field.setAttribute("readonly", "readonly");
    } else {
      field.removeAttribute("readonly");
    }
  }

  function setSapFetchLoading(button, isLoading) {
    if (!button) {
      return;
    }
    const originalHtml = button.dataset.originalHtml || button.innerHTML;
    if (isLoading) {
      button.dataset.originalHtml = originalHtml;
      button.disabled = true;
      button.innerHTML =
        '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span>';
      button.setAttribute("aria-label", "Fetching SAP details");
      return;
    }
    button.disabled = false;
    button.innerHTML = button.dataset.originalHtml || originalHtml;
    button.removeAttribute("aria-label");
  }

  function clearSapLookupFields(form) {
    const fields = [
      "coil_code",
      "input_material",
      "inp_prodloc",
      "inp_mat_stock",
      "output_material",
      "alt_bom",
      "tool_code",
      "planned_qty",
    ];
    fields.forEach(function (name) {
      const field = form.elements[name];
      if (field) {
        field.value = "";
        setFieldReadOnlyState(field, false);
      }
    });
    const inpBatch = form.querySelector("[data-inp-batch]");
    if (inpBatch) {
      inpBatch.value = "";
      setFieldReadOnlyState(inpBatch, false);
    }
  }

  function applySapLookupValues(form, data) {
    const map = {
      coil_code: data.coil_code || "",
      input_material: data.input_material || "",
      inp_prodloc: data.inp_prodloc || "",
      inp_mat_stock: data.inp_mat_stock || "",
      output_material: data.output_material || "",
      alt_bom: data.alt_bom || "",
      tool_code: data.tool_code || "",
      planned_qty: data.planned_qty || "",
    };

    Object.keys(map).forEach(function (name) {
      const field = form.elements[name];
      if (!field) {
        return;
      }
      const value = map[name] || "";
      field.value = value;
      setFieldReadOnlyState(field, Boolean(value));
    });

    const inpBatch =
      form.elements.inp_batch || form.querySelector("[data-inp-batch]");
    if (inpBatch) {
      const batchValue = map.coil_code || "";
      inpBatch.value = batchValue;
      setFieldReadOnlyState(inpBatch, Boolean(batchValue));
    }
  }

  function lookupMasterSapDetails(form) {
    const workOrder = (
      form.elements.work_order ? form.elements.work_order.value : ""
    ).trim();
    const workCenter = (
      form.elements.machine_id ? form.elements.machine_id.value : ""
    ).trim();
    const fetchButton = form.querySelector(".fetch-sap-btn");

    if (!workOrder || !workCenter) {
      clearSapLookupFields(form);
      return;
    }

    setSapFetchLoading(fetchButton, true);

    const payload = new URLSearchParams();
    payload.append("work_order", workOrder);
    payload.append("work_center", workCenter);

    fetch(lookupUrl, {
      method: "POST",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: payload.toString(),
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, data: data };
        });
      })
      .then(function (result) {
        if (!result.ok || !result.data.success) {
          clearSapLookupFields(form);
          showMasterAlert(
            false,
            result.data && result.data.error
              ? result.data.error
              : "No matching SAP data found.",
          );
          return;
        }
        applySapLookupValues(form, result.data.data || {});
      })
      .catch(function () {
        clearSapLookupFields(form);
        showMasterAlert(
          false,
          "SAP lookup failed. Please check the Work Order and Work Center.",
        );
      })
      .then(function () {
        setSapFetchLoading(fetchButton, false);
      });
  }

  function setCurrentDateTime(form) {
    const now = new Date();

    const dateField = form.elements.entry_date;

    const timeField = form.elements.entry_time;

    if (dateField) {
      const year = now.getFullYear();
      const month = String(now.getMonth() + 1).padStart(2, "0");

      const day = String(now.getDate()).padStart(2, "0");

      dateField.value = `${year}-${month}-${day}`;
    }

    if (timeField) {
      const hours = String(now.getHours()).padStart(2, "0");

      const minutes = String(now.getMinutes()).padStart(2, "0");

      const seconds = String(now.getSeconds()).padStart(2, "0");

      timeField.value = `${hours}:${minutes}:${seconds}`;
    }
  }
  function fillMasterForm(form, row) {
    const values = {
      entry_date: row.dataset.entryDate || "",
      entry_time: row.dataset.entryTime || "",

      work_order: row.dataset.dbWorkOrder,
      coil_code: row.dataset.dbCoilCode,
      input_material: row.dataset.dbInputMaterial,
      inp_prodloc: row.dataset.dbInpProdloc,
      inp_mat_stock: row.dataset.dbInpMatStock,
      output_material: row.dataset.dbOutputMaterial,
      alt_bom: row.dataset.dbAltBom,
      tool_code: row.dataset.dbToolCode,
      machine_id: row.dataset.dbMachineId,
      operator_id: row.dataset.dbOperatorId,
      work_order_count: row.dataset.dbWorkOrderCount,
      planned_qty: row.dataset.dbPlannedQty,
      rejected_count: row.dataset.dbRejectedCount,
    };

    resetMasterMode(form);

    Object.keys(values).forEach(function (name) {
      const field = form.elements[name];

      if (field) {
        field.value = values[name] || "";
      }
    });

    const inpBatchField =
      form.elements.inp_batch || form.querySelector("[data-inp-batch]");
    if (inpBatchField) {
      inpBatchField.value = values.coil_code || "";
    }

    form.elements.entry_id.value = row.getAttribute("data-entry-id") || "";

    form.querySelector('button[type="submit"]').textContent = "Update";
  }

  function showMasterLoading() {
    if (typeof Swal !== "undefined") {
      Swal.fire({
        title: "Saving",
        text: "Please wait.",
        allowOutsideClick: false,
        showConfirmButton: false,
        didOpen: function () {
          Swal.showLoading();
        },
      });
    }
  }

  function showMasterAlert(ok, text) {
    if (typeof Swal === "undefined") {
      window.alert(text);
      return;
    }
    Swal.fire({
      icon: ok ? "success" : "error",
      title: ok ? "Saved" : "Save Error",
      text: text,
      confirmButtonColor: ok ? "#198754" : "#dc3545",
    });
  }

  function cellText(row, index) {
    if (!row) {
      return "";
    }
    const cells = row.querySelectorAll("td");
    return cells[index] ? cells[index].textContent.trim() : "";
  }

  function rowIds(row, btn) {
    const source = btn || row;
    return {
      referenceId:
        (row && row.getAttribute("data-reference-id")) ||
        (source && source.getAttribute("data-reference-id")) ||
        "",
      workOrder:
        (row && row.getAttribute("data-work-order")) ||
        (source && source.getAttribute("data-work-order")) ||
        cellText(row, 6) ||
        "",
      workCenter:
        (row && row.getAttribute("data-work-center")) ||
        (source && source.getAttribute("data-work-center")) ||
        cellText(row, 15) ||
        "",
    };
  }

  function rowInputs(row) {
    const locInput = row.querySelector(".inp-prodloc");
    const stkInput = row.querySelector(".inp-mat-stock");
    const bomInput = row.querySelector(".alt-bom");
    return {
      inp_prodloc: locInput ? locInput.value.trim() : "",
      inp_mat_stock: stkInput ? stkInput.value.trim() : "",
      alt_bom: bomInput ? bomInput.value.trim() : "",
      locInput: locInput,
      stkInput: stkInput,
      bomInput: bomInput,
    };
  }

  function sapMessage(data, fallback) {
    if (!data) {
      return fallback;
    }
    return data.message || data.error || fallback;
  }

  function showLoading() {
    if (typeof Swal === "undefined") {
      return;
    }
    Swal.fire({
      title: "Posting to SAP",
      html: "Please wait while the entry is saved.",
      allowOutsideClick: false,
      allowEscapeKey: false,
      showConfirmButton: false,
      didOpen: function () {
        Swal.showLoading();
      },
    });
  }

  function showSapAlert(ok, message) {
    const text = message || (ok ? "Approved" : "Approval failed.");
    if (typeof Swal === "undefined") {
      window.alert(text);
      return;
    }
    Swal.fire({
      icon: ok ? "success" : "error",
      title: ok ? "Approved" : "SAP Error",
      text: text,
      confirmButtonColor: ok ? "#198754" : "#dc3545",
    });
  }

  function dataTable() {
    if (
      window.jQuery &&
      jQuery.fn.DataTable &&
      jQuery.fn.DataTable.isDataTable("#firststage-table")
    ) {
      return jQuery("#firststage-table").DataTable();
    }
    return null;
  }

  function stylePager(api) {
    const pager = document.querySelector(
      "#firststage-table_wrapper .dataTables_paginate",
    );

    if (!pager) {
      return;
    }

    const info = api.page.info();

    pager.classList.add("fs-pager");

    /*
     * Remove DataTables page numbers and ellipsis.
     * Keep only:
     * First | Prev | Next | Last
     */
    const unwantedButtons = pager.querySelectorAll(
      ".paginate_button.current, " +
        ".paginate_button:not(.first):not(.previous):not(.next):not(.last), " +
        ".ellipsis",
    );

    unwantedButtons.forEach(function (btn) {
      btn.remove();
    });

    /*
     * Style First / Prev / Next / Last
     */
    const firstButton = pager.querySelector(".paginate_button.first");
    const previousButton = pager.querySelector(".paginate_button.previous");
    const nextButton = pager.querySelector(".paginate_button.next");
    const lastButton = pager.querySelector(".paginate_button.last");

    [firstButton, previousButton, nextButton, lastButton].forEach(
      function (btn) {
        if (!btn) {
          return;
        }

        btn.classList.add("fs-page-btn");

        if (btn.classList.contains("disabled")) {
          btn.classList.add("fs-page-btn--disabled");
          btn.classList.remove("fs-page-btn--nav");
        } else {
          btn.classList.add("fs-page-btn--nav");
          btn.classList.remove("fs-page-btn--disabled");
        }
      },
    );

    /*
     * Remove previously created current page button
     */
    const existingCurrent = pager.querySelector(".fs-page-current");

    if (existingCurrent) {
      existingCurrent.remove();
    }

    /*
     * If only one page exists, stop here
     */
    if (info.pages <= 1) {
      return;
    }

    /*
     * Create current page button
     */
    const currentPage = document.createElement("button");

    currentPage.type = "button";
    currentPage.className = "fs-page-btn fs-page-btn--active fs-page-current";

    currentPage.textContent = String(info.page + 1);
    currentPage.disabled = true;

    /*
     * Insert current page between Prev and Next
     */
    if (nextButton) {
      pager.insertBefore(currentPage, nextButton);
    } else {
      pager.appendChild(currentPage);
    }
  }

  function moveApprovedRow(row) {
    row.setAttribute("data-approved", "1");
    const sortCell = row.querySelector(".wo-approved-sort");
    if (sortCell) {
      sortCell.textContent = "1";
    }
    const dt = dataTable();
    if (dt) {
      dt.row(row).invalidate();
      dt.order([
        [approvedSortCol, "asc"],
        [dateCol, "asc"],
      ]).draw(false);
      return;
    }
    if (row.parentNode) {
      row.parentNode.appendChild(row);
    }
  }

  function confirmApprove(btn, ids) {
    const row = btn.closest("tr");
    const fields = rowInputs(row);

    if (!ids.referenceId && !(ids.workOrder && ids.workCenter)) {
      showSapAlert(false, "Cannot identify this row for approval.");
      return;
    }

    if (typeof Swal === "undefined") {
      if (
        window.confirm(
          "Are you sure you want to approve WO " + ids.workOrder + "?",
        )
      ) {
        approveEntry(btn, ids, fields);
      }
      return;
    }

    Swal.fire({
      title: "Approve Entry?",
      text: "Work Order: " + ids.workOrder,
      icon: "question",
      showCancelButton: true,
      confirmButtonText: "Yes, approve",
      cancelButtonText: "Cancel",
      confirmButtonColor: "#0d6efd",
      cancelButtonColor: "#6c757d",
    }).then(function (result) {
      if (result.isConfirmed) {
        approveEntry(btn, ids, fields);
      }
    });
  }

  function approveEntry(btn, ids, fields) {
    const row = btn.closest("tr");
    btn.disabled = true;
    btn.textContent = "Approving...";
    showLoading();

    const formData = new URLSearchParams();
    if (ids.referenceId) {
      formData.append("reference_id", ids.referenceId);
    }
    formData.append("work_order", ids.workOrder);
    formData.append("work_center", ids.workCenter);
    formData.append("inp_prodloc", fields.inp_prodloc);
    formData.append("inp_mat_stock", fields.inp_mat_stock);
    formData.append("alt_bom", fields.alt_bom);

    fetch(approveUrl, {
      method: "POST",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: formData.toString(),
    })
      .then(function (res) {
        return res.json().then(function (data) {
          return { ok: res.ok, data: data };
        });
      })
      .then(function (result) {
        if (!result.ok || !result.data.success) {
          btn.disabled = false;
          btn.textContent = "Approve";
          showSapAlert(false, sapMessage(result.data, "Approval failed."));
          return;
        }

        const locCell = row.querySelector(".inp-prodloc-cell");
        if (locCell) {
          locCell.textContent =
            result.data.inp_prodloc || fields.inp_prodloc || "—";
        }
        const stkCell = row.querySelector(".inp-mat-stock-cell");
        if (stkCell) {
          stkCell.textContent =
            result.data.inp_mat_stock || fields.inp_mat_stock || "—";
        }
        const bomCell = row.querySelector(".alt-bom-cell");
        if (bomCell) {
          bomCell.textContent = result.data.alt_bom || fields.alt_bom || "—";
        }

        const cell = btn.closest("td");
        if (cell) {
          cell.innerHTML = '<span class="badge bg-success">Approved</span>';
        }
        moveApprovedRow(row);
        showSapAlert(true, sapMessage(result.data, "Approved"));
      })
      .catch(function () {
        btn.disabled = false;
        btn.textContent = "Approve";
        showSapAlert(false, "Something went wrong. Please try again.");
      });
  }
})();
