# pylint:disable=C0301
"""Package/module `tools.wire_planning_master_template`."""

from pathlib import Path

p = Path(r"C:\IT repos\PRISM\core\templates\Productionplanning\planningMaster.html")
html = p.read_text(encoding="utf-8")
marker = "</script>\n\n<script>"
i = html.find(marker)
if i < 0:
    raise SystemExit("marker not found")
start = i + len("</script>\n\n")
end = html.find("</script>", start)
if end < 0:
    raise SystemExit("end not found")
end += len("</script>")
replacement = """<div id="planning-master-meta" class="d-none"
    data-url-get-machine-names="{% url 'get_machine_names' %}"
    data-url-get-machine-status-tpl="{% url 'get_machine_status' 'PLACEHOLDER' %}"
    data-url-check-planning-month-upload="{% url 'check_planning_month_upload' %}"
    data-url-upload-planning-file="{% url 'upload_planning_file' %}"
    data-url-get-filter-options="{% url 'get_filter_options' %}"
    data-url-get-planning-filter="{% url 'get_planning_filter' %}"
    data-url-get-planning-data-tpl="{% url 'get_planning_data' 'PLACEHOLDER' %}"
    data-url-update-planning-row="{% url 'update_planning_row' %}"
    data-url-delete-planning-data="{% url 'delete_planning_data' %}"
    data-url-get-machines-from-pms="{% url 'get_machines_from_pms' %}"
    data-url-get-today-planned-parts="{% url 'get_today_planned_parts' %}"
    data-url-get-daily-plan-entries="{% url 'get_daily_plan_entries' %}"
    data-url-update-daily-plan-machine="{% url 'update_daily_plan_machine' %}"
    data-url-daily-plan-machine-edit-history="{% url 'daily_plan_machine_edit_history' %}"
    data-url-save-daily-plan="{% url 'save_daily_plan' %}"
    data-url-get-machines-for-part="{% url 'get_machines_for_part' %}"
></div>
<script src="{% static 'internal/js/Productionplanning/planningMaster.js' %}"></script>"""
new_html = html[:start] + replacement + html[end:]
p.write_text(new_html, encoding="utf-8")
print("done", len(html), "->", len(new_html))
