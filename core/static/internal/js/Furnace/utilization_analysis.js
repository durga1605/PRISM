const monthLabelMap = {
        "2026-01": "January 2026",
        "2026-02": "February 2026",
        "2026-03": "March 2026"
    };

    const dayNames = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    const machines = ["SQF-01", "SQF-02", "SQF-03", "SQF-04", "SQF-05"];
    let activeMachine = "SQF-01";

    const utilizationDB = {
        "SQF-01": {
            "2026-02": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 16.38, 15.28, 93.61, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-01": [24.1, 18.2, 0, 0, 0, 34.2, 0, 0, 0, 0, 29.1, 0, 18.8, 9.2, 0, 0, 0, 0, 0, 0, 0, 13.1, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-03": [0, 0, 7.2, 0, 0, 0, 0, 11.4, 0, 0, 0, 0, 6.8, 0, 0, 0, 0, 12.4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        },
        "SQF-02": {
            "2026-02": [10.5, 0, 0, 0, 0, 17.2, 0, 0, 0, 0, 0, 12.1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-01": [18.2, 19.3, 16.2, 0, 0, 0, 11.7, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-03": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        },
        "SQF-03": {
            "2026-02": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 9.3, 8.2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-01": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-03": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        },
        "SQF-04": {
            "2026-02": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-01": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-03": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        },
        "SQF-05": {
            "2026-02": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-01": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            "2026-03": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        }
    };

    function getColor(util) {
        if (util === null || util === undefined) return "#f1f5f9";
        if (util === 0) return "#edf2f7";
        if (util <= 20) return "#d6eef6";
        if (util <= 40) return "#b6e4f2";
        if (util <= 60) return "#7dc8de";
        if (util <= 80) return "#379dc0";
        return "#0d5f7f";
    }

    function buildMachineTabs() {
        const tabs = document.getElementById("machineTabs");
        tabs.innerHTML = "";
        machines.forEach((name) => {
            const btn = document.createElement("button");
            btn.className = `machine-pill ${name === activeMachine ? "active" : ""}`;
            btn.type = "button";
            btn.textContent = name;
            btn.addEventListener("click", () => {
                activeMachine = name;
                buildMachineTabs();
                renderCalendar();
                renderComparison();
            });
            tabs.appendChild(btn);
        });
    }

    function renderCalendar() {
        const monthKey = document.getElementById("monthSelect").value;
        const data = utilizationDB[activeMachine][monthKey] || [];
        const [year, month] = monthKey.split("-").map((x) => parseInt(x, 10));
        const daysInMonth = new Date(year, month, 0).getDate();

        document.getElementById("activeMachineLabel").textContent = activeMachine;
        document.getElementById("subTitleMonth").textContent = monthLabelMap[monthKey];

        let activeDays = 0;
        let total = 0;
        data.forEach((value) => {
            if (value > 0) {
                activeDays += 1;
                total += value;
            }
        });
        const avg = daysInMonth ? (total / daysInMonth).toFixed(2) : "0.00";
        const downDays = Math.max(daysInMonth - activeDays, 0);
        document.getElementById("machineMonthMeta").textContent =
            `${monthLabelMap[monthKey]} | Avg ${avg}% | Active ${activeDays} | Downtime ${downDays}`;

        const grid = document.getElementById("calendarGrid");
        grid.innerHTML = "";

        for (let day = 1; day <= daysInMonth; day += 1) {
            const dayDate = new Date(year, month - 1, day);
            const value = Number(data[day - 1] || 0);

            const cell = document.createElement("div");
            cell.className = "day-card";

            const title = document.createElement("div");
            title.className = "day-title";
            title.textContent = dayNames[dayDate.getDay()];

            const num = document.createElement("div");
            num.className = "day-num";
            num.textContent = day;

            const util = document.createElement("div");
            util.className = "day-util";
            util.style.backgroundColor = getColor(value);
            util.textContent = `${value.toFixed(0)}%`;
            util.style.color = value >= 61 ? "#ffffff" : "#1f2937";

            cell.appendChild(title);
            cell.appendChild(num);
            cell.appendChild(util);
            grid.appendChild(cell);
        }
    }

    function calcMetrics(machine, monthKey) {
        const arr = utilizationDB[machine][monthKey] || [];
        const [year, month] = monthKey.split("-").map((x) => parseInt(x, 10));
        const daysInMonth = new Date(year, month, 0).getDate();
        const totalUtil = arr.reduce((sum, value) => sum + Number(value || 0), 0);
        const avgUtil = daysInMonth ? totalUtil / daysInMonth : 0;
        const utilizedDays = arr.filter((value) => Number(value) > 0).length;
        const activeDays = utilizedDays;
        const downtimeDays = Math.max(daysInMonth - activeDays, 0);
        const totalHours = (totalUtil / 100) * 24;
        return { avgUtil, totalHours, activeDays, downtimeDays };
    }

    function formatDiff(current, previous, suffix) {
        const diff = current - previous;
        const sign = diff > 0 ? "+" : "";
        return `${sign}${diff.toFixed(2)}${suffix}`;
    }

    function renderComparison() {
        const firstMonth = document.getElementById("firstMonth").value;
        const secondMonth = document.getElementById("secondMonth").value;
        const firstMachine = document.getElementById("firstMachine").value || activeMachine;
        const secondMachine = document.getElementById("secondMachine").value || activeMachine;

        const left = calcMetrics(firstMachine, firstMonth);
        const right = calcMetrics(secondMachine, secondMonth);

        document.getElementById("leftMetricHeader").textContent = `${monthLabelMap[firstMonth]} / ${firstMachine}`;
        document.getElementById("rightMetricHeader").textContent = `${monthLabelMap[secondMonth]} / ${secondMachine}`;

        const rows = [
            {
                metric: "Avg Utilization %",
                left: `${left.avgUtil.toFixed(2)}%`,
                right: `${right.avgUtil.toFixed(2)}%`,
                diff: formatDiff(right.avgUtil, left.avgUtil, "%")
            },
            {
                metric: "Total Utilized Hours",
                left: `${left.totalHours.toFixed(2)}`,
                right: `${right.totalHours.toFixed(2)}`,
                diff: formatDiff(right.totalHours, left.totalHours, "")
            },
            {
                metric: "Active Days",
                left: left.activeDays,
                right: right.activeDays,
                diff: `${right.activeDays - left.activeDays > 0 ? "+" : ""}${right.activeDays - left.activeDays}`
            },
            {
                metric: "Downtime Days",
                left: left.downtimeDays,
                right: right.downtimeDays,
                diff: `${right.downtimeDays - left.downtimeDays > 0 ? "+" : ""}${right.downtimeDays - left.downtimeDays}`
            }
        ];

        const body = document.getElementById("comparisonBody");
        body.innerHTML = rows
            .map((row) => `
                <tr>
                    <td>${row.metric}</td>
                    <td>${row.left}</td>
                    <td>${row.right}</td>
                    <td class="positive-diff">${row.diff}</td>
                </tr>
            `)
            .join("");
    }

    function seedMachineSelects() {
        const firstMachine = document.getElementById("firstMachine");
        const secondMachine = document.getElementById("secondMachine");
        firstMachine.innerHTML = "";
        secondMachine.innerHTML = "";
        machines.forEach((name) => {
            firstMachine.add(new Option(name, name));
            secondMachine.add(new Option(name, name));
        });
        firstMachine.value = activeMachine;
        secondMachine.value = activeMachine;
    }

    function wireEvents() {
        document.getElementById("monthSelect").addEventListener("change", renderCalendar);
        ["firstMonth", "secondMonth", "firstMachine", "secondMachine"].forEach((id) => {
            document.getElementById(id).addEventListener("change", renderComparison);
        });
    }

    document.addEventListener("DOMContentLoaded", () => {
        buildMachineTabs();
        seedMachineSelects();
        renderCalendar();
        renderComparison();
        wireEvents();
    });