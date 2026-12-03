from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from coolnet.catalog.losses import evaluate_local_losses_si
from coolnet.catalog.models import (
    ChemicalIncompatibilityError,
    PipeSnapshotSI,
    check_material_compatibility,
)
from coolnet.core.hydraulics import HydraulicsError
from coolnet.core.network_balance import (
    LeafFlowBoundarySI,
    NetworkBalanceInputSI,
    solve_network_balance_si,
)
from coolnet.core.network_diagnostics import (
    ZoneNetworkDiagnosticsResultSI,
    evaluate_zone_network_diagnostics_si,
)
from coolnet.core.network_solver import (
    NetworkPressureMode,
    NetworkSolverError,
    ThermalBoundarySpecSI,
    ZoneNetworkSolverInputSI,
    ZoneNetworkSolverResultSI,
    solve_zone_network_si,
)
from coolnet.core.network_topology import (
    NetworkEdgeInputSI,
    NetworkNodeInputSI,
    TreeArchetype,
    ValidatedZoneNetworkSI,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.pipe_sizing import (
    DoubleRiserRecommendationSI,
    NeighborComparisonSI,
    NeighborPipeSummarySI,
    NeighborRejectionCode,
    PipeSizingError,
    PipeSizingInputSI,
    SizingStatus,
    _evaluate_candidate,
    build_neighbor_comparison_si,
    select_pipe_from_series_si,
)
from coolnet.core.pipe_solver import (
    BoundaryStateInputSI,
    CalculationDirection,
    PipeSegmentRunInputSI,
    PipeSolverError,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import (
    PipelineZone,
    PipeOrientation,
    ZoneDesignCriteriaSI,
    classify_pipe_orientation,
    default_zone_criteria_si,
)
from coolnet.core.secondary_fluids import (
    SecondaryFluidError,
    secondary_fluid_state_si,
)
from coolnet.core.thermo import (
    ExpectedPhase,
    SaturationReference,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)
from coolnet.core.two_phase import (
    TwoPhaseError,
    TwoPhaseEvolutionMode,
    TwoPhasePipeInputSI,
    solve_two_phase_pipe_si,
)
from coolnet.core.validation import (
    STANDARD_GRAVITY_M_S2,
    ValidationIssue,
    ValidationSeverity,
)

DEFAULT_SIZING_MAX_ITER: Final[int] = 60
DEFAULT_SECONDARY_DP_BUDGET_PA: Final[float] = 50000.0


class NetworkSizingError(ValueError):
    pass


class EdgeSizingStatus(StrEnum):
    SINGLE_SELECTED = "single_selected"
    DOUBLE_RISER = "double_riser"
    LOCKED = "locked"
    SKIPPED_INACTIVE = "skipped_inactive"
    NO_SUITABLE_PIPE = "no_suitable_pipe"


class NetworkSizingStatus(StrEnum):
    OPTIMAL = "optimal"
    PARTIAL_LOCKED_LIMIT = "partial_locked_limit"
    BUDGET_UNACHIEVABLE = "budget_unachievable"
    IDLE_NETWORK = "idle_network"


@dataclass(frozen=True, slots=True)
class DoubleRiserEdgePlanSI:
    edge_id: str
    recommendation: DoubleRiserRecommendationSI


@dataclass(frozen=True, slots=True)
class EdgeSizingSummarySI:
    edge_id: str
    status: EdgeSizingStatus
    initial_pipe: PipeSnapshotSI
    selected_pipe: PipeSnapshotSI
    was_modified: bool
    allocated_unit_dp_pa_m: float | None
    final_delta_p_friction_pa: float
    final_velocity_max_m_s: float | None
    double_riser: DoubleRiserRecommendationSI | None = None
    issues: tuple[ValidationIssue, ...] = ()
    neighbor_comparison: NeighborComparisonSI | None = None


@dataclass(frozen=True, slots=True)
class NetworkSizingInputSI:
    solver_input: ZoneNetworkSolverInputSI
    candidates: tuple[PipeSnapshotSI, ...]
    locked_edge_ids: tuple[str, ...] = ()
    criteria: ZoneDesignCriteriaSI | None = None
    max_delta_t_sat_budget_k: float | None = None
    max_delta_p_budget_pa: float | None = None
    design_pressure_pa: float | None = None
    allow_double_riser: bool = True
    max_global_iterations: int = DEFAULT_SIZING_MAX_ITER


@dataclass(frozen=True, slots=True)
class NetworkSizingResultSI:
    status: NetworkSizingStatus
    sized_solver_input: ZoneNetworkSolverInputSI
    solution: ZoneNetworkSolverResultSI
    diagnostics: ZoneNetworkDiagnosticsResultSI
    criteria: ZoneDesignCriteriaSI
    target_delta_t_sat_k: float | None
    target_delta_p_pa: float
    achieved_critical_delta_t_sat_k: float | None
    achieved_critical_delta_p_pa: float
    is_budget_met: bool
    global_iterations: int
    edge_summaries: tuple[EdgeSizingSummarySI, ...]
    double_risers: tuple[DoubleRiserEdgePlanSI, ...]
    unfeasible_edge_ids: tuple[str, ...]
    issues: tuple[ValidationIssue, ...] = ()

    def get_edge_summary(self, edge_id: str) -> EdgeSizingSummarySI:
        for summary in self.edge_summaries:
            if summary.edge_id == edge_id:
                return summary
        raise KeyError(f"Unknown edge_id: {edge_id}")

    def pipe_by_edge_id(self) -> dict[str, PipeSnapshotSI]:
        return {summary.edge_id: summary.selected_pipe for summary in self.edge_summaries}


def _require_positive_float(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NetworkSizingError(f"{name} must be a finite positive number.")
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        raise NetworkSizingError(f"{name} must be finite and greater than zero.")
    return val


def _require_positive_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise NetworkSizingError(f"{name} must be an integer >= 1.")
    return value


def _sat_temp_for_ref(
    t_bubble_k: float,
    t_dew_k: float,
    sat_reference: SaturationReference,
) -> float:
    if sat_reference is SaturationReference.BUBBLE:
        return t_bubble_k
    if sat_reference is SaturationReference.MIDPOINT:
        return 0.5 * (t_bubble_k + t_dew_k)
    return t_dew_k


def _effective_sat_reference(
    zone: PipelineZone,
    criteria: ZoneDesignCriteriaSI,
) -> SaturationReference:
    if criteria.sat_reference is not None:
        return criteria.sat_reference
    if zone in (PipelineZone.LIQUID, PipelineZone.CONDENSATE_DRAIN):
        return SaturationReference.BUBBLE
    return SaturationReference.DEW


def compute_pressure_drop_budget_from_delta_t_sat_si(
    fluid_name: str,
    p_ref_pa: float,
    delta_t_sat_k: float,
    *,
    sat_reference: SaturationReference = SaturationReference.DEW,
) -> float:
    p_ref = _require_positive_float(p_ref_pa, "p_ref_pa")
    dt_sat = _require_positive_float(delta_t_sat_k, "delta_t_sat_k")
    try:
        meta = resolve_fluid(fluid_name)
    except ThermoError as exc:
        raise NetworkSizingError(f"Invalid fluid for saturation budget: {exc}") from exc

    if p_ref >= 0.95 * meta.p_crit_pa:
        raise NetworkSizingError(
            "Reference pressure is near or above critical pressure; use max_delta_p_budget_pa."
        )
    try:
        sat0 = saturation_from_pressure_si(fluid_name, p_ref)
    except ThermoError as exc:
        raise NetworkSizingError(f"Failed to evaluate saturation at p_ref_pa: {exc}") from exc
    if sat0.is_supercritical:
        raise NetworkSizingError(
            "Supercritical state requires explicit max_delta_p_budget_pa."
        )

    t0 = _sat_temp_for_ref(sat0.t_bubble_k, sat0.t_dew_k, sat_reference)
    t_floor = meta.t_min_k + 0.5
    if t0 <= t_floor:
        raise NetworkSizingError("Reference pressure is too close to fluid minimum temperature.")
    t_target = max(t_floor, t0 - dt_sat)
    if t_target >= t0:
        return 1.0

    p_lo = p_ref
    t_lo = t0
    for _ in range(40):
        p_try = 0.5 * p_lo
        if p_try < 100.0:
            break
        try:
            sat_try = saturation_from_pressure_si(fluid_name, p_try)
        except ThermoError:
            break
        t_try = _sat_temp_for_ref(sat_try.t_bubble_k, sat_try.t_dew_k, sat_reference)
        p_lo = p_try
        t_lo = t_try
        if t_lo <= t_target or t_lo <= meta.t_min_k + 0.2:
            break

    if t_lo > t_target:
        step_p = p_lo
        for _ in range(20):
            p_try = 0.85 * step_p
            if p_try < 100.0:
                break
            try:
                sat_try = saturation_from_pressure_si(fluid_name, p_try)
            except ThermoError:
                break
            t_try = _sat_temp_for_ref(sat_try.t_bubble_k, sat_try.t_dew_k, sat_reference)
            p_lo = p_try
            t_lo = t_try
            step_p = p_try
            if t_lo <= t_target or t_lo <= meta.t_min_k + 0.2:
                break

    if t_lo >= t_target:
        return max(1.0, p_ref - p_lo)

    lo = p_lo
    hi = p_ref
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        try:
            sat_mid = saturation_from_pressure_si(fluid_name, mid)
        except ThermoError:
            lo = mid
            continue
        t_mid = _sat_temp_for_ref(sat_mid.t_bubble_k, sat_mid.t_dew_k, sat_reference)
        if t_mid < t_target:
            lo = mid
        else:
            hi = mid

    p_target = 0.5 * (lo + hi)
    return max(1.0, p_ref - p_target)


def _prepare_candidates(
    candidates: tuple[PipeSnapshotSI, ...],
    fluid_name: str | None,
) -> tuple[PipeSnapshotSI, ...]:
    if not candidates:
        raise NetworkSizingError("candidates must not be empty.")
    dedup: dict[str, PipeSnapshotSI] = {}
    for pipe in candidates:
        if pipe.pipe_id not in dedup:
            dedup[pipe.pipe_id] = pipe
    filtered: list[PipeSnapshotSI] = []
    for pipe in dedup.values():
        if fluid_name is not None:
            try:
                check_material_compatibility(
                    pipe.incompatible_fluids,
                    fluid_name,
                    pipe.material_name,
                )
            except ChemicalIncompatibilityError:
                continue
        filtered.append(pipe)
    if not filtered:
        raise NetworkSizingError("No chemically compatible candidate pipes available.")
    filtered.sort(key=lambda p: (p.inner_diameter_m, p.outer_diameter_m, p.pipe_id))
    return tuple(filtered)


def _resolve_reference_pressure(solver_input: ZoneNetworkSolverInputSI) -> float:
    mode = solver_input.pressure_mode
    if mode in (
        NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        NetworkPressureMode.CONVERGING_KNOWN_ROOT,
    ):
        if solver_input.root_pressure_pa is None:
            raise NetworkSizingError("root_pressure_pa is required for KNOWN_ROOT pressure mode.")
        return _require_positive_float(solver_input.root_pressure_pa, "root_pressure_pa")

    if not solver_input.leaf_pressure_limits:
        raise NetworkSizingError("leaf_pressure_limits are required for leaf-pressure mode.")
    pressures = [
        _require_positive_float(lim.pressure_pa, f"leaf_pressure_limits[{lim.node_id}]")
        for lim in solver_input.leaf_pressure_limits
    ]
    if mode is NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES:
        return max(pressures)
    return min(pressures)


def _expected_phase_for_zone(zone: PipelineZone) -> ExpectedPhase | None:
    if zone in (PipelineZone.LIQUID, PipelineZone.CONDENSATE_DRAIN):
        return ExpectedPhase.LIQUID
    if zone in (PipelineZone.SUCTION, PipelineZone.DISCHARGE):
        return ExpectedPhase.VAPOR
    return None


def _resolve_thermal_enthalpy(
    thermal: ThermalBoundarySpecSI,
    *,
    p_ref_pa: float,
    zone: PipelineZone,
    fluid_name: str | None,
    secondary_fluid: SecondaryFluidSpecSI | None,
) -> float:
    if thermal.enthalpy_j_kg is not None:
        return float(thermal.enthalpy_j_kg)
    if secondary_fluid is not None:
        if thermal.t_k is None:
            raise NetworkSizingError("Secondary fluid thermal boundary requires t_k or enthalpy.")
        try:
            st = secondary_fluid_state_si(
                secondary_fluid.carrier,
                p_ref_pa,
                thermal.t_k,
                secondary_fluid.mass_fraction,
            )
        except SecondaryFluidError as exc:
            raise NetworkSizingError(f"Invalid secondary fluid state: {exc}") from exc
        return st.h_j_kg

    if fluid_name is None:
        raise NetworkSizingError("Neither fluid_name nor secondary_fluid is specified.")
    try:
        if thermal.superheat_k is not None:
            return state_from_p_superheat_si(fluid_name, p_ref_pa, thermal.superheat_k).h_j_kg
        if thermal.subcooling_k is not None:
            return state_from_p_subcooling_si(fluid_name, p_ref_pa, thermal.subcooling_k).h_j_kg
        if thermal.t_k is not None:
            return state_from_pt_si(
                fluid_name,
                p_ref_pa,
                thermal.t_k,
                expected_phase=_expected_phase_for_zone(zone),
            ).h_j_kg
        if thermal.quality is not None:
            sat = saturation_from_pressure_si(fluid_name, p_ref_pa)
            return sat.h_liq_j_kg + thermal.quality * (sat.h_vap_j_kg - sat.h_liq_j_kg)
    except ThermoError as exc:
        raise NetworkSizingError(f"Failed to resolve thermal boundary enthalpy: {exc}") from exc
    raise NetworkSizingError("ThermalBoundarySpecSI does not specify any thermal property.")


def _secondary_temperature_from_enthalpy_si(
    spec: SecondaryFluidSpecSI,
    p_abs_pa: float,
    target_h_j_kg: float,
    t_guess_k: float | None = None,
) -> float:
    probe_t = t_guess_k if t_guess_k is not None else 283.15
    t_lo = 230.0
    t_hi = 368.0
    try:
        st_probe = secondary_fluid_state_si(spec.carrier, p_abs_pa, probe_t, spec.mass_fraction)
        t_lo = max(t_lo, st_probe.t_freeze_k + 0.5)
        if st_probe.t_boil_k is not None:
            t_hi = min(t_hi, st_probe.t_boil_k - 1.0)
    except SecondaryFluidError:
        pass

    st_lo = None
    for shift in (0.0, 2.0, 5.0, 10.0):
        try:
            st_lo = secondary_fluid_state_si(
                spec.carrier, p_abs_pa, t_lo + shift, spec.mass_fraction
            )
            t_lo = t_lo + shift
            break
        except SecondaryFluidError:
            continue

    st_hi = None
    for cand_hi in (t_hi, 355.0, 340.0, 325.0, probe_t + 20.0):
        if cand_hi <= t_lo:
            continue
        try:
            st_hi = secondary_fluid_state_si(spec.carrier, p_abs_pa, cand_hi, spec.mass_fraction)
            t_hi = cand_hi
            break
        except SecondaryFluidError:
            continue

    if st_lo is None or st_hi is None:
        return probe_t
    if target_h_j_kg <= st_lo.h_j_kg:
        return t_lo
    if target_h_j_kg >= st_hi.h_j_kg:
        return t_hi

    lo, hi = t_lo, t_hi
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        st_mid = secondary_fluid_state_si(spec.carrier, p_abs_pa, mid, spec.mass_fraction)
        if st_mid.h_j_kg < target_h_j_kg:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-6:
            break
    return 0.5 * (lo + hi)


def _guess_secondary_temp(solver_input: ZoneNetworkSolverInputSI) -> float | None:
    if solver_input.root_thermal is not None and solver_input.root_thermal.t_k is not None:
        return solver_input.root_thermal.t_k
    for lt in solver_input.leaf_thermal_specs:
        if lt.thermal.t_k is not None:
            return lt.thermal.t_k
    return None


def _build_edge_boundary(
    *,
    p_abs_pa: float,
    inlet_enthalpy_j_kg: float,
    secondary_fluid: SecondaryFluidSpecSI | None,
    t_guess_k: float | None,
) -> BoundaryStateInputSI:
    if secondary_fluid is not None:
        t_k = _secondary_temperature_from_enthalpy_si(
            secondary_fluid,
            p_abs_pa,
            inlet_enthalpy_j_kg,
            t_guess_k=t_guess_k,
        )
        return BoundaryStateInputSI(p_abs_pa=p_abs_pa, t_k=t_k)
    return BoundaryStateInputSI(p_abs_pa=p_abs_pa, enthalpy_j_kg=inlet_enthalpy_j_kg)


def _estimate_density(
    *,
    p_abs_pa: float,
    enthalpy_j_kg: float,
    fluid_name: str | None,
    secondary_fluid: SecondaryFluidSpecSI | None,
    t_guess_k: float | None,
) -> float:
    if secondary_fluid is not None:
        t_k = _secondary_temperature_from_enthalpy_si(
            secondary_fluid,
            p_abs_pa,
            enthalpy_j_kg,
            t_guess_k=t_guess_k,
        )
        return secondary_fluid_state_si(
            secondary_fluid.carrier, p_abs_pa, t_k, secondary_fluid.mass_fraction
        ).rho_kg_m3
    assert fluid_name is not None
    return state_from_ph_si(fluid_name, p_abs_pa, enthalpy_j_kg).rho_kg_m3


def _rebuild_solver_input(
    solver_input: ZoneNetworkSolverInputSI,
    pipe_map: dict[str, PipeSnapshotSI],
) -> ZoneNetworkSolverInputSI:
    net = solver_input.network
    nodes = tuple(
        NetworkNodeInputSI(
            node_id=n.node_id,
            role=n.role,
            label=n.label,
            elevation_m=n.elevation_m,
        )
        for n in net.nodes
    )
    edges = tuple(
        NetworkEdgeInputSI(
            edge_id=e.edge_id,
            source_node_id=e.source_node_id,
            target_node_id=e.target_node_id,
            pipe=pipe_map[e.edge_id],
            length_m=e.length_m,
            elevation_change_m=e.elevation_change_m,
            fittings=e.fittings,
            area_changes=e.area_changes,
            zeta_extra=e.zeta_extra,
            ambient_heat_w=e.ambient_heat_w,
        )
        for e in net.edges
    )
    rebuilt_net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=net.zone,
            nodes=nodes,
            edges=edges,
            fluid_name=net.fluid_name,
            secondary_fluid=net.secondary_fluid,
            archetype_hint=net.archetype,
        )
    )
    return replace(solver_input, network=rebuilt_net)


def _next_larger_candidate(
    current_pipe: PipeSnapshotSI,
    sorted_candidates: tuple[PipeSnapshotSI, ...],
    design_pressure_pa: float,
) -> PipeSnapshotSI | None:
    for cand in sorted_candidates:
        if (
            cand.inner_diameter_m > current_pipe.inner_diameter_m + 1e-12
            and cand.max_pressure_pa >= design_pressure_pa
        ):
            return cand
    return None


def _is_budget_met(
    diagnostics: ZoneNetworkDiagnosticsResultSI,
    target_dt: float | None,
    target_dp: float,
) -> bool:
    crit = diagnostics.critical_path
    if target_dt is not None and crit.delta_t_sat_tot_k is not None:
        return crit.delta_t_sat_tot_k <= target_dt + 1e-9
    return max(0.0, crit.delta_p_tot_pa) <= target_dp + 1e-6


def _pick_double_riser_nominal_pipe(
    res_evaluations: tuple,
    selected_pipe: PipeSnapshotSI | None,
    dr_rec: DoubleRiserRecommendationSI,
    *,
    prefer_largest: bool,
) -> PipeSnapshotSI:
    if not prefer_largest and selected_pipe is not None:
        return selected_pipe
    nom_feasible = [ev.pipe for ev in res_evaluations if ev.is_feasible_at_nominal_only]
    if nom_feasible:
        return nom_feasible[-1] if prefer_largest else nom_feasible[0]
    return dr_rec.auxiliary_riser


def _solve_and_diagnose(
    sized_input: ZoneNetworkSolverInputSI,
    criteria_eff: ZoneDesignCriteriaSI,
    target_dt: float | None,
) -> tuple[ZoneNetworkSolverResultSI, ZoneNetworkDiagnosticsResultSI]:
    solution = solve_zone_network_si(sized_input)
    diagnostics = evaluate_zone_network_diagnostics_si(
        network=sized_input.network,
        solution=solution,
        criteria=criteria_eff,
        zone_max_delta_t_sat_k=target_dt,
    )
    return solution, diagnostics


def _validate_sizing_request(
    request: NetworkSizingInputSI,
) -> tuple[ValidatedZoneNetworkSI, tuple[PipeSnapshotSI, ...], set[str], int]:
    net = request.solver_input.network
    if net.zone is PipelineZone.TWO_PHASE:
        raise NetworkSizingError("Automatic network sizing does not support TWO_PHASE zones.")
    if request.max_delta_t_sat_budget_k is not None:
        _require_positive_float(request.max_delta_t_sat_budget_k, "max_delta_t_sat_budget_k")
    if request.max_delta_p_budget_pa is not None:
        _require_positive_float(request.max_delta_p_budget_pa, "max_delta_p_budget_pa")
    if request.design_pressure_pa is not None:
        _require_positive_float(request.design_pressure_pa, "design_pressure_pa")
    max_iter = _require_positive_int(request.max_global_iterations, "max_global_iterations")

    edge_ids = {e.edge_id for e in net.edges}
    for eid in request.locked_edge_ids:
        if eid not in edge_ids:
            raise NetworkSizingError(f"Unknown edge_id in locked_edge_ids: {eid}")
    sorted_candidates = _prepare_candidates(request.candidates, net.fluid_name)
    return net, sorted_candidates, set(request.locked_edge_ids), max_iter


def _determine_budgets(
    request: NetworkSizingInputSI,
    net: ValidatedZoneNetworkSI,
    criteria_eff: ZoneDesignCriteriaSI,
    p_ref: float,
) -> tuple[float | None, float]:
    if net.zone is PipelineZone.SECONDARY_FLUID or net.fluid_name is None:
        target_dp = (
            float(request.max_delta_p_budget_pa)
            if request.max_delta_p_budget_pa is not None
            else DEFAULT_SECONDARY_DP_BUDGET_PA
        )
        return None, target_dp

    try:
        meta = resolve_fluid(net.fluid_name)
    except ThermoError as exc:
        raise NetworkSizingError(f"Invalid refrigerant: {exc}") from exc

    is_supercritical = p_ref >= 0.95 * meta.p_crit_pa
    if not is_supercritical:
        try:
            is_supercritical = saturation_from_pressure_si(net.fluid_name, p_ref).is_supercritical
        except ThermoError:
            is_supercritical = True

    if is_supercritical:
        target_dp = (
            float(request.max_delta_p_budget_pa)
            if request.max_delta_p_budget_pa is not None
            else DEFAULT_SECONDARY_DP_BUDGET_PA
        )
        return None, target_dp

    target_dt = (
        float(request.max_delta_t_sat_budget_k)
        if request.max_delta_t_sat_budget_k is not None
        else criteria_eff.max_delta_t_sat_k
    )
    if request.max_delta_p_budget_pa is not None and target_dt is None:
        return None, float(request.max_delta_p_budget_pa)
    if target_dt is not None:
        sat_ref = _effective_sat_reference(net.zone, criteria_eff)
        target_dp = compute_pressure_drop_budget_from_delta_t_sat_si(
            net.fluid_name,
            p_ref,
            target_dt,
            sat_reference=sat_ref,
        )
        return target_dt, target_dp
    return None, DEFAULT_SECONDARY_DP_BUDGET_PA


def _find_direct_neighbor_pipes(
    reference_pipe: PipeSnapshotSI,
    sorted_candidates: tuple[PipeSnapshotSI, ...],
) -> tuple[PipeSnapshotSI | None, PipeSnapshotSI | None]:
    same_material = [p for p in sorted_candidates if p.material_id == reference_pipe.material_id]
    pool = same_material if same_material else list(sorted_candidates)
    ref_d = reference_pipe.inner_diameter_m
    smaller: PipeSnapshotSI | None = None
    larger: PipeSnapshotSI | None = None
    for pipe in pool:
        if pipe.inner_diameter_m < ref_d - 1e-9:
            smaller = pipe
        elif pipe.inner_diameter_m > ref_d + 1e-9 and larger is None:
            larger = pipe
    return smaller, larger


def _evaluate_two_phase_neighbor(
    *,
    step_direction: int,
    pipe: PipeSnapshotSI | None,
    reference_pipe: PipeSnapshotSI,
    reference_is_feasible: bool,
    net: ValidatedZoneNetworkSI,
    edge_id: str,
    p_in_pa: float,
    inlet_enthalpy_j_kg: float,
    mass_flow_kg_s: float,
    area_changes: tuple,
    design_p: float,
    j_dop: float | None,
) -> NeighborPipeSummarySI:
    if pipe is None:
        return NeighborPipeSummarySI(
            step_direction=step_direction,
            pipe=None,
            is_series_boundary=True,
            rejection_codes=(NeighborRejectionCode.SERIES_BOUNDARY,),
        )
    edge = net.get_edge(edge_id)
    vol_m3 = pipe.unit_volume_m3_per_m * edge.length_m
    if pipe.max_pressure_pa < max(p_in_pa, design_p):
        return NeighborPipeSummarySI(
            step_direction=step_direction,
            pipe=pipe,
            is_series_boundary=False,
            internal_volume_m3=vol_m3,
            rejection_codes=(NeighborRejectionCode.MAX_PRESSURE_EXCEEDED,),
        )
    assert net.fluid_name is not None
    try:
        tp_res = solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name=net.fluid_name,
                pipe=pipe,
                length_m=edge.length_m,
                mass_flow_kg_s=mass_flow_kg_s,
                p_in_pa=p_in_pa,
                enthalpy_in_j_kg=inlet_enthalpy_j_kg,
                evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
                elevation_change_m=edge.elevation_change_m,
                fittings=edge.fittings,
                area_changes=area_changes,
                zeta_extra=edge.zeta_extra,
            )
        )
    except (TwoPhaseError, HydraulicsError, ThermoError):
        return NeighborPipeSummarySI(
            step_direction=step_direction,
            pipe=pipe,
            is_series_boundary=False,
            internal_volume_m3=vol_m3,
            rejection_codes=(NeighborRejectionCode.SOLVER_INFEASIBLE,),
        )

    codes: list[NeighborRejectionCode] = []
    if max(tp_res.inlet.p_abs_pa, tp_res.outlet.p_abs_pa) > pipe.max_pressure_pa:
        codes.append(NeighborRejectionCode.MAX_PRESSURE_EXCEEDED)
    unit_dp = tp_res.delta_p_friction_pa / edge.length_m
    if j_dop is not None and j_dop > 0.0 and unit_dp > j_dop:
        codes.append(NeighborRejectionCode.PRESSURE_DROP_BUDGET_EXCEEDED)
    if (
        not codes
        and step_direction == 1
        and (reference_is_feasible or pipe.inner_diameter_m > reference_pipe.inner_diameter_m)
    ):
        codes.append(NeighborRejectionCode.OVERSIZED_VOLUME_PENALTY)

    return NeighborPipeSummarySI(
        step_direction=step_direction,
        pipe=pipe,
        is_series_boundary=False,
        unit_friction_drop_pa_m=unit_dp,
        internal_volume_m3=vol_m3,
        rejection_codes=tuple(codes),
    )


