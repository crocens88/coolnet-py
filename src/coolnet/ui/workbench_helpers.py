"""Headless UI v2 helpers: ASCII-PL labels, geometry, Quick-Fix, graph edits, and tools."""

# Patch 1-2: Sorted imports (I001), module-level CanvasPoint2D defaults (B008), direct
# FluidStateSI.phase access (B009), and subcritical pressure-bisection fallback in
# build_saturation_table_si when CoolProp PQ flash fails near p_crit on zeotropic blends.

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from coolnet.catalog.losses import crane_turbulent_friction_factor, effective_zeta_si
from coolnet.catalog.models import FittingSnapshotSI, LossModelType, PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import NodeRole
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.thermo import (
    PhaseRegion,
    SaturationReference,
    saturation_from_pressure_si,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_pt_si,
)
from coolnet.project.element_params import NodeDeviceKind, default_node_params_for_kind
from coolnet.project.models import (
    CanvasPoint2D,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.project.runner import ZoneCalculationReportSI, ZoneRunStatus
from coolnet.ui.canvas_geometry import CanvasRect2D
from coolnet.ui.unit_presenter import EdgeCanvasLabelView, VisualDiagnosticLevel


class WorkbenchHelperError(ValueError):
    """Domain/UI helper error raised by workbench_helpers."""


class SchematicSymbolKind(StrEnum):
    EVAPORATOR = "evaporator"
    COMPRESSOR = "compressor"
    CONDENSER = "condenser"
    TEE = "tee"
    VALVE = "valve"


_ROLE_ASCII_PL: Final[dict[NodeRole, str]] = {
    NodeRole.SOURCE: "Zrodlo",
    NodeRole.SINK: "Odbiornik",
    NodeRole.JUNCTION: "Trojnik",
    NodeRole.THROUGH: "Przelot",
}

_ZONE_ASCII_PL: Final[dict[PipelineZone, str]] = {
    PipelineZone.SUCTION: "Ssawna",
    PipelineZone.DISCHARGE: "Tloczna",
    PipelineZone.LIQUID: "Cieczowa",
    PipelineZone.CONDENSATE_DRAIN: "Splyw skroplin",
    PipelineZone.TWO_PHASE: "Dwufazowa",
    PipelineZone.SECONDARY_FLUID: "Ciecz wtorna",
}

_LEVEL_ASCII_PL: Final[dict[VisualDiagnosticLevel, str]] = {
    VisualDiagnosticLevel.INACTIVE_OR_DRAFT: "SZKIC",
    VisualDiagnosticLevel.OK: "OK",
    VisualDiagnosticLevel.CRITICAL_PATH: "OK (KRYT)",
    VisualDiagnosticLevel.WARNING: "OSTRZ",
    VisualDiagnosticLevel.CRITICAL_ALARM: "ALARM",
}

_SYMBOL_ASCII_PL: Final[dict[SchematicSymbolKind, str]] = {
    SchematicSymbolKind.EVAPORATOR: "Parownik",
    SchematicSymbolKind.COMPRESSOR: "Sprezarka",
    SchematicSymbolKind.CONDENSER: "Skraplacz",
    SchematicSymbolKind.TEE: "Trojnik",
    SchematicSymbolKind.VALVE: "Zawor/Opor",
}

_SYMBOL_ID_PREFIX: Final[dict[SchematicSymbolKind, str]] = {
    SchematicSymbolKind.EVAPORATOR: "EVAP",
    SchematicSymbolKind.COMPRESSOR: "COMP",
    SchematicSymbolKind.CONDENSER: "COND",
    SchematicSymbolKind.TEE: "TEE",
    SchematicSymbolKind.VALVE: "VALV",
}

_SYMBOL_DEVICE_KIND: Final[dict[SchematicSymbolKind, NodeDeviceKind]] = {
    SchematicSymbolKind.EVAPORATOR: NodeDeviceKind.EVAPORATOR,
    SchematicSymbolKind.COMPRESSOR: NodeDeviceKind.COMPRESSOR,
    SchematicSymbolKind.CONDENSER: NodeDeviceKind.CONDENSER,
    SchematicSymbolKind.TEE: NodeDeviceKind.JUNCTION,
    SchematicSymbolKind.VALVE: NodeDeviceKind.VALVE,
}


def _ascii_clean(text: str) -> str:
    table = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
    translated = text.translate(table)
    return "".join(ch if ord(ch) < 128 else "?" for ch in translated)


def _require_finite_num(
    value: object,
    name: str,
    *,
    positive: bool = False,
    non_negative: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WorkbenchHelperError(f"{name} must be a finite number.")
    fval = float(value)
    if not math.isfinite(fval):
        raise WorkbenchHelperError(f"{name} must be finite.")
    if positive and fval <= 0.0:
        raise WorkbenchHelperError(f"{name} must be > 0.")
    if non_negative and fval < 0.0:
        raise WorkbenchHelperError(f"{name} must be >= 0.")
    return fval


def role_to_ascii_pl(role: NodeRole) -> str:
    """Translate NodeRole to strict ASCII-PL label."""
    try:
        return _ROLE_ASCII_PL[NodeRole(role)]
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unsupported NodeRole: {role}") from exc


def zone_type_to_ascii_pl(zone_type: PipelineZone) -> str:
    """Translate PipelineZone to strict ASCII-PL label."""
    try:
        return _ZONE_ASCII_PL[PipelineZone(zone_type)]
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unsupported PipelineZone: {zone_type}") from exc


def visual_level_to_ascii_pl(level: VisualDiagnosticLevel) -> str:
    """Translate VisualDiagnosticLevel to strict ASCII-PL status text."""
    try:
        return _LEVEL_ASCII_PL[VisualDiagnosticLevel(level)]
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unsupported VisualDiagnosticLevel: {level}") from exc


def symbol_kind_to_ascii_pl(symbol: SchematicSymbolKind) -> str:
    """Translate SchematicSymbolKind to strict ASCII-PL palette label."""
    try:
        return _SYMBOL_ASCII_PL[SchematicSymbolKind(symbol)]
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unsupported SchematicSymbolKind: {symbol}") from exc


def default_role_for_symbol(
    symbol: SchematicSymbolKind,
    zone_type: PipelineZone,
) -> NodeRole:
    """Return context-aware default NodeRole for a schematic symbol in a zone."""
    sym = SchematicSymbolKind(symbol)
    zt = PipelineZone(zone_type)
    if sym == SchematicSymbolKind.TEE:
        return NodeRole.JUNCTION
    if sym == SchematicSymbolKind.VALVE:
        return NodeRole.THROUGH
    if sym == SchematicSymbolKind.EVAPORATOR:
        return NodeRole.SOURCE if zt == PipelineZone.SUCTION else NodeRole.SINK
    if sym == SchematicSymbolKind.COMPRESSOR:
        if zt == PipelineZone.SUCTION:
            return NodeRole.SINK
        return NodeRole.SOURCE
    if sym == SchematicSymbolKind.CONDENSER:
        if zt == PipelineZone.DISCHARGE:
            return NodeRole.SINK
        return NodeRole.SOURCE
    raise WorkbenchHelperError(f"Unhandled symbol kind: {symbol}")


def infer_node_symbol_kind(
    node: ProjectNodeSI,
    zone_type: PipelineZone,
) -> SchematicSymbolKind:
    """Infer schematic symbol from node ID/label prefixes or role+zone fallback."""
    if node.symbol_kind is not None:
        try:
            return SchematicSymbolKind(node.symbol_kind)
        except ValueError:
            pass
    tokens = f"{node.node_id} {node.label}".upper().replace("_", "-")
    parts = [p for chunk in tokens.split() for p in chunk.split("-") if p]
    for part in parts:
        if part.startswith(("EVAP", "PAR")):
            return SchematicSymbolKind.EVAPORATOR
        if part.startswith(("COMP", "SPR")):
            return SchematicSymbolKind.COMPRESSOR
        if part.startswith(("COND", "SKR")):
            return SchematicSymbolKind.CONDENSER
        if part.startswith(("VALV", "ZAW")):
            return SchematicSymbolKind.VALVE
        if part.startswith(("TEE", "TROJ")):
            return SchematicSymbolKind.TEE
    if node.role == NodeRole.JUNCTION:
        return SchematicSymbolKind.TEE
    if node.role == NodeRole.THROUGH:
        return SchematicSymbolKind.VALVE
    if node.role == NodeRole.SOURCE:
        if zone_type == PipelineZone.SUCTION:
            return SchematicSymbolKind.EVAPORATOR
        if zone_type in (PipelineZone.LIQUID, PipelineZone.CONDENSATE_DRAIN):
            return SchematicSymbolKind.CONDENSER
        return SchematicSymbolKind.COMPRESSOR
    if zone_type == PipelineZone.SUCTION:
        return SchematicSymbolKind.COMPRESSOR
    if zone_type == PipelineZone.DISCHARGE:
        return SchematicSymbolKind.CONDENSER
    return SchematicSymbolKind.EVAPORATOR


@dataclass(frozen=True, slots=True)
class TwoLineEdgeLabel:
    line1: str
    line2: str
    full_text: str


@dataclass(frozen=True, slots=True)
class LabelPlacement2D:
    center_px: CanvasPoint2D
    bbox_px: CanvasRect2D
    collided_before_clamp: bool


def snap_angle_45(anchor: CanvasPoint2D, target: CanvasPoint2D) -> CanvasPoint2D:
    """Snap target point to the nearest 45-degree ray from anchor preserving radius."""
    ax = _require_finite_num(anchor.x, "anchor.x")
    ay = _require_finite_num(anchor.y, "anchor.y")
    tx = _require_finite_num(target.x, "target.x")
    ty = _require_finite_num(target.y, "target.y")
    dx = tx - ax
    dy = ty - ay
    radius = math.hypot(dx, dy)
    if radius < 1e-9:
        return anchor
    step = math.pi / 4.0
    snapped = round(math.atan2(dy, dx) / step) * step
    return CanvasPoint2D(
        x=ax + radius * math.cos(snapped),
        y=ay + radius * math.sin(snapped),
    )


def format_two_line_edge_label(
    label_view: EdgeCanvasLabelView,
    level: VisualDiagnosticLevel,
) -> TwoLineEdgeLabel:
    """Format compact 2-line ASCII-PL pipe label with warning/alarm marker."""
    bang = " [!]" if int(level) >= int(VisualDiagnosticLevel.WARNING) else ""
    pipe_txt = _ascii_clean(label_view.pipe_label)
    vel_txt = _ascii_clean(label_view.velocity_text) if label_view.velocity_text else "-"
    dp_txt = _ascii_clean(label_view.delta_p_text) if label_view.delta_p_text else "-"
    line1 = f"{pipe_txt} | v={vel_txt}{bang}"
    if label_view.delta_t_sat_text:
        dts_txt = _ascii_clean(label_view.delta_t_sat_text)
        line2 = f"dp={dp_txt} | dTsat={dts_txt}"
    else:
        line2 = f"dp={dp_txt}"
    return TwoLineEdgeLabel(line1=line1, line2=line2, full_text=f"{line1}\n{line2}")


def _rect_intersection_area(a: CanvasRect2D, b: CanvasRect2D) -> float:
    ix = min(a.x_max, b.x_max) - max(a.x_min, b.x_min)
    if ix <= 0.0:
        return 0.0
    iy = min(a.y_max, b.y_max) - max(a.y_min, b.y_min)
    if iy <= 0.0:
        return 0.0
    return ix * iy


def _viewport_overflow_area(
    rect: CanvasRect2D,
    vp_w: float,
    vp_h: float,
    margin: float,
) -> float:
    left = max(0.0, margin - rect.x_min)
    right = max(0.0, rect.x_max - (vp_w - margin))
    top = max(0.0, margin - rect.y_min)
    bottom = max(0.0, rect.y_max - (vp_h - margin))
    return (left + right) * max(1.0, rect.y_max - rect.y_min) + (
        top + bottom
    ) * max(1.0, rect.x_max - rect.x_min)


_DEFAULT_USER_OFFSET_PX: Final[CanvasPoint2D] = CanvasPoint2D(0.0, 0.0)


def compute_edge_label_placement(
    polyline_px: Sequence[CanvasPoint2D],
    viewport_width_px: float,
    viewport_height_px: float,
    *,
    obstacle_rects_px: Sequence[CanvasRect2D] = (),
    user_offset_px: CanvasPoint2D = _DEFAULT_USER_OFFSET_PX,
    label_width_px: float = 168.0,
    label_height_px: float = 34.0,
    perp_offset_px: float = 20.0,
    margin_px: float = 6.0,
) -> LabelPlacement2D:
    """Place a 2-line edge label avoiding node obstacles and clamping inside viewport."""
    if len(polyline_px) < 2:
        raise WorkbenchHelperError("polyline_px must contain at least 2 points.")
    vp_w = _require_finite_num(viewport_width_px, "viewport_width_px", positive=True)
    vp_h = _require_finite_num(viewport_height_px, "viewport_height_px", positive=True)
    lbl_w = _require_finite_num(label_width_px, "label_width_px", positive=True)
    lbl_h = _require_finite_num(label_height_px, "label_height_px", positive=True)
    perp = _require_finite_num(perp_offset_px, "perp_offset_px", non_negative=True)
    margin = _require_finite_num(margin_px, "margin_px", non_negative=True)
    uox = _require_finite_num(user_offset_px.x, "user_offset_px.x")
    uoy = _require_finite_num(user_offset_px.y, "user_offset_px.y")

    best_p0 = polyline_px[0]
    best_p1 = polyline_px[1]
    best_len = -1.0
    for idx in range(len(polyline_px) - 1):
        p0 = polyline_px[idx]
        p1 = polyline_px[idx + 1]
        _require_finite_num(p0.x, "point.x")
        _require_finite_num(p0.y, "point.y")
        _require_finite_num(p1.x, "point.x")
        _require_finite_num(p1.y, "point.y")
        seg_len = math.hypot(p1.x - p0.x, p1.y - p0.y)
        if seg_len > best_len:
            best_len = seg_len
            best_p0 = p0
            best_p1 = p1

    dx = best_p1.x - best_p0.x
    dy = best_p1.y - best_p0.y
    if best_len > 1e-9:
        nx = -dy / best_len
        ny = dx / best_len
        if ny > 0.0:
            nx = -nx
            ny = -ny
    else:
        nx, ny = 0.0, -1.0

    half_w = 0.5 * lbl_w
    half_h = 0.5 * lbl_h
    candidates: list[tuple[float, float, int, CanvasPoint2D, float]] = []
    rank = 0
    for frac in (0.5, 0.35, 0.65):
        for sign in (1.0, -1.0):
            cx = best_p0.x + frac * dx + sign * perp * nx + uox
            cy = best_p0.y + frac * dy + sign * perp * ny + uoy
            rect = CanvasRect2D(
                x_min=cx - half_w,
                y_min=cy - half_h,
                x_max=cx + half_w,
                y_max=cy + half_h,
            )
            obs_area = sum(
                _rect_intersection_area(rect, obs) for obs in obstacle_rects_px
            )
            ovf_area = _viewport_overflow_area(rect, vp_w, vp_h, margin)
            candidates.append((obs_area, ovf_area, rank, CanvasPoint2D(cx, cy), obs_area))
            rank += 1

    first_obs_area = candidates[0][4]
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    chosen_center = candidates[0][3]
    collided = first_obs_area > 1e-9

    eff_mx = margin if vp_w >= lbl_w + 2.0 * margin else max(0.0, 0.5 * (vp_w - lbl_w))
    eff_my = margin if vp_h >= lbl_h + 2.0 * margin else max(0.0, 0.5 * (vp_h - lbl_h))

    if vp_w >= lbl_w:
        clamped_x = min(max(chosen_center.x, eff_mx + half_w), vp_w - eff_mx - half_w)
        x_min = max(0.0, clamped_x - half_w)
        x_max = min(vp_w, clamped_x + half_w)
        clamped_x = 0.5 * (x_min + x_max)
    else:
        clamped_x = 0.5 * vp_w
        x_min = clamped_x - half_w
        x_max = clamped_x + half_w

    if vp_h >= lbl_h:
        clamped_y = min(max(chosen_center.y, eff_my + half_h), vp_h - eff_my - half_h)
        y_min = max(0.0, clamped_y - half_h)
        y_max = min(vp_h, clamped_y + half_h)
        clamped_y = 0.5 * (y_min + y_max)
    else:
        clamped_y = 0.5 * vp_h
        y_min = clamped_y - half_h
        y_max = clamped_y + half_h

    return LabelPlacement2D(
        center_px=CanvasPoint2D(x=clamped_x, y=clamped_y),
        bbox_px=CanvasRect2D(x_min=x_min, y_min=y_min, x_max=x_max, y_max=y_max),
        collided_before_clamp=collided,
    )


@dataclass(frozen=True, slots=True)
class QuickFixSuggestion:
    edge_id: str
    step_direction: int
    current_pipe: PipeSnapshotSI
    suggested_pipe: PipeSnapshotSI
    button_text_ascii_pl: str
    reason_ascii_pl: str


def _lookup_solved_edge(solution: object, edge_id: str) -> object | None:
    getter = getattr(solution, "get_edge_result", None)
    if callable(getter):
        try:
            return getter(edge_id)
        except (KeyError, ValueError):
            return None
    for attr in ("edge_results", "edges", "solved_edges"):
        container = getattr(solution, attr, None)
        if isinstance(container, dict):
            return container.get(edge_id)
        if isinstance(container, (list, tuple)):
            for item in container:
                if getattr(item, "edge_id", None) == edge_id:
                    return item
    return None


def compute_edge_cumulative_dp_pa(
    edge_id: str,
    zone_report: ZoneCalculationReportSI | None,
) -> float | None:
    """Return maximum cumulative path delta_p_tot_pa passing through edge_id."""
    if zone_report is None or zone_report.status != ZoneRunStatus.SOLVED:
        return None
    if zone_report.diagnostics is not None:
        paths = zone_report.diagnostics.paths
        active_vals = [
            float(p.delta_p_tot_pa)
            for p in paths
            if p.is_active and edge_id in p.edge_ids
        ]
        if active_vals:
            return max(active_vals)
        all_vals = [float(p.delta_p_tot_pa) for p in paths if edge_id in p.edge_ids]
        if all_vals:
            return max(all_vals)
    if zone_report.solution is not None:
        solved_edge = _lookup_solved_edge(zone_report.solution, edge_id)
        if solved_edge is not None:
            dp_val = getattr(solved_edge, "delta_p_tot_pa", None)
            if isinstance(dp_val, (int, float)):
                return float(dp_val)
    return None


def _extract_nominal_and_limit_velocity(
    seg_diag: object,
    zone_report: ZoneCalculationReportSI,
    edge_id: str,
) -> tuple[float | None, float | None]:
    vo = getattr(seg_diag, "velocity_oil_diag", None)
    crit = getattr(seg_diag, "criteria", None)
    v_nom: float | None = None
    for attr in (
        "v_max_m_s",
        "v_nominal_m_s",
        "nominal_velocity_m_s",
        "velocity_nominal_m_s",
        "velocity_m_s",
    ):
        val = getattr(vo, attr, None) if vo is not None else None
        if isinstance(val, (int, float)) and val > 0.0:
            v_nom = float(val)
            break
    if v_nom is None and zone_report.solution is not None:
        solved_edge = _lookup_solved_edge(zone_report.solution, edge_id)
        for holder in (solved_edge, getattr(solved_edge, "run_result", None)):
            val = getattr(holder, "v_max_m_s", None) if holder is not None else None
            if isinstance(val, (int, float)) and val > 0.0:
                v_nom = float(val)
                break

    v_lim: float | None = None
    for holder in (crit, vo):
        if holder is None:
            continue
        for attr in ("v_max_m_s", "max_velocity_m_s", "v_max_limit_m_s"):
            val = getattr(holder, attr, None)
            if isinstance(val, (int, float)) and val > 0.0:
                v_lim = float(val)
                break
        if v_lim is not None:
            break
    return v_nom, v_lim


def suggest_quick_fix_pipe(
    zone: ProjectZoneSI,
    edge_id: str,
    zone_report: ZoneCalculationReportSI | None,
    repo: CatalogRepository,
) -> QuickFixSuggestion | None:
    """Suggest +1 or -1 neighbor pipe size to resolve velocity, dTsat, or oil alarms."""
    try:
        edge = zone.get_edge(edge_id)
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unknown edge_id in zone: {edge_id}") from exc

    if (
        zone_report is None
        or zone_report.status != ZoneRunStatus.SOLVED
        or zone_report.diagnostics is None
    ):
        return None
    try:
        summary = zone_report.diagnostics.get_edge_summary(edge_id)
    except (KeyError, ValueError):
        return None
    if not summary.is_active:
        return None

    seg_diag = summary.segment_diagnostics
    vo = getattr(seg_diag, "velocity_oil_diag", None) if seg_diag is not None else None
    sd = getattr(seg_diag, "saturation_diag", None) if seg_diag is not None else None

    vmax_bad = vo is not None and not bool(getattr(vo, "is_max_velocity_ok", True))
    dtsat_bad = sd is not None and getattr(sd, "is_delta_t_sat_ok", True) is False
    flash_bad = sd is not None and bool(getattr(sd, "has_flash_gas", False))
    subcool_bad = sd is not None and getattr(sd, "is_subcooling_ok", True) is False
    p_rating_bad = not bool(summary.is_pressure_rating_ok)

    step = 0
    reason = ""
    if vmax_bad or dtsat_bad or flash_bad or subcool_bad or p_rating_bad:
        step = 1
        if p_rating_bad:
            reason = "Przekroczone maksymalne cisnienie robocze rury."
        elif vmax_bad:
            reason = "Przekroczona predkosc maksymalna czynnika."
        elif dtsat_bad:
            reason = "Przekroczony dopuszczalny spadek dTsat."
        else:
            reason = "Ryzyko odparowania (flash gas) lub utrata dochlodzenia."
    elif (
        vo is not None
        and bool(getattr(vo, "oil_return_checked", False))
        and getattr(vo, "is_oil_return_nominal_ok", True) is False
    ):
        step = -1
        reason = "Zbyt niska predkosc dla nominalnego powrotu oleju."
    else:
        return None

    series = sorted(
        repo.list_pipes(material_id=edge.pipe.material_id),
        key=lambda s: (s.inner_diameter_m, s.outer_diameter_m, s.pipe_id),
    )
    req_p = float(summary.max_operating_pressure_pa)
    valid_specs = [s for s in series if s.max_pressure_pa >= req_p]
    if not valid_specs:
        return None

    cur_d = edge.pipe.inner_diameter_m
    if step == 1:
        larger = [s for s in valid_specs if s.inner_diameter_m > cur_d + 1e-7]
        if not larger:
            if p_rating_bad:
                same_or_up = [s for s in valid_specs if s.inner_diameter_m >= cur_d - 1e-7]
                if not same_or_up:
                    return None
                chosen_spec = same_or_up[0]
            else:
                return None
        else:
            chosen_spec = larger[0]
    else:
        smaller = [s for s in valid_specs if s.inner_diameter_m < cur_d - 1e-7]
        if not smaller:
            return None
        chosen_spec = smaller[-1]
        if seg_diag is not None:
            v_nom, v_lim = _extract_nominal_and_limit_velocity(
                seg_diag,
                zone_report,
                edge_id,
            )
            if v_nom is not None and v_lim is not None:
                projected_v = v_nom * ((cur_d / chosen_spec.inner_diameter_m) ** 2)
                if projected_v > v_lim:
                    return None

    suggested = repo.snapshot_pipe(chosen_spec.pipe_id)
    lbl_ascii = _ascii_clean(suggested.label)
    return QuickFixSuggestion(
        edge_id=edge_id,
        step_direction=step,
        current_pipe=edge.pipe,
        suggested_pipe=suggested,
        button_text_ascii_pl=f"Napraw: zmien na {lbl_ascii}",
        reason_ascii_pl=reason,
    )


def apply_pipe_to_edge(
    zone: ProjectZoneSI,
    edge_id: str,
    new_pipe: PipeSnapshotSI,
) -> ProjectZoneSI:
    """Return a new ProjectZoneSI with edge_id updated to new_pipe."""
    try:
        edge = zone.get_edge(edge_id)
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unknown edge_id in zone: {edge_id}") from exc
    return upsert_zone_edge(zone, replace(edge, pipe=new_pipe))


def _next_unique_id(prefix: str, existing_ids: set[str]) -> str:
    idx = 1
    while f"{prefix}-{idx}" in existing_ids:
        idx += 1
    return f"{prefix}-{idx}"


def insert_palette_node(
    zone: ProjectZoneSI,
    symbol: SchematicSymbolKind,
    position: CanvasPoint2D,
    *,
    node_id: str | None = None,
    label: str | None = None,
    elevation_m: float | None = 0.0,
) -> tuple[ProjectZoneSI, ProjectNodeSI]:
    """Insert a new schematic node with context-aware role and unique ASCII ID."""
    _require_finite_num(position.x, "position.x")
    _require_finite_num(position.y, "position.y")
    if elevation_m is not None:
        _require_finite_num(elevation_m, "elevation_m")
    sym = SchematicSymbolKind(symbol)
    existing = {n.node_id for n in zone.nodes}
    if node_id is None:
        resolved_id = _next_unique_id(_SYMBOL_ID_PREFIX[sym], existing)
    else:
        cleaned = node_id.strip()
        if not cleaned or cleaned in existing:
            raise WorkbenchHelperError(f"Invalid or duplicate node_id: {node_id!r}")
        resolved_id = cleaned

    role = default_role_for_symbol(sym, zone.zone_type)
    resolved_label = (
        _ascii_clean(label)
        if label is not None
        else f"{symbol_kind_to_ascii_pl(sym)} {resolved_id}"
    )
    node = ProjectNodeSI(
        node_id=resolved_id,
        role=role,
        label=resolved_label,
        elevation_m=elevation_m,
        canvas_pos=position,
        symbol_kind=sym.value,
        engineering=default_node_params_for_kind(_SYMBOL_DEVICE_KIND[sym]),
    )
    return upsert_zone_node(zone, node), node


def connect_nodes_direct(
    zone: ProjectZoneSI,
    source_node_id: str,
    target_node_id: str,
    pipe: PipeSnapshotSI,
    *,
    length_m: float = 10.0,
    waypoints: Sequence[CanvasPoint2D] = (),
    edge_id: str | None = None,
) -> tuple[ProjectZoneSI, ProjectEdgeSI]:
    """Connect two distinct existing nodes in zone with a direct/diagonal pipe edge."""
    if source_node_id == target_node_id:
        raise WorkbenchHelperError("Cannot connect a node to itself.")
    len_m = _require_finite_num(length_m, "length_m", positive=True)
    try:
        src_node = zone.get_node(source_node_id)
        tgt_node = zone.get_node(target_node_id)
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Missing endpoint node in zone: {exc}") from exc

    for wp in waypoints:
        _require_finite_num(wp.x, "waypoint.x")
        _require_finite_num(wp.y, "waypoint.y")

    existing_edges = {e.edge_id for e in zone.edges}
    if edge_id is None:
        resolved_eid = _next_unique_id("E", existing_edges)
    else:
        cleaned = edge_id.strip()
        if not cleaned or cleaned in existing_edges:
            raise WorkbenchHelperError(f"Invalid or duplicate edge_id: {edge_id!r}")
        resolved_eid = cleaned

    elev_change = (
        tgt_node.elevation_m - src_node.elevation_m
        if src_node.elevation_m is not None and tgt_node.elevation_m is not None
        else None
    )
    edge = ProjectEdgeSI(
        edge_id=resolved_eid,
        source_node_id=source_node_id,
        target_node_id=target_node_id,
        pipe=pipe,
        length_m=len_m,
        elevation_change_m=elev_change,
        waypoints=tuple(waypoints),
    )
    return upsert_zone_edge(zone, edge), edge


def reverse_zone_edge(zone: ProjectZoneSI, edge_id: str) -> ProjectZoneSI:
    """Reverse edge direction, waypoint order, and elevation_change_m sign."""
    try:
        edge = zone.get_edge(edge_id)
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unknown edge_id in zone: {edge_id}") from exc

    if edge.elevation_change_m is None:
        new_elev: float | None = None
    elif edge.elevation_change_m == 0.0:
        new_elev = 0.0
    else:
        new_elev = -edge.elevation_change_m

    rev = replace(
        edge,
        source_node_id=edge.target_node_id,
        target_node_id=edge.source_node_id,
        waypoints=tuple(reversed(edge.waypoints)),
        elevation_change_m=new_elev,
    )
    return upsert_zone_edge(zone, rev)


_DEFAULT_DUPLICATE_OFFSET_PX: Final[CanvasPoint2D] = CanvasPoint2D(40.0, 40.0)


def duplicate_zone_node(
    zone: ProjectZoneSI,
    node_id: str,
    *,
    offset: CanvasPoint2D = _DEFAULT_DUPLICATE_OFFSET_PX,
) -> tuple[ProjectZoneSI, ProjectNodeSI]:
    """Duplicate an existing node at a shifted canvas position with a fresh ID."""
    _require_finite_num(offset.x, "offset.x")
    _require_finite_num(offset.y, "offset.y")
    try:
        orig = zone.get_node(node_id)
    except (KeyError, ValueError) as exc:
        raise WorkbenchHelperError(f"Unknown node_id in zone: {node_id}") from exc

    sym = infer_node_symbol_kind(orig, zone.zone_type)
    prefix = _SYMBOL_ID_PREFIX[sym]
    existing = {n.node_id for n in zone.nodes}
    new_id = _next_unique_id(prefix, existing)
    base_pos = orig.canvas_pos if orig.canvas_pos is not None else CanvasPoint2D(0.0, 0.0)
    new_pos = CanvasPoint2D(x=base_pos.x + offset.x, y=base_pos.y + offset.y)
    new_label = f"{_ascii_clean(orig.label)} (kopia)" if orig.label else ""
    dup = ProjectNodeSI(
        node_id=new_id,
        role=orig.role,
        label=new_label,
        elevation_m=orig.elevation_m,
        canvas_pos=new_pos,
        symbol_kind=orig.symbol_kind,
        engineering=orig.engineering,
    )
    return upsert_zone_node(zone, dup), dup


@dataclass(frozen=True, slots=True)
class SaturationRowSI:
    p_sat_pa: float
    t_bubble_k: float
    t_dew_k: float
    glide_k: float
    rho_liq_kg_m3: float
    rho_vap_kg_m3: float
    h_latent_j_kg: float


@dataclass(frozen=True, slots=True)
class FluidStateCalcResultSI:
    fluid: str
    p_abs_pa: float
    t_k: float
    rho_kg_m3: float
    h_j_kg: float
    s_j_kg_k: float
    quality: float | None
    phase: PhaseRegion
    t_bubble_k: float | None
    t_dew_k: float | None
    superheat_k: float | None
    subcooling_k: float | None


def _pick_float(obj: object, *names: str) -> float:
    for name in names:
        val = getattr(obj, name, None)
        if isinstance(val, (int, float)):
            return float(val)
    raise WorkbenchHelperError(f"Missing expected numeric attribute {names} on {type(obj)}.")


def _extract_sat_row(sat: object) -> SaturationRowSI:
    liq = getattr(sat, "liquid", None) or getattr(sat, "bubble", None)
    vap = getattr(sat, "vapor", None) or getattr(sat, "dew", None)

    p_sat = None
    for name in ("p_sat_pa", "p_abs_pa", "pressure_pa", "p_dew_pa", "p_bubble_pa"):
        val = getattr(sat, name, None)
        if isinstance(val, (int, float)):
            p_sat = float(val)
            break
    if p_sat is None and vap is not None:
        p_sat = _pick_float(vap, "p_abs_pa", "p_pa", "pressure_pa")
    if p_sat is None:
        raise WorkbenchHelperError("Cannot extract saturation pressure.")

    t_bub = (
        _pick_float(liq, "t_k", "temperature_k")
        if liq is not None and not hasattr(sat, "t_bubble_k")
        else _pick_float(sat, "t_bubble_k", "bubble_temp_k", "t_sat_k")
    )
    t_dew = (
        _pick_float(vap, "t_k", "temperature_k")
        if vap is not None and not hasattr(sat, "t_dew_k")
        else _pick_float(sat, "t_dew_k", "dew_temp_k", "t_sat_k")
    )
    glide_raw = getattr(sat, "glide_k", getattr(sat, "temperature_glide_k", None))
    glide = float(glide_raw) if isinstance(glide_raw, (int, float)) else max(0.0, t_dew - t_bub)

    rho_liq = (
        _pick_float(liq, "rho_kg_m3", "density_kg_m3")
        if liq is not None
        and not any(
            hasattr(sat, n)
            for n in ("rho_liq_kg_m3", "rho_liquid_kg_m3", "liquid_density_kg_m3")
        )
        else _pick_float(
            sat,
            "rho_liq_kg_m3",
            "rho_liquid_kg_m3",
            "liquid_density_kg_m3",
            "rho_bubble_kg_m3",
        )
    )
    rho_vap = (
        _pick_float(vap, "rho_kg_m3", "density_kg_m3")
        if vap is not None
        and not any(
            hasattr(sat, n)
            for n in ("rho_vap_kg_m3", "rho_vapor_kg_m3", "vapor_density_kg_m3")
        )
        else _pick_float(
            sat,
            "rho_vap_kg_m3",
            "rho_vapor_kg_m3",
            "vapor_density_kg_m3",
            "rho_dew_kg_m3",
        )
    )

    h_lat_raw = None
    for name in ("h_latent_j_kg", "h_fg_j_kg", "latent_heat_j_kg"):
        val = getattr(sat, name, None)
        if isinstance(val, (int, float)):
            h_lat_raw = float(val)
            break
    if h_lat_raw is None:
        h_l = (
            _pick_float(liq, "h_j_kg", "enthalpy_j_kg")
            if liq is not None
            else _pick_float(
                sat,
                "h_liq_j_kg",
                "h_liquid_j_kg",
                "liquid_enthalpy_j_kg",
                "h_bubble_j_kg",
            )
        )
        h_v = (
            _pick_float(vap, "h_j_kg", "enthalpy_j_kg")
            if vap is not None
            else _pick_float(
                sat,
                "h_vap_j_kg",
                "h_vapor_j_kg",
                "vapor_enthalpy_j_kg",
                "h_dew_j_kg",
            )
        )
        h_lat_raw = h_v - h_l

    return SaturationRowSI(
        p_sat_pa=p_sat,
        t_bubble_k=t_bub,
        t_dew_k=t_dew,
        glide_k=glide,
        rho_liq_kg_m3=rho_liq,
        rho_vap_kg_m3=rho_vap,
        h_latent_j_kg=h_lat_raw,
    )


_FALLBACK_PRESSURE_GRID_PA: Final[tuple[float, ...]] = (
    5_000.0,
    15_000.0,
    40_000.0,
    100_000.0,
    250_000.0,
    600_000.0,
    1_200_000.0,
    2_200_000.0,
    3_200_000.0,
    3_900_000.0,
    4_300_000.0,
)


def _row_ref_temp_k(row: SaturationRowSI, reference: SaturationReference) -> float:
    if reference == SaturationReference.BUBBLE:
        return row.t_bubble_k
    if reference == SaturationReference.MIDPOINT:
        return 0.5 * (row.t_bubble_k + row.t_dew_k)
    return row.t_dew_k


def _solve_sat_row_by_pressure_si(
    fluid_name: str,
    t_target_k: float,
    reference: SaturationReference,
) -> SaturationRowSI:
    samples: list[tuple[float, float, SaturationRowSI]] = []
    for p_pa in _FALLBACK_PRESSURE_GRID_PA:
        try:
            row = _extract_sat_row(saturation_from_pressure_si(fluid_name, p_pa))
        except ValueError:
            continue
        t_ref = _row_ref_temp_k(row, reference)
        samples.append((p_pa, t_ref, row))
        if len(samples) >= 2 and samples[-2][1] <= t_target_k <= t_ref:
            break

    bracket: tuple[float, float, SaturationRowSI, SaturationRowSI] | None = None
    for idx in range(len(samples) - 1):
        p_lo, t_lo, r_lo = samples[idx]
        p_hi, t_hi, r_hi = samples[idx + 1]
        if t_lo <= t_target_k <= t_hi:
            bracket = (p_lo, p_hi, r_lo, r_hi)
            break
    if bracket is None:
        raise ValueError(f"Temperature {t_target_k} K outside subcritical pressure grid.")

    p_lo, p_hi, best_row, hi_row = bracket
    if abs(_row_ref_temp_k(hi_row, reference) - t_target_k) < 1e-6:
        return hi_row
    for _ in range(48):
        p_mid = 0.5 * (p_lo + p_hi)
        mid_row = _extract_sat_row(saturation_from_pressure_si(fluid_name, p_mid))
        t_mid = _row_ref_temp_k(mid_row, reference)
        best_row = mid_row
        if abs(t_mid - t_target_k) < 1e-6:
            break
        if t_mid < t_target_k:
            p_lo = p_mid
        else:
            p_hi = p_mid
    return best_row


def build_saturation_table_si(
    fluid_name: str,
    *,
    t_min_k: float = 243.15,
    t_max_k: float = 323.15,
    step_k: float = 5.0,
    reference: SaturationReference = SaturationReference.DEW,
) -> tuple[SaturationRowSI, ...]:
    """Generate a saturation property table across [t_min_k, t_max_k] in SI units."""
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        raise WorkbenchHelperError("fluid_name must be a non-empty string.")
    t_lo = _require_finite_num(t_min_k, "t_min_k", positive=True)
    t_hi = _require_finite_num(t_max_k, "t_max_k", positive=True)
    dt = _require_finite_num(step_k, "step_k", positive=True)
    if t_lo > t_hi:
        raise WorkbenchHelperError("t_min_k must be <= t_max_k.")

    rows: list[SaturationRowSI] = []
    idx = 0
    last_err: Exception | None = None
    while True:
        t_cur = t_lo + idx * dt
        if t_cur > t_hi + 1e-9:
            break
        t_eval = min(t_cur, t_hi)
        try:
            sat = saturation_from_temperature_si(fluid_name, t_eval, reference=reference)
            rows.append(_extract_sat_row(sat))
        except ValueError as exc:
            try:
                rows.append(_solve_sat_row_by_pressure_si(fluid_name, t_eval, reference))
            except ValueError as fallback_exc:
                last_err = fallback_exc
                if not rows:
                    raise WorkbenchHelperError(
                        f"Saturation lookup failed for {fluid_name!r} at {t_eval} K: {exc}"
                    ) from exc
                break
        idx += 1

    if not rows:
        raise WorkbenchHelperError(f"Empty saturation table for {fluid_name!r}: {last_err}")
    return tuple(rows)


def evaluate_fluid_point_si(
    fluid_name: str,
    p_abs_pa: float,
    *,
    t_k: float | None = None,
    superheat_k: float | None = None,
    subcooling_k: float | None = None,
) -> FluidStateCalcResultSI:
    """Evaluate single-point thermodynamic state at pressure and one thermal input."""
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        raise WorkbenchHelperError("fluid_name must be a non-empty string.")
    p_pa = _require_finite_num(p_abs_pa, "p_abs_pa", positive=True)
    provided = [x is not None for x in (t_k, superheat_k, subcooling_k)]
    if sum(provided) != 1:
        raise WorkbenchHelperError(
            "Provide exactly one of t_k, superheat_k, or subcooling_k."
        )

    try:
        if t_k is not None:
            tk_val = _require_finite_num(t_k, "t_k", positive=True)
            st = state_from_pt_si(fluid_name, p_pa, tk_val)
        elif superheat_k is not None:
            sh_val = _require_finite_num(superheat_k, "superheat_k", non_negative=True)
            st = state_from_p_superheat_si(fluid_name, p_pa, sh_val)
        else:
            assert subcooling_k is not None
            sc_val = _require_finite_num(subcooling_k, "subcooling_k", non_negative=True)
            st = state_from_p_subcooling_si(fluid_name, p_pa, sc_val)
    except ValueError as exc:
        raise WorkbenchHelperError(f"Thermodynamic state calculation failed: {exc}") from exc

    t_bub: float | None = None
    t_dew: float | None = None
    try:
        sat_p = saturation_from_pressure_si(fluid_name, p_pa)
        sat_row = _extract_sat_row(sat_p)
        t_bub = sat_row.t_bubble_k
        t_dew = sat_row.t_dew_k
    except ValueError:
        t_bub = None
        t_dew = None

    resolved_fluid = str(
        getattr(st, "fluid", None)
        or getattr(st, "fluid_name", None)
        or fluid_name
    )
    resolved_p = _pick_float(st, "p_abs_pa", "p_pa", "pressure_pa")
    resolved_t = _pick_float(st, "t_k", "temperature_k")
    resolved_rho = _pick_float(st, "rho_kg_m3", "density_kg_m3")
    resolved_h = _pick_float(st, "h_j_kg", "enthalpy_j_kg")
    resolved_s = _pick_float(st, "s_j_kg_k", "entropy_j_kg_k")
    q_raw = getattr(st, "quality", getattr(st, "vapor_quality", None))
    quality = float(q_raw) if isinstance(q_raw, (int, float)) else None
    phase = PhaseRegion(st.phase)

    sh_attr = getattr(st, "superheat_k", None)
    sc_attr = getattr(st, "subcooling_k", None)
    if isinstance(sh_attr, (int, float)):
        sh_out: float | None = float(sh_attr)
    elif t_dew is not None and phase in (
        PhaseRegion.SUPERHEATED_VAPOR,
        PhaseRegion.SATURATED_VAPOR,
    ):
        sh_out = max(0.0, resolved_t - t_dew)
    else:
        sh_out = None

    if isinstance(sc_attr, (int, float)):
        sc_out: float | None = float(sc_attr)
    elif t_bub is not None and phase in (
        PhaseRegion.SUBCOOLED_LIQUID,
        PhaseRegion.SATURATED_LIQUID,
    ):
        sc_out = max(0.0, t_bub - resolved_t)
    else:
        sc_out = None

    return FluidStateCalcResultSI(
        fluid=resolved_fluid,
        p_abs_pa=resolved_p,
        t_k=resolved_t,
        rho_kg_m3=resolved_rho,
        h_j_kg=resolved_h,
        s_j_kg_k=resolved_s,
        quality=quality,
        phase=phase,
        t_bubble_k=t_bub,
        t_dew_k=t_dew,
        superheat_k=sh_out,
        subcooling_k=sc_out,
    )


@dataclass(frozen=True, slots=True)
class ValveLossConversionSI:
    inner_diameter_m: float
    friction_factor: float
    zeta: float
    kv_m3_h: float | None
    leq_m: float
    leq_over_d: float


def convert_local_loss_metrics_si(
    inner_diameter_m: float,
    *,
    roughness_m: float = 1.5e-6,
    friction_factor: float | None = None,
    zeta: float | None = None,
    kv_m3_h: float | None = None,
    leq_m: float | None = None,
    leq_over_d: float | None = None,
) -> ValveLossConversionSI:
    """Convert between zeta, Kv [m3/h], Leq [m], and Leq/D for a given pipe diameter."""
    d_in = _require_finite_num(inner_diameter_m, "inner_diameter_m", positive=True)
    eps = _require_finite_num(roughness_m, "roughness_m", non_negative=True)
    if friction_factor is not None:
        f_val = _require_finite_num(friction_factor, "friction_factor", positive=True)
    else:
        try:
            f_val = crane_turbulent_friction_factor(d_in, eps)
        except ValueError as exc:
            raise WorkbenchHelperError(f"Invalid friction factor inputs: {exc}") from exc

    given = [x is not None for x in (zeta, kv_m3_h, leq_m, leq_over_d)]
    if sum(given) != 1:
        raise WorkbenchHelperError(
            "Provide exactly one of zeta, kv_m3_h, leq_m, or leq_over_d."
        )

    try:
        if zeta is not None:
            zeta_val = _require_finite_num(zeta, "zeta", non_negative=True)
        elif kv_m3_h is not None:
            kv_in = _require_finite_num(kv_m3_h, "kv_m3_h", positive=True)
            snap = FittingSnapshotSI(
                fitting_id="_conv_kv",
                name="Valve Kv",
                category="valve",
                model_type=LossModelType.KV,
                parameter_value=kv_in,
            )
            zeta_val = effective_zeta_si(
                snap,
                d_in,
                roughness_m=eps,
                friction_factor=f_val,
            )
        elif leq_m is not None:
            lm_in = _require_finite_num(leq_m, "leq_m", non_negative=True)
            if lm_in == 0.0:
                zeta_val = 0.0
            else:
                snap = FittingSnapshotSI(
                    fitting_id="_conv_leqm",
                    name="Equivalent length",
                    category="fitting",
                    model_type=LossModelType.LEQ_M,
                    parameter_value=lm_in,
                )
                zeta_val = effective_zeta_si(
                    snap,
                    d_in,
                    roughness_m=eps,
                    friction_factor=f_val,
                )
        else:
            assert leq_over_d is not None
            ld_in = _require_finite_num(leq_over_d, "leq_over_d", non_negative=True)
            if ld_in == 0.0:
                zeta_val = 0.0
            else:
                snap = FittingSnapshotSI(
                    fitting_id="_conv_leqd",
                    name="Equivalent L/D",
                    category="fitting",
                    model_type=LossModelType.LEQ_OVER_D,
                    parameter_value=ld_in,
                )
                zeta_val = effective_zeta_si(
                    snap,
                    d_in,
                    roughness_m=eps,
                    friction_factor=f_val,
                )
    except ValueError as exc:
        raise WorkbenchHelperError(f"Local loss conversion failed: {exc}") from exc

    leq_over_d_out = zeta_val / f_val
    leq_m_out = leq_over_d_out * d_in
    if zeta_val == 0.0:
        kv_out: float | None = None
    else:
        unit_kv_snap = FittingSnapshotSI(
            fitting_id="_unit_kv",
            name="Unit Kv",
            category="valve",
            model_type=LossModelType.KV,
            parameter_value=1.0,
        )
        zeta_unit_kv = effective_zeta_si(
            unit_kv_snap,
            d_in,
            roughness_m=eps,
            friction_factor=f_val,
        )
        kv_out = math.sqrt(zeta_unit_kv / zeta_val)

    return ValveLossConversionSI(
        inner_diameter_m=d_in,
        friction_factor=f_val,
        zeta=zeta_val,
        kv_m3_h=kv_out,
        leq_m=leq_m_out,
        leq_over_d=leq_over_d_out,
    )