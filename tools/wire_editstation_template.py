"""Package/module `tools.wire_editstation_template`."""

from pathlib import Path

p = Path(r"C:\IT repos\PRISM\core\templates\Cell\editstation.html")
text = p.read_text(encoding="utf-8")
needle = """<input type="hidden" id="getProcessMachineDataURL" value="{% url 'getProcessMachineDataURL' %}">

"""
if needle not in text:
    raise SystemExit("needle not found")
insert = """<input type="hidden" id="getProcessMachineDataURL" value="{% url 'getProcessMachineDataURL' %}">
<div id="edit-station-meta" class="d-none" data-url-update-process="{% url 'update_process' partno_id %}"></div>

"""
text = text.replace(needle, insert, 1)
start = text.find("<script>\n// Function to update serial numbers")
if start < 0:
    raise SystemExit("script start not found")
end = text.find("</script>", start)
if end < 0:
    raise SystemExit("script end not found")
end += len("</script>")
replacement = """<script src="{% static 'internal/js/Cell/editstation.js' %}"></script>"""
text = text[:start] + replacement + text[end:]
p.write_text(text, encoding="utf-8")
print("wired editstation.html")
