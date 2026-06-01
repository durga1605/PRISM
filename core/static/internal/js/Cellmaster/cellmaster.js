document.addEventListener("DOMContentLoaded", () => {
  const meta = document.getElementById("cell-master-meta")?.dataset;
  const baseUrl = meta?.urlGetCellName || "";
  const cellIdInput = document.querySelector('input[name="cell_id"]');
  const cellNameInput = document.querySelector("#cell_name");

  if (!cellIdInput || !cellNameInput || !baseUrl) return;

  cellIdInput.addEventListener("input", () => {
    const cellId = cellIdInput.value.trim();

    if (!cellId) {
      cellNameInput.value = "";
      return;
    }

    const url = `${baseUrl}?cell_id=${encodeURIComponent(cellId)}`;
    fetch(url)
      .then((res) => res.json())
      .then((data) => {
        cellNameInput.value = data.cell_name || "";
      })
      .catch(() => {
        cellNameInput.value = "";
      });
  });
});
