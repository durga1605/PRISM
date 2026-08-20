(() => {
  const meta = document.getElementById("fps-meta")?.dataset || {};
  const LIST_URL = meta.urlList || "";
  const SAVE_URL = meta.urlSave || "";
  const DELETE_URL = meta.urlDelete || "";
  const PLANT_CODE = meta.plantCode || "";

  const form = document.getElementById("partForm");
  const partId = document.getElementById("partId");
  const partNo = document.getElementById("partNo");
  const partName = document.getElementById("partName");
  const partRemarks = document.getElementById("partRemarks");
  const tableBody = document.getElementById("partTableBody");
  const searchInput = document.getElementById("searchInput");
  const resultSummary = document.getElementById("resultSummary");
  const saveBtn = document.getElementById("saveBtn");

  function getCsrfToken() {
    return document.getElementById("csrfToken")?.value || "";
  }

  function setSummary(text) {
    if (resultSummary) {
      resultSummary.textContent = text;
    }
  }

  function clearForm() {
    partId.value = "";
    partNo.value = "";
    partName.value = "";
    partRemarks.value = "";
    if (saveBtn) {
      saveBtn.innerHTML = '<i class="fa fa-save"></i> Save';
    }
  }

  function fillForm(row) {
    partId.value = row.id || "";
    partNo.value = row.part_no || "";
    partName.value = row.part_name || "";
    partRemarks.value = row.remarks || "";
    if (saveBtn) {
      saveBtn.innerHTML = '<i class="fa fa-save"></i> Update';
    }
    partNo.focus();
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function parseJsonResponse(response) {
    const text = await response.text();
    if (!text) {
      return {};
    }

    const contentType = (
      response.headers.get("content-type") || ""
    ).toLowerCase();
    const looksLikeHtml = text.trimStart().startsWith("<");

    if (looksLikeHtml || !contentType.includes("application/json")) {
      if (response.status === 401 || response.redirected) {
        throw new Error("Session expired. Please sign in again.");
      }
      if (response.status === 403) {
        throw new Error("Request blocked. Refresh the page and try again.");
      }
      if (response.status === 404) {
        throw new Error(
          "API endpoint not found. Restart the server if this page was just added.",
        );
      }
      throw new Error(
        `Server returned HTML instead of JSON (${response.status}).`,
      );
    }

    try {
      return JSON.parse(text);
    } catch (_error) {
      throw new Error("Invalid JSON response from server.");
    }
  }

  function fetchHeaders(includeJson = false) {
    const headers = {
      "X-Requested-With": "XMLHttpRequest",
    };
    if (includeJson) {
      headers["Content-Type"] = "application/json";
      headers["X-CSRFToken"] = getCsrfToken();
    }
    return headers;
  }

  function renderRows(rows) {
    if (!rows || !rows.length) {
      tableBody.innerHTML =
        '<tr><td colspan="7" class="text-center text-muted py-4">No parts found.</td></tr>';
      setSummary("0 parts");
      return;
    }

    tableBody.innerHTML = rows
      .map(
        (row, idx) => `
        <tr data-id="${escapeHtml(row.id)}">
          <td>${idx + 1}</td>
          <td>${escapeHtml(row.part_no)}</td>
          <td>${escapeHtml(row.part_name || "-")}</td>
          <td>${escapeHtml(row.created_at || "-")}</td>
          <td>${escapeHtml(row.updated_at || "-")}</td>
          <td>
            <button type="button" class="btn btn-sm btn-outline-primary fps-edit" data-id="${escapeHtml(row.id)}">Edit</button>
            <button type="button" class="btn btn-sm btn-outline-danger fps-delete" data-id="${escapeHtml(row.id)}" data-part="${escapeHtml(row.part_no)}">Delete</button>
          </td>
        </tr>
      `,
      )
      .join("");

    setSummary(`${rows.length} part${rows.length === 1 ? "" : "s"}`);
  }

  async function loadParts() {
    if (!LIST_URL) {
      return;
    }

    const params = new URLSearchParams();
    if (PLANT_CODE) {
      params.set("plant_code", PLANT_CODE);
    }
    const search = (searchInput?.value || "").trim();
    if (search) {
      params.set("search", search);
    }

    tableBody.innerHTML =
      '<tr><td colspan="7" class="text-center text-muted py-4">Loading parts...</td></tr>';

    try {
      const response = await fetch(`${LIST_URL}?${params.toString()}`, {
        credentials: "same-origin",
        headers: fetchHeaders(),
      });
      const data = await parseJsonResponse(response);
      if (!response.ok || data.error) {
        throw new Error(data.error || `Request failed (${response.status})`);
      }
      renderRows(data.rows || []);
    } catch (error) {
      tableBody.innerHTML = `<tr><td colspan="7" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
      setSummary("Error");
    }
  }

  async function savePart(event) {
    event.preventDefault();
    if (!SAVE_URL) {
      return;
    }

    const payload = {
      plant_code: PLANT_CODE,
      id: partId.value.trim(),
      part_no: partNo.value.trim(),
      part_name: partName.value.trim(),
      remarks: partRemarks.value.trim(),
    };

    if (!payload.part_no) {
      alert("Part No is required.");
      partNo.focus();
      return;
    }

    try {
      const response = await fetch(SAVE_URL, {
        method: "POST",
        headers: fetchHeaders(true),
        body: JSON.stringify(payload),
        credentials: "same-origin",
      });
      const data = await parseJsonResponse(response);
      if (!response.ok || data.error) {
        throw new Error(data.error || `Save failed (${response.status})`);
      }
      clearForm();
      await loadParts();
      setSummary(data.message || "Saved");
    } catch (error) {
      alert(error.message || "Save failed.");
    }
  }

  async function deletePart(id, partLabel) {
    if (!DELETE_URL || !id) {
      return;
    }
    if (!window.confirm(`Delete part "${partLabel}"?`)) {
      return;
    }

    try {
      const response = await fetch(DELETE_URL, {
        method: "POST",
        headers: fetchHeaders(true),
        body: JSON.stringify({ id, plant_code: PLANT_CODE }),
        credentials: "same-origin",
      });
      const data = await parseJsonResponse(response);
      if (!response.ok || data.error) {
        throw new Error(data.error || `Delete failed (${response.status})`);
      }
      if (partId.value === id) {
        clearForm();
      }
      await loadParts();
      setSummary(data.message || "Deleted");
    } catch (error) {
      alert(error.message || "Delete failed.");
    }
  }

  tableBody?.addEventListener("click", (event) => {
    const editBtn = event.target.closest(".fps-edit");
    if (editBtn) {
      const row = editBtn.closest("tr");
      if (!row) {
        return;
      }
      fillForm({
        id: editBtn.dataset.id,
        part_no: row.children[1]?.textContent || "",
        part_name:
          row.children[2]?.textContent === "-"
            ? ""
            : row.children[2]?.textContent || "",
        remarks:
          row.children[3]?.textContent === "-"
            ? ""
            : row.children[3]?.textContent || "",
      });
      return;
    }

    const deleteBtn = event.target.closest(".fps-delete");
    if (deleteBtn) {
      deletePart(deleteBtn.dataset.id, deleteBtn.dataset.part || "");
    }
  });

  form?.addEventListener("submit", savePart);
  document.getElementById("clearBtn")?.addEventListener("click", clearForm);
  document.getElementById("searchBtn")?.addEventListener("click", loadParts);
  document.getElementById("refreshBtn")?.addEventListener("click", () => {
    if (searchInput) {
      searchInput.value = "";
    }
    loadParts();
  });
  searchInput?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      loadParts();
    }
  });

  loadParts();
})();
