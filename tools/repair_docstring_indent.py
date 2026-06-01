#!/usr/bin/env python3
"""Repair docstrings inserted at column 0 by fix_pylint_docstrings.py."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGETS = [ROOT / "core", ROOT / "PMS", ROOT / "scripts", ROOT / "tools"]

CONTROL = re.compile(r"^\s*(if |elif |else:|for |while |try:|except\b|with )")


def _docstring_line(line: str) -> bool:
    """Docstring Line."""
    s = line.lstrip()
    return s.startswith('"""') or s.startswith("'''")


def _context_before(lines: list[str], idx: int) -> str:
    """Return 'defclass', 'control', or 'other' for the block opened at idx."""
    j = idx
    while j >= 0:
        raw = lines[j]
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith("@"):
            j -= 1
            continue
        if s.startswith(("def ", "async def ", "class ")):
            return "defclass"
        if CONTROL.match(raw):
            return "control"
        if _ends_signature(s) and _signature_opens_def(lines, j):
            return "defclass"
        return "other"
    return "other"


def _ends_signature(s: str) -> bool:
    """Ends Signature."""
    return s.endswith(":") and (")" in s or "(" in s or s.startswith(("def ", "async def ", "class ")))


def _signature_opens_def(lines: list[str], end_idx: int) -> bool:
    """Signature Opens Def."""
    j = end_idx
    while j >= 0:
        s = lines[j].strip()
        if s.startswith(("def ", "async def ", "class ")):
            return True
        if s and not s.startswith("#") and not s.startswith("@") and "(" not in s and ")" not in s:
            if not s.startswith(("def ", "async def ", "class ")):
                return False
        j -= 1
    return False


def repair_lines(lines: list[str]) -> bool:
    """Repair Lines."""
    changed = False
    i = 0
    while i < len(lines) - 1:
        if not _ends_block(lines[i]):
            i += 1
            continue
        if not _docstring_line(lines[i + 1]) or lines[i + 1][:1] in " \t":
            i += 1
            continue

        ctx = _context_before(lines, i)
        if ctx == "defclass":
            base = len(lines[i]) - len(lines[i].lstrip())
            # def line may not be `i`; find def/class for indent
            j = i
            while j >= 0:
                if lines[j].lstrip().startswith(("def ", "async def ", "class ")):
                    base = len(lines[j]) - len(lines[j].lstrip())
                    break
                j -= 1
            indent = " " * (base + 4)
            lines[i + 1] = indent + lines[i + 1].lstrip()
            if not lines[i + 1].endswith("\n"):
                lines[i + 1] += "\n"
            changed = True
        elif ctx == "control":
            del lines[i + 1]
            changed = True
            continue
        i += 1
    return changed


def _ends_block(line: str) -> bool:
    """Ends Block."""
    return line.rstrip().endswith(":")


def repair_file(path: Path) -> bool:
    """Repair File."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    if not repair_lines(lines):
        return False
    path.write_text("".join(lines), encoding="utf-8")
    return True


def main() -> int:
    """Main."""
    for base in TARGETS:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            try:
                ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                repair_file(path)

    errors = []
    for base in TARGETS:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            try:
                ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:
                errors.append((path, exc.lineno, exc.msg))

    if errors:
        for path, lineno, msg in errors:
            print(f"{path}:{lineno}: {msg}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
