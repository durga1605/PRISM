(function () {
  const meta = document.getElementById("tool-child-table-meta")?.dataset;
  const urlUpdateTpl = meta?.urlUpdateChildToolTpl || "";

  $(document).ready(function () {
    $("#childToolTable").DataTable({
      paging: true,
      searching: true,
      ordering: true,
      info: true,
      responsive: true,
    });
  });

  $(document).on("click", ".deleteChildBtn", function (e) {
    e.preventDefault();

    const url = $(this).data("url");

    Swal.fire({
      title: "Are you sure?",
      text: "This child tool will be deleted!",
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#d33",
      cancelButtonColor: "#6c757d",
      confirmButtonText: "Yes, delete it!",
    }).then((result) => {
      if (result.isConfirmed) {
        window.location.href = url;
      }
    });
  });

  $(document).on("click", ".editChildBtn", function (e) {
    e.preventDefault();

    const id = $(this).data("id");

    $("#editChildName").val($(this).data("name"));
    $("#editChildCode").val($(this).data("code"));

    const finalUrl = urlUpdateTpl.replace("0", id);
    $("#editChildForm").attr("action", finalUrl);

    $("#editChildModal").modal("show");
  });
})();
