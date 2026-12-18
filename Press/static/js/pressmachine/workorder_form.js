(function () {
    "use strict";

    var meta = document.getElementById("wo-form-meta");
    if (!meta) return;

    var API_CREATE = meta.dataset.apiCreate;
    var API_BASE = meta.dataset.apiBase;
    var LIST_URL = meta.dataset.listUrl;
    var MODE = meta.dataset.mode;
    var EDIT_ID = meta.dataset.workorderId || "";

    var form = document.getElementById("wo-form");
    var cancelBtn = document.getElementById("wo-cancel-btn");
    var formCancelBtn = document.getElementById("wo-form-cancel-btn");
    var errorBox = document.getElementById("wo-form-error");
    var submitBtn = document.getElementById("wo-form-submit");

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

    function getFormData() {
        var fd = new FormData(form);
        return new URLSearchParams(fd).toString();
    }

    function navigateToList() {
        window.location.href = LIST_URL;
    }

    function validateForm() {
        var required = [
            "workorder_title",
            "workorder_code",
            "part",
            "cavity",
            "quantity",
            "operation",
        ];
        for (var i = 0; i < required.length; i++) {
            var field = form.elements[required[i]];
            if (!field || !field.value.trim()) {
                showError("Please fill in all required fields (*).");
                if (field) {
                    field.focus();
                }
                return false;
            }
        }

        var cavity = parseInt(form.elements["cavity"].value, 10);
        var quantity = parseInt(form.elements["quantity"].value, 10);
        if (isNaN(cavity) || cavity < 0 || isNaN(quantity) || quantity < 0) {
            showError("Cavity and Quantity must be non-negative numbers.");
            return false;
        }
        return true;
    }

    function submitForm() {
        if (!validateForm()) return;
        hideError();

        if (submitBtn) submitBtn.disabled = true;
        var originalText = submitBtn ? submitBtn.textContent : "";

        if (typeof Swal !== "undefined") {
            Swal.fire({
                title: MODE === "edit" ? "Updating..." : "Saving...",
                text: "Please wait.",
                allowOutsideClick: false,
                showConfirmButton: false,
                didOpen: function () {
                    Swal.showLoading();
                },
            });
        }

        var url = API_CREATE;
        if (MODE === "edit" && EDIT_ID) {
            url = API_BASE + EDIT_ID + "/update/";
        }

        fetch(url, {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "X-CSRFToken": getCSRFToken(),
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body: getFormData(),
        })
            .then(function (res) {
                return res.json().then(function (data) {
                    return { ok: res.ok, data: data };
                });
            })
            .then(function (result) {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.textContent = originalText;
                }
                if (typeof Swal !== "undefined") Swal.close();

                if (!result.ok || !result.data.success) {
                    showError(result.data.error || "Save failed.");
                    showSwal(
                        false,
                        "Error",
                        result.data.error || "Save failed.",
                    );
                    return;
                }

                showSwal(
                    true,
                    "Success",
                    result.data.message || "Work order saved.",
                );
                navigateToList();
            })
            .catch(function () {
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.textContent = originalText;
                }
                if (typeof Swal !== "undefined") Swal.close();
                showError("Something went wrong. Please try again.");
                showSwal(false, "Error", "Something went wrong.");
            });
    }

    if (cancelBtn) {
        cancelBtn.addEventListener("click", navigateToList);
    }
    if (formCancelBtn) {
        formCancelBtn.addEventListener("click", navigateToList);
    }
    if (form) {
        form.addEventListener("submit", function (e) {
            e.preventDefault();
            submitForm();
        });
    }
})();
