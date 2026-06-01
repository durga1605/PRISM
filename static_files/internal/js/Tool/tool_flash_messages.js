(function () {
  const el = document.getElementById("tool-flash-messages");
  if (!el || typeof Swal === "undefined") return;
  try {
    const msgs = JSON.parse(el.textContent);
    if (!Array.isArray(msgs)) return;
    msgs.forEach((m) => {
      Swal.fire({
        icon: "success",
        title: m,
        showConfirmButton: false,
        timer: 2000,
      });
    });
  } catch {
    /* ignore */
  }
})();
