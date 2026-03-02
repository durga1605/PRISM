(function () {
    "use strict";
    var overlay = null;
    function ensure() {
        if (!overlay) overlay = document.getElementById("global-loading");
    }
    function show() {
        ensure();
        if (!overlay) return;
        overlay.style.display = "flex";
        overlay.setAttribute("aria-hidden", "false");
    }
    function hide() {
        ensure();
        if (!overlay) return;
        overlay.style.display = "none";
        overlay.setAttribute("aria-hidden", "true");
    }

    // Show on navigation or form submits
    window.addEventListener("beforeunload", function () {
        show();
    });

    document.addEventListener(
        "submit",
        function () {
            show();
        },
        true
    );

    // Show on internal link clicks
    document.addEventListener(
        "click",
        function (e) {
            var a = e.target.closest("a");
            if (!a) return;
            var href = a.getAttribute("href") || "";
            var target = a.getAttribute("target");
            if (
                target === "_blank" ||
                href.indexOf("mailto:") === 0 ||
                href.indexOf("javascript:") === 0 ||
                href.startsWith("#") ||
                href === ""
            )
                return;
            var isSameOrigin = (function (url) {
                try {
                    var u = new URL(url, location.href);
                    return u.origin === location.origin;
                } catch (err) {
                    return false;
                }
            })(href);
            if (isSameOrigin) {
                show();
                if (a.hasAttribute("download")) hide();
            }
        },
        true
    );

    // jQuery AJAX handlers (if jQuery present)
    if (window.jQuery) {
        $(document)
            .on("ajaxStart", function () {
                show();
            })
            .on("ajaxStop ajaxError", function () {
                hide();
            });
    }

    // Wrap fetch to show/hide overlay
    if (window.fetch) {
        var _fetch = window.fetch.bind(window);
        window.fetch = function () {
            show();
            return _fetch
                .apply(null, arguments)
                .then(function (resp) {
                    hide();
                    return resp;
                })
                .catch(function (err) {
                    hide();
                    throw err;
                });
        };
    }

    // expose helpers
    window.showGlobalLoading = show;
    window.hideGlobalLoading = hide;

    // Hide overlay on DOM ready
    document.addEventListener("DOMContentLoaded", function () {
        hide();
    });
})();
