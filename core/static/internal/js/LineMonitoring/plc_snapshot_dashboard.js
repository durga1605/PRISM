document.addEventListener("DOMContentLoaded", function () {
  const form = document.querySelector(".plc-toolbar");
  if (!form) return;

  form
    .querySelectorAll("select, input[type='date']")
    .forEach(function (filter) {
      filter.addEventListener("change", function () {
        form.requestSubmit();
      });
    });
});
