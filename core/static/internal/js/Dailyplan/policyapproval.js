document.querySelectorAll('.plan').forEach(planDiv => {
    const planId = planDiv.dataset.planId;
    const startTime = planDiv.dataset.startTime;
    const endTime = planDiv.dataset.endTime;
    const partName = planDiv.dataset.partName;
    const plannedQty = planDiv.dataset.plannedQty;
    const processName = planDiv.dataset.processName;
    const machineDescription = planDiv.dataset.machineDescription;
    const createdAt = planDiv.dataset.createdAt;

    const acceptBtn = planDiv.querySelector('.btn-outline-success');
    const rejectBtn = planDiv.querySelector('.btn-outline-danger');

    acceptBtn.addEventListener('click', () => {
        Swal.fire({
            title: 'Are you sure to accept?',
            icon: 'question',
            showCancelButton: true,
            confirmButtonText: 'Yes, accept it!',
            cancelButtonText: 'Cancel',
        }).then((result) => {
            if (result.isConfirmed) {
                updateStatus(planId, 'accepted');
            }
        });
    });

    rejectBtn.addEventListener('click', () => {
        Swal.fire({
            title: 'Are you sure to reject?',
            icon: 'warning',
            showCancelButton: true,
            confirmButtonText: 'Yes, reject it!',
            cancelButtonText: 'Cancel',
        }).then((result) => {
            if (result.isConfirmed) {
                updateStatus(planId, 'rejected');
            }
        });
    });

    function updateStatus(planId, status) {
        $.ajax({
            url: document.getElementById("updateStatus").value,
            method: "POST",
            headers: { "X-CSRFToken": document.getElementById("csrfToken").value },
            contentType: "application/json",
            data: JSON.stringify({
                plan_id: planId,
                status: status,
                part_name: partName,
                planned_quantity: plannedQty,
                process_name: processName,
                machine_description: machineDescription,
                start_time: startTime,
                end_time: endTime,
                created_at: createdAt,
            }),

            success: function(data) {
                if (data.message) {
                    acceptBtn.style.display = 'none';
                    rejectBtn.style.display = 'none';

                    const messageEl = document.createElement('p');
                    messageEl.textContent = status === 'accepted' ? '✅ Accepted the plan' : '❌ Rejected the plan';
                    messageEl.style.fontWeight = 'bold';
                    messageEl.style.color = status === 'accepted' ? '#28a745' : '#dc3545';
                    messageEl.style.marginTop = '8px';

                    acceptBtn.parentElement.appendChild(messageEl);

                    Swal.fire('Success!', 'Plan ' + status, 'success');
                } else if (data.error) {
                    Swal.fire('Error!', data.error, 'error');
                }
            },
            error: function(xhr) {
                Swal.fire('Request failed!', xhr.responseText, 'error');
            }
        });
    }
});
