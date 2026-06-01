$(document).ready(function () {
  const meta = document.getElementById("edit-final-ass-meta")?.dataset;
  const urlGetSapSubprocess = meta?.urlGetSapSubprocess || "";
  const urlAddProcessSequence = meta?.urlAddProcessSequence || "";
  const csrfToken = meta?.csrfToken || "";
  const projectName = meta?.projectName || "";

  $("#getsubprocess").click(function () {
    const material_code = $("#material_code").val().trim();

    if (!material_code) {
      alert("Please enter a Process Name.");
      return;
    }

    $.ajax({
      url: urlGetSapSubprocess,
      type: "GET",
      dataType: "json",
      data: {
        project_name: projectName,
        material_code: material_code,
      },
      success: function (response) {
        $("#subprocessContainer").empty();

        const data = response.bapi_result;

        if (data && data.length > 0) {
          data.forEach((item, index) => {
            const row = `
                                <tr>
                                    <td>
                                        <input type="checkbox" class="subprocess-checkbox">
                                    </td>
                                    <td class="serial-no">${index + 1}</td>
                                    <td class="sub-process-name">${item.DESCRIPTION}</td>
                                    <td class="material-code">${item.MATERIAL}</td>
                                </tr>
                            `;
            $("#subprocessContainer").append(row);
          });
        } else {
          $("#subprocessContainer").append(`<tr><td colspan="3">No data found</td></tr>`);
        }
      },
      error: function () {
        $("#subprocessContainer").empty().append(`<tr><td colspan="3">Error fetching data</td></tr>`);
      },
    });
  });

  $("#submitsubprocess").click(function () {
    const subprocessList = [];

    $("#subprocessContainer tr").each(function () {
      const isChecked = $(this).find(".subprocess-checkbox").is(":checked");

      if (isChecked) {
        const sno = $(this).find(".serial-no").text().trim();
        const sub_process_name = $(this).find(".sub-process-name").text().trim();

        subprocessList.push({
          sno: sno,
          subprocess: sub_process_name,
        });
      }
    });

    if (subprocessList.length === 0) {
      Swal.fire({
        icon: "warning",
        title: "Select at least one!",
        text: "Please select minimum one subprocess.",
        confirmButtonColor: "#3085d6",
      });
      return;
    }
    $.ajax({
      url: urlAddProcessSequence,
      type: "POST",
      contentType: "application/json",
      data: JSON.stringify({
        process_name: projectName,
        processseq: subprocessList,
      }),
      headers: {
        "X-CSRFToken": csrfToken,
      },
      success: function (response) {
        if (response.success) {
          Swal.fire("Success", "Sub Process added successfully!", "success").then(() => {
            window.location.href = response.redirect_url;
          });
        } else {
          Swal.fire("Error", response.message, "error");
        }
      },
    });
  });
});
