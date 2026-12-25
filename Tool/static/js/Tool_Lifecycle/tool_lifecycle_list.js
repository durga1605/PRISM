/* Tool Life Cycle Entry listing with filters and actions */
(function () {
  const meta = document.getElementById("entry-list-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const urlData = meta.urlData || "";
  const urlDelete = meta.urlDelete || "";
  const urlEdit = meta.urlEdit || "";

  const $ = (id) => document.getElementById(id);

  const table = new Tabulator("#entryTable", {
    layout: "fitColumns",
    pagination: "local",
    paginationSize: 10,
    placeholder: "No Entries Found",
    columns: [
      { title: "S.NO", field: "sno", width: 70 },
      { title: "Team Leader", field: "team_leader_name", width: 180 },
      { title: "MFG Responsible", field: "mfg_responsible_name", width: 180 },
      { title: "Monthly Schedule Qty", field: "monthly_blank_qty", width: 140, hozAlign: "right" },
      { title: "Week", field: "week_name", width: 100 },
      { title: "Main Cutting Element", field: "cutting_element_name", width: 200 },
      { title: "Net Spare Required", field: "net_spare_required", width: 150, hozAlign: "right" },
      { title: "Balance to be Manufactured", field: "balance_to_manufacture", width: 180, hozAlign: "right" },
      { title: "Target Completion Date", field: "target_completion_date", width: 150 },
      { title: "Completion Date", field: "completion_date", width: 140 },
      {
        title: "Status",
        field: "status",
        width: 110,
        hozAlign: "center",
        formatter: (cell) => {
          const value = cell.getValue() || "Draft";
          const color =
            value === "Approved" ? "bg-success" :
            value === "Completed" ? "bg-info" :
            value === "Rejected" ? "bg-danger" : "bg-secondary";
          return `<span class="badge ${color}">${value}</span>`;
        },
      },
      {
        title: "Actions",
        hozAlign: "center",
        headerSort: false,
        width: 260,
        formatter: () => `
            <button class="btn btn-sm btn-outline-primary view">View</button>
            <button class="btn btn-sm btn-outline-warning edit ms-1">Edit</button>
            <button class="btn btn-sm btn-outline-danger delete ms-1">Delete</button>
        `,
        cellClick: (e, cell) => {
          const row = cell.getRow();
          const data = row.getData();
          if (e.target.classList.contains("view")) {
            window.location.href = urlEdit + "?id=" + encodeURIComponent(data.id) + "&view=1";
          }
          if (e.target.classList.contains("edit")) {
            window.location.href = urlEdit + "?id=" + encodeURIComponent(data.id);
          }
          if (e.target.classList.contains("delete")) deleteRow(row, data);
        },
      },
    ],
  });

  function loadData() {
    const params = {
      month: $("filterMonth").value,
      year: $("filterYear").value,
      team_leader: $("filterLeader").value,
      element_name: $("filterElement").value,
    };
    const query = new URLSearchParams({ ajax: "1", ...params }).toString();

    $.ajax({
      url: urlData + "?" + query,
      success: (resp) => table.setData(resp.rows || []),
      error: () => Swal.fire("Error", "Failed to load entries", "error"),
    });
  }

  $("applyFilterBtn").addEventListener("click", loadData);
  $("clearFilterBtn").addEventListener("click", () => {
    $("filterMonth").value = "";
    $("filterYear").value = "";
    $("filterLeader").value = "";
    $("filterElement").value = "";
    loadData();
  });

  function deleteRow(row, data) {
    Swal.fire({
      title: "Delete Entry?",
      text: "This action cannot be undone.",
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#dc3545",
      confirmButtonText: "Delete",
    }).then((result) => {
      if (!result.isConfirmed) return;

      fetch(urlDelete.replace("__ID__", encodeURIComponent(data.id)), {
        method: "POST",
        headers: { "X-CSRFToken": csrftoken },
      })
        .then((res) => res.json())
        .then((resp) => {
          if (resp.status !== "deleted") {
            Swal.fire("Failed", resp.msg || "Could not delete entry", "error");
            return;
          }
          row.delete();
          Swal.fire("Deleted", "Entry deleted successfully", "success");
        })
        .catch(() => Swal.fire("Error", "Request failed", "error"));
    });
  }

  loadData();
})();