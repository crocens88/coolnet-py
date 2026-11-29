"""Pakiet interfejsu wiersza poleceń (CLI) CoolNet-Py z leniwym eksportem PEP 562."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

# [M4.6] Extended lazy PEP 562 package exports with project_report_to_display_dict
# and format_project_report authorized in Step 4.6. All pre-existing single-pipe
# CLI symbols and lazy import semantics remain completely unchanged.
if TYPE_CHECKING:
    from coolnet.cli.main import (
        EXIT_DOMAIN_ERROR,
        EXIT_OK,
        build_cli_parser,
        format_project_report,
        format_run_report,
        parse_fitting_token,
        project_report_to_display_dict,
        run_cli,
        run_result_to_display_dict,
    )

__all__ = [
    "EXIT_DOMAIN_ERROR",
    "EXIT_OK",
    "build_cli_parser",
    "format_project_report",
    "format_run_report",
    "parse_fitting_token",
    "project_report_to_display_dict",
    "run_cli",
    "run_result_to_display_dict",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        module = import_module("coolnet.cli.main")
        value = getattr(module, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals().keys(), *__all__})