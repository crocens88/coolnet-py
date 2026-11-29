"""Pakiet modelu dokumentu i operacji projektu wielostrefowego CoolNet (uklad SI)."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from coolnet.project.history import (
        DEFAULT_HISTORY_MAX_DEPTH,
        HistoryEntry,
        ProjectHistoryError,
        ProjectHistoryManager,
    )
    from coolnet.project.models import (
        PROJECT_FORMAT_ID,
        PROJECT_SCHEMA_VERSION,
        CanvasPoint2D,
        CoolNetProjectSI,
        DisplayPreferencesSI,
        ProjectEdgeSI,
        ProjectMetadataSI,
        ProjectModelError,
        ProjectNodeSI,
        ProjectZoneSI,
        ZoneCalculationConfigSI,
        add_project_zone,
        create_empty_project_si,
        has_same_content,
        remove_project_zone,
        remove_zone_edge,
        remove_zone_node,
        replace_project_zone,
        upsert_zone_edge,
        upsert_zone_node,
        utc_now_iso,
        validate_project_si,
        validate_zone_document_si,
    )
    from coolnet.project.persistence import (
        AUTOSAVE_SUFFIX,
        MIN_MIGRATABLE_SCHEMA_VERSION,
        ProjectPersistenceError,
        UnsupportedSchemaVersionError,
        discard_autosave_file,
        get_autosave_path,
        has_autosave_file,
        load_autosave_file,
        load_project_file,
        migrate_project_payload,
        project_from_dict,
        project_from_json,
        project_to_dict,
        project_to_json,
        save_autosave_file,
        save_project_file,
    )
    from coolnet.project.runner import (
        ProjectCalculationReportSI,
        ZoneCalculationReportSI,
        ZoneRunStatus,
        build_zone_network_input_si,
        check_zone_readiness_si,
        evaluate_project_si,
        evaluate_project_zone_si,
    )
    from coolnet.project.templates import (
        ProjectTemplateId,
        ProjectTemplateInfo,
        create_project_from_template_si,
        export_project_as_template_si,
        list_factory_templates,
    )

_SUBMODULE_EXPORTS: dict[str, str] = {
    # models
    "PROJECT_FORMAT_ID": "coolnet.project.models",
    "PROJECT_SCHEMA_VERSION": "coolnet.project.models",
    "CanvasPoint2D": "coolnet.project.models",
    "CoolNetProjectSI": "coolnet.project.models",
    "DisplayPreferencesSI": "coolnet.project.models",
    "ProjectEdgeSI": "coolnet.project.models",
    "ProjectMetadataSI": "coolnet.project.models",
    "ProjectModelError": "coolnet.project.models",
    "ProjectNodeSI": "coolnet.project.models",
    "ProjectZoneSI": "coolnet.project.models",
    "ZoneCalculationConfigSI": "coolnet.project.models",
    "add_project_zone": "coolnet.project.models",
    "create_empty_project_si": "coolnet.project.models",
    "has_same_content": "coolnet.project.models",
    "remove_project_zone": "coolnet.project.models",
    "remove_zone_edge": "coolnet.project.models",
    "remove_zone_node": "coolnet.project.models",
    "replace_project_zone": "coolnet.project.models",
    "upsert_zone_edge": "coolnet.project.models",
    "upsert_zone_node": "coolnet.project.models",
    "utc_now_iso": "coolnet.project.models",
    "validate_project_si": "coolnet.project.models",
    "validate_zone_document_si": "coolnet.project.models",
    # persistence
    "AUTOSAVE_SUFFIX": "coolnet.project.persistence",
    "MIN_MIGRATABLE_SCHEMA_VERSION": "coolnet.project.persistence",
    "ProjectPersistenceError": "coolnet.project.persistence",
    "UnsupportedSchemaVersionError": "coolnet.project.persistence",
    "discard_autosave_file": "coolnet.project.persistence",
    "get_autosave_path": "coolnet.project.persistence",
    "has_autosave_file": "coolnet.project.persistence",
    "load_autosave_file": "coolnet.project.persistence",
    "load_project_file": "coolnet.project.persistence",
    "migrate_project_payload": "coolnet.project.persistence",
    "project_from_dict": "coolnet.project.persistence",
    "project_from_json": "coolnet.project.persistence",
    "project_to_dict": "coolnet.project.persistence",
    "project_to_json": "coolnet.project.persistence",
    "save_autosave_file": "coolnet.project.persistence",
    "save_project_file": "coolnet.project.persistence",
    # history
    "DEFAULT_HISTORY_MAX_DEPTH": "coolnet.project.history",
    "HistoryEntry": "coolnet.project.history",
    "ProjectHistoryError": "coolnet.project.history",
    "ProjectHistoryManager": "coolnet.project.history",
    # runner
    "ProjectCalculationReportSI": "coolnet.project.runner",
    "ZoneCalculationReportSI": "coolnet.project.runner",
    "ZoneRunStatus": "coolnet.project.runner",
    "build_zone_network_input_si": "coolnet.project.runner",
    "check_zone_readiness_si": "coolnet.project.runner",
    "evaluate_project_si": "coolnet.project.runner",
    "evaluate_project_zone_si": "coolnet.project.runner",
    # templates
    "ProjectTemplateId": "coolnet.project.templates",
    "ProjectTemplateInfo": "coolnet.project.templates",
    "create_project_from_template_si": "coolnet.project.templates",
    "export_project_as_template_si": "coolnet.project.templates",
    "list_factory_templates": "coolnet.project.templates",
}

# [FIX] Dynamic __all__ = sorted(_SUBMODULE_EXPORTS) cannot be evaluated statically by
# ruff, causing 55x F401 warnings for TYPE_CHECKING imports. Defining __all__ as an
# explicit sorted list literal satisfies static analysis for all re-exported symbols.
# PEP 562 lazy submodule loading in __getattr__ remains completely intact.
__all__ = [
    "AUTOSAVE_SUFFIX",
    "CanvasPoint2D",
    "CoolNetProjectSI",
    "DEFAULT_HISTORY_MAX_DEPTH",
    "DisplayPreferencesSI",
    "HistoryEntry",
    "MIN_MIGRATABLE_SCHEMA_VERSION",
    "PROJECT_FORMAT_ID",
    "PROJECT_SCHEMA_VERSION",
    "ProjectCalculationReportSI",
    "ProjectEdgeSI",
    "ProjectHistoryError",
    "ProjectHistoryManager",
    "ProjectMetadataSI",
    "ProjectModelError",
    "ProjectNodeSI",
    "ProjectPersistenceError",
    "ProjectTemplateId",
    "ProjectTemplateInfo",
    "ProjectZoneSI",
    "UnsupportedSchemaVersionError",
    "ZoneCalculationConfigSI",
    "ZoneCalculationReportSI",
    "ZoneRunStatus",
    "add_project_zone",
    "build_zone_network_input_si",
    "check_zone_readiness_si",
    "create_empty_project_si",
    "create_project_from_template_si",
    "discard_autosave_file",
    "evaluate_project_si",
    "evaluate_project_zone_si",
    "export_project_as_template_si",
    "get_autosave_path",
    "has_autosave_file",
    "has_same_content",
    "list_factory_templates",
    "load_autosave_file",
    "load_project_file",
    "migrate_project_payload",
    "project_from_dict",
    "project_from_json",
    "project_to_dict",
    "project_to_json",
    "remove_project_zone",
    "remove_zone_edge",
    "remove_zone_node",
    "replace_project_zone",
    "save_autosave_file",
    "save_project_file",
    "upsert_zone_edge",
    "upsert_zone_node",
    "utc_now_iso",
    "validate_project_si",
    "validate_zone_document_si",
]


def __getattr__(name: str) -> Any:
    module_path = _SUBMODULE_EXPORTS.get(name)
    if module_path is not None:
        module = import_module(module_path)
        value = getattr(module, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals().keys(), *__all__})