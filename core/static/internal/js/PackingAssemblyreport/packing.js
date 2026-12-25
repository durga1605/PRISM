(function () {
    if (typeof window.jQuery === "undefined") {
        console.warn("Packing report script skipped: jQuery is not loaded.");
        return;
    }

    console.log("Load Data");
    const metaEl = document.getElementById("packing-report-meta");

    const resultsEl = document.getElementById("packingResults");

    if (!metaEl || !resultsEl) {
        return;
    }

    const PACKING_FILTER_URL = metaEl.dataset.urlFilter;

    function getCSRF() {
        const el = document.getElementById("csrfToken");
        if (el && el.value) {
            return el.value;
        }
        if (typeof getCSRFToken === "function") {
            return getCSRFToken();
        }
        return "";
    }

    function escHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function renderItemRows(items, showWeight) {
        let rows = "";
        (items || []).forEach(function (item, idx) {
            if (item && typeof item === "object" && item.scanned_code) {
                rows += `<tr>
            <td>${idx + 1}</td>
            <td>${escHtml(item.scanned_code)}</td>
            ${showWeight ? `<td>${escHtml(item.weight)}</td>` : ""}
          </tr>`;
            } else {
                rows += `<tr>
            <td>${idx + 1}</td>
            <td>${escHtml(item)}</td>
            ${showWeight ? "<td></td>" : ""}
          </tr>`;
            }
        });
        return rows;
    }

    function renderCoverCard(cover, boxIndex, coverIndex, items) {
        const hasWeight = (items || []).some(function (item) {
            return (
                item &&
                typeof item === "object" &&
                item.weight != null &&
                item.weight !== ""
            );
        });
        const codes = items || [];
        const label =
            cover.packing_type === "BOX" ? "Box Label" : "Cover Label";

        console.log("labrl", label);

        return `
        <div class="col-lg-4 col-md-6 col-sm-12">
          <div class="card shadow-sm">
    <div class="card-header cover-header p-2 position-relative">

    <button class="btn w-100 text-start collapsed pe-5"
            type="button"
            data-bs-toggle="collapse"
            data-bs-target="#cover-${boxIndex}-${coverIndex}">
        🧾 <strong>${label} - ${escHtml(cover.gen_label_qr)}</strong><br>
        <span class="badge bg-primary">${escHtml(cover.packing_type)}</span>
        <span class="badge bg-secondary ms-1">Items: ${codes.length}</span>
    </button>

   <button
    type="button"
    class="btn btn-dark position-absolute top-0 end-0 m-1 px-2 py-1 reprint-btn"
    data-label="${cover.gen_label_qr}">
    <i class="fa fa-print"></i>
</button>

</div>


            <div id="cover-${boxIndex}-${coverIndex}" class="collapse">
              <div class="card-body p-2">
                <div class="table-responsive">
                  <table class="table table-sm table-bordered mb-0">
                    <thead class="table-light">
                      <tr>
                        <th class="packing-col-sno">S.NO</th>
                        <th>Item QR Code</th>
                        ${hasWeight ? "<th>Weight</th>" : ""}
                      </tr>
                    </thead>
                    <tbody>${renderItemRows(codes, hasWeight)}</tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>
        </div>
      `;
    }

    document.addEventListener("click", async function (e) {
        const btn = e.target.closest(".reprint-btn");
        if (!btn) return;

        console.log("Reprint clicked");

        const label = btn.dataset.label;
        const url = "/reprint_packing/";
        const response = await fetch(url, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": getCSRF(),
            },
            body: JSON.stringify({
                label_code: label,
            }),
        });

        const result = await response.json();
    });

    function renderAccordion(docs) {
        if (!docs || docs.length === 0) {
            return '<div class="alert alert-warning text-center mb-0">No packing data found</div>';
        }

        let html = '<div class="accordion" id="boxAccordion">';

        docs.forEach(function (box, boxIndex) {
            const i = boxIndex + 1;
            const isCover =
                String(box.packing_type || "").toLowerCase() === "cover";
            const children = box.children || [];
            const directItems = box.scanned_codes || [];

            let totalHeading = "Total Items";
            let totalValue = directItems.length;
            if (!isCover && children.length) {
                totalHeading = "Total Covers";
                totalValue = children.length;
            }

            // compute weight stats from direct scanned_codes or all children
            const allItems = directItems.length
                ? directItems
                : children.flatMap(function (c) {
                      return c.scanned_codes || [];
                  });
            const weights = allItems
                .map(function (it) {
                    return it && it.weight ? parseFloat(it.weight) : NaN;
                })
                .filter(function (w) {
                    return !isNaN(w);
                });
            const hasWeight = weights.length > 0;
            const totalWeight = hasWeight
                ? weights
                      .reduce(function (a, b) {
                          return a + b;
                      }, 0)
                      .toFixed(3)
                : null;
            const avgWeight = hasWeight
                ? (
                      weights.reduce(function (a, b) {
                          return a + b;
                      }, 0) / weights.length
                  ).toFixed(3)
                : null;

            html += `
          <div class="accordion-item mb-3">
            <h2 class="accordion-header">
              <button class="accordion-button collapsed box-header" type="button"
                data-bs-toggle="collapse" data-bs-target="#box-${i}">
                📦 <strong class="ms-2">Box Label - ${escHtml(box.gen_label_qr)}</strong>
                <span class="badge bg-primary ms-3">${escHtml(box.packing_type)}</span>
                <small class="text-muted ms-3">${escHtml(box.created_date)}</small>
              </button>
            </h2>
            <div id="box-${i}" class="accordion-collapse collapse">
              <div class="accordion-body">
                <div class="row mb-3">
                  <div class="col-md-2"><strong>Operator:</strong> ${escHtml(box.operator_id)}</div>
                  <div class="col-md-2"><strong>Process:</strong> ${escHtml(box.process_name)}</div>
                  <div class="col-md-2"><strong>Type:</strong> ${escHtml(box.packing_type)}</div>
                  ${
                      hasWeight
                          ? `
                  <div class="col-md-2"><strong>Avg Weight:</strong> ${avgWeight} kg</div>
                  <div class="col-md-2"><strong>Total Weight:</strong> ${totalWeight} kg</div>
                  <div class="col-md-2"><strong>${totalHeading}:</strong> ${totalValue}</div>
                  `
                          : `
                  <div class="col-md-3"><strong>${totalHeading}:</strong> ${totalValue}</div>
                  `
                  }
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

    function showResults(html) {
        resultsEl.innerHTML = html;
        applyPackingSearch();
    }

    function applyPackingSearch() {
        const query = (
            document.getElementById("packingTableSearch")?.value || ""
        )
            .trim()
            .toLowerCase();
        const items = resultsEl.querySelectorAll(".accordion-item");
        let visibleItems = 0;

        items.forEach(function (item) {
            const matches =
                !query || item.textContent.toLowerCase().includes(query);
            item.classList.toggle("d-none", !matches);
            if (matches) {
                visibleItems += 1;
            }
        });

        let emptyState = resultsEl.querySelector(".packing-search-empty");
        if (query && items.length && !visibleItems) {
            if (!emptyState) {
                emptyState = document.createElement("div");
                emptyState.className =
                    "alert alert-warning text-center mb-0 packing-search-empty";
                emptyState.textContent = "No matching rows";
                resultsEl.appendChild(emptyState);
            }
        } else if (emptyState) {
            emptyState.remove();
        }
    }

    function setTodayDates() {
        const d = new Date();
        const today = [
            d.getFullYear(),
            String(d.getMonth() + 1).padStart(2, "0"),
            String(d.getDate()).padStart(2, "0"),
        ].join("-");
        const start = document.getElementById("packing-start-date");
        const end = document.getElementById("packing-end-date");
        if (start && !start.value) {
            start.value = today;
        }
        if (end && !end.value) {
            end.value = today;
        }
    }

    function doFilter() {
        $("#packingLoading").removeClass("d-none");
        $.ajax({
            url: PACKING_FILTER_URL,
            type: "POST",
            headers: { "X-CSRFToken": getCSRF() },
            data: $("#packingFilterForm").serialize(),
            dataType: "json",
            success: function (res) {
                if (res.error) {
                    alert(res.error);
                    return;
                }
                showResults(renderAccordion(res.nested_docs || []));
            },
            error: function () {
                alert("Something went wrong while filtering");
            },
            complete: function () {
                $("#packingLoading").addClass("d-none");
            },
        });
    }

    function loadPackingReport() {
        setTodayDates();
        doFilter();
    }

    document
        .querySelector('[data-bs-target="#packingreport"]')
        ?.addEventListener("shown.bs.tab", loadPackingReport);

    $("#packingFilterBtn").on("click", doFilter);
    $("#packingTableSearch").on("input", applyPackingSearch);

    $("#packingClearBtn").on("click", function () {
        $("#packingFilterForm")[0].reset();
        setTodayDates();
        doFilter();
    });

    setTodayDates();
    const packingPane = document.getElementById("packingreport");
    if (packingPane && packingPane.classList.contains("active")) {
        loadPackingReport();
    }
    const processInput = document.querySelector(
        '#packingFilterForm input[name="process_name"]',
    );

    const excelBtn = document.getElementById("generateExcelpacking");

    function toggleExcelButton() {
        if (!processInput || !excelBtn) {
            return;
        }
        const hasValue = processInput.value.trim() !== "";

        if (hasValue) {
            excelBtn.classList.remove("d-none");
        } else {
            excelBtn.classList.add("d-none");
        }
    }

    // trigger while typing
    if (processInput) {
        processInput.addEventListener("input", toggleExcelButton);
    }

    // trigger on page load
    toggleExcelButton();

    // Excel Download logic
    if (excelBtn) {
        excelBtn.addEventListener("click", function (e) {
            e.preventDefault();
            const form = document.getElementById("packingFilterForm");
            const formData = new FormData(form);
            const params = new URLSearchParams(formData).toString();

            // Get the base URL from the meta tag or construct it
            // Since we don't have a direct way to get the name from template in JS easily without extra meta,
            // we'll use the relative path.
            const excelUrl = "/packing_report_excel/?" + params;

            window.location.href = excelUrl;
        });
    }
})();
