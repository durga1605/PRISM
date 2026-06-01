/* SlimSelect + manual validation (native required breaks submit when select is replaced). */

document.addEventListener("DOMContentLoaded", function () {
  new SlimSelect({
    select: "#plant",
  });

  new SlimSelect({
    select: "#cell_id",
  });

  const form = document.getElementById("project-create-form");
  if (!form) return;

  form.addEventListener("submit", function (e) {
    const plantEl = document.getElementById("plant");
    const cellEl = document.getElementById("cell_id");
    const nameEl = document.getElementById("project_name");

    const plant = plantEl && plantEl.value ? String(plantEl.value).trim() : "";
    const cell = cellEl && cellEl.value ? String(cellEl.value).trim() : "";
    const name = nameEl ? nameEl.value.trim() : "";

    if (!plant) {
      e.preventDefault();
      alert("Please select a plant.");
      return;
    }
    if (!name) {
      e.preventDefault();
      alert("Please enter a project name.");
      return;
    }
    if (!cell) {
      e.preventDefault();
      alert("Please select a cell.");
      return;
    }
  });
});
