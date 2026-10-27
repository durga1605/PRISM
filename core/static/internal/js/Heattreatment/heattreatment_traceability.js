const meta = document.getElementById("traceability-meta");
const URL_DATA = meta?.dataset.urlData;
const URL_HISTORY_CARD = meta?.dataset.urlHistoryCard;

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
  const downloadUrl = historyCardUrl(data.charge_no);
  const printUrl = historyCardUrl(data.charge_no, true);
  const downloadLink = document.getElementById("downloadHistoryCard");
  const printLink = document.getElementById("printHistoryCard");
  if (downloadUrl && printUrl) {
    downloadLink.href = downloadUrl;
    printLink.href = printUrl;
  } else {
    downloadLink.removeAttribute("href");
    printLink.removeAttribute("href");
  }
  document.getElementById("summaryChargeNo").textContent =
    data.charge_no ?? "";
  document.getElementById("summaryWorkOrder").textContent =
    data.work_order ?? "";
  document.getElementById("summaryTotalQty").textContent =
    data.total_qty ?? "";

  const statusEl = document.getElementById("summaryOverallStatus");
  statusEl.textContent = data.overall_status ?? "";
  statusEl.className =
    "text-muted fw-bold " +
    (data.overall_status === "Completed" ? "text-success" : "text-danger");

  document.getElementById("summaryProgress").textContent =
    String(data.completed_processes ?? 0) +
    " / " +
    String(data.total_processes ?? 0);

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
      : proc.batch_no;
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

function historyCardUrl(chargeNo, print = false) {
  const normalizedChargeNo = String(chargeNo ?? "").trim();
  if (
    !URL_HISTORY_CARD ||
    !normalizedChargeNo ||
    normalizedChargeNo.toLowerCase() === "undefined"
  ) {
    return null;
  }

  const url = new URL(URL_HISTORY_CARD, window.location.href);
  url.searchParams.set("charge_no", normalizedChargeNo);
  if (print) {
    url.searchParams.set("print", "1");
  }
  return url.toString();
}

function initializeTraceabilitySearch() {
  const form = document.getElementById("traceabilitySearchForm");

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
      if (!URL_DATA || URL_DATA.toLowerCase().includes("undefined")) {
        hide("traceabilityResult");
        show("errorMsg");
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
          if (res.status === 404) {
            return null;
          }
          if (!res.ok) {
            throw new Error("HTTP " + res.status);
          }
          return res.json();
        })
        .then(function (data) {
          setLoading(false);
          if (data === null) {
            hide("traceabilityResult");
            hide("errorMsg");
            show("noDataMsg");
            return;
          }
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
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initializeTraceabilitySearch);
} else {
  initializeTraceabilitySearch();
}
