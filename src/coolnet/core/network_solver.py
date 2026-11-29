"""Stateless pressure-propagation and thermo-hydraulic tree network solver (SI)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from coolnet.core.hydraulics import HydraulicsError, PressureChokingError
from coolnet.core.network_balance import (
    BalancedEdgeSI,
    LeafFlowBoundarySI,
    NetworkBalanceError,
    NetworkBalanceInputSI,
    NetworkBalanceResultSI,
    PartLoadMode,
    solve_network_balance_si,
)
from coolnet.core.network_topology import (
    NodeRole,
    TreeArchetype,
    ValidatedNetworkEdgeSI,
    ValidatedZoneNetworkSI,
)
from coolnet.core.pipe_solver import (
    AcousticChokingError,
    BoundaryStateInputSI,
    CalculationDirection,
    FlashGasError,
    PipeSegmentRunInputSI,
    PipeSegmentRunResultSI,
    PipeSolverError,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.secondary_fluids import SecondaryFluidError, secondary_fluid_state_si
from coolnet.core.thermo import (
    ExpectedPhase,
    FluidStateSI,
    PhaseRegion,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)
from coolnet.core.two_phase import (
    TwoPhaseChokingError,
    TwoPhaseError,
    TwoPhaseEvolutionMode,
    TwoPhasePipeInputSI,
    TwoPhasePipeResultSI,
    solve_two_phase_pipe_si,
)
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    ValidationIssue,
    ValidationSeverity,
)

DEFAULT_NETWORK_PRESSURE_TOL_PA: Final[float] = 1.0
DEFAULT_NETWORK_ENTHALPY_TOL_J_KG: Final[float] = 1.0
DEFAULT_NETWORK_MAX_ITER: Final[int] = 50
TWO_PHASE_BACKWARD_TOL_PA: Final[float] = 0.1
TWO_PHASE_BACKWARD_MAX_ITER: Final[int] = 40

_REF_TEMP_K: Final[float] = 293.15
_NEWTON_TEMP_MAX_ITER: Final[int] = 15
_NEWTON_ENTHALPY_TOL_J_KG: Final[float] = 1e-3
_SECONDARY_MAX_PRESSURE_PA: Final[float] = 5.0e7
_SECONDARY_MIN_PRESSURE_PA: Final[float] = 1_000.0

_SOLVER_PATH_ERRORS = (
    FlashGasError,
    AcousticChokingError,
    PressureChokingError,
    TwoPhaseChokingError,
    PipeSolverError,
    TwoPhaseError,
    HydraulicsError,
    ThermoError,
    SecondaryFluidError,
)


class NetworkSolverError(ValueError):
    """Base domain error for the zone network thermo-hydraulic solver."""


class NetworkConvergenceError(NetworkSolverError):
    """Raised when pressure or coupled enthalpy iteration exceeds max_iterations."""


class NetworkInfeasibleBoundaryError(NetworkSolverError):
    """Raised when R-2 or Z-2 pressure constraints are physically unreachable."""


class NetworkPressureMode(StrEnum):
    """Boundary-condition variants for tree pressure propagation."""

    DIVERGING_KNOWN_ROOT = "diverging_known_root"
    DIVERGING_MIN_LEAF_PRESSURES = "diverging_min_leaf_pressures"
    CONVERGING_KNOWN_ROOT = "converging_known_root"
    CONVERGING_MAX_LEAF_PRESSURES = "converging_max_leaf_pressures"


def _require_finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise NetworkSolverError(f"Parameter '{name}' must be a finite float.")
    val = float(value)
    if not math.isfinite(val):
        raise NetworkSolverError(f"Parameter '{name}' must be finite.")
    return val


@dataclass(frozen=True, slots=True)
class ThermalBoundarySpecSI:
    """Thermodynamic state specification at a boundary node (SI)."""

    t_k: float | None = None
    enthalpy_j_kg: float | None = None
    superheat_k: float | None = None
    subcooling_k: float | None = None
    quality: float | None = None

    def __post_init__(self) -> None:
        provided = [
            name
            for name in ("t_k", "enthalpy_j_kg", "superheat_k", "subcooling_k", "quality")
            if getattr(self, name) is not None
        ]
        if len(provided) != 1:
            raise NetworkSolverError(
                "ThermalBoundarySpecSI requires exactly one non-None parameter."
            )
        field_name = provided[0]
        val = _require_finite_float(getattr(self, field_name), field_name)
        if field_name == "t_k" and val <= 0.0:
            raise NetworkSolverError("t_k must be strictly positive.")
        if field_name in ("superheat_k", "subcooling_k") and val < 0.0:
            raise NetworkSolverError(f"{field_name} must be non-negative.")
        if field_name == "quality" and not (0.0 <= val <= 1.0):
            raise NetworkSolverError("quality must lie within [0.0, 1.0].")
        object.__setattr__(self, field_name, val)


@dataclass(frozen=True, slots=True)
class LeafThermalBoundarySI:
    """Thermodynamic boundary condition assigned to a leaf node."""

    node_id: str
    thermal: ThermalBoundarySpecSI

    def __post_init__(self) -> None:
        if not isinstance(self.node_id, str) or not self.node_id.strip():
            raise NetworkSolverError("LeafThermalBoundarySI.node_id must be non-empty.")
        if not isinstance(self.thermal, ThermalBoundarySpecSI):
            raise NetworkSolverError(
                "LeafThermalBoundarySI.thermal must be ThermalBoundarySpecSI."
            )


@dataclass(frozen=True, slots=True)
class LeafPressureLimitSI:
    """Required minimum (R-2) or allowable maximum (Z-2) pressure at a leaf node."""

    node_id: str
    pressure_pa: float

    def __post_init__(self) -> None:
        if not isinstance(self.node_id, str) or not self.node_id.strip():
            raise NetworkSolverError("LeafPressureLimitSI.node_id must be non-empty.")
        val = _require_finite_float(self.pressure_pa, "pressure_pa")
        if val <= 0.0:
            raise NetworkSolverError("LeafPressureLimitSI.pressure_pa must be > 0.")
        object.__setattr__(self, "pressure_pa", val)


@dataclass(frozen=True, slots=True)
class ZoneNetworkSolverInputSI:
    """Complete stateless request for solving a validated single-zone tree network."""

    network: ValidatedZoneNetworkSI
    pressure_mode: NetworkPressureMode
    leaf_flows: tuple[LeafFlowBoundarySI, ...]
    root_pressure_pa: float | None = None
    root_thermal: ThermalBoundarySpecSI | None = None
    leaf_thermal_specs: tuple[LeafThermalBoundarySI, ...] = ()
    leaf_pressure_limits: tuple[LeafPressureLimitSI, ...] = ()
    root_check_mass_flow_kg_s: float | None = None
    part_load_mode: PartLoadMode = PartLoadMode.PROPORTIONAL
    zone_min_load_fraction: float = 1.0
    auto_node_area_changes: bool = True
    pressure_tol_pa: float = DEFAULT_NETWORK_PRESSURE_TOL_PA
    enthalpy_tol_j_kg: float = DEFAULT_NETWORK_ENTHALPY_TOL_J_KG
    max_iterations: int = DEFAULT_NETWORK_MAX_ITER

    def __post_init__(self) -> None:
        if not isinstance(self.network, ValidatedZoneNetworkSI):
            raise NetworkSolverError("network must be ValidatedZoneNetworkSI.")
        if not isinstance(self.pressure_mode, NetworkPressureMode):
            raise NetworkSolverError("pressure_mode must be NetworkPressureMode.")
        p_tol = _require_finite_float(self.pressure_tol_pa, "pressure_tol_pa")
        h_tol = _require_finite_float(self.enthalpy_tol_j_kg, "enthalpy_tol_j_kg")
        if p_tol <= 0.0 or h_tol <= 0.0:
            raise NetworkSolverError("Tolerances must be strictly positive.")
        if isinstance(self.max_iterations, bool) or not isinstance(self.max_iterations, int):
            raise NetworkSolverError("max_iterations must be an integer.")
        if self.max_iterations < 1:
            raise NetworkSolverError("max_iterations must be >= 1.")
        if not isinstance(self.auto_node_area_changes, bool):
            raise NetworkSolverError("auto_node_area_changes must be bool.")
        _require_finite_float(self.zone_min_load_fraction, "zone_min_load_fraction")
        if self.root_pressure_pa is not None:
            rp = _require_finite_float(self.root_pressure_pa, "root_pressure_pa")
            if rp <= 0.0:
                raise NetworkSolverError("root_pressure_pa must be > 0.")
            object.__setattr__(self, "root_pressure_pa", rp)
        if self.root_check_mass_flow_kg_s is not None:
            rc = _require_finite_float(
                self.root_check_mass_flow_kg_s, "root_check_mass_flow_kg_s"
            )
            object.__setattr__(self, "root_check_mass_flow_kg_s", rc)
        object.__setattr__(self, "pressure_tol_pa", p_tol)
        object.__setattr__(self, "enthalpy_tol_j_kg", h_tol)


@dataclass(frozen=True, slots=True)
class SolvedNetworkNodeSI:
    """Thermodynamic and hydraulic state at a solved network node (SI)."""

    node_id: str
    role: NodeRole
    elevation_m: float
    p_abs_pa: float
    t_k: float
    rho_kg_m3: float
    h_j_kg: float
    phase: PhaseRegion | None
    nominal_mass_flow_kg_s: float
    is_active: bool
    pressure_reserve_pa: float | None = None


@dataclass(frozen=True, slots=True)
class SolvedNetworkEdgeSI:
    """Hydraulic pressure-drop breakdown and segment result for a network edge (SI)."""

    edge_id: str
    source_node_id: str
    target_node_id: str
    nominal_mass_flow_kg_s: float
    min_mass_flow_kg_s: float
    effective_min_load_fraction: float
    is_active: bool
    delta_p_lin_pa: float
    delta_p_loc_pa: float
    delta_p_friction_pa: float
    delta_p_stat_pa: float
    delta_p_acc_pa: float
    delta_p_tot_pa: float
    single_phase_result: PipeSegmentRunResultSI | None = None
    two_phase_result: TwoPhasePipeResultSI | None = None
    warnings: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class ZoneNetworkSolverResultSI:
    """Complete result of solving a single-zone tree network (SI)."""

    zone: PipelineZone
    archetype: TreeArchetype
    pressure_mode: NetworkPressureMode
    root_node_id: str
    root_pressure_pa: float
    iterations: int
    max_pressure_residual_pa: float
    balance: NetworkBalanceResultSI
    nodes: tuple[SolvedNetworkNodeSI, ...]
    edges: tuple[SolvedNetworkEdgeSI, ...]
    warnings: tuple[ValidationIssue, ...] = ()

    def get_node(self, node_id: str) -> SolvedNetworkNodeSI:
        """Return solved node by ID or raise KeyError."""
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise KeyError(f"Unknown node_id: {node_id!r}")

    def get_edge(self, edge_id: str) -> SolvedNetworkEdgeSI:
        """Return solved edge by ID or raise KeyError."""
        for edge in self.edges:
            if edge.edge_id == edge_id:
                return edge
        raise KeyError(f"Unknown edge_id: {edge_id!r}")


@dataclass(frozen=True, slots=True)
class _NodeThermoPoint:
    t_k: float
    rho_kg_m3: float
    h_j_kg: float
    phase: PhaseRegion | None


def _expected_phase_for_zone(zone: PipelineZone) -> ExpectedPhase | None:
    if zone in (PipelineZone.LIQUID, PipelineZone.CONDENSATE_DRAIN):
        return ExpectedPhase.LIQUID
    if zone in (PipelineZone.SUCTION, PipelineZone.DISCHARGE):
        return ExpectedPhase.VAPOR
    return None


def _secondary_temp_from_ph(
    net: ValidatedZoneNetworkSI,
    p_abs_pa: float,
    h_target_j_kg: float,
    t_seed_k: float = _REF_TEMP_K,
) -> _NodeThermoPoint:
    sf = net.secondary_fluid
    if sf is None:
        raise NetworkSolverError("secondary_fluid specification is missing on network.")
    t_curr = t_seed_k
    prev_t: float | None = None
    prev_diff: float | None = None
    t_lo: float | None = None
    t_hi: float | None = None
    st = secondary_fluid_state_si(sf.carrier, p_abs_pa, t_curr, sf.mass_fraction)

    for _ in range(_NEWTON_TEMP_MAX_ITER):
        diff = h_target_j_kg - st.h_j_kg
        if abs(diff) <= _NEWTON_ENTHALPY_TOL_J_KG:
            return _NodeThermoPoint(st.t_k, st.rho_kg_m3, st.h_j_kg, None)
        if diff > 0.0:
            t_lo = t_curr if t_lo is None else max(t_lo, t_curr)
        else:
            t_hi = t_curr if t_hi is None else min(t_hi, t_curr)

        if (
            prev_t is not None
            and prev_diff is not None
            and abs(diff) >= 0.5 * abs(prev_diff)
            and prev_diff != diff
        ):
            step = -diff * (t_curr - prev_t) / (diff - prev_diff)
        else:
            step = diff / st.cp_j_kg_k

        step = max(-30.0, min(30.0, step))
        t_next = t_curr + step
        if t_lo is not None and t_hi is not None and not (t_lo < t_next < t_hi):
            t_next = 0.5 * (t_lo + t_hi)

        # Backtrack step if trial temperature crosses freezing/boiling boundary
        next_st = None
        for _ in range(5):
            try:
                next_st = secondary_fluid_state_si(
                    sf.carrier, p_abs_pa, t_next, sf.mass_fraction
                )
                break
            except SecondaryFluidError:
                t_next = 0.5 * (t_curr + t_next)
        if next_st is None:
            raise SecondaryFluidError(
                f"Cannot bracket secondary-fluid temperature for h={h_target_j_kg:.3f} J/kg."
            )
        prev_t, prev_diff = t_curr, diff
        t_curr, st = t_next, next_st

    if abs(h_target_j_kg - st.h_j_kg) <= 1.0:
        return _NodeThermoPoint(st.t_k, st.rho_kg_m3, st.h_j_kg, None)
    raise SecondaryFluidError(
        f"Newton enthalpy inversion failed: target={h_target_j_kg:.3f}, "
        f"actual={st.h_j_kg:.3f}, T={st.t_k:.4f}, cp={st.cp_j_kg_k:.3f}."
    )


def _eval_boundary_thermo(
    net: ValidatedZoneNetworkSI,
    p_abs_pa: float,
    spec: ThermalBoundarySpecSI,
) -> _NodeThermoPoint:
    if net.zone == PipelineZone.SECONDARY_FLUID:
        sf = net.secondary_fluid
        if sf is None:
            raise NetworkSolverError("secondary_fluid is required for SECONDARY_FLUID.")
        if spec.t_k is not None:
            st = secondary_fluid_state_si(sf.carrier, p_abs_pa, spec.t_k, sf.mass_fraction)
            return _NodeThermoPoint(st.t_k, st.rho_kg_m3, st.h_j_kg, None)
        assert spec.enthalpy_j_kg is not None
        return _secondary_temp_from_ph(net, p_abs_pa, spec.enthalpy_j_kg)

    fluid = net.fluid_name
    if fluid is None:
        raise NetworkSolverError("fluid_name is required for refrigerant zones.")
    fs: FluidStateSI
    if spec.quality is not None:
        sat = saturation_from_pressure_si(fluid, p_abs_pa)
        h_val = sat.h_liq_j_kg + spec.quality * (sat.h_vap_j_kg - sat.h_liq_j_kg)
        fs = state_from_ph_si(fluid, p_abs_pa, h_val)
    elif spec.enthalpy_j_kg is not None:
        fs = state_from_ph_si(fluid, p_abs_pa, spec.enthalpy_j_kg)
    elif spec.superheat_k is not None:
        fs = state_from_p_superheat_si(fluid, p_abs_pa, spec.superheat_k)
    elif spec.subcooling_k is not None:
        fs = state_from_p_subcooling_si(fluid, p_abs_pa, spec.subcooling_k)
    else:
        assert spec.t_k is not None
        try:
            fs = state_from_pt_si(fluid, p_abs_pa, spec.t_k, expected_phase=None)
        except ThermoError:
            exp = _expected_phase_for_zone(net.zone)
            if exp is None:
                raise
            fs = state_from_pt_si(fluid, p_abs_pa, spec.t_k, expected_phase=exp)
    return _NodeThermoPoint(fs.t_k, fs.rho_kg_m3, fs.h_j_kg, fs.phase)


# [FIX] W _eval_node_ph entalpia wezla pochodzi ze scislego bilansu masy i energii
# sieci, dlatego zapisujemy bezposrednio zadane h_j_kg bez bledow kwantyzacji.
def _eval_node_ph(
    net: ValidatedZoneNetworkSI,
    p_abs_pa: float,
    h_j_kg: float,
    t_seed_k: float = _REF_TEMP_K,
) -> _NodeThermoPoint:
    if net.zone == PipelineZone.SECONDARY_FLUID:
        pt = _secondary_temp_from_ph(net, p_abs_pa, h_j_kg, t_seed_k=t_seed_k)
        return _NodeThermoPoint(pt.t_k, pt.rho_kg_m3, h_j_kg, None)
    assert net.fluid_name is not None
    fs = state_from_ph_si(net.fluid_name, p_abs_pa, h_j_kg)
    return _NodeThermoPoint(fs.t_k, fs.rho_kg_m3, h_j_kg, fs.phase)


def _solve_two_phase_backward_edge(
    net: ValidatedZoneNetworkSI,
    edge: ValidatedNetworkEdgeSI,
    edge_bal: BalancedEdgeSI,
    p_out_target_pa: float,
    mass_flow_kg_s: float,
) -> TwoPhasePipeResultSI:
    assert net.fluid_name is not None
    meta = resolve_fluid(net.fluid_name)
    p_ceil = meta.p_crit_pa * 0.9995
    h_in = edge_bal.inlet_enthalpy_j_kg

    def _run_forward(p_in: float) -> TwoPhasePipeResultSI | None:
        if p_in <= 0.0 or p_in >= p_ceil:
            return None
        try:
            return solve_two_phase_pipe_si(
                TwoPhasePipeInputSI(
                    fluid_name=net.fluid_name or "",
                    pipe=edge.pipe,
                    length_m=edge.length_m,
                    mass_flow_kg_s=mass_flow_kg_s,
                    p_in_pa=p_in,
                    enthalpy_in_j_kg=h_in,
                    evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
                    elevation_change_m=edge.elevation_change_m,
                    fittings=edge.fittings,
                    area_changes=edge_bal.effective_area_changes,
                    zeta_extra=edge.zeta_extra,
                )
            )
        except _SOLVER_PATH_ERRORS:
            return None

    res0 = _run_forward(p_out_target_pa)
    p_lo = 1.0
    f_lo: float | None = None
    p_hi: float | None = None
    f_hi: float | None = None

    if res0 is not None:
        err0 = res0.outlet.p_abs_pa - p_out_target_pa
        if abs(err0) <= TWO_PHASE_BACKWARD_TOL_PA:
            return res0
        if err0 < 0.0:
            p_lo, f_lo = p_out_target_pa, err0
            p_seed = min(p_out_target_pa - err0, p_ceil * 0.999)
            res1 = _run_forward(p_seed)
            if res1 is not None:
                err1 = res1.outlet.p_abs_pa - p_out_target_pa
                if abs(err1) <= TWO_PHASE_BACKWARD_TOL_PA:
                    return res1
                if err1 > 0.0:
                    p_hi, f_hi = p_seed, err1
                else:
                    p_lo, f_lo = p_seed, err1
        else:
            p_hi, f_hi = p_out_target_pa, err0
            p_seed = max(100.0, p_out_target_pa - err0)
            res1 = _run_forward(p_seed)
            if res1 is not None:
                err1 = res1.outlet.p_abs_pa - p_out_target_pa
                if abs(err1) <= TWO_PHASE_BACKWARD_TOL_PA:
                    return res1
                if err1 < 0.0:
                    p_lo, f_lo = p_seed, err1
                else:
                    p_hi, f_hi = p_seed, err1
            else:
                p_lo = p_seed
    else:
        p_lo = p_out_target_pa

    if p_hi is None:
        probe = max(p_lo * 1.05, p_out_target_pa + 5_000.0)
        while probe < p_ceil:
            res_p = _run_forward(probe)
            if res_p is not None:
                err_p = res_p.outlet.p_abs_pa - p_out_target_pa
                if abs(err_p) <= TWO_PHASE_BACKWARD_TOL_PA:
                    return res_p
                if err_p > 0.0:
                    p_hi, f_hi = probe, err_p
                    break
                p_lo, f_lo = probe, err_p
            probe = probe * 1.25 if probe * 1.25 < p_ceil else 0.5 * (probe + p_ceil)
            if p_ceil - probe < 1.0:
                break

    if p_hi is None:
        raise TwoPhaseChokingError(f"Cannot invert two-phase pressure on edge '{edge.edge_id}'.")

    for _ in range(TWO_PHASE_BACKWARD_MAX_ITER):
        if f_lo is not None and f_hi is not None and f_hi != f_lo:
            p_sec = p_lo - f_lo * (p_hi - p_lo) / (f_hi - f_lo)
            margin = 0.05 * (p_hi - p_lo)
            p_try = p_sec if (p_lo + margin) < p_sec < (p_hi - margin) else 0.5 * (p_lo + p_hi)
        else:
            p_try = 0.5 * (p_lo + p_hi)
        res_try = _run_forward(p_try)
        if res_try is None:
            p_lo, f_lo = p_try, None
            continue
        err_try = res_try.outlet.p_abs_pa - p_out_target_pa
        if abs(err_try) <= TWO_PHASE_BACKWARD_TOL_PA:
            return res_try
        if err_try < 0.0:
            p_lo, f_lo = p_try, err_try
        else:
            p_hi, f_hi = p_try, err_try
        if (p_hi - p_lo) <= 0.05 * TWO_PHASE_BACKWARD_TOL_PA and f_lo is None:
            break

    raise TwoPhaseError(f"Two-phase backward solver failed on edge '{edge.edge_id}'.")


def _solve_single_edge(
    net: ValidatedZoneNetworkSI,
    edge: ValidatedNetworkEdgeSI,
    edge_bal: BalancedEdgeSI,
    p_known_pa: float,
    direction: CalculationDirection,
    t_seed_k: float = _REF_TEMP_K,
) -> tuple[SolvedNetworkEdgeSI, float]:
    is_zero_flow = (
        not edge_bal.is_active
        or edge_bal.nominal_mass_flow_kg_s <= MASS_FLOW_ZERO_THRESHOLD_KG_S
    )
    flow = 0.0 if is_zero_flow else edge_bal.nominal_mass_flow_kg_s
    if net.zone == PipelineZone.TWO_PHASE:
        assert net.fluid_name is not None
        if direction == CalculationDirection.FORWARD:
            tp_res = solve_two_phase_pipe_si(
                TwoPhasePipeInputSI(
                    fluid_name=net.fluid_name,
                    pipe=edge.pipe,
                    length_m=edge.length_m,
                    mass_flow_kg_s=flow,
                    p_in_pa=p_known_pa,
                    enthalpy_in_j_kg=edge_bal.inlet_enthalpy_j_kg,
                    evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
                    elevation_change_m=edge.elevation_change_m,
                    fittings=edge.fittings,
                    area_changes=edge_bal.effective_area_changes,
                    zeta_extra=edge.zeta_extra,
                )
            )
            p_other = tp_res.outlet.p_abs_pa
        else:
            tp_res = _solve_two_phase_backward_edge(net, edge, edge_bal, p_known_pa, flow)
            p_other = tp_res.inlet.p_abs_pa
        return (
            SolvedNetworkEdgeSI(
                edge_id=edge.edge_id,
                source_node_id=edge.source_node_id,
                target_node_id=edge.target_node_id,
                nominal_mass_flow_kg_s=edge_bal.nominal_mass_flow_kg_s,
                min_mass_flow_kg_s=edge_bal.min_mass_flow_kg_s,
                effective_min_load_fraction=edge_bal.effective_min_load_fraction,
                is_active=edge_bal.is_active,
                delta_p_lin_pa=tp_res.delta_p_lin_pa,
                delta_p_loc_pa=tp_res.delta_p_loc_pa,
                delta_p_friction_pa=tp_res.delta_p_friction_pa,
                delta_p_stat_pa=tp_res.delta_p_stat_pa,
                delta_p_acc_pa=tp_res.delta_p_acc_pa,
                delta_p_tot_pa=tp_res.delta_p_tot_pa,
                single_phase_result=None,
                two_phase_result=tp_res,
                warnings=tp_res.warnings,
            ),
            p_other,
        )

    h_bound = (
        edge_bal.inlet_enthalpy_j_kg
        if direction == CalculationDirection.FORWARD
        else edge_bal.outlet_enthalpy_j_kg
    )
    if net.zone == PipelineZone.SECONDARY_FLUID:
        pt = _secondary_temp_from_ph(net, p_known_pa, h_bound, t_seed_k=t_seed_k)
        boundary = BoundaryStateInputSI(p_abs_pa=p_known_pa, t_k=pt.t_k)
    else:
        boundary = BoundaryStateInputSI(p_abs_pa=p_known_pa, enthalpy_j_kg=h_bound)

    sp_res = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=edge.pipe,
            length_m=edge.length_m,
            mass_flow_kg_s=flow,
            boundary=boundary,
            direction=direction,
            fluid_name=net.fluid_name,
            secondary_fluid=net.secondary_fluid,
            elevation_change_m=edge.elevation_change_m,
            fittings=edge.fittings,
            area_changes=edge_bal.effective_area_changes,
            zeta_extra=edge.zeta_extra,
        )
    )
    p_other = (
        sp_res.outlet.p_abs_pa
        if direction == CalculationDirection.FORWARD
        else sp_res.inlet.p_abs_pa
    )
    return (
        SolvedNetworkEdgeSI(
            edge_id=edge.edge_id,
            source_node_id=edge.source_node_id,
            target_node_id=edge.target_node_id,
            nominal_mass_flow_kg_s=edge_bal.nominal_mass_flow_kg_s,
            min_mass_flow_kg_s=edge_bal.min_mass_flow_kg_s,
            effective_min_load_fraction=edge_bal.effective_min_load_fraction,
            is_active=edge_bal.is_active,
            delta_p_lin_pa=sp_res.delta_p_lin_pa,
            delta_p_loc_pa=sp_res.delta_p_loc_pa,
            delta_p_friction_pa=sp_res.delta_p_friction_pa,
            delta_p_stat_pa=sp_res.delta_p_stat_pa,
            delta_p_acc_pa=sp_res.delta_p_acc_pa,
            delta_p_tot_pa=sp_res.delta_p_tot_pa,
            single_phase_result=sp_res,
            two_phase_result=None,
            warnings=sp_res.warnings,
        ),
        p_other,
    )


def _validate_request_contracts(
    request: ZoneNetworkSolverInputSI,
) -> tuple[dict[str, ThermalBoundarySpecSI], dict[str, float]]:
    net = request.network
    mode = request.pressure_mode
    is_div_mode = mode in (
        NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
    )
    if is_div_mode and net.archetype != TreeArchetype.DIVERGING:
        raise NetworkSolverError(f"Mode '{mode}' requires a DIVERGING network.")
    if not is_div_mode and net.archetype != TreeArchetype.CONVERGING:
        raise NetworkSolverError(f"Mode '{mode}' requires a CONVERGING network.")

    if net.zone == PipelineZone.SECONDARY_FLUID and net.secondary_fluid is None:
        raise NetworkSolverError("SECONDARY_FLUID zone requires network.secondary_fluid.")
    if net.zone != PipelineZone.SECONDARY_FLUID and net.fluid_name is None:
        raise NetworkSolverError("Refrigerant zone requires network.fluid_name.")

    def _validate_spec_zone(spec: ThermalBoundarySpecSI) -> None:
        if spec.quality is not None and net.zone != PipelineZone.TWO_PHASE:
            raise NetworkSolverError("quality boundary is only valid for TWO_PHASE zone.")
        if net.zone == PipelineZone.SECONDARY_FLUID and (
            spec.superheat_k is not None or spec.subcooling_k is not None
        ):
            raise NetworkSolverError(
                "SECONDARY_FLUID only supports t_k or enthalpy_j_kg thermal specs."
            )

    leaf_set = set(net.leaf_node_ids)
    thermal_map: dict[str, ThermalBoundarySpecSI] = {}
    limit_map: dict[str, float] = {}

    if mode in (
        NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        NetworkPressureMode.CONVERGING_KNOWN_ROOT,
    ):
        if request.root_pressure_pa is None:
            raise NetworkSolverError(f"root_pressure_pa is required for mode '{mode}'.")

    if is_div_mode:
        if request.root_thermal is None:
            raise NetworkSolverError(f"root_thermal is required for mode '{mode}'.")
        _validate_spec_zone(request.root_thermal)
    else:
        for item in request.leaf_thermal_specs:
            if item.node_id in thermal_map:
                raise NetworkSolverError(f"Duplicate leaf_thermal_specs for '{item.node_id}'.")
            thermal_map[item.node_id] = item.thermal
            _validate_spec_zone(item.thermal)
        if set(thermal_map) != leaf_set:
            raise NetworkSolverError("leaf_thermal_specs must cover all network leaves.")

    if mode in (
        NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
        NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
    ):
        for lim in request.leaf_pressure_limits:
            if lim.node_id in limit_map:
                raise NetworkSolverError(f"Duplicate leaf_pressure_limits for '{lim.node_id}'.")
            limit_map[lim.node_id] = lim.pressure_pa
        if set(limit_map) != leaf_set:
            raise NetworkSolverError("leaf_pressure_limits must cover all network leaves.")

    return thermal_map, limit_map


def _pressure_bounds(
    net: ValidatedZoneNetworkSI,
    saturation_required: bool,
) -> tuple[float, float]:
    if net.zone == PipelineZone.SECONDARY_FLUID:
        return _SECONDARY_MIN_PRESSURE_PA, _SECONDARY_MAX_PRESSURE_PA
    assert net.fluid_name is not None
    meta = resolve_fluid(net.fluid_name)
    p_ceil = (
        meta.p_crit_pa * 0.9995
        if (saturation_required or net.zone == PipelineZone.TWO_PHASE)
        else meta.p_max_pa * 0.9995
    )
    return 500.0, p_ceil


def _assemble_result(
    request: ZoneNetworkSolverInputSI,
    balance: NetworkBalanceResultSI,
    node_pressures: dict[str, float],
    edges_by_id: dict[str, SolvedNetworkEdgeSI],
    boundary_points: dict[str, _NodeThermoPoint],
    reserves: dict[str, float],
    iterations: int,
) -> ZoneNetworkSolverResultSI:
    net = request.network
    solved_nodes: list[SolvedNetworkNodeSI] = []
    condensation_issues: list[ValidationIssue] = []
    last_t = _REF_TEMP_K

    for nid in net.topological_node_order:
        v_node = net.get_node(nid)
        b_node = balance.get_node(nid)
        p_val = node_pressures[nid]
        pt = boundary_points.get(nid)
        if pt is None or abs(pt.h_j_kg - b_node.enthalpy_j_kg) > 1e-6:
            pt = _eval_node_ph(net, p_val, b_node.enthalpy_j_kg, t_seed_k=last_t)
        last_t = pt.t_k

        if (
            net.zone in (PipelineZone.SUCTION, PipelineZone.DISCHARGE)
            and v_node.in_degree >= 2
            and pt.phase
            in (
                PhaseRegion.TWO_PHASE,
                PhaseRegion.SATURATED_LIQUID,
                PhaseRegion.SUBCOOLED_LIQUID,
            )
        ):
            condensation_issues.append(
                ValidationIssue(
                    field=nid,
                    code="junction_condensation_risk",
                    message=(
                        f"Condensation risk at merging node '{nid}': "
                        f"resulting phase is '{pt.phase}'."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )

        solved_nodes.append(
            SolvedNetworkNodeSI(
                node_id=nid,
                role=v_node.role,
                elevation_m=v_node.elevation_m,
                p_abs_pa=p_val,
                t_k=pt.t_k,
                rho_kg_m3=pt.rho_kg_m3,
                h_j_kg=pt.h_j_kg,
                phase=pt.phase,
                nominal_mass_flow_kg_s=b_node.nominal_mass_flow_kg_s,
                is_active=b_node.is_active,
                pressure_reserve_pa=reserves.get(nid),
            )
        )

    ordered_edges = tuple(edges_by_id[eid] for eid in net.topological_edge_order)
    max_res = max(
        (
            abs(
                node_pressures[e.source_node_id]
                - node_pressures[e.target_node_id]
                - e.delta_p_tot_pa
            )
            for e in ordered_edges
        ),
        default=0.0,
    )

    merged_warnings: list[ValidationIssue] = []
    seen: set[ValidationIssue] = set()
    for issue in (
        *balance.warnings,
        *(w for e in ordered_edges for w in e.warnings),
        *condensation_issues,
    ):
        if issue not in seen:
            seen.add(issue)
            merged_warnings.append(issue)

    return ZoneNetworkSolverResultSI(
        zone=net.zone,
        archetype=net.archetype,
        pressure_mode=request.pressure_mode,
        root_node_id=net.root_node_id,
        root_pressure_pa=node_pressures[net.root_node_id],
        iterations=iterations,
        max_pressure_residual_pa=max_res,
        balance=balance,
        nodes=tuple(solved_nodes),
        edges=ordered_edges,
        warnings=tuple(merged_warnings),
    )


def _run_diverging_pass(
    request: ZoneNetworkSolverInputSI,
    p_root: float,
) -> tuple[
    NetworkBalanceResultSI,
    dict[str, float],
    dict[str, SolvedNetworkEdgeSI],
    _NodeThermoPoint,
]:
    net = request.network
    assert request.root_thermal is not None
    root_pt = _eval_boundary_thermo(net, p_root, request.root_thermal)
    try:
        balance = solve_network_balance_si(
            NetworkBalanceInputSI(
                network=net,
                leaf_boundaries=request.leaf_flows,
                root_enthalpy_j_kg=root_pt.h_j_kg,
                root_check_mass_flow_kg_s=request.root_check_mass_flow_kg_s,
                part_load_mode=request.part_load_mode,
                zone_min_load_fraction=request.zone_min_load_fraction,
                auto_node_area_changes=request.auto_node_area_changes,
            )
        )
    except NetworkBalanceError as exc:
        raise NetworkSolverError(str(exc)) from exc

    pressures: dict[str, float] = {net.root_node_id: p_root}
    edges_by_id: dict[str, SolvedNetworkEdgeSI] = {}
    for eid in net.topological_edge_order:
        edge = net.get_edge(eid)
        edge_bal = balance.get_edge(eid)
        p_u = pressures[edge.source_node_id]
        s_edge, p_v = _solve_single_edge(
            net, edge, edge_bal, p_u, CalculationDirection.FORWARD, t_seed_k=root_pt.t_k
        )
        edges_by_id[eid] = s_edge
        pressures[edge.target_node_id] = p_v
    return balance, pressures, edges_by_id, root_pt


def _run_converging_known_root(
    request: ZoneNetworkSolverInputSI,
    p_root: float,
    thermal_map: dict[str, ThermalBoundarySpecSI],
) -> tuple[
    NetworkBalanceResultSI,
    dict[str, float],
    dict[str, SolvedNetworkEdgeSI],
    dict[str, _NodeThermoPoint],
    int,
]:
    net = request.network
    all_fixed_h = all(spec.enthalpy_j_kg is not None for spec in thermal_map.values())

    if all_fixed_h:
        leaf_bounds = tuple(
            LeafFlowBoundarySI(
                node_id=lf.node_id,
                nominal_mass_flow_kg_s=lf.nominal_mass_flow_kg_s,
                min_load_fraction=lf.min_load_fraction,
                inlet_enthalpy_j_kg=thermal_map[lf.node_id].enthalpy_j_kg,
            )
            for lf in request.leaf_flows
        )
        try:
            balance = solve_network_balance_si(
                NetworkBalanceInputSI(
                    network=net,
                    leaf_boundaries=leaf_bounds,
                    root_check_mass_flow_kg_s=request.root_check_mass_flow_kg_s,
                    part_load_mode=request.part_load_mode,
                    zone_min_load_fraction=request.zone_min_load_fraction,
                    auto_node_area_changes=request.auto_node_area_changes,
                )
            )
        except NetworkBalanceError as exc:
            raise NetworkSolverError(str(exc)) from exc

        pressures: dict[str, float] = {net.root_node_id: p_root}
        edges_by_id: dict[str, SolvedNetworkEdgeSI] = {}
        for eid in reversed(net.topological_edge_order):
            edge = net.get_edge(eid)
            edge_bal = balance.get_edge(eid)
            s_edge, p_u = _solve_single_edge(
                net, edge, edge_bal, pressures[edge.target_node_id], CalculationDirection.BACKWARD
            )
            edges_by_id[eid] = s_edge
            pressures[edge.source_node_id] = p_u

        b_pts = {
            lid: _eval_boundary_thermo(net, pressures[lid], thermal_map[lid])
            for lid in net.leaf_node_ids
        }
        return balance, pressures, edges_by_id, b_pts, 1

    prev_pressures = {nid: p_root for nid in net.topological_node_order}
    prev_enthalpies: dict[str, float] | None = None

    for it in range(1, request.max_iterations + 1):
        b_pts = {
            lid: _eval_boundary_thermo(net, prev_pressures[lid], thermal_map[lid])
            for lid in net.leaf_node_ids
        }
        leaf_bounds = tuple(
            LeafFlowBoundarySI(
                node_id=lf.node_id,
                nominal_mass_flow_kg_s=lf.nominal_mass_flow_kg_s,
                min_load_fraction=lf.min_load_fraction,
                inlet_enthalpy_j_kg=b_pts[lf.node_id].h_j_kg,
            )
            for lf in request.leaf_flows
        )
        try:
            balance = solve_network_balance_si(
                NetworkBalanceInputSI(
                    network=net,
                    leaf_boundaries=leaf_bounds,
                    root_check_mass_flow_kg_s=request.root_check_mass_flow_kg_s,
                    part_load_mode=request.part_load_mode,
                    zone_min_load_fraction=request.zone_min_load_fraction,
                    auto_node_area_changes=request.auto_node_area_changes,
                )
            )
        except NetworkBalanceError as exc:
            raise NetworkSolverError(str(exc)) from exc

        curr_enthalpies = {n.node_id: n.enthalpy_j_kg for n in balance.nodes}
        curr_pressures: dict[str, float] = {net.root_node_id: p_root}
        edges_by_id = {}
        t_seed = next(iter(b_pts.values())).t_k
        for eid in reversed(net.topological_edge_order):
            edge = net.get_edge(eid)
            edge_bal = balance.get_edge(eid)
            s_edge, p_u = _solve_single_edge(
                net,
                edge,
                edge_bal,
                curr_pressures[edge.target_node_id],
                CalculationDirection.BACKWARD,
                t_seed_k=t_seed,
            )
            edges_by_id[eid] = s_edge
            curr_pressures[edge.source_node_id] = p_u

        # [PERF] Gdy w iteracji >= 2 cisnienia wezlow sa juz zbiezne (max_dp <= pressure_tol_pa),
        # sprawdzamy bezposrednio dryft entalpii na lisciach dla curr_pressures. Poniewaz
        # entalpie wezlow wewnetrznych sa kombinacja wypukla entalpii lisci, spelnienie
        # max_leaf_dh <= enthalpy_tol_j_kg pozwala zamknac obliczenia bez kolejnej rundy krawedzi.
        max_dp = max(
            abs(curr_pressures[nid] - prev_pressures[nid]) for nid in net.topological_node_order
        )
        if prev_enthalpies is not None and max_dp <= request.pressure_tol_pa:
            final_pts = {
                lid: _eval_boundary_thermo(net, curr_pressures[lid], thermal_map[lid])
                for lid in net.leaf_node_ids
            }
            max_leaf_dh = max(
                (abs(final_pts[lid].h_j_kg - b_pts[lid].h_j_kg) for lid in net.leaf_node_ids),
                default=0.0,
            )
            max_dh = max(
                abs(curr_enthalpies[nid] - prev_enthalpies[nid])
                for nid in net.topological_node_order
            )
            if max_dh <= request.enthalpy_tol_j_kg or max_leaf_dh <= request.enthalpy_tol_j_kg:
                if max_leaf_dh > 0.0:
                    final_bounds = tuple(
                        LeafFlowBoundarySI(
                            node_id=lf.node_id,
                            nominal_mass_flow_kg_s=lf.nominal_mass_flow_kg_s,
                            min_load_fraction=lf.min_load_fraction,
                            inlet_enthalpy_j_kg=final_pts[lf.node_id].h_j_kg,
                        )
                        for lf in request.leaf_flows
                    )
                    balance = solve_network_balance_si(
                        NetworkBalanceInputSI(
                            network=net,
                            leaf_boundaries=final_bounds,
                            root_check_mass_flow_kg_s=request.root_check_mass_flow_kg_s,
                            part_load_mode=request.part_load_mode,
                            zone_min_load_fraction=request.zone_min_load_fraction,
                            auto_node_area_changes=request.auto_node_area_changes,
                        )
                    )
                return balance, curr_pressures, edges_by_id, final_pts, it
        elif prev_enthalpies is None and max_dp == 0.0:
            return balance, curr_pressures, edges_by_id, b_pts, it

        prev_pressures = curr_pressures
        prev_enthalpies = curr_enthalpies

    raise NetworkConvergenceError(
        f"Converging pressure-enthalpy loop did not converge in {request.max_iterations} steps."
    )


def _preflight_balance_check(
    request: ZoneNetworkSolverInputSI,
) -> NetworkBalanceResultSI:
    net = request.network
    dummy_leaves = tuple(
        LeafFlowBoundarySI(
            node_id=lf.node_id,
            nominal_mass_flow_kg_s=lf.nominal_mass_flow_kg_s,
            min_load_fraction=lf.min_load_fraction,
            inlet_enthalpy_j_kg=(0.0 if net.archetype == TreeArchetype.CONVERGING else None),
        )
        for lf in request.leaf_flows
    )
    try:
        return solve_network_balance_si(
            NetworkBalanceInputSI(
                network=net,
                leaf_boundaries=dummy_leaves,
                root_enthalpy_j_kg=(0.0 if net.archetype == TreeArchetype.DIVERGING else None),
                root_check_mass_flow_kg_s=request.root_check_mass_flow_kg_s,
                part_load_mode=request.part_load_mode,
                zone_min_load_fraction=request.zone_min_load_fraction,
                auto_node_area_changes=request.auto_node_area_changes,
            )
        )
    except NetworkBalanceError as exc:
        raise NetworkSolverError(str(exc)) from exc


def _solve_r2(
    request: ZoneNetworkSolverInputSI,
    limit_map: dict[str, float],
) -> ZoneNetworkSolverResultSI:
    net = request.network
    assert request.root_thermal is not None
    pre_bal = _preflight_balance_check(request)
    target_leaves = (
        list(net.leaf_node_ids)
        if pre_bal.is_idle
        else [lid for lid in net.leaf_node_ids if pre_bal.get_node(lid).is_active]
    )
    sat_req = (
        request.root_thermal.subcooling_k is not None
        or request.root_thermal.superheat_k is not None
        or request.root_thermal.quality is not None
    )
    p_floor, p_ceil = _pressure_bounds(net, sat_req)
    p_curr = min(max(max(limit_map[lid] for lid in target_leaves), p_floor), p_ceil)

    p_lo = p_floor
    lo_infeasible = False
    p_hi: float | None = None
    prev_abs_f: float | None = None
    bracket_tol = max(1e-3, 0.05 * request.pressure_tol_pa)

    for it in range(1, request.max_iterations + 1):
        try:
            balance, pressures, edges_by_id, root_pt = _run_diverging_pass(request, p_curr)
            for lid in target_leaves:
                _eval_node_ph(
                    net, pressures[lid], balance.get_node(lid).enthalpy_j_kg, root_pt.t_k
                )
        except _SOLVER_PATH_ERRORS as exc:
            p_lo = max(p_lo, p_curr)
            lo_infeasible = True
            if p_hi is not None:
                if (p_hi - p_lo) <= bracket_tol:
                    raise NetworkInfeasibleBoundaryError(
                        "Minimum leaf pressures cannot be reached without phase/choking violation."
                    ) from exc
                p_curr = 0.5 * (p_lo + p_hi)
            else:
                # [PERF] Gdy nie znaleziono jeszcze gornego ograniczenia p_hi, probkujemy
                # geometrycznie az do samego sufitu p_ceil zamiast wykonywac kilkadziesiat
                # asymptotycznych polowkowan w najwolniejszej strefie podkrytycznej HEOS.
                if p_ceil - p_curr <= bracket_tol:
                    raise NetworkInfeasibleBoundaryError(
                        "No feasible root pressure found up to fluid upper pressure limit."
                    ) from exc
                p_next = p_curr * 1.35
                p_curr = p_next if p_next < p_ceil - bracket_tol else p_ceil - 0.5 * bracket_tol
                if p_curr <= p_lo:
                    p_curr = p_ceil - 0.5 * bracket_tol
            continue

        f_val = min(pressures[lid] - limit_map[lid] for lid in target_leaves)
        if abs(f_val) <= request.pressure_tol_pa:
            reserves = {
                lid: pressures[lid] - limit_map[lid]
                for lid in net.leaf_node_ids
                if balance.get_node(lid).is_active or balance.is_idle
            }
            return _assemble_result(
                request,
                balance,
                pressures,
                edges_by_id,
                {net.root_node_id: root_pt},
                reserves,
                it,
            )

        if f_val < 0.0:
            if p_curr >= p_lo:
                p_lo = p_curr
                lo_infeasible = False
            if p_hi is None and p_ceil - p_curr <= bracket_tol:
                raise NetworkInfeasibleBoundaryError(
                    "Required leaf pressures exceed fluid maximum allowable pressure."
                )
        else:
            if p_hi is None or p_curr <= p_hi:
                p_hi = p_curr
            if lo_infeasible and (p_hi - p_lo) <= bracket_tol:
                raise NetworkInfeasibleBoundaryError(
                    "Required leaf pressures lie below flash-gas or choking threshold."
                )

        p_fp = p_curr - f_val
        if p_hi is not None:
            margin = 0.05 * (p_hi - p_lo)
            slow = prev_abs_f is not None and abs(f_val) > 0.6 * prev_abs_f
            if not slow and (p_lo + margin) < p_fp < (p_hi - margin):
                p_curr = p_fp
            else:
                p_curr = 0.5 * (p_lo + p_hi)
        else:
            p_curr = min(max(p_fp, p_curr * 1.02), p_ceil)
        prev_abs_f = abs(f_val)

    raise NetworkConvergenceError(
        f"R-2 root pressure solver did not converge in {request.max_iterations} iterations."
    )


def _solve_z2(
    request: ZoneNetworkSolverInputSI,
    thermal_map: dict[str, ThermalBoundarySpecSI],
    limit_map: dict[str, float],
) -> ZoneNetworkSolverResultSI:
    net = request.network
    pre_bal = _preflight_balance_check(request)
    target_leaves = (
        list(net.leaf_node_ids)
        if pre_bal.is_idle
        else [lid for lid in net.leaf_node_ids if pre_bal.get_node(lid).is_active]
    )
    sat_req = any(
        s.subcooling_k is not None or s.superheat_k is not None or s.quality is not None
        for s in thermal_map.values()
    )
    p_floor, p_ceil = _pressure_bounds(net, sat_req)
    p_curr = min(max(min(limit_map[lid] for lid in target_leaves), p_floor), p_ceil)

    p_lo = p_floor
    has_valid_lo = False
    p_hi: float | None = None
    f_at_hi: float | None = None
    prev_abs_f: float | None = None
    bracket_tol = max(1e-3, 0.05 * request.pressure_tol_pa)

    for it in range(1, request.max_iterations + 1):
        try:
            balance, pressures, edges_by_id, b_pts, _ = _run_converging_known_root(
                request, p_curr, thermal_map
            )
            for nid in net.topological_node_order:
                if nid not in b_pts:
                    _eval_node_ph(net, pressures[nid], balance.get_node(nid).enthalpy_j_kg)
        except (*_SOLVER_PATH_ERRORS, NetworkConvergenceError) as exc:
            p_lo = max(p_lo, p_curr)
            if p_hi is not None:
                if (p_hi - p_lo) <= bracket_tol:
                    raise NetworkInfeasibleBoundaryError(
                        "Allowable leaf pressures are unreachable due to choking or fluid bounds."
                    ) from exc
                p_curr = 0.5 * (p_lo + p_hi)
            else:
                # [PERF] Przy braku wykonalnego p_hi w trybie Z-2 skaczemy geometrycznie
                # bezposrednio do sufitu p_ceil, redukujac detekcje calkowitego zdlawienia
                # akustycznego sieci z ~30 do ~9 prob bez utraty pokrycia dziedziny.
                if p_ceil - p_curr <= bracket_tol:
                    raise NetworkInfeasibleBoundaryError(
                        "Converging network choked or violated fluid bounds at all pressures."
                    ) from exc
                p_next = p_curr * 1.4
                p_curr = p_next if p_next < p_ceil - bracket_tol else p_ceil - 0.5 * bracket_tol
            continue

        f_val = max(pressures[lid] - limit_map[lid] for lid in target_leaves)
        if abs(f_val) <= request.pressure_tol_pa:
            reserves = {
                lid: limit_map[lid] - pressures[lid]
                for lid in net.leaf_node_ids
                if balance.get_node(lid).is_active or balance.is_idle
            }
            return _assemble_result(request, balance, pressures, edges_by_id, b_pts, reserves, it)

        if f_val < 0.0:
            has_valid_lo = True
            p_lo = max(p_lo, p_curr)
            if p_hi is None and p_ceil - p_curr <= bracket_tol:
                raise NetworkInfeasibleBoundaryError(
                    "Maximum root pressure exceeds fluid upper pressure limit."
                )
        else:
            if not has_valid_lo and p_hi is not None and f_at_hi is not None and p_curr < p_hi:
                if f_val >= f_at_hi:
                    p_lo = max(p_lo, p_curr)
                    if (p_hi - p_lo) <= bracket_tol:
                        raise NetworkInfeasibleBoundaryError(
                            "Minimum achievable leaf pressure exceeds allowable limit."
                        )
                    p_curr = 0.5 * (p_lo + p_hi)
                    prev_abs_f = abs(f_val)
                    continue
            if p_hi is None or p_curr <= p_hi:
                p_hi = p_curr
                f_at_hi = f_val
            if not has_valid_lo and (p_hi - p_lo) <= bracket_tol:
                raise NetworkInfeasibleBoundaryError(
                    "Allowable leaf pressures cannot be satisfied above choking/minimum pressure."
                )

        p_fp = p_curr - f_val
        if has_valid_lo and p_hi is not None:
            margin = 0.05 * (p_hi - p_lo)
            slow = prev_abs_f is not None and abs(f_val) > 0.6 * prev_abs_f
            if not slow and (p_lo + margin) < p_fp < (p_hi - margin):
                p_curr = p_fp
            else:
                p_curr = 0.5 * (p_lo + p_hi)
        elif p_hi is None:
            p_curr = min(max(p_fp, p_curr * 1.05), p_ceil)
        else:
            p_low_cand = max(p_fp, 0.55 * (p_lo + p_curr))
            p_curr = max(p_low_cand, p_lo + 0.25 * (p_hi - p_lo))
        prev_abs_f = abs(f_val)

    raise NetworkConvergenceError(
        f"Z-2 root pressure solver did not converge in {request.max_iterations} iterations."
    )


def solve_zone_network_si(request: ZoneNetworkSolverInputSI) -> ZoneNetworkSolverResultSI:
    """Solve coupled pressure and enthalpy distribution across a validated zone tree (SI)."""
    if not isinstance(request, ZoneNetworkSolverInputSI):
        raise NetworkSolverError("request must be ZoneNetworkSolverInputSI.")
    thermal_map, limit_map = _validate_request_contracts(request)
    mode = request.pressure_mode

    if mode == NetworkPressureMode.DIVERGING_KNOWN_ROOT:
        assert request.root_pressure_pa is not None
        try:
            balance, pressures, edges_by_id, root_pt = _run_diverging_pass(
                request, request.root_pressure_pa
            )
            return _assemble_result(
                request,
                balance,
                pressures,
                edges_by_id,
                {request.network.root_node_id: root_pt},
                {},
                1,
            )
        except _SOLVER_PATH_ERRORS as exc:
            raise NetworkSolverError(str(exc)) from exc

    if mode == NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES:
        return _solve_r2(request, limit_map)

    if mode == NetworkPressureMode.CONVERGING_KNOWN_ROOT:
        assert request.root_pressure_pa is not None
        try:
            balance, pressures, edges_by_id, b_pts, iters = _run_converging_known_root(
                request, request.root_pressure_pa, thermal_map
            )
            return _assemble_result(request, balance, pressures, edges_by_id, b_pts, {}, iters)
        except _SOLVER_PATH_ERRORS as exc:
            raise NetworkSolverError(str(exc)) from exc

    return _solve_z2(request, thermal_map, limit_map)