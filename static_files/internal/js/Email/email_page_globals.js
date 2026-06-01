(function () {
  const el = document.getElementById("email-page-meta");
  if (!el) return;
  window.SESSION_PLANT = el.dataset.sessionPlant || "";
  window.SESSION_PLANT_NAME = el.dataset.sessionPlantName || "";
  window.EMAIL_IS_ADMIN = el.dataset.emailIsAdmin === "true";
})();
