"""Headless presentation and bidirectional on-the-fly unit adapter for CoolNet UI."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import Final

from coolnet.core.network_diagnostics import (
    EdgeDiagnosticsSummarySI,
    ZoneNetworkDiagnosticsResultSI,
)
from coolnet.core.network_solver import (
    SolvedNetworkEdgeSI,
    SolvedNetworkNodeSI,
    ZoneNetworkSolverResultSI,
)
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.units import (
    P_ATM_MAX_PA,
    P_ATM_MIN_PA,
    QuantityCategory,
    UnitConversionError,
    from_si,
    pressure_delta_from_si,
    pressure_delta_to_si,
    pressure_state_from_si,
    pressure_state_to_si,
    temp_delta_from_si,
    temp_delta_to_si,
    temp_from_si,
    temp_to_si,
    to_si,
)
from coolnet.core.validation import ValidationSeverity
from coolnet.project.models import DisplayPreferencesSI, ProjectEdgeSI, ProjectZoneSI
from coolnet.project.runner import ZoneCalculationReportSI, ZoneRunStatus

_LOCALIZED_FLOAT_RE: Final[re.Pattern[str]] = re.compile(
    r"^[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$"
)


class UnitPresenterError(ValueError):
    """Raised when unit conversion, preferences, or localized numeric input is invalid."""


class DisplayQuantityKind(StrEnum):
    PRESSURE_STATE = "pressure_state"
    PRESSURE_DROP = "pressure_drop"
    TEMPERATURE = "temperature"
    TEMP_DELTA = "temp_delta"
    LENGTH = "length"
    DIAMETER = "diameter"
    MASS_FLOW = "mass_flow"
    POWER = "power"
    VELOCITY = "velocity"
    ENTHALPY = "enthalpy"
    DENSITY = "density"


class VisualDiagnosticLevel(IntEnum):
    INACTIVE_OR_DRAFT = 0
    OK = 1
    CRITICAL_PATH = 2
    WARNING = 3
    CRITICAL_ALARM = 4


_LINEAR_CATEGORY_BY_KIND: Final[dict[DisplayQuantityKind, QuantityCategory]] = {
    DisplayQuantityKind.LENGTH: QuantityCategory.LENGTH,
    DisplayQuantityKind.DIAMETER: QuantityCategory.LENGTH,
    DisplayQuantityKind.MASS_FLOW: QuantityCategory.MASS_FLOW,
    DisplayQuantityKind.POWER: QuantityCategory.POWER,
    DisplayQuantityKind.VELOCITY: QuantityCategory.VELOCITY,
    DisplayQuantityKind.ENTHALPY: QuantityCategory.SPECIFIC_ENTHALPY,
    DisplayQuantityKind.DENSITY: QuantityCategory.DENSITY,
}


def _require_finite_float(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UnitPresenterError(f"{name} must be a real number, got {type(value).__name__}.")
    result = float(value)
    if not math.isfinite(result):
        raise UnitPresenterError(f"{name} must be finite, got {value!r}.")
    return result


def unit_for_kind(kind: DisplayQuantityKind, prefs: DisplayPreferencesSI) -> str:
    """Return the active display unit string for the given quantity kind."""
    if kind == DisplayQuantityKind.PRESSURE_STATE:
        return prefs.pressure_unit
    if kind == DisplayQuantityKind.PRESSURE_DROP:
        return prefs.pressure_drop_unit
    if kind == DisplayQuantityKind.TEMPERATURE:
        return prefs.temperature_unit
    if kind == DisplayQuantityKind.TEMP_DELTA:
        return prefs.temp_delta_unit
    if kind == DisplayQuantityKind.LENGTH:
        return prefs.length_unit
    if kind == DisplayQuantityKind.DIAMETER:
        return prefs.diameter_unit
    if kind == DisplayQuantityKind.MASS_FLOW:
        return prefs.mass_flow_unit
    if kind == DisplayQuantityKind.POWER:
        return prefs.power_unit
    if kind == DisplayQuantityKind.VELOCITY:
        return "m/s"
    if kind == DisplayQuantityKind.ENTHALPY:
        return "kJ/kg"
    if kind == DisplayQuantityKind.DENSITY:
        return "kg/m3"
    raise UnitPresenterError(f"Unsupported DisplayQuantityKind: {kind!r}.")


def validate_p_atm_pa(p_atm_pa: float) -> float:
    """Validate local atmospheric pressure in Pa within [P_ATM_MIN_PA, P_ATM_MAX_PA]."""
    val = _require_finite_float(p_atm_pa, "p_atm_pa")
    if val < P_ATM_MIN_PA or val > P_ATM_MAX_PA:
        raise UnitPresenterError(
            f"p_atm_pa={val} Pa is outside allowed range [{P_ATM_MIN_PA}, {P_ATM_MAX_PA}] Pa."
        )
    return val


def parse_localized_float(raw_text: str) -> float:
    """Parse a localized number accepting dot or comma as a single decimal separator."""
    if not isinstance(raw_text, str):
        raise UnitPresenterError(f"raw_text must be str, got {type(raw_text).__name__}.")
    text = raw_text.strip()
    if not text:
        raise UnitPresenterError("Numeric input cannot be empty.")
    if "." in text and "," in text:
        raise UnitPresenterError(f"Ambiguous decimal/group separators in {raw_text!r}.")
    if "_" in text:
        raise UnitPresenterError(f"Underscores are not allowed in numeric input {raw_text!r}.")
    if not _LOCALIZED_FLOAT_RE.match(text):
        raise UnitPresenterError(f"Invalid numeric input: {raw_text!r}.")
    normalized = text.replace(",", ".")
    try:
        value = float(normalized)
    except ValueError as exc:
        raise UnitPresenterError(f"Failed to parse numeric input {raw_text!r}.") from exc
    if not math.isfinite(value):
        raise UnitPresenterError(f"Numeric input must be finite: {raw_text!r}.")
    return 0.0 if value == 0.0 else value


def si_to_display_value(
    value_si: float,
    kind: DisplayQuantityKind,
    prefs: DisplayPreferencesSI,
) -> float:
    """Convert a single SI value into the target display unit."""
    val = _require_finite_float(value_si, "value_si")
    p_atm = validate_p_atm_pa(prefs.p_atm_pa)
    try:
        if kind == DisplayQuantityKind.PRESSURE_STATE:
            result = pressure_state_from_si(val, prefs.pressure_unit, p_atm_pa=p_atm)
        elif kind == DisplayQuantityKind.PRESSURE_DROP:
            result = pressure_delta_from_si(val, prefs.pressure_drop_unit)
        elif kind == DisplayQuantityKind.TEMPERATURE:
            result = temp_from_si(val, prefs.temperature_unit)
        elif kind == DisplayQuantityKind.TEMP_DELTA:
            result = temp_delta_from_si(val, prefs.temp_delta_unit)
        elif kind in _LINEAR_CATEGORY_BY_KIND:
            category = _LINEAR_CATEGORY_BY_KIND[kind]
            result = from_si(val, unit_for_kind(kind, prefs), category)
        else:
            raise UnitPresenterError(f"Unsupported DisplayQuantityKind: {kind!r}.")
    except UnitConversionError as exc:
        raise UnitPresenterError(str(exc)) from exc
    return _require_finite_float(result, "display_value")


def display_value_to_si(
    display_value: float,
    kind: DisplayQuantityKind,
    prefs: DisplayPreferencesSI,
) -> float:
    """Convert a numeric display value back to SI, enforcing physical positivity bounds."""
    val = _require_finite_float(display_value, "display_value")
    p_atm = validate_p_atm_pa(prefs.p_atm_pa)
    try:
        if kind == DisplayQuantityKind.PRESSURE_STATE:
            result = pressure_state_to_si(val, prefs.pressure_unit, p_atm_pa=p_atm)
            if result <= 0.0:
                raise UnitPresenterError(
                    f"Absolute pressure must be positive (> 0 Pa), got {result} Pa."
                )
        elif kind == DisplayQuantityKind.PRESSURE_DROP:
            result = pressure_delta_to_si(val, prefs.pressure_drop_unit)
        elif kind == DisplayQuantityKind.TEMPERATURE:
            result = temp_to_si(val, prefs.temperature_unit)
            if result <= 0.0:
                raise UnitPresenterError(
                    f"Absolute temperature must be positive (> 0 K), got {result} K."
                )
        elif kind == DisplayQuantityKind.TEMP_DELTA:
            result = temp_delta_to_si(val, prefs.temp_delta_unit)
        elif kind in _LINEAR_CATEGORY_BY_KIND:
            category = _LINEAR_CATEGORY_BY_KIND[kind]
            result = to_si(val, unit_for_kind(kind, prefs), category)
        else:
            raise UnitPresenterError(f"Unsupported DisplayQuantityKind: {kind!r}.")
    except UnitConversionError as exc:
        raise UnitPresenterError(str(exc)) from exc
    return _require_finite_float(result, "value_si")


def display_text_to_si(
    raw_text: str,
    kind: DisplayQuantityKind,
    prefs: DisplayPreferencesSI,
) -> float:
    """Parse localized text and convert it to SI."""
    numeric_value = parse_localized_float(raw_text)
    return display_value_to_si(numeric_value, kind, prefs)


def format_number_for_input(value: float, *, precision: int = 6) -> str:
    """Format a finite number for editable input fields using dot separator."""
    val = _require_finite_float(value, "value")
    if isinstance(precision, bool) or not isinstance(precision, int) or precision < 1:
        raise UnitPresenterError(f"precision must be a positive int, got {precision!r}.")
    if val == 0.0:
        return "0"
    formatted = f"{val:.{precision}g}"
    if float(formatted) == 0.0:
        return "0"
    return formatted


def format_quantity_display(
    value_si: float | None,
    kind: DisplayQuantityKind,
    prefs: DisplayPreferencesSI,
    *,
    decimals: int = 3,
    empty_placeholder: str = "-",
) -> str:
    """Format an optional SI quantity with its active display unit and vacuum tag if needed."""
    if value_si is None:
        return empty_placeholder
    if isinstance(decimals, bool) or not isinstance(decimals, int) or decimals < 0:
        raise UnitPresenterError(f"decimals must be a non-negative int, got {decimals!r}.")
    val_disp = si_to_display_value(value_si, kind, prefs)
    unit = unit_for_kind(kind, prefs)
    is_vacuum = (
        kind == DisplayQuantityKind.PRESSURE_STATE
        and value_si < prefs.p_atm_pa
        and val_disp < 0.0
    )
    zero_threshold = 0.5 * (10.0 ** (-decimals))
    display_num = 0.0 if abs(val_disp) < zero_threshold else val_disp
    base = f"{display_num:.{decimals}f} {unit}"
    if is_vacuum:
        return f"{base} (vac)"
    return base


@dataclass(frozen=True, slots=True)
class InspectorFieldBuffer:
    field_name: str
    kind: DisplayQuantityKind
    original_si: float
    display_text: str
    unit_symbol: str
    is_edited: bool = False


def create_inspector_field(
    field_name: str,
    original_si: float,
    kind: DisplayQuantityKind,
    prefs: DisplayPreferencesSI,
    *,
    precision: int = 6,
) -> InspectorFieldBuffer:
    """Create an unedited inspector field buffer preserving original_si bit-for-bit."""
    exact_si = _require_finite_float(original_si, "original_si")
    disp_val = si_to_display_value(exact_si, kind, prefs)
    return InspectorFieldBuffer(
        field_name=field_name,
        kind=kind,
        original_si=exact_si,
        display_text=format_number_for_input(disp_val, precision=precision),
        unit_symbol=unit_for_kind(kind, prefs),
        is_edited=False,
    )


def edit_inspector_field_text(
    field: InspectorFieldBuffer,
    new_text: str,
) -> InspectorFieldBuffer:
    """Record user text edit while preserving original_si as baseline."""
    if not field.is_edited and new_text == field.display_text:
        return field
    return InspectorFieldBuffer(
        field_name=field.field_name,
        kind=field.kind,
        original_si=field.original_si,
        display_text=new_text,
        unit_symbol=field.unit_symbol,
        is_edited=True,
    )


def refresh_inspector_field_units(
    field: InspectorFieldBuffer,
    old_prefs: DisplayPreferencesSI,
    new_prefs: DisplayPreferencesSI,
    *,
    precision: int = 6,
) -> InspectorFieldBuffer:
    """Re-render field text under new_prefs without introducing rounding drift."""
    validate_p_atm_pa(old_prefs.p_atm_pa)
    validate_p_atm_pa(new_prefs.p_atm_pa)
    if not field.is_edited:
        disp_val = si_to_display_value(field.original_si, field.kind, new_prefs)
        return InspectorFieldBuffer(
            field_name=field.field_name,
            kind=field.kind,
            original_si=field.original_si,
            display_text=format_number_for_input(disp_val, precision=precision),
            unit_symbol=unit_for_kind(field.kind, new_prefs),
            is_edited=False,
        )
    edited_si = display_text_to_si(field.display_text, field.kind, old_prefs)
    disp_val = si_to_display_value(edited_si, field.kind, new_prefs)
    return InspectorFieldBuffer(
        field_name=field.field_name,
        kind=field.kind,
        original_si=field.original_si,
        display_text=format_number_for_input(disp_val, precision=precision),
        unit_symbol=unit_for_kind(field.kind, new_prefs),
        is_edited=True,
    )


def resolve_inspector_field_si(
    field: InspectorFieldBuffer,
    prefs: DisplayPreferencesSI,
) -> float:
    """Resolve SI value: exact original_si when unedited, parsed text when edited."""
    if not field.is_edited:
        return field.original_si
    return display_text_to_si(field.display_text, field.kind, prefs)


@dataclass(frozen=True, slots=True)
class ElementVisualStyle:
    level: VisualDiagnosticLevel
    color_hex: str
    line_width_px: float
    dashed: bool
    has_error_badge: bool


@dataclass(frozen=True, slots=True)
class EdgeCanvasLabelView:
    edge_id: str
    pipe_label: str
    velocity_text: str | None
    delta_p_text: str | None
    delta_t_sat_text: str | None
    compact_text: str


@dataclass(frozen=True, slots=True)
class NodeTableRowView:
    node_id: str
    label: str
    role: str
    elevation_display: str
    pressure_display: str
    temperature_display: str
    mass_flow_display: str
    visual_level: VisualDiagnosticLevel


@dataclass(frozen=True, slots=True)
class EdgeTableRowView:
    edge_id: str
    source_node_id: str
    target_node_id: str
    pipe_label: str
    inner_diameter_display: str
    length_display: str
    mass_flow_display: str
    velocity_display: str
    delta_p_tot_display: str
    delta_t_sat_display: str
    visual_level: VisualDiagnosticLevel


@dataclass(frozen=True, slots=True)
class ZonePresentationView:
    zone_id: str
    node_styles: tuple[tuple[str, ElementVisualStyle], ...]
    edge_styles: tuple[tuple[str, ElementVisualStyle], ...]
    edge_labels: tuple[EdgeCanvasLabelView, ...]
    node_rows: tuple[NodeTableRowView, ...]
    edge_rows: tuple[EdgeTableRowView, ...]
    node_tooltips: tuple[tuple[str, str], ...]
    edge_tooltips: tuple[tuple[str, str], ...]

    def get_node_style(self, node_id: str) -> ElementVisualStyle:
        for item_id, style in self.node_styles:
            if item_id == node_id:
                return style
        raise KeyError(f"Unknown node_id: {node_id!r}")

    def get_edge_style(self, edge_id: str) -> ElementVisualStyle:
        for item_id, style in self.edge_styles:
            if item_id == edge_id:
                return style
        raise KeyError(f"Unknown edge_id: {edge_id!r}")

    def get_edge_label(self, edge_id: str) -> EdgeCanvasLabelView:
        for label in self.edge_labels:
            if label.edge_id == edge_id:
                return label
        raise KeyError(f"Unknown edge_id: {edge_id!r}")

    def get_node_tooltip(self, node_id: str) -> str:
        for item_id, tooltip in self.node_tooltips:
            if item_id == node_id:
                return tooltip
        raise KeyError(f"Unknown node_id: {node_id!r}")

    def get_edge_tooltip(self, edge_id: str) -> str:
        for item_id, tooltip in self.edge_tooltips:
            if item_id == edge_id:
                return tooltip
        raise KeyError(f"Unknown edge_id: {edge_id!r}")


_VISUAL_STYLES: Final[dict[VisualDiagnosticLevel, ElementVisualStyle]] = {
    VisualDiagnosticLevel.INACTIVE_OR_DRAFT: ElementVisualStyle(
        level=VisualDiagnosticLevel.INACTIVE_OR_DRAFT,
        color_hex="#757575",
        line_width_px=1.5,
        dashed=True,
        has_error_badge=False,
    ),
    VisualDiagnosticLevel.OK: ElementVisualStyle(
        level=VisualDiagnosticLevel.OK,
        color_hex="#2E7D32",
        line_width_px=2.0,
        dashed=False,
        has_error_badge=False,
    ),
    VisualDiagnosticLevel.CRITICAL_PATH: ElementVisualStyle(
        level=VisualDiagnosticLevel.CRITICAL_PATH,
        color_hex="#1565C0",
        line_width_px=3.0,
        dashed=False,
        has_error_badge=False,
    ),
    VisualDiagnosticLevel.WARNING: ElementVisualStyle(
        level=VisualDiagnosticLevel.WARNING,
        color_hex="#EF6C00",
        line_width_px=2.5,
        dashed=False,
        has_error_badge=False,
    ),
    VisualDiagnosticLevel.CRITICAL_ALARM: ElementVisualStyle(
        level=VisualDiagnosticLevel.CRITICAL_ALARM,
        color_hex="#C62828",
        line_width_px=3.5,
        dashed=False,
        has_error_badge=True,
    ),
}


def style_for_visual_level(level: VisualDiagnosticLevel) -> ElementVisualStyle:
    """Return canonical visual style metadata for a diagnostic level."""
    return _VISUAL_STYLES[VisualDiagnosticLevel(level)]


def _find_solved_node(
    solution: ZoneNetworkSolverResultSI | None,
    node_id: str,
) -> SolvedNetworkNodeSI | None:
    if solution is None:
        return None
    try:
        return solution.get_node(node_id)
    except KeyError:
        return None


def _find_solved_edge(
    solution: ZoneNetworkSolverResultSI | None,
    edge_id: str,
) -> SolvedNetworkEdgeSI | None:
    if solution is None:
        return None
    try:
        return solution.get_edge(edge_id)
    except KeyError:
        return None


def _find_edge_summary(
    diagnostics: ZoneNetworkDiagnosticsResultSI | None,
    edge_id: str,
) -> EdgeDiagnosticsSummarySI | None:
    if diagnostics is None:
        return None
    try:
        return diagnostics.get_edge_summary(edge_id)
    except KeyError:
        return None


def classify_edge_visual_level(
    edge_id: str,
    zone_report: ZoneCalculationReportSI | None,
) -> VisualDiagnosticLevel:
    """Classify visual diagnostic level (0..4) for a single pipe edge."""
    if zone_report is None or zone_report.status == ZoneRunStatus.NOT_READY:
        return VisualDiagnosticLevel.INACTIVE_OR_DRAFT
    if zone_report.status == ZoneRunStatus.FAILED:
        return VisualDiagnosticLevel.CRITICAL_ALARM

    solved_edge = _find_solved_edge(zone_report.solution, edge_id)
    if solved_edge is None or not solved_edge.is_active:
        return VisualDiagnosticLevel.INACTIVE_OR_DRAFT

    diagnostics = zone_report.diagnostics
    edge_summary = _find_edge_summary(diagnostics, edge_id)
    in_critical_path = (
        diagnostics is not None and edge_id in diagnostics.critical_path.edge_ids
    )

    has_error = any(w.severity == ValidationSeverity.ERROR for w in solved_edge.warnings)
    if edge_summary is not None:
        if not edge_summary.is_pressure_rating_ok:
            has_error = True
        if any(i.severity == ValidationSeverity.ERROR for i in edge_summary.issues):
            has_error = True
        seg_diag = edge_summary.segment_diagnostics
        if seg_diag is not None:
            sat = seg_diag.saturation_diag
            vel = seg_diag.velocity_oil_diag
            if (
                sat.has_flash_gas
                or not sat.is_delta_t_sat_ok
                or not sat.is_subcooling_ok
                or not vel.is_max_velocity_ok
                or (vel.oil_return_checked and not vel.is_oil_return_nominal_ok)
            ):
                has_error = True
    if in_critical_path and diagnostics is not None and not diagnostics.is_zone_delta_t_sat_ok:
        has_error = True
    if has_error:
        return VisualDiagnosticLevel.CRITICAL_ALARM

    has_warning = any(w.severity == ValidationSeverity.WARNING for w in solved_edge.warnings)
    if edge_summary is not None:
        if any(i.severity == ValidationSeverity.WARNING for i in edge_summary.issues):
            has_warning = True
        seg_diag = edge_summary.segment_diagnostics
        if seg_diag is not None:
            vel = seg_diag.velocity_oil_diag
            if (
                vel.oil_return_checked
                and vel.is_oil_return_nominal_ok
                and not vel.is_oil_return_part_load_ok
            ):
                has_warning = True
    if has_warning:
        return VisualDiagnosticLevel.WARNING

    if in_critical_path:
        return VisualDiagnosticLevel.CRITICAL_PATH
    return VisualDiagnosticLevel.OK


def classify_node_visual_level(
    node_id: str,
    zone: ProjectZoneSI,
    zone_report: ZoneCalculationReportSI | None,
) -> VisualDiagnosticLevel:
    """Classify visual diagnostic level (0..4) for a single network node."""
    if zone_report is None or zone_report.status == ZoneRunStatus.NOT_READY:
        return VisualDiagnosticLevel.INACTIVE_OR_DRAFT
    if zone_report.status == ZoneRunStatus.FAILED:
        return VisualDiagnosticLevel.CRITICAL_ALARM

    solved_node = _find_solved_node(zone_report.solution, node_id)
    if solved_node is None or not solved_node.is_active:
        return VisualDiagnosticLevel.INACTIVE_OR_DRAFT
    if solved_node.pressure_reserve_pa is not None and solved_node.pressure_reserve_pa < -1e-6:
        return VisualDiagnosticLevel.CRITICAL_ALARM

    level = VisualDiagnosticLevel.OK
    diagnostics = zone_report.diagnostics
    if diagnostics is not None and node_id in diagnostics.critical_path.node_ids:
        level = VisualDiagnosticLevel.CRITICAL_PATH

    for edge in zone.edges:
        if edge.source_node_id != node_id and edge.target_node_id != node_id:
            continue
        solved_edge = _find_solved_edge(zone_report.solution, edge.edge_id)
        if solved_edge is None or not solved_edge.is_active:
            continue
        edge_level = classify_edge_visual_level(edge.edge_id, zone_report)
        if edge_level > level:
            level = edge_level

    return level


def _extract_edge_velocity_si(solved_edge: SolvedNetworkEdgeSI | None) -> float | None:
    if solved_edge is None or not solved_edge.is_active:
        return None
    if solved_edge.single_phase_result is not None:
        return solved_edge.single_phase_result.v_max_m_s
    if solved_edge.two_phase_result is not None:
        return max(
            solved_edge.two_phase_result.inlet.v_hom_m_s,
            solved_edge.two_phase_result.outlet.v_hom_m_s,
        )
    return None


def _extract_edge_delta_t_sat_si(
    zone_type: PipelineZone,
    solved_edge: SolvedNetworkEdgeSI | None,
    edge_summary: EdgeDiagnosticsSummarySI | None,
) -> float | None:
    if zone_type == PipelineZone.SECONDARY_FLUID:
        return None
    if solved_edge is None or not solved_edge.is_active:
        return None
    if edge_summary is not None and edge_summary.segment_diagnostics is not None:
        dt_sat = edge_summary.segment_diagnostics.saturation_diag.delta_t_sat_tot_k
        if dt_sat is not None:
            return dt_sat
    if solved_edge.two_phase_result is not None:
        return solved_edge.two_phase_result.delta_t_sat_dew_k
    return None


def _build_node_tooltip(
    node_id: str,
    label: str,
    role: str,
    elevation_display: str,
    solved_node: SolvedNetworkNodeSI | None,
    level: VisualDiagnosticLevel,
    prefs: DisplayPreferencesSI,
) -> str:
    lines = [
        f"Node: {label} ({node_id})",
        f"Role: {role} | Level: {level.name}",
        f"Elevation: {elevation_display}",
    ]
    if solved_node is not None and solved_node.is_active:
        p_txt = format_quantity_display(
            solved_node.p_abs_pa, DisplayQuantityKind.PRESSURE_STATE, prefs, decimals=3
        )
        t_txt = format_quantity_display(
            solved_node.t_k, DisplayQuantityKind.TEMPERATURE, prefs, decimals=2
        )
        m_txt = format_quantity_display(
            solved_node.nominal_mass_flow_kg_s, DisplayQuantityKind.MASS_FLOW, prefs, decimals=2
        )
        rho_txt = format_quantity_display(
            solved_node.rho_kg_m3, DisplayQuantityKind.DENSITY, prefs, decimals=2
        )
        h_txt = format_quantity_display(
            solved_node.h_j_kg, DisplayQuantityKind.ENTHALPY, prefs, decimals=2
        )
        lines.append(f"p: {p_txt} | T: {t_txt}")
        lines.append(f"m_dot: {m_txt} | rho: {rho_txt} | h: {h_txt}")
        if solved_node.pressure_reserve_pa is not None:
            res_txt = format_quantity_display(
                solved_node.pressure_reserve_pa,
                DisplayQuantityKind.PRESSURE_DROP,
                prefs,
                decimals=2,
            )
            lines.append(f"Pressure reserve: {res_txt}")
    return "\n".join(lines)


def _build_edge_tooltip(
    edge: ProjectEdgeSI,
    solved_edge: SolvedNetworkEdgeSI | None,
    edge_summary: EdgeDiagnosticsSummarySI | None,
    level: VisualDiagnosticLevel,
    velocity_text: str | None,
    delta_p_text: str | None,
    delta_t_sat_text: str | None,
    prefs: DisplayPreferencesSI,
) -> str:
    di_txt = format_quantity_display(
        edge.pipe.inner_diameter_m, DisplayQuantityKind.DIAMETER, prefs, decimals=2
    )
    len_txt = format_quantity_display(
        edge.length_m, DisplayQuantityKind.LENGTH, prefs, decimals=2
    )
    lines = [
        f"Edge: {edge.edge_id} ({edge.source_node_id} -> {edge.target_node_id})",
        f"Pipe: {edge.pipe.label} | Di: {di_txt} | L: {len_txt}",
        f"Level: {level.name}",
    ]
    if solved_edge is not None and solved_edge.is_active:
        m_txt = format_quantity_display(
            solved_edge.nominal_mass_flow_kg_s, DisplayQuantityKind.MASS_FLOW, prefs, decimals=2
        )
        dp_lin_txt = format_quantity_display(
            solved_edge.delta_p_lin_pa, DisplayQuantityKind.PRESSURE_DROP, prefs, decimals=2
        )
        dp_loc_txt = format_quantity_display(
            solved_edge.delta_p_loc_pa, DisplayQuantityKind.PRESSURE_DROP, prefs, decimals=2
        )
        dp_stat_txt = format_quantity_display(
            solved_edge.delta_p_stat_pa, DisplayQuantityKind.PRESSURE_DROP, prefs, decimals=2
        )
        lines.append(f"m_dot: {m_txt} | v: {velocity_text or '-'}")
        lines.append(
            f"dp_tot: {delta_p_text or '-'} "
            f"(lin={dp_lin_txt}, loc={dp_loc_txt}, stat={dp_stat_txt})"
        )
        if delta_t_sat_text is not None:
            lines.append(f"dT_sat: {delta_t_sat_text}")
    issue_msgs: list[str] = []
    if solved_edge is not None:
        for warn in solved_edge.warnings:
            issue_msgs.append(f"[{warn.severity.value}] {warn.code}: {warn.message}")
    if edge_summary is not None:
        for issue in edge_summary.issues:
            entry = f"[{issue.severity.value}] {issue.code}: {issue.message}"
            if entry not in issue_msgs:
                issue_msgs.append(entry)
    lines.extend(issue_msgs)
    return "\n".join(lines)


def build_zone_presentation(
    zone: ProjectZoneSI,
    prefs: DisplayPreferencesSI,
    zone_report: ZoneCalculationReportSI | None = None,
) -> ZonePresentationView:
    """Build complete headless UI presentation models from SI zone data and report."""
    validate_p_atm_pa(prefs.p_atm_pa)
    is_solved = (
        zone_report is not None
        and zone_report.status == ZoneRunStatus.SOLVED
        and zone_report.solution is not None
    )
    solution = zone_report.solution if is_solved and zone_report is not None else None
    diagnostics = zone_report.diagnostics if is_solved and zone_report is not None else None

    node_styles: list[tuple[str, ElementVisualStyle]] = []
    node_rows: list[NodeTableRowView] = []
    node_tooltips: list[tuple[str, str]] = []

    for node in zone.nodes:
        level = classify_node_visual_level(node.node_id, zone, zone_report)
        node_styles.append((node.node_id, style_for_visual_level(level)))
        solved_node = _find_solved_node(solution, node.node_id)
        active_node = solved_node if solved_node is not None and solved_node.is_active else None

        elevation_display = format_quantity_display(
            node.elevation_m, DisplayQuantityKind.LENGTH, prefs, decimals=2
        )
        pressure_display = format_quantity_display(
            active_node.p_abs_pa if active_node is not None else None,
            DisplayQuantityKind.PRESSURE_STATE,
            prefs,
            decimals=3,
        )
        temperature_display = format_quantity_display(
            active_node.t_k if active_node is not None else None,
            DisplayQuantityKind.TEMPERATURE,
            prefs,
            decimals=2,
        )
        mass_flow_display = format_quantity_display(
            active_node.nominal_mass_flow_kg_s if active_node is not None else None,
            DisplayQuantityKind.MASS_FLOW,
            prefs,
            decimals=2,
        )
        node_rows.append(
            NodeTableRowView(
                node_id=node.node_id,
                label=node.label,
                role=str(node.role),
                elevation_display=elevation_display,
                pressure_display=pressure_display,
                temperature_display=temperature_display,
                mass_flow_display=mass_flow_display,
                visual_level=level,
            )
        )
        node_tooltips.append(
            (
                node.node_id,
                _build_node_tooltip(
                    node_id=node.node_id,
                    label=node.label,
                    role=str(node.role),
                    elevation_display=elevation_display,
                    solved_node=active_node,
                    level=level,
                    prefs=prefs,
                ),
            )
        )

    edge_styles: list[tuple[str, ElementVisualStyle]] = []
    edge_labels: list[EdgeCanvasLabelView] = []
    edge_rows: list[EdgeTableRowView] = []
    edge_tooltips: list[tuple[str, str]] = []

    for edge in zone.edges:
        level = classify_edge_visual_level(edge.edge_id, zone_report)
        edge_styles.append((edge.edge_id, style_for_visual_level(level)))
        solved_edge = _find_solved_edge(solution, edge.edge_id)
        active_edge = solved_edge if solved_edge is not None and solved_edge.is_active else None
        edge_summary = _find_edge_summary(diagnostics, edge.edge_id)

        velocity_si = _extract_edge_velocity_si(active_edge)
        delta_p_si = active_edge.delta_p_tot_pa if active_edge is not None else None
        delta_t_sat_si = _extract_edge_delta_t_sat_si(
            zone.zone_type, active_edge, edge_summary
        )
        mass_flow_si = active_edge.nominal_mass_flow_kg_s if active_edge is not None else None

        inner_diameter_display = format_quantity_display(
            edge.pipe.inner_diameter_m, DisplayQuantityKind.DIAMETER, prefs, decimals=2
        )
        length_display = format_quantity_display(
            edge.length_m, DisplayQuantityKind.LENGTH, prefs, decimals=2
        )
        mass_flow_display = format_quantity_display(
            mass_flow_si, DisplayQuantityKind.MASS_FLOW, prefs, decimals=2
        )
        velocity_text = (
            format_quantity_display(
                velocity_si, DisplayQuantityKind.VELOCITY, prefs, decimals=2
            )
            if velocity_si is not None
            else None
        )
        delta_p_text = (
            format_quantity_display(
                delta_p_si, DisplayQuantityKind.PRESSURE_DROP, prefs, decimals=2
            )
            if delta_p_si is not None
            else None
        )
        delta_t_sat_text = (
            format_quantity_display(
                delta_t_sat_si, DisplayQuantityKind.TEMP_DELTA, prefs, decimals=2
            )
            if delta_t_sat_si is not None
            else None
        )

        compact_parts = [edge.pipe.label]
        if velocity_text is not None:
            compact_parts.append(f"v={velocity_text}")
        if delta_p_text is not None:
            compact_parts.append(f"dp={delta_p_text}")
        if delta_t_sat_text is not None:
            compact_parts.append(f"dTsat={delta_t_sat_text}")
        compact_text = " | ".join(compact_parts)

        edge_labels.append(
            EdgeCanvasLabelView(
                edge_id=edge.edge_id,
                pipe_label=edge.pipe.label,
                velocity_text=velocity_text,
                delta_p_text=delta_p_text,
                delta_t_sat_text=delta_t_sat_text,
                compact_text=compact_text,
            )
        )
        edge_rows.append(
            EdgeTableRowView(
                edge_id=edge.edge_id,
                source_node_id=edge.source_node_id,
                target_node_id=edge.target_node_id,
                pipe_label=edge.pipe.label,
                inner_diameter_display=inner_diameter_display,
                length_display=length_display,
                mass_flow_display=mass_flow_display,
                velocity_display=velocity_text if velocity_text is not None else "-",
                delta_p_tot_display=delta_p_text if delta_p_text is not None else "-",
                delta_t_sat_display=delta_t_sat_text if delta_t_sat_text is not None else "-",
                visual_level=level,
            )
        )
        edge_tooltips.append(
            (
                edge.edge_id,
                _build_edge_tooltip(
                    edge=edge,
                    solved_edge=active_edge,
                    edge_summary=edge_summary,
                    level=level,
                    velocity_text=velocity_text,
                    delta_p_text=delta_p_text,
                    delta_t_sat_text=delta_t_sat_text,
                    prefs=prefs,
                ),
            )
        )

    return ZonePresentationView(
        zone_id=zone.zone_id,
        node_styles=tuple(node_styles),
        edge_styles=tuple(edge_styles),
        edge_labels=tuple(edge_labels),
        node_rows=tuple(node_rows),
        edge_rows=tuple(edge_rows),
        node_tooltips=tuple(node_tooltips),
        edge_tooltips=tuple(edge_tooltips),
    )