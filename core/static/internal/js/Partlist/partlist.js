$(document).ready(function () {
    $('.add-partno').on('click', function () {
        var projectId = $(this).data('project-id');

        Swal.fire({
            title: 'Add Part Number',
            html: `
                <input id="partNumber" class="form-control" placeholder="Part Number">
                <input id="partName" class="form-control mt-3" placeholder="Part Name">
            `,
            showCancelButton: true,
            confirmButtonText: 'Save',
            preConfirm: () => {
                var partNumber = $('#partNumber').val().trim();
                var partName = $('#partName').val().trim();
                if (!partNumber || !partName) {
                    Swal.showValidationMessage('Both Part Number and Part Name are required!');
                }
                return { partNumber, partName, projectId };
            }
        }).then((result) => {
            if (result.isConfirmed) {
                $.ajax({
                    url: `/add_partno/${result.value.projectId}/`,
                    method: "POST",
                    data: {
                        part_number: result.value.partNumber,
                        part_name: result.value.partName,
                        csrfmiddlewaretoken: getCSRFToken()
                    },
                    success: function (response) {
                        if (response.success) {
                            Swal.fire({
                                icon: 'success',
                                title: 'Success!',
                                text: 'Part Number added successfully!',
                                timer: 2000,
                                showConfirmButton: false
                            }).then(() => {
                                setTimeout(() => location.reload(), 1000);
                            });
                        } else {
                            Swal.fire('Error', 'Part number already exists', 'error');
                        }
                    },
                    error: function () {
                        Swal.fire('Error', 'Something went wrong', 'error');
                    }
                });
            }
        });
    });
});

