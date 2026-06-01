$(document).ready(function () {
  $("#Planneddowntime").DataTable({
    paging: true,
    searching: true,
    ordering: true,
    info: true,
    responsive: true,
    order: [[0, "desc"]],
  });

  // Enable Bootstrap Tooltip
  $('[data-toggle="tooltip"]').tooltip();
});
