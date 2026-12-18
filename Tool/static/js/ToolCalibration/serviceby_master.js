(function () {
  const meta = document.getElementById("service-master-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const urlServiceMaster = meta.urlServiceMaster || "";
  const urlUpdateService = meta.urlUpdateService || "";
  const urlDeleteService = meta.urlDeleteService || "";

  const table = new Tabulator("#serviceTable", {
    layout: "fitColumns",
    maxHeight: "420px",
    placeholder: "No Services Found",

    columns: [
      { title: "S.NO", formatter: "rownum", width: 70 },
      { title: "SERVICE NAME", field: "service_name" },
      {
        title: "ACTION",
        hozAlign: "center",
        width: 170,
        formatter: () => `
                    <button class="btn btn-primary btn-xs edit">Edit</button>
                    <button class="btn btn-danger btn-xs delete ms-1">Delete</button>
                `,
        cellClick: function (e, cell) {
          const row = cell.getRow();
          const data = row.getData();

          if (e.target.classList.contains("edit")) {
            editPopup(row, data);
          }
          if (e.target.classList.contains("delete")) {
            deleteRow(row, data);
          }
        },
      },
    ],
  });

  function loadServices() {
    $.get(`${urlServiceMaster}?ajax=1`, function (resp) {
      table.setData(resp.rows);
    });
  }
  loadServices();

  document.getElementById("serviceInputs").addEventListener("click", function (e) {
    if (e.target.classList.contains("add-btn")) {
      const newRow = document.createElement("div");
      newRow.className = "input-group mb-2 service-row";
      newRow.innerHTML = `
                <input type="text" class="form-control form-control-sm service-input"
                    placeholder="ENTER SERVICE NAME">
                <button type="button" class="btn btn-danger remove-btn">×</button>
            `;
      document.getElementById("serviceInputs").appendChild(newRow);

      forceUpperCase(newRow.querySelector("input"));
    }

    if (e.target.classList.contains("remove-btn")) {
      e.target.closest(".service-row").remove();
    }
  });

  document.getElementById("saveAllBtn").addEventListener("click", () => {
    const inputs = document.querySelectorAll(".service-input");
    const services = [];

    inputs.forEach((input) => {
      const val = input.value.trim();
      if (val) {
        services.push({ service_name: val });
      }
    });

    if (!services.length) {
      Swal.fire({
        icon: "warning",
        title: "Required",
        text: "Enter at least one service name",
      });
      return;
    }

    fetch(urlServiceMaster, {
      method: "POST",
      headers: {
        "X-CSRFToken": csrftoken,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ services }),
    }).then(() => {
      Swal.fire("Saved", "Services saved successfully", "success");

      document.getElementById("serviceInputs").innerHTML = `
                <div class="input-group mb-2 service-row">
                    <input type="text" class="form-control form-control-sm service-input"
                           placeholder="ENTER SERVICE NAME">
                    <button type="button" class="btn btn-success add-btn">+</button>
                </div>
            `;

      loadServices();
    });
  });

  function editPopup(row, data) {
    Swal.fire({
      title: "Edit Service",
      input: "text",
      inputValue: data.service_name,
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
          Swal.showValidationMessage("Service name required");
        }
        return value.toUpperCase();
      },
    }).then((result) => {
      if (!result.isConfirmed) return;

      fetch(urlUpdateService, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}&service_name=${result.value}`,
      }).then(() => {
        row.update({ service_name: result.value });
        Swal.fire("Updated", "Service updated successfully", "success");
      });
    });
  }

  function deleteRow(row, data) {
    Swal.fire({
      title: "Delete Service?",
      text: "This action cannot be undone",
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#dc3545",
      confirmButtonText: "Delete",
    }).then((result) => {
      if (!result.isConfirmed) return;

      fetch(urlDeleteService, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}`,
      }).then(() => {
        row.delete();
        Swal.fire("Deleted", "Service removed", "success");
      });
    });
  }

  function forceUpperCase(el) {
    el.addEventListener("input", function () {
      this.value = this.value.toUpperCase();
    });
  }
  document.querySelectorAll("input[type='text'], textarea").forEach((el) => forceUpperCase(el));
})();
