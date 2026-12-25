$(document).ready(function () {
    var machineTable = $("#machineTable");
    var pageStorageKey = "machineReport.currentPage";
    var table = machineTable.DataTable({
        paging: true,
        searching: true,
        ordering: true,
        info: true,
        responsive: true,
    });

    var scrollContainer = machineTable.closest("div.table-responsive").get(0);
    if (scrollContainer) {
        scrollContainer.addEventListener(
            "wheel",
            function (event) {
                var maxScrollLeft =
                    scrollContainer.scrollWidth - scrollContainer.clientWidth;
                var canScrollRight =
                    event.deltaY < 0 &&
                    scrollContainer.scrollLeft < maxScrollLeft;
                var canScrollLeft =
                    event.deltaY > 0 && scrollContainer.scrollLeft > 0;
                if (!canScrollRight && !canScrollLeft) {
                    return;
                }

                event.preventDefault();
                scrollContainer.scrollLeft -= event.deltaY;
            },
            { passive: false },
        );
    }

    machineTable.on("page.dt", function () {
        window.sessionStorage.setItem(pageStorageKey, table.page());
    });

    var savedPage = window.sessionStorage.getItem(pageStorageKey);
    if (savedPage !== null) {
        var page = Number(savedPage);
        var pageCount = table.page.info().pages;
        if (Number.isInteger(page) && page >= 0 && page < pageCount) {
            table.page(page).draw("page");
        } else {
            window.sessionStorage.removeItem(pageStorageKey);
        }
    }
});
