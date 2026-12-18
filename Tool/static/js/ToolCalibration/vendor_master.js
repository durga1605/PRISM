(function () {
  const meta = document.getElementById("vendor-master-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const urlVendorMaster = meta.urlVendorMaster || "";
  const urlUpdateVendor = meta.urlUpdateVendor || "";
  const urlDeleteVendor = meta.urlDeleteVendor || "";

  const table = new Tabulator("#vendorTable", {
    layout: "fitColumns",
    maxHeight: "420px",
    placeholder: "No Vendors Found",

    columns: [
      { title: "S.NO", formatter: "rownum", width: 70 },
      { title: "VENDOR NAME", field: "vendor_name" },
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

          if (e.target.classList.contains("edit")) editVendor(row, data);
          if (e.target.classList.contains("delete")) deleteVendor(row, data);
        },
      },
    ],
  });

  function loadVendors() {
    $.get(`${urlVendorMaster}?ajax=1`, (r) => table.setData(r.rows));
  }
  loadVendors();

  $("#vendorInputs").on("click", ".add-btn", function () {
    $("#vendorInputs").append(`
        <div class="input-group mb-2 vendor-row">
            <input type="text" class="form-control form-control-sm vendor-input"
                   placeholder="ENTER VENDOR NAME">
            <button type="button" class="btn btn-danger remove-btn">×</button>
        </div>
    `);
  });

  $("#vendorInputs").on("click", ".remove-btn", function () {
    $(this).closest(".vendor-row").remove();
  });

  $("#saveVendorsBtn").click(() => {
    const vendors = [];
    $(".vendor-input").each(function () {
      if (this.value.trim()) {
        vendors.push({ vendor_name: this.value.trim() });
      }
    });

    if (!vendors.length) {
      Swal.fire("Required", "Enter at least one vendor", "warning");
      return;
    }

    fetch(urlVendorMaster, {
      method: "POST",
      headers: {
        "X-CSRFToken": csrftoken,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ vendors }),
    }).then(() => {
      Swal.fire("Saved", "Vendors saved successfully", "success");
      $("#vendorInputs").html(`
            <div class="input-group mb-2 vendor-row">
                <input type="text" class="form-control form-control-sm vendor-input"
                       placeholder="ENTER VENDOR NAME">
                <button type="button" class="btn btn-success add-btn">+</button>
            </div>
        `);
      loadVendors();
    });
  });

  function editVendor(row, data) {
    Swal.fire({
      title: "Edit Vendor",
      input: "text",
      inputValue: data.vendor_name,
      showCancelButton: true,
      confirmButtonText: "Update",
      didOpen: () => {
        const input = Swal.getInput();
        input.value = input.value.toUpperCase();

        input.addEventListener("input", () => {
          input.value = input.value.toUpperCase();
        });
      },
      preConfirm: (value) => {
        if (!value) {
          Swal.showValidationMessage("Vendor name required");
        }
        return value.toUpperCase();
      },
    }).then((r) => {
      if (!r.isConfirmed) return;

      fetch(urlUpdateVendor, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}&vendor_name=${r.value}`,
      }).then(() => {
        row.update({ vendor_name: r.value });
        Swal.fire("Updated", "Vendor updated successfully", "success");
      });
    });
  }

  function deleteVendor(row, data) {
    Swal.fire({
      title: "Delete Vendor?",
      icon: "warning",
      showCancelButton: true,
      confirmButtonText: "Delete",
    }).then((r) => {
      if (!r.isConfirmed) return;

      fetch(urlDeleteVendor, {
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

  function forceUpperCase(el) {
    el.addEventListener("input", function () {
      this.value = this.value.toUpperCase();
    });
  }

  document.querySelectorAll(".vendor-input").forEach(forceUpperCase);

  $("#vendorInputs").on("click", ".add-btn", function () {
    setTimeout(() => {
      document.querySelectorAll(".vendor-input").forEach(forceUpperCase);
    }, 50);
  });
})();
