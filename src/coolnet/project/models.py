"""Niemutowalny model dokumentu projektu wielostrefowego CoolNet (układ SI, Poziom A)."""

# Łatka E501: zawinięto 10 linii przekraczających limit 100 znaków (ruff check)
# bez jakiejkolwiek zmiany logiki walidacji, kontraktów publicznych ani sygnatur.

import math
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Final, TypeGuard

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import PipeSnapshotSI, normalize_fluid_token
from coolnet.core.cycle_balance import CycleMode
from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_solver import (
    DEFAULT_NETWORK_ENTHALPY_TOL_J_KG,
    DEFAULT_NETWORK_MAX_ITER,
    DEFAULT_NETWORK_PRESSURE_TOL_PA,
    LeafPressureLimitSI,
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone, ZoneDesignCriteriaSI
from coolnet.core.thermo import ThermoError, resolve_fluid
from coolnet.core.units import P_ATM_MAX_PA, P_ATM_MIN_PA, STANDARD_ATMOSPHERE_PA
from coolnet.core.validation import ValidationIssue, ValidationSeverity
from coolnet.project.element_params import (
    EdgeEngineeringParamsSI,
    ElementParamsError,
    NodeEngineeringParamsSI,
    ZoneEngineeringParamsSI,
    validate_edge_engineering_params_si,
    validate_node_engineering_params_si,
    validate_zone_engineering_params_si,
)

PROJECT_FORMAT_ID: Final[str] = "coolnet-project"
PROJECT_SCHEMA_VERSION: Final[int] = 4
PHASE2_DISABLED_FLUIDS: Final[frozenset[str]] = frozenset({"R744", "R717"})
_PHASE2_DISABLED_TOKENS: Final[dict[str, str]] = {
    "CO2": "R744",
    "R744": "R744",
    "NH3": "R717",
    "AMMONIA": "R717",
    "R717": "R717",
}
_DISALLOWED_CIRCUIT_CANONICAL_FLUIDS: Final[frozenset[str]] = frozenset(
    {"R744", "R717", "Water", "R718"}
)


def _is_phase2_disabled_fluid(fluid_name: str) -> bool:
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        return False
    try:
        canonical = resolve_fluid(fluid_name).canonical_name
    except ThermoError:
        token = normalize_fluid_token(fluid_name)
        canonical = _PHASE2_DISABLED_TOKENS.get(token, token)
    return canonical in PHASE2_DISABLED_FLUIDS


class ProjectModelError(ValueError):
    """Wyjątek naruszenia niezmienników Poziomu A modelu projektu CoolNet."""

    def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None:
        normalized = tuple(issues)
        if not normalized:
            raise ValueError("ProjectModelError wymaga co najmniej jednego ValidationIssue.")
        self.issues: tuple[ValidationIssue, ...] = normalized
        msg = "; ".join(
            f"[{iss.code}] {iss.field}: {iss.message}"
            if iss.field
            else f"[{iss.code}] {iss.message}"
            for iss in normalized
        )
        super().__init__(msg)


def _is_real(val: object) -> TypeGuard[int | float]:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_int(val: object) -> TypeGuard[int]:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_non_empty_str(val: object) -> TypeGuard[str]:
    return isinstance(val, str) and bool(val.strip())


def _issue(code: str, field: str, message: str) -> ValidationIssue:
    return ValidationIssue(
        code=code, field=field, message=message, severity=ValidationSeverity.ERROR
    )


def _req_str(val: object, field: str, issues: list[ValidationIssue]) -> None:
    if not _is_non_empty_str(val):
        issues.append(_issue("INVALID_STRING", field, "Wymagany niepusty napis."))


def _req_real(
    val: object,
    field: str,
    issues: list[ValidationIssue],
    *,
    gt: float | None = None,
    ge: float | None = None,
    le: float | None = None,
) -> None:
    if not _is_real(val):
        issues.append(_issue("INVALID_NUMBER", field, "Wymagana skończona liczba rzeczywista."))
    elif (
        (gt is not None and val <= gt)
        or (ge is not None and val < ge)
        or (le is not None and val > le)
    ):
        issues.append(_issue("OUT_OF_RANGE", field, f"Wartość {val} poza dozwolonym zakresem."))


def _check_thermal_spec(spec: object, field: str, issues: list[ValidationIssue]) -> None:
    if not isinstance(spec, ThermalBoundarySpecSI):
        issues.append(_issue("INVALID_THERMAL_SPEC", field, "Oczekiwano ThermalBoundarySpecSI."))
        return
    for attr in ("t_k", "enthalpy_j_kg", "superheat_k", "subcooling_k", "quality"):
        val = getattr(spec, attr)
        if val is not None:
            _req_real(val, f"{field}.{attr}", issues)
    if spec.t_k is not None and _is_real(spec.t_k) and spec.t_k <= 0.0:
        issues.append(_issue("OUT_OF_RANGE", f"{field}.t_k", "Wymagane t_k > 0.0 K."))
    if spec.quality is not None and _is_real(spec.quality) and not (0.0 <= spec.quality <= 1.0):
        issues.append(_issue("OUT_OF_RANGE", f"{field}.quality", "Wymagane quality w [0.0, 1.0]."))


@dataclass(frozen=True, slots=True)
class CanvasPoint2D:
    """Punkt 2D na płótnie schematu instalacji."""

    x: float
    y: float

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        _req_real(self.x, "x", issues)
        _req_real(self.y, "y", issues)
        if issues:
            raise ProjectModelError(issues)


@dataclass(frozen=True)
class ProjectUnderlaySI:
    image_path: str
    image_width_px: int
    image_height_px: int
    origin_world: CanvasPoint2D = CanvasPoint2D(0.0, 0.0)
    world_units_per_image_px: float = 1.0
    meters_per_world_unit: float | None = None
    opacity: float = 0.55
    visible: bool = True
    locked: bool = True
    pdf_page_index: int = 0
    pdf_render_dpi: float = 150.0

    def __post_init__(self) -> None:
        validate_project_underlay_si(self)


def validate_project_underlay_si(underlay: ProjectUnderlaySI) -> None:
    issues: list[ValidationIssue] = []
    if not isinstance(underlay, ProjectUnderlaySI):
        raise ProjectModelError(
            [_issue("INVALID_UNDERLAY", "underlay", "Expected ProjectUnderlaySI.")]
        )
    _req_str(underlay.image_path, "image_path", issues)
    if not _is_int(underlay.image_width_px) or underlay.image_width_px <= 0:
        issues.append(
            _issue("INVALID_WIDTH_PX", "image_width_px", "Expected positive integer.")
        )
    if not _is_int(underlay.image_height_px) or underlay.image_height_px <= 0:
        issues.append(
            _issue("INVALID_HEIGHT_PX", "image_height_px", "Expected positive integer.")
        )
    if not isinstance(underlay.origin_world, CanvasPoint2D):
        issues.append(
            _issue("INVALID_ORIGIN_WORLD", "origin_world", "Expected CanvasPoint2D.")
        )
    else:
        _req_real(underlay.origin_world.x, "origin_world.x", issues)
        _req_real(underlay.origin_world.y, "origin_world.y", issues)
    _req_real(
        underlay.world_units_per_image_px,
        "world_units_per_image_px",
        issues,
        gt=0.0,
    )
    if underlay.meters_per_world_unit is not None:
        _req_real(
            underlay.meters_per_world_unit,
            "meters_per_world_unit",
            issues,
            gt=0.0,
        )
    _req_real(underlay.opacity, "opacity", issues, ge=0.05, le=1.0)
    if not isinstance(underlay.visible, bool):
        issues.append(_issue("INVALID_BOOL", "visible", "Expected bool."))
    if not isinstance(underlay.locked, bool):
        issues.append(_issue("INVALID_BOOL", "locked", "Expected bool."))
    if not _is_int(underlay.pdf_page_index) or underlay.pdf_page_index < 0:
        issues.append(
            _issue(
                "INVALID_PDF_PAGE_INDEX",
                "pdf_page_index",
                "Expected non-negative integer.",
            )
        )
    _req_real(underlay.pdf_render_dpi, "pdf_render_dpi", issues, ge=36.0, le=600.0)
    if issues:
        raise ProjectModelError(issues)


@dataclass(frozen=True, slots=True)
class DisplayPreferencesSI:
    """Preferencje jednostek prezentacji oraz ciśnienie atmosferyczne projektu w SI."""

    p_atm_pa: float = STANDARD_ATMOSPHERE_PA
    pressure_unit: str = "bar(a)"
    pressure_drop_unit: str = "kPa"
    temperature_unit: str = "°C"
    temp_delta_unit: str = "K"
    length_unit: str = "m"
    diameter_unit: str = "mm"
    mass_flow_unit: str = "kg/h"
    power_unit: str = "kW"

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        _req_real(self.p_atm_pa, "p_atm_pa", issues, ge=P_ATM_MIN_PA, le=P_ATM_MAX_PA)
        for attr in (
            "pressure_unit",
            "pressure_drop_unit",
            "temperature_unit",
            "temp_delta_unit",
            "length_unit",
            "diameter_unit",
            "mass_flow_unit",
            "power_unit",
        ):
            _req_str(getattr(self, attr), attr, issues)
        if issues:
            raise ProjectModelError(issues)


@dataclass(frozen=True, slots=True)
class ProjectMetadataSI:
    """Metadane identyfikacyjne i czasowe dokumentu projektu."""

    project_id: str
    name: str
    author: str = ""
    description: str = ""
    created_at_utc: str = ""
    updated_at_utc: str = ""

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        for attr in ("project_id", "name", "created_at_utc", "updated_at_utc"):
            _req_str(getattr(self, attr), attr, issues)
        for attr in ("author", "description"):
            if not isinstance(getattr(self, attr), str):
                issues.append(_issue("INVALID_STRING", attr, "Wymagany obiekt typu str."))
        if issues:
            raise ProjectModelError(issues)


@dataclass(frozen=True, slots=True)
class ProjectNodeSI:
    """Węzeł sieci rurociągów w strefie projektu."""

    node_id: str
    role: NodeRole
    label: str = ""
    elevation_m: float | None = None
    canvas_pos: CanvasPoint2D | None = None
    symbol_kind: str | None = None
    engineering: NodeEngineeringParamsSI | None = None

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        _req_str(self.node_id, "node_id", issues)
        if not isinstance(self.role, NodeRole):
            issues.append(_issue("INVALID_NODE_ROLE", "role", "Wymagana instancja NodeRole."))
        if not isinstance(self.label, str):
            issues.append(_issue("INVALID_STRING", "label", "Wymagany napis str."))
        if self.elevation_m is not None:
            _req_real(self.elevation_m, "elevation_m", issues)
        if self.canvas_pos is not None and not isinstance(self.canvas_pos, CanvasPoint2D):
            issues.append(_issue("INVALID_CANVAS_POS", "canvas_pos", "Wymagany CanvasPoint2D."))
        if self.symbol_kind is not None:
            _req_str(self.symbol_kind, "symbol_kind", issues)
        if self.engineering is not None:
            try:
                validate_node_engineering_params_si(self.engineering)
            except ElementParamsError as exc:
                issues.append(_issue("INVALID_NODE_ENGINEERING", "engineering", str(exc)))
        if issues:
            raise ProjectModelError(issues)


@dataclass(frozen=True, slots=True)
class ProjectEdgeSI:
    """Skierowany odcinek rurociągu łączący dwa węzły strefy w układzie SI."""

    edge_id: str
    source_node_id: str
    target_node_id: str
    pipe: PipeSnapshotSI
    length_m: float
    elevation_change_m: float | None = None
    fittings: tuple[InstalledFittingSI, ...] = ()
    area_changes: tuple[AreaChangeSpecSI, ...] = ()
    zeta_extra: float = 0.0
    ambient_heat_w: float = 0.0
    waypoints: tuple[CanvasPoint2D, ...] = ()
    label_offset: CanvasPoint2D | None = None
    engineering: EdgeEngineeringParamsSI | None = None

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        _req_str(self.edge_id, "edge_id", issues)
        _req_str(self.source_node_id, "source_node_id", issues)
        _req_str(self.target_node_id, "target_node_id", issues)
        if _is_non_empty_str(self.source_node_id) and self.source_node_id == self.target_node_id:
            issues.append(_issue("SELF_LOOP", "target_node_id", "Zakaz pętli własnej krawędzi."))
        if not isinstance(self.pipe, PipeSnapshotSI):
            issues.append(_issue("INVALID_PIPE", "pipe", "Wymagana instancja PipeSnapshotSI."))
        else:
            _req_real(self.pipe.inner_diameter_m, "pipe.inner_diameter_m", issues, gt=0.0)
            _req_real(self.pipe.outer_diameter_m, "pipe.outer_diameter_m", issues, gt=0.0)
            if (
                _is_real(self.pipe.inner_diameter_m)
                and _is_real(self.pipe.outer_diameter_m)
                and self.pipe.outer_diameter_m <= self.pipe.inner_diameter_m
            ):
                issues.append(_issue("INVALID_PIPE_GEOMETRY", "pipe", "Wymagane d_out > d_in."))
        _req_real(self.length_m, "length_m", issues, gt=0.0)
        if self.elevation_change_m is not None:
            _req_real(self.elevation_change_m, "elevation_change_m", issues)
        if not isinstance(self.fittings, tuple):
            issues.append(_issue("INVALID_FITTINGS", "fittings", "Wymagana krotka kształtek."))
        else:
            # [FIX] Zawinieto wywolania _issue przekraczajace 100 znakow w walidacji
            # ProjectEdgeSI.__post_init__, aby spelnic limit dlugosci linii ruff E501
            # bez zmiany kodow bledow, nazw pol ani komunikatow walidacyjnych.
            for idx, fit in enumerate(self.fittings):
                if not isinstance(fit, InstalledFittingSI):
                    issues.append(_issue("INVALID_FITTING", f"fittings[{idx}]", "Błędny typ."))
                elif not _is_int(fit.count) or fit.count < 1:
                    issues.append(
                        _issue("INVALID_COUNT", f"fittings[{idx}].count", "Wymagane >=1.")
                    )
        if not isinstance(self.area_changes, tuple) or not all(
            isinstance(ac, AreaChangeSpecSI) for ac in self.area_changes
        ):
            issues.append(
                _issue("INVALID_AREA_CHANGES", "area_changes", "Błędne zmiany przekroju.")
            )
        _req_real(self.zeta_extra, "zeta_extra", issues, ge=0.0)
        _req_real(self.ambient_heat_w, "ambient_heat_w", issues)
        if not isinstance(self.waypoints, tuple) or not all(
            isinstance(pt, CanvasPoint2D) for pt in self.waypoints
        ):
            issues.append(
                _issue("INVALID_WAYPOINTS", "waypoints", "Wymagane punkty CanvasPoint2D.")
            )
        if self.label_offset is not None:
            if not isinstance(self.label_offset, CanvasPoint2D):
                issues.append(
                    _issue(
                        "INVALID_LABEL_OFFSET",
                        "label_offset",
                        "Expected CanvasPoint2D.",
                    )
                )
            else:
                _req_real(self.label_offset.x, "label_offset.x", issues)
                _req_real(self.label_offset.y, "label_offset.y", issues)
        if self.engineering is not None:
            try:
                validate_edge_engineering_params_si(self.engineering)
            except ElementParamsError as exc:
                issues.append(_issue("INVALID_EDGE_ENGINEERING", "engineering", str(exc)))
        if issues:
            raise ProjectModelError(issues)


@dataclass(frozen=True, slots=True)
class ZoneCalculationConfigSI:
    """Warunki brzegowe i parametry numeryczne solvera dla pojedynczej strefy."""

    pressure_mode: NetworkPressureMode = NetworkPressureMode.CONVERGING_KNOWN_ROOT
    root_pressure_pa: float | None = None
    root_thermal: ThermalBoundarySpecSI | None = None
    leaf_flows: tuple[LeafFlowBoundarySI, ...] = ()
    leaf_thermal_specs: tuple[LeafThermalBoundarySI, ...] = ()
    leaf_pressure_limits: tuple[LeafPressureLimitSI, ...] = ()
    root_check_mass_flow_kg_s: float | None = None
    part_load_mode: PartLoadMode = PartLoadMode.PROPORTIONAL
    zone_min_load_fraction: float = 1.0
    auto_node_area_changes: bool = True
    pressure_tol_pa: float = DEFAULT_NETWORK_PRESSURE_TOL_PA
    enthalpy_tol_j_kg: float = DEFAULT_NETWORK_ENTHALPY_TOL_J_KG
    max_iterations: int = DEFAULT_NETWORK_MAX_ITER
    criteria_override: ZoneDesignCriteriaSI | None = None
    zone_max_delta_t_sat_k: float | None = None

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        if not isinstance(self.pressure_mode, NetworkPressureMode):
            issues.append(_issue("INVALID_ENUM", "pressure_mode", "Błędny NetworkPressureMode."))
        if not isinstance(self.part_load_mode, PartLoadMode):
            issues.append(_issue("INVALID_ENUM", "part_load_mode", "Błędny PartLoadMode."))
        if self.root_pressure_pa is not None:
            _req_real(self.root_pressure_pa, "root_pressure_pa", issues, gt=0.0)
        if self.root_thermal is not None:
            _check_thermal_spec(self.root_thermal, "root_thermal", issues)
        if self.root_check_mass_flow_kg_s is not None:
            _req_real(self.root_check_mass_flow_kg_s, "root_check_mass_flow_kg_s", issues, ge=0.0)
        _req_real(self.zone_min_load_fraction, "zone_min_load_fraction", issues, gt=0.0, le=1.0)
        if not isinstance(self.auto_node_area_changes, bool):
            issues.append(_issue("INVALID_BOOL", "auto_node_area_changes", "Wymagany bool."))
        _req_real(self.pressure_tol_pa, "pressure_tol_pa", issues, gt=0.0)
        _req_real(self.enthalpy_tol_j_kg, "enthalpy_tol_j_kg", issues, gt=0.0)
        if not _is_int(self.max_iterations) or self.max_iterations < 1:
            issues.append(_issue("INVALID_MAX_ITER", "max_iterations", "Wymagane int >= 1."))
        if self.criteria_override is not None and not isinstance(
            self.criteria_override, ZoneDesignCriteriaSI
        ):
            issues.append(_issue("INVALID_CRITERIA", "criteria_override", "Błędne kryteria."))
        if self.zone_max_delta_t_sat_k is not None:
            _req_real(self.zone_max_delta_t_sat_k, "zone_max_delta_t_sat_k", issues, gt=0.0)
        self._validate_leaf_collections(issues)
        if issues:
            raise ProjectModelError(issues)

    def _validate_leaf_collections(self, issues: list[ValidationIssue]) -> None:
        if not isinstance(self.leaf_flows, tuple):
            issues.append(_issue("INVALID_TUPLE", "leaf_flows", "Wymagana krotka."))
        else:
            seen: set[str] = set()
            for i, lf in enumerate(self.leaf_flows):
                if not isinstance(lf, LeafFlowBoundarySI):
                    issues.append(_issue("INVALID_ITEM", f"leaf_flows[{i}]", "Błędny typ."))
                    continue
                _req_str(lf.node_id, f"leaf_flows[{i}].node_id", issues)
                if lf.node_id in seen:
                    issues.append(_issue("DUPLICATE_NODE_ID", "leaf_flows", lf.node_id))
                seen.add(lf.node_id)
                _req_real(lf.nominal_mass_flow_kg_s, f"leaf_flows[{i}].flow", issues, ge=0.0)
                _req_real(lf.min_load_fraction, f"leaf_flows[{i}].min_load", issues, gt=0.0, le=1.0)
                if lf.inlet_enthalpy_j_kg is not None:
                    _req_real(lf.inlet_enthalpy_j_kg, f"leaf_flows[{i}].enthalpy", issues)
        if not isinstance(self.leaf_thermal_specs, tuple):
            issues.append(_issue("INVALID_TUPLE", "leaf_thermal_specs", "Wymagana krotka."))
        else:
            seen_t: set[str] = set()
            for i, lt in enumerate(self.leaf_thermal_specs):
                if not isinstance(lt, LeafThermalBoundarySI):
                    issues.append(_issue("INVALID_ITEM", f"leaf_thermal_specs[{i}]", "Błędny typ."))
                    continue
                _req_str(lt.node_id, f"leaf_thermal_specs[{i}].node_id", issues)
                if lt.node_id in seen_t:
                    issues.append(_issue("DUPLICATE_NODE_ID", "leaf_thermal_specs", lt.node_id))
                seen_t.add(lt.node_id)
                _check_thermal_spec(lt.thermal, f"leaf_thermal_specs[{i}].thermal", issues)
        if not isinstance(self.leaf_pressure_limits, tuple):
            issues.append(_issue("INVALID_TUPLE", "leaf_pressure_limits", "Wymagana krotka."))
        else:
            seen_p: set[str] = set()
            # [FIX] Zawinieto linie komunikatu bledu dla leaf_pressure_limits do limitu
            # 100 znakow wymaganego przez konfiguracje lintera ruff (E501).
            for i, lp in enumerate(self.leaf_pressure_limits):
                if not isinstance(lp, LeafPressureLimitSI):
                    issues.append(
                        _issue("INVALID_ITEM", f"leaf_pressure_limits[{i}]", "Błędny typ.")
                    )
                    continue
                _req_str(lp.node_id, f"leaf_pressure_limits[{i}].node_id", issues)
                if lp.node_id in seen_p:
                    issues.append(_issue("DUPLICATE_NODE_ID", "leaf_pressure_limits", lp.node_id))
                seen_p.add(lp.node_id)
                _req_real(lp.pressure_pa, f"leaf_pressure_limits[{i}].pressure_pa", issues, gt=0.0)


@dataclass(frozen=True, slots=True)
class ProjectZoneSI:
    """Strefa rurociągowa projektu CoolNet w układzie SI (szkic lub gotowa sieć)."""

    zone_id: str
    name: str
    zone_type: PipelineZone
    fluid_name: str | None = None
    secondary_fluid: SecondaryFluidSpecSI | None = None
    archetype_hint: TreeArchetype | None = None
    nodes: tuple[ProjectNodeSI, ...] = ()
    edges: tuple[ProjectEdgeSI, ...] = ()
    calculation: ZoneCalculationConfigSI = ZoneCalculationConfigSI()
    engineering: ZoneEngineeringParamsSI | None = None
    underlay: ProjectUnderlaySI | None = None

    def __post_init__(self) -> None:
        validate_zone_document_si(self)

    def get_node(self, node_id: str) -> ProjectNodeSI:
        """Zwraca węzeł o podanym identyfikatorze lub rzuca KeyError."""
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise KeyError(node_id)

    def get_edge(self, edge_id: str) -> ProjectEdgeSI:
        """Zwraca krawędź o podanym identyfikatorze lub rzuca KeyError."""
        for edge in self.edges:
            if edge.edge_id == edge_id:
                return edge
        raise KeyError(edge_id)


@dataclass(frozen=True, slots=True)
class CircuitEvaporatorLinkSI:
    evaporator_key: str
    liquid_node_id: str
    suction_node_id: str

    def __post_init__(self) -> None:
        issues: list[ValidationIssue] = []
        _req_str(self.evaporator_key, "evaporator_key", issues)
        _req_str(self.liquid_node_id, "liquid_node_id", issues)
        _req_str(self.suction_node_id, "suction_node_id", issues)
        if issues:
            raise ProjectModelError(issues)


@dataclass(frozen=True, slots=True)
class CoupledCircuitSI:
    circuit_id: str
    name: str
    fluid_name: str
    liquid_zone_id: str | None = None
    suction_zone_id: str | None = None
    discharge_zone_id: str | None = None
    evaporator_links: tuple[CircuitEvaporatorLinkSI, ...] = ()

    def __post_init__(self) -> None:
        validate_coupled_circuit_si(self)

    @property
    def zone_ids(self) -> tuple[str, ...]:
        return tuple(
            zid
            for zid in (self.liquid_zone_id, self.suction_zone_id, self.discharge_zone_id)
            if zid is not None
        )


@dataclass(frozen=True, slots=True)
class CoolNetProjectSI:
    """Główny niemutowalny dokument wielostrefowego projektu CoolNet w SI."""

    metadata: ProjectMetadataSI
    preferences: DisplayPreferencesSI = DisplayPreferencesSI()
    zones: tuple[ProjectZoneSI, ...] = ()
    circuits: tuple[CoupledCircuitSI, ...] = ()

    def __post_init__(self) -> None:
        validate_project_si(self)

    def get_zone(self, zone_id: str) -> ProjectZoneSI:
        """Zwraca strefę o podanym identyfikatorze lub rzuca KeyError."""
        for zone in self.zones:
            if zone.zone_id == zone_id:
                return zone
        raise KeyError(zone_id)

    def get_circuit(self, circuit_id: str) -> CoupledCircuitSI:
        for circuit in self.circuits:
            if circuit.circuit_id == circuit_id:
                return circuit
        raise KeyError(circuit_id)

    def find_circuit_for_zone(self, zone_id: str) -> CoupledCircuitSI | None:
        for circuit in self.circuits:
            if zone_id in circuit.zone_ids:
                return circuit
        return None


def utc_now_iso() -> str:
    """Zwraca bieżący znacznik czasu UTC w formacie ISO-8601."""
    return datetime.now(UTC).isoformat()


def validate_zone_document_si(zone: ProjectZoneSI) -> None:
    """Waliduje spójność dokumentową i referencyjną strefy (Poziom A)."""
    issues: list[ValidationIssue] = []
    _req_str(zone.zone_id, "zone_id", issues)
    _req_str(zone.name, "name", issues)
    if not isinstance(zone.zone_type, PipelineZone):
        issues.append(_issue("INVALID_ZONE_TYPE", "zone_type", "Wymagany PipelineZone."))
    if zone.archetype_hint is not None and not isinstance(zone.archetype_hint, TreeArchetype):
        issues.append(_issue("INVALID_ARCHETYPE", "archetype_hint", "Wymagany TreeArchetype."))
    if zone.engineering is not None:
        try:
            validate_zone_engineering_params_si(zone.engineering)
        except ElementParamsError as exc:
            issues.append(_issue("INVALID_ZONE_ENGINEERING", "engineering", str(exc)))
    if zone.fluid_name is not None and zone.secondary_fluid is not None:
        issues.append(_issue("CONFLICTING_FLUIDS", "fluid_name", "Wykluczające się czynniki."))
    if zone.fluid_name is not None:
        _req_str(zone.fluid_name, "fluid_name", issues)
        if _is_phase2_disabled_fluid(zone.fluid_name):
            issues.append(
                _issue(
                    "UNSUPPORTED_PHASE2_FLUID",
                    "fluid_name",
                    f"Fluid {zone.fluid_name!r} is disabled in Phase 2.",
                )
            )
    if zone.secondary_fluid is not None:
        if not isinstance(zone.secondary_fluid, SecondaryFluidSpecSI):
            issues.append(_issue("INVALID_SECONDARY", "secondary_fluid", "Błędny typ glikolu."))
        else:
            carrier = getattr(zone.secondary_fluid.carrier, "value", zone.secondary_fluid.carrier)
            _req_str(carrier, "secondary_fluid.carrier", issues)
            _req_real(
                zone.secondary_fluid.mass_fraction,
                "secondary_fluid.mass_fraction",
                issues,
                ge=0.0,
                le=0.6,
            )
    node_ids: set[str] = set()
    evap_keys: set[str] = set()
    if not isinstance(zone.nodes, tuple):
        issues.append(_issue("INVALID_NODES", "nodes", "Wymagana krotka węzłów."))
    else:
        for node in zone.nodes:
            if not isinstance(node, ProjectNodeSI):
                issues.append(_issue("INVALID_NODE", "nodes", "Wymagany ProjectNodeSI."))
            else:
                if node.node_id in node_ids:
                    issues.append(_issue("DUPLICATE_NODE_ID", "nodes", node.node_id))
                else:
                    node_ids.add(node.node_id)
                if node.symbol_kind is not None:
                    _req_str(node.symbol_kind, f"nodes[{node.node_id}].symbol_kind", issues)
                if node.engineering is not None:
                    try:
                        v_eng = validate_node_engineering_params_si(node.engineering)
                    except ElementParamsError as exc:
                        issues.append(
                            _issue(
                                "INVALID_NODE_ENGINEERING",
                                f"nodes[{node.node_id}].engineering",
                                str(exc),
                            )
                        )
                    else:
                        if (
                            v_eng.condenser is not None
                            and v_eng.condenser.is_transcritical_gas_cooler is True
                        ):
                            issues.append(
                                _issue(
                                    "TRANSCRITICAL_MODE_DISABLED",
                                    (
                                        f"nodes[{node.node_id}].engineering"
                                        ".condenser.is_transcritical_gas_cooler"
                                    ),
                                    "Transcritical gas cooler mode is disabled in Phase 2.",
                                )
                            )
                        if v_eng.evaporator is not None:
                            if v_eng.evaporator.cycle_mode == CycleMode.TRANSCRITICAL_DX:
                                issues.append(
                                    _issue(
                                        "TRANSCRITICAL_MODE_DISABLED",
                                        (
                                            f"nodes[{node.node_id}].engineering"
                                            ".evaporator.cycle_mode"
                                        ),
                                        "Transcritical DX mode is disabled in Phase 2.",
                                    )
                                )
                            if v_eng.evaporator.evaporator_key is not None:
                                if v_eng.evaporator.evaporator_key in evap_keys:
                                    issues.append(
                                        _issue(
                                            "DUPLICATE_EVAPORATOR_KEY",
                                            (
                                                f"nodes[{node.node_id}].engineering"
                                                ".evaporator.evaporator_key"
                                            ),
                                            v_eng.evaporator.evaporator_key,
                                        )
                                    )
                                else:
                                    evap_keys.add(v_eng.evaporator.evaporator_key)
    edge_ids: set[str] = set()
    if not isinstance(zone.edges, tuple):
        issues.append(_issue("INVALID_EDGES", "edges", "Wymagana krotka krawędzi."))
    else:
        for edge in zone.edges:
            if not isinstance(edge, ProjectEdgeSI):
                issues.append(_issue("INVALID_EDGE", "edges", "Wymagany ProjectEdgeSI."))
                continue
            if edge.edge_id in edge_ids:
                issues.append(_issue("DUPLICATE_EDGE_ID", "edges", edge.edge_id))
            else:
                edge_ids.add(edge.edge_id)
            if edge.source_node_id not in node_ids:
                issues.append(_issue("DANGLING_SOURCE_NODE", "edges", edge.source_node_id))
            if edge.target_node_id not in node_ids:
                issues.append(_issue("DANGLING_TARGET_NODE", "edges", edge.target_node_id))
            if edge.label_offset is not None:
                if not isinstance(edge.label_offset, CanvasPoint2D):
                    issues.append(
                        _issue(
                            "INVALID_LABEL_OFFSET",
                            f"edges[{edge.edge_id}].label_offset",
                            "Expected CanvasPoint2D.",
                        )
                    )
                else:
                    _req_real(
                        edge.label_offset.x,
                        f"edges[{edge.edge_id}].label_offset.x",
                        issues,
                    )
                    _req_real(
                        edge.label_offset.y,
                        f"edges[{edge.edge_id}].label_offset.y",
                        issues,
                    )
            if edge.engineering is not None:
                try:
                    validate_edge_engineering_params_si(edge.engineering)
                except ElementParamsError as exc:
                    issues.append(
                        _issue(
                            "INVALID_EDGE_ENGINEERING",
                            f"edges[{edge.edge_id}].engineering",
                            str(exc),
                        )
                    )
    if not isinstance(zone.calculation, ZoneCalculationConfigSI):
        issues.append(_issue("INVALID_CALC", "calculation", "Wymagany ZoneCalculationConfigSI."))
    else:
        for lf in zone.calculation.leaf_flows:
            if lf.node_id not in node_ids:
                issues.append(_issue("DANGLING_LEAF_FLOW", "calculation.leaf_flows", lf.node_id))
        for lt in zone.calculation.leaf_thermal_specs:
            if lt.node_id not in node_ids:
                issues.append(
                    _issue("DANGLING_LEAF_THERMAL", "calculation.leaf_thermal_specs", lt.node_id)
                )
        for lp in zone.calculation.leaf_pressure_limits:
            if lp.node_id not in node_ids:
                issues.append(
                    _issue("DANGLING_LEAF_PRESSURE", "calculation.leaf_pressure_limits", lp.node_id)
                )
    if zone.underlay is not None:
        if not isinstance(zone.underlay, ProjectUnderlaySI):
            issues.append(_issue("INVALID_UNDERLAY", "underlay", "Expected ProjectUnderlaySI."))
        else:
            try:
                validate_project_underlay_si(zone.underlay)
            except ProjectModelError as exc:
                for sub in exc.issues:
                    sub_field = f"underlay.{sub.field}" if sub.field else "underlay"
                    issues.append(_issue(sub.code, sub_field, sub.message))
    if issues:
        raise ProjectModelError(issues)


def validate_coupled_circuit_si(circuit: CoupledCircuitSI) -> None:
    issues: list[ValidationIssue] = []
    _req_str(circuit.circuit_id, "circuit_id", issues)
    _req_str(circuit.name, "name", issues)
    _req_str(circuit.fluid_name, "fluid_name", issues)
    if isinstance(circuit.fluid_name, str) and circuit.fluid_name.strip():
        if _is_phase2_disabled_fluid(circuit.fluid_name):
            issues.append(
                _issue(
                    "UNSUPPORTED_PHASE2_FLUID",
                    "fluid_name",
                    f"Fluid {circuit.fluid_name!r} is disabled in Phase 2.",
                )
            )
        else:
            try:
                canonical = resolve_fluid(circuit.fluid_name).canonical_name
            except ThermoError as exc:
                issues.append(_issue("INVALID_CIRCUIT_FLUID", "fluid_name", str(exc)))
            else:
                if canonical in _DISALLOWED_CIRCUIT_CANONICAL_FLUIDS:
                    code = (
                        "UNSUPPORTED_PHASE2_FLUID"
                        if canonical in PHASE2_DISABLED_FLUIDS
                        else "INVALID_CIRCUIT_FLUID"
                    )
                    issues.append(
                        _issue(
                            code,
                            "fluid_name",
                            f"Fluid {canonical!r} is not allowed for CoupledCircuitSI.",
                        )
                    )

    slots = (
        ("liquid_zone_id", circuit.liquid_zone_id),
        ("suction_zone_id", circuit.suction_zone_id),
        ("discharge_zone_id", circuit.discharge_zone_id),
    )
    present_count = 0
    seen_slot_ids: set[str] = set()
    for slot_name, zid in slots:
        if zid is None:
            continue
        present_count += 1
        _req_str(zid, slot_name, issues)
        if isinstance(zid, str) and zid.strip():
            if zid in seen_slot_ids:
                issues.append(_issue("DUPLICATE_CIRCUIT_ZONE", slot_name, zid))
            else:
                seen_slot_ids.add(zid)
    if present_count < 2:
        issues.append(
            _issue(
                "INSUFFICIENT_CIRCUIT_ZONES",
                "zone_ids",
                "CoupledCircuitSI requires at least 2 assigned zone slots.",
            )
        )

    if not isinstance(circuit.evaporator_links, tuple):
        issues.append(
            _issue(
                "INVALID_EVAPORATOR_LINK",
                "evaporator_links",
                "Expected tuple of CircuitEvaporatorLinkSI.",
            )
        )
    else:
        if circuit.evaporator_links and (
            circuit.liquid_zone_id is None or circuit.suction_zone_id is None
        ):
            issues.append(
                _issue(
                    "INVALID_EVAPORATOR_LINK",
                    "evaporator_links",
                    "evaporator_links require both liquid_zone_id and suction_zone_id.",
                )
            )
        seen_keys: set[str] = set()
        seen_liq_nodes: set[str] = set()
        seen_suc_nodes: set[str] = set()
        for link in circuit.evaporator_links:
            if not isinstance(link, CircuitEvaporatorLinkSI):
                issues.append(
                    _issue(
                        "INVALID_EVAPORATOR_LINK",
                        "evaporator_links",
                        "Expected CircuitEvaporatorLinkSI.",
                    )
                )
                continue
            if link.evaporator_key in seen_keys:
                issues.append(
                    _issue("DUPLICATE_EVAPORATOR_KEY", "evaporator_links", link.evaporator_key)
                )
            else:
                seen_keys.add(link.evaporator_key)
            if link.liquid_node_id in seen_liq_nodes:
                issues.append(
                    _issue("DUPLICATE_LIQUID_NODE", "evaporator_links", link.liquid_node_id)
                )
            else:
                seen_liq_nodes.add(link.liquid_node_id)
            if link.suction_node_id in seen_suc_nodes:
                issues.append(
                    _issue("DUPLICATE_SUCTION_NODE", "evaporator_links", link.suction_node_id)
                )
            else:
                seen_suc_nodes.add(link.suction_node_id)

    if issues:
        raise ProjectModelError(issues)


def validate_project_si(project: CoolNetProjectSI) -> None:
    """Waliduje spójność dokumentową projektu wielostrefowego (Poziom A)."""
    issues: list[ValidationIssue] = []
    if not isinstance(project.metadata, ProjectMetadataSI):
        issues.append(_issue("INVALID_METADATA", "metadata", "Wymagany ProjectMetadataSI."))
    if not isinstance(project.preferences, DisplayPreferencesSI):
        issues.append(
            _issue("INVALID_PREFERENCES", "preferences", "Wymagany DisplayPreferencesSI.")
        )
    zones_by_id: dict[str, ProjectZoneSI] = {}
    if not isinstance(project.zones, tuple):
        issues.append(_issue("INVALID_ZONES", "zones", "Wymagana krotka stref."))
    else:
        for zone in project.zones:
            if not isinstance(zone, ProjectZoneSI):
                issues.append(_issue("INVALID_ZONE", "zones", "Wymagany ProjectZoneSI."))
            elif zone.zone_id in zones_by_id:
                issues.append(_issue("DUPLICATE_ZONE_ID", "zones", zone.zone_id))
            else:
                zones_by_id[zone.zone_id] = zone

    if not isinstance(project.circuits, tuple):
        issues.append(_issue("INVALID_CIRCUITS", "circuits", "Expected tuple of CoupledCircuitSI."))
    else:
        seen_circuit_ids: set[str] = set()
        zone_to_circuit: dict[str, str] = {}
        for circuit in project.circuits:
            if not isinstance(circuit, CoupledCircuitSI):
                issues.append(_issue("INVALID_CIRCUIT", "circuits", "Expected CoupledCircuitSI."))
                continue
            if circuit.circuit_id in seen_circuit_ids:
                issues.append(_issue("DUPLICATE_CIRCUIT_ID", "circuits", circuit.circuit_id))
            else:
                seen_circuit_ids.add(circuit.circuit_id)

            try:
                circuit_canonical = resolve_fluid(circuit.fluid_name).canonical_name
            except ThermoError:
                circuit_canonical = None

            slot_specs = (
                ("liquid_zone_id", circuit.liquid_zone_id, PipelineZone.LIQUID),
                ("suction_zone_id", circuit.suction_zone_id, PipelineZone.SUCTION),
                ("discharge_zone_id", circuit.discharge_zone_id, PipelineZone.DISCHARGE),
            )
            for slot_name, zid, expected_type in slot_specs:
                if zid is None:
                    continue
                field = f"circuits[{circuit.circuit_id}].{slot_name}"
                zone = zones_by_id.get(zid)
                if zone is None:
                    issues.append(_issue("DANGLING_CIRCUIT_ZONE", field, zid))
                    continue
                if zone.zone_type != expected_type or zone.secondary_fluid is not None:
                    issues.append(_issue("INVALID_CIRCUIT_ZONE_TYPE", field, zid))
                if zid in zone_to_circuit:
                    issues.append(_issue("ZONE_ALREADY_IN_CIRCUIT", field, zid))
                else:
                    zone_to_circuit[zid] = circuit.circuit_id
                if zone.fluid_name is not None:
                    try:
                        zone_canonical = resolve_fluid(zone.fluid_name).canonical_name
                    except ThermoError:
                        zone_canonical = None
                    if circuit_canonical is None or zone_canonical != circuit_canonical:
                        issues.append(_issue("CIRCUIT_FLUID_MISMATCH", field, zid))

            liq_zone = (
                zones_by_id.get(circuit.liquid_zone_id)
                if circuit.liquid_zone_id is not None
                else None
            )
            suc_zone = (
                zones_by_id.get(circuit.suction_zone_id)
                if circuit.suction_zone_id is not None
                else None
            )
            liq_nodes = {n.node_id for n in liq_zone.nodes} if liq_zone is not None else set()
            suc_nodes = {n.node_id for n in suc_zone.nodes} if suc_zone is not None else set()
            links_field = f"circuits[{circuit.circuit_id}].evaporator_links"
            for link in circuit.evaporator_links:
                if liq_zone is not None and link.liquid_node_id not in liq_nodes:
                    issues.append(
                        _issue("DANGLING_EVAPORATOR_LINK", links_field, link.liquid_node_id)
                    )
                if suc_zone is not None and link.suction_node_id not in suc_nodes:
                    issues.append(
                        _issue("DANGLING_EVAPORATOR_LINK", links_field, link.suction_node_id)
                    )

    if issues:
        raise ProjectModelError(issues)


def create_empty_project_si(
    *,
    name: str = "Nowy projekt CoolNet",
    author: str = "",
    description: str = "",
    project_id: str | None = None,
    preferences: DisplayPreferencesSI = DisplayPreferencesSI(),
    now_utc: str | None = None,
) -> CoolNetProjectSI:
    """Tworzy nowy, pusty dokument projektu CoolNet w układzie SI."""
    pid = uuid.uuid4().hex if project_id is None else project_id
    ts = utc_now_iso() if now_utc is None else now_utc
    meta = ProjectMetadataSI(
        project_id=pid,
        name=name,
        author=author,
        description=description,
        created_at_utc=ts,
        updated_at_utc=ts,
    )
    return CoolNetProjectSI(metadata=meta, preferences=preferences, zones=())


def has_same_content(first: CoolNetProjectSI, second: CoolNetProjectSI) -> bool:
    """Porównuje merytoryczną zawartość dwóch projektów z pominięciem updated_at_utc."""
    aligned_meta = replace(first.metadata, updated_at_utc=second.metadata.updated_at_utc)
    return (
        aligned_meta == second.metadata
        and first.preferences == second.preferences
        and first.zones == second.zones
        and first.circuits == second.circuits
    )


# [FIX] Rozbito wyrazenie generatorowe w upsert_zone_node na wieloliniowe wywolanie
# tuple(...), eliminujac naruszenie limitu 100 znakow (ruff E501) przy zachowaniu logiki.
def upsert_zone_node(zone: ProjectZoneSI, node: ProjectNodeSI) -> ProjectZoneSI:
    """Dodaje nowy węzeł na koniec lub podmienia istniejący w miejscu po node_id."""
    if not isinstance(node, ProjectNodeSI):
        raise ProjectModelError([_issue("INVALID_NODE", "node", "Wymagany ProjectNodeSI.")])
    if any(existing.node_id == node.node_id for existing in zone.nodes):
        nodes = tuple(
            node if existing.node_id == node.node_id else existing for existing in zone.nodes
        )
    else:
        nodes = (*zone.nodes, node)
    return replace(zone, nodes=nodes)


def remove_zone_node(zone: ProjectZoneSI, node_id: str) -> ProjectZoneSI:
    """Atomowo usuwa węzeł wraz z incydentnymi krawędziami i warunkami brzegowymi liści."""
    if not any(existing.node_id == node_id for existing in zone.nodes):
        raise ProjectModelError([_issue("NODE_NOT_FOUND", "node_id", f"Brak węzła {node_id!r}.")])
    nodes = tuple(n for n in zone.nodes if n.node_id != node_id)
    edges = tuple(
        e for e in zone.edges if e.source_node_id != node_id and e.target_node_id != node_id
    )
    calc = replace(
        zone.calculation,
        leaf_flows=tuple(lf for lf in zone.calculation.leaf_flows if lf.node_id != node_id),
        leaf_thermal_specs=tuple(
            lt for lt in zone.calculation.leaf_thermal_specs if lt.node_id != node_id
        ),
        leaf_pressure_limits=tuple(
            lp for lp in zone.calculation.leaf_pressure_limits if lp.node_id != node_id
        ),
    )
    return replace(zone, nodes=nodes, edges=edges, calculation=calc)


# [FIX] Zawinieto linie przekraczajace 100 znakow w funkcjach edycji krawedzi
# upsert_zone_edge oraz remove_zone_edge zgodnie z wymogiem lintera ruff (E501).
def upsert_zone_edge(zone: ProjectZoneSI, edge: ProjectEdgeSI) -> ProjectZoneSI:
    """Dodaje nową krawędź na koniec lub podmienia istniejącą w miejscu po edge_id."""
    if not isinstance(edge, ProjectEdgeSI):
        raise ProjectModelError([_issue("INVALID_EDGE", "edge", "Wymagany ProjectEdgeSI.")])
    if any(existing.edge_id == edge.edge_id for existing in zone.edges):
        edges = tuple(
            edge if existing.edge_id == edge.edge_id else existing for existing in zone.edges
        )
    else:
        edges = (*zone.edges, edge)
    return replace(zone, edges=edges)


def remove_zone_edge(zone: ProjectZoneSI, edge_id: str) -> ProjectZoneSI:
    """Usuwa krawędź o podanym identyfikatorze ze strefy."""
    if not any(existing.edge_id == edge_id for existing in zone.edges):
        raise ProjectModelError(
            [_issue("EDGE_NOT_FOUND", "edge_id", f"Brak krawędzi {edge_id!r}.")]
        )
    return replace(zone, edges=tuple(e for e in zone.edges if e.edge_id != edge_id))


def add_project_zone(
    project: CoolNetProjectSI, zone: ProjectZoneSI, *, now_utc: str | None = None
) -> CoolNetProjectSI:
    """Dopisuje nową strefę o unikalnym zone_id i aktualizuje updated_at_utc."""
    if not isinstance(zone, ProjectZoneSI):
        raise ProjectModelError([_issue("INVALID_ZONE", "zone", "Wymagany ProjectZoneSI.")])
    if any(existing.zone_id == zone.zone_id for existing in project.zones):
        raise ProjectModelError([_issue("DUPLICATE_ZONE_ID", "zone_id", zone.zone_id)])
    ts = utc_now_iso() if now_utc is None else now_utc
    meta = replace(project.metadata, updated_at_utc=ts)
    return replace(project, metadata=meta, zones=(*project.zones, zone))


def replace_project_zone(
    project: CoolNetProjectSI, zone: ProjectZoneSI, *, now_utc: str | None = None
) -> CoolNetProjectSI:
    """Podmienia istniejącą strefę w miejscu po zone_id i aktualizuje updated_at_utc."""
    if not isinstance(zone, ProjectZoneSI):
        raise ProjectModelError([_issue("INVALID_ZONE", "zone", "Wymagany ProjectZoneSI.")])
    if not any(existing.zone_id == zone.zone_id for existing in project.zones):
        raise ProjectModelError([_issue("ZONE_NOT_FOUND", "zone_id", zone.zone_id)])
    ts = utc_now_iso() if now_utc is None else now_utc
    meta = replace(project.metadata, updated_at_utc=ts)
    zones = tuple(
        zone if existing.zone_id == zone.zone_id else existing for existing in project.zones
    )
    zone_node_ids = {n.node_id for n in zone.nodes}
    updated_circuits: list[CoupledCircuitSI] = []
    for circuit in project.circuits:
        if circuit.evaporator_links and (
            circuit.liquid_zone_id == zone.zone_id or circuit.suction_zone_id == zone.zone_id
        ):
            filtered_links = tuple(
                link
                for link in circuit.evaporator_links
                if (circuit.liquid_zone_id != zone.zone_id or link.liquid_node_id in zone_node_ids)
                and (
                    circuit.suction_zone_id != zone.zone_id
                    or link.suction_node_id in zone_node_ids
                )
            )
            if filtered_links != circuit.evaporator_links:
                circuit = replace(circuit, evaporator_links=filtered_links)
        updated_circuits.append(circuit)
    return replace(project, metadata=meta, zones=zones, circuits=tuple(updated_circuits))


def remove_project_zone(
    project: CoolNetProjectSI, zone_id: str, *, now_utc: str | None = None
) -> CoolNetProjectSI:
    """Usuwa strefę o podanym zone_id z projektu i aktualizuje updated_at_utc."""
    if not any(existing.zone_id == zone_id for existing in project.zones):
        raise ProjectModelError([_issue("ZONE_NOT_FOUND", "zone_id", zone_id)])
    ts = utc_now_iso() if now_utc is None else now_utc
    meta = replace(project.metadata, updated_at_utc=ts)
    remaining = tuple(z for z in project.zones if z.zone_id != zone_id)
    updated_circuits: list[CoupledCircuitSI] = []
    for circuit in project.circuits:
        if zone_id not in circuit.zone_ids:
            updated_circuits.append(circuit)
            continue
        new_liq = None if circuit.liquid_zone_id == zone_id else circuit.liquid_zone_id
        new_suc = None if circuit.suction_zone_id == zone_id else circuit.suction_zone_id
        new_dis = None if circuit.discharge_zone_id == zone_id else circuit.discharge_zone_id
        if sum(slot is not None for slot in (new_liq, new_suc, new_dis)) < 2:
            continue
        new_links = (
            () if (new_liq is None or new_suc is None) else circuit.evaporator_links
        )
        updated_circuits.append(
            replace(
                circuit,
                liquid_zone_id=new_liq,
                suction_zone_id=new_suc,
                discharge_zone_id=new_dis,
                evaporator_links=new_links,
            )
        )
    return replace(project, metadata=meta, zones=remaining, circuits=tuple(updated_circuits))


def upsert_project_circuit(
    project: CoolNetProjectSI, circuit: CoupledCircuitSI, *, now_utc: str | None = None
) -> CoolNetProjectSI:
    if not isinstance(circuit, CoupledCircuitSI):
        raise ProjectModelError(
            [_issue("INVALID_CIRCUIT", "circuit", "Expected CoupledCircuitSI.")]
        )
    ts = utc_now_iso() if now_utc is None else now_utc
    meta = replace(project.metadata, updated_at_utc=ts)
    exists = any(existing.circuit_id == circuit.circuit_id for existing in project.circuits)
    if exists:
        circuits = tuple(
            circuit if existing.circuit_id == circuit.circuit_id else existing
            for existing in project.circuits
        )
    else:
        circuits = (*project.circuits, circuit)
    return replace(project, metadata=meta, circuits=circuits)


def remove_project_circuit(
    project: CoolNetProjectSI, circuit_id: str, *, now_utc: str | None = None
) -> CoolNetProjectSI:
    if not any(existing.circuit_id == circuit_id for existing in project.circuits):
        raise ProjectModelError([_issue("CIRCUIT_NOT_FOUND", "circuit_id", circuit_id)])
    ts = utc_now_iso() if now_utc is None else now_utc
    meta = replace(project.metadata, updated_at_utc=ts)
    remaining = tuple(c for c in project.circuits if c.circuit_id != circuit_id)
    return replace(project, metadata=meta, circuits=remaining)