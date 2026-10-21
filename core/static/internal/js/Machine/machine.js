document.addEventListener("DOMContentLoaded", function () {
    const meta = document.getElementById("machine-master-meta")?.dataset;
    const urlSap = meta?.urlGetSapWorkcenters || "";
    const urlLineList = meta?.urlLineList || "";

    // Load line names from PMS_line_master into the Line dropdown
    async function loadLines() {
        if (!urlLineList) return;
        try {
            const res = await fetch(urlLineList, {
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            const data = await res.json();
            if (!data.success || !data.lines) return;

            const lineDropdown = document.getElementById("lineDropdown");
            if (!lineDropdown) return;

            // Keep the placeholder option
            lineDropdown.innerHTML = '<option value="">Select Line</option>';

            data.lines.forEach((line) => {
                if (!line.line_name) return;
                const opt = document.createElement("option");
                opt.value = line.line_name;
                opt.textContent = line.line_name;
                lineDropdown.appendChild(opt);
            });
        } catch (err) {
            console.error("Line list fetch error:", err);
        }
    }

    loadLines();

    document.addEventListener("click", function (e) {
        if (e.target.closest(".remove-machine-btn")) {
            e.target.closest(".machine-container").remove();
        }
    });

    document
        .getElementById("fetchSapBtn")
        ?.addEventListener("click", function () {
            if (!urlSap) return;

            Swal.fire({
                title: "Fetching...",
                text: "Please wait while we load workcenters.",
                allowOutsideClick: false,
                didOpen: () => {
                    Swal.showLoading();
                },
            });

            fetch(urlSap)
                .then((resp) => resp.json())
                .then((data) => {
                    Swal.close();

                    if (!data.workcenters || data.workcenters.length === 0) {
                        Swal.fire(
                            "No Data",
                            "No SAP Workcenters found.",
                            "warning",
                        );
                        return;
                    }

                    document.getElementById("machine-wrapper").innerHTML = "";

                    data.workcenters.forEach((wc) => {
                        const cellOptions =
                            document.getElementById("cell-template").innerHTML;

                        const block = document.createElement("div");
                        block.classList.add("card", "p-2", "machine-container");

                        block.innerHTML = `
                        <div class="row">

                            <div class="col-lg-3">
                                <label class="form-label fw-bold">Machine ID (Workcenter)</label>
                                <input type="text" name="serial_number[]" class="form-control" value="${wc.machine_id}" readonly>
                            </div>

                            <div class="col-lg-3">
                                <label class="form-label fw-bold">Machine Name</label>
                                <input type="text" name="machine_name[]" class="form-control" value="${wc.machine_name}">
                            </div>

                            <div class="col-lg-3">
                                <label class="form-label fw-bold">Machine Type</label>
                                <input type="text" name="machine_type[]" class="form-control" value="${wc.machine_type}">
                            </div>

                            <div class="col-lg-3">
                                <label class="form-label fw-bold">Status</label>
                                <select name="status[]" class="form-control">
                                    <option value="Active">Active</option>
                                    <option value="Inactive">Inactive</option>
                                </select>
                            </div>

                            <div class="col-lg-3 mt-2">
                                <label class="form-label fw-bold">Installation Date</label>
                                <input type="date" name="installation_date[]" class="form-control">
                            </div>

                            <div class="col-lg-3 mt-2">
                                <label class="form-label fw-bold">Last Maintenance Date</label>
                                <input type="date" name="last_maintenance_date[]" class="form-control">
                            </div>

                            <div class="col-lg-3 mt-2">
                                <label class="form-label fw-bold">Cell Name</label>
                                <select name="cell_name[]" class="form-control">${cellOptions}</select>
                            </div>

                            <div class="col-lg-3 mt-4 d-flex align-items-end">
                                <button type="button" class="btn btn-danger btn-sm remove-machine-btn">
                                    <i class="fa fa-trash"></i> Remove
                                </button>
                            </div>

                        </div>
                    `;

                        document
                            .getElementById("machine-wrapper")
                            .appendChild(block);
                    });
                });
            fetch(urlSap)
                .then(async (resp) => {
                    const text = await resp.text();

                    console.log("HTTP Status:", resp.status);
                    console.log("Response:", text);

                    if (!resp.ok) {
                        throw new Error(`HTTP ${resp.status}: ${text}`);
                    }

                    try {
                        return JSON.parse(text);
                    } catch (error) {
                        throw new Error(
                            "Server did not return valid JSON: " + text,
                        );
                    }
                })
                .then((data) => {
                    console.log("SAP Workcenter Data:", data);

                    Swal.close();

                    if (!data.workcenters || data.workcenters.length === 0) {
                        Swal.fire(
                            "No Data",
                            "No SAP Workcenters found.",
                            "warning",
                        );
                        return;
                    }

                    // your existing code...
                })
                .catch((error) => {
                    console.error("SAP Fetch Error:", error);

                    Swal.close();

                    Swal.fire(
                        "Error",
                        error.message || "Failed to fetch SAP workcenters.",
                        "error",
                    );
                });
        });
});
