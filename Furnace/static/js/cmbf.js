document.addEventListener("DOMContentLoaded", () => {
    const root = document.getElementById("cmbf-dashboard");
    const apiUrl = root.dataset.apiUrl;
    const colors = ["#18c8ed", "#18d99b", "#ffae25", "#b66aff"];
    const zoneCounts = { HF: 4, HF1: 3, TF: 3 };
    const trendNames = [
        "HF.Z1PV",
        "HF.Z2PV",
        "HF.Z3PV",
        "HF.Z4PV",
        "HF1.Z1PV",
        "HF1.Z2PV",
        "HF1.Z3PV",
        "TF.Z1PV",
        "TF.Z2PV",
        "TF.Z3PV",
    ];
    let latestData = null;
    let loading = false;
    let reloadAfterLoad = false;
    let filtersTouched = false;
    let initializedShift = false;

    function displayValue(value) {
        return value === null || value === undefined || value === ""
            ? "N/A"
            : value;
    }

    function formatTimestamp(value) {
        if (!value) return "No timestamp";
        return `${new Date(value).toLocaleString("en-GB", {
            timeZone: "Asia/Kolkata",
            dateStyle: "medium",
            timeStyle: "short",
        })} (IST)`;
    }

    function sectionFreshness(section, data) {
        if (data.snapshot_outside_window) return "Latest";
        const stamp = section && section.timestamp_ist;
        if (!stamp) return "Missing";
        if (data.filtered) return "History";
        return Date.now() - Date.parse(stamp) < 10 * 60 * 1000
            ? "Live"
            : "Stale";
    }

    function setText(element, value) {
        if (element) element.textContent = displayValue(value);
    }

    function drawGauge(canvas, value, max) {
        const context = canvas.getContext("2d");
        const scale = window.devicePixelRatio || 1;
        const width = canvas.clientWidth;
        const height = canvas.clientHeight;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);
        const centerX = width / 2;
        const centerY = height * 0.92;
        const radius = Math.min(width * 0.43, height * 0.82);
        const start = Math.PI;
        const end = Math.PI * 2;
        const ratio = Math.max(0, Math.min(Number(value) / max || 0, 1));
        context.lineWidth = Math.max(5, width * 0.09);
        context.lineCap = "round";
        context.strokeStyle = "#354a68";
        context.beginPath();
        context.arc(centerX, centerY, radius, start, end);
        context.stroke();
        context.strokeStyle = ratio > 0.78 ? "#ffae25" : "#10d49b";
        context.beginPath();
        context.arc(centerX, centerY, radius, start, start + Math.PI * ratio);
        context.stroke();
    }

    function chartWindow(data, trends) {
        const start = Date.parse(data.window && data.window.start);
        const end = Date.parse(data.window && data.window.end);
        if (Number.isFinite(start) && Number.isFinite(end) && end > start) {
            return { start, end };
        }
        const stamps = trendNames
            .flatMap((name) => trends[name] || [])
            .map((point) => Date.parse(point.timestamp))
            .filter(Number.isFinite);
        const now = Date.now();
        return {
            start: stamps.length ? Math.min(...stamps) : now - 60 * 60 * 1000,
            end: stamps.length ? Math.max(...stamps) : now,
        };
    }

    function timeLabel(timestamp) {
        return new Date(timestamp).toLocaleTimeString("en-GB", {
            timeZone: "Asia/Kolkata",
            hour: "2-digit",
            minute: "2-digit",
        });
    }

    function drawZoneChart(canvas, sectionName, trends, windowRange) {
        const context = canvas.getContext("2d");
        const scale = window.devicePixelRatio || 1;
        const width = canvas.clientWidth;
        const height = canvas.clientHeight;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);
        const padding = { top: 12, right: 8, bottom: 20, left: 34 };
        const graphWidth = width - padding.left - padding.right;
        const graphHeight = height - padding.top - padding.bottom;
        const allValues = [];
        for (let index = 1; index <= zoneCounts[sectionName]; index += 1) {
            (trends[`${sectionName}.Z${index}PV`] || []).forEach((point) =>
                allValues.push(point.value),
            );
        }
        const low = Math.floor((Math.min(...allValues, 0) - 30) / 100) * 100;
        const high = Math.ceil((Math.max(...allValues, 1000) + 30) / 100) * 100;
        context.font = "10px Arial";
        context.fillStyle = "#a9bad0";
        context.strokeStyle = "#263b57";
        context.lineWidth = 1;
        for (let step = 0; step <= 4; step += 1) {
            const y = padding.top + (graphHeight * step) / 4;
            context.beginPath();
            context.moveTo(padding.left, y);
            context.lineTo(width - padding.right, y);
            context.stroke();
            context.fillText(
                String(Math.round(high - ((high - low) * step) / 4)),
                2,
                y + 3,
            );
            const tickTime =
                windowRange.start +
                ((windowRange.end - windowRange.start) * step) / 4;
            context.fillText(
                timeLabel(tickTime),
                padding.left +
                    (graphWidth * step) / 4 -
                    (step === 4 ? 30 : step ? 15 : 0),
                height - 3,
            );
        }
        const series = {};
        for (let index = 1; index <= zoneCounts[sectionName]; index += 1) {
            const name = `${sectionName}.Z${index}PV`;
            const points = trends[name] || [];
            series[`Z${index}`] = points;
            if (!points.length) continue;
            context.strokeStyle = colors[(index - 1) % colors.length];
            context.lineWidth = 2;
            context.beginPath();
            let hasPoint = false;
            points.forEach((point) => {
                const pointTime = Date.parse(point.timestamp);
                if (
                    !Number.isFinite(pointTime) ||
                    pointTime < windowRange.start ||
                    pointTime > windowRange.end
                ) {
                    return;
                }
                const x =
                    padding.left +
                    ((pointTime - windowRange.start) /
                        (windowRange.end - windowRange.start)) *
                        graphWidth;
                const y =
                    padding.top +
                    ((high - point.value) / (high - low || 1)) * graphHeight;
                if (!hasPoint) context.moveTo(x, y);
                else context.lineTo(x, y);
                hasPoint = true;
            });
            context.stroke();
        }
        canvas.title = zoneChartTooltip(sectionName, trends);
        bindChartHover(
            canvas,
            root.querySelector(`[data-hover-readout="${sectionName}"]`),
            series,
            34,
            windowRange,
        );
    }

    function drawHfHistoryChart(data) {
        const canvas = document.getElementById("cmbf-hf-history-chart");
        const context = canvas.getContext("2d");
        const scale = window.devicePixelRatio || 1;
        const width = canvas.clientWidth;
        const height = canvas.clientHeight;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);

        const legend = document.getElementById("cmbf-hf-history-legend");
        const empty = document.getElementById("cmbf-hf-history-empty");
        const trends = (data && data.hf_trends) || {};
        const trendNames = Array.from(
            { length: zoneCounts.HF },
            (_, index) => `HF.Z${index + 1}PV`,
        );
        const allPoints = trendNames.flatMap((name) => trends[name] || []);
        legend.replaceChildren();

        if (!data || !allPoints.length || data.error_message) {
            empty.hidden = false;
            empty.textContent = data
                ? data.error_message ||
                  "No data available for the selected date and shift."
                : "Loading HF history...";
            canvas.cmbfSeries = {};
            canvas.title = "";
            return;
        }

        empty.hidden = true;
        const parsedStart = Date.parse(data.window && data.window.start);
        const parsedEnd = Date.parse(data.window && data.window.end);
        const times = allPoints
            .map((point) => Date.parse(point.timestamp))
            .filter(Number.isFinite);
        let start = Number.isFinite(parsedStart)
            ? parsedStart
            : times.reduce(
                  (minimum, value) => Math.min(minimum, value),
                  Infinity,
              );
        let end = Number.isFinite(parsedEnd)
            ? parsedEnd
            : times.reduce(
                  (maximum, value) => Math.max(maximum, value),
                  -Infinity,
              );
        if (end <= start) end = start + 1;

        const low =
            Math.floor(
                (allPoints.reduce(
                    (minimum, point) => Math.min(minimum, point.value),
                    0,
                ) -
                    30) /
                    100,
            ) * 100;
        const high =
            Math.ceil(
                (allPoints.reduce(
                    (maximum, point) => Math.max(maximum, point.value),
                    1000,
                ) +
                    30) /
                    100,
            ) * 100;
        const padding = { top: 14, right: 10, bottom: 40, left: 52 };
        const graphWidth = width - padding.left - padding.right;
        const graphHeight = height - padding.top - padding.bottom;

        context.font = "10px Arial";
        context.fillStyle = "#a9bad0";
        context.strokeStyle = "#263b57";
        context.lineWidth = 1;
        for (let step = 0; step <= 4; step += 1) {
            const ratio = step / 4;
            const y = padding.top + graphHeight * ratio;
            context.beginPath();
            context.moveTo(padding.left, y);
            context.lineTo(width - padding.right, y);
            context.stroke();
            context.fillText(
                `${(high - (high - low) * ratio).toFixed(0)}°`,
                3,
                y + 3,
            );
            if (step < 4) {
                const tickTime = start + ((end - start) * step) / 3;
                const label = timeLabel(tickTime);
                const labelWidth = context.measureText(label).width;
                context.fillText(
                    label,
                    padding.left + (graphWidth * step) / 3 - labelWidth / 2,
                    height - 19,
                );
            }
        }
        const endLabel = timeLabel(end);
        context.fillText(
            endLabel,
            width - padding.right - context.measureText(endLabel).width,
            height - 19,
        );

        context.save();
        context.fillStyle = "#c7d5e8";
        context.textAlign = "center";
        context.fillText("Time", padding.left + graphWidth / 2, height - 3);
        context.translate(12, padding.top + graphHeight / 2);
        context.rotate(-Math.PI / 2);
        context.fillText("Temperature (°C)", 0, 0);
        context.restore();

        const series = {};
        trendNames.forEach((name, index) => {
            const points = trends[name] || [];
            series[`Z${index + 1}`] = points;
            if (!points.length) return;

            context.strokeStyle = colors[index % colors.length];
            context.lineWidth = 1.8;
            context.beginPath();
            let hasPoint = false;
            points.forEach((point) => {
                const pointTime = Date.parse(point.timestamp);
                if (
                    !Number.isFinite(pointTime) ||
                    pointTime < start ||
                    pointTime >= end
                ) {
                    return;
                }
                const x =
                    padding.left +
                    ((pointTime - start) / (end - start)) * graphWidth;
                const y =
                    padding.top +
                    ((high - point.value) / (high - low)) * graphHeight;
                if (!hasPoint) context.moveTo(x, y);
                else context.lineTo(x, y);
                hasPoint = true;
            });
            context.stroke();

            const label = document.createElement("span");
            label.textContent = `HF Z${index + 1}`;
            label.classList.add(`cmbf-series-${index}`);
            legend.append(label);
        });

        canvas.title = trendNames
            .map((name, index) => {
                const points = trends[name] || [];
                if (!points.length) return "";
                const latest = points[points.length - 1];
                return `HF Z${index + 1}: ${latest.value}°C · ${formatTimestamp(latest.timestamp)}`;
            })
            .filter(Boolean)
            .join("\n");
        bindChartHover(
            canvas,
            root.querySelector('[data-hover-readout="HF"]'),
            series,
            padding.left,
            { start, end },
        );
    }

    function bindChartHover(canvas, readout, series, leftPadding, windowRange) {
        canvas.cmbfSeries = series;
        canvas.cmbfWindow = windowRange;
        if (canvas.cmbfHoverBound || !readout) return;
        canvas.cmbfHoverBound = true;
        readout.cmbfDefault = readout.textContent;
        canvas.addEventListener("pointermove", (event) => {
            const bounds = canvas.getBoundingClientRect();
            const graphWidth = Math.max(bounds.width - leftPadding - 10, 1);
            const ratio = Math.max(
                0,
                Math.min(
                    (event.clientX - bounds.left - leftPadding) / graphWidth,
                    1,
                ),
            );
            const targetTime =
                canvas.cmbfWindow.start +
                ratio * (canvas.cmbfWindow.end - canvas.cmbfWindow.start);
            const values = Object.entries(canvas.cmbfSeries || {})
                .map(([name, points]) => {
                    if (!points.length) return "";
                    const point = points.reduce((nearest, current) =>
                        Math.abs(Date.parse(current.timestamp) - targetTime) <
                        Math.abs(Date.parse(nearest.timestamp) - targetTime)
                            ? current
                            : nearest,
                    );
                    const time = new Date(point.timestamp).toLocaleTimeString(
                        "en-GB",
                        {
                            timeZone: "Asia/Kolkata",
                        },
                    );
                    return `${name}: ${point.value}°C @ ${time}`;
                })
                .filter(Boolean);
            readout.textContent = values.length
                ? values.join(" · ")
                : "No trend values in selected window.";
            readout.title = values.length
                ? values.join("\n")
                : readout.textContent;
        });
        canvas.addEventListener("pointerleave", () => {
            readout.textContent = readout.cmbfDefault;
            readout.title = "";
        });
    }

    function zoneChartTooltip(sectionName, trends) {
        const lines = [`${sectionName} zone history`];
        for (let index = 1; index <= zoneCounts[sectionName]; index += 1) {
            const points = trends[`${sectionName}.Z${index}PV`] || [];
            points.slice(-8).forEach((point) => {
                lines.push(
                    `Z${index} PV ${point.value}°C · ${formatTimestamp(point.timestamp)}`,
                );
            });
        }
        return lines.join("\n");
    }

    function drawTrendChart(trends, windowRange) {
        const canvas = document.getElementById("cmbf-trend-chart");
        const context = canvas.getContext("2d");
        const scale = window.devicePixelRatio || 1;
        const width = canvas.clientWidth;
        const height = canvas.clientHeight;
        canvas.width = width * scale;
        canvas.height = height * scale;
        context.scale(scale, scale);
        const padding = { top: 12, right: 12, bottom: 22, left: 42 };
        const graphWidth = width - padding.left - padding.right;
        const graphHeight = height - padding.top - padding.bottom;
        const allValues = trendNames.flatMap((name) =>
            (trends[name] || []).map((point) => point.value),
        );
        const low = Math.floor((Math.min(...allValues, 0) - 30) / 100) * 100;
        const high = Math.ceil((Math.max(...allValues, 1000) + 30) / 100) * 100;
        context.font = "10px Arial";
        context.fillStyle = "#a9bad0";
        context.strokeStyle = "#263b57";
        for (let step = 0; step <= 5; step += 1) {
            const y = padding.top + (graphHeight * step) / 5;
            context.beginPath();
            context.moveTo(padding.left, y);
            context.lineTo(width - padding.right, y);
            context.stroke();
            context.fillText(
                String(Math.round(high - ((high - low) * step) / 5)),
                3,
                y + 3,
            );
            const tickTime =
                windowRange.start +
                ((windowRange.end - windowRange.start) * step) / 5;
            context.fillText(
                timeLabel(tickTime),
                padding.left +
                    (graphWidth * step) / 5 -
                    (step === 5 ? 30 : step ? 15 : 0),
                height - 3,
            );
        }
        const legend = document.getElementById("cmbf-trend-legend");
        legend.replaceChildren();
        const series = {};
        trendNames.forEach((name, index) => {
            const points = trends[name] || [];
            series[name] = points;
            if (!points.length) return;
            context.strokeStyle = colors[index % colors.length];
            context.lineWidth = 1.5;
            context.beginPath();
            let hasPoint = false;
            points.forEach((point) => {
                const pointTime = Date.parse(point.timestamp);
                if (
                    !Number.isFinite(pointTime) ||
                    pointTime < windowRange.start ||
                    pointTime > windowRange.end
                ) {
                    return;
                }
                const x =
                    padding.left +
                    ((pointTime - windowRange.start) /
                        (windowRange.end - windowRange.start)) *
                        graphWidth;
                const y =
                    padding.top +
                    ((high - point.value) / (high - low || 1)) * graphHeight;
                if (!hasPoint) context.moveTo(x, y);
                else context.lineTo(x, y);
                hasPoint = true;
            });
            context.stroke();
            const label = document.createElement("span");
            label.textContent = name.replace(".Z", " Z");
            label.classList.add(`cmbf-series-${index}`);
            legend.append(label);
        });
        canvas.title = trendNames
            .map((name) => {
                const points = trends[name] || [];
                return points.length
                    ? `${name}: ${points[points.length - 1].value}°C · ${formatTimestamp(points[points.length - 1].timestamp)}`
                    : "";
            })
            .filter(Boolean)
            .join("\n");
        bindChartHover(
            canvas,
            root.querySelector('[data-hover-readout="all"]'),
            series,
            padding.left,
            windowRange,
        );
    }

    function renderSections(data) {
        const sections = data.sections || {};
        root.querySelectorAll("[data-section]").forEach((panel) => {
            const name = panel.dataset.section;
            const section = sections[name] || {};
            const tags = section.tags || {};
            const freshness = sectionFreshness(section, data);
            const status = panel.querySelector(".cmbf-status");
            setText(status, freshness);
            status.classList.toggle(
                "is-stale",
                freshness === "Stale" ||
                    freshness === "Missing" ||
                    freshness === "Latest",
            );
            const sectionStamp = formatTimestamp(section.timestamp_ist);
            panel.title = `${name} · ${sectionStamp}\n${Object.entries(tags)
                .map(([tag, value]) => `${tag}: ${displayValue(value)}`)
                .join("\n")}`;
            setText(
                panel.querySelector(".cmbf-stamp"),
                section.date && section.time
                    ? `${section.date} ${section.time} (IST)`
                    : "No data",
            );

            panel
                .querySelectorAll("[data-tag]:not([data-source])")
                .forEach((element) => {
                    if (
                        element.dataset.source &&
                        element.dataset.source !== name
                    )
                        return;
                    const value = tags[element.dataset.tag];
                    setText(element.querySelector("strong") || element, value);
                    element.title = `${element.dataset.tag}: ${displayValue(value)} · ${sectionStamp}`;
                    const bar = element.querySelector("i b");
                    if (bar) {
                        const ratio = Math.min(
                            Math.max(Number(value) / 1000 || 0, 0),
                            1,
                        );
                        for (let fill = 0; fill <= 10; fill += 1) {
                            bar.classList.remove(`cmbf-fill-${fill}`);
                        }
                        bar.classList.add(
                            `cmbf-fill-${Math.round(ratio * 10)}`,
                        );
                    }
                });
            panel.querySelectorAll("[data-gauge]").forEach((gauge) => {
                if (gauge.dataset.source && gauge.dataset.source !== name)
                    return;
                const value = tags[gauge.dataset.gauge];
                setText(gauge.querySelector("strong"), value);
                gauge.title = `${gauge.dataset.gauge}: ${displayValue(value)} · ${sectionStamp}`;
                drawGauge(
                    gauge.querySelector("canvas"),
                    value,
                    Number(gauge.dataset.max),
                );
            });
            panel
                .querySelectorAll("[data-setpoint]")
                .forEach((element) =>
                    setText(element, tags[element.dataset.setpoint]),
                );

            const zones = panel.querySelector(`[data-zones="${name}"]`);
            if (zones) {
                zones.replaceChildren();
                for (let index = 1; index <= zoneCounts[name]; index += 1) {
                    const pv = tags[`Z${index}PV`];
                    const sv = tags[`Z${index}SV`];
                    const zone = document.createElement("div");
                    zone.textContent = `Z${index}  ${displayValue(pv)}°/${displayValue(sv)}°C`;
                    zone.title = `Z${index} PV: ${displayValue(pv)}°C · SV: ${displayValue(sv)}°C · ${sectionStamp}`;
                    zones.append(zone);
                }
            }
            panel
                .querySelectorAll("[data-tag][data-source]")
                .forEach((element) => {
                    const value = tags[element.dataset.tag];
                    setText(element.querySelector("b") || element, value);
                    element.title = `${element.dataset.tag}: ${displayValue(value)} · ${sectionStamp}`;
                });
        });
    }

    function renderSummary(data) {
        const summary = document.getElementById("cmbf-summary");
        const updates = document.getElementById("cmbf-updates");
        const sections = data.sections || {};
        summary.replaceChildren();
        updates.replaceChildren();
        const entries = Object.entries(sections).sort(
            ([, first], [, second]) =>
                Date.parse(second.timestamp_ist || 0) -
                Date.parse(first.timestamp_ist || 0),
        );
        if (!entries.length) {
            const empty = document.createElement("div");
            empty.textContent = data.filtered
                ? "No data available for the selected date and shift."
                : "No data for selected furnace and time.";
            summary.append(empty.cloneNode(true));
            updates.append(empty);
        }
        entries.forEach(([name, section]) => {
            const freshness = sectionFreshness(section, data);
            const row = document.createElement("div");
            const time = section.time || "--:--";
            const label = document.createElement("b");
            label.textContent = name;
            const stamp = document.createElement("span");
            stamp.textContent = `${section.date || "--"} ${time}`;
            row.append(label, stamp);
            const status = document.createElement("em");
            status.textContent = freshness;
            status.classList.toggle(
                "is-stale",
                freshness === "Stale" ||
                    freshness === "Missing" ||
                    freshness === "Latest",
            );
            row.append(status);
            row.title = Object.entries(section.tags || {})
                .map(([tag, value]) => `${tag}: ${displayValue(value)}`)
                .join("\n");
            summary.append(row);

            const update = document.createElement("div");
            const tagSummary = Object.entries(section.tags || {})
                .map(([tag, value]) => `${tag} ${displayValue(value)}`)
                .join(" · ");
            update.textContent = `${time} · ${name} · ${tagSummary || "No tag values"}`;
            update.title = `${name} · ${formatTimestamp(section.timestamp_ist)}\n${tagSummary}`;
            updates.append(update);
        });
    }

    function render(data) {
        latestData = data;
        updateShiftOptions(data);
        setText(document.getElementById("cmbf-server"), data.server);
        setText(
            document.getElementById("cmbf-last-message"),
            formatTimestamp(data.timestamp_ist),
        );
        setText(
            document.getElementById("cmbf-furnace-label"),
            `CMBF-${data.machine || "1"}`,
        );
        setText(
            document.getElementById("cmbf-topic"),
            data.topic || `annur/furnace/cmbf${data.machine || "1"}`,
        );
        renderSections(data);
        renderSummary(data);
        const windowRange = chartWindow(data, data.trends || {});
        Object.keys(zoneCounts)
            .filter((name) => name !== "HF")
            .forEach((name) => {
                drawZoneChart(
                    root.querySelector(`[data-chart="${name}"]`),
                    name,
                    data.trends || {},
                    windowRange,
                );
            });
        drawHfHistoryChart({
            hf_trends: data.trends || {},
            window: data.window,
        });
        drawTrendChart(data.trends || {}, windowRange);
        const live = document.getElementById("cmbf-live");
        const lastMessageTime = Date.parse(data.timestamp_ist || "");
        const isLive =
            Number.isFinite(lastMessageTime) &&
            Date.now() - lastMessageTime < 5 * 60 * 1000;
        live.textContent = data.snapshot_outside_window
            ? "LATEST"
            : isLive
              ? "LIVE"
              : data.filtered
                ? Object.keys(data.sections || {}).length
                    ? "HISTORY"
                    : "NO DATA"
                : "STALE";
        live.classList.toggle(
            "is-error",
            data.snapshot_outside_window || (!isLive && !data.filtered),
        );
        const filterStatus = document.getElementById("cmbf-filter-status");
        const hasSections = Object.keys(data.sections || {}).length > 0;
        filterStatus.textContent = !hasSections
            ? data.filtered
                ? "No data available for the selected date and shift."
                : "No CMBF records found for selected topic."
            : data.filtered
              ? "Date / shift filter applied"
              : "Live data · auto refresh 5 sec";
        filterStatus.classList.remove("is-error");
    }

    function updateShiftOptions(data) {
        const select = document.getElementById("cmbf-shift");
        const selected = select.value;
        const options = data.shift_options || [];
        if (options.length) {
            select.replaceChildren(
                ...options.map((shift) => {
                    const option = document.createElement("option");
                    option.value = shift.value;
                    option.textContent = `${shift.name} · ${timeLabel(Date.parse(shift.start))}–${timeLabel(Date.parse(shift.end))}`;
                    return option;
                }),
            );
            if (options.some((shift) => shift.value === selected)) {
                select.value = selected;
            }
        }
        if (initializedShift || filtersTouched || !options.length) return;
        const currentShift = data.current_shift;
        if (currentShift) {
            initializedShift = true;
            const dateInput = document.getElementById("cmbf-date");
            if (
                dateInput.value !== currentShift.date ||
                select.value !== currentShift.value
            ) {
                dateInput.value = currentShift.date;
                select.value = currentShift.value;
                reloadAfterLoad = true;
            }
            return;
        }

        const today = new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Kolkata",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
        }).format(new Date());
        if (document.getElementById("cmbf-date").value !== today) return;
        initializedShift = true;
        const now = Date.now();
        const matchingShift = options.find(
            (shift) =>
                Date.parse(shift.start) <= now && now < Date.parse(shift.end),
        );
        if (matchingShift && select.value !== matchingShift.value) {
            select.value = matchingShift.value;
            reloadAfterLoad = true;
        }
    }

    async function load() {
        if (loading) return;
        loading = true;
        try {
            const params = new URLSearchParams({
                machine: document.getElementById("cmbf-machine").value,
                date: document.getElementById("cmbf-date").value,
                shift: document.getElementById("cmbf-shift").value,
            });
            if (document.getElementById("cmbf-full-day").checked) {
                params.set("full_day", "1");
            }
            const response = await fetch(`${apiUrl}?${params}`, {
                credentials: "same-origin",
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            render(await response.json());
        } catch (error) {
            const live = document.getElementById("cmbf-live");
            live.textContent = "DATA ERROR";
            live.classList.add("is-error");
            const filterStatus = document.getElementById("cmbf-filter-status");
            filterStatus.textContent = error.message || "Data unavailable";
            filterStatus.classList.add("is-error");
            if (!latestData) {
                root.querySelectorAll(".cmbf-stamp").forEach((stamp) => {
                    stamp.textContent = "Data unavailable";
                });
            }
        } finally {
            loading = false;
            if (reloadAfterLoad) {
                reloadAfterLoad = false;
                load();
            }
        }
    }

    const form = document.getElementById("cmbf-filters");
    const nowText = new Intl.DateTimeFormat("en-CA", {
        timeZone: "Asia/Kolkata",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
    }).format(new Date());
    document.getElementById("cmbf-date").value = nowText;
    document.getElementById("cmbf-shift").value = "1";
    ["cmbf-date", "cmbf-shift", "cmbf-full-day"].forEach((id) => {
        document.getElementById(id).addEventListener("change", () => {
            filtersTouched = true;
        });
    });
    document.getElementById("cmbf-machine").addEventListener("change", () => {
        filtersTouched = true;
        load();
    });
    document
        .getElementById("cmbf-full-day")
        .addEventListener("change", (event) => {
            document.getElementById("cmbf-shift").disabled =
                event.target.checked;
        });
    form.addEventListener("submit", (event) => {
        event.preventDefault();
        filtersTouched = true;
        load();
    });
    load();
    window.setInterval(() => {
        const currentDate = new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Kolkata",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
        }).format(new Date());
        const now = Date.now();
        const windowStart = Date.parse(latestData?.window?.start || "");
        const windowEnd = Date.parse(latestData?.window?.end || "");
        if (
            document.getElementById("cmbf-date").value === currentDate &&
            Number.isFinite(windowStart) &&
            Number.isFinite(windowEnd) &&
            now >= windowStart &&
            now < windowEnd
        ) {
            load();
        }
    }, 5000);
    window.addEventListener("resize", () => {
        if (latestData) render(latestData);
    });
});
