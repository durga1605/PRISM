(function () {
    "use strict";

    var meta = document.getElementById("wos-form-meta");
    if (!meta) return;

    var API_CREATE = meta.dataset.apiCreate;
    var LIST_URL = meta.dataset.listUrl;
    var MODE = meta.dataset.mode;
    var EDIT_ID = meta.dataset.workorderId || "";

    var host = document.getElementById("wos-rows-host");
    var tmpl = document.getElementById("wos-row-template");
    var addRowBtn = document.getElementById("wos-add-row-btn");
    var cancelBtn = document.getElementById("wos-cancel-btn");
    var cancelBtn2 = document.getElementById("wos-cancel-btn-2");
    var submitBtn = document.getElementById("wos-submit-btn");
    var errorBox = document.getElementById("wos-form-error");

    if (!host || !tmpl) return;

    function escapeHtml(text) {
        var div = document.createElement("div");
        div.textContent = text == null ? "" : String(text);
        return div.innerHTML;
    }

    function showError(msg) {
        if (!errorBox) return;
        errorBox.textContent = msg;
        errorBox.hidden = false;
    }

    function hideError() {
        if (errorBox) errorBox.hidden = true;
    }

    function showSwal(ok, title, text) {
        if (typeof Swal !== "undefined") {
            Swal.fire({
                icon: ok ? "success" : "error",
                title: title,
                text: text,
                confirmButtonColor: ok ? "#198754" : "#dc3545",
            });
        } else {
            window.alert(text);
        }
    }

    function nextSequence() {
        var rows = host.querySelectorAll("[data-row]");
        return rows.length + 1;
    }

    function addRow() {
        var frag = tmpl.content.cloneNode(true);
        var row = frag.querySelector("[data-row]");
        var seq = row.querySelector('[data-field="sequence"]');
        if (seq) seq.value = String(nextSequence());
        var date = row.querySelector('[data-field="date"]');
        if (date) {
            var d = new Date();
            var iso =
                d.getFullYear() +
                "-" +
                String(d.getMonth() + 1).padStart(2, "0") +
                "-" +
                String(d.getDate()).padStart(2, "0");
            date.value = iso;
        }
        host.appendChild(row);
    }

    function collectRows() {
        var rows = host.querySelectorAll("[data-row]");
        var out = [];
        rows.forEach(function (row) {
            out.push({
                workorder_title: row
                    .querySelector('[data-field="workorder_title"]')
                    .value.trim(),
                operation: row
                    .querySelector('[data-field="operation"]')
                    .value.trim(),
                sequence:
                    parseInt(
                        row.querySelector('[data-field="sequence"]').value,
                        10,
                    ) || 0,
                date: row.querySelector('[data-field="date"]').value.trim(),
                quantity:
                    parseInt(
                        row.querySelector('[data-field="quantity"]').value,
                        10,
                    ) || 0,
            });
        });
        return out;
    }

    function validateRows() {
        var rows = collectRows();
        if (!rows.length) {
            showError("Add at least one planning row.");
            return null;
        }
        for (var i = 0; i < rows.length; i++) {
            var r = rows[i];
            if (!r.workorder_title) {
                showError("Row " + (i + 1) + ": Workorder is required.");
                return null;
            }
            if (!r.operation) {
                showError("Row " + (i + 1) + ": Operation is required.");
                return null;
            }
            if (!r.date) {
                showError("Row " + (i + 1) + ": Date is required.");
                return null;
            }
            if (r.quantity < 0) {
                showError(
                    "Row " + (i + 1) + ": Quantity must be non-negative.",
                );
                return null;
            }
        }
        return rows;
    }

    function navigateToList() {
        window.location.href = LIST_URL;
    }

    function submitForm() {
        hideError();
        var rows = validateRows();
        if (!rows) return;

        if (submitBtn) submitBtn.disabled = true;
        var originalText = submitBtn ? submitBtn.textContent : "";

        if (typeof Swal !== "undefined") {
            Swal.fire({
                title: MODE === "edit" ? "Updating…" : "Saving…",
                text: "Please wait.",
                allowOutsideClick: false,
                showConfirmButton: false,
                didOpen: function () {
                    Swal.showLoading();
                },
            });
        }

        // Batch submit: send first row, then chain the rest.
        // The existing API supports one create per call; this preserves current API behavior.
        var queue = rows.slice();
        var results = [];
        var failed = false;

        function postNext() {
            if (!queue.length || failed) {
                if (typeof Swal !== "undefined") Swal.close();
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.textContent = originalText;
                }
                if (failed) return;
                showSwal(true, "Saved", "Schedule saved successfully.");
                navigateToList();
                return;
            }
            var row = queue.shift();
            var fd = new URLSearchParams();
            fd.set("workorder_title", row.workorder_title);
            fd.set(
                "workorder_code",
                row.workorder_title +
                    "-S" +
                    String(row.sequence).padStart(3, "0"),
            );
            fd.set("part", row.workorder_title);
            fd.set("cavity", "0");
            fd.set("quantity", String(row.quantity));
            fd.set("operation", row.operation);
            fd.set("description", "Scheduled " + row.date);
            fd.set("workorder_color", "#2196F3");
            fd.set("is_interlock", "false");
            fd.set("is_secondary_operation", "false");

            fetch(API_CREATE, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "X-CSRFToken": getCSRFToken(),
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                body: fd.toString(),
            })
                .then(function (res) {
                    return res.json().then(function (data) {
                        return { ok: res.ok, data: data };
                    });
                })
                .then(function (result) {
                    results.push(result);
                    if (!result.ok || !result.data.success) {
                        failed = true;
                        if (submitBtn) {
                            submitBtn.disabled = false;
                            submitBtn.textContent = originalText;
                        }
                        if (typeof Swal !== "undefined") Swal.close();
                        showError(result.data.error || "Save failed.");
                        showSwal(
                            false,
                            "Error",
                            result.data.error || "Save failed.",
                        );
                        return;
                    }
                    postNext();
                })
                .catch(function () {
                    failed = true;
                    if (submitBtn) {
                        submitBtn.disabled = false;
                        submitBtn.textContent = originalText;
                    }
                    if (typeof Swal !== "undefined") Swal.close();
                    showError("Something went wrong. Please try again.");
                    showSwal(false, "Error", "Something went wrong.");
                });
        }

        postNext();
    }

    if (addRowBtn) addRowBtn.addEventListener("click", addRow);
    if (cancelBtn) cancelBtn.addEventListener("click", navigateToList);
    if (cancelBtn2) cancelBtn2.addEventListener("click", navigateToList);
    if (submitBtn) submitBtn.addEventListener("click", submitForm);

    // Start with one row
    addRow();
})();
