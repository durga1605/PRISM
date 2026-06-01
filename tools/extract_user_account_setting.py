"""Package/module `tools.extract_user_account_setting`."""

from pathlib import Path

p = Path(r"C:\IT repos\PRISM\core\templates\dashboard\app\user-account-setting.html")
out = Path(r"C:\IT repos\PRISM\core\static\internal\js\dashboard\user_account_setting.js")
text = p.read_text(encoding="utf-8")
start = text.index("<script>\n    let processCount = 0;")
start += len("<script>\n")
end = text.index("</script>", start)
body = text[start:end].rstrip()
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(body + "\n", encoding="utf-8")
print("wrote", out, len(body))
