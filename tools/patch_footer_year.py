"""Package/module `tools.patch_footer_year`."""

from pathlib import Path

root = Path(r"C:\IT repos\PRISM\core\templates\dashboard")
old = "<script>document.write(new Date().getFullYear())</script>"
new = "{% now 'Y' %}"
for p in root.rglob("*.html"):
    t = p.read_text(encoding="utf-8")
    if old not in t:
        continue
    p.write_text(t.replace(old, new), encoding="utf-8")
    print("patched", p.relative_to(root))
