from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from coolnet.ui.bom_opex import (
        OpexComparisonResult,
        PriceCatalog,
        ProjectBomCostReport,
        compare_pipe_opex_capex,
        compute_project_bom_and_cost,
    )
    from coolnet.ui.calc_coordinator import (
        CalculationCoordinator,
        CoordinatorSnapshot,
        CoordinatorState,
        DiagnosticCenterEntry,
        DiagnosticTargetKind,
    )
    from coolnet.ui.main_window import (
        CoolNetMainWindow,
        MainWindowError,
        launch_main_window,
    )
    from coolnet.ui.module_panels import WORKBENCH_MODULE_KEYS
    from coolnet.ui.session_controller import (
        DiagnosticNavigationTarget,
        ProjectSessionController,
        RecoveryChoice,
        SessionSelectionState,
    )
    from coolnet.ui.unit_presenter import (
        DisplayQuantityKind,
        InspectorFieldBuffer,
        VisualDiagnosticLevel,
    )

_EXPORTS: dict[str, str] = {
    "CalculationCoordinator": "coolnet.ui.calc_coordinator",
    "CoolNetMainWindow": "coolnet.ui.main_window",
    "CoordinatorSnapshot": "coolnet.ui.calc_coordinator",
    "CoordinatorState": "coolnet.ui.calc_coordinator",
    "DiagnosticCenterEntry": "coolnet.ui.calc_coordinator",
    "DiagnosticNavigationTarget": "coolnet.ui.session_controller",
    "DiagnosticTargetKind": "coolnet.ui.calc_coordinator",
    "DisplayQuantityKind": "coolnet.ui.unit_presenter",
    "InspectorFieldBuffer": "coolnet.ui.unit_presenter",
    "MainWindowError": "coolnet.ui.main_window",
    "OpexComparisonResult": "coolnet.ui.bom_opex",
    "PriceCatalog": "coolnet.ui.bom_opex",
    "ProjectBomCostReport": "coolnet.ui.bom_opex",
    "ProjectSessionController": "coolnet.ui.session_controller",
    "RecoveryChoice": "coolnet.ui.session_controller",
    "SessionSelectionState": "coolnet.ui.session_controller",
    "VisualDiagnosticLevel": "coolnet.ui.unit_presenter",
    "WORKBENCH_MODULE_KEYS": "coolnet.ui.module_panels",
    "compare_pipe_opex_capex": "coolnet.ui.bom_opex",
    "compute_project_bom_and_cost": "coolnet.ui.bom_opex",
    "launch_main_window": "coolnet.ui.main_window",
}

__all__ = [
    "CalculationCoordinator",
    "CoolNetMainWindow",
    "CoordinatorSnapshot",
    "CoordinatorState",
    "DiagnosticCenterEntry",
    "DiagnosticNavigationTarget",
    "DiagnosticTargetKind",
    "DisplayQuantityKind",
    "InspectorFieldBuffer",
    "MainWindowError",
    "OpexComparisonResult",
    "PriceCatalog",
    "ProjectBomCostReport",
    "ProjectSessionController",
    "RecoveryChoice",
    "SessionSelectionState",
    "VisualDiagnosticLevel",
    "WORKBENCH_MODULE_KEYS",
    "compare_pipe_opex_capex",
    "compute_project_bom_and_cost",
    "launch_main_window",
]


def __getattr__(name: str) -> Any:
    mod_name = _EXPORTS.get(name)
    if mod_name is not None:
        module = import_module(mod_name)
        value = getattr(module, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals().keys(), *__all__})