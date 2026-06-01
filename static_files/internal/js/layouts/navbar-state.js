(function () {
  var key = "prism-sidebar-expanded";
  var expanded;
  try {
    expanded = localStorage.getItem(key) === "1";
  } catch (e) {
    return;
  }
  if (!expanded) return;
  var sidebar = document.querySelector(".sidebar");
  if (sidebar) {
    sidebar.classList.remove("sidebar-mini", "on-resize");
  }
})();
