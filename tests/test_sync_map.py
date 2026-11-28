"""Unit, property-based, and read-only integration tests for tools/sync_map.py."""

from __future__ import annotations

import importlib.util
import keyword
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_sync_map() -> ModuleType:
    module_path = REPO_ROOT / "tools" / "sync_map.py"
    spec = importlib.util.spec_from_file_location("coolnet_tools_sync_map", module_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sync_map = _load_sync_map()

_PUBLIC_FN_NAME = st.from_regex(r"\A[a-z][a-z0-9_]{1,10}\Z", fullmatch=True).filter(
    lambda name: not keyword.iskeyword(name)
)
_PUBLIC_CONST_NAME = st.from_regex(r"\A[A-Z][A-Z0-9_]{1,10}\Z", fullmatch=True).filter(
    lambda name: not keyword.iskeyword(name)
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_extract_module_contract_symbols_and_imports(tmp_path: Path) -> None:
    """Verify extraction of constants, dataclasses, properties, signatures, and imports."""
    sample = _write(
        tmp_path / "src" / "coolnet" / "core" / "sample.py",
        '''"""First paragraph of module
docstring on two lines.

Second paragraph should be ignored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

import CoolProp.CoolProp as CP
from coolnet.core.units import KELVIN_OFFSET

MAX_PRESSURE_PA: Final[float] = 5_000_000.0
_INTERNAL_LIMIT: Final[int] = 42


@dataclass(frozen=True, slots=True)
class PipeSpec:
    diameter_m: float
    _secret: int = 0

    @property
    def radius_m(self) -> float:
        return self.diameter_m / 2.0

    def area_m2(self) -> float:
        return math.pi * self.radius_m**2

    def _private_method(self) -> None:
        return None


def compute_drop(
    flow_kg_s: float,
    /,
    length_m: float = 10.0,
    *,
    fluid: str = "R744",
) -> float:
    _ = (flow_kg_s, length_m, fluid, KELVIN_OFFSET, CP)
    return 0.0


def _helper(x: int) -> int:
    return x + _INTERNAL_LIMIT
''',
    )

    summary = sync_map.extract_module_contract(sample, tmp_path)

    assert summary.rel_path == "src/coolnet/core/sample.py"
    assert summary.docstring_summary == "First paragraph of module docstring on two lines."
    assert summary.internal_imports == ("coolnet.core.units",)
    assert summary.external_imports == ("CoolProp",)
    assert summary.constants == ("MAX_PRESSURE_PA: Final[float] = 5000000.0",)

    assert len(summary.classes) == 1
    cls_text = summary.classes[0]
    assert "@dataclass(frozen=True, slots=True) class PipeSpec" in cls_text
    assert "diameter_m: float" in cls_text
    assert "@property def radius_m(self) -> float" in cls_text
    assert "def area_m2(self) -> float" in cls_text
    assert "_secret" not in cls_text
    assert "_private_method" not in cls_text

    assert summary.functions == (
        "def compute_drop(flow_kg_s: float, /, length_m: float=10.0, "
        "*, fluid: str='R744') -> float",
    )


def test_build_repo_map_skips_missing_files_private_symbols_and_empty_init(
    tmp_path: Path,
) -> None:
    """Verify physical file filtering, private symbol omission, and __init__.py handling."""
    _write(tmp_path / "pyproject.toml", "[project]\nname = 'coolnet'\n")
    _write(tmp_path / "src" / "coolnet" / "core" / "__init__.py", '"""Empty init."""\n')
    _write(
        tmp_path / "src" / "coolnet" / "cli" / "__init__.py",
        '"""CLI package."""\n\nCLI_VERSION = "1.0"\n',
    )
    _write(
        tmp_path / "src" / "coolnet" / "core" / "alpha.py",
        """_INTERNAL_CONST = 123
PUBLIC_CONST = 456


def _helper() -> int:
    return _INTERNAL_CONST


def public_fn(value: float) -> float:
    return value
""",
    )

    markdown = sync_map.build_repo_map_markdown(tmp_path)

    assert "`pyproject.toml`" in markdown
    assert "`.gitignore`" not in markdown
    assert "`scripts/" not in markdown
    assert "### `src/coolnet/core/__init__.py`" not in markdown
    assert "### `src/coolnet/cli/__init__.py`" in markdown
    assert "CLI_VERSION = '1.0'" in markdown
    assert "PUBLIC_CONST = 456" in markdown
    assert "def public_fn(value: float) -> float" in markdown
    assert "_INTERNAL_CONST" not in markdown
    assert "_helper" not in markdown
    assert markdown.index("### `src/coolnet/core/alpha.py`") < markdown.index(
        "### `src/coolnet/cli/__init__.py`"
    )


def test_sync_repo_map_and_cli_check_lifecycle(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify exit code 1 -> 0 after sync -> 1 after code drift."""
    mod_file = _write(
        tmp_path / "src" / "coolnet" / "core" / "mod.py",
        "def initial_fn(x: float) -> float:\n    return x\n",
    )

    assert sync_map.sync_repo_map(tmp_path, check_only=True) is False
    rc_before = sync_map.main(["--root", str(tmp_path), "--check"])
    assert rc_before == sync_map.EXIT_OUT_OF_SYNC
    assert capsys.readouterr().err.strip() != ""

    rc_sync = sync_map.main(["--root", str(tmp_path)])
    assert rc_sync == sync_map.EXIT_OK
    assert (tmp_path / "docs" / "mapa_kodu.md").is_file()
    assert sync_map.sync_repo_map(tmp_path, check_only=True) is True
    assert sync_map.main(["--root", str(tmp_path), "--check"]) == sync_map.EXIT_OK

    _write(
        mod_file,
        "def initial_fn(x: float) -> float:\n    return x\n\n"
        "def added_fn(y: int) -> int:\n    return y\n",
    )
    assert sync_map.sync_repo_map(tmp_path, check_only=True) is False
    rc_after_drift = sync_map.main(["--root", str(tmp_path), "--check"])
    assert rc_after_drift == sync_map.EXIT_OUT_OF_SYNC
    assert capsys.readouterr().err.strip() != ""


@settings(max_examples=30, deadline=None)
@given(
    const_names=st.lists(_PUBLIC_CONST_NAME, min_size=1, max_size=3, unique=True),
    fn_names=st.lists(_PUBLIC_FN_NAME, min_size=1, max_size=3, unique=True),
    param_names=st.lists(_PUBLIC_FN_NAME, min_size=1, max_size=3, unique=True),
)
def test_property_determinism_idempotency_and_privacy(
    const_names: list[str],
    fn_names: list[str],
    param_names: list[str],
) -> None:
    """Generated modules must be deterministic, hide private symbols, and pass check after sync."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        root = Path(tmp_dir)
        lines: list[str] = ['"""Generated test module."""', ""]
        lines.append("_PRIVATE_CONST = 999")
        for idx, const in enumerate(const_names):
            lines.append(f"{const} = {idx}")
        lines.append("")
        lines.append("def _private_fn() -> None:")
        lines.append("    return None")
        lines.append("")
        params_sig = ", ".join(f"{param}: float" for param in param_names)
        for fn_name in fn_names:
            lines.append(f"def {fn_name}({params_sig}) -> float:")
            lines.append("    return 0.0")
            lines.append("")

        _write(root / "src" / "coolnet" / "core" / "gen_mod.py", "\n".join(lines))

        first_render = sync_map.build_repo_map_markdown(root)
        second_render = sync_map.build_repo_map_markdown(root)
        assert first_render == second_render

        for idx, const in enumerate(const_names):
            assert f"{const} = {idx}" in first_render
        for fn_name in fn_names:
            assert f"def {fn_name}({params_sig}) -> float" in first_render

        assert "_PRIVATE_CONST" not in first_render
        assert "_private_fn" not in first_render

        assert sync_map.sync_repo_map(root, check_only=False) is True
        assert sync_map.sync_repo_map(root, check_only=True) is True


def test_integration_real_repository_read_only() -> None:
    """Read-only check against the actual CoolNet repository."""
    markdown = sync_map.build_repo_map_markdown(REPO_ROOT)

    assert "## 1. Struktura fizyczna repozytorium" in markdown
    assert "## 2. Zrealizowane moduły i kontrakty techniczne" in markdown
    assert "src/coolnet/core/pipe_solver.py" in markdown
    assert "solve_pipe_segment_si" in markdown