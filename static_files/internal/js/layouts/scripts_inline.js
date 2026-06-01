document.addEventListener("DOMContentLoaded", function () {
  const el = document.getElementById("django-flash-messages");
  if (!el) return;
  let msgs = [];
  try {
    msgs = JSON.parse(el.textContent);
  } catch (e) {
    return;
  }
  if (!Array.isArray(msgs)) return;
  msgs.forEach(function (m) {
    const level = (m.level || "").toLowerCase();
    let icon = "info";
    if (level === "error" || level === "danger") icon = "error";
    else if (level === "warning") icon = "warning";
    else if (level === "success") icon = "success";
    Swal.fire({
      title: m.body || "",
      icon: icon,
      timer: 2000,
    });
  });
});

window.addEventListener("pageshow", function (event) {
  if (event.persisted) {
    location.reload(true);
  }
});

window.onpopstate = function () {
  location.reload();
};
