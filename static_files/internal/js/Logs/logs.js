
$(document).ready(function () {
    $('#machineTable').DataTable({
        paging: true,
        searching: true,
        ordering: true,
        info: true,
        responsive: true,
        order: [[0, 'desc']]
    });
});
