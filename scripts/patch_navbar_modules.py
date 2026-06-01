"""One-off script to wrap top-level navbar items with module visibility checks."""

from pathlib import Path

PATTERNS = [
    ("project", "#menu-project"),
    ("dashboard", "#menu-dashboard"),
    ("production_planning", 'href="#menu-plan"'),
    ("downtime", "#menu-planning"),
    ("settings", "#menu-settings"),
    ("machine", "#menu-machine"),
    ("cell_master", "#menu-cell"),
    ("costing", "#menu-costing"),
    ("tool_management", 'href="#menu-tool"'),
    ("tool_calibration", "#tool_calib"),
    ("device_status", "url 'devices'"),
    ("report", "#menu-oee"),
    ("quality", "#menu-quality"),
    ("traceability", "#menu-trace"),
    ("packing", "#menu-packing"),
    ("final_assembly", "#menu-finalass"),
    ("furnace", "#menu-furnace"),
    ("email", "url 'email'"),
]


def main():
    """Patch navbar.html with per-module visibility wrappers."""
    path = Path(__file__).resolve().parents[1] / "core/templates/layouts/navbar.html"
    text = path.read_text(encoding="utf-8")

    if "{% load nav_tags %}" not in text:
        text = text.replace(
            "{% load static %}\n",
            "{% load static %}\n{% load nav_tags %}\n",
            1,
        )

    lines = text.splitlines(keepends=True)
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        matched = None
        if '<li class="nav-item">' in line and i + 1 < len(lines):
            chunk = "".join(lines[i : i + 8])
            for key, pat in PATTERNS:
                if pat in chunk:
                    matched = key
                    break
        if matched:
            indent = line[: len(line) - len(line.lstrip())]
            out.append(
                f"{indent}{{% if is_nav_admin or nav_modules_enabled.{matched} %}}\n"
            )
            depth = 0
            while i < len(lines):
                l = lines[i]
                out.append(l)
                depth += l.count("<li")
                depth -= l.count("</li>")
                i += 1
                if depth <= 0 and "</li>" in l:
                    break
            out.append(f"{indent}{{% endif %}}\n")
            continue
        out.append(line)
        i += 1

    path.write_text("".join(out), encoding="utf-8")
    print(f"Patched {path}")


if __name__ == "__main__":
    main()

