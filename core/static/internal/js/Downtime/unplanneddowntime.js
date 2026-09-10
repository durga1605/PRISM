const _meta = document.getElementById("unplanned-downtime-meta").dataset;
const URL_SHORT_TEXT = _meta.urlShortText;
const URL_SUBMIT = _meta.urlSubmit;

document
  .getElementById("addBreakReason")
  .addEventListener("click", function () {
    const tpl = document.getElementById("unplanned-break-row-template");
    if (!tpl || !tpl.content) return;
    const container = document.getElementById("breakReasonContainer");
    const node = tpl.content.cloneNode(true);
    container.appendChild(node);
    const row = container.lastElementChild;
    const codeSel = row.querySelector(".code-select");
    const grpSel = row.querySelector(".code-group-select");
    if (typeof SlimSelect !== "undefined") {
      if (codeSel) new SlimSelect({ select: codeSel });
      if (grpSel) new SlimSelect({ select: grpSel });
    }
  });

$(document).on("click", ".deleteBreak", function () {
  $(this).closest(".break-row").remove();
});

$(document).on("change", ".codeGroupSelect", function () {
  var codeGroup = $(this).val();
  var shortTextSelect = $(this).closest(".break-row").find(".shortTextSelect");

  if (codeGroup) {
    $.ajax({
      url: URL_SHORT_TEXT,
      type: "POST",
      headers: {
        "X-CSRFToken": $("[name=csrfmiddlewaretoken]").val(),
      },
      data: {
        code_group: codeGroup,
        csrfmiddlewaretoken: _meta.csrfToken,
      },
      success: function (data) {
        shortTextSelect.empty();
        shortTextSelect.append('<option value="">Select Short Text</option>');
        data.forEach(function (item) {
          shortTextSelect.append(
            '<option value="' +
              item.short_text +
              '">' +
              item.short_text +
              "</option>",
          );
        });
      },
      error: function () {
        alert("Error fetching short text");
      },
    });
  } else {
    shortTextSelect
      .empty()
      .append('<option value="">Select Short Text</option>');
  }
});

$(document).ready(function () {
  $("#unplannedDowntimeForm").submit(function (e) {
    e.preventDefault();

    let formData = {
      process_name: $("[name='process_name']").val(),
      date: $("[name='date']").val(),
      code: [],
      code_group: [],
      short_text: [],
      shift: [],
      time_minutes: [],
    };

    $(".break-row").each(function () {
      formData.code.push($(this).find("[name='code']").val());
      formData.code_group.push($(this).find("[name='code_group']").val());
      formData.short_text.push($(this).find("[name='short_text']").val());
      formData.shift.push($(this).find("[name='shift']").val());
      formData.time_minutes.push($(this).find("[name='time_minutes[]']").val());
    });

    $.ajax({
      url: URL_SUBMIT,
      type: "POST",
      data: JSON.stringify(formData),
      contentType: "application/json",
      headers: {
        "X-CSRFToken": $("[name=csrfmiddlewaretoken]").val(),
      },
      success: function (response) {
        if (response.success) {
          Swal.fire({
            icon: "success",
            title: "Success",
            text: "Unplanned Downtime saved successfully!",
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
          text: "An error occurred while saving Unplanned downtime!",
        });
      },
    });
  });
});
