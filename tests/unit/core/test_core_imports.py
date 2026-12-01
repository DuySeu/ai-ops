from __future__ import annotations

import ast
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parents[3] / "src" / "aiops" / "core"
BANNED_ROOTS = {"httpx", "psycopg", "psycopg_pool", "aiosmtplib", "fastapi"}


# Every imported dotted name in a module, plus a marker for relative imports
def imported_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                names.add(f"<relative level={node.level}>")
            module = node.module or ""
            names.add(module)
            names |= {f"{module}.{alias.name}" for alias in node.names}
    return names


def test_core_imports_no_adapters():
    # Mọi module trong aiops.core chỉ import stdlib, pydantic, aiops.core
    paths = list(CORE_DIR.glob("*.py"))
    assert paths, f"no modules found in {CORE_DIR}"
    for path in paths:
        names = imported_names(ast.parse(path.read_text(encoding="utf-8")))
        bad = {
            n
            for n in names
            if n.startswith("<relative")
            or n.split(".")[0] in BANNED_ROOTS
            or (n.startswith("aiops.") and not n.startswith("aiops.core"))
        }
        assert not bad, f"{path}: {bad}"


def test_imported_names_catches_indirect_and_relative():
    tree = ast.parse("from aiops import storage\nfrom . import models\nimport psycopg_pool\n")
    names = imported_names(tree)
    assert "aiops.storage" in names
    assert any(n.startswith("<relative") for n in names)
    assert "psycopg_pool" in names
