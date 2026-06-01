# pylint:disable=C0301
"""One-off: extract planningMaster.html inline script and replace {% url %} with PM.* dataset reads."""

from pathlib import Path

HTML = Path(r"C:\IT repos\PRISM\core\templates\Productionplanning\planningMaster.html")
OUT = Path(
    r"C:\IT repos\PRISM\core\static\internal\js\Productionplanning\planningMaster.js"
)

html = HTML.read_text(encoding="utf-8")
needle = "let currentPlanningData = [];"
pos = html.find(needle)
if pos < 0:
    raise SystemExit("needle not found")
start = html.rfind("<script>", 0, pos)
end = html.find("</script>", pos)
if start < 0 or end < 0:
    raise SystemExit("script bounds")
body = html[start + len("<script>") : end].strip()

pre = r"""const PM = (() => {
  const d = document.getElementById("planning-master-meta")?.dataset || {};
  return {
    getMachineNames: d.urlGetMachineNames || "",
    getMachineStatusTpl: d.urlGetMachineStatusTpl || "",
    checkPlanningMonthUpload: d.urlCheckPlanningMonthUpload || "",
    uploadPlanningFile: d.urlUploadPlanningFile || "",
    getFilterOptions: d.urlGetFilterOptions || "",
    getPlanningFilter: d.urlGetPlanningFilter || "",
    getPlanningDataTpl: d.urlGetPlanningDataTpl || "",
    updatePlanningRow: d.urlUpdatePlanningRow || "",
    deletePlanningData: d.urlDeletePlanningData || "",
    getMachinesFromPms: d.urlGetMachinesFromPms || "",
    getTodayPlannedParts: d.urlGetTodayPlannedParts || "",
    getDailyPlanEntries: d.urlGetDailyPlanEntries || "",
    updateDailyPlanMachine: d.urlUpdateDailyPlanMachine || "",
    dailyPlanMachineEditHistory: d.urlDailyPlanMachineEditHistory || "",
    saveDailyPlan: d.urlSaveDailyPlan || "",
    getMachinesForPart: d.urlGetMachinesForPart || "",
  };
})();

"""

repls = [
    ("fetch('{% url \"get_machine_names\" %}')", "fetch(PM.getMachineNames)"),
    (
        '`{% url "get_machine_status" "PLACEHOLDER" %}`.replace(\'PLACEHOLDER\', encodeURIComponent(machineName))',
        "PM.getMachineStatusTpl.replace('PLACEHOLDER', encodeURIComponent(machineName))",
    ),
    (
        '`{% url "check_planning_month_upload" %}?',
        "`${PM.checkPlanningMonthUpload}?",
    ),
    ("fetch('{% url \"upload_planning_file\" %}')", "fetch(PM.uploadPlanningFile)"),
    ("let url = '{% url \"get_filter_options\" %}';", "let url = PM.getFilterOptions;"),
    (
        "let url = '{% url \"get_planning_filter\" %}';",
        "let url = PM.getPlanningFilter;",
    ),
    (
        'const response = await fetch(`{% url "get_planning_data" "PLACEHOLDER" %}`.replace(\'PLACEHOLDER\', planningId));',
        "const response = await fetch(PM.getPlanningDataTpl.replace('PLACEHOLDER', planningId));",
    ),
    (
        "const response = await fetch('{% url \"update_planning_row\" %}')",
        "const response = await fetch(PM.updatePlanningRow)",
    ),
    (
        'const response = await fetch(`{% url "get_planning_data" "PLACEHOLDER" %}`.replace(\'PLACEHOLDER\', id));',
        "const response = await fetch(PM.getPlanningDataTpl.replace('PLACEHOLDER', id));",
    ),
    (
        "const response = await fetch('{% url \"delete_planning_data\" %}')",
        "const response = await fetch(PM.deletePlanningData)",
    ),
    (
        "const response = await fetch('{% url \"get_machines_from_pms\" %}')",
        "const response = await fetch(PM.getMachinesFromPms)",
    ),
    (
        "const url = '{% url \"get_today_planned_parts\" %}?date=' + date;",
        "const url = PM.getTodayPlannedParts + '?date=' + date;",
    ),
    (
        "let url = '{% url \"get_daily_plan_entries\" %}';",
        "let url = PM.getDailyPlanEntries;",
    ),
    (
        "const response = await fetch('{% url \"update_daily_plan_machine\" %}')",
        "const response = await fetch(PM.updateDailyPlanMachine)",
    ),
    (
        'const response = await fetch(`{% url "daily_plan_machine_edit_history" %}?',
        "const response = await fetch(`${PM.dailyPlanMachineEditHistory}?",
    ),
    (
        "const response = await fetch('{% url \"save_daily_plan\" %}')",
        "const response = await fetch(PM.saveDailyPlan)",
    ),
    (
        "let url = '{% url \"get_today_planned_parts\" %}';",
        "let url = PM.getTodayPlannedParts;",
    ),
    (
        "const response = await fetch(`{% url 'get_machines_for_part' %}?part_no=",
        "const response = await fetch(`${PM.getMachinesForPart}?part_no=",
    ),
    ("fetch('/delete-planning-data/',", "fetch(PM.deletePlanningData,"),
]

for old, new in repls:
    if old not in body:
        print("MISSING:", repr(old)[:80])
    body = body.replace(old, new)

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(pre + body, encoding="utf-8")
print("wrote", OUT, "chars", len(pre + body))
