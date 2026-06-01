const _meta = document.getElementById("planned-downtime-meta").dataset;
const PLANNED_DT_URL = _meta.urlAdd;

function getCsrf() {
  return document.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
}

function updatePlannedSubmitState() {
  const $btn = $("#plannedDowntimeSubmit");
  const machine = ($("[name='process_name']").val() || "").trim();
  if (!machine) {
    $btn.prop("disabled", true);
    return;
  }
  let complete = 0;
  let invalid = false;
  $("#breakReasonContainer .break-row").each(function () {
    const name = ($(this).find("[name='break_name[]']").val() || "").trim();
    const minRaw = $(this).find("[name='time_minutes[]']").val();
    const nameEmpty = !name;
    const minEmpty = minRaw === "" || minRaw == null;
    if (nameEmpty && minEmpty) {
      return;
    }
    if (nameEmpty || minEmpty) {
      invalid = true;
      return false;
    }
    const min = Number(minRaw);
    if (Number.isNaN(min) || min <= 0) {
      invalid = true;
      return false;
    }
    complete++;
  });
  $btn.prop("disabled", invalid || complete < 1);
}

/** Build arrays from complete rows only (same order as DOM). */
function collectCompleteBreakRows() {
  const break_name = [];
  const time_minutes = [];
  $("#breakReasonContainer .break-row").each(function () {
    const name = ($(this).find("[name='break_name[]']").val() || "").trim();
    const minRaw = $(this).find("[name='time_minutes[]']").val();
    const nameEmpty = !name;
    const minEmpty = minRaw === "" || minRaw == null;
    if (nameEmpty && minEmpty) {
      return;
    }
    const min = Number(minRaw);
    if (!name || Number.isNaN(min) || min <= 0) {
      return;
    }
    break_name.push(name);
    time_minutes.push(String(min));
  });
  return { break_name, time_minutes };
}

document.addEventListener("DOMContentLoaded", function () {
  const procSelect = document.querySelector('select[name="process_name"]');
  if (procSelect && typeof SlimSelect !== "undefined") {
    new SlimSelect({ select: 'select[name="process_name"]' });
  }
});

$(document).ready(function () {
  updatePlannedSubmitState();

  $(document).on("change", 'select[name="process_name"]', function () {
    $("#breakReasonContainer").empty();
    updatePlannedSubmitState();
  });

  $("#addBreakReason").click(function () {
    let breakIndex = $(".break-row").length + 1;
    let newRow = `
        <div class="row mt-2 break-row">
          <div class="col-md-2">
            <input type="text" name="sno[]" class="form-control sno" value="${breakIndex}" readonly>
          </div>
          <div class="col-md-5">
            <input type="text" name="break_name[]" placeholder="Enter the Break Name" class="form-control break-name-input" required>
          </div>
          <div class="col-md-3">
            <input type="number" name="time_minutes[]" placeholder="Enter Minutes" class="form-control break-minutes-input" min="1" step="1" required>
          </div>
          <div class="col-md-2 text-center">
            <button type="button" class="btn btn-danger btn-sm deleteBreak"><i class="fas fa-trash-alt"></i></button>
          </div>
        </div>`;
    $("#breakReasonContainer").append(newRow);
    updatePlannedSubmitState();
  });

  $("#breakReasonContainer").on("click", ".deleteBreak", function () {
    $(this).closest(".break-row").remove();
    $(".break-row").each(function (idx) {
      $(this).find(".sno").val(idx + 1);
    });
    updatePlannedSubmitState();
  });

  $("#breakReasonContainer").on(
    "input change keyup",
    ".break-name-input, .break-minutes-input",
    function () {
      updatePlannedSubmitState();
    }
  );

  $("#plannedDowntimeSubmit").click(function (e) {
    e.preventDefault();
    if ($(this).prop("disabled")) return;

    const { break_name, time_minutes } = collectCompleteBreakRows();
    if (break_name.length === 0) {
      Swal.fire({
        icon: "warning",
        title: "Incomplete",
        text: "Add at least one break with name and minutes, or remove empty rows.",
      });
      return;
    }

    const formData = {
      process_name: $("[name='process_name']").val(),
      break_name,
      time_minutes,
    };
    $.ajax({
      url: PLANNED_DT_URL,
      type: "POST",
      data: JSON.stringify(formData),
      contentType: "application/json",
      headers: {
        "X-CSRFToken":
          $("[name=csrfmiddlewaretoken]").val() || getCsrf() || _meta.csrfToken,
      },
      success: function (response) {
        if (response.success) {
          Swal.fire({
            icon: "success",
            title: "Success",
            text: "Planned Downtime saved successfully!",
            showConfirmButton: false,
            timer: 2000,
          }).then(() => {
            window.location.href = response.redirect_url;
          });
        }
      },
      error: function () {
        Swal.fire({
          icon: "error",
          title: "Error",
          text: "An error occurred while saving downtime!",
        });
      },
    });
  });
});
