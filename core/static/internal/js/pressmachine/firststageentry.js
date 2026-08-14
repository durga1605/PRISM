(function () {
  "use strict";

  const approveUrl = "/pressmachine/firststage/approve/";

  document.addEventListener("DOMContentLoaded", function () {
    if (window.jQuery && jQuery.fn.DataTable) {
      jQuery("#firststage-table").DataTable({
        pageLength: 10,
        order: [[3, "desc"]],
        columnDefs: [{ orderable: false, targets: [8, 10, -1] }],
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

    document.querySelectorAll(".wo-approve-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        const referenceId = btn.getAttribute("data-reference-id");
        confirmApprove(btn, referenceId);
      });
    });
  });

  function rowInputs(row) {
    const locInput = row.querySelector(".inp-prodloc");
    const stkInput = row.querySelector(".inp-mat-stock");
    return {
      inp_prodloc: locInput ? locInput.value.trim() : "",
      inp_mat_stock: stkInput ? stkInput.value.trim() : "",
      locInput: locInput,
      stkInput: stkInput,
    };
  }

  function confirmApprove(btn, referenceId) {
    const row = btn.closest("tr");
    const fields = rowInputs(row);

    if (!fields.inp_prodloc) {
      alert("Enter Inp Prod Loc before approve.");
      if (fields.locInput) fields.locInput.focus();
      return;
    }
    if (!fields.inp_mat_stock) {
      alert("Enter Inp Mat Stock before approve.");
      if (fields.stkInput) fields.stkInput.focus();
      return;
    }

    if (typeof Swal === "undefined") {
      if (window.confirm("Are you sure you want to approve this entry?")) {
        approveEntry(btn, referenceId, fields);
      }
      return;
    }

    Swal.fire({
      title: "Approve Entry?",
      text: "Reference ID: " + referenceId,
      icon: "question",
      showCancelButton: true,
      confirmButtonText: "Yes, approve",
      cancelButtonText: "Cancel",
      confirmButtonColor: "#0d6efd",
      cancelButtonColor: "#6c757d",
    }).then(function (result) {
      if (result.isConfirmed) {
        approveEntry(btn, referenceId, fields);
      }
    });
  }

  function approveEntry(btn, referenceId, fields) {
    const row = btn.closest("tr");
    btn.disabled = true;
    btn.textContent = "Approving...";

    const formData = new URLSearchParams();
    formData.append("reference_id", referenceId);
    formData.append("inp_prodloc", fields.inp_prodloc);
    formData.append("inp_mat_stock", fields.inp_mat_stock);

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
          alert(result.data.error || "Approval failed.");
          btn.disabled = false;
          btn.textContent = "Approve";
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

        const cell = btn.closest("td");
        if (cell) {
          cell.innerHTML = '<span class="badge bg-success">Approved</span>';
        }
        if (typeof Swal !== "undefined") {
          Swal.fire({
            icon: "success",
            title: "Approved",
            text: "Reference ID: " + referenceId,
            timer: 1500,
            showConfirmButton: false,
          });
        }
      })
      .catch(function () {
        alert("Something went wrong. Please try again.");
        btn.disabled = false;
        btn.textContent = "Approve";
      });
  }
})();
