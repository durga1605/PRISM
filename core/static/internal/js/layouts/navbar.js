(function () {
    var STORAGE_KEY = "prism-sidebar-expanded";

    function getSidebar() {
        return document.querySelector(".sidebar");
    }

    function isSidebarMini() {
        var sidebar = getSidebar();
        return !!(sidebar && sidebar.classList.contains("sidebar-mini"));
    }

    function isStoredExpanded() {
        try {
            return localStorage.getItem(STORAGE_KEY) === "1";
        } catch (e) {
            return false;
        }
    }

    function setStoredExpanded(expanded) {
        try {
            localStorage.setItem(STORAGE_KEY, expanded ? "1" : "0");
        } catch (e) {
            /* ignore */
        }
    }

    function getSidebarTransitionMs() {
        var sidebar = getSidebar();
        if (!sidebar) return 400;
        var val = getComputedStyle(sidebar)
            .getPropertyValue("--sidebar-transition-duration")
            .trim();
        if (!val) return 400;
        if (val.endsWith("ms")) return parseFloat(val) || 400;
        if (val.endsWith("s")) return (parseFloat(val) || 0.4) * 1000;
        return parseFloat(val) || 400;
    }

    function closeSidebarSubmenus() {
        var sidebar = getSidebar();
        if (!sidebar) return;

        sidebar
            .querySelectorAll(".sub-nav.collapse.show")
            .forEach(function (panel) {
                if (window.bootstrap && bootstrap.Collapse) {
                    var inst = bootstrap.Collapse.getInstance(panel);
                    if (inst) {
                        inst.hide();
                    } else {
                        panel.classList.remove("show");
                    }
                } else {
                    panel.classList.remove("show");
                }
            });

        sidebar
            .querySelectorAll(
                '.iq-main-menu > .nav-item > .nav-link[aria-expanded="true"]',
            )
            .forEach(function (link) {
                link.classList.add("collapsed");
                link.setAttribute("aria-expanded", "false");
            });
    }

    function persistSidebarState() {
        var sidebar = getSidebar();
        if (!sidebar) return;
        setStoredExpanded(!sidebar.classList.contains("sidebar-mini"));
    }

    function expandSidebar(callback) {
        var sidebar = getSidebar();
        if (!sidebar) return;

        if (!sidebar.classList.contains("sidebar-mini")) {
            setStoredExpanded(true);
            if (callback) callback();
            return;
        }

        var done = false;
        function finish() {
            if (done) return;
            done = true;
            sidebar.removeEventListener("transitionend", onTransitionEnd);
            setStoredExpanded(true);
            if (callback) callback();
        }

        function onTransitionEnd(ev) {
            if (ev.target === sidebar) finish();
        }

        sidebar.addEventListener("transitionend", onTransitionEnd);
        sidebar.classList.remove("sidebar-mini");
        setTimeout(finish, getSidebarTransitionMs() + 80);
    }

    function openSubmenu(link) {
        var targetSel = link.getAttribute("href");
        if (!targetSel || targetSel.charAt(0) !== "#") return;

        var panel = document.querySelector(targetSel);
        if (!panel) return;

        closeSidebarSubmenus();

        link.classList.remove("collapsed");
        link.setAttribute("aria-expanded", "true");

        if (window.bootstrap && bootstrap.Collapse) {
            var inst = bootstrap.Collapse.getInstance(panel);
            if (!inst) {
                inst = new bootstrap.Collapse(panel, { toggle: false });
            }
            inst.show();
        } else {
            panel.classList.add("show");
        }
    }

    function handleMiniNavClick(e) {
        if (!isSidebarMini()) return;

        var link = e.currentTarget;
        if (!link.closest(".iq-main-menu > .nav-item")) return;
        if (link.closest(".sub-nav")) return;

        var isCollapse = link.matches('[data-bs-toggle="collapse"]');

        if (isCollapse) {
            e.preventDefault();
            e.stopImmediatePropagation();
            expandSidebar(function () {
                openSubmenu(link);
            });
            return;
        }

        if (link.getAttribute("href") && link.getAttribute("href") !== "#") {
            e.preventDefault();
            expandSidebar();
        }
    }

    // Capture phase — runs BEFORE hope-ui's bubble toggle.
    // Hope-ui will flip sidebar-mini, so we persist the opposite of current.
    function beforeSidebarToggle() {
        var sidebar = getSidebar();
        if (!sidebar) return;
        var willBeMini = !sidebar.classList.contains("sidebar-mini");
        setStoredExpanded(!willBeMini);
    }

    function afterSidebarToggle() {
        requestAnimationFrame(function () {
            if (isSidebarMini()) {
                closeSidebarSubmenus();
            }
        });
    }

    function keepSidebarOpen() {
        setStoredExpanded(true);
        var sidebar = getSidebar();
        if (sidebar) {
            sidebar.classList.remove("sidebar-mini", "on-resize");
        }
    }

    function enforceStoredState() {
        var sidebar = getSidebar();
        if (!sidebar) return;
        if (isStoredExpanded()) {
            sidebar.classList.remove("sidebar-mini", "on-resize");
        } else if (!sidebar.classList.contains("sidebar-mini")) {
            sidebar.classList.add("sidebar-mini");
            closeSidebarSubmenus();
        } else {
            closeSidebarSubmenus();
        }
    }

    function init() {
        enforceStoredState();

        document
            .querySelectorAll('[data-toggle="sidebar"]')
            .forEach(function (btn) {
                btn.addEventListener("click", beforeSidebarToggle, true);
                btn.addEventListener("click", afterSidebarToggle);
            });

        document
            .querySelectorAll(".iq-main-menu > .nav-item > .nav-link")
            .forEach(function (link) {
                link.addEventListener("click", handleMiniNavClick, true);
            });

        document
            .querySelectorAll(".sub-nav .nav-link[href]")
            .forEach(function (link) {
                var href = link.getAttribute("href");
                if (!href || href === "#") return;
                link.addEventListener("mousedown", keepSidebarOpen, true);
                link.addEventListener("click", keepSidebarOpen, true);
            });

        document.addEventListener("DOMContentLoaded", enforceStoredState);
        window.addEventListener("load", enforceStoredState);
        window.addEventListener("resize", function () {
            setTimeout(enforceStoredState, 0);
        });

        var sidebar = getSidebar();
        if (sidebar) {
            var obs = new MutationObserver(function () {
                if (
                    isStoredExpanded() &&
                    sidebar.classList.contains("sidebar-mini")
                ) {
                    sidebar.classList.remove("sidebar-mini", "on-resize");
                }
            });
            obs.observe(sidebar, {
                attributes: true,
                attributeFilter: ["class"],
            });
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
