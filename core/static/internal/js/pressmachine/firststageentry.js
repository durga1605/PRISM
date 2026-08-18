(function () {
  "use strict";

  const approveUrl = "/pressmachine/firststage/approve/";
  const approvedSortCol = 0;
  const dateCol = 4;

  document.addEventListener("DOMContentLoaded", function () {
    if (window.jQuery && jQuery.fn.DataTable) {
      jQuery("#firststage-table").DataTable({
        pageLength: 10,
        order: [
          [approvedSortCol, "asc"],
          [dateCol, "desc"],
        ],
        columnDefs: [
          { visible: false, targets: [approvedSortCol] },
          { orderable: false, targets: [9, 11, 13, -1] },
        ],
        scrollX: true,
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

    const table = document.getElementById("firststage-table");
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
  });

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
        [dateCol, "desc"],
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
