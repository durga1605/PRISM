const _meta = document.getElementById("qualityfeeder-meta").dataset;
const URL_FILTER = _meta.urlFilter;
const URL_APPROVE = _meta.urlApprove;

$(document).ready(function () {
  var table = $("#wipreport").DataTable({
    paging: true,
    searching: true,
    ordering: true,
    info: true,
    responsive: false,
    scrollX: true,
    autoWidth: false,
    order: [[0, "desc"]],
  });

  function qfAdjustTable() {
    try {
      table.columns.adjust();
    } catch (e) {
      /* ignore */
    }
  }
  qfAdjustTable();
  setTimeout(qfAdjustTable, 150);
  let qfResizeTimer = null;
  $(window).on("resize orientationchange", function () {
    if (qfResizeTimer) clearTimeout(qfResizeTimer);
    qfResizeTimer = setTimeout(qfAdjustTable, 100);
  });

  $(document).on("input", ".rework-count-input", function () {
    var row = $(this).closest("tr");
    var reworkCount = parseInt($(this).val()) || 0;
    var rejectedCount = parseInt(row.find("td").eq(9).text()) || 0;
    if (reworkCount > rejectedCount) {
      Swal.fire({
        icon: "error",
        title: "Invalid Input",
        text: "Rework Count cannot be greater than Total Rejected Qty!",
      });
      $(this).val(rejectedCount);
      row.find(".rejection-qty-input").val(0);
      return;
    }
    var rejectionQty = rejectedCount - reworkCount;
    row.find(".rejection-qty-input").val(rejectionQty);
  });

  $("#filterBtn").click(function () {
    var formData = $("#filterForm").serialize();
    $("#loading").removeClass("d-none");
    $.ajax({
      url: URL_FILTER,
      type: "POST",
      data: formData,
      dataType: "json",
      headers: {
        "X-CSRFToken": getCSRFToken(),
      },
      success: function (data) {
        table.clear();
        if (data.wipreport.length === 0) {
          table.row
            .add([
              "No data found",
              "",
              "",
              "",
              "",
              "",
              "",
              "",
              "",
              "",
              "",
              "",
              "",
            ])
            .draw();
        } else {
          $.each(data.wipreport, function (index, trace) {
            var date = trace.timestamp ? trace.timestamp.substring(0, 10) : "";
            var isApproved = trace.status === "Approved";

            table.row.add([
              date,
              trace.sap_plant_code || "",
              trace.material_code || "",
              trace.part_name || "",
              trace.machine_id || "",
              trace.machine_description || "",
              trace.work_order || "",
              trace.wo_qty || "",
              trace.partial_qty || "",
              trace.rejected_count || "",
              `<input type="number" class="form-control rework-count-input" value="${
                trace.rework_count || 0
              }" min="0" style="width:80px;" ${isApproved ? "readonly" : ""}>`,
              `<input type="number" class="form-control rejection-qty-input" value="${
                trace.rejection_by_qa || 0
              }" min="0" style="width:80px;" readonly>`,
              isApproved
                ? `<button type="button" class="btn btn-secondary btn-sm ms-1" disabled>Approved</button>`
                : `<button type="button" class="btn btn-success btn-sm ms-1 approval-btn"
                                          data-workorder="${trace.work_order || ""}"
                                          data-plant="${trace.sap_plant_code || ""}"
                                          data-material="${trace.material_code || ""}"
                                          data-date="${date}"
                                          data-description="${trace.machine_description || ""}"
                                          data-machine_id="${trace.machine_id || ""}">
                                          Approval
                                      </button>`,
            ]);
          });
          table.draw();
        }
        setTimeout(qfAdjustTable, 0);
      },
      complete: function () {
        $("#loading").addClass("d-none");
      },
      error: function () {
        $("#loading").addClass("d-none");
        Swal.fire({
          icon: "error",
          title: "Error",
          text: "Error occurred while loading data.",
        });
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
    var plant = button.data("plant");
    var material = button.data("material");
    var date = button.data("date");
    var description = button.data("description");
    var wo_qty = parseInt(row.find("td").eq(7).text()) || 0;
    var partial_qty = parseInt(row.find("td").eq(8).text()) || 0;
    var rejectedCount = parseInt(row.find("td").eq(9).text()) || 0;
    var reworkCount = parseInt(row.find(".rework-count-input").val()) || 0;
    var rejectionQty = parseInt(row.find(".rejection-qty-input").val()) || 0;

    if (!workOrder || !plant) {
      Swal.fire({
        icon: "error",
        title: "Error",
        text: "Missing data to approve.",
      });
      return;
    }

    Swal.fire({
      title: "Are you sure?",
      text: `You are about to save:\n- Rework Count: ${reworkCount}\n- Rejection Quantity: ${rejectionQty}\n\nThis action cannot be undone.`,
      icon: "question",
      showCancelButton: true,
      confirmButtonColor: "#3085d6",
      cancelButtonColor: "#d33",
      confirmButtonText: "Yes, save it!",
      cancelButtonText: "Cancel",
    }).then((result) => {
      if (result.isConfirmed) {
        button.prop("disabled", true).text("Processing...");
        $("#loading").removeClass("d-none");

        $.ajax({
          url: URL_APPROVE,
          type: "POST",
          data: {
            work_order: workOrder,
            plant: plant,
            machine_id: machine_id,
            material: material,
            date: date,
            description: description,
            rejected_count: rejectedCount,
            wo_qty: wo_qty,
            partial_qty: partial_qty,
            rework_count: reworkCount,
            rejection_qty: rejectionQty,
          },
          headers: { "X-CSRFToken": getCSRFToken() },
          success: function (response) {
            Swal.fire({
              icon: "success",
              title: "Success",
              text: response.message || "Approval successful!",
              timer: 2000,
              showConfirmButton: false,
            });

            button
              .removeClass("btn-success")
              .addClass("btn-secondary")
              .text("Approved")
              .prop("disabled", true);

            row.find(".rework-count-input").prop("readonly", true);

            setTimeout(function () {
              $("#filterBtn").click();
            }, 2000);
          },
          error: function (xhr) {
            button.prop("disabled", false).text("Approval");

            Swal.fire({
              icon: "error",
              title: "Error",
              text: xhr.responseJSON?.error || "Error while approving.",
            });
          },
          complete: function () {
            $("#loading").addClass("d-none");
          },
        });
      }
    });
  });
});
