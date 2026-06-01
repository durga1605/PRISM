document.addEventListener("DOMContentLoaded", () => {
  const el = document.getElementById("partno");
  if (el && typeof SlimSelect !== "undefined") {
    new SlimSelect({ select: "#partno" });
  }
});
