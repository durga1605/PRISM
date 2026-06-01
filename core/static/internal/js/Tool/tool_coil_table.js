(function () {
  const meta = document.getElementById("tool-coil-table-meta")?.dataset;
  const urlUpdateTpl = meta?.urlUpdateCoilTpl || "";

  $(document).ready(function () {
    $("#coiltable").DataTable({
      paging: true,
      searching: true,
      ordering: true,
      info: true,
      responsive: true,
    });
  });

  $(document).on("click", ".editCoilBtn", function () {
    const id = $(this).data("id");

    $("#editCoilName").val($(this).data("name"));
    $("#editCoilCode").val($(this).data("code"));

    const finalUrl = urlUpdateTpl.replace("0", id);
    $("#editCoilForm").attr("action", finalUrl);

    new bootstrap.Modal(document.getElementById("editCoilModal")).show();
  });

  $(document).on("click", ".deleteCoilBtn", function () {
    const url = $(this).data("url");

    Swal.fire({
      title: "Are you sure?",
      text: "This coil will be deleted!",
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#d33",
      confirmButtonText: "Yes, delete it!",
    }).then((result) => {
      if (result.isConfirmed) {
        window.location.href = url;
      }
    });
  });
})();
