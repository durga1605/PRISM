const _meta = document.getElementById("setup-inspection-meta").dataset;
const URL_FILTER = _meta.urlFilter;
const URL_APPROVE = _meta.urlApprove;

function blockInvalidKeys(e) {
  if (["-", "+", ".", "e", "E"].includes(e.key)) {
    return false;
  }
  return true;
}

function allowOnlyNumbers(input) {
  input.value = input.value.replace(/[^0-9]/g, "");
}

$(document).on("keydown", ".approved-count-input", function (e) {
  return blockInvalidKeys(e);
});

$(document).ready(function () {
  var table = $("#setupTable").DataTable({
    paging: true,
    searching: true,
    ordering: true,
    order: [[0, "desc"]],
  });

  $(document).on("input", ".approved-count-input", function () {
    allowOnlyNumbers(this);
    var row = $(this).closest("tr");
    var approved = parseInt($(this).val()) || 0;
    var setupCount = parseInt(row.find("td").eq(4).text()) || 0;

    if (approved > setupCount) {
      Swal.fire({
        icon: "error",
        title: "Invalid Input",
        text: "Approved count cannot be greater than Setup count",
      });

      $(this).val(setupCount);
      row.find(".rejected-count-input").val(0);
      return;
    }

    var rejected = setupCount - approved;
    row.find(".rejected-count-input").val(rejected);
  });

  $("#filterBtn").click(function () {
    var formData = $("#filterForm").serialize();
    $("#loading").removeClass("d-none");

    $.ajax({
      url: URL_FILTER,
      type: "POST",
      data: formData,
      dataType: "json",
      headers: { "X-CSRFToken": getCSRFToken() },

      success: function (data) {
        table.clear();

        if (data.setup_report.length === 0) {
          table.row.add(["No data found", "", "", "", "", "", "", ""]).draw();
        } else {
          $.each(data.setup_report, function (i, row) {
            var isApproved = row.status === "Approved";
            var date = row.timestamp ? row.timestamp.substring(0, 10) : "";

            table.row.add([
              date,
              row.operator_id || "",
              row.machine_id || "",
              row.work_order || "",
              row.setup_count || "",

              `<input type="text"
                                    class="form-control approved-count-input"
                                    value="${row.approved_count || 0}"
                                    style="width:80px;"
                                    inputmode="numeric"
                                    ${isApproved ? "readonly" : ""}>`,

              `<input type="number"
                                    class="form-control rejected-count-input"
                                    value="${row.rejected_count || 0}"
                                    style="width:80px;"
                                    readonly>`,

              isApproved
                ? `<button class="btn btn-secondary btn-sm" disabled>Approved</button>`
                : `<button type="button"
                                            class="btn btn-success btn-sm approval-btn"
                                            data-workorder="${row.work_order}"
                                            data-machine_id="${row.machine_id}"
                                            data-date="${date}">
                                        Approval
                                    </button>`,
            ]);
          });

          table.draw();
        }
      },

      complete: function () {
        $("#loading").addClass("d-none");
      },

      error: function () {
        $("#loading").addClass("d-none");
        Swal.fire("Error", "Error loading setup inspection data", "error");
      },
    });
  });

  $("#clearBtn").click(function () {
    $("#filterForm")[0].reset();
    $("#filterBtn").click();
  });

  $(document).on("click", ".approval-btn", function () {
    var button = $(this);
    var row = button.closest("tr");

    var workOrder = button.data("workorder");
    var machine_id = button.data("machine_id");
    var date = button.data("date");

    var setupCount = parseInt(row.find("td").eq(4).text()) || 0;
    var approvedCount = parseInt(row.find(".approved-count-input").val()) || 0;
    var rejectedCount = parseInt(row.find(".rejected-count-input").val()) || 0;

    if (approvedCount === 0 && rejectedCount === 0) {
      Swal.fire("Error", "Please enter Approved Count before approval", "error");
      return;
    }

    Swal.fire({
      title: "Confirm Approval?",
      html: `
                    <b>Setup Count:</b> ${setupCount}<br>
                    <b>Approved Count:</b> ${approvedCount}<br>
                    <b>Rejected Count:</b> ${rejectedCount}
                `,
      icon: "question",
      showCancelButton: true,
      confirmButtonText: "Yes, Approve",
      cancelButtonText: "Cancel",
    }).then((result) => {
      if (!result.isConfirmed) return;

      button.prop("disabled", true).text("Processing...");
      $("#loading").removeClass("d-none");

      $.ajax({
        url: URL_APPROVE,
        type: "POST",
        headers: { "X-CSRFToken": getCSRFToken() },
        data: {
          work_order: workOrder,
          machine_id: machine_id,
          date: date,
          setup_count: setupCount,
          approved_count: approvedCount,
          rejected_count: rejectedCount,
        },

        success: function (response) {
          Swal.fire({
            icon: "success",
            title: "Approved",
            text: response.message || "Approval successful",
            timer: 1500,
            showConfirmButton: false,
          });

          button
            .removeClass("btn-success")
            .addClass("btn-secondary")
            .text("Approved")
            .prop("disabled", true);

          row.find(".approved-count-input").prop("readonly", true);
        },

        error: function (xhr) {
          button.prop("disabled", false).text("Approval");

          Swal.fire(
            "Error",
            xhr.responseJSON?.error || "Approval failed",
            "error",
          );
        },

        complete: function () {
          $("#loading").addClass("d-none");
        },
      });
    });
  });
});
