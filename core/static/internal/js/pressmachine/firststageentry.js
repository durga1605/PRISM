(function () {
  "use strict";

  const approveUrl = "/pressmachine/firststage/approve/";

  document.addEventListener("DOMContentLoaded", function () {
    if (window.jQuery && jQuery.fn.DataTable) {
      jQuery("#firststage-table").DataTable({
        pageLength: 10,
        order: [[0, "desc"]],
        columnDefs: [{ orderable: false, targets: -1 }],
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

    const buttons = document.querySelectorAll(".wo-approve-btn");
    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        const referenceId = btn.getAttribute("data-reference-id");
        confirmApprove(btn, referenceId);
      });
    });
  });

  function confirmApprove(btn, referenceId) {
    if (typeof Swal === "undefined") {
      if (window.confirm("Are you sure you want to approve this entry?")) {
        approveEntry(btn, referenceId);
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
        approveEntry(btn, referenceId);
      }
    });
  }

  function approveEntry(btn, referenceId) {
    const row = btn.closest("tr");
    btn.disabled = true;
    btn.textContent = "Approving...";

    const formData = new URLSearchParams();
    formData.append("reference_id", referenceId);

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
        const flagCell = row.querySelector(".wo-flag");
        if (flagCell) {
          flagCell.textContent = "1";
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
