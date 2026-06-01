(function () {
  const meta = document.getElementById("final-qty-meta")?.dataset;
  const partDetailsBase = meta?.urlPartDetails || "";

  document.addEventListener("DOMContentLoaded", () => {
    const el = document.getElementById("partno");
    if (el && typeof SlimSelect !== "undefined") {
      new SlimSelect({ select: "#partno" });
    }
  });

  document.getElementById("partno")?.addEventListener("change", function () {
    const partId = this.value;
    if (!partId || !partDetailsBase) return;

    const url = `${partDetailsBase}?part_id=${encodeURIComponent(partId)}`;
    fetch(url)
      .then((response) => response.json())
      .then((data) => {
        if (data.error) {
          alert(data.error);
        } else {
          const display = document.getElementById("total_qty_display");
          const hidden = document.getElementById("total_qty");
          const planned = document.getElementById("planned_qty");
          if (display) display.value = data.total_qty || 0;
          if (hidden) hidden.value = data.total_qty || 0;
          if (planned) planned.value = data.planned_qty || 0;
        }
      })
      .catch((error) => console.error("Error fetching part details:", error));
  });
})();
