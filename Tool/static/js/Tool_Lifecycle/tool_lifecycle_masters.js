/* Tool Life Cycle Master Management */
(function () {
  const meta = document.getElementById("master-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const urlMaster = meta.urlMaster || "";
  const urlUpdate = meta.urlUpdate || "";
  const urlDelete = meta.urlDelete || "";

  const CATEGORY_LABELS = {
    team_leader: "Team Leader",
    mfg_responsible: "MFG Responsible",
    week: "Week",
    cutting_element: "Main Cutting Element Name",
    starting_stage: "Starting Stage",
  };

  const pills = document.getElementById("masterCategoryPills");
  const categoryLabel = document.getElementById("masterCategoryLabel");

  const table = new Tabulator("#masterTable", {
    layout: "fitColumns",
    placeholder: "No Masters Found",
    columns: [
      { title: "NAME", field: "name", width: 420 },
      {
        title: "ACTION",
        hozAlign: "center",
        width: 180,
        formatter: () => `
            <button class="btn btn-primary btn-xs edit">Edit</button>
            <button class="btn btn-danger btn-xs delete ms-1">Delete</button>
        `,
        cellClick: (e, cell) => {
          const row = cell.getRow();
          const data = row.getData();
          if (e.target.classList.contains("edit")) editRow(row, data);
          if (e.target.classList.contains("delete")) deleteRow(row, data);
        },
      },
    ],
  });

  function loadMasters(category = "") {
    $.ajax({
      url: urlMaster,
      data: { ajax: "1", category: category },
      success: (resp) => {
        if (category) {
          table.setData((resp.rows || []).map((r) => ({ ...r, category: category, category_name: CATEGORY_LABELS[category] || category })));
        } else {
          table.setData(resp.rows || []);
        }
      },
      error: () => Swal.fire("Error", "Failed to load masters", "error"),
    });
  }

  function selectCategory(category) {
    document.querySelectorAll("#masterCategoryPills .nav-link").forEach((btn) => {
        const active = btn.dataset.category === category;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    document.getElementById("masterCategory").value = category;
    document.getElementById("masterName").focus();

    if (categoryLabel) {
        categoryLabel.textContent = category
            ? CATEGORY_LABELS[category] || category
            : "All Categories";
    }

    loadMasters(category);
  }

  if (pills) {
    pills.addEventListener("click", (e) => {
      const btn = e.target.closest(".nav-link");
      if (!btn) return;
      selectCategory(btn.dataset.category || "");
    });
  }

  loadMasters();

  document.getElementById("masterInputs").addEventListener("click", (e) => {
    if (e.target.classList.contains("add-btn")) {
      const row = document.createElement("div");
      row.className = "input-group mb-2 master-row";
      row.innerHTML = `
          <input type="text" class="form-control form-control-sm master-input" placeholder="ENTER NAME">
          <button type="button" class="btn btn-danger remove-btn">×</button>
      `;
      document.getElementById("masterInputs").appendChild(row);
      forceUpperCase(row.querySelector("input"));
    }
    if (e.target.classList.contains("remove-btn")) {
      e.target.closest(".master-row").remove();
    }
  });

  document.getElementById("saveMasterBtn").addEventListener("click", () => {
    const category = document.getElementById("masterCategory").value;
    const names = Array.from(
      document.querySelectorAll(".master-input")
    ).map((el) => el.value.trim()).filter(Boolean);

    if (!category) {
      Swal.fire("Required", "Select a master category", "warning");
      return;
    }
    if (!names.length) {
      Swal.fire("Required", "Enter at least one name", "warning");
      return;
    }

    fetch(urlMaster, {
      method: "POST",
      headers: {
        "X-CSRFToken": csrftoken,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ category, names }),
    })
      .then((res) => res.json())
      .then((resp) => {
        if (resp.status !== "success") {
          Swal.fire("Failed", resp.msg || "Could not save master", "error");
          return;
        }
        Swal.fire("Saved", "Masters saved successfully", "success");
        document.getElementById("masterInputs").innerHTML = `
            <div class="input-group mb-2 master-row">
                <input type="text" class="form-control form-control-sm master-input" placeholder="ENTER NAME">
                <button type="button" class="btn btn-danger remove-btn">×</button>
            </div>
        `;
        loadMasters(document.querySelector("#masterCategoryPills .nav-link.active")?.dataset.category || "");
      })
      .catch(() => Swal.fire("Error", "Request failed", "error"));
  });

  function editRow(row, data) {
    Swal.fire({
      title: "Edit " + (CATEGORY_LABELS[data.category] || "Master"),
      input: "text",
      inputValue: data.name,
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
        if (!value) Swal.showValidationMessage("Name is required");
        return value.toUpperCase();
      },
    }).then((result) => {
      if (!result.isConfirmed) return;
      fetch(urlUpdate, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ id: data.id, category: data.category, name: result.value }),
      })
        .then((res) => res.json())
        .then((resp) => {
          if (resp.status !== "success") {
            Swal.fire("Failed", resp.msg || "Could not update master", "error");
            return;
          }
          row.update({ name: result.value });
          Swal.fire("Updated", "Master updated successfully", "success");
        })
        .catch(() => Swal.fire("Error", "Request failed", "error"));
    });
  }

  function deleteRow(row, data) {
    Swal.fire({
      title: "Delete Master?",
      text: `Delete "${data.name}" from ${CATEGORY_LABELS[data.category] || "this category"}?`,
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#dc3545",
      confirmButtonText: "Delete",
    }).then((result) => {
      if (!result.isConfirmed) return;
      fetch(urlDelete, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ id: data.id }),
      })
        .then((res) => res.json())
        .then((resp) => {
          if (resp.status !== "deleted") {
            Swal.fire("Failed", resp.msg || "Could not delete master", "error");
            return;
          }
          row.delete();
          Swal.fire("Deleted", "Master deleted", "success");
        })
        .catch(() => Swal.fire("Error", "Request failed", "error"));
    });
  }

  function forceUpperCase(el) {
    el.addEventListener("input", function () {
      this.value = this.value.toUpperCase();
    });
  }
})();