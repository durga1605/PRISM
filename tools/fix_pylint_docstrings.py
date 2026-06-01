#!/usr/bin/env python3
"""Add minimal pylint docstrings (C0114/C0115/C0116) without reformatting files."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SKIP_DIRS = {
    "migrations",
    "__pycache__",
    ".git",
    "env",
    "static",
    "static_files",
    "node_modules",
}

ROOT = Path(__file__).resolve().parents[1]
TARGETS = [
    ROOT / "core",
    ROOT / "PMS",
    ROOT / "scripts",
    ROOT / "tools",
]


def _humanize(name: str) -> str:
    """Humanize."""
    return " ".join(part.capitalize() for part in name.strip("_").split("_") if part)


def _module_doc(rel: Path) -> str:
    """Module Doc."""
    dotted = rel.with_suffix("").as_posix().replace("/", ".")
    return f'"""Package/module `{dotted}`."""'


def _class_doc(name: str) -> str:
    """Class Doc."""
    if name == "Command":
        return '"""Django management command."""'
    if name == "Meta":
        return '"""Model Meta options."""'
    return f'"""{_humanize(name)}."""'


def _func_doc(name: str, is_async: bool, is_method: bool) -> str:
    """Func Doc."""
    if is_method and name == "handle":
        return '"""Execute the management command."""'
    label = _humanize(name)
    prefix = "Async " if is_async else ""
    if is_method:
        return f'"""{prefix}{label} for this object."""'
    return f'"""{prefix}{label}."""'


def _has_module_docstring(tree: ast.Module) -> bool:
    """Has Module Docstring."""
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                return True
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        break
    return False


def _body_indent(node: ast.AST, lines: list[str]) -> str:
    """Body Indent."""
    col = getattr(node, "col_offset", 0) or 0
    if getattr(node, "body", None):
        first = node.body[0]
        line = lines[first.lineno - 1]
        existing = len(line) - len(line.lstrip())
        if existing > col:
            return " " * existing
    return " " * (col + 4)


def _insert_line_for(node: ast.AST) -> int:
    """Insert Line For."""
    if getattr(node, "body", None):
        return node.body[0].lineno - 1
    end = getattr(node, "end_lineno", None) or node.lineno
    return end


def _collect_inserts(tree: ast.AST, rel: Path, lines: list[str]) -> list[tuple[int, str]]:
    """Collect Inserts."""
    parent_map: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parent_map[child] = parent

    inserts: list[tuple[int, str]] = []

    if isinstance(tree, ast.Module) and not _has_module_docstring(tree):
        idx = 0
        if lines and lines[0].startswith("#!"):
            idx = 1
        inserts.append((idx, _module_doc(rel) + "\n"))

    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            if ast.get_docstring(node):
                continue
            lineno = _insert_line_for(node)
            indent = _body_indent(node, lines)
            inserts.append((lineno, f"{indent}{_class_doc(node.name)}\n"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if ast.get_docstring(node):
                continue
            parent = parent_map.get(node)
            is_method = isinstance(parent, ast.ClassDef)
            lineno = _insert_line_for(node)
            indent = _body_indent(node, lines)
            text = _func_doc(node.name, isinstance(node, ast.AsyncFunctionDef), is_method)
            inserts.append((lineno, f"{indent}{text}\n"))

    inserts.sort(key=lambda item: item[0], reverse=True)
    return inserts


def process_file(path: Path) -> bool:
    """Process File."""
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except SyntaxError:
        return False

    lines = source.splitlines(keepends=True)
    rel = path.relative_to(ROOT)
    inserts = _collect_inserts(tree, rel, lines)
    if not inserts:
        return False

    for lineno, text in inserts:
        lines.insert(lineno, text)

    path.write_text("".join(lines), encoding="utf-8")
    return True


def main() -> int:
    """Main."""
    changed = 0
    skipped = 0
    for base in TARGETS:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            if "backup" in path.parts:
                continue
            if process_file(path):
                changed += 1
                print(path.relative_to(ROOT))
            else:
                try:
                    ast.parse(path.read_text(encoding="utf-8"))
                except SyntaxError:
                    skipped += 1
                    print(f"SKIP (syntax): {path.relative_to(ROOT)}")
    print(f"Updated {changed} files. Skipped {skipped} with syntax errors.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
