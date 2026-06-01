$(document).ready(function () {
  if (typeof $.fn.DataTable === "undefined") {
    return;
  }
  $("#subprocessTable").DataTable({
    responsive: true,
    language: {
      emptyTable: "No subprocesses found.",
    },
  });
});
