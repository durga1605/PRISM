$(document).ready(function () {
  $("#Downtime").DataTable({
    paging: true,
    searching: true,
    ordering: true,
    info: true,
    responsive: true,
  });
  $('[data-toggle="tooltip"]').tooltip();
});
