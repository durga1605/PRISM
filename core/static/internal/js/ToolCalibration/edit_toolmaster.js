document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("select").forEach((select) => {
    new SlimSelect({ select });
  });

  const issuedTo = document.getElementById("issuedTo");
  const vendorDiv = document.getElementById("vendorDiv");
  if (issuedTo && vendorDiv) {
    issuedTo.addEventListener("change", function () {
      vendorDiv.classList.toggle("d-none", this.value !== "VENDOR");
    });
  }

  document.addEventListener("input", function (e) {
    if (e.target.matches('input[type="text"], textarea')) {
      e.target.value = e.target.value.toUpperCase();
    }
  });
});
