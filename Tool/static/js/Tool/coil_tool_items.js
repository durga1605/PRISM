function _getJSON(id) {
  const el = document.getElementById(id);
  if (!el) return [];
  try {
    return JSON.parse(el.textContent);
  } catch (e) {
    return [];
  }
}

const _meta = document.getElementById("coil-item-meta").dataset;
const UPDATE_COIL_ITEM_URL_TEMPLATE = _meta.urlUpdateCoilItemTemplate;
const COIL_ITEM_MESSAGES = _getJSON("coil-item-messages");

$(document).ready(function () {
  $("#coilItemTable").DataTable();

  COIL_ITEM_MESSAGES.forEach(function (m) {
    Swal.fire({
      icon: "success",
      title: m,
      timer: 2000,
      showConfirmButton: false,
    });
  });
});

$(document).on("click", ".editBtn", function () {
  let id = $(this).data("id");

  $("#editName").val($(this).data("name"));
  $("#editDescription").val($(this).data("description"));
  $("#editBarcode").val($(this).data("barcode"));
  $("#editLifetime").val($(this).data("lifetime"));

  let finalUrl = UPDATE_COIL_ITEM_URL_TEMPLATE.replace("0", id);

  $("#editForm").attr("action", finalUrl);

  new bootstrap.Modal(document.getElementById("editItemModal")).show();
});

$(document).on("click", ".deleteBtn", function () {
  let url = $(this).data("url");

  Swal.fire({
    title: "Are you sure?",
    text: "This coil item will be deleted!",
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