def _build_network_edge_neighbor_comparison(
    *,
    net: ValidatedZoneNetworkSI,
    edge_id: str,
    reference_pipe: PipeSnapshotSI,
    reference_is_feasible: bool,
    sorted_candidates: tuple[PipeSnapshotSI, ...],
    solution: ZoneNetworkSolverResultSI,
    inlet_enthalpy_j_kg: float,
    nominal_mass_flow_kg_s: float,
    min_load_fraction: float,
    area_changes: tuple,
    criteria_eff: ZoneDesignCriteriaSI,
    design_p: float,
    p_ref: float,
    j_dop: float | None,
    t_guess_k: float | None,
    allow_double_riser: bool,
) -> NeighborComparisonSI:
    edge = net.get_edge(edge_id)
    solved_edge = solution.get_edge(edge_id)
    smaller_pipe, larger_pipe = _find_direct_neighbor_pipes(reference_pipe, sorted_candidates)

    if net.zone is PipelineZone.TWO_PHASE:
        p_in = (
            solved_edge.two_phase_result.inlet.p_abs_pa
            if solved_edge.two_phase_result is not None
            else p_ref
        )
        smaller_s = _evaluate_two_phase_neighbor(
            step_direction=-1,
            pipe=smaller_pipe,
            reference_pipe=reference_pipe,
            reference_is_feasible=reference_is_feasible,
            net=net,
            edge_id=edge_id,
            p_in_pa=p_in,
            inlet_enthalpy_j_kg=inlet_enthalpy_j_kg,
            mass_flow_kg_s=nominal_mass_flow_kg_s,
            area_changes=area_changes,
            design_p=design_p,
            j_dop=j_dop,
        )
        larger_s = _evaluate_two_phase_neighbor(
            step_direction=1,
            pipe=larger_pipe,
            reference_pipe=reference_pipe,
            reference_is_feasible=reference_is_feasible,
            net=net,
            edge_id=edge_id,
            p_in_pa=p_in,
            inlet_enthalpy_j_kg=inlet_enthalpy_j_kg,
            mass_flow_kg_s=nominal_mass_flow_kg_s,
            area_changes=area_changes,
            design_p=design_p,
            j_dop=j_dop,
        )
        return NeighborComparisonSI(
            reference_pipe=reference_pipe,
            reference_internal_volume_m3=reference_pipe.unit_volume_m3_per_m * edge.length_m,
            smaller=smaller_s,
            larger=larger_s,
        )

    p_in = (
        solved_edge.single_phase_result.inlet.p_abs_pa
        if solved_edge.single_phase_result is not None
        else p_ref
    )
    inlet_boundary = _build_edge_boundary(
        p_abs_pa=p_in,
        inlet_enthalpy_j_kg=inlet_enthalpy_j_kg,
        secondary_fluid=net.secondary_fluid,
        t_guess_k=t_guess_k,
    )
    neighbor_pipes = tuple(p for p in (smaller_pipe, larger_pipe) if p is not None)
    eff_j_dop = j_dop if (j_dop is not None and j_dop > 0.0) else None
    local_req = PipeSizingInputSI(
        candidates=neighbor_pipes if neighbor_pipes else (reference_pipe,),
        zone=net.zone,
        length_m=edge.length_m,
        mass_flow_nominal_kg_s=nominal_mass_flow_kg_s,
        boundary=inlet_boundary,
        direction=CalculationDirection.FORWARD,
        fluid_name=net.fluid_name,
        secondary_fluid=net.secondary_fluid,
        elevation_change_m=edge.elevation_change_m,
        fittings=edge.fittings,
        area_changes=area_changes,
        zeta_extra=edge.zeta_extra,
        min_load_fraction=min_load_fraction,
        design_pressure_pa=design_p,
        criteria=criteria_eff,
        max_unit_friction_drop_pa_m=eff_j_dop,
        allow_double_riser=allow_double_riser,
    )
    required_p_max = max(inlet_boundary.p_abs_pa, design_p)
    neighbor_evals = tuple(
        _evaluate_candidate(
            pipe=pipe,
            request=local_req,
            eff_criteria=criteria_eff,
            required_p_max=required_p_max,
            mass_flow_kg_s=nominal_mass_flow_kg_s,
            min_load_fraction=min_load_fraction,
        )
        for pipe in neighbor_pipes
    )
    return build_neighbor_comparison_si(
        reference_pipe=reference_pipe,
        reference_is_feasible=reference_is_feasible,
        evaluations=neighbor_evals,
        request=local_req,
    )


