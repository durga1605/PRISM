document.addEventListener("DOMContentLoaded", () => {
  const startInput = document.querySelector('input[name="service_start"]');
  const endInput = document.querySelector('input[name="service_end"]');
  const durationInput = document.getElementById("duration");

  function calculateDuration() {
    if (!startInput || !endInput || !durationInput) return;
    if (!startInput.value || !endInput.value) {
      durationInput.value = "";
      return;
    }

    const start = new Date(startInput.value);
    const end = new Date(endInput.value);

    if (end <= start) {
      durationInput.value = "Invalid time range";
      return;
    }

    const diffMs = end - start;

    const minutes = Math.floor(diffMs / (1000 * 60)) % 60;
    const hours = Math.floor(diffMs / (1000 * 60 * 60)) % 24;
    const days = Math.floor(diffMs / (1000 * 60 * 60 * 24));

    let result = "";
    if (days > 0) result += `${days} day${days > 1 ? "s" : ""} `;
    if (hours > 0) result += `${hours} hr${hours > 1 ? "s" : ""} `;
    if (minutes > 0) result += `${minutes} min`;

    durationInput.value = result.trim();
  }

  if (startInput) startInput.addEventListener("change", calculateDuration);
  if (endInput) endInput.addEventListener("change", calculateDuration);

  document.querySelectorAll("select").forEach((select) => {
    new SlimSelect({
      select,
      settings: {
        placeholderText: "Select",
        allowDeselect: true,
      },
    });
  });

  const params = new URLSearchParams(window.location.search);

  if (params.get("saved") === "1" && typeof Swal !== "undefined") {
    Swal.fire({
      icon: "success",
      title: "Calibration Saved",
      text: "Tool calibration details saved successfully",
      confirmButtonColor: "#198754",
    });

    window.history.replaceState({}, document.title, window.location.pathname);
  }

  const calibrationDate = document.getElementById("calibrationDate");
  if (!calibrationDate) return;

  const today = new Date();
  const yyyy = today.getFullYear();
  const mm = String(today.getMonth() + 1).padStart(2, "0");
  const dd = String(today.getDate()).padStart(2, "0");
  const todayStr = `${yyyy}-${mm}-${dd}`;

  calibrationDate.max = todayStr;

  calibrationDate.addEventListener("change", function () {
    if (this.value > todayStr && typeof Swal !== "undefined") {
      Swal.fire({
        icon: "error",
        title: "Invalid Date",
        text: "Calibration date cannot be a future date.",
        confirmButtonColor: "#dc3545",
      });
      this.value = "";
    }
  });
});
