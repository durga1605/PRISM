(function () {
  const params = new URLSearchParams(window.location.search);

  if (params.get("saved") === "1") {
    Swal.fire({
      icon: "success",
      title: "Saved",
      text: "Production entry added successfully",
      confirmButtonColor: "#198754",
    });

    window.history.replaceState({}, document.title, window.location.pathname);
  }

  const productionQty = document.getElementById("productionQty");
  if (productionQty) {
    productionQty.addEventListener("input", function () {
      this.value = this.value.replace(/[^0-9]/g, "");

      if (this.value.length > 0) {
        this.value = String(parseInt(this.value, 10));
      }

      if (this.value === "0") {
        this.value = "";
      }
    });
  }

  const productionDate = document.getElementById("productionDate");
  if (!productionDate) return;

  const today = new Date();
  const yyyy = today.getFullYear();
  const mm = String(today.getMonth() + 1).padStart(2, "0");
  const dd = String(today.getDate()).padStart(2, "0");
  const todayStr = `${yyyy}-${mm}-${dd}`;

  const pastDate = new Date(today);
  pastDate.setDate(today.getDate() - 3);
  const pyyyy = pastDate.getFullYear();
  const pmm = String(pastDate.getMonth() + 1).padStart(2, "0");
  const pdd = String(pastDate.getDate()).padStart(2, "0");
  const pastDateStr = `${pyyyy}-${pmm}-${pdd}`;

  productionDate.max = todayStr;
  productionDate.min = pastDateStr;

  productionDate.addEventListener("change", function () {
    if (this.value < pastDateStr || this.value > todayStr) {
      Swal.fire({
        icon: "error",
        title: "Invalid Date",
        text: "Production date must be within the last 3 days and not a future date.",
        confirmButtonColor: "#dc3545",
      });
      this.value = "";
    }
  });
})();
