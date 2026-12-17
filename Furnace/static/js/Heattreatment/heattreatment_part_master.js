(() => {
  const meta = document.getElementById("partMasterMeta")?.dataset || {};
  const form = document.getElementById("partForm");
  const tableBody = document.getElementById("partTableBody");
  const statusMessage = document.getElementById("statusMessage");
  const resultSummary = document.getElementById("resultSummary");
  const fields = {
    id: document.getElementById("partId"),
    part_no: document.getElementById("partNo"),
    part_name: document.getElementById("partName"),
    part_weight: document.getElementById("partWeight"),
    jigging_rod_size: document.getElementById("rodSize"),
  };

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function csrfToken() {
    return document.getElementById("csrfToken")?.value || "";
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers: {
        "X-Requested-With": "XMLHttpRequest",
        ...(options.body
          ? {
              "Content-Type": "application/json",
              "X-CSRFToken": csrfToken(),
            }
          : {}),
        ...options.headers,
      },
    });
    const data = await response.json();
    if (!response.ok || data.error) {
      throw new Error(data.error || `Request failed (${response.status})`);
    }
    return data;
  }

  function renderRows(rows) {
    if (!rows.length) {
      tableBody.innerHTML =
        '<tr><td colspan="6" class="text-center text-muted py-4">No parts found.</td></tr>';
      resultSummary.textContent = "0 parts";
      return;
    }
    tableBody.innerHTML = rows
      .map(
        (row, index) => `
          <tr>
            <td>${index + 1}</td>
            <td>${escapeHtml(row.part_no)}</td>
            <td>${escapeHtml(row.part_name || "-")}</td>
            <td>${escapeHtml(row.part_weight || "-")}</td>
            <td>${escapeHtml(row.jigging_rod_size || "-")}</td>
            <td>
              <button type="button" class="btn btn-sm btn-outline-primary" data-action="edit" data-id="${escapeHtml(row.id)}">Edit</button>
              <button type="button" class="btn btn-sm btn-outline-danger" data-action="delete" data-id="${escapeHtml(row.id)}" data-part="${escapeHtml(row.part_no)}">Delete</button>
            </td>
          </tr>`,
      )
      .join("");
    resultSummary.textContent = `${rows.length} part${rows.length === 1 ? "" : "s"}`;
  }

  async function loadParts() {
    const params = new URLSearchParams();
    if (meta.plantCode) params.set("plant_code", meta.plantCode);
    const search = document.getElementById("searchInput").value.trim();
    if (search) params.set("search", search);
    tableBody.innerHTML =
      '<tr><td colspan="6" class="text-center text-muted py-4">Loading parts...</td></tr>';
    try {
      const data = await requestJson(`${meta.listUrl}?${params}`);
      renderRows(data.rows || []);
    } catch (error) {
      tableBody.innerHTML = `<tr><td colspan="6" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
      resultSummary.textContent = "Error";
    }
  }

  function clearForm() {
    form.reset();
    fields.id.value = "";
    document.getElementById("saveBtn").textContent = "Save";
    statusMessage.textContent = "";
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(
      Object.entries(fields).map(([key, input]) => [key, input.value.trim()]),
    );
    payload.plant_code = meta.plantCode || "";
    try {
      const data = await requestJson(meta.saveUrl, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      clearForm();
      statusMessage.className = "small mt-2 text-success";
      statusMessage.textContent = data.message;
      await loadParts();
    } catch (error) {
      statusMessage.className = "small mt-2 text-danger";
      statusMessage.textContent = error.message;
    }
  });

  document.getElementById("clearBtn").addEventListener("click", clearForm);
  document.getElementById("searchBtn").addEventListener("click", loadParts);
  document.getElementById("refreshBtn").addEventListener("click", () => {
    document.getElementById("searchInput").value = "";
    loadParts();
  });
  document
    .getElementById("searchInput")
    .addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        loadParts();
      }
    });

  tableBody.addEventListener("click", async (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    if (button.dataset.action === "edit") {
      try {
        const params = new URLSearchParams();
        if (meta.plantCode) params.set("plant_code", meta.plantCode);
        const data = await requestJson(`${meta.listUrl}?${params}`);
        const row = (data.rows || []).find(
          (item) => item.id === button.dataset.id,
        );
        if (!row) throw new Error("Part not found. Refresh list and retry.");
        Object.entries(fields).forEach(([key, input]) => {
          input.value = row[key] || "";
        });
        document.getElementById("saveBtn").textContent = "Update";
        fields.part_no.focus();
        statusMessage.textContent = "";
      } catch (error) {
        statusMessage.className = "small mt-2 text-danger";
        statusMessage.textContent = error.message;
      }
      return;
    }
    if (
      button.dataset.action === "delete" &&
      window.confirm(`Delete part "${button.dataset.part}"?`)
    ) {
      try {
        const data = await requestJson(meta.deleteUrl, {
          method: "POST",
          body: JSON.stringify({
            id: button.dataset.id,
            plant_code: meta.plantCode || "",
          }),
        });
        statusMessage.className = "small mt-2 text-success";
        statusMessage.textContent = data.message;
        await loadParts();
      } catch (error) {
        statusMessage.className = "small mt-2 text-danger";
        statusMessage.textContent = error.message;
      }
    }
  });

  loadParts();
})();
