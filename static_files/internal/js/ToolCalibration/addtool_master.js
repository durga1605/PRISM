document.addEventListener("DOMContentLoaded", () => {
  const params = new URLSearchParams(window.location.search);
  if (params.get("saved") === "1" && typeof Swal !== "undefined") {
    Swal.fire({
      icon: "success",
      title: "Saved Successfully",
      text: "Tool / Fixture Master saved",
      confirmButtonColor: "#28a745",
    });
    window.history.replaceState({}, document.title, window.location.pathname);
  }

  if (typeof SlimSelect !== "undefined") {
    document.querySelectorAll("select").forEach((select) => {
      new SlimSelect({
        select,
        settings: { allowDeselect: true },
      });
    });
  }

  const issuedTo = document.getElementById("issuedTo");
  const vendorDiv = document.getElementById("vendorDiv");
  if (issuedTo && vendorDiv) {
    issuedTo.addEventListener("change", function () {
      vendorDiv.classList.toggle("d-none", this.value !== "Vendor");
    });
  }

  const lastCalib = document.querySelector('input[name="last_calibration_date"]');
  if (lastCalib) {
    const todayDate = new Date().toISOString().split("T")[0];
    lastCalib.setAttribute("max", todayDate);
  }

  ["calibrationMonths", "calibrationQty"].forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("input", function () {
      this.value = this.value.replace(/[^0-9]/g, "");

      if (this.value.length > 0) {
        this.value = String(parseInt(this.value, 10));
      }

      if (this.value === "0") {
        this.value = "";
      }
    });
  });

  const form = document.querySelector("form");
  if (!form) return;

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    const missing = [];

    function check(name, label) {
      const el = document.querySelector(`[name="${name}"]`);
      if (!el || !el.value) missing.push(label);
    }

    check("type", "Type");
    check("tool_number", "Fix / Tool Number");
    check("part_no", "Part No");
    check("process", "Process");
    check("purchase_date", "Purchase Date");
    check("last_calibration_date", "Last Calibration Date");
    check("calibration_months", "Calibration Months");
    check("calibration_qty", "Calibration Qty");
    check("issued_to", "Issued To");

    if (issuedTo && issuedTo.value === "Vendor") check("vendor_name", "Vendor");
    if (!document.querySelector('[name="photo"]').files.length) missing.push("Tool / Fixture Photo");

    if (!document.querySelector('[name="checklist_file"]').files.length)
      missing.push("Checklist File");

    if (missing.length) {
      Swal.fire({
        icon: "error",
        title: "Missing Required Fields",
        html: `<ul style="text-align:left">${missing.map((m) => `<li>${m}</li>`).join("")}</ul>`,
      });
      return;
    }

    this.submit();
  });

  document.querySelectorAll('input[type="text"], textarea').forEach((el) => {
    el.addEventListener("input", function () {
      this.value = this.value.toUpperCase();
    });
  });
});
