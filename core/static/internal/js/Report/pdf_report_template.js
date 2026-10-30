(function () {
    "use strict";

    const NAVY = [39, 55, 111];

    function imageAsDataUrl(source) {
        return new Promise((resolve, reject) => {
            const image = new Image();
            image.onload = function () {
                const canvas = document.createElement("canvas");
                canvas.width = image.naturalWidth;
                canvas.height = image.naturalHeight;
                const context = canvas.getContext("2d");
                if (!context) {
                    reject(new Error("Could not prepare report logo."));
                    return;
                }
                context.drawImage(image, 0, 0);
                resolve(canvas.toDataURL("image/png"));
            };
            image.onerror = function () {
                reject(new Error("Could not load report logo: " + source));
            };
            image.src = source;
        });
    }

    function prepareHeader(
        doc,
        title,
        leftLogo,
        rightLogo,
        pageNumber,
        pageCount,
    ) {
        const pageWidth = doc.internal.pageSize.getWidth();
        const pageHeight = doc.internal.pageSize.getHeight();
        const logoWidth = 0.78;
        const logoHeight = 0.31;
        const sideMargin = 0.25;

        doc.addImage(leftLogo, "PNG", sideMargin, 0.1, logoWidth, logoHeight);
        doc.addImage(
            rightLogo,
            "PNG",
            pageWidth - sideMargin - logoWidth,
            0.1,
            logoWidth,
            logoHeight,
        );

        doc.setFont("helvetica", "bold");
        doc.setFontSize(13);
        doc.setTextColor(...NAVY);
        doc.text(title, pageWidth / 2, 0.3, { align: "center" });

        doc.setFont("helvetica", "normal");
        doc.setFontSize(8);
        doc.setTextColor(100);
        doc.text(
            "Generated: " +
                new Date().toLocaleString("en-IN", {
                    timeZone: "Asia/Kolkata",
                }),
            pageWidth / 2,
            0.52,
            { align: "center" },
        );

        doc.setDrawColor(...NAVY);
        doc.setLineWidth(0.5);
        doc.line(sideMargin, 0.64, pageWidth - sideMargin, 0.64);

        doc.setDrawColor(...NAVY);
        doc.setLineWidth(0.3);
        doc.line(
            sideMargin,
            pageHeight - 0.3,
            pageWidth - sideMargin,
            pageHeight - 0.3,
        );
        doc.setFontSize(7);
        doc.setTextColor(120);
        doc.text(
            "Page " + pageNumber + " of " + pageCount,
            pageWidth - sideMargin,
            pageHeight - 0.13,
            { align: "right" },
        );
    }

    async function downloadHtmlReport(source, filename, options) {
        if (typeof html2pdf === "undefined") {
            throw new Error("PDF export unavailable.");
        }

        const settings = options || {};
        const report = source.cloneNode(true);
        const titleElement = report.querySelector(
            ".pdf-title, .ht-report-title, h1, h2, h3, h4",
        );
        const titleContainer = titleElement && titleElement.parentElement;
        let header = null;
        for (
            let element = titleContainer;
            element && element !== report.parentElement;
            element = element.parentElement
        ) {
            if (element.querySelectorAll("img").length >= 2) {
                header = element;
                break;
            }
        }
        const logos = header ? Array.from(header.querySelectorAll("img")) : [];
        const title =
            settings.title ||
            (titleElement &&
                titleElement.textContent.trim().replace(/\s+/g, " "));
        const logoSources =
            logos.length >= 2
                ? [logos[0].src, logos[logos.length - 1].src]
                : [
                      settings.logoLeft || report.dataset.pdfLogoLeft,
                      settings.logoRight || report.dataset.pdfLogoRight,
                  ];

        if (!title || !logoSources[0] || !logoSources[1]) {
            throw new Error("Report title or logos missing from PDF template.");
        }

        const [leftLogo, rightLogo] = await Promise.all([
            imageAsDataUrl(logoSources[0]),
            imageAsDataUrl(logoSources[1]),
        ]);
        if (header) {
            header.remove();
        } else if (titleElement) {
            titleElement.remove();
        }
        report.classList.add("pdf-report-content");
        report.classList.remove("table-responsive");
        report.querySelectorAll(".table-responsive").forEach((element) => {
            element.classList.remove("table-responsive");
        });
        report.querySelectorAll("table").forEach((table) => {
            table.classList.add("pdf-report-table");
        });

        const worker = html2pdf()
            .from(report)
            .set({
                margin: [0.72, 0.25, 0.38, 0.25],
                filename,
                image: { type: "jpeg", quality: 0.98 },
                html2canvas: { scale: 2, useCORS: true },
                jsPDF: {
                    unit: "in",
                    format: "a4",
                    orientation: settings.orientation || "landscape",
                },
            })
            .toPdf();

        const doc = await worker.get("pdf");
        const pageCount = doc.internal.getNumberOfPages();
        for (let pageNumber = 1; pageNumber <= pageCount; pageNumber += 1) {
            doc.setPage(pageNumber);
            prepareHeader(
                doc,
                title,
                leftLogo,
                rightLogo,
                pageNumber,
                pageCount,
            );
        }
        await worker.save();
    }

    window.PrismReportPdfTemplate = { downloadHtmlReport };
})();
