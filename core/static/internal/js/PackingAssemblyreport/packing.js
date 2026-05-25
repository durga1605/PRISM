(function () {
  const metaEl = document.getElementById("packing-report-meta");
  const resultsEl = document.getElementById("packingResults");
  if (!metaEl || !resultsEl) {
    return;
  }

  const PACKING_FILTER_URL = metaEl.dataset.urlFilter;

  function normalizeQr(code) {
    if (!code) {
      return "";
    }
    if (typeof code === "string") {
      return code;
    }
    if (typeof code === "object") {
      return (
        code.qr ||
        code.qr_code ||
        code.gen_label_qr ||
        code.code ||
        code.label ||
        code.value ||
        ""
      );
    }
    return String(code);
  }

  function setTodayDates() {
    const d = new Date();
    const today = [
      d.getFullYear(),
      String(d.getMonth() + 1).padStart(2, "0"),
      String(d.getDate()).padStart(2, "0"),
    ].join("-");
    $("#packing-start-date").val(today);
    $("#packing-end-date").val(today);
  }

  function renderAccordion(docs) {
    if (!docs || docs.length === 0) {
      return '<div class="alert alert-warning text-center mb-0">No packing data found</div>';
    }

    let html = '<div class="accordion" id="boxAccordion">';

    docs.forEach(function (box, boxIndex) {
      const i = boxIndex + 1;
      const isCover = String(box.packing_type || "").toLowerCase() === "cover";
      const children = box.children || [];
      const directItems = box.scanned_codes || [];
      const totalLabel = isCover
        ? directItems.length
        : children.length || directItems.length;
      const totalHeading =
        isCover || (!children.length && directItems.length)
          ? "Total Items"
          : "Total Covers";

      html += `
        <div class="accordion-item mb-3">
          <h2 class="accordion-header">
            <button class="accordion-button collapsed box-header" type="button"
              data-bs-toggle="collapse" data-bs-target="#box-${i}">
              📦 <strong class="ms-2">Box Label - ${box.gen_label_qr || ""}</strong>
              <span class="badge bg-primary ms-3">${box.packing_type || ""}</span>
              <small class="text-muted ms-3">${box.created_date || ""}</small>
            </button>
          </h2>
          <div id="box-${i}" class="accordion-collapse collapse">
            <div class="accordion-body">
              <div class="row mb-3">
                <div class="col-md-3"><strong>Operator:</strong> ${box.operator_id || ""}</div>
                <div class="col-md-3"><strong>Process:</strong> ${box.process_name || ""}</div>
                <div class="col-md-3"><strong>Type:</strong> ${box.packing_type || ""}</div>
                <div class="col-md-3"><strong>${totalHeading}:</strong> ${totalLabel}</div>
              </div>
              <div class="row g-3 mt-2 ms-1">
      `;

      if (isCover) {
        html += renderCoverCard(box, i, "self", directItems);
      } else if (children.length) {
        children.forEach(function (cover, coverIndex) {
          html += renderCoverCard(
            cover,
            i,
            coverIndex + 1,
            cover.scanned_codes || [],
          );
        });
      } else if (directItems.length) {
        html += renderCoverCard(box, i, "self", directItems);
      }

      html += `
              </div>
            </div>
          </div>
        </div>
      `;
    });

    html += "</div>";
    return html;
  }

  function renderCoverCard(cover, boxIndex, coverIndex, items) {
    const codes = (items || []).map(normalizeQr).filter(Boolean);
    let rows = "";
    codes.forEach(function (item, idx) {
      rows += `<tr><td>${idx + 1}</td><td>${item}</td></tr>`;
    });

    return `
      <div class="col-lg-4 col-md-6 col-sm-12">
        <div class="card shadow-sm">
          <div class="card-header cover-header p-2">
            <button class="btn w-100 text-start collapsed" type="button"
              data-bs-toggle="collapse" data-bs-target="#cover-${boxIndex}-${coverIndex}">
              🧾 <strong>Cover Label - ${cover.gen_label_qr || ""}</strong><br>
              <span class="badge bg-primary">${cover.packing_type || ""}</span>
              <span class="badge bg-secondary ms-1">Items: ${codes.length}</span>
            </button>
          </div>
          <div id="cover-${boxIndex}-${coverIndex}" class="collapse">
            <div class="card-body p-2">
              <div class="table-responsive">
                <table class="table table-sm table-bordered mb-0">
                  <thead class="table-light">
                    <tr>
                      <th style="width:60px;">S.NO</th>
                      <th>Item QR Code</th>
                    </tr>
                  </thead>
                  <tbody>${rows}</tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  function showResults(html) {
    resultsEl.innerHTML = html;
  }

  function doFilter() {
    $("#packingLoading").removeClass("d-none");
    $.ajax({
      url: PACKING_FILTER_URL,
      type: "POST",
      headers: {
        "X-CSRFToken": getCSRFToken(),
        "X-Requested-With": "XMLHttpRequest",
      },
      data: $("#packingFilterForm").serialize(),
      dataType: "json",
      success: function (res) {
        if (res.error) {
          alert(res.error);
          return;
        }
        showResults(renderAccordion(res.nested_docs || []));
      },
      complete: function () {
        $("#packingLoading").addClass("d-none");
      },
      error: function () {
        alert("Error loading packing report");
      },
    });
  }

  function loadPackingReport() {
    setTodayDates();
    doFilter();
  }

  function onPackingTabShown() {
    loadPackingReport();
  }

  document
    .querySelector('[data-bs-target="#packingreport"]')
    ?.addEventListener("shown.bs.tab", onPackingTabShown);

  $("#packingFilterBtn").click(doFilter);

  $("#packingClearBtn").click(function () {
    $("#packingFilterForm")[0].reset();
    setTodayDates();
    doFilter();
  });

  setTodayDates();
  const packingPane = document.getElementById("packingreport");
  if (packingPane && packingPane.classList.contains("active")) {
    loadPackingReport();
  }
})();
