const _meta = document.getElementById("traceability-meta").dataset;
const URL_DATA = _meta.urlData;

function escAttr(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function show(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("d-none");
}

function hide(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("d-none");
}

function setLoading(active) {
  if (active) {
    show("loadingIndicator");
    hide("traceabilityResult");
    hide("noDataMsg");
    hide("errorMsg");
  } else {
    hide("loadingIndicator");
  }
}

function renderSummary(data) {
  document.getElementById("summaryChargeNo").textContent = escAttr(
    data.charge_no,
  );
  document.getElementById("summaryWorkOrder").textContent = escAttr(
    data.work_order,
  );
  document.getElementById("summaryTotalQty").textContent = escAttr(
    data.total_qty,
  );

  const statusEl = document.getElementById("summaryOverallStatus");
  statusEl.textContent = escAttr(data.overall_status);
  statusEl.className =
    "text-muted fw-bold " +
    (data.overall_status === "Completed" ? "text-success" : "text-danger");

  document.getElementById("summaryProgress").textContent =
    escAttr(data.completed_processes) + " / " + escAttr(data.total_processes);

  const missingWarning = document.getElementById("missingProcessWarning");
  const missingText = document.getElementById("missingProcessText");
  if (data.missing_processes && data.missing_processes.length > 0) {
    missingText.textContent = data.missing_processes.join(", ");
    show("missingProcessWarning");
  } else {
    hide("missingProcessWarning");
  }

  show("traceabilityResult");
}

function renderTable(data) {
  const tbody = document.querySelector("#traceabilityTable tbody");
  tbody.innerHTML = "";

  data.processes.forEach(function (proc) {
    const tr = document.createElement("tr");
    const batchNos = Array.isArray(proc.batch_no)
      ? proc.batch_no.join(", ")
      : escAttr(proc.batch_no);
    tr.innerHTML = `
      <td>${escAttr(proc.sequence)}</td>
      <td>${escAttr(proc.process_name)}</td>
      <td>${escAttr(proc.start_time)}</td>
      <td>${escAttr(proc.end_time)}</td>
      <td>${escAttr(batchNos)}</td>
      <td>${escAttr(proc.scanned_machine)}</td>
      <td>${escAttr(proc.operator_id)}</td>
      <td><span class="badge ${proc.status === "Completed" ? "bg-success" : "bg-danger"}">${escAttr(proc.status)}</span></td>
    `;
    tbody.appendChild(tr);
  });
}

$(document).ready(function () {
  const form = document.getElementById("traceabilitySearchForm");
  const searchBtn = document.getElementById("searchBtn");

  if (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      const chargeNo = (
        document.getElementById("charge_no").value || ""
      ).trim();
      if (!chargeNo) {
        alert("Please enter a Charge No.");
        return;
      }

      const formData = new FormData();
      formData.append("charge_no", chargeNo);
      formData.append(
        "csrfmiddlewaretoken",
        document.querySelector("[name=csrfmiddlewaretoken]").value,
      );

      setLoading(true);

      fetch(URL_DATA, {
        method: "POST",
        body: formData,
        headers: {
          "X-Requested-With": "XMLHttpRequest",
        },
        credentials: "same-origin",
      })
        .then(function (res) {
          setLoading(false);
          if (!res.ok) {
            if (res.status === 404) {
              hide("traceabilityResult");
              hide("errorMsg");
              show("noDataMsg");
              return;
            }
            throw new Error("HTTP " + res.status);
          }
          return res.json();
        })
        .then(function (data) {
          if (!data || !data.success) {
            hide("traceabilityResult");
            show("errorMsg");
            return;
          }
          hide("noDataMsg");
          hide("errorMsg");
          renderSummary(data);
          renderTable(data);
        })
        .catch(function () {
          setLoading(false);
          hide("traceabilityResult");
          show("errorMsg");
        });
    });
  }
});
