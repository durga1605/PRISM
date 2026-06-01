$(document).ready(function () {
  $("#subprocessTable").DataTable({
    responsive: true,
    language: {
      emptyTable: "No subprocesses found.",
    },
  });
});
