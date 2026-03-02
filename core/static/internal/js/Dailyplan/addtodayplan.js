document.addEventListener("DOMContentLoaded", function () {
    const today = new Date().toISOString().split("T")[0];
    document.getElementById("plan_date").value = today;
    document.getElementById("plan_date").min = today;

    $("#part_name").change(function () {
        const partName = $(this).val();
        const partId = $(this).find(':selected').data('id');
        const container = $("#machine-info-container");
        const url = $("#getMachinesByPartUrl").val();
        const csrfToken = $("#csrfToken").val();

        container.html("<p>Loading machines...</p>");

        $.ajax({
            url: url,
            type: "POST",
            data: {
                part_name: partName,
                csrfmiddlewaretoken: csrfToken
            },
            success: function (data) {
                console.log("Received data:", data);

                if (!data || !data.data || data.data.length === 0) {
                    container.html("<p>No processes found for the selected part.</p>");
                    return;
                }

                let table = `
                    <h5 class="mb-3">Available Processes & Machines</h5>
                    <input type="hidden" name="partno_id" value="${partId}">
                    <div class="table-responsive">
                    <table class="table table-bordered">
                        <thead>
                            <tr>
                                <th>SNO</th>
                                <th>Process Description</th>
                                <th>Machine Name</th>
                                <th>Planned Qty</th>
                            </tr>
                        </thead>
                        <tbody>
                `;

                data.data.forEach((item, index) => {
                    table += `
                        <tr>
                            <td>${index + 1}</td>
                            <td>
                                <input type="text" class="form-control" value="${item.description}" disabled>
                                <input type="hidden" name="process_name_${index}" value="${item.description}">
                                <input type="hidden" name="old_process_name_${index}" value="${item.description}">
                            </td>
                            <td>
                                <input type="text" class="form-control" value="${item.machine_name}" disabled>
                                <input type="hidden" name="machine_description_${index}" value="${item.machine_name}">
                            </td>
                            <td>
                                <input type="number" class="form-control" name="planned_qty_${index}" min="0" step="1" required>
                            </td>
                        </tr>
                    `;
                });

                table += `
                        </tbody>
                    </table>
                    </div>
                    <input type="hidden" name="process_count" value="${data.data.length}">
                `;

                container.html(table);
            },
            error: function () {
                container.html("<p class='text-danger'>Error loading machine data.</p>");
            }
        });
    });
});
