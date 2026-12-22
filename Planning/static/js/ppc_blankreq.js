(function () {
  function calculateValues() {
    const plannedQty = document.getElementById("planned_qty");
    const backlogMktg = document.getElementById("backlog_mktg");
    const mkgReq = document.getElementById("mkg_req");
    const safetyStock = document.getElementById("safety_stock");
    const openFg = document.getElementById("open_fg");
    const transferPlanning = document.getElementById("transfer_planning");
    const minWipReq = document.getElementById("min_wip_req");
    const totalBlanksReq = document.getElementById("total_blanks_req");
    const openWip = document.getElementById("open_wip");
    const blanksReq = document.getElementById("blanks_req");

    const planned = +plannedQty.value || 0;
    const backlog = +backlogMktg.value || 0;
    const safety = +safetyStock.value || 0;
    const openFG = +openFg.value || 0;
    const minWip = +minWipReq.value || 0;
    const openWipVal = +openWip.value || 0;

    mkgReq.value = planned + backlog;
    transferPlanning.value = +mkgReq.value - openFG + safety;
    totalBlanksReq.value = +transferPlanning.value + minWip;
    blanksReq.value = +totalBlanksReq.value - openWipVal;
  }

  ["backlog_mktg", "open_fg", "min_wip_req", "open_wip"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("input", calculateValues);
  });

  let totalBlanks = 0;
  let currentMonth = 0;
  const planningBody = document.getElementById("planningBody");
  const planningCard = document.getElementById("planningCard");
  const blanksReqEl = document.getElementById("blanks_req");

  function getAllocated() {
    let sum = 0;
    document.querySelectorAll(".month-input").forEach((m) => {
      sum += +m.value || 0;
    });
    return sum;
  }

  function createWeeks(month) {
    let html = "";
    for (let w = 1; w <= 4; w++) {
      html += `
            <div class="col-md-3">
                <label>Week ${w}</label>
                <input class="form-control week-input"
                       data-month="${month}"
                       ${w === 4 ? "readonly" : ""}>
            </div>`;
    }
    return html;
  }

  function showWeeks(month) {
    const row = document.getElementById(`weeks-${month}`);
    if (row) row.classList.remove("d-none");
    balanceWeeks(month);
  }

  function balanceWeeks(month) {
    const monthInput = document.querySelector(`.month-input[data-month="${month}"]`);
    if (!monthInput) return;
    const monthQty = +monthInput.value || 0;
    const weeks = document.querySelectorAll(`.week-input[data-month="${month}"]`);
    let used = 0;

    weeks.forEach((w, i) => {
      if (i < weeks.length - 1) {
        let v = +w.value || 0;
        const rem = monthQty - used;
        if (v > rem) {
          w.value = rem;
          v = rem;
        }
        used += v;
      }
    });
    if (weeks.length) {
      weeks[weeks.length - 1].value = Math.max(monthQty - used, 0);
    }
  }

  function addMonth() {
    const remaining = totalBlanks - getAllocated();
    if (remaining <= 0) {
      alert("Reduce Month Qty before adding new month");
      return;
    }

    currentMonth++;
    planningBody.insertAdjacentHTML(
      "beforeend",
      `
        <div class="card mb-3">
                <div class="card-header">
                    <div class="row align-items-center">
                        <div class="col-md-2 fw-bold">
                            Month ${currentMonth}
                        </div>
                        <div class="col-md-10">
                            <label>Blanks Req</label>
                            <input class="form-control month-input"
                                data-month="${currentMonth}"
                                value="${remaining}">
                        </div>
                    </div>
                </div>
                <div class="card-body">

                <div class="row g-3 d-none" id="weeks-${currentMonth}">
                    ${createWeeks(currentMonth)}
                </div>
            </div>
        </div>
    `
    );
    showWeeks(currentMonth);
  }

  function showMonthPlan() {
    totalBlanks = +blanksReqEl.value || 0;
    if (totalBlanks <= 0) {
      alert("Calculate Blanks Req first");
      return;
    }
    currentMonth = 0;
    planningBody.innerHTML = "";
    planningCard.classList.remove("d-none");
    addMonth();
  }

  document.getElementById("ppc-btn-month-plan")?.addEventListener("click", showMonthPlan);
  document.getElementById("ppc-btn-add-month")?.addEventListener("click", addMonth);

  planningBody.addEventListener("input", (e) => {
    const t = e.target;
    if (t.classList.contains("month-input")) {
      const m = parseInt(t.dataset.month, 10);
      if (!Number.isNaN(m)) showWeeks(m);
    }
    if (t.classList.contains("week-input")) {
      const m = parseInt(t.dataset.month, 10);
      if (!Number.isNaN(m)) balanceWeeks(m);
    }
  });
})();
