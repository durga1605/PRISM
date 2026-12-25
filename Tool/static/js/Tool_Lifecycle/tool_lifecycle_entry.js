/* Tool Life Cycle Management entry calculations and save/update logic */
(function () {
  const meta = document.getElementById("entry-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const saveUrl = meta.saveUrl || "";
  const recordId = meta.recordId || "";
  const updateUrlTemplate = meta.updateUrl || "";
  const readOnly = meta.readonly === "true";

  const $ = (id) => document.getElementById(id);

  const fields = {
    blankQty: $("monthly_blank_qty"),
    cavities: $("no_of_cavities"),
    avgLife: $("avg_element_life"),
    finishedStock: $("finished_stock"),
  };

  const outputs = {
    strokes: $("monthly_blank_strokes"),
    spare: $("spare_required_this_month"),
    extra: $("additional_20_spare"),
    net: $("net_spare_required"),
    balance: $("balance_to_manufacture"),
  };

  const toInt = (value) => {
    const n = Number(value);
    return Number.isFinite(n) ? n : 0;
  };

  const roundHalfUp = (value) => Math.floor(value + 0.5);

  function calculate() {
    const blankQty = Math.max(0, Math.floor(toInt(fields.blankQty.value)));
    const cavities = Math.max(0, Math.floor(toInt(fields.cavities.value)));
    const avgLife = Math.max(0, Math.floor(toInt(fields.avgLife.value)));
    const finishedStock = Math.max(0, Math.floor(toInt(fields.finishedStock.value)));

    // S.No 7: Monthly Blanking Schedule Strokes Qty = Qty / Cavities
    const strokes = blankQty > 0 && cavities > 0 ? Math.ceil(blankQty / cavities) : 0;

    // S.No 11: Spare Required = Strokes / Average Element Life
    const spare = strokes > 0 && avgLife > 0 ? Math.ceil(strokes / avgLife) : 0;

    // S.No 12: Additional 20% Spare
    const extra = spare > 0 ? roundHalfUp(spare * 0.2) : 0;

    // S.No 13: Net Spare Required
    const net = Math.max(0, spare + extra);

    // S.No 15: Balance to be Manufactured = Net Spare - Finished Stock
    const balance = Math.max(0, net - finishedStock);

    outputs.strokes.value = strokes;
    outputs.spare.value = spare;
    outputs.extra.value = extra;
    outputs.net.value = net;
    outputs.balance.value = balance;
  }

  ["blankQty", "cavities", "avgLife", "finishedStock"].forEach((key) => {
    const el = fields[key];
    if (!el) return;
    el.addEventListener("input", calculate);
    el.addEventListener("change", calculate);
  });

  calculate();

  function formPayload() {
    return {
      team_leader: $("team_leader").value,
      mfg_responsible: $("mfg_responsible").value,
      monthly_blank_qty: fields.blankQty.value,
      week: $("week").value,
      week_qty: $("week_qty") ? $("week_qty").value : "",
      no_of_cavities: fields.cavities.value,
      avg_element_life: fields.avgLife.value,
      running_spare_available_life: $("running_spare_available_life")
        ? $("running_spare_available_life").value
        : "",
      finished_stock: fields.finishedStock.value,
      cutting_element: $("cutting_element").value,
      team_leader_confirmation_qty: $("team_leader_confirmation_qty")
        ? $("team_leader_confirmation_qty").value
        : "",
      request_date: $("request_date") ? $("request_date").value : "",
      requested_by: $("requested_by") ? $("requested_by").value : meta.user || "",
      starting_stage: $("starting_stage").value,
      starting_date: $("starting_date") ? $("starting_date").value : "",
      target_completion_date: $("target_completion_date")
        ? $("target_completion_date").value
        : "",
      completion_date: $("completion_date") ? $("completion_date").value : "",
      remarks: $("remarks") ? $("remarks").value : "",
    };
  }

  function validate(payload) {
    const required = [
      ["team_leader", "Team Leader"],
      ["mfg_responsible", "MFG Responsible"],
      ["monthly_blank_qty", "Monthly Blanking Schedule Qty"],
      ["week", "Week"],
      ["no_of_cavities", "No. of Cavities"],
      ["cutting_element", "Main Cutting Element Name"],
      ["avg_element_life", "Average Element Life (Stroke Qty)"],
      ["starting_stage", "Starting Stage"],
    ];

    const missing = required
      .filter(([key]) => payload[key] === "" || payload[key] === null)
      .map(([, label]) => label);

    if (missing.length) {
      Swal.fire("Mandatory Fields Missing", missing.join("\n"), "warning");
      return false;
    }

    if (toInt(payload.no_of_cavities) <= 0) {
      Swal.fire("Invalid Input", "No. of Cavities must be greater than zero.", "warning");
      return false;
    }

    return true;
  }

  function post(url, payload) {
    return fetch(url, {
      method: "POST",
      headers: {
        "X-CSRFToken": csrftoken,
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: new URLSearchParams(payload).toString(),
    }).then((res) => res.json());
  }

  function save(mode) {
    if (readOnly) {
      Swal.fire("Read Only", "This entry is view-only.", "info");
      return;
    }
    const payload = formPayload();
    if (!validate(payload)) return;

    const url = mode === "update" ? updateUrlTemplate.replace("__ID__", recordId) : saveUrl;

    if (mode === "update") payload.record_id = recordId;

    post(url, payload)
      .then((resp) => {
        if (resp.status !== "success") {
          Swal.fire("Failed", resp.msg || "Could not save entry", "error");
          return;
        }
        Swal.fire(
          "Success",
          mode === "update" ? "Entry updated successfully." : "Entry saved successfully.",
          "success"
        ).then(() => {
          window.location.href = "{% url 'tool_lifecycle_entry_list' %}";
        });
      })
      .catch(() => Swal.fire("Error", "Request failed", "error"));
  }

$("saveEntryBtn").addEventListener("click", () => save("create"));
  $("updateEntryBtn").addEventListener("click", () => save("update"));
  $("clearEntryBtn").addEventListener("click", () => {
    if (readOnly) {
      Swal.fire("Read Only", "This entry is view-only.", "info");
      return;
    }
    Swal.fire({
      title: "Clear Form",
      text: "Reset all entered values and calculations?",
      icon: "warning",
      showCancelButton: true,
      confirmButtonText: "Clear",
    }).then((result) => {
      if (!result.isConfirmed) return;
      document.getElementById("entryForm").reset();
      $("requested_by").value = meta.user || "";
calculate();

  // Auto-fill Requested By with the logged-in user when empty.
  const requestedByEl = $("requested_by");
  if (requestedByEl && !requestedByEl.value && meta.user) {
    requestedByEl.value = meta.user;
  }
    });
  });

  $("cancelEntryBtn").addEventListener("click", () => {
    window.location.href = "{% url 'tool_lifecycle_entry_list' %}";
  });
})();