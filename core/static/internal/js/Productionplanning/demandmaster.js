const _meta = document.getElementById("demand-master-meta").dataset;
const URL_FETCH = _meta.urlFetch;
const URL_SAVE = _meta.urlSave;
const CSRF_TOKEN = _meta.csrfToken;

let fetchedDemandData = [];

document.getElementById("demandForm").addEventListener("submit", function (e) {
  e.preventDefault();

  const container = document.getElementById("demandTableBody");
  container.innerHTML = `
        <div class="text-center py-4">
            <div class="spinner-border text-primary"></div>
        </div>`;

  fetchedDemandData = [];
  document.getElementById("saveDemandBtn").disabled = true;

  fetch(URL_FETCH, {
    method: "POST",
    body: new FormData(this),
  })
    .then((res) => res.json())
    .then((res) => {
      container.innerHTML = "";

      if (!res.status || !res.data.length) {
        container.innerHTML = `
                <div class="text-center text-muted py-4">
                    No data found
                </div>`;
        return;
      }

      res.data.forEach((row) => {
        fetchedDemandData.push(row);
        const index = fetchedDemandData.length - 1;

        container.insertAdjacentHTML(
          "beforeend",
          `
                <div class="card shadow-sm mb-3 demand-row" data-index="${index}">
                    <div class="card-body p-3">
                        <div class="row g-2">

                            <div class="col-md-1">
                                <label class="form-label">Plant</label>
                                <input class="form-control form-control-sm" value="${row.plant}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Old Material</label>
                                <input class="form-control form-control-sm" value="${row.old_material}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Material</label>
                                <input class="form-control form-control-sm" value="${row.material}" readonly>
                            </div>

                            <div class="col-md-2">
                                <label class="form-label">Description</label>
                                <input class="form-control form-control-sm" value="${row.material_desc}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Customer</label>
                                <input class="form-control form-control-sm" value="${row.customer_name}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Month</label>
                                <input class="form-control form-control-sm" value="${row.month}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Creation</label>
                                <input class="form-control form-control-sm" value="${row.creation_date}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Pdatu</label>
                                <input class="form-control form-control-sm" value="${row.pdatu}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Req Plan</label>
                                <input class="form-control form-control-sm" value="${row.req_plan_no}" readonly>
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Planned Qty</label>
                                <input type="number"
                                    class="form-control form-control-sm planned-qty"
                                    value="${row.planned_qty}">
                            </div>
                            <div class="col-md-1">
                                <label class="form-label">safety Stock</label>
                                <input type="number"
                                    class="form-control form-control-sm safety-stock"
                                    value="${row.safety_stock}">
                            </div>

                            <div class="col-md-1">
                                <label class="form-label">Open FG Stock</label>
                                <input type="number"
                                    class="form-control form-control-sm open-fg-stock"
                                    value="${row.openfgstock}">
                            </div>
                            <div class="col-md-1">
                                <label class="form-label">Open WIP Stock</label>
                                <input type="number"
                                    class="form-control form-control-sm open-wip-stock"
                                    value="${row.openwipstock}">
                            </div>
                            <div class="col-md-1">
                                <label class="form-label">Input Material</label>
                                <input type="text"
                                    class="form-control form-control-sm input-material"
                                    value="${row.input_material}">
                            </div>

                        </div>
                    </div>
                </div>
            `,
        );
      });

      document.getElementById("saveDemandBtn").disabled = false;
    });
});

document.addEventListener("input", function (e) {
  const rowEl = e.target.closest(".demand-row");
  if (!rowEl) return;

  const index = rowEl.dataset.index;

  if (e.target.classList.contains("planned-qty")) {
    fetchedDemandData[index].planned_qty = e.target.value;
  }

  if (e.target.classList.contains("safety-stock")) {
    fetchedDemandData[index].safety_stock = e.target.value;
  }

  if (e.target.classList.contains("open-fg-stock")) {
    fetchedDemandData[index].openfgstock = e.target.value;
  }

  if (e.target.classList.contains("open-wip-stock")) {
    fetchedDemandData[index].openwipstock = e.target.value;
  }

  if (e.target.classList.contains("input-material")) {
    fetchedDemandData[index].input_material = e.target.value;
  }
});

document.getElementById("saveDemandBtn").addEventListener("click", function () {
  if (!fetchedDemandData.length) return;

  Swal.fire({
    title: "Are you sure?",
    text: "Do you want to save this demand data?",
    icon: "warning",
    showCancelButton: true,
    confirmButtonText: "Yes, Save",
    cancelButtonText: "Cancel",
    confirmButtonColor: "#28a745",
    cancelButtonColor: "#d33",
  }).then((result) => {
    if (!result.isConfirmed) return;

    const btn = document.getElementById("saveDemandBtn");
    btn.disabled = true;
    btn.innerText = "Saving...";

    fetch(URL_SAVE, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": CSRF_TOKEN,
      },
      body: JSON.stringify({
        sap_plant_code: document.querySelector('[name="sap_plant_code"]').value,
        demand_date: document.querySelector('[name="demand_date"]').value,
        data: fetchedDemandData,
      }),
    })
      .then((res) => res.json())
      .then((res) => {
        if (!res.status) {
          Swal.fire({
            icon: "error",
            title: "Already Saved",
            html: `
                        <ul style="text-align:left">
                            ${res.duplicates.map((d) => `<li>${d}</li>`).join("")}
                        </ul>
                    `,
          });
        } else {
          Swal.fire({
            icon: "success",
            title: "Saved!",
            text: res.message,
            timer: 2000,
            showConfirmButton: false,
          });
        }

        btn.disabled = false;
        btn.innerText = "Save Demand";
      })
      .catch(() => {
        Swal.fire("Error", "Failed to save demand", "error");
        btn.disabled = false;
        btn.innerText = "Save Demand";
      });
  });
});
