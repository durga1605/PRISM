# pylint:disable=C0301
"""Package/module `tools.extract_editstation_js`."""

from pathlib import Path

html_path = Path(r"C:\IT repos\PRISM\core\templates\Cell\editstation.html")
out_path = Path(r"C:\IT repos\PRISM\core\static\internal\js\Cell\editstation.js")
text = html_path.read_text(encoding="utf-8")
start = text.index("<script>\n// Function to update serial numbers")
start += len("<script>\n")
end = text.index("</script>", start)
body = text[start:end].strip()
body = body.replace(
    "                    url: `/update_process/${partno_id}/`,",
    "                    url: document.getElementById('edit-station-meta').dataset.urlUpdateProcess,",
)
body = body.replace(
    '        const partno_id = $("#partno_id").val();\n        const controlplanno',
    "        const controlplanno",
)
out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(body, encoding="utf-8")
print("wrote", out_path, len(body))
