document.querySelectorAll('[data-setting="color-mode"]').forEach((btn) => {
  btn.addEventListener("click", function () {
    const isDark = this.dataset.value === "dark";
    document.dispatchEvent(
      new CustomEvent("themeChanged", { detail: { isDark } }),
    );
  });
});

document.querySelectorAll(".chart-theme-btn").forEach((btn) => {
  btn.addEventListener("click", function () {
    const isDark = this.dataset.theme === "dark";
    document.dispatchEvent(
      new CustomEvent("themeChanged", { detail: { isDark } }),
    );
  });
});
