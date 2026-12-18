(function () {
  const meta = document.getElementById("tool-parent-table-meta")?.dataset;
  const urlUpdateTpl = meta?.urlUpdateParentToolTpl || "";

  $(document).ready(function () {
    $("#parenttooltable").DataTable({
      paging: true,
      searching: true,
      ordering: true,
      info: true,
      responsive: true,
    });
  });

  $(document).on("click", ".editParentBtn", function (e) {
    e.preventDefault();

    const id = $(this).data("id");
    const children = $(this).data("children");

    $("#editParentName").val($(this).data("name"));
    $("#editParentCode").val($(this).data("code"));

    $("#editChildSelect option").prop("selected", false);

    if (children) {
      const selectedIds = children.toString().split(",");
      selectedIds.forEach(function (childId) {
        $("#editChildSelect option[value='" + childId + "']").prop("selected", true);
      });
    }

    const finalUrl = urlUpdateTpl.replace("0", id);
    $("#editParentForm").attr("action", finalUrl);

    $("#editParentModal").modal("show");
  });

  $(document).on("click", ".deleteParentBtn", function (e) {
    e.preventDefault();

    const url = $(this).data("url");

    Swal.fire({
      title: "Are you sure?",
      text: "This parent tool will be deleted!",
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
