(function () {
  const url =
    document.getElementById("tool-master-meta")?.dataset?.urlGetAllTools || "";

  function getCsrfToken() {
    return (
      document.querySelector('input[name="csrfmiddlewaretoken"]')?.value || ""
    );
  }

  function openToolSearch() {
    if (!url) return;
    fetch(url, {
      method: "GET",
      headers: {
        "X-CSRFToken": getCsrfToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      credentials: "same-origin",
    })
      .then((r) => r.json())
      .then((data) => {
        if (!data || data.success !== true) {
          Swal.fire("Error", "Invalid SAP response", "error");
          return;
        }

        const tools = data.data || [];

        if (tools.length === 0) {
          Swal.fire("No Tools Found", "SAP returned empty table", "warning");
          return;
        }

        const container = document.getElementById("component-containers");
        container.innerHTML = "";

        tools.forEach((tool) => {
          const html = `
                <div class="card p-2 component-container">
                    <div class="row component-row">

                        <div class="col-lg-3">
                            <label class="form-label fw-bold">Tool No</label>
                            <input type="text" class="form-control" name="tool_no[]" value="${tool.tool_no}">
                        </div>

                        <div class="col-lg-3">
                            <label class="form-label fw-bold">Product No</label>
                            <input type="text" class="form-control" name="tool_name[]" value="${tool.product}">
                        </div>

                        <div class="col-lg-2">
                            <label class="form-label fw-bold">Tool Life (Count)</label>
                            <input type="text" class="form-control" name="cycle_time[]" value="">
                        </div>

                        <div class="col-md-2">
                            <label class="form-label fw-bold">Status</label>
                            <select class="form-control" name="status[]">
                                <option value="Active" ${tool.status === "Active" ? "selected" : ""}>Available</option>
                                <option value="Inactive" ${tool.status === "Inactive" ? "selected" : ""}>Discard</option>
                            </select>
                        </div>
                    </div>
                </div>
                `;
          container.insertAdjacentHTML("beforeend", html);
        });

        Swal.fire({
          icon: "success",
          title: "Loaded",
          text: "SAP Tool Details Loaded",
          timer: 1000,
          showConfirmButton: false,
        });
      })
      .catch((err) => {
        console.error(err);
        Swal.fire("Error", "Failed to fetch tool details", "error");
      });
  }

  document
    .getElementById("tool-master-fetch-btn")
    ?.addEventListener("click", openToolSearch);
})();
