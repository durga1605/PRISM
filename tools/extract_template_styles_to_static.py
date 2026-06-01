"""
Extract pure <style>...</style> blocks from Django HTML templates into
core/static/internal/css/... and replace with {% static %} link.

Skips files/blocks containing {% or {{ (needs manual handling).
Run from repo root: python tools/extract_template_styles_to_static.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "core" / "templates"
CSS_ROOT = ROOT / "core" / "static" / "internal" / "css"

STYLE_RE = re.compile(
    r"<style\b[^>]*>(.*?)</style>",
    re.IGNORECASE | re.DOTALL,
)


def rel_template_path(html_path: Path) -> str:
    """Rel Template Path."""
    rel = html_path.relative_to(TEMPLATES).as_posix()
    return rel


def css_output_path(html_path: Path) -> Path:
    """Css Output Path."""
    rel = html_path.relative_to(TEMPLATES)
    return CSS_ROOT / rel.with_suffix(".css")


def ensure_load_static(content: str) -> str:
    """Ensure Load Static."""
    if re.search(r"{%\s*load\s+static\s*%}", content):
        return content
    # Insert after first {% extends ... %} if present, else at very beginning
    m = re.match(r"^(\s*{%\s*extends\s+[^%]+%}\s*\n)", content)
    if m:
        return m.group(1) + "{% load static %}\n" + content[m.end() :]
    return "{% load static %}\n" + content


def insert_link_after_load(content: str, static_css: str) -> str:
    """Insert Link After Load."""
    link = (
        '<link rel="stylesheet" href="{% static \''
        + static_css
        + '\' %}">\n'
    )
    m = re.search(r"({%\s*load\s+static\s*%}\s*\n)", content)
    if m:
        pos = m.end()
        # Avoid duplicate link
        if static_css in content:
            return content
        return content[:pos] + link + content[pos:]
    # Fallback: after first line
    lines = content.split("\n", 1)
    if len(lines) == 1:
        return content + "\n" + link
    return lines[0] + "\n" + link + lines[1]


def process_file(html_path: Path) -> tuple[bool, str]:
    """Process File."""
    text = html_path.read_text(encoding="utf-8")
    if "<style" not in text.lower():
        return False, "no style tag"

    matches = list(STYLE_RE.finditer(text))
    if not matches:
        return False, "no regex match"

    combined_css_parts: list[str] = []
    for i, m in enumerate(matches, 1):
        inner = m.group(1).strip()
        if not inner:
            continue
        combined_css_parts.append(f"/* --- style block {i} (from template) --- */\n{inner}\n")

    if not combined_css_parts:
        return False, "empty style blocks"

    combined = "\n".join(combined_css_parts)
    if "{%" in combined or "{{" in combined:
        return False, "skip: django syntax inside style"

    css_path = css_output_path(html_path)
    css_path.parent.mkdir(parents=True, exist_ok=True)
    static_key = css_path.relative_to(ROOT / "core" / "static").as_posix()

    new_text = STYLE_RE.sub("", text)
    new_text = re.sub(r"\n{3,}", "\n\n", new_text)

    new_text = ensure_load_static(new_text)
    new_text = insert_link_after_load(new_text, static_key)

    css_path.write_text(combined.strip() + "\n", encoding="utf-8")
    html_path.write_text(new_text, encoding="utf-8")
    return True, static_key


def main() -> int:
    """Main."""
    if not TEMPLATES.is_dir():
        print("templates dir missing", file=sys.stderr)
        return 1

    done = 0
    skipped: list[tuple[str, str]] = []
    for html_path in sorted(TEMPLATES.rglob("*.html")):
        try:
            ok, msg = process_file(html_path)
            if ok:
                done += 1
                print("OK", rel_template_path(html_path), "->", msg)
            elif msg not in ("no style tag", "no regex match", "empty style blocks"):
                skipped.append((rel_template_path(html_path), msg))
        except Exception as e:
            skipped.append((rel_template_path(html_path), str(e)))

    print(f"\nExtracted: {done} files")
    if skipped:
        print("\nSkipped / errors:")
        for p, m in skipped:
            print(f"  {p}: {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
