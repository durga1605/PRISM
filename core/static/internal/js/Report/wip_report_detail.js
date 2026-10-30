const _meta = document.getElementById("wip-detail-meta").dataset;
const WIP_DETAIL_URL = _meta.urlFilter;
const LEFT_LOGO_URL = _meta.urlLogoLeft;
const RIGHT_LOGO_URL = _meta.urlLogoRight;

let leftLogoBase64 = null;
let rightLogoBase64 = null;
let logosLoading = null;

const WIP_ROWS_PER_PAGE = 20;

function loadImageAsBase64(url) {
    return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = function () {
            const canvas = document.createElement("canvas");
            canvas.width = img.naturalWidth;
            canvas.height = img.naturalHeight;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(img, 0, 0);
            resolve(canvas.toDataURL("image/png"));
        };
        img.onerror = reject;
        img.src = url;
    });
}

function ensureLogosLoaded() {
    if (leftLogoBase64 && rightLogoBase64) {
        return Promise.resolve();
    }
    if (!logosLoading) {
        logosLoading = Promise.all([
            loadImageAsBase64(LEFT_LOGO_URL),
            loadImageAsBase64(RIGHT_LOGO_URL),
        ]).then(([left, right]) => {
            leftLogoBase64 = left;
            rightLogoBase64 = right;
        });
    }
    return logosLoading;
}

function readInitialData() {
    const el = document.getElementById("wip-detail-initial-data");
    if (!el || !el.textContent) {
        return [];
    }
    try {
        return JSON.parse(el.textContent);
    } catch (e) {
        return [];
    }
}

function setDefaultDates() {
    const start = _meta.defaultStart || "";
    const end = _meta.defaultEnd || "";
    if (start) {
        $("#start-date").val(start);
    }
    if (end) {
        $("#end-date").val(end);
    }
}

$(document).ready(function () {
    setDefaultDates();

    const wipTable = new Tabulator("#WipDetailTable", {
        layout: "fitColumns",
        responsiveLayout: "collapse",
        placeholder: "No data found",
        renderVertical: "basic",
        autoResize: false,
        pagination: "local",
        paginationSize: WIP_ROWS_PER_PAGE,
        paginationSizeSelector: false,
        columns: [
            {
                title: "Date",
                field: "date",
                formatter: (c) => {
                    const v = c.getValue();
                    return v ? String(v).substring(0, 10) : "";
                },
            },
            { title: "Part Name", field: "part" },
            { title: "Process Name", field: "process_name" },
            {
                title: "Planned Qty FG",
                field: "planned_qty_fg",
                hozAlign: "center",
            },
            {
                title: "Production Qty FG",
                field: "production_qty_fg",
                hozAlign: "center",
            },
            {
                title: "Production Qty WIP In",
                field: "production_qty_wip",
                hozAlign: "center",
            },
            {
                title: "Planned Qty (Machines)",
                field: "planned_qty_machines",
                hozAlign: "center",
            },
            { title: "Rework Qty", field: "rework_qty", hozAlign: "center" },
            {
                title: "Rejection Qty",
                field: "rejection_qty",
                hozAlign: "center",
            },
        ],
    });

    function renderRows(data) {
        try {
            wipTable.setData(data || []);
        } catch (err) {
            console.error("WIP detail table update failed:", err);
            alert("Could not update the report table.");
        }
    }

    renderRows(readInitialData());

    $("#filterBtn").click(function () {
        $("#loading").removeClass("d-none");

        $.ajax({
            url: WIP_DETAIL_URL,
            type: "POST",
            data: $("#filterForm").serialize(),
            dataType: "json",
            headers: {
                "X-CSRFToken": getCSRFToken(),
                "X-Requested-With": "XMLHttpRequest",
            },
            success: function (resp) {
                if (resp.error) {
                    alert(resp.error);
                    return;
                }
                renderRows(resp.table_data);
            },
            complete: function () {
                $("#loading").addClass("d-none");
            },
            error: function (xhr) {
                const msg =
                    xhr.responseJSON && xhr.responseJSON.error
                        ? xhr.responseJSON.error
                        : "Error loading report";
                alert(msg);
            },
        });
    });

    $("#clearBtn").click(function () {
        $("#filterForm")[0].reset();
        setDefaultDates();
        $("#filterBtn").click();
    });

    $("#generateExcel").click(function (e) {
        e.preventDefault();
        wipTable.download("xlsx", "WIP_Detail_Report.xlsx", {
            sheetName: "WIP Detail Report",
        });
    });

    $("#generatePdf").click(function (e) {
        e.preventDefault();

        ensureLogosLoaded()
            .then(function () {
                wipTable.download("pdf", "WIP_Detail_Report.pdf", {
                    orientation: "landscape",
                    title: " ",
                    autoTable: {
                        margin: { top: 65, bottom: 24, left: 14, right: 14 },
                        styles: { fontSize: 8 },
                        headStyles: {
                            fillColor: [145, 22, 22],
                            textColor: 255,
                        },
                        didDrawPage: function (data) {
                            const doc = data.doc;
                            const pageWidth = doc.internal.pageSize.getWidth();

                            doc.addImage(leftLogoBase64, "PNG", 20, 15, 55, 18);
                            doc.addImage(
                                rightLogoBase64,
                                "PNG",
                                pageWidth - 75,
                                15,
                                55,
                                18,
                            );

                            doc.setFontSize(14);
                            doc.setFont("helvetica", "bold");
                            doc.setTextColor(39, 55, 111);
                            doc.text("WIP DETAIL REPORT", pageWidth / 2, 32, {
                                align: "center",
                            });

                            doc.setDrawColor(39, 55, 111);
                            doc.setLineWidth(0.5);
                            doc.line(14, 43, pageWidth - 14, 43);

                            const pageHeight =
                                doc.internal.pageSize.getHeight();
                            doc.setFont("helvetica", "normal");
                            doc.setFontSize(7);
                            doc.setTextColor(100);
                            doc.setDrawColor(39, 55, 111);
                            doc.line(
                                14,
                                pageHeight - 22,
                                pageWidth - 14,
                                pageHeight - 22,
                            );
                            doc.text(
                                `Generated: ${new Date().toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })}`,
                                14,
                                pageHeight - 10,
                            );
                            doc.text(
                                `Page ${data.pageNumber} of ${doc.internal.getNumberOfPages()}`,
                                pageWidth - 14,
                                pageHeight - 10,
                                { align: "right" },
                            );
                        },
                    },
                });
            })
            .catch(function () {
                alert("Could not load logos for PDF");
            });
    });
});
