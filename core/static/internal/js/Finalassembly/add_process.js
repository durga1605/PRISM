$(document).ready(function () {
  if (typeof SlimSelect !== "undefined" && document.getElementById("plant_name")) {
    new SlimSelect({
      select: "#plant_name",
    });
  }

  if (typeof $.fn.DataTable !== "undefined" && $("#subprocessTable").length) {
    $("#subprocessTable").DataTable({
      paging: true,
      searching: true,
      ordering: true,
      info: true,
      responsive: true,
    });
  }

  const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
  tooltipTriggerList.map(function (tooltipTriggerEl) {
    return new bootstrap.Tooltip(tooltipTriggerEl);
  });
});
