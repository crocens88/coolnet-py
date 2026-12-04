"""Project persistence (.coolnet.json), schema migration, and atomic autosave."""

# Patch 1 (2026-11-29): Replaced legacy TypeVar enum helpers with PEP 695 type parameters
# to satisfy Ruff UP047 and removed the unused TypeVar import.

from __future__ import annotations

import copy
import json
import math
import os
import tempfile
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

from coolnet.catalog.losses import (
    InstalledFittingSI,
    installed_fitting_from_dict,
    installed_fitting_to_dict,
)
from coolnet.catalog.models import (
    CatalogError,
    PipeSnapshotSI,
    pipe_snapshot_from_dict,
    pipe_snapshot_to_dict,
)
from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_solver import (
    LeafPressureLimitSI,
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone, ZoneDesignCriteriaSI
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.thermo import SaturationReference
from coolnet.project.element_params import (
    ElementParamsError,
    edge_engineering_params_from_dict,
    edge_engineering_params_to_dict,
    node_engineering_params_from_dict,
    node_engineering_params_to_dict,
    zone_engineering_params_from_dict,
    zone_engineering_params_to_dict,
)
from coolnet.project.models import (
    PROJECT_FORMAT_ID,
    PROJECT_SCHEMA_VERSION,
    CanvasPoint2D,
    CircuitEvaporatorLinkSI,
    CoolNetProjectSI,
    CoupledCircuitSI,
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectMetadataSI,
    ProjectModelError,
    ProjectNodeSI,
    ProjectUnderlaySI,
    ProjectZoneSI,
    ZoneCalculationConfigSI,
)

MIN_MIGRATABLE_SCHEMA_VERSION: Final[int] = 0
AUTOSAVE_SUFFIX: Final[str] = ".coolnet.autosave.json"

_PROJECT_FILE_SUFFIX: Final[str] = ".coolnet.json"
_GENERIC_JSON_SUFFIX: Final[str] = ".json"
_GENERIC_AUTOSAVE_SUFFIX: Final[str] = ".autosave.json"

_PIPE_NUMERIC_FIELDS: Final[tuple[str, ...]] = (
    "outer_diameter_m",
    "wall_thickness_m",
    "inner_diameter_m",
    "roughness_m",
    "material_density_kg_m3",
    "max_pressure_pa",
)


class ProjectPersistenceError(ValueError):
    """Raised when project serialization, deserialization, or file I/O fails."""

    def __init__(self, message: str, *, field_path: str | None = None) -> None:
        self.field_path: str | None = field_path
        full_message = f"{field_path}: {message}" if field_path else message
        super().__init__(full_message)


class UnsupportedSchemaVersionError(ProjectPersistenceError):
    """Raised when project schema_version is outside the supported migration range."""


def _require_mapping(value: Any, field_path: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ProjectPersistenceError(
            f"Expected a JSON object, got {type(value).__name__}.",
            field_path=field_path,
        )
    return value


def _require_sequence(value: Any, field_path: str) -> list[Any]:
    if not isinstance(value, list):
        raise ProjectPersistenceError(
            f"Expected a JSON array, got {type(value).__name__}.",
            field_path=field_path,
        )
    return value


def _require_key(mapping: Mapping[str, Any], key: str, parent_path: str) -> Any:
    path = f"{parent_path}.{key}" if parent_path else key
    if key not in mapping:
        raise ProjectPersistenceError("Missing required field.", field_path=path)
    return mapping[key]


def _require_str(value: Any, field_path: str) -> str:
    if not isinstance(value, str):
        raise ProjectPersistenceError(
            f"Expected a string, got {type(value).__name__}.",
            field_path=field_path,
        )
    return value


def _optional_str(value: Any, field_path: str) -> str | None:
    if value is None:
        return None
    return _require_str(value, field_path)


def _require_bool(value: Any, field_path: str) -> bool:
    if not isinstance(value, bool):
        raise ProjectPersistenceError(
            f"Expected a boolean, got {type(value).__name__}.",
            field_path=field_path,
        )
    return value


def _require_int(value: Any, field_path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProjectPersistenceError(
            f"Expected an integer, got {type(value).__name__}.",
            field_path=field_path,
        )
    return value


def _require_float(value: Any, field_path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProjectPersistenceError(
            f"Expected a finite number, got {type(value).__name__}.",
            field_path=field_path,
        )
    result = float(value)
    if not math.isfinite(result):
        raise ProjectPersistenceError(
            "Number must be finite (NaN and Inf are not allowed).",
            field_path=field_path,
        )
    return result


def _optional_float(value: Any, field_path: str) -> float | None:
    if value is None:
        return None
    return _require_float(value, field_path)


def _parse_enum[EnumT: StrEnum](value: Any, enum_cls: type[EnumT], field_path: str) -> EnumT:
    raw = _require_str(value, field_path)
    try:
        return enum_cls(raw)
    except ValueError as exc:
        raise ProjectPersistenceError(
            f"Invalid value '{raw}' for {enum_cls.__name__}.",
            field_path=field_path,
        ) from exc


def _optional_enum[EnumT: StrEnum](
    value: Any, enum_cls: type[EnumT], field_path: str
) -> EnumT | None:
    if value is None:
        return None
    return _parse_enum(value, enum_cls, field_path)


def _canvas_point_to_dict(point: CanvasPoint2D) -> dict[str, Any]:
    return {"x": float(point.x), "y": float(point.y)}


def _canvas_point_from_dict(raw: Any, field_path: str) -> CanvasPoint2D:
    mapping = _require_mapping(raw, field_path)
    x = _require_float(_require_key(mapping, "x", field_path), f"{field_path}.x")
    y = _require_float(_require_key(mapping, "y", field_path), f"{field_path}.y")
    try:
        return CanvasPoint2D(x=x, y=y)
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _metadata_to_dict(meta: ProjectMetadataSI) -> dict[str, Any]:
    return {
        "project_id": meta.project_id,
        "name": meta.name,
        "author": meta.author,
        "description": meta.description,
        "created_at_utc": meta.created_at_utc,
        "updated_at_utc": meta.updated_at_utc,
    }


def _metadata_from_dict(raw: Any, field_path: str) -> ProjectMetadataSI:
    mapping = _require_mapping(raw, field_path)
    project_id = _require_str(
        _require_key(mapping, "project_id", field_path),
        f"{field_path}.project_id",
    )
    name = _require_str(_require_key(mapping, "name", field_path), f"{field_path}.name")
    author = (
        _require_str(mapping["author"], f"{field_path}.author")
        if "author" in mapping
        else ""
    )
    description = (
        _require_str(mapping["description"], f"{field_path}.description")
        if "description" in mapping
        else ""
    )
    created_at_utc = (
        _require_str(mapping["created_at_utc"], f"{field_path}.created_at_utc")
        if "created_at_utc" in mapping
        else ""
    )
    updated_at_utc = (
        _require_str(mapping["updated_at_utc"], f"{field_path}.updated_at_utc")
        if "updated_at_utc" in mapping
        else ""
    )
    try:
        return ProjectMetadataSI(
            project_id=project_id,
            name=name,
            author=author,
            description=description,
            created_at_utc=created_at_utc,
            updated_at_utc=updated_at_utc,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _display_preferences_to_dict(prefs: DisplayPreferencesSI) -> dict[str, Any]:
    return {
        "p_atm_pa": float(prefs.p_atm_pa),
        "pressure_unit": prefs.pressure_unit,
        "pressure_drop_unit": prefs.pressure_drop_unit,
        "temperature_unit": prefs.temperature_unit,
        "temp_delta_unit": prefs.temp_delta_unit,
        "length_unit": prefs.length_unit,
        "diameter_unit": prefs.diameter_unit,
        "mass_flow_unit": prefs.mass_flow_unit,
        "power_unit": prefs.power_unit,
    }


def _display_preferences_from_dict(raw: Any, field_path: str) -> DisplayPreferencesSI:
    mapping = _require_mapping(raw, field_path)
    defaults = DisplayPreferencesSI()
    p_atm_pa = (
        _require_float(mapping["p_atm_pa"], f"{field_path}.p_atm_pa")
        if "p_atm_pa" in mapping
        else defaults.p_atm_pa
    )
    pressure_unit = (
        _require_str(mapping["pressure_unit"], f"{field_path}.pressure_unit")
        if "pressure_unit" in mapping
        else defaults.pressure_unit
    )
    pressure_drop_unit = (
        _require_str(mapping["pressure_drop_unit"], f"{field_path}.pressure_drop_unit")
        if "pressure_drop_unit" in mapping
        else defaults.pressure_drop_unit
    )
    temperature_unit = (
        _require_str(mapping["temperature_unit"], f"{field_path}.temperature_unit")
        if "temperature_unit" in mapping
        else defaults.temperature_unit
    )
    temp_delta_unit = (
        _require_str(mapping["temp_delta_unit"], f"{field_path}.temp_delta_unit")
        if "temp_delta_unit" in mapping
        else defaults.temp_delta_unit
    )
    length_unit = (
        _require_str(mapping["length_unit"], f"{field_path}.length_unit")
        if "length_unit" in mapping
        else defaults.length_unit
    )
    diameter_unit = (
        _require_str(mapping["diameter_unit"], f"{field_path}.diameter_unit")
        if "diameter_unit" in mapping
        else defaults.diameter_unit
    )
    mass_flow_unit = (
        _require_str(mapping["mass_flow_unit"], f"{field_path}.mass_flow_unit")
        if "mass_flow_unit" in mapping
        else defaults.mass_flow_unit
    )
    power_unit = (
        _require_str(mapping["power_unit"], f"{field_path}.power_unit")
        if "power_unit" in mapping
        else defaults.power_unit
    )
    try:
        return DisplayPreferencesSI(
            p_atm_pa=p_atm_pa,
            pressure_unit=pressure_unit,
            pressure_drop_unit=pressure_drop_unit,
            temperature_unit=temperature_unit,
            temp_delta_unit=temp_delta_unit,
            length_unit=length_unit,
            diameter_unit=diameter_unit,
            mass_flow_unit=mass_flow_unit,
            power_unit=power_unit,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _secondary_fluid_to_dict(spec: SecondaryFluidSpecSI) -> dict[str, Any]:
    carrier_str = (
        spec.carrier.value
        if isinstance(spec.carrier, SecondaryFluidType)
        else str(spec.carrier)
    )
    return {
        "carrier": carrier_str,
        "mass_fraction": float(spec.mass_fraction),
    }


def _secondary_fluid_from_dict(raw: Any, field_path: str) -> SecondaryFluidSpecSI:
    mapping = _require_mapping(raw, field_path)
    carrier_raw = _require_str(
        _require_key(mapping, "carrier", field_path),
        f"{field_path}.carrier",
    )
    if not carrier_raw.strip():
        raise ProjectPersistenceError(
            "Secondary fluid carrier must be a non-empty string.",
            field_path=f"{field_path}.carrier",
        )
    try:
        carrier: SecondaryFluidType | str = SecondaryFluidType(carrier_raw)
    except ValueError:
        carrier = carrier_raw
    mass_fraction = (
        _require_float(mapping["mass_fraction"], f"{field_path}.mass_fraction")
        if "mass_fraction" in mapping
        else 0.0
    )
    try:
        return SecondaryFluidSpecSI(carrier=carrier, mass_fraction=mass_fraction)
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _area_change_to_dict(spec: AreaChangeSpecSI) -> dict[str, Any]:
    return {
        "inlet_diameter_m": float(spec.inlet_diameter_m),
        "outlet_diameter_m": float(spec.outlet_diameter_m),
        "cone_angle_deg": float(spec.cone_angle_deg),
    }


def _area_change_from_dict(raw: Any, field_path: str) -> AreaChangeSpecSI:
    mapping = _require_mapping(raw, field_path)
    inlet_d = _require_float(
        _require_key(mapping, "inlet_diameter_m", field_path),
        f"{field_path}.inlet_diameter_m",
    )
    outlet_d = _require_float(
        _require_key(mapping, "outlet_diameter_m", field_path),
        f"{field_path}.outlet_diameter_m",
    )
    cone_angle = (
        _require_float(mapping["cone_angle_deg"], f"{field_path}.cone_angle_deg")
        if "cone_angle_deg" in mapping
        else 180.0
    )
    try:
        return AreaChangeSpecSI(
            inlet_diameter_m=inlet_d,
            outlet_diameter_m=outlet_d,
            cone_angle_deg=cone_angle,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _thermal_boundary_to_dict(spec: ThermalBoundarySpecSI) -> dict[str, Any]:
    return {
        "t_k": None if spec.t_k is None else float(spec.t_k),
        "enthalpy_j_kg": None if spec.enthalpy_j_kg is None else float(spec.enthalpy_j_kg),
        "superheat_k": None if spec.superheat_k is None else float(spec.superheat_k),
        "subcooling_k": None if spec.subcooling_k is None else float(spec.subcooling_k),
        "quality": None if spec.quality is None else float(spec.quality),
    }


def _thermal_boundary_from_dict(raw: Any, field_path: str) -> ThermalBoundarySpecSI:
    mapping = _require_mapping(raw, field_path)
    t_k = _optional_float(mapping.get("t_k"), f"{field_path}.t_k")
    enthalpy_j_kg = _optional_float(
        mapping.get("enthalpy_j_kg"),
        f"{field_path}.enthalpy_j_kg",
    )
    superheat_k = _optional_float(
        mapping.get("superheat_k"),
        f"{field_path}.superheat_k",
    )
    subcooling_k = _optional_float(
        mapping.get("subcooling_k"),
        f"{field_path}.subcooling_k",
    )
    quality = _optional_float(mapping.get("quality"), f"{field_path}.quality")
    try:
        return ThermalBoundarySpecSI(
            t_k=t_k,
            enthalpy_j_kg=enthalpy_j_kg,
            superheat_k=superheat_k,
            subcooling_k=subcooling_k,
            quality=quality,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _leaf_flow_to_dict(spec: LeafFlowBoundarySI) -> dict[str, Any]:
    return {
        "node_id": spec.node_id,
        "nominal_mass_flow_kg_s": float(spec.nominal_mass_flow_kg_s),
        "min_load_fraction": float(spec.min_load_fraction),
        "inlet_enthalpy_j_kg": (
            None if spec.inlet_enthalpy_j_kg is None else float(spec.inlet_enthalpy_j_kg)
        ),
    }


def _leaf_flow_from_dict(raw: Any, field_path: str) -> LeafFlowBoundarySI:
    mapping = _require_mapping(raw, field_path)
    node_id = _require_str(
        _require_key(mapping, "node_id", field_path),
        f"{field_path}.node_id",
    )
    nominal_flow = _require_float(
        _require_key(mapping, "nominal_mass_flow_kg_s", field_path),
        f"{field_path}.nominal_mass_flow_kg_s",
    )
    min_load = (
        _require_float(mapping["min_load_fraction"], f"{field_path}.min_load_fraction")
        if "min_load_fraction" in mapping
        else 1.0
    )
    inlet_h = _optional_float(
        mapping.get("inlet_enthalpy_j_kg"),
        f"{field_path}.inlet_enthalpy_j_kg",
    )
    try:
        return LeafFlowBoundarySI(
            node_id=node_id,
            nominal_mass_flow_kg_s=nominal_flow,
            min_load_fraction=min_load,
            inlet_enthalpy_j_kg=inlet_h,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _leaf_thermal_to_dict(spec: LeafThermalBoundarySI) -> dict[str, Any]:
    return {
        "node_id": spec.node_id,
        "thermal": _thermal_boundary_to_dict(spec.thermal),
    }


def _leaf_thermal_from_dict(raw: Any, field_path: str) -> LeafThermalBoundarySI:
    mapping = _require_mapping(raw, field_path)
    node_id = _require_str(
        _require_key(mapping, "node_id", field_path),
        f"{field_path}.node_id",
    )
    thermal = _thermal_boundary_from_dict(
        _require_key(mapping, "thermal", field_path),
        f"{field_path}.thermal",
    )
    try:
        return LeafThermalBoundarySI(node_id=node_id, thermal=thermal)
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _leaf_pressure_limit_to_dict(spec: LeafPressureLimitSI) -> dict[str, Any]:
    return {
        "node_id": spec.node_id,
        "pressure_pa": float(spec.pressure_pa),
    }


def _leaf_pressure_limit_from_dict(raw: Any, field_path: str) -> LeafPressureLimitSI:
    mapping = _require_mapping(raw, field_path)
    node_id = _require_str(
        _require_key(mapping, "node_id", field_path),
        f"{field_path}.node_id",
    )
    pressure_pa = _require_float(
        _require_key(mapping, "pressure_pa", field_path),
        f"{field_path}.pressure_pa",
    )
    try:
        return LeafPressureLimitSI(node_id=node_id, pressure_pa=pressure_pa)
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _design_criteria_to_dict(criteria: ZoneDesignCriteriaSI) -> dict[str, Any]:
    return {
        "zone": criteria.zone.value,
        "max_delta_t_sat_k": (
            None if criteria.max_delta_t_sat_k is None else float(criteria.max_delta_t_sat_k)
        ),
        "min_subcooling_k": (
            None if criteria.min_subcooling_k is None else float(criteria.min_subcooling_k)
        ),
        "max_velocity_m_s": float(criteria.max_velocity_m_s),
        "check_oil_return": bool(criteria.check_oil_return),
        "oil_density_kg_m3": float(criteria.oil_density_kg_m3),
        "wallis_jg_riser": float(criteria.wallis_jg_riser),
        "wallis_jg_horizontal": float(criteria.wallis_jg_horizontal),
        "min_oil_velocity_floor_m_s": float(criteria.min_oil_velocity_floor_m_s),
        "sat_reference": None if criteria.sat_reference is None else criteria.sat_reference.value,
    }


def _design_criteria_from_dict(raw: Any, field_path: str) -> ZoneDesignCriteriaSI:
    mapping = _require_mapping(raw, field_path)
    zone = _parse_enum(
        _require_key(mapping, "zone", field_path),
        PipelineZone,
        f"{field_path}.zone",
    )
    max_dt = _optional_float(
        _require_key(mapping, "max_delta_t_sat_k", field_path),
        f"{field_path}.max_delta_t_sat_k",
    )
    min_sub = _optional_float(
        _require_key(mapping, "min_subcooling_k", field_path),
        f"{field_path}.min_subcooling_k",
    )
    max_vel = _require_float(
        _require_key(mapping, "max_velocity_m_s", field_path),
        f"{field_path}.max_velocity_m_s",
    )
    check_oil = _require_bool(
        _require_key(mapping, "check_oil_return", field_path),
        f"{field_path}.check_oil_return",
    )
    oil_density = (
        _require_float(mapping["oil_density_kg_m3"], f"{field_path}.oil_density_kg_m3")
        if "oil_density_kg_m3" in mapping
        else 950.0
    )
    wallis_riser = (
        _require_float(mapping["wallis_jg_riser"], f"{field_path}.wallis_jg_riser")
        if "wallis_jg_riser" in mapping
        else 0.8
    )
    wallis_horiz = (
        _require_float(mapping["wallis_jg_horizontal"], f"{field_path}.wallis_jg_horizontal")
        if "wallis_jg_horizontal" in mapping
        else 0.5
    )
    oil_floor = (
        _require_float(
            mapping["min_oil_velocity_floor_m_s"],
            f"{field_path}.min_oil_velocity_floor_m_s",
        )
        if "min_oil_velocity_floor_m_s" in mapping
        else 1.0
    )
    sat_ref = _optional_enum(
        mapping.get("sat_reference"),
        SaturationReference,
        f"{field_path}.sat_reference",
    )
    try:
        return ZoneDesignCriteriaSI(
            zone=zone,
            max_delta_t_sat_k=max_dt,
            min_subcooling_k=min_sub,
            max_velocity_m_s=max_vel,
            check_oil_return=check_oil,
            oil_density_kg_m3=oil_density,
            wallis_jg_riser=wallis_riser,
            wallis_jg_horizontal=wallis_horiz,
            min_oil_velocity_floor_m_s=oil_floor,
            sat_reference=sat_ref,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _pipe_from_dict(raw: Any, field_path: str) -> PipeSnapshotSI:
    mapping = _require_mapping(raw, field_path)
    for key in _PIPE_NUMERIC_FIELDS:
        if key in mapping:
            _require_float(mapping[key], f"{field_path}.{key}")
    try:
        return pipe_snapshot_from_dict(mapping)
    except (CatalogError, KeyError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _installed_fitting_from_dict(raw: Any, field_path: str) -> InstalledFittingSI:
    mapping = _require_mapping(raw, field_path)
    if "count" in mapping:
        _require_int(mapping["count"], f"{field_path}.count")
    if "parameter_value" in mapping:
        _require_float(mapping["parameter_value"], f"{field_path}.parameter_value")
    if "fitting" in mapping and isinstance(mapping["fitting"], Mapping):
        nested_fitting = mapping["fitting"]
        if "parameter_value" in nested_fitting:
            _require_float(
                nested_fitting["parameter_value"],
                f"{field_path}.fitting.parameter_value",
            )
    try:
        return installed_fitting_from_dict(mapping)
    except (CatalogError, KeyError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _node_to_dict(node: ProjectNodeSI) -> dict[str, Any]:
    return {
        "node_id": node.node_id,
        "role": node.role.value,
        "label": node.label,
        "elevation_m": None if node.elevation_m is None else float(node.elevation_m),
        "canvas_pos": None if node.canvas_pos is None else _canvas_point_to_dict(node.canvas_pos),
        "symbol_kind": node.symbol_kind,
        "engineering": (
            None
            if node.engineering is None
            else node_engineering_params_to_dict(node.engineering)
        ),
    }


def _node_from_dict(raw: Any, field_path: str) -> ProjectNodeSI:
    mapping = _require_mapping(raw, field_path)
    node_id = _require_str(
        _require_key(mapping, "node_id", field_path),
        f"{field_path}.node_id",
    )
    role = _parse_enum(
        _require_key(mapping, "role", field_path),
        NodeRole,
        f"{field_path}.role",
    )
    label = _require_str(mapping["label"], f"{field_path}.label") if "label" in mapping else ""
    elevation_m = _optional_float(mapping.get("elevation_m"), f"{field_path}.elevation_m")
    raw_canvas = mapping.get("canvas_pos")
    canvas_pos = (
        None
        if raw_canvas is None
        else _canvas_point_from_dict(raw_canvas, f"{field_path}.canvas_pos")
    )
    symbol_kind = _optional_str(mapping.get("symbol_kind"), f"{field_path}.symbol_kind")
    if symbol_kind is not None and not symbol_kind.strip():
        raise ProjectPersistenceError(
            "Node symbol_kind must be a non-empty string.",
            field_path=f"{field_path}.symbol_kind",
        )
    raw_eng = mapping.get("engineering")
    if raw_eng is None:
        engineering = None
    else:
        eng_map = _require_mapping(raw_eng, f"{field_path}.engineering")
        try:
            engineering = node_engineering_params_from_dict(eng_map)
        except ElementParamsError as exc:
            raise ProjectPersistenceError(
                str(exc), field_path=f"{field_path}.engineering"
            ) from exc
    try:
        return ProjectNodeSI(
            node_id=node_id,
            role=role,
            label=label,
            elevation_m=elevation_m,
            canvas_pos=canvas_pos,
            symbol_kind=symbol_kind,
            engineering=engineering,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _edge_to_dict(edge: ProjectEdgeSI) -> dict[str, Any]:
    return {
        "edge_id": edge.edge_id,
        "source_node_id": edge.source_node_id,
        "target_node_id": edge.target_node_id,
        "pipe": pipe_snapshot_to_dict(edge.pipe),
        "length_m": float(edge.length_m),
        "elevation_change_m": (
            None if edge.elevation_change_m is None else float(edge.elevation_change_m)
        ),
        "fittings": [installed_fitting_to_dict(item) for item in edge.fittings],
        "area_changes": [_area_change_to_dict(item) for item in edge.area_changes],
        "zeta_extra": float(edge.zeta_extra),
        "ambient_heat_w": float(edge.ambient_heat_w),
        "waypoints": [_canvas_point_to_dict(point) for point in edge.waypoints],
        "label_offset": (
            None if edge.label_offset is None else _canvas_point_to_dict(edge.label_offset)
        ),
        "engineering": (
            None
            if edge.engineering is None
            else edge_engineering_params_to_dict(edge.engineering)
        ),
    }


def _edge_from_dict(raw: Any, field_path: str) -> ProjectEdgeSI:
    mapping = _require_mapping(raw, field_path)
    edge_id = _require_str(
        _require_key(mapping, "edge_id", field_path),
        f"{field_path}.edge_id",
    )
    source_node_id = _require_str(
        _require_key(mapping, "source_node_id", field_path),
        f"{field_path}.source_node_id",
    )
    target_node_id = _require_str(
        _require_key(mapping, "target_node_id", field_path),
        f"{field_path}.target_node_id",
    )
    pipe = _pipe_from_dict(
        _require_key(mapping, "pipe", field_path),
        f"{field_path}.pipe",
    )
    length_m = _require_float(
        _require_key(mapping, "length_m", field_path),
        f"{field_path}.length_m",
    )
    elevation_change_m = _optional_float(
        mapping.get("elevation_change_m"),
        f"{field_path}.elevation_change_m",
    )
    raw_fittings = (
        _require_sequence(mapping["fittings"], f"{field_path}.fittings")
        if "fittings" in mapping
        else []
    )
    fittings = tuple(
        _installed_fitting_from_dict(item, f"{field_path}.fittings[{idx}]")
        for idx, item in enumerate(raw_fittings)
    )
    raw_area_changes = (
        _require_sequence(mapping["area_changes"], f"{field_path}.area_changes")
        if "area_changes" in mapping
        else []
    )
    area_changes = tuple(
        _area_change_from_dict(item, f"{field_path}.area_changes[{idx}]")
        for idx, item in enumerate(raw_area_changes)
    )
    zeta_extra = (
        _require_float(mapping["zeta_extra"], f"{field_path}.zeta_extra")
        if "zeta_extra" in mapping
        else 0.0
    )
    ambient_heat_w = (
        _require_float(mapping["ambient_heat_w"], f"{field_path}.ambient_heat_w")
        if "ambient_heat_w" in mapping
        else 0.0
    )
    raw_waypoints = (
        _require_sequence(mapping["waypoints"], f"{field_path}.waypoints")
        if "waypoints" in mapping
        else []
    )
    waypoints = tuple(
        _canvas_point_from_dict(item, f"{field_path}.waypoints[{idx}]")
        for idx, item in enumerate(raw_waypoints)
    )
    raw_label_offset = mapping.get("label_offset")
    label_offset = (
        None
        if raw_label_offset is None
        else _canvas_point_from_dict(raw_label_offset, f"{field_path}.label_offset")
    )
    raw_eng = mapping.get("engineering")
    if raw_eng is None:
        engineering = None
    else:
        eng_map = _require_mapping(raw_eng, f"{field_path}.engineering")
        try:
            engineering = edge_engineering_params_from_dict(eng_map)
        except ElementParamsError as exc:
            raise ProjectPersistenceError(
                str(exc), field_path=f"{field_path}.engineering"
            ) from exc
    try:
        return ProjectEdgeSI(
            edge_id=edge_id,
            source_node_id=source_node_id,
            target_node_id=target_node_id,
            pipe=pipe,
            length_m=length_m,
            elevation_change_m=elevation_change_m,
            fittings=fittings,
            area_changes=area_changes,
            zeta_extra=zeta_extra,
            ambient_heat_w=ambient_heat_w,
            waypoints=waypoints,
            label_offset=label_offset,
            engineering=engineering,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _calculation_to_dict(calc: ZoneCalculationConfigSI) -> dict[str, Any]:
    return {
        "pressure_mode": calc.pressure_mode.value,
        "root_pressure_pa": None if calc.root_pressure_pa is None else float(calc.root_pressure_pa),
        "root_thermal": (
            None if calc.root_thermal is None else _thermal_boundary_to_dict(calc.root_thermal)
        ),
        "leaf_flows": [_leaf_flow_to_dict(item) for item in calc.leaf_flows],
        "leaf_thermal_specs": [_leaf_thermal_to_dict(item) for item in calc.leaf_thermal_specs],
        "leaf_pressure_limits": [
            _leaf_pressure_limit_to_dict(item) for item in calc.leaf_pressure_limits
        ],
        "root_check_mass_flow_kg_s": (
            None
            if calc.root_check_mass_flow_kg_s is None
            else float(calc.root_check_mass_flow_kg_s)
        ),
        "part_load_mode": calc.part_load_mode.value,
        "zone_min_load_fraction": float(calc.zone_min_load_fraction),
        "auto_node_area_changes": bool(calc.auto_node_area_changes),
        "pressure_tol_pa": float(calc.pressure_tol_pa),
        "enthalpy_tol_j_kg": float(calc.enthalpy_tol_j_kg),
        "max_iterations": int(calc.max_iterations),
        "criteria_override": (
            None
            if calc.criteria_override is None
            else _design_criteria_to_dict(calc.criteria_override)
        ),
        "zone_max_delta_t_sat_k": (
            None if calc.zone_max_delta_t_sat_k is None else float(calc.zone_max_delta_t_sat_k)
        ),
    }


def _calculation_from_dict(raw: Any, field_path: str) -> ZoneCalculationConfigSI:
    mapping = _require_mapping(raw, field_path)
    defaults = ZoneCalculationConfigSI()
    pressure_mode = (
        _parse_enum(
            mapping["pressure_mode"],
            NetworkPressureMode,
            f"{field_path}.pressure_mode",
        )
        if "pressure_mode" in mapping
        else defaults.pressure_mode
    )
    root_pressure_pa = _optional_float(
        mapping.get("root_pressure_pa"),
        f"{field_path}.root_pressure_pa",
    )
    raw_root_thermal = mapping.get("root_thermal")
    root_thermal = (
        None
        if raw_root_thermal is None
        else _thermal_boundary_from_dict(raw_root_thermal, f"{field_path}.root_thermal")
    )
    raw_leaf_flows = (
        _require_sequence(mapping["leaf_flows"], f"{field_path}.leaf_flows")
        if "leaf_flows" in mapping
        else []
    )
    leaf_flows = tuple(
        _leaf_flow_from_dict(item, f"{field_path}.leaf_flows[{idx}]")
        for idx, item in enumerate(raw_leaf_flows)
    )
    raw_leaf_thermal = (
        _require_sequence(mapping["leaf_thermal_specs"], f"{field_path}.leaf_thermal_specs")
        if "leaf_thermal_specs" in mapping
        else []
    )
    leaf_thermal_specs = tuple(
        _leaf_thermal_from_dict(item, f"{field_path}.leaf_thermal_specs[{idx}]")
        for idx, item in enumerate(raw_leaf_thermal)
    )
    raw_leaf_limits = (
        _require_sequence(mapping["leaf_pressure_limits"], f"{field_path}.leaf_pressure_limits")
        if "leaf_pressure_limits" in mapping
        else []
    )
    leaf_pressure_limits = tuple(
        _leaf_pressure_limit_from_dict(item, f"{field_path}.leaf_pressure_limits[{idx}]")
        for idx, item in enumerate(raw_leaf_limits)
    )
    root_check_flow = _optional_float(
        mapping.get("root_check_mass_flow_kg_s"),
        f"{field_path}.root_check_mass_flow_kg_s",
    )
    part_load_mode = (
        _parse_enum(
            mapping["part_load_mode"],
            PartLoadMode,
            f"{field_path}.part_load_mode",
        )
        if "part_load_mode" in mapping
        else defaults.part_load_mode
    )
    zone_min_load = (
        _require_float(
            mapping["zone_min_load_fraction"],
            f"{field_path}.zone_min_load_fraction",
        )
        if "zone_min_load_fraction" in mapping
        else defaults.zone_min_load_fraction
    )
    auto_area = (
        _require_bool(
            mapping["auto_node_area_changes"],
            f"{field_path}.auto_node_area_changes",
        )
        if "auto_node_area_changes" in mapping
        else defaults.auto_node_area_changes
    )
    pressure_tol = (
        _require_float(mapping["pressure_tol_pa"], f"{field_path}.pressure_tol_pa")
        if "pressure_tol_pa" in mapping
        else defaults.pressure_tol_pa
    )
    enthalpy_tol = (
        _require_float(mapping["enthalpy_tol_j_kg"], f"{field_path}.enthalpy_tol_j_kg")
        if "enthalpy_tol_j_kg" in mapping
        else defaults.enthalpy_tol_j_kg
    )
    max_iterations = (
        _require_int(mapping["max_iterations"], f"{field_path}.max_iterations")
        if "max_iterations" in mapping
        else defaults.max_iterations
    )
    raw_criteria = mapping.get("criteria_override")
    criteria_override = (
        None
        if raw_criteria is None
        else _design_criteria_from_dict(raw_criteria, f"{field_path}.criteria_override")
    )
    zone_max_dt = _optional_float(
        mapping.get("zone_max_delta_t_sat_k"),
        f"{field_path}.zone_max_delta_t_sat_k",
    )
    try:
        return ZoneCalculationConfigSI(
            pressure_mode=pressure_mode,
            root_pressure_pa=root_pressure_pa,
            root_thermal=root_thermal,
            leaf_flows=leaf_flows,
            leaf_thermal_specs=leaf_thermal_specs,
            leaf_pressure_limits=leaf_pressure_limits,
            root_check_mass_flow_kg_s=root_check_flow,
            part_load_mode=part_load_mode,
            zone_min_load_fraction=zone_min_load,
            auto_node_area_changes=auto_area,
            pressure_tol_pa=pressure_tol,
            enthalpy_tol_j_kg=enthalpy_tol,
            max_iterations=max_iterations,
            criteria_override=criteria_override,
            zone_max_delta_t_sat_k=zone_max_dt,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _underlay_to_dict(underlay: ProjectUnderlaySI) -> dict[str, Any]:
    return {
        "image_path": underlay.image_path,
        "image_width_px": int(underlay.image_width_px),
        "image_height_px": int(underlay.image_height_px),
        "origin_world": _canvas_point_to_dict(underlay.origin_world),
        "world_units_per_image_px": float(underlay.world_units_per_image_px),
        "meters_per_world_unit": (
            None
            if underlay.meters_per_world_unit is None
            else float(underlay.meters_per_world_unit)
        ),
        "opacity": float(underlay.opacity),
        "visible": bool(underlay.visible),
        "locked": bool(underlay.locked),
        "pdf_page_index": int(underlay.pdf_page_index),
        "pdf_render_dpi": float(underlay.pdf_render_dpi),
    }


def _underlay_from_dict(raw: Any, field_path: str) -> ProjectUnderlaySI:
    mapping = _require_mapping(raw, field_path)
    image_path = _require_str(
        _require_key(mapping, "image_path", field_path),
        f"{field_path}.image_path",
    )
    if not image_path.strip():
        raise ProjectPersistenceError(
            "image_path must be a non-empty string.",
            field_path=f"{field_path}.image_path",
        )
    image_width_px = _require_int(
        _require_key(mapping, "image_width_px", field_path),
        f"{field_path}.image_width_px",
    )
    if image_width_px <= 0:
        raise ProjectPersistenceError(
            "image_width_px must be > 0.",
            field_path=f"{field_path}.image_width_px",
        )
    image_height_px = _require_int(
        _require_key(mapping, "image_height_px", field_path),
        f"{field_path}.image_height_px",
    )
    if image_height_px <= 0:
        raise ProjectPersistenceError(
            "image_height_px must be > 0.",
            field_path=f"{field_path}.image_height_px",
        )
    origin_world = (
        _canvas_point_from_dict(mapping["origin_world"], f"{field_path}.origin_world")
        if "origin_world" in mapping
        else CanvasPoint2D(0.0, 0.0)
    )
    world_units_per_image_px = (
        _require_float(
            mapping["world_units_per_image_px"],
            f"{field_path}.world_units_per_image_px",
        )
        if "world_units_per_image_px" in mapping
        else 1.0
    )
    if world_units_per_image_px <= 0.0:
        raise ProjectPersistenceError(
            "world_units_per_image_px must be > 0.0.",
            field_path=f"{field_path}.world_units_per_image_px",
        )
    meters_per_world_unit = _optional_float(
        mapping.get("meters_per_world_unit"),
        f"{field_path}.meters_per_world_unit",
    )
    if meters_per_world_unit is not None and meters_per_world_unit <= 0.0:
        raise ProjectPersistenceError(
            "meters_per_world_unit must be > 0.0 when provided.",
            field_path=f"{field_path}.meters_per_world_unit",
        )
    opacity = (
        _require_float(mapping["opacity"], f"{field_path}.opacity")
        if "opacity" in mapping
        else 0.55
    )
    if not (0.05 <= opacity <= 1.0):
        raise ProjectPersistenceError(
            "opacity must be in [0.05, 1.0].",
            field_path=f"{field_path}.opacity",
        )
    visible = (
        _require_bool(mapping["visible"], f"{field_path}.visible")
        if "visible" in mapping
        else True
    )
    locked = (
        _require_bool(mapping["locked"], f"{field_path}.locked")
        if "locked" in mapping
        else True
    )
    pdf_page_index = (
        _require_int(mapping["pdf_page_index"], f"{field_path}.pdf_page_index")
        if "pdf_page_index" in mapping
        else 0
    )
    if pdf_page_index < 0:
        raise ProjectPersistenceError(
            "pdf_page_index must be >= 0.",
            field_path=f"{field_path}.pdf_page_index",
        )
    pdf_render_dpi = (
        _require_float(mapping["pdf_render_dpi"], f"{field_path}.pdf_render_dpi")
        if "pdf_render_dpi" in mapping
        else 150.0
    )
    if pdf_render_dpi < 36.0 or pdf_render_dpi > 600.0:
        raise ProjectPersistenceError(
            "pdf_render_dpi must be within [36.0, 600.0].",
            field_path=f"{field_path}.pdf_render_dpi",
        )
    try:
        return ProjectUnderlaySI(
            image_path=image_path,
            image_width_px=image_width_px,
            image_height_px=image_height_px,
            origin_world=origin_world,
            world_units_per_image_px=world_units_per_image_px,
            meters_per_world_unit=meters_per_world_unit,
            opacity=opacity,
            visible=visible,
            locked=locked,
            pdf_page_index=pdf_page_index,
            pdf_render_dpi=pdf_render_dpi,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _zone_to_dict(zone: ProjectZoneSI) -> dict[str, Any]:
    return {
        "zone_id": zone.zone_id,
        "name": zone.name,
        "zone_type": zone.zone_type.value,
        "fluid_name": zone.fluid_name,
        "secondary_fluid": (
            None
            if zone.secondary_fluid is None
            else _secondary_fluid_to_dict(zone.secondary_fluid)
        ),
        "archetype_hint": None if zone.archetype_hint is None else zone.archetype_hint.value,
        "nodes": [_node_to_dict(node) for node in zone.nodes],
        "edges": [_edge_to_dict(edge) for edge in zone.edges],
        "calculation": _calculation_to_dict(zone.calculation),
        "engineering": (
            None
            if zone.engineering is None
            else zone_engineering_params_to_dict(zone.engineering)
        ),
        "underlay": (
            None if zone.underlay is None else _underlay_to_dict(zone.underlay)
        ),
    }


def _zone_from_dict(raw: Any, field_path: str) -> ProjectZoneSI:
    mapping = _require_mapping(raw, field_path)
    zone_id = _require_str(
        _require_key(mapping, "zone_id", field_path),
        f"{field_path}.zone_id",
    )
    name = _require_str(_require_key(mapping, "name", field_path), f"{field_path}.name")
    zone_type = _parse_enum(
        _require_key(mapping, "zone_type", field_path),
        PipelineZone,
        f"{field_path}.zone_type",
    )
    fluid_name = _optional_str(mapping.get("fluid_name"), f"{field_path}.fluid_name")
    raw_secondary = mapping.get("secondary_fluid")
    secondary_fluid = (
        None
        if raw_secondary is None
        else _secondary_fluid_from_dict(raw_secondary, f"{field_path}.secondary_fluid")
    )
    archetype_hint = _optional_enum(
        mapping.get("archetype_hint"),
        TreeArchetype,
        f"{field_path}.archetype_hint",
    )
    raw_nodes = (
        _require_sequence(mapping["nodes"], f"{field_path}.nodes")
        if "nodes" in mapping
        else []
    )
    nodes = tuple(
        _node_from_dict(item, f"{field_path}.nodes[{idx}]")
        for idx, item in enumerate(raw_nodes)
    )
    raw_edges = (
        _require_sequence(mapping["edges"], f"{field_path}.edges")
        if "edges" in mapping
        else []
    )
    edges = tuple(
        _edge_from_dict(item, f"{field_path}.edges[{idx}]")
        for idx, item in enumerate(raw_edges)
    )
    calculation = (
        _calculation_from_dict(mapping["calculation"], f"{field_path}.calculation")
        if "calculation" in mapping
        else ZoneCalculationConfigSI()
    )
    raw_eng = mapping.get("engineering")
    if raw_eng is None:
        engineering = None
    else:
        eng_map = _require_mapping(raw_eng, f"{field_path}.engineering")
        try:
            engineering = zone_engineering_params_from_dict(eng_map)
        except ElementParamsError as exc:
            raise ProjectPersistenceError(
                str(exc), field_path=f"{field_path}.engineering"
            ) from exc
    raw_underlay = mapping.get("underlay")
    underlay = (
        None
        if raw_underlay is None
        else _underlay_from_dict(raw_underlay, f"{field_path}.underlay")
    )
    try:
        return ProjectZoneSI(
            zone_id=zone_id,
            name=name,
            zone_type=zone_type,
            fluid_name=fluid_name,
            secondary_fluid=secondary_fluid,
            archetype_hint=archetype_hint,
            nodes=nodes,
            edges=edges,
            calculation=calculation,
            engineering=engineering,
            underlay=underlay,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _evaporator_link_to_dict(link: CircuitEvaporatorLinkSI) -> dict[str, Any]:
    return {
        "evaporator_key": link.evaporator_key,
        "liquid_node_id": link.liquid_node_id,
        "suction_node_id": link.suction_node_id,
    }


def _evaporator_link_from_dict(raw: Any, field_path: str) -> CircuitEvaporatorLinkSI:
    mapping = _require_mapping(raw, field_path)
    evaporator_key = _require_str(
        _require_key(mapping, "evaporator_key", field_path),
        f"{field_path}.evaporator_key",
    )
    liquid_node_id = _require_str(
        _require_key(mapping, "liquid_node_id", field_path),
        f"{field_path}.liquid_node_id",
    )
    suction_node_id = _require_str(
        _require_key(mapping, "suction_node_id", field_path),
        f"{field_path}.suction_node_id",
    )
    try:
        return CircuitEvaporatorLinkSI(
            evaporator_key=evaporator_key,
            liquid_node_id=liquid_node_id,
            suction_node_id=suction_node_id,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _circuit_to_dict(circuit: CoupledCircuitSI) -> dict[str, Any]:
    return {
        "circuit_id": circuit.circuit_id,
        "name": circuit.name,
        "fluid_name": circuit.fluid_name,
        "liquid_zone_id": circuit.liquid_zone_id,
        "suction_zone_id": circuit.suction_zone_id,
        "discharge_zone_id": circuit.discharge_zone_id,
        "evaporator_links": [
            _evaporator_link_to_dict(link) for link in circuit.evaporator_links
        ],
    }


def _circuit_from_dict(raw: Any, field_path: str) -> CoupledCircuitSI:
    mapping = _require_mapping(raw, field_path)
    circuit_id = _require_str(
        _require_key(mapping, "circuit_id", field_path),
        f"{field_path}.circuit_id",
    )
    name = _require_str(
        _require_key(mapping, "name", field_path),
        f"{field_path}.name",
    )
    fluid_name = _require_str(
        _require_key(mapping, "fluid_name", field_path),
        f"{field_path}.fluid_name",
    )
    liquid_zone_id = _optional_str(
        mapping.get("liquid_zone_id"),
        f"{field_path}.liquid_zone_id",
    )
    suction_zone_id = _optional_str(
        mapping.get("suction_zone_id"),
        f"{field_path}.suction_zone_id",
    )
    discharge_zone_id = _optional_str(
        mapping.get("discharge_zone_id"),
        f"{field_path}.discharge_zone_id",
    )
    raw_links = (
        _require_sequence(mapping["evaporator_links"], f"{field_path}.evaporator_links")
        if "evaporator_links" in mapping
        else []
    )
    evaporator_links = tuple(
        _evaporator_link_from_dict(item, f"{field_path}.evaporator_links[{l_idx}]")
        for l_idx, item in enumerate(raw_links)
    )
    try:
        return CoupledCircuitSI(
            circuit_id=circuit_id,
            name=name,
            fluid_name=fluid_name,
            liquid_zone_id=liquid_zone_id,
            suction_zone_id=suction_zone_id,
            discharge_zone_id=discharge_zone_id,
            evaporator_links=evaporator_links,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path=field_path) from exc


def _migrate_v0_to_v1(data: dict[str, Any]) -> dict[str, Any]:
    if "preferences" not in data:
        data["preferences"] = _display_preferences_to_dict(DisplayPreferencesSI())
    zones = data.get("zones")
    if isinstance(zones, list):
        for zone in zones:
            if not isinstance(zone, dict):
                continue
            nodes = zone.get("nodes")
            if isinstance(nodes, list):
                for node in nodes:
                    if isinstance(node, dict) and "canvas_pos" not in node:
                        node["canvas_pos"] = None
            edges = zone.get("edges")
            if isinstance(edges, list):
                for edge in edges:
                    if isinstance(edge, dict) and "waypoints" not in edge:
                        edge["waypoints"] = []
    data["schema_version"] = 1
    return data


_V3_ZONE_ENGINEERING_KEYS: Final[frozenset[str]] = frozenset(
    {
        "simultaneity_factor",
        "liquid_supply_p_high_pa",
        "liquid_supply_t_cond_sat_k",
        "liquid_supply_subcooling_k",
        "liquid_supply_t_k",
    }
)
_V3_EDGE_ENGINEERING_KEYS: Final[frozenset[str]] = frozenset(
    {
        "lock_diameter",
        "riser_mode",
        "auxiliary_riser_pipe",
    }
)


def _migrate_v2_to_v3(data: dict[str, Any]) -> dict[str, Any]:
    zones = data.get("zones")
    if isinstance(zones, list):
        for zone in zones:
            if not isinstance(zone, dict):
                continue
            zone_eng = zone.get("engineering")
            if isinstance(zone_eng, dict):
                zone["engineering"] = {
                    k: v for k, v in zone_eng.items() if k in _V3_ZONE_ENGINEERING_KEYS
                }
            edges = zone.get("edges")
            if isinstance(edges, list):
                for edge in edges:
                    if not isinstance(edge, dict):
                        continue
                    if "ambient_heat_w" not in edge or edge["ambient_heat_w"] is None:
                        edge["ambient_heat_w"] = 0.0
                    edge_eng = edge.get("engineering")
                    if isinstance(edge_eng, dict):
                        edge["engineering"] = {
                            k: v for k, v in edge_eng.items() if k in _V3_EDGE_ENGINEERING_KEYS
                        }
    data["schema_version"] = 3
    return data


def _migrate_v3_to_v4(data: dict[str, Any]) -> dict[str, Any]:
    if "circuits" not in data or data["circuits"] is None:
        data["circuits"] = []
    data["schema_version"] = 4
    return data


def migrate_project_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate header fields and migrate a project payload to the current schema version."""
    mapping = _require_mapping(payload, "$")
    fmt = _require_str(_require_key(mapping, "format", ""), "format")
    if fmt != PROJECT_FORMAT_ID:
        raise ProjectPersistenceError(
            f"Unsupported project format '{fmt}' (expected '{PROJECT_FORMAT_ID}').",
            field_path="format",
        )
    version = _require_int(_require_key(mapping, "schema_version", ""), "schema_version")
    if version > PROJECT_SCHEMA_VERSION or version < MIN_MIGRATABLE_SCHEMA_VERSION:
        raise UnsupportedSchemaVersionError(
            f"Unsupported schema_version {version}; supported range is "
            f"[{MIN_MIGRATABLE_SCHEMA_VERSION}, {PROJECT_SCHEMA_VERSION}].",
            field_path="schema_version",
        )
    migrated: dict[str, Any] = copy.deepcopy(dict(mapping))
    current_version = version
    while current_version < PROJECT_SCHEMA_VERSION:
        if current_version == 0:
            migrated = _migrate_v0_to_v1(migrated)
            current_version = 1
        elif current_version == 1:
            migrated = _migrate_v1_to_v2(migrated)
            current_version = 2
        elif current_version == 2:
            migrated = _migrate_v2_to_v3(migrated)
            current_version = 3
        elif current_version == 3:
            migrated = _migrate_v3_to_v4(migrated)
            current_version = 4
        else:
            raise UnsupportedSchemaVersionError(
                f"No migration handler registered for schema_version {current_version}.",
                field_path="schema_version",
            )
    return migrated


def _migrate_v1_to_v2(data: dict[str, Any]) -> dict[str, Any]:
    zones = data.get("zones")
    if isinstance(zones, list):
        for zone in zones:
            if not isinstance(zone, dict):
                continue
            if "engineering" not in zone:
                zone["engineering"] = None
            nodes = zone.get("nodes")
            if isinstance(nodes, list):
                for node in nodes:
                    if isinstance(node, dict) and "engineering" not in node:
                        node["engineering"] = None
            edges = zone.get("edges")
            if isinstance(edges, list):
                for edge in edges:
                    if isinstance(edge, dict) and "engineering" not in edge:
                        edge["engineering"] = None
    data["schema_version"] = 2
    return data


def project_to_dict(project: CoolNetProjectSI) -> dict[str, Any]:
    """Serialize a CoolNetProjectSI into a JSON-compatible dictionary."""
    if not isinstance(project, CoolNetProjectSI):
        raise ProjectPersistenceError(
            f"Expected CoolNetProjectSI, got {type(project).__name__}.",
            field_path="$",
        )
    try:
        return {
            "format": PROJECT_FORMAT_ID,
            "schema_version": PROJECT_SCHEMA_VERSION,
            "metadata": _metadata_to_dict(project.metadata),
            "preferences": _display_preferences_to_dict(project.preferences),
            "zones": [_zone_to_dict(zone) for zone in project.zones],
            "circuits": [_circuit_to_dict(circuit) for circuit in project.circuits],
        }
    except (CatalogError, KeyError, ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(
            f"Failed to serialize project: {exc}",
            field_path="$",
        ) from exc


def project_from_dict(payload: Mapping[str, Any]) -> CoolNetProjectSI:
    """Validate, migrate, and deserialize a project dictionary into CoolNetProjectSI."""
    migrated = migrate_project_payload(payload)
    metadata = _metadata_from_dict(
        _require_key(migrated, "metadata", ""),
        "metadata",
    )
    preferences = _display_preferences_from_dict(
        _require_key(migrated, "preferences", ""),
        "preferences",
    )
    raw_zones = _require_sequence(
        _require_key(migrated, "zones", ""),
        "zones",
    )
    zones = tuple(
        _zone_from_dict(item, f"zones[{idx}]")
        for idx, item in enumerate(raw_zones)
    )
    raw_circuits = (
        _require_sequence(migrated["circuits"], "circuits")
        if "circuits" in migrated
        else []
    )
    circuits = tuple(
        _circuit_from_dict(item, f"circuits[{idx}]")
        for idx, item in enumerate(raw_circuits)
    )
    try:
        return CoolNetProjectSI(
            metadata=metadata,
            preferences=preferences,
            zones=zones,
            circuits=circuits,
        )
    except (ProjectModelError, TypeError, ValueError) as exc:
        raise ProjectPersistenceError(str(exc), field_path="$") from exc


def project_to_json(project: CoolNetProjectSI) -> str:
    """Serialize CoolNetProjectSI to deterministic UTF-8 JSON without NaN/Inf."""
    payload = project_to_dict(project)
    try:
        return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise ProjectPersistenceError(
            f"Failed to encode project to JSON: {exc}",
            field_path="$",
        ) from exc


def _reject_json_constant(token: str) -> Any:
    raise ProjectPersistenceError(
        f"Non-standard JSON numeric constant is not allowed: '{token}'.",
        field_path="$",
    )


def project_from_json(raw_json: str) -> CoolNetProjectSI:
    """Parse and deserialize a .coolnet.json string into CoolNetProjectSI."""
    if not isinstance(raw_json, str):
        raise ProjectPersistenceError(
            f"Expected JSON string, got {type(raw_json).__name__}.",
            field_path="$",
        )
    try:
        parsed = json.loads(raw_json, parse_constant=_reject_json_constant)
    except json.JSONDecodeError as exc:
        raise ProjectPersistenceError(
            f"Invalid JSON syntax at line {exc.lineno}, column {exc.colno}: {exc.msg}.",
            field_path="$",
        ) from exc
    if not isinstance(parsed, Mapping):
        raise ProjectPersistenceError(
            f"Root JSON value must be an object, got {type(parsed).__name__}.",
            field_path="$",
        )
    return project_from_dict(parsed)


def get_autosave_path(project_path: Path | str) -> Path:
    """Return the sidecar autosave path corresponding to a given project file path."""
    path = Path(project_path)
    name = path.name
    if name.endswith(_PROJECT_FILE_SUFFIX):
        stem = name[: -len(_PROJECT_FILE_SUFFIX)]
        return path.with_name(f"{stem}{AUTOSAVE_SUFFIX}")
    if name.endswith(_GENERIC_JSON_SUFFIX):
        stem = name[: -len(_GENERIC_JSON_SUFFIX)]
        return path.with_name(f"{stem}{_GENERIC_AUTOSAVE_SUFFIX}")
    return path.with_name(f"{name}{_GENERIC_AUTOSAVE_SUFFIX}")


def _atomic_write_text(target_path: Path, content: str) -> Path:
    tmp_path: Path | None = None
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target_path.parent,
            prefix=f".{target_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except OSError as exc:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise ProjectPersistenceError(
            f"Atomic write failed for '{target_path}': {exc}",
        ) from exc
    return target_path


def save_project_file(
    project: CoolNetProjectSI,
    path: Path | str,
    *,
    clear_autosave: bool = True,
) -> Path:
    """Atomically write project to disk and optionally remove its autosave sidecar."""
    target_path = Path(path)
    serialized = project_to_json(project)
    _atomic_write_text(target_path, serialized)
    if clear_autosave:
        discard_autosave_file(target_path)
    return target_path


def load_project_file(path: Path | str) -> CoolNetProjectSI:
    """Read and deserialize a project file from disk."""
    target_path = Path(path)
    try:
        raw_json = target_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProjectPersistenceError(
            f"Failed to read project file '{target_path}': {exc}",
        ) from exc
    return project_from_json(raw_json)


def save_autosave_file(project: CoolNetProjectSI, project_path: Path | str) -> Path:
    """Atomically write an emergency autosave sidecar without modifying the main file."""
    autosave_path = get_autosave_path(project_path)
    serialized = project_to_json(project)
    _atomic_write_text(autosave_path, serialized)
    return autosave_path


def has_autosave_file(project_path: Path | str) -> bool:
    """Return True if an autosave sidecar file exists for project_path."""
    return get_autosave_path(project_path).is_file()


def load_autosave_file(project_path: Path | str) -> CoolNetProjectSI:
    """Load and deserialize the autosave sidecar associated with project_path."""
    return load_project_file(get_autosave_path(project_path))


def discard_autosave_file(project_path: Path | str) -> bool:
    """Remove the autosave sidecar if present and return True, otherwise False."""
    autosave_path = get_autosave_path(project_path)
    if not autosave_path.exists():
        return False
    try:
        autosave_path.unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ProjectPersistenceError(
            f"Failed to delete autosave file '{autosave_path}': {exc}",
        ) from exc
    return True