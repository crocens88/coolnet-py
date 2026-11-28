"""Deterministic AST-based generator and drift guard for docs/mapa_kodu.md."""

from __future__ import annotations

import argparse
import ast
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

EXIT_OK: Final[int] = 0
EXIT_OUT_OF_SYNC: Final[int] = 1

_ROOT_FILES: Final[tuple[str, ...]] = ("pyproject.toml", ".gitignore")
_PACKAGE_PRIORITY: Final[dict[str, int]] = {"core": 0, "catalog": 1, "cli": 2}
_MAP_REL_PATH: Final[Path] = Path("docs") / "mapa_kodu.md"


@dataclass(frozen=True, slots=True)
class ModuleContractSummary:
    """Static public contract extracted from a single Python module."""

    rel_path: str
    docstring_summary: str
    internal_imports: tuple[str, ...]
    external_imports: tuple[str, ...]
    constants: tuple[str, ...]
    classes: tuple[str, ...]
    functions: tuple[str, ...]


def _first_paragraph(doc: str | None) -> str:
    if not doc:
        return ""
    lines: list[str] = []
    for raw_line in doc.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            if lines:
                break
            continue
        lines.append(stripped)
    return " ".join(lines)


def _is_public_constant(name: str) -> bool:
    return bool(name) and not name.startswith("_") and name.isupper()


def _resolve_relative_module(rel_path: str, level: int, module: str | None) -> str | None:
    if not rel_path.startswith("src/"):
        return None
    parts = rel_path.removeprefix("src/").removesuffix(".py").split("/")
    pkg_parts = parts[:-1] if parts[-1] != "__init__" else parts[:-1]
    ascend = level - 1
    if ascend > len(pkg_parts):
        return None
    base = pkg_parts[: len(pkg_parts) - ascend] if ascend else pkg_parts
    if module:
        base = [*base, *module.split(".")]
    return ".".join(base) if base else None


def _format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    args_src = ast.unparse(node.args)
    ret_src = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{prefix} {node.name}({args_src}){ret_src}"


def _format_class(node: ast.ClassDef) -> str:
    decorators = [f"@{ast.unparse(dec)}" for dec in node.decorator_list]
    bases = [ast.unparse(base) for base in node.bases]
    for kw in node.keywords:
        val = ast.unparse(kw.value)
        bases.append(f"{kw.arg}={val}" if kw.arg else f"**{val}")
    base_str = f"({', '.join(bases)})" if bases else ""
    header = f"{' '.join(decorators)} class {node.name}{base_str}".strip()

    members: list[str] = []
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if not stmt.target.id.startswith("_"):
                members.append(f"  {ast.unparse(stmt)}")
        elif isinstance(stmt, ast.Assign):
            if (
                len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and not stmt.targets[0].id.startswith("_")
            ):
                members.append(f"  {ast.unparse(stmt)}")
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.name == "__init__" or not stmt.name.startswith("_"):
                m_decs = [f"@{ast.unparse(dec)}" for dec in stmt.decorator_list]
                sig = _format_signature(stmt)
                line = f"{' '.join(m_decs)} {sig}".strip()
                members.append(f"  {line}")
    return "\n".join([header, *members])


def _is_empty_init(py_file: Path, tree: ast.Module) -> bool:
    if py_file.name != "__init__.py":
        return False
    for stmt in tree.body:
        is_doc = (
            isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        )
        is_future = isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__"
        if not (is_doc or is_future):
            return False
    return True


def extract_module_contract(py_file: Path, repo_root: Path) -> ModuleContractSummary:
    """Parse a Python source file statically via AST and extract its public contract."""
    resolved_file = py_file.resolve()
    resolved_root = repo_root.resolve()
    rel_path = resolved_file.relative_to(resolved_root).as_posix()
    source = resolved_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=rel_path)

    internal: set[str] = set()
    external: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_pkg = alias.name.split(".", 1)[0]
                if root_pkg == "coolnet":
                    internal.add(alias.name)
                elif root_pkg != "__future__" and root_pkg not in sys.stdlib_module_names:
                    external.add(root_pkg)
        elif isinstance(node, ast.ImportFrom):
            mod_name = (
                _resolve_relative_module(rel_path, node.level, node.module)
                if node.level > 0
                else node.module
            )
            if not mod_name:
                continue
            root_pkg = mod_name.split(".", 1)[0]
            if root_pkg == "coolnet":
                internal.add(mod_name)
            elif root_pkg != "__future__" and root_pkg not in sys.stdlib_module_names:
                external.add(root_pkg)

    constants: list[str] = []
    classes: list[str] = []
    functions: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if _is_public_constant(stmt.target.id):
                constants.append(ast.unparse(stmt))
        elif isinstance(stmt, ast.Assign):
            if (
                len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and _is_public_constant(stmt.targets[0].id)
            ):
                constants.append(ast.unparse(stmt))
        elif isinstance(stmt, ast.ClassDef) and not stmt.name.startswith("_"):
            classes.append(_format_class(stmt))
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not stmt.name.startswith("_"):
                functions.append(_format_signature(stmt))

    return ModuleContractSummary(
        rel_path=rel_path,
        docstring_summary=_first_paragraph(ast.get_docstring(tree)),
        internal_imports=tuple(sorted(internal)),
        external_imports=tuple(sorted(external)),
        constants=tuple(constants),
        classes=tuple(classes),
        functions=tuple(functions),
    )


def _collect_repo_files(repo_root: Path) -> list[str]:
    root = repo_root.resolve()
    collected: list[str] = []

    for name in _ROOT_FILES:
        candidate = root / name
        if candidate.is_file():
            collected.append(candidate.relative_to(root).as_posix())

    for folder, pattern in (("docs", "*.md"), ("scripts", "*.ps1"), ("tools", "*.py")):
        directory = root / folder
        if directory.is_dir():
            files = sorted(
                p.relative_to(root).as_posix() for p in directory.glob(pattern) if p.is_file()
            )
            collected.extend(files)

    pkg_dir = root / "src" / "coolnet"
    if pkg_dir.is_dir():
        pkg_files = sorted(
            p.relative_to(root).as_posix()
            for p in pkg_dir.rglob("*.py")
            if p.is_file() and "__pycache__" not in p.parts
        )
        collected.extend(pkg_files)

    tests_dir = root / "tests"
    if tests_dir.is_dir():
        test_files = sorted(
            p.relative_to(root).as_posix() for p in tests_dir.glob("*.py") if p.is_file()
        )
        collected.extend(test_files)

    return collected


def _module_sort_key(rel_path: str) -> tuple[int, str, str]:
    parts = rel_path.split("/")
    if len(parts) >= 4:
        subpkg = parts[2]
        return (_PACKAGE_PRIORITY.get(subpkg, 3), subpkg, rel_path)
    return (4, "", rel_path)


def build_repo_map_markdown(repo_root: Path) -> str:
    """Build deterministic Markdown documentation for docs/mapa_kodu.md."""
    root = repo_root.resolve()
    lines: list[str] = [
        "# Mapa kodu repozytorium CoolNet",
        "",
        "<!-- Plik generowany automatycznie przez tools/sync_map.py. Nie edytuj ręcznie. -->",
        "",
        "## 1. Struktura fizyczna repozytorium",
        "",
    ]

    for rel_path in _collect_repo_files(root):
        lines.append(f"- `{rel_path}`")

    lines.extend(["", "## 2. Zrealizowane moduły i kontrakty techniczne", ""])

    pkg_dir = root / "src" / "coolnet"
    py_files: list[Path] = []
    if pkg_dir.is_dir():
        py_files = [
            p
            for p in pkg_dir.rglob("*.py")
            if p.is_file() and "__pycache__" not in p.parts
        ]
    py_files.sort(key=lambda p: _module_sort_key(p.relative_to(root).as_posix()))

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        if _is_empty_init(py_file, tree):
            continue
        summary = extract_module_contract(py_file, root)
        lines.append(f"### `{summary.rel_path}`")
        if summary.docstring_summary:
            lines.append(summary.docstring_summary)
        if summary.internal_imports:
            joined = ", ".join(f"`{m}`" for m in summary.internal_imports)
            lines.append(f"- **Importy wewnętrzne:** {joined}")
        if summary.external_imports:
            joined = ", ".join(f"`{m}`" for m in summary.external_imports)
            lines.append(f"- **Importy zewnętrzne:** {joined}")
        if summary.constants:
            lines.append("- **Stałe:**")
            lines.extend(f"  - `{const}`" for const in summary.constants)
        if summary.classes:
            lines.append("- **Klasy:**")
            for cls_block in summary.classes:
                cls_lines = cls_block.splitlines()
                lines.append(f"  - `{cls_lines[0]}`")
                lines.extend(f"    - `{member.strip()}`" for member in cls_lines[1:])
        if summary.functions:
            lines.append("- **Funkcje:**")
            lines.extend(f"  - `{fn}`" for fn in summary.functions)
        lines.append("")

    return "\n".join(lines).rstrip("\n") + "\n"


def sync_repo_map(repo_root: Path, *, check_only: bool = False) -> bool:
    """Verify or write docs/mapa_kodu.md for the given repository root."""
    root = repo_root.resolve()
    target = root / _MAP_REL_PATH

    if check_only:
        if not target.is_file():
            return False
        existing = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        expected = build_repo_map_markdown(root)
        return existing == expected

    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text("", encoding="utf-8", newline="\n")
    content = build_repo_map_markdown(root)
    target.write_text(content, encoding="utf-8", newline="\n")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for generating or checking docs/mapa_kodu.md."""
    parser = argparse.ArgumentParser(
        description="Generate or verify docs/mapa_kodu.md from repository AST."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify that docs/mapa_kodu.md is up to date without modifying it.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Repository root directory (defaults to parent of tools/).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.check:
        if sync_repo_map(args.root, check_only=True):
            return EXIT_OK
        print(
            "docs/mapa_kodu.md jest nieaktualny. Uruchom: python tools/sync_map.py",
            file=sys.stderr,
        )
        return EXIT_OUT_OF_SYNC

    sync_repo_map(args.root, check_only=False)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())