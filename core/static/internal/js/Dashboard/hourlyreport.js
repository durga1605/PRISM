(function () {
    "use strict";

    const meta = document.getElementById("hourly-meta")?.dataset || {};
    const URL_API = meta.urlHourly || "";
    const wipDetailTab = document.getElementById("wip-detail-tab");
    const wipDetailFrame = document.getElementById("wip-detail-frame");

    const $from = document.getElementById("from_dt");
    const $to = document.getElementById("to_dt");
    const $machine = document.getElementById("machine_sel");
    const $partNumber = document.getElementById("part_number_sel");
    const $loadBtn = document.getElementById("loadBtn");
    const $clearBtn = document.getElementById("clearBtn");
    const $excelBtn = document.getElementById("generateExcel");
    const $pdfBtn = document.getElementById("generatePdf");
    const $loading = document.getElementById("loading");
    let activeController = null;
    let loadCache = null;

    const datePickerOptions = {
        enableTime: true,
        time_24hr: true,
        dateFormat: "Y-m-d\\TH:i",
        altInput: true,
        altFormat: "d-m-Y H:i",
        altInputClass: "form-control form-control-sm",
        disableMobile: true,
    };
    const fromPicker = $from
        ? window.flatpickr($from, Object.assign({}, datePickerOptions))
        : null;
    const toPicker = $to
        ? window.flatpickr($to, Object.assign({}, datePickerOptions))
        : null;
    let machineSlimSelect = null;
    let partNumberSlimSelect = null;
    if ($machine && window.SlimSelect) {
        machineSlimSelect = new window.SlimSelect({
            select: $machine,
            settings: {
                showSearch: true,
                placeholderText: "All machines",
            },
            events: {
                afterChange: function () {
                    loadCache = null;
                    loadReport();
                },
            },
        });
    }
    if ($partNumber && window.SlimSelect) {
        partNumberSlimSelect = new window.SlimSelect({
            select: $partNumber,
            settings: {
                showSearch: true,
                placeholderText: "All Part Numbers",
            },
        });
    }
    const $reportLoadingOverlay = document.getElementById(
        "hourlyTableLoadingOverlay",
    );
    const $error = document.getElementById("hourly_error");
    const $tableEl = document.getElementById("hourlyTable");
    let reportColumns = [];

    const table = new Tabulator("#hourlyTable", {
        renderVertical: "basic",
        autoResize: true,
        layout: "fitColumns",
        pagination: "local",
        paginationSize: 25,
        placeholder: "No hourly data available.",
        headerFilterLiveFilter: true,
        headerFilterPlaceholder: "Filter...",
        rowFormatter: function (row) {
            const data = row.getData();
            if (data._isTotalRow) {
                row.getElement().style.fontWeight = "bold";
                row.getElement().style.backgroundColor = "#f0f0f0";
            }
        },
        columns: [
            {
                title: "Hour (IST)",
                field: "hour",
                width: 160,
                hozAlign: "left",
                headerHozAlign: "center",
                frozen: true,
            },
        ],
    });

    function setLoading(visible) {
        if ($loading) $loading.classList.toggle("d-none", !visible);
        if ($reportLoadingOverlay) {
            $reportLoadingOverlay.classList.toggle("d-none", !visible);
        }
    }

    function showError(msg) {
        if (!$error) {
            alert(msg);
            return;
        }

        $error.textContent = msg || "";
        $error.classList.toggle("d-none", !msg);
    }

    function clearError() {
        showError("");
    }

    function fmtLocal(d) {
        const pad = (n) => String(n).padStart(2, "0");

        return (
            d.getFullYear() +
            "-" +
            pad(d.getMonth() + 1) +
            "-" +
            pad(d.getDate()) +
            "T" +
            pad(d.getHours()) +
            ":" +
            pad(d.getMinutes())
        );
    }

    function defaultRange() {
        const now = new Date(
            new Date().toLocaleString("en-US", {
                timeZone: "Asia/Kolkata",
            }),
        );

        let start = new Date(
            now.getFullYear(),
            now.getMonth(),
            now.getDate(),
            8,
            0,
        );

        if (now < start) {
            start = new Date(start.getTime() - 24 * 60 * 60 * 1000);
        }

        const end = new Date(
            now.getFullYear(),
            now.getMonth(),
            now.getDate(),
            now.getHours(),
            now.getMinutes(),
        );

        return {
            start,
            end,
        };
    }

    // ------------------------------------------------------------
    // Add report totals
    // ------------------------------------------------------------
    function addSummaryRow(columns, rows) {
        if (!rows || !rows.length) {
            return rows;
        }

        const totalRow = {
            machine: "TOTAL",
            _isTotalRow: true,
        };

        columns.forEach(function (col) {
            const field = col.field;
            if (
                field !== "planned_qty" &&
                field !== "actual_qty" &&
                !/^hour_\d+$/.test(field || "")
            ) {
                return;
            }

            totalRow[field] = rows.reduce(function (sum, row) {
                return sum + (Number(row[field]) || 0);
            }, 0);
        });

        totalRow.gap_pct = totalRow.planned_qty
            ? Math.round(
                  ((totalRow.planned_qty - totalRow.actual_qty) * 100) /
                      totalRow.planned_qty,
              )
            : null;

        return rows.concat([totalRow]);
    }

    function updatePartNumberOptions(rows) {
        if (!$partNumber) {
            return;
        }

        const partNumbers = Array.from(
            new Set(
                rows
                    .map(function (row) {
                        return String(row.part_number || "").trim();
                    })
                    .filter(Boolean),
            ),
        ).sort(function (left, right) {
            return left.localeCompare(right);
        });
        const currentValue = $partNumber.value;
        const options = [
            { text: "All Part Numbers", value: "" },
            ...partNumbers.map(function (partNumber) {
                return { text: partNumber, value: partNumber };
            }),
        ];
        const selectedValue = partNumbers.includes(currentValue)
            ? currentValue
            : "";

        if (partNumberSlimSelect) {
            partNumberSlimSelect.setData(options);
            partNumberSlimSelect.setSelected(selectedValue, false);
        } else {
            $partNumber.replaceChildren();
            options.forEach(function (option) {
                const element = document.createElement("option");
                element.value = option.value;
                element.textContent = option.text;
                $partNumber.appendChild(element);
            });
            $partNumber.value = selectedValue;
        }
    }

    function displayReportRows(columns, rows) {
        const selectedPartNumber = $partNumber?.value || "";
        const filteredRows = selectedPartNumber
            ? rows.filter(function (row) {
                  return (
                      String(row.part_number || "").trim() ===
                      selectedPartNumber
                  );
              })
            : rows;
        reportColumns = columns;
        const reportRows = addSummaryRow(columns, filteredRows);
        table.setColumns(columns);
        table.setData(reportRows);
        table.redraw();
    }

    function loadReport() {
        const fromVal = $from?.value || "";
        const toVal = $to?.value || "";
        const machineVal = ($machine?.value || "").trim();

        if (!fromVal || !toVal) {
            if (activeController) {
                activeController.abort();
                activeController = null;
                setLoading(false);
            }
            showError("Please select both From and To date/time.");
            return;
        }

        clearError();

        const params = new URLSearchParams({
            from: fromVal,
            to: toVal,
        });

        if (machineVal) {
            params.set("machine", machineVal);
        }

        const cacheKey = `hourly:v9:${fromVal}:${toVal}:${machineVal || "ALL"}`;

        if (activeController) {
            activeController.abort();
            activeController = null;
        }

        // Use cached data
        if (loadCache && loadCache.key === cacheKey) {
            setLoading(false);
            updatePartNumberOptions(loadCache.rows);
            displayReportRows(loadCache.columns, loadCache.rows);
            return;
        }

        setLoading(true);
        const controller = new AbortController();
        activeController = controller;

        // All machines may hit live MT-Link for empty ones — allow up to ~60s
        const timeoutMs = machineVal ? 50000 : 70000;

        const timeoutId = setTimeout(function () {
            controller.abort();
        }, timeoutMs);

        const headers = {};

        if (typeof getCSRFToken === "function") {
            headers["X-CSRFToken"] = getCSRFToken();
        }

        fetch(URL_API + "?" + params.toString(), {
            credentials: "same-origin",
            headers: headers,
            signal: controller.signal,
            cache: "no-store",
        })
            .then(function (res) {
                return res.json().then(function (data) {
                    return {
                        ok: res.ok,
                        data: data,
                    };
                });
            })

            .then(function (result) {
                if (!result.ok) {
                    showError(result.data.error || "Failed to load report.");
                    return;
                }

                const data = result.data;

                const columns = (data.columns || []).map(function (column) {
                    const { width, ...columnOptions } = column;
                    const columnDefinition = Object.assign({}, columnOptions, {
                        widthGrow: width || 1,
                        hozAlign:
                            ["machine", "shift", "part_number"].indexOf(
                                column.field,
                            ) >= 0
                                ? "left"
                                : "center",
                        headerHozAlign: "center",
                    });
                    if (column.field === "gap_pct") {
                        return Object.assign({}, columnDefinition, {
                            formatter: function (cell) {
                                const value = cell.getValue();
                                return value == null ? "—" : value + "%";
                            },
                        });
                    }
                    return columnDefinition;
                });
                const rows = data.rows || [];
                updatePartNumberOptions(rows);

                // Cache the unfiltered data so Part Number can be changed without another request.
                loadCache = {
                    key: cacheKey,
                    columns: columns,
                    rows: rows,
                };
                displayReportRows(columns, rows);
            })

            .catch(function (err) {
                if (activeController !== controller) {
                    return;
                }
                if (err.name === "AbortError") {
                    showError(
                        "Request timed out. Try a shorter date range or one machine.",
                    );
                } else {
                    console.error("Hourly report loading failed:", err);
                    showError("Something went wrong while loading report.");
                }
            })

            .finally(function () {
                clearTimeout(timeoutId);
                if (activeController === controller) {
                    activeController = null;
                    setLoading(false);
                }
            });
    }

    function clearFilters() {
        const range = defaultRange();

        if ($from) {
            if (fromPicker) {
                fromPicker.setDate(fmtLocal(range.start), false);
            } else {
                $from.value = fmtLocal(range.start);
            }
        }

        if ($to) {
            if (toPicker) {
                toPicker.setDate(fmtLocal(range.end), false);
            } else {
                $to.value = fmtLocal(range.end);
            }
        }

        if ($machine) {
            if (machineSlimSelect) {
                machineSlimSelect.setSelected("", false);
            } else {
                $machine.value = "";
            }
        }
        if ($partNumber) {
            if (partNumberSlimSelect) {
                partNumberSlimSelect.setSelected("", false);
            } else {
                $partNumber.value = "";
            }
        }

        loadCache = null;

        clearError();
        loadReport();
    }

    function exportExcel() {
        const rows = table.getData();

        if (!rows || !rows.length) {
            showError("No data to export.");
            return;
        }

        if (typeof XLSX === "undefined") {
            showError("Excel export unavailable. Missing XLSX library.");
            return;
        }

        try {
            clearError();

            const headers = table.getColumns().map(function (column) {
                return column.getDefinition().title;
            });
            const fields = table.getColumns().map(function (column) {
                return column.getField();
            });

            const data = [headers];

            rows.forEach(function (row) {
                data.push(
                    fields.map(function (f) {
                        return row[f] != null ? row[f] : "";
                    }),
                );
            });

            const ws = XLSX.utils.aoa_to_sheet(data);
            const wb = XLSX.utils.book_new();

            XLSX.utils.book_append_sheet(wb, ws, "Hourly Report");

            XLSX.writeFile(wb, "hourly_machine_report.xlsx");
        } catch (err) {
            console.error("Excel export failed", err);
            showError("Failed to generate Excel.");
        }
    }

    async function exportPdf() {
        const rows = table.getData();

        if (!rows || !rows.length) {
            showError("No data to export.");
            return;
        }

        if (typeof window.jspdf === "undefined") {
            showError("PDF export unavailable.");
            return;
        }

        // Declare outside try so didDrawPage closure can access them
        let lgbB64 = null;
        let rolonB64 = null;

        try {
            clearError();

            const { jsPDF } = window.jspdf;

            const columns = table.getColumns().map(function (column) {
                return column.getDefinition();
            });
            const pdfHead = columns.map(function (column) {
                return column.title || column.field;
            });
            const pdfBody = rows.map(function (row) {
                return columns.map(function (column) {
                    const value = row[column.field];
                    if (column.field === "gap_pct") {
                        return value == null ? "—" : value + "%";
                    }
                    return value == null ? "" : value;
                });
            });

            // ── Load logos (use Django static URLs from meta) ─────────────────
            const logoLeft = meta.logoLeft || "";
            const logoRight = meta.logoRight || "";

            const fetchB64 = async function (url) {
                if (!url) return null;
                try {
                    const blob = await fetch(url).then(function (r) {
                        return r.blob();
                    });
                    return await new Promise(function (res) {
                        const rd = new FileReader();
                        rd.onloadend = function () {
                            res(rd.result);
                        };
                        rd.readAsDataURL(blob);
                    });
                } catch (e) {
                    console.warn("Logo load failed:", url);
                    return null;
                }
            };

            [lgbB64, rolonB64] = await Promise.all([
                fetchB64(logoLeft),
                fetchB64(logoRight),
            ]);

            // ── Build PDF ─────────────────────────────────────────────────────
            const doc = new jsPDF({
                orientation: "landscape",
                unit: "pt",
                format: "a4",
            });
            const pgW = doc.internal.pageSize.getWidth();
            const LOGO_W = 55,
                LOGO_H = 22,
                LOGO_TOP = 8;

            function drawHeader() {
                if (lgbB64)
                    doc.addImage(lgbB64, "PNG", 20, LOGO_TOP, LOGO_W, LOGO_H);
                if (rolonB64)
                    doc.addImage(
                        rolonB64,
                        "PNG",
                        pgW - LOGO_W - 20,
                        LOGO_TOP,
                        LOGO_W,
                        LOGO_H,
                    );
                doc.setFontSize(13);
                doc.setFont("helvetica", "bold");
                doc.setTextColor(39, 55, 111);
                doc.text(
                    "HOURLY MACHINE REPORT",
                    pgW / 2,
                    LOGO_TOP + LOGO_H / 2 + 3,
                    {
                        align: "center",
                    },
                );
                doc.setFontSize(8);
                doc.setFont("helvetica", "normal");
                doc.setTextColor(100);
                doc.text(
                    "Generated: " +
                        new Date().toLocaleString("en-IN", {
                            timeZone: "Asia/Kolkata",
                        }),
                    pgW / 2,
                    LOGO_TOP + LOGO_H + 8,
                    { align: "center" },
                );
                doc.setDrawColor(39, 55, 111);
                doc.setLineWidth(0.5);
                doc.line(
                    20,
                    LOGO_TOP + LOGO_H + 14,
                    pgW - 20,
                    LOGO_TOP + LOGO_H + 14,
                );
            }

            drawHeader();

            doc.autoTable({
                startY: LOGO_TOP + LOGO_H + 18,
                head: [pdfHead],
                body: pdfBody,
                theme: "grid",
                styles: { fontSize: 5.5, cellPadding: 2, halign: "center" },
                headStyles: {
                    fillColor: [145, 22, 22],
                    textColor: 255,
                    fontStyle: "bold",
                    halign: "center",
                },
                columnStyles: {
                    0: { halign: "left", fontStyle: "bold", cellWidth: 80 },
                },
                alternateRowStyles: { fillColor: [245, 247, 250] },
                didParseCell: function (data) {
                    if (
                        data.section === "body" &&
                        rows[data.row.index]?._isTotalRow
                    ) {
                        data.cell.styles.fontStyle = "bold";
                        data.cell.styles.fillColor = [245, 225, 225];
                    }
                },
                didDrawPage: function () {
                    // Logos on every page (page 2+)
                    if (doc.internal.getCurrentPageInfo().pageNumber > 1) {
                        drawHeader();
                    }
                    // Footer
                    const pg = doc.internal.getCurrentPageInfo().pageNumber;
                    const tot = doc.internal.getNumberOfPages();
                    doc.setFontSize(7);
                    doc.setTextColor(150);
                    doc.text(
                        "Page " + pg + " of " + tot,
                        pgW / 2,
                        doc.internal.pageSize.getHeight() - 10,
                        { align: "center" },
                    );
                },
                margin: { left: 20, right: 20, top: LOGO_TOP + LOGO_H + 18 },
            });

            doc.save("hourly_machine_report.pdf");
        } catch (err) {
            console.error("PDF export failed", err);
            showError("Failed to generate PDF.");
        }
    }

    if ($tableEl) {
        $tableEl.addEventListener(
            "wheel",
            function (event) {
                const scroller = this.querySelector(".tabulator-tableholder");
                if (!scroller) {
                    return;
                }

                const atLeft = scroller.scrollLeft === 0;
                const atRight =
                    scroller.scrollLeft + scroller.clientWidth >=
                    scroller.scrollWidth - 1;
                if (
                    event.deltaY !== 0 &&
                    !(atLeft && event.deltaY < 0) &&
                    !(atRight && event.deltaY > 0)
                ) {
                    event.preventDefault();
                    scroller.scrollLeft += event.deltaY * 2;
                }
            },
            { passive: false },
        );
    }

    // ------------------------------------------------------------
    // Button events
    // ------------------------------------------------------------
    if ($loadBtn) {
        $loadBtn.addEventListener("click", loadReport);
    }

    if ($clearBtn) {
        $clearBtn.addEventListener("click", clearFilters);
    }

    if ($excelBtn) {
        $excelBtn.addEventListener("click", exportExcel);
    }

    if ($pdfBtn) {
        $pdfBtn.addEventListener("click", exportPdf);
    }

    // ------------------------------------------------------------
    // Enter in date fields → load
    // ------------------------------------------------------------
    [fromPicker?.altInput || $from, toPicker?.altInput || $to].forEach(
        function (el) {
            if (!el) return;

            el.addEventListener("keydown", function (e) {
                if (e.key === "Enter") {
                    e.preventDefault();
                    loadReport();
                }
            });
        },
    );

    // ------------------------------------------------------------
    // Machine selection
    // ------------------------------------------------------------
    if ($machine && !machineSlimSelect) {
        $machine.addEventListener("change", function () {
            loadCache = null;
            loadReport();
        });
    }

    if (wipDetailTab && wipDetailFrame) {
        wipDetailTab.addEventListener("shown.bs.tab", function () {
            if (wipDetailFrame.dataset.loaded !== "true") {
                wipDetailFrame.src = wipDetailFrame.dataset.src;
                wipDetailFrame.dataset.loaded = "true";
            }
        });
    }

    // ------------------------------------------------------------
    // Initial load
    // ------------------------------------------------------------
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", loadReport);
    } else {
        loadReport();
    }
})();
