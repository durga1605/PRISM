$(document).ready(function () {
  const table = $("#heatTreatmentTable").DataTable({
    paging: true,
    searching: true,
    ordering: true,
    info: true,
    responsive: true,
  });

  const csrfToken = document.querySelector(
    "#heat-treatment-csrf [name=csrfmiddlewaretoken]",
  ).value;
  const statusUrl = document.getElementById("heat-treatment-list-meta").dataset
    .urlStatus;

  $("#heatTreatmentTable").on(
    "click",
    ".heat-process-status",
    async function () {
      const button = this;
      const processName = button.dataset.processName;
      const processStatus = button.dataset.processStatus;
      button.disabled = true;

      try {
        const response = await fetch(statusUrl, {
          method: "POST",
          headers: { "X-CSRFToken": csrfToken },
          body: new URLSearchParams({
            process_name: processName,
            process_status: processStatus,
          }),
        });
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.error || "Failed to update process status.");
        }

        table.rows().every(function () {
          const row = this.node();
          if (row && row.dataset.processName === processName) {
            row.cells[4].textContent =
              processStatus.charAt(0).toUpperCase() + processStatus.slice(1);
          }
        });
        table.rows().invalidate("dom").draw(false);
      } catch (error) {
        window.alert(error.message);
      } finally {
        button.disabled = false;
      }
    },
  );
});