def size_zone_network_si(request: NetworkSizingInputSI) -> NetworkSizingResultSI:
    net, sorted_candidates, locked_set, max_iter = _validate_sizing_request(request)
    solver_input = request.solver_input
    p_ref = _resolve_reference_pressure(solver_input)
    criteria_eff = request.criteria or default_zone_criteria_si(net.zone, net.fluid_name)
    target_dt, target_dp = _determine_budgets(request, net, criteria_eff, p_ref)
    design_p = (
        float(request.design_pressure_pa) if request.design_pressure_pa is not None else p_ref
    )
    t_guess_k = _guess_secondary_temp(solver_input)

    root_h: float | None = None
    if solver_input.root_thermal is not None:
        root_h = _resolve_thermal_enthalpy(
            solver_input.root_thermal,
            p_ref_pa=p_ref,
            zone=net.zone,
            fluid_name=net.fluid_name,
            secondary_fluid=net.secondary_fluid,
        )
    leaf_thermal_map = {lt.node_id: lt.thermal for lt in solver_input.leaf_thermal_specs}
    resolved_leaves: list[LeafFlowBoundarySI] = []
    for lf in solver_input.leaf_flows:
        if lf.inlet_enthalpy_j_kg is not None:
            resolved_leaves.append(lf)
        elif lf.node_id in leaf_thermal_map:
            h_leaf = _resolve_thermal_enthalpy(
                leaf_thermal_map[lf.node_id],
                p_ref_pa=p_ref,
                zone=net.zone,
                fluid_name=net.fluid_name,
                secondary_fluid=net.secondary_fluid,
            )
            resolved_leaves.append(replace(lf, inlet_enthalpy_j_kg=h_leaf))
        elif net.archetype is TreeArchetype.CONVERGING and root_h is not None:
            resolved_leaves.append(replace(lf, inlet_enthalpy_j_kg=root_h))
        else:
            resolved_leaves.append(lf)

    balance = solve_network_balance_si(
        NetworkBalanceInputSI(
            network=net,
            leaf_boundaries=tuple(resolved_leaves),
            root_enthalpy_j_kg=root_h,
            root_check_mass_flow_kg_s=solver_input.root_check_mass_flow_kg_s,
            part_load_mode=solver_input.part_load_mode,
            zone_min_load_fraction=solver_input.zone_min_load_fraction,
            auto_node_area_changes=solver_input.auto_node_area_changes,
        )
    )

    if balance.is_idle:
        solution, diagnostics = _solve_and_diagnose(solver_input, criteria_eff, target_dt)
        idle_summaries = tuple(
            EdgeSizingSummarySI(
                edge_id=e.edge_id,
                status=(
                    EdgeSizingStatus.LOCKED
                    if e.edge_id in locked_set
                    else EdgeSizingStatus.SKIPPED_INACTIVE
                ),
                initial_pipe=e.pipe,
                selected_pipe=e.pipe,
                was_modified=False,
                allocated_unit_dp_pa_m=None,
                final_delta_p_friction_pa=solution.get_edge(e.edge_id).delta_p_friction_pa,
                final_velocity_max_m_s=None,
            )
            for e in net.edges
        )
        return NetworkSizingResultSI(
            status=NetworkSizingStatus.IDLE_NETWORK,
            sized_solver_input=solver_input,
            solution=solution,
            diagnostics=diagnostics,
            criteria=criteria_eff,
            target_delta_t_sat_k=target_dt,
            target_delta_p_pa=target_dp,
            achieved_critical_delta_t_sat_k=diagnostics.critical_path.delta_t_sat_tot_k,
            achieved_critical_delta_p_pa=diagnostics.critical_path.delta_p_tot_pa,
            is_budget_met=True,
            global_iterations=0,
            edge_summaries=idle_summaries,
            double_risers=(),
            unfeasible_edge_ids=(),
        )

    med_pipe = sorted_candidates[len(sorted_candidates) // 2]
    is_compressible_zone = net.fluid_name is not None and net.zone in (
        PipelineZone.SUCTION,
        PipelineZone.DISCHARGE,
    )
    dp_locked_est: dict[str, float] = {}
    dp_stat_est: dict[str, float] = {}
    xi_arm_est: dict[str, float] = {}
    edge_boundaries: dict[str, BoundaryStateInputSI] = {}

    for edge in net.edges:
        eid = edge.edge_id
        bal_edge = balance.get_edge(eid)
        if not bal_edge.is_active:
            continue
        boundary = _build_edge_boundary(
            p_abs_pa=p_ref,
            inlet_enthalpy_j_kg=bal_edge.inlet_enthalpy_j_kg,
            secondary_fluid=net.secondary_fluid,
            t_guess_k=t_guess_k,
        )
        edge_boundaries[eid] = boundary
        rho_e = _estimate_density(
            p_abs_pa=p_ref,
            enthalpy_j_kg=bal_edge.inlet_enthalpy_j_kg,
            fluid_name=net.fluid_name,
            secondary_fluid=net.secondary_fluid,
            t_guess_k=t_guess_k,
        )
        if eid in locked_set:
            try:
                run = solve_pipe_segment_si(
                    PipeSegmentRunInputSI(
                        pipe=edge.pipe,
                        length_m=edge.length_m,
                        mass_flow_kg_s=bal_edge.nominal_mass_flow_kg_s,
                        boundary=boundary,
                        direction=CalculationDirection.FORWARD,
                        fluid_name=net.fluid_name,
                        secondary_fluid=net.secondary_fluid,
                        elevation_change_m=edge.elevation_change_m,
                        fittings=edge.fittings,
                        area_changes=bal_edge.effective_area_changes,
                        zeta_extra=edge.zeta_extra,
                    )
                )
                dp_locked_est[eid] = run.delta_p_friction_pa
                dp_stat_est[eid] = run.delta_p_stat_pa
            except (PipeSolverError, HydraulicsError, ThermoError, SecondaryFluidError):
                dp_locked_est[eid] = target_dp
                dp_stat_est[eid] = rho_e * STANDARD_GRAVITY_M_S2 * edge.elevation_change_m
        else:
            dp_stat_est[eid] = rho_e * STANDARD_GRAVITY_M_S2 * edge.elevation_change_m
            if not edge.fittings and edge.zeta_extra == 0.0:
                xi_arm_est[eid] = 0.0
            else:
                zeta_fit = 0.0
                if edge.fittings:
                    loc = evaluate_local_losses_si(
                        edge.fittings,
                        inner_diameter_m=med_pipe.inner_diameter_m,
                        rho_kg_m3=rho_e,
                        mass_flow_kg_s=bal_edge.nominal_mass_flow_kg_s,
                        roughness_m=med_pipe.roughness_m,
                        inlet_pressure_pa=p_ref,
                        is_compressible=is_compressible_zone,
                    )
                    zeta_fit = loc.zeta_sum
                zeta_est = max(0.0, zeta_fit + edge.zeta_extra)
                xi_arm_est[eid] = min(
                    5.0,
                    zeta_est * med_pipe.inner_diameter_m / (0.02 * edge.length_m),
                )

    j_dop_edge: dict[str, float] = {}
    for path in net.paths:
        if not path.edge_ids:
            continue
        if not all(balance.get_edge(eid).is_active for eid in path.edge_ids):
            continue
        sum_locked = sum(dp_locked_est.get(eid, 0.0) for eid in path.edge_ids if eid in locked_set)
        sum_stat = sum(dp_stat_est.get(eid, 0.0) for eid in path.edge_ids)
        denom = sum(
            net.get_edge(eid).length_m * (1.0 + xi_arm_est.get(eid, 0.0))
            for eid in path.edge_ids
            if eid not in locked_set
        )
        if denom <= 0.0:
            continue
        j_dop_path = (target_dp - sum_locked - max(0.0, sum_stat)) / denom
        for eid in path.edge_ids:
            if eid in locked_set:
                continue
            prev = j_dop_edge.get(eid)
            j_dop_edge[eid] = j_dop_path if prev is None else min(prev, j_dop_path)

    selected_pipes: dict[str, PipeSnapshotSI] = {}
    edge_status: dict[str, EdgeSizingStatus] = {}
    edge_double_risers: dict[str, DoubleRiserRecommendationSI] = {}
    edge_issues: dict[str, list[ValidationIssue]] = {e.edge_id: [] for e in net.edges}
    unfeasible_set: set[str] = set()
    unlocked_active_ids: set[str] = set()

    ps_ok_cands = [p for p in sorted_candidates if p.max_pressure_pa >= design_p]
    fallback_pipe = ps_ok_cands[-1] if ps_ok_cands else sorted_candidates[-1]

    for edge in net.edges:
        eid = edge.edge_id
        if eid in locked_set:
            selected_pipes[eid] = edge.pipe
            edge_status[eid] = EdgeSizingStatus.LOCKED
            continue
        bal_edge = balance.get_edge(eid)
        if not bal_edge.is_active:
            selected_pipes[eid] = edge.pipe
            edge_status[eid] = EdgeSizingStatus.SKIPPED_INACTIVE
            continue

        unlocked_active_ids.add(eid)
        j_dop = j_dop_edge.get(eid)
        boundary = edge_boundaries[eid]
        base_local_req = PipeSizingInputSI(
            candidates=sorted_candidates,
            zone=net.zone,
            length_m=edge.length_m,
            mass_flow_nominal_kg_s=bal_edge.nominal_mass_flow_kg_s,
            boundary=boundary,
            direction=CalculationDirection.FORWARD,
            fluid_name=net.fluid_name,
            secondary_fluid=net.secondary_fluid,
            elevation_change_m=edge.elevation_change_m,
            fittings=edge.fittings,
            area_changes=bal_edge.effective_area_changes,
            zeta_extra=edge.zeta_extra,
            min_load_fraction=bal_edge.effective_min_load_fraction,
            design_pressure_pa=design_p,
            criteria=criteria_eff,
            max_unit_friction_drop_pa_m=None,
            allow_double_riser=request.allow_double_riser,
        )

        chosen = False
        if j_dop is not None and j_dop > 0.0:
            try:
                res1 = select_pipe_from_series_si(
                    replace(base_local_req, max_unit_friction_drop_pa_m=j_dop)
                )
            except PipeSizingError:
                res1 = None
            if res1 is not None and res1.status is SizingStatus.SINGLE_PIPE_SELECTED:
                assert res1.selected_pipe is not None
                selected_pipes[eid] = res1.selected_pipe
                edge_status[eid] = EdgeSizingStatus.SINGLE_SELECTED
                chosen = True
            elif (
                res1 is not None
                and res1.status is SizingStatus.DOUBLE_RISER_RECOMMENDED
                and res1.double_riser is not None
            ):
                selected_pipes[eid] = _pick_double_riser_nominal_pipe(
                    res1.evaluations,
                    res1.selected_pipe,
                    res1.double_riser,
                    prefer_largest=False,
                )
                edge_status[eid] = EdgeSizingStatus.DOUBLE_RISER
                edge_double_risers[eid] = res1.double_riser
                chosen = True

        if not chosen:
            try:
                res2 = select_pipe_from_series_si(base_local_req)
            except PipeSizingError:
                res2 = None
            if res2 is not None and res2.status is SizingStatus.SINGLE_PIPE_SELECTED:
                feasible_pipes = [ev.pipe for ev in res2.evaluations if ev.is_feasible]
                selected_pipes[eid] = (
                    feasible_pipes[-1] if feasible_pipes else (res2.selected_pipe or fallback_pipe)
                )
                edge_status[eid] = EdgeSizingStatus.SINGLE_SELECTED
            elif (
                res2 is not None
                and res2.status is SizingStatus.DOUBLE_RISER_RECOMMENDED
                and res2.double_riser is not None
            ):
                selected_pipes[eid] = _pick_double_riser_nominal_pipe(
                    res2.evaluations,
                    res2.selected_pipe,
                    res2.double_riser,
                    prefer_largest=True,
                )
                edge_status[eid] = EdgeSizingStatus.DOUBLE_RISER
                edge_double_risers[eid] = res2.double_riser
            else:
                selected_pipes[eid] = fallback_pipe
                edge_status[eid] = EdgeSizingStatus.NO_SUITABLE_PIPE
                unfeasible_set.add(eid)
                edge_issues[eid].append(
                    ValidationIssue(
                        field=f"edge:{eid}",
                        code="network_sizing_no_suitable_pipe",
                        message=(
                            f"No candidate pipe satisfies criteria for edge {eid}; "
                            f"using fallback {fallback_pipe.pipe_id}."
                        ),
                        severity=ValidationSeverity.ERROR,
                    )
                )

    global_iterations = 0
    sized_input = _rebuild_solver_input(solver_input, selected_pipes)
    solution: ZoneNetworkSolverResultSI | None = None
    diagnostics: ZoneNetworkDiagnosticsResultSI | None = None

    while True:
        try:
            solution, diagnostics = _solve_and_diagnose(sized_input, criteria_eff, target_dt)
            break
        except (NetworkSolverError, PipeSolverError, HydraulicsError) as exc:
            if global_iterations >= max_iter:
                raise NetworkSizingError(
                    f"Network solver failed to converge during sizing: {exc}"
                ) from exc
            growable = [
                eid
                for eid in unlocked_active_ids
                if _next_larger_candidate(selected_pipes[eid], sorted_candidates, design_p)
                is not None
            ]
            if not growable:
                raise NetworkSizingError(
                    f"Network solver failed and no larger candidate pipe is available: {exc}"
                ) from exc
            growable.sort(key=lambda eid: (selected_pipes[eid].inner_diameter_m, eid))
            target_eid = growable[0]
            nxt = _next_larger_candidate(selected_pipes[target_eid], sorted_candidates, design_p)
            assert nxt is not None
            selected_pipes[target_eid] = nxt
            global_iterations += 1
            sized_input = _rebuild_solver_input(solver_input, selected_pipes)

    assert solution is not None and diagnostics is not None

    while global_iterations < max_iter:
        budget_ok = _is_budget_met(diagnostics, target_dt, target_dp)
        vel_bad = sorted(
            es.edge_id
            for es in diagnostics.edge_summaries
            if es.edge_id in unlocked_active_ids
            and es.edge_id not in unfeasible_set
            and es.segment_diagnostics is not None
            and not es.segment_diagnostics.velocity_oil_diag.is_max_velocity_ok
        )
        if budget_ok and not vel_bad:
            break

        improved = False
        if vel_bad:
            for eid in vel_bad:
                nxt = _next_larger_candidate(selected_pipes[eid], sorted_candidates, design_p)
                if nxt is None:
                    continue
                trial_pipes = {**selected_pipes, eid: nxt}
                try:
                    trial_input = _rebuild_solver_input(solver_input, trial_pipes)
                    trial_sol, trial_diag = _solve_and_diagnose(
                        trial_input, criteria_eff, target_dt
                    )
                except (NetworkSolverError, PipeSolverError, HydraulicsError):
                    continue
                seg = trial_diag.get_edge_summary(eid).segment_diagnostics
                if seg is None or seg.velocity_oil_diag.is_oil_return_nominal_ok:
                    selected_pipes = trial_pipes
                    sized_input = trial_input
                    solution = trial_sol
                    diagnostics = trial_diag
                    global_iterations += 1
                    improved = True
                    break
            if improved:
                continue
            if budget_ok:
                break

        crit_unlocked = [
            eid for eid in diagnostics.critical_path.edge_ids if eid in unlocked_active_ids
        ]
        crit_unlocked.sort(
            key=lambda eid: (-abs(solution.get_edge(eid).delta_p_friction_pa), eid)
        )
        for eid in crit_unlocked:
            nxt = _next_larger_candidate(selected_pipes[eid], sorted_candidates, design_p)
            if nxt is None:
                continue
            trial_pipes = {**selected_pipes, eid: nxt}
            try:
                trial_input = _rebuild_solver_input(solver_input, trial_pipes)
                trial_sol, trial_diag = _solve_and_diagnose(
                    trial_input, criteria_eff, target_dt
                )
            except (NetworkSolverError, PipeSolverError, HydraulicsError):
                continue
            seg = trial_diag.get_edge_summary(eid).segment_diagnostics
            if seg is None or seg.velocity_oil_diag.is_oil_return_nominal_ok:
                selected_pipes = trial_pipes
                sized_input = trial_input
                solution = trial_sol
                diagnostics = trial_diag
                global_iterations += 1
                improved = True
                break

        if not improved:
            break

    for eid in unlocked_active_ids:
        edge = sized_input.network.get_edge(eid)
        es_diag = diagnostics.get_edge_summary(eid)
        seg = es_diag.segment_diagnostics
        orientation = classify_pipe_orientation(edge.length_m, edge.elevation_change_m)
        if (
            request.allow_double_riser
            and orientation is PipeOrientation.RISER
            and seg is not None
            and seg.velocity_oil_diag.is_oil_return_nominal_ok
            and not seg.velocity_oil_diag.is_oil_return_part_load_ok
        ):
            solved_edge = solution.get_edge(eid)
            bal_edge = solution.balance.get_edge(eid)
            p_in = (
                solved_edge.single_phase_result.inlet.p_abs_pa
                if solved_edge.single_phase_result is not None
                else p_ref
            )
            inlet_boundary = _build_edge_boundary(
                p_abs_pa=p_in,
                inlet_enthalpy_j_kg=bal_edge.inlet_enthalpy_j_kg,
                secondary_fluid=net.secondary_fluid,
                t_guess_k=t_guess_k,
            )
            try:
                dr_res = select_pipe_from_series_si(
                    PipeSizingInputSI(
                        candidates=sorted_candidates,
                        zone=net.zone,
                        length_m=edge.length_m,
                        mass_flow_nominal_kg_s=bal_edge.nominal_mass_flow_kg_s,
                        boundary=inlet_boundary,
                        direction=CalculationDirection.FORWARD,
                        fluid_name=net.fluid_name,
                        secondary_fluid=net.secondary_fluid,
                        elevation_change_m=edge.elevation_change_m,
                        fittings=edge.fittings,
                        area_changes=bal_edge.effective_area_changes,
                        zeta_extra=edge.zeta_extra,
                        min_load_fraction=bal_edge.effective_min_load_fraction,
                        design_pressure_pa=design_p,
                        criteria=criteria_eff,
                        max_unit_friction_drop_pa_m=None,
                        allow_double_riser=True,
                    )
                )
            except PipeSizingError:
                dr_res = None
            if dr_res is not None and dr_res.double_riser is not None:
                edge_double_risers[eid] = dr_res.double_riser
                edge_status[eid] = EdgeSizingStatus.DOUBLE_RISER
        elif (
            edge_status.get(eid) is EdgeSizingStatus.DOUBLE_RISER
            and seg is not None
            and seg.velocity_oil_diag.is_oil_return_part_load_ok
        ):
            edge_double_risers.pop(eid, None)
            edge_status[eid] = EdgeSizingStatus.SINGLE_SELECTED

    budget_met = _is_budget_met(diagnostics, target_dt, target_dp)
    any_unlocked_violation = False
    for eid in unlocked_active_ids:
        es_diag = diagnostics.get_edge_summary(eid)
        if not es_diag.is_pressure_rating_ok:
            any_unlocked_violation = True
        seg = es_diag.segment_diagnostics
        if seg is not None and (
            not seg.velocity_oil_diag.is_max_velocity_ok
            or not seg.velocity_oil_diag.is_oil_return_nominal_ok
        ):
            any_unlocked_violation = True

    if budget_met and not unfeasible_set and not any_unlocked_violation:
        final_status = NetworkSizingStatus.OPTIMAL
    elif (
        not budget_met
        and not unfeasible_set
        and any(eid in locked_set for eid in diagnostics.critical_path.edge_ids)
    ):
        final_status = NetworkSizingStatus.PARTIAL_LOCKED_LIMIT
    else:
        final_status = NetworkSizingStatus.BUDGET_UNACHIEVABLE

    global_issues: list[ValidationIssue] = []
    for eid in (e.edge_id for e in net.edges):
        global_issues.extend(edge_issues[eid])
    if final_status is NetworkSizingStatus.PARTIAL_LOCKED_LIMIT:
        global_issues.append(
            ValidationIssue(
                field="network",
                code="network_sizing_locked_limit",
                message="Critical path budget could not be met due to locked edges.",
                severity=ValidationSeverity.WARNING,
            )
        )
    elif final_status is NetworkSizingStatus.BUDGET_UNACHIEVABLE:
        global_issues.append(
            ValidationIssue(
                field="network",
                code="network_sizing_budget_unachievable",
                message="Target pressure or saturation temperature drop budget was not achieved.",
                severity=ValidationSeverity.ERROR,
            )
        )

    edge_neighbors: dict[str, NeighborComparisonSI | None] = {}
    for e in net.edges:
        eid = e.edge_id
        bal_edge = balance.get_edge(eid)
        if not bal_edge.is_active:
            edge_neighbors[eid] = None
            continue
        es_diag = diagnostics.get_edge_summary(eid)
        edge_neighbors[eid] = _build_network_edge_neighbor_comparison(
            net=net,
            edge_id=eid,
            reference_pipe=selected_pipes[eid],
            reference_is_feasible=es_diag.is_edge_ok,
            sorted_candidates=sorted_candidates,
            solution=solution,
            inlet_enthalpy_j_kg=bal_edge.inlet_enthalpy_j_kg,
            nominal_mass_flow_kg_s=bal_edge.nominal_mass_flow_kg_s,
            min_load_fraction=bal_edge.effective_min_load_fraction,
            area_changes=bal_edge.effective_area_changes,
            criteria_eff=criteria_eff,
            design_p=design_p,
            p_ref=p_ref,
            j_dop=j_dop_edge.get(eid),
            t_guess_k=t_guess_k,
            allow_double_riser=request.allow_double_riser,
        )

    edge_summaries = tuple(
        EdgeSizingSummarySI(
            edge_id=e.edge_id,
            status=edge_status[e.edge_id],
            initial_pipe=e.pipe,
            selected_pipe=selected_pipes[e.edge_id],
            was_modified=selected_pipes[e.edge_id].pipe_id != e.pipe.pipe_id,
            allocated_unit_dp_pa_m=(
                j_dop_edge.get(e.edge_id) if e.edge_id in unlocked_active_ids else None
            ),
            final_delta_p_friction_pa=solution.get_edge(e.edge_id).delta_p_friction_pa,
            final_velocity_max_m_s=(
                solution.get_edge(e.edge_id).single_phase_result.v_max_m_s
                if solution.get_edge(e.edge_id).single_phase_result is not None
                else None
            ),
            double_riser=edge_double_risers.get(e.edge_id),
            issues=tuple(edge_issues[e.edge_id]),
            neighbor_comparison=edge_neighbors[e.edge_id],
        )
        for e in net.edges
    )
    double_risers = tuple(
        DoubleRiserEdgePlanSI(edge_id=e.edge_id, recommendation=edge_double_risers[e.edge_id])
        for e in net.edges
        if e.edge_id in edge_double_risers
    )
    unfeasible_ids = tuple(e.edge_id for e in net.edges if e.edge_id in unfeasible_set)

    return NetworkSizingResultSI(
        status=final_status,
        sized_solver_input=sized_input,
        solution=solution,
        diagnostics=diagnostics,
        criteria=criteria_eff,
        target_delta_t_sat_k=target_dt,
        target_delta_p_pa=target_dp,
        achieved_critical_delta_t_sat_k=diagnostics.critical_path.delta_t_sat_tot_k,
        achieved_critical_delta_p_pa=diagnostics.critical_path.delta_p_tot_pa,
        is_budget_met=budget_met,
        global_iterations=global_iterations,
        edge_summaries=edge_summaries,
        double_risers=double_risers,
        unfeasible_edge_ids=unfeasible_ids,
        issues=tuple(global_issues),
    )