(function () {
  const d = document.getElementById("cnc-machine-data-meta")?.dataset || {};
  const urlGetPartnumbers = d.urlGetPartnumbers || "";
  const urlGetCells = d.urlGetCells || "";
  const urlGetMachines = d.urlGetMachines || "";
  const urlApplyFilters = d.urlApplyFilters || "";
  const csrfToken = d.csrfToken || "";

  new SlimSelect({ select: "#project" });
  new SlimSelect({ select: "#shift" });
  let slimPartNumber;
  let slimCell;
  let slimProcess;

  function applyFilters() {
    const projectId = $("#project").val();
    const partnumberId = $("#partnumber").val();
    const cellId = $("#cell").val();
    const processId = $("#process").val();
    const shift = $("#shift").val();

    $.ajax({
      url: urlApplyFilters,
      type: "POST",
      contentType: "application/json",
      data: JSON.stringify({
        project: projectId,
        partnumber: partnumberId,
        cell: cellId,
        process: processId,
        shift: shift,
      }),
      headers: { "X-CSRFToken": csrfToken },
      success: function (response) {
        $("#machineTable tbody").empty();
        if (response.data && response.data.length > 0) {
          $.each(response.data, function (index, item) {
            $("#machineTable tbody").append(`
                            <tr>
                                <td>${item.timestamp}</td>
                                <td>${item.process}</td>
                                <td>${item.SigOP}</td>
                                <td>${item.SigAL}</td>
                                <td>${item.Mode}</td>
                                <td>${item.shift}</td>
                                <td>${item.PowONTime}</td>
                                <td>${item.RunTime}</td>
                                <td>${item.CutTime}</td>
                            </tr>
                        `);
          });
        } else {
          $("#machineTable tbody").append(`
                        <tr>
                            <td colspan="11" class="text-center">No data found</td>
                        </tr>
                    `);
        }
      },
    });
  }

  $("#project").on("change", function () {
    const projectId = $(this).val();
    $("#partnumber").html('<option value="">Loading...</option>').trigger("change");

    if (projectId) {
      $.ajax({
        url: urlGetPartnumbers,
        type: "POST",
        contentType: "application/json",
        data: JSON.stringify({ project_code: projectId }),
        headers: { "X-CSRFToken": csrfToken },
        success: function (response) {
          $("#partnumber").html('<option value="">Select Part Number</option>');
          $.each(response.part_numbers, function (index, item) {
            $("#partnumber").append(`<option value="${item.value}">${item.text}</option>`);
          });

          if (slimPartNumber) slimPartNumber.destroy();
          slimPartNumber = new SlimSelect({ select: "#partnumber" });
        },
      });
      $("#new").removeClass("d-none");
      $("#partnumber").closest(".col-md-2").removeClass("d-none");
      applyFilters();
    } else {
      $("#new").addClass("d-none");
      $("#partnumber, #cell, #process, #shift, #date").closest(".col-md-2").addClass("d-none");
    }
  });

  $("#partnumber").on("change", function () {
    const partnumberId = $(this).val();
    $("#cell").html('<option value="">Loading...</option>').trigger("change");

    if (partnumberId) {
      $.ajax({
        url: urlGetCells,
        type: "POST",
        contentType: "application/json",
        data: JSON.stringify({ cell_id: partnumberId }),
        headers: { "X-CSRFToken": csrfToken },
        success: function (response) {
          $("#cell").html('<option value="">Select Cell</option>');
          $.each(response.cells, function (index, item) {
            $("#cell").append(`<option value="${item.value}">${item.text}</option>`);
          });

          if (slimCell) slimCell.destroy();
          slimCell = new SlimSelect({ select: "#cell" });
        },
      });
      $("#cell").closest(".col-md-2").removeClass("d-none");
      applyFilters();
    } else {
      $("#cell, #process, #shift, #date").closest(".col-md-2").addClass("d-none");
    }
  });

  $("#cell").on("change", function () {
    const cellId = $(this).val();
    $("#process").html('<option value="">Loading...</option>').trigger("change");

    if (cellId) {
      $.ajax({
        url: urlGetMachines,
        type: "POST",
        contentType: "application/json",
        data: JSON.stringify({ cell_id: cellId }),
        headers: { "X-CSRFToken": csrfToken },
        success: function (response) {
          $("#process").html('<option value="">Select Process</option>');
          $.each(response.processs, function (index, item) {
            $("#process").append(`<option value="${item.value}">${item.text}</option>`);
          });

          if (slimProcess) slimProcess.destroy();
          slimProcess = new SlimSelect({ select: "#process" });
        },
      });
      $("#process").closest(".col-md-2").removeClass("d-none");
      applyFilters();
    } else {
      $("#process, #shift").closest(".col-md-3").addClass("d-none");
    }
  });

  $("#process").on("change", function () {
    if ($(this).val()) {
      $("#shift").closest(".col-md-3").removeClass("d-none");
      applyFilters();
    } else {
      $("#shift").closest(".col-md-3").addClass("d-none");
    }
  });

  $("#shift").on("change", function () {
    applyFilters();
  });

  $(document).ready(function () {
    $("#new").addClass("d-none");
    if (typeof $.fn.DataTable !== "undefined" && $("#machineTable").length) {
      $("#machineTable").DataTable({
        paging: true,
        searching: true,
        ordering: true,
        info: true,
        responsive: true,
      });
    }
  });
})();
