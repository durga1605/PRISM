(function () {
  const meta = document.getElementById("process-master-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const urlProcessMaster = meta.urlProcessMaster || "";
  const urlUpdateProcess = meta.urlUpdateProcess || "";
  const urlDeleteProcess = meta.urlDeleteProcess || "";

  const table = new Tabulator("#processTable", {
    layout: "fitColumns",
    placeholder: "No Process Found",

    columns: [
      { title: "S.NO", formatter: "rownum", width: 70 },
      { title: "PROCESS NAME", field: "process_name" },
      {
        title: "ACTION",
        hozAlign: "center",
        formatter: () => `
                <button class="btn btn-primary btn-xs edit">Edit</button>
                <button class="btn btn-danger btn-xs delete ms-1">Delete</button>
            `,
        cellClick: (e, cell) => {
          const row = cell.getRow();
          const data = row.getData();

          if (e.target.classList.contains("edit")) editProcess(row, data);
          if (e.target.classList.contains("delete")) deleteProcess(row, data);
        },
      },
    ],
  });

  function loadProcesses() {
    $.get(`${urlProcessMaster}?ajax=1`, (r) => table.setData(r.rows));
  }
  loadProcesses();

  $("#processInputs").on("click", ".add-btn", function () {
    $("#processInputs").append(`
        <div class="input-group mb-2 process-row">
            <input type="text" class="form-control form-control-sm process-input"
                   placeholder="ENTER PROCESS NAME">
            <button type="button" class="btn btn-danger remove-btn">×</button>
        </div>
    `);
  });

  $("#processInputs").on("click", ".remove-btn", function () {
    $(this).closest(".process-row").remove();
  });

  $("#saveProcessBtn").click(() => {
    const processes = [];

    $(".process-input").each(function () {
      if (this.value.trim()) {
        processes.push({ process_name: this.value.trim() });
      }
    });

    if (!processes.length) {
      Swal.fire("Required", "Enter at least one process", "warning");
      return;
    }

    fetch(urlProcessMaster, {
      method: "POST",
      headers: {
        "X-CSRFToken": csrftoken,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ processes }),
    }).then(() => {
      Swal.fire("Saved", "Processes saved successfully", "success");
      $("#processInputs").html(`
            <div class="input-group mb-2 process-row">
                <input type="text" class="form-control form-control-sm process-input"
                       placeholder="ENTER PROCESS NAME">
                <button type="button" class="btn btn-success add-btn">+</button>
            </div>
        `);
      loadProcesses();
    });
  });

  function editProcess(row, data) {
    Swal.fire({
      title: "Edit Process",
      input: "text",
      inputValue: data.process_name,
      showCancelButton: true,
      confirmButtonText: "Update",
      confirmButtonColor: "#198754",
      didOpen: () => {
        const input = Swal.getInput();
        input.value = input.value.toUpperCase();

        input.addEventListener("input", () => {
          input.value = input.value.toUpperCase();
        });
      },
      preConfirm: (value) => {
        if (!value) {
          Swal.showValidationMessage("Process name required");
        }
        return value.toUpperCase();
      },
    }).then((r) => {
      if (!r.isConfirmed) return;

      fetch(urlUpdateProcess, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}&process_name=${r.value}`,
      }).then(() => {
        row.update({ process_name: r.value });
        Swal.fire("Updated", "Process updated successfully", "success");
      });
    });
  }

  function deleteProcess(row, data) {
    Swal.fire({
      title: "Delete Process?",
      icon: "warning",
      showCancelButton: true,
      confirmButtonText: "Delete",
    }).then((r) => {
      if (!r.isConfirmed) return;

      fetch(urlDeleteProcess, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}`,
      }).then(() => {
        row.delete();
        Swal.fire("Deleted", "", "success");
      });
    });
  }

  document.addEventListener("input", function (e) {
    if (e.target.classList.contains("process-input")) {
      e.target.value = e.target.value.toUpperCase();
    }
  });
})();
