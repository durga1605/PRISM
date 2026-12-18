(function () {
  const meta = document.getElementById("chil-tool-items-meta")?.dataset;
  const urlUpdateTpl = meta?.urlUpdateChildItemTpl || "";

  $(document).ready(function () {
    $("#childtoolitem").DataTable({
      paging: true,
      searching: true,
      ordering: true,
      info: true,
      responsive: true,
    });
  });

  $(document).on("click", ".editBtn", function (e) {
    e.preventDefault();

    const id = $(this).data("id");

    $("#editName").val($(this).data("name"));
    $("#editDescription").val($(this).data("description"));
    $("#editBarcode").val($(this).data("barcode"));
    $("#editLifetime").val($(this).data("lifetime"));

    const finalUrl = urlUpdateTpl.replace("0", id);
    $("#editForm").attr("action", finalUrl);

    const modal = new bootstrap.Modal(document.getElementById("editItemModal"));
    modal.show();
  });

  $(document).on("click", ".deleteBtn", function () {
    const url = $(this).data("url");

    Swal.fire({
      title: "Are you sure?",
      text: "This item will be deleted!",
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
