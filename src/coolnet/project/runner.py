"""Level-B readiness validation and calculation bridge for CoolNet projects (SI units)."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from coolnet.catalog.models import (
    ChemicalIncompatibilityError,
    PipeSnapshotSI,
    check_material_compatibility,
)
from coolnet.core.hydraulics import HydraulicsError
from coolnet.core.network_balance import (
    BalancedEdgeSI,
    BalancedNodeSI,
    LeafFlowBoundarySI,
    NetworkBalanceError,
)
from coolnet.core.network_diagnostics import (
    NetworkDiagnosticsError,
    ZoneNetworkDiagnosticsResultSI,
    evaluate_zone_network_diagnostics_si,
)
from coolnet.core.network_sizing import (
    NetworkSizingError,
    NetworkSizingInputSI,
    NetworkSizingResultSI,
    size_zone_network_si,
)
from coolnet.core.network_solver import (
    LeafThermalBoundarySI,
    NetworkPressureMode,
    NetworkSolverError,
    SolvedNetworkEdgeSI,
    SolvedNetworkNodeSI,
    ThermalBoundarySpecSI,
    ZoneNetworkSolverInputSI,
    ZoneNetworkSolverResultSI,
    solve_zone_network_si,
)
from coolnet.core.network_topology import (
    NetworkEdgeInputSI,
    NetworkNodeInputSI,
    NetworkTopologyError,
    NodeRole,
    TreeArchetype,
    ValidatedZoneNetworkSI,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.pipe_solver import (
    BoundaryStateInputSI,
    CalculationDirection,
    PipeSegmentRunInputSI,
    PipeSolverError,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import PipelineZone, RefrigerationDiagError
from coolnet.core.secondary_fluids import SecondaryFluidError, secondary_fluid_state_si
from coolnet.core.thermo import (
    SaturationReference,
    ThermoError,
    saturation_from_pressure_si,
    state_from_ph_si,
)
from coolnet.core.two_phase import (
    TwoPhaseError,
    TwoPhaseEvolutionMode,
    TwoPhasePipeInputSI,
    solve_two_phase_pipe_si,
)
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    InputValidationError,
    ValidationIssue,
    ValidationSeverity,
)
from coolnet.project.element_params import (
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    ElementParamsError,
    NodeDeviceKind,
    RiserConfigurationMode,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    resolve_edge_insulation_heat_si,
    resolve_evaporator_flow_si,
    resolve_valve_node_zeta_si,
)
from coolnet.project.models import CoolNetProjectSI, ProjectNodeSI, ProjectZoneSI

_KNOWN_ROOT_PRESSURE_MODES = (
    NetworkPressureMode.DIVERGING_KNOWN_ROOT,
    NetworkPressureMode.CONVERGING_KNOWN_ROOT,
)
_LEAF_LIMIT_PRESSURE_MODES = (
    NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
    NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
)


class ZoneRunStatus(StrEnum):
    """Execution status for a single project zone."""

    SOLVED = "solved"
    NOT_READY = "not_ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ZoneCalculationReportSI:
    """Isolated calculation report for a single project zone."""

    zone_id: str
    zone_name: str
    zone_type: PipelineZone
    status: ZoneRunStatus
    validated_network: ValidatedZoneNetworkSI | None = None
    solution: ZoneNetworkSolverResultSI | None = None
    diagnostics: ZoneNetworkDiagnosticsResultSI | None = None
    issues: tuple[ValidationIssue, ...] = ()
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class ProjectCalculationReportSI:
    """Aggregated calculation report across all zones in a CoolNet project."""

    project_id: str
    project_name: str
    zone_reports: tuple[ZoneCalculationReportSI, ...]
    solved_count: int
    not_ready_count: int
    failed_count: int
    is_all_solved: bool
    is_all_diagnostics_ok: bool

    def get_zone_report(self, zone_id: str) -> ZoneCalculationReportSI:
        """Return calculation report for the specified zone_id or raise KeyError."""
        for report in self.zone_reports:
            if report.zone_id == zone_id:
                return report
        raise KeyError(f"Zone report not found for zone_id={zone_id!r}.")


def _deduplicate_issues(
    *issue_groups: tuple[ValidationIssue, ...],
) -> tuple[ValidationIssue, ...]:
    """Merge validation issue tuples while preserving order and removing exact duplicates."""
    seen: set[tuple[str, str, str, ValidationSeverity]] = set()
    unique: list[ValidationIssue] = []
    for group in issue_groups:
        for issue in group:
            key = (issue.field, issue.code, issue.message, issue.severity)
            if key not in seen:
                seen.add(key)
                unique.append(issue)
    return tuple(unique)


def check_zone_readiness_si(zone: ProjectZoneSI) -> tuple[ValidationIssue, ...]:
    """Perform Level-B readiness checks for a project zone without invoking thermo backends."""
    issues: list[ValidationIssue] = []

    has_fluid = zone.fluid_name is not None and bool(zone.fluid_name.strip())
    has_secondary = zone.secondary_fluid is not None
    if not has_fluid and not has_secondary:
        issues.append(
            ValidationIssue(
                field="medium",
                code="missing_medium",
                message="Zone must specify either fluid_name or secondary_fluid.",
                severity=ValidationSeverity.ERROR,
            )
        )
    elif zone.fluid_name is not None and has_secondary:
        issues.append(
            ValidationIssue(
                field="medium",
                code="ambiguous_medium",
                message="Zone cannot specify both fluid_name and secondary_fluid.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if len(zone.nodes) < 2:
        issues.append(
            ValidationIssue(
                field="nodes",
                code="missing_nodes",
                message="Zone requires at least 2 nodes before network calculation.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if len(zone.edges) < 1:
        issues.append(
            ValidationIssue(
                field="edges",
                code="missing_edges",
                message="Zone requires at least 1 edge before network calculation.",
                severity=ValidationSeverity.ERROR,
            )
        )

    calc = zone.calculation
    has_evap_leaf_cards = any(
        node.engineering is not None
        and node.engineering.device_kind == NodeDeviceKind.EVAPORATOR
        and node.engineering.evaporator is not None
        for node in zone.nodes
    )
    if not calc.leaf_flows and not has_evap_leaf_cards:
        issues.append(
            ValidationIssue(
                field="calculation.leaf_flows",
                code="missing_leaf_flows",
                message="Zone calculation requires at least one leaf mass flow boundary.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if calc.pressure_mode in _KNOWN_ROOT_PRESSURE_MODES and calc.root_pressure_pa is None:
        issues.append(
            ValidationIssue(
                field="calculation.root_pressure_pa",
                code="missing_root_pressure",
                message="Selected pressure mode requires root_pressure_pa.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if calc.pressure_mode in _LEAF_LIMIT_PRESSURE_MODES and not calc.leaf_pressure_limits:
        issues.append(
            ValidationIssue(
                field="calculation.leaf_pressure_limits",
                code="missing_leaf_pressure_limits",
                message="Selected pressure mode requires at least one leaf pressure limit.",
                severity=ValidationSeverity.ERROR,
            )
        )

    return tuple(issues)


def _estimate_zone_fluid_temp_k(zone: ProjectZoneSI) -> float:
    calc = zone.calculation
    if calc.root_thermal is not None and calc.root_thermal.t_k is not None:
        return calc.root_thermal.t_k
    for lt in calc.leaf_thermal_specs:
        if lt.thermal.t_k is not None:
            return lt.thermal.t_k
    for node in zone.nodes:
        if (
            node.engineering is not None
            and node.engineering.device_kind == NodeDeviceKind.EVAPORATOR
            and node.engineering.evaporator is not None
        ):
            evap = node.engineering.evaporator
            if zone.secondary_fluid is not None:
                return evap.secondary_supply_temp_k
            if evap.t_evap_sat_k is not None:
                if zone.zone_type == PipelineZone.SUCTION:
                    return evap.t_evap_sat_k + evap.useful_superheat_k
                return evap.t_evap_sat_k
    if calc.root_pressure_pa is not None and zone.fluid_name is not None:
        try:
            sat = saturation_from_pressure_si(zone.fluid_name, calc.root_pressure_pa)
            if calc.root_thermal is not None and calc.root_thermal.subcooling_k is not None:
                return sat.t_bubble_k - calc.root_thermal.subcooling_k
            if calc.root_thermal is not None and calc.root_thermal.superheat_k is not None:
                return sat.t_dew_k + calc.root_thermal.superheat_k
            return sat.t_dew_k
        except ThermoError:
            pass
    if zone.zone_type == PipelineZone.DISCHARGE:
        return 343.15
    if zone.zone_type == PipelineZone.LIQUID:
        if zone.engineering is not None and zone.engineering.liquid_supply_t_k is not None:
            return zone.engineering.liquid_supply_t_k
        if zone.engineering is not None and zone.engineering.liquid_supply_t_cond_sat_k is not None:
            sc = zone.engineering.liquid_supply_subcooling_k or 0.0
            return zone.engineering.liquid_supply_t_cond_sat_k - sc
        return 308.15
    if zone.zone_type == PipelineZone.SECONDARY_FLUID:
        return 269.15
    return 268.15


def _compute_valve_zeta_additions(zone: ProjectZoneSI) -> dict[str, float]:
    in_edges: dict[str, list[str]] = {n.node_id: [] for n in zone.nodes}
    out_edges: dict[str, list[str]] = {n.node_id: [] for n in zone.nodes}
    edge_by_id = {e.edge_id: e for e in zone.edges}
    for edge in zone.edges:
        if edge.source_node_id in out_edges:
            out_edges[edge.source_node_id].append(edge.edge_id)
        if edge.target_node_id in in_edges:
            in_edges[edge.target_node_id].append(edge.edge_id)

    additions: dict[str, float] = {}
    for node in zone.nodes:
        if (
            node.role == NodeRole.THROUGH
            and node.engineering is not None
            and node.engineering.device_kind == NodeDeviceKind.VALVE
            and node.engineering.valve is not None
        ):
            outs = out_edges.get(node.node_id, [])
            ins = in_edges.get(node.node_id, [])
            target_eid = outs[0] if len(outs) == 1 else (ins[0] if len(ins) == 1 else None)
            if target_eid is not None:
                ref_edge = edge_by_id[target_eid]
                dzeta = resolve_valve_node_zeta_si(
                    node.engineering.valve,
                    inner_diameter_m=ref_edge.pipe.inner_diameter_m,
                    roughness_m=ref_edge.pipe.roughness_m,
                )
                additions[target_eid] = additions.get(target_eid, 0.0) + dzeta
    return additions


def build_zone_network_input_si(zone: ProjectZoneSI) -> ZoneNetworkInputSI:
    """Map a ProjectZoneSI into a stateless ZoneNetworkInputSI, stripping 2D canvas geometry."""
    valve_zeta = _compute_valve_zeta_additions(zone)
    has_ins_calc = any(
        e.engineering is not None
        and e.engineering.heat_gain_mode == EdgeHeatGainMode.INSULATION_CALC
        for e in zone.edges
    )
    z_eng = zone.engineering if zone.engineering is not None else ZoneEngineeringParamsSI()
    fluid_t_k = _estimate_zone_fluid_temp_k(zone) if has_ins_calc else 268.15

    nodes = tuple(
        NetworkNodeInputSI(
            node_id=node.node_id,
            role=node.role,
            label=node.label,
            elevation_m=node.elevation_m,
        )
        for node in zone.nodes
    )
    built_edges: list[NetworkEdgeInputSI] = []
    for edge in zone.edges:
        zeta_val = edge.zeta_extra + valve_zeta.get(edge.edge_id, 0.0)
        heat_val = edge.ambient_heat_w
        if (
            edge.engineering is not None
            and edge.engineering.heat_gain_mode == EdgeHeatGainMode.INSULATION_CALC
        ):
            heat_val, _ = resolve_edge_insulation_heat_si(
                edge.engineering,
                z_eng,
                pipe=edge.pipe,
                length_m=edge.length_m,
                fluid_temp_k=fluid_t_k,
                manual_ambient_heat_w=edge.ambient_heat_w,
            )
        built_edges.append(
            NetworkEdgeInputSI(
                edge_id=edge.edge_id,
                source_node_id=edge.source_node_id,
                target_node_id=edge.target_node_id,
                pipe=edge.pipe,
                length_m=edge.length_m,
                elevation_change_m=edge.elevation_change_m,
                fittings=edge.fittings,
                area_changes=edge.area_changes,
                zeta_extra=zeta_val,
                ambient_heat_w=heat_val,
            )
        )
    return ZoneNetworkInputSI(
        zone=zone.zone_type,
        nodes=nodes,
        edges=tuple(built_edges),
        fluid_name=zone.fluid_name,
        secondary_fluid=zone.secondary_fluid,
        archetype_hint=zone.archetype_hint,
    )


def _resolve_leaf_boundaries_from_cards(
    zone: ProjectZoneSI,
    validated: ValidatedZoneNetworkSI,
) -> tuple[
    tuple[LeafFlowBoundarySI, ...],
    tuple[LeafThermalBoundarySI, ...],
    tuple[ValidationIssue, ...],
]:
    calc = zone.calculation
    node_map: dict[str, ProjectNodeSI] = {n.node_id: n for n in zone.nodes}
    explicit_flows = {lf.node_id: lf for lf in calc.leaf_flows}
    explicit_thermals = {lt.node_id: lt for lt in calc.leaf_thermal_specs}
    z_eng = zone.engineering if zone.engineering is not None else ZoneEngineeringParamsSI()
    sat_ref = (
        calc.criteria_override.sat_reference
        if calc.criteria_override is not None and calc.criteria_override.sat_reference is not None
        else SaturationReference.DEW
    )
    fallback_p = calc.root_pressure_pa if calc.root_pressure_pa is not None else 300_000.0

    out_flows: list[LeafFlowBoundarySI] = list(calc.leaf_flows)
    out_thermals: list[LeafThermalBoundarySI] = list(calc.leaf_thermal_specs)
    card_warnings: list[ValidationIssue] = []

    for leaf_id in validated.leaf_node_ids:
        p_node = node_map.get(leaf_id)
        if (
            p_node is None
            or p_node.engineering is None
            or p_node.engineering.device_kind != NodeDeviceKind.EVAPORATOR
            or p_node.engineering.evaporator is None
        ):
            continue
        if leaf_id in explicit_flows and (
            validated.archetype != TreeArchetype.CONVERGING or leaf_id in explicit_thermals
        ):
            continue
        evap = p_node.engineering.evaporator
        resolved = resolve_evaporator_flow_si(
            evap,
            z_eng,
            fluid_name=zone.fluid_name,
            secondary_fluid=zone.secondary_fluid,
            sat_ref=sat_ref,
            fallback_p_pa=fallback_p,
        )
        for w in resolved.warnings:
            if isinstance(w, ValidationIssue):
                card_warnings.append(w)
        if leaf_id not in explicit_flows:
            out_flows.append(
                LeafFlowBoundarySI(
                    node_id=leaf_id,
                    nominal_mass_flow_kg_s=resolved.mass_flow_kg_s,
                    min_load_fraction=resolved.min_load_fraction,
                    inlet_enthalpy_j_kg=(
                        resolved.outlet_enthalpy_j_kg
                        if validated.archetype == TreeArchetype.CONVERGING
                        else None
                    ),
                )
            )
        if validated.archetype == TreeArchetype.CONVERGING and leaf_id not in explicit_thermals:
            if zone.secondary_fluid is not None:
                t_out = evap.secondary_supply_temp_k + evap.secondary_delta_t_k
                spec = ThermalBoundarySpecSI(t_k=t_out)
            elif resolved.outlet_enthalpy_j_kg is not None:
                spec = ThermalBoundarySpecSI(enthalpy_j_kg=resolved.outlet_enthalpy_j_kg)
            else:
                spec = ThermalBoundarySpecSI(superheat_k=evap.useful_superheat_k)
            out_thermals.append(LeafThermalBoundarySI(node_id=leaf_id, thermal=spec))

    return tuple(out_flows), tuple(out_thermals), tuple(card_warnings)


def _apply_simultaneity_to_solution(
    zone: ProjectZoneSI,
    validated: ValidatedZoneNetworkSI,
    base_solution: ZoneNetworkSolverResultSI,
    sim_factor: float,
) -> ZoneNetworkSolverResultSI:
    bal = base_solution.balance
    leaf_flows_map = {
        lid: bal.get_node(lid).nominal_mass_flow_kg_s for lid in validated.leaf_node_ids
    }
    edge_leaves: dict[str, list[str]] = {e.edge_id: [] for e in validated.edges}
    for path in validated.paths:
        lid = path.leaf_node_id
        if leaf_flows_map.get(lid, 0.0) > MASS_FLOW_ZERO_THRESHOLD_KG_S:
            for eid in path.edge_ids:
                edge_leaves[eid].append(lid)

    div_edge_flow: dict[str, float] = {}
    any_changed = False
    for edge in validated.edges:
        e_bal = bal.get_edge(edge.edge_id)
        act_leaves = edge_leaves[edge.edge_id]
        if len(act_leaves) >= 2:
            m_sum = sum(leaf_flows_map[lid] for lid in act_leaves)
            m_max = max(leaf_flows_map[lid] for lid in act_leaves)
            m_div = compute_diversified_edge_flow_si(
                m_sum, m_max, len(act_leaves), sim_factor
            )
            div_edge_flow[edge.edge_id] = m_div
            if abs(m_div - e_bal.nominal_mass_flow_kg_s) > 1e-12:
                any_changed = True
        else:
            div_edge_flow[edge.edge_id] = e_bal.nominal_mass_flow_kg_s

    if not any_changed:
        return base_solution

    in_map: dict[str, list[str]] = {n.node_id: [] for n in validated.nodes}
    out_map: dict[str, list[str]] = {n.node_id: [] for n in validated.nodes}
    for edge in validated.edges:
        out_map[edge.source_node_id].append(edge.edge_id)
        in_map[edge.target_node_id].append(edge.edge_id)

    new_bal_edges: dict[str, BalancedEdgeSI] = {}
    for b_edge in bal.edges:
        m_div = div_edge_flow[b_edge.edge_id]
        v_edge = validated.get_edge(b_edge.edge_id)
        is_act = m_div > MASS_FLOW_ZERO_THRESHOLD_KG_S
        h_out = (
            b_edge.inlet_enthalpy_j_kg + v_edge.ambient_heat_w / m_div
            if is_act
            else b_edge.inlet_enthalpy_j_kg
        )
        min_flow = min(b_edge.min_mass_flow_kg_s, m_div)
        eff_frac = (min_flow / m_div) if is_act else 1.0
        new_bal_edges[b_edge.edge_id] = replace(
            b_edge,
            nominal_mass_flow_kg_s=m_div,
            min_mass_flow_kg_s=min_flow,
            effective_min_load_fraction=eff_frac,
            is_active=is_act,
            outlet_enthalpy_j_kg=h_out,
        )

    new_bal_nodes_list: list[BalancedNodeSI] = []
    for b_node in bal.nodes:
        nid = b_node.node_id
        if nid in leaf_flows_map:
            m_node = b_node.nominal_mass_flow_kg_s
        elif validated.archetype == TreeArchetype.DIVERGING:
            if in_map[nid]:
                m_node = div_edge_flow[in_map[nid][0]]
            else:
                act_all = [
                    lid
                    for lid, flw in leaf_flows_map.items()
                    if flw > MASS_FLOW_ZERO_THRESHOLD_KG_S
                ]
                m_node = (
                    compute_diversified_edge_flow_si(
                        sum(leaf_flows_map[lid] for lid in act_all),
                        max(leaf_flows_map[lid] for lid in act_all),
                        len(act_all),
                        sim_factor,
                    )
                    if act_all
                    else 0.0
                )
        else:
            if out_map[nid]:
                m_node = div_edge_flow[out_map[nid][0]]
            else:
                act_all = [
                    lid
                    for lid, flw in leaf_flows_map.items()
                    if flw > MASS_FLOW_ZERO_THRESHOLD_KG_S
                ]
                m_node = (
                    compute_diversified_edge_flow_si(
                        sum(leaf_flows_map[lid] for lid in act_all),
                        max(leaf_flows_map[lid] for lid in act_all),
                        len(act_all),
                        sim_factor,
                    )
                    if act_all
                    else 0.0
                )
        new_bal_nodes_list.append(
            replace(
                b_node,
                nominal_mass_flow_kg_s=m_node,
                min_mass_flow_kg_s=min(b_node.min_mass_flow_kg_s, m_node),
                is_active=m_node > MASS_FLOW_ZERO_THRESHOLD_KG_S,
            )
        )

    root_bal_node = next(
        n for n in new_bal_nodes_list if n.node_id == validated.root_node_id
    )
    new_balance = replace(
        bal,
        total_nominal_mass_flow_kg_s=root_bal_node.nominal_mass_flow_kg_s,
        total_min_mass_flow_kg_s=min(
            bal.total_min_mass_flow_kg_s, root_bal_node.nominal_mass_flow_kg_s
        ),
        nodes=tuple(new_bal_nodes_list),
        edges=tuple(new_bal_edges[e.edge_id] for e in bal.edges),
    )

    def _run_edge(
        eid: str, p_known: float, direction: CalculationDirection
    ) -> tuple[SolvedNetworkEdgeSI, float]:
        v_edge = validated.get_edge(eid)
        b_edge = new_bal_edges[eid]
        flow = b_edge.nominal_mass_flow_kg_s if b_edge.is_active else 0.0
        base_s_edge = base_solution.get_edge(eid)
        if abs(flow - base_s_edge.nominal_mass_flow_kg_s) <= 1e-12 and (
            (
                direction == CalculationDirection.FORWARD
                and abs(p_known - base_solution.get_node(v_edge.source_node_id).p_abs_pa)
                <= 1e-6
            )
            or (
                direction == CalculationDirection.BACKWARD
                and abs(p_known - base_solution.get_node(v_edge.target_node_id).p_abs_pa)
                <= 1e-6
            )
        ):
            p_other = (
                base_solution.get_node(v_edge.target_node_id).p_abs_pa
                if direction == CalculationDirection.FORWARD
                else base_solution.get_node(v_edge.source_node_id).p_abs_pa
            )
            return replace(
                base_s_edge,
                nominal_mass_flow_kg_s=b_edge.nominal_mass_flow_kg_s,
                min_mass_flow_kg_s=b_edge.min_mass_flow_kg_s,
                effective_min_load_fraction=b_edge.effective_min_load_fraction,
            ), p_other

        if validated.zone == PipelineZone.TWO_PHASE and direction == CalculationDirection.FORWARD:
            tp_res = solve_two_phase_pipe_si(
                TwoPhasePipeInputSI(
                    fluid_name=validated.fluid_name or "",
                    pipe=v_edge.pipe,
                    length_m=v_edge.length_m,
                    mass_flow_kg_s=flow,
                    p_in_pa=p_known,
                    enthalpy_in_j_kg=b_edge.inlet_enthalpy_j_kg,
                    evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
                    elevation_change_m=v_edge.elevation_change_m,
                    fittings=v_edge.fittings,
                    area_changes=b_edge.effective_area_changes,
                    zeta_extra=v_edge.zeta_extra,
                )
            )
            return (
                SolvedNetworkEdgeSI(
                    edge_id=eid,
                    source_node_id=v_edge.source_node_id,
                    target_node_id=v_edge.target_node_id,
                    nominal_mass_flow_kg_s=b_edge.nominal_mass_flow_kg_s,
                    min_mass_flow_kg_s=b_edge.min_mass_flow_kg_s,
                    effective_min_load_fraction=b_edge.effective_min_load_fraction,
                    is_active=b_edge.is_active,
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
                tp_res.outlet.p_abs_pa,
            )

        h_bound = (
            b_edge.inlet_enthalpy_j_kg
            if direction == CalculationDirection.FORWARD
            else b_edge.outlet_enthalpy_j_kg
        )
        ref_node_id = (
            v_edge.source_node_id
            if direction == CalculationDirection.FORWARD
            else v_edge.target_node_id
        )
        t_ref = base_solution.get_node(ref_node_id).t_k
        if validated.zone == PipelineZone.SECONDARY_FLUID:
            boundary = BoundaryStateInputSI(p_abs_pa=p_known, t_k=t_ref)
        else:
            boundary = BoundaryStateInputSI(p_abs_pa=p_known, enthalpy_j_kg=h_bound)

        sp_res = solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=v_edge.pipe,
                length_m=v_edge.length_m,
                mass_flow_kg_s=flow,
                boundary=boundary,
                direction=direction,
                fluid_name=validated.fluid_name,
                secondary_fluid=validated.secondary_fluid,
                elevation_change_m=v_edge.elevation_change_m,
                fittings=v_edge.fittings,
                area_changes=b_edge.effective_area_changes,
                zeta_extra=v_edge.zeta_extra,
            )
        )
        p_other = (
            sp_res.outlet.p_abs_pa
            if direction == CalculationDirection.FORWARD
            else sp_res.inlet.p_abs_pa
        )
        return (
            SolvedNetworkEdgeSI(
                edge_id=eid,
                source_node_id=v_edge.source_node_id,
                target_node_id=v_edge.target_node_id,
                nominal_mass_flow_kg_s=b_edge.nominal_mass_flow_kg_s,
                min_mass_flow_kg_s=b_edge.min_mass_flow_kg_s,
                effective_min_load_fraction=b_edge.effective_min_load_fraction,
                is_active=b_edge.is_active,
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

    p_root = base_solution.root_pressure_pa
    limit_map = {lp.node_id: lp.pressure_pa for lp in zone.calculation.leaf_pressure_limits}
    pressures: dict[str, float] = {}
    solved_edges: dict[str, SolvedNetworkEdgeSI] = {}

    if validated.archetype == TreeArchetype.DIVERGING:
        for _ in range(12):
            pressures = {validated.root_node_id: p_root}
            solved_edges = {}
            for eid in validated.topological_edge_order:
                ve = validated.get_edge(eid)
                se, p_v = _run_edge(eid, pressures[ve.source_node_id], CalculationDirection.FORWARD)
                solved_edges[eid] = se
                pressures[ve.target_node_id] = p_v
            if base_solution.pressure_mode != NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES:
                break
            act_l = [
                lid
                for lid in validated.leaf_node_ids
                if leaf_flows_map.get(lid, 0.0) > MASS_FLOW_ZERO_THRESHOLD_KG_S
            ] or list(validated.leaf_node_ids)
            f_err = min(pressures[lid] - limit_map[lid] for lid in act_l)
            if abs(f_err) <= zone.calculation.pressure_tol_pa:
                break
            p_root = max(500.0, p_root - f_err)
    else:
        for _ in range(12):
            pressures = {validated.root_node_id: p_root}
            solved_edges = {}
            for eid in reversed(validated.topological_edge_order):
                ve = validated.get_edge(eid)
                se, p_u = _run_edge(
                    eid, pressures[ve.target_node_id], CalculationDirection.BACKWARD
                )
                solved_edges[eid] = se
                pressures[ve.source_node_id] = p_u
            if base_solution.pressure_mode != NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES:
                break
            act_l = [
                lid
                for lid in validated.leaf_node_ids
                if leaf_flows_map.get(lid, 0.0) > MASS_FLOW_ZERO_THRESHOLD_KG_S
            ] or list(validated.leaf_node_ids)
            f_err = max(pressures[lid] - limit_map[lid] for lid in act_l)
            if abs(f_err) <= zone.calculation.pressure_tol_pa:
                break
            p_root = max(500.0, p_root - f_err)

    bal_node_map = {n.node_id: n for n in new_balance.nodes}
    updated_nodes: list[SolvedNetworkNodeSI] = []
    for base_node in base_solution.nodes:
        nid = base_node.node_id
        p_new = pressures[nid]
        b_node = bal_node_map[nid]
        t_new, rho_new, phase_new = base_node.t_k, base_node.rho_kg_m3, base_node.phase
        if abs(p_new - base_node.p_abs_pa) > 1e-3:
            if validated.zone == PipelineZone.SECONDARY_FLUID and validated.secondary_fluid:
                sf = validated.secondary_fluid
                st = secondary_fluid_state_si(sf.carrier, p_new, base_node.t_k, sf.mass_fraction)
                t_new, rho_new = st.t_k, st.rho_kg_m3
            elif validated.fluid_name is not None:
                fs = state_from_ph_si(validated.fluid_name, p_new, b_node.enthalpy_j_kg)
                t_new, rho_new, phase_new = fs.t_k, fs.rho_kg_m3, fs.phase
        reserve: float | None = base_node.pressure_reserve_pa
        if nid in limit_map and base_node.pressure_reserve_pa is not None:
            reserve = (
                p_new - limit_map[nid]
                if validated.archetype == TreeArchetype.DIVERGING
                else limit_map[nid] - p_new
            )
        updated_nodes.append(
            SolvedNetworkNodeSI(
                node_id=nid,
                role=base_node.role,
                elevation_m=base_node.elevation_m,
                p_abs_pa=p_new,
                t_k=t_new,
                rho_kg_m3=rho_new,
                h_j_kg=b_node.enthalpy_j_kg,
                phase=phase_new,
                nominal_mass_flow_kg_s=b_node.nominal_mass_flow_kg_s,
                is_active=b_node.is_active,
                pressure_reserve_pa=reserve,
            )
        )

    ordered_edges = tuple(solved_edges[eid] for eid in validated.topological_edge_order)
    max_res = max(
        (
            abs(
                pressures[e.source_node_id]
                - pressures[e.target_node_id]
                - e.delta_p_tot_pa
            )
            for e in ordered_edges
        ),
        default=0.0,
    )
    return replace(
        base_solution,
        root_pressure_pa=pressures[validated.root_node_id],
        max_pressure_residual_pa=max_res,
        balance=new_balance,
        nodes=tuple(updated_nodes),
        edges=ordered_edges,
    )


def evaluate_project_zone_si(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
    """Validate, solve, and diagnose a single project zone with full error isolation."""
    readiness_issues = check_zone_readiness_si(zone)
    if readiness_issues:
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.NOT_READY,
            issues=readiness_issues,
            error_message="; ".join(issue.message for issue in readiness_issues),
        )

    if zone.fluid_name is not None:
        chem_issues: list[ValidationIssue] = []
        for edge in zone.edges:
            try:
                check_material_compatibility(
                    edge.pipe.incompatible_fluids,
                    zone.fluid_name,
                    material_name=edge.pipe.material_name,
                )
            except ChemicalIncompatibilityError as exc:
                chem_issues.append(
                    ValidationIssue(
                        field=f"edges.{edge.edge_id}",
                        code="chemical_incompatibility",
                        message=str(exc),
                        severity=ValidationSeverity.ERROR,
                    )
                )
        if chem_issues:
            chem_tuple = tuple(chem_issues)
            return ZoneCalculationReportSI(
                zone_id=zone.zone_id,
                zone_name=zone.name,
                zone_type=zone.zone_type,
                status=ZoneRunStatus.FAILED,
                issues=chem_tuple,
                error_message="; ".join(issue.message for issue in chem_tuple),
            )

    try:
        network_input = build_zone_network_input_si(zone)
    except ElementParamsError as exc:
        param_issue = ValidationIssue(
            field="engineering",
            code="invalid_element_params",
            message=str(exc),
            severity=ValidationSeverity.ERROR,
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.FAILED,
            issues=(param_issue,),
            error_message=str(exc),
        )

    try:
        validated = validate_zone_network_si(network_input)
    except NetworkTopologyError as exc:
        topo_issues = (
            tuple(exc.issues)
            if exc.issues
            else (
                ValidationIssue(
                    field="topology",
                    code="invalid_topology",
                    message=str(exc),
                    severity=ValidationSeverity.ERROR,
                ),
            )
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.NOT_READY,
            issues=topo_issues,
            error_message=str(exc),
        )

    calc = zone.calculation
    try:
        eff_leaf_flows, eff_leaf_thermals, card_warnings = _resolve_leaf_boundaries_from_cards(
            zone, validated
        )
    except ElementParamsError as exc:
        card_issue = ValidationIssue(
            field="engineering",
            code="invalid_element_params",
            message=str(exc),
            severity=ValidationSeverity.ERROR,
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.FAILED,
            validated_network=validated,
            issues=(card_issue,),
            error_message=str(exc),
        )

    if not eff_leaf_flows:
        missing_lf = ValidationIssue(
            field="calculation.leaf_flows",
            code="missing_leaf_flows",
            message="Zone calculation requires at least one leaf mass flow boundary.",
            severity=ValidationSeverity.ERROR,
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.NOT_READY,
            validated_network=validated,
            issues=(missing_lf,),
            error_message=missing_lf.message,
        )

    solver_input = ZoneNetworkSolverInputSI(
        network=validated,
        pressure_mode=calc.pressure_mode,
        leaf_flows=eff_leaf_flows,
        root_pressure_pa=calc.root_pressure_pa,
        root_thermal=calc.root_thermal,
        leaf_thermal_specs=eff_leaf_thermals,
        leaf_pressure_limits=calc.leaf_pressure_limits,
        root_check_mass_flow_kg_s=calc.root_check_mass_flow_kg_s,
        part_load_mode=calc.part_load_mode,
        zone_min_load_fraction=calc.zone_min_load_fraction,
        auto_node_area_changes=calc.auto_node_area_changes,
        pressure_tol_pa=calc.pressure_tol_pa,
        enthalpy_tol_j_kg=calc.enthalpy_tol_j_kg,
        max_iterations=calc.max_iterations,
    )

    solution: ZoneNetworkSolverResultSI | None = None
    try:
        solution = solve_zone_network_si(solver_input)
        if zone.engineering is not None and zone.engineering.simultaneity_factor < 1.0:
            solution = _apply_simultaneity_to_solution(
                zone, validated, solution, zone.engineering.simultaneity_factor
            )
        diagnostics = evaluate_zone_network_diagnostics_si(
            network=validated,
            solution=solution,
            criteria=calc.criteria_override,
            zone_max_delta_t_sat_k=calc.zone_max_delta_t_sat_k,
        )
    except (NetworkBalanceError, InputValidationError) as exc:
        exc_issues = (
            tuple(exc.issues)
            if exc.issues
            else (
                ValidationIssue(
                    field="zone",
                    code="calculation_failed",
                    message=str(exc),
                    severity=ValidationSeverity.ERROR,
                ),
            )
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.FAILED,
            validated_network=validated,
            solution=solution,
            issues=exc_issues,
            error_message=str(exc),
        )
    except (
        NetworkSolverError,
        NetworkDiagnosticsError,
        PipeSolverError,
        TwoPhaseError,
        ElementParamsError,
        ThermoError,
        SecondaryFluidError,
        HydraulicsError,
        RefrigerationDiagError,
    ) as exc:
        failure_issue = ValidationIssue(
            field="zone",
            code="calculation_failed",
            message=str(exc),
            severity=ValidationSeverity.ERROR,
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.FAILED,
            validated_network=validated,
            solution=solution,
            issues=(failure_issue,),
            error_message=str(exc),
        )

    merged_issues = _deduplicate_issues(
        card_warnings,
        validated.warnings,
        solution.warnings,
        diagnostics.issues,
    )
    return ZoneCalculationReportSI(
        zone_id=zone.zone_id,
        zone_name=zone.name,
        zone_type=zone.zone_type,
        status=ZoneRunStatus.SOLVED,
        validated_network=validated,
        solution=solution,
        diagnostics=diagnostics,
        issues=merged_issues,
        error_message=None,
    )


def evaluate_project_si(project: CoolNetProjectSI) -> ProjectCalculationReportSI:
    """Evaluate all zones in a project independently and aggregate summary counters."""
    zone_reports = tuple(evaluate_project_zone_si(zone) for zone in project.zones)
    solved_count = sum(1 for report in zone_reports if report.status == ZoneRunStatus.SOLVED)
    not_ready_count = sum(1 for report in zone_reports if report.status == ZoneRunStatus.NOT_READY)
    failed_count = sum(1 for report in zone_reports if report.status == ZoneRunStatus.FAILED)
    is_all_solved = not_ready_count == 0 and failed_count == 0
    is_all_diagnostics_ok = is_all_solved and all(
        report.diagnostics is not None and report.diagnostics.is_all_ok
        for report in zone_reports
    )
    return ProjectCalculationReportSI(
        project_id=project.metadata.project_id,
        project_name=project.metadata.name,
        zone_reports=zone_reports,
        solved_count=solved_count,
        not_ready_count=not_ready_count,
        failed_count=failed_count,
        is_all_solved=is_all_solved,
        is_all_diagnostics_ok=is_all_diagnostics_ok,
    )


def auto_size_project_zone_si(
    zone: ProjectZoneSI,
    candidates: Sequence[PipeSnapshotSI],
    *,
    design_pressure_pa: float | None = None,
    allow_double_riser: bool = True,
) -> tuple[ProjectZoneSI, NetworkSizingResultSI]:
    readiness_issues = check_zone_readiness_si(zone)
    if readiness_issues:
        msg = "; ".join(issue.message for issue in readiness_issues)
        raise NetworkSizingError(f"Zone is not ready for auto-sizing: {msg}")

    try:
        network_input = build_zone_network_input_si(zone)
        validated = validate_zone_network_si(network_input)
        eff_leaf_flows, eff_leaf_thermals, _ = _resolve_leaf_boundaries_from_cards(zone, validated)
    except (ElementParamsError, NetworkTopologyError) as exc:
        raise NetworkSizingError(str(exc)) from exc

    if not eff_leaf_flows:
        raise NetworkSizingError(
            "Zone calculation requires at least one leaf mass flow boundary."
        )

    calc = zone.calculation
    solver_input = ZoneNetworkSolverInputSI(
        network=validated,
        pressure_mode=calc.pressure_mode,
        leaf_flows=eff_leaf_flows,
        root_pressure_pa=calc.root_pressure_pa,
        root_thermal=calc.root_thermal,
        leaf_thermal_specs=eff_leaf_thermals,
        leaf_pressure_limits=calc.leaf_pressure_limits,
        root_check_mass_flow_kg_s=calc.root_check_mass_flow_kg_s,
        part_load_mode=calc.part_load_mode,
        zone_min_load_fraction=calc.zone_min_load_fraction,
        auto_node_area_changes=calc.auto_node_area_changes,
        pressure_tol_pa=calc.pressure_tol_pa,
        enthalpy_tol_j_kg=calc.enthalpy_tol_j_kg,
        max_iterations=calc.max_iterations,
    )

    locked_edge_ids = tuple(
        edge.edge_id
        for edge in zone.edges
        if edge.engineering is not None and edge.engineering.lock_diameter
    )
    sizing_request = NetworkSizingInputSI(
        solver_input=solver_input,
        candidates=tuple(candidates),
        locked_edge_ids=locked_edge_ids,
        criteria=calc.criteria_override,
        max_delta_t_sat_budget_k=calc.zone_max_delta_t_sat_k,
        design_pressure_pa=design_pressure_pa,
        allow_double_riser=allow_double_riser,
    )
    result = size_zone_network_si(sizing_request)

    pipe_by_id = result.pipe_by_edge_id()
    double_riser_by_id = {plan.edge_id: plan for plan in result.double_risers}
    locked_set = set(locked_edge_ids)

    updated_edges = []
    for edge in zone.edges:
        if edge.edge_id in locked_set:
            updated_edges.append(edge)
            continue

        selected_pipe = pipe_by_id.get(edge.edge_id, edge.pipe)
        dr_plan = double_riser_by_id.get(edge.edge_id)
        if dr_plan is not None:
            base_eng = (
                edge.engineering if edge.engineering is not None else EdgeEngineeringParamsSI()
            )
            new_eng = replace(
                base_eng,
                riser_mode=RiserConfigurationMode.DOUBLE_RISER,
                auxiliary_riser_pipe=dr_plan.recommendation.auxiliary_riser,
            )
            updated_edges.append(replace(edge, pipe=selected_pipe, engineering=new_eng))
        elif edge.engineering is not None and (
            edge.engineering.riser_mode != RiserConfigurationMode.SINGLE
            or edge.engineering.auxiliary_riser_pipe is not None
        ):
            new_eng = replace(
                edge.engineering,
                riser_mode=RiserConfigurationMode.SINGLE,
                auxiliary_riser_pipe=None,
            )
            updated_edges.append(replace(edge, pipe=selected_pipe, engineering=new_eng))
        else:
            updated_edges.append(replace(edge, pipe=selected_pipe))

    updated_zone = replace(zone, edges=tuple(updated_edges))
    return updated_zone, result