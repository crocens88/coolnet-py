from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from coolnet.catalog.models import (
    ChemicalIncompatibilityError,
    check_material_compatibility,
    normalize_fluid_token,
)
from coolnet.core.hydraulics import HydraulicsError
from coolnet.core.network_balance import (
    BalancedEdgeSI,
    LeafFlowBoundarySI,
    NetworkBalanceError,
)
from coolnet.core.network_diagnostics import (
    NetworkDiagnosticsError,
    ZoneNetworkDiagnosticsResultSI,
    evaluate_zone_network_diagnostics_si,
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
    ValidatedZoneNetworkSI,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.refrigeration_diag import PipelineZone, RefrigerationDiagError
from coolnet.core.thermo import (
    CP,
    FluidMetadata,
    PhaseRegion,
    SaturationReference,
    ThermoError,
    _get_state,
    resolve_fluid,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    InputValidationError,
    ValidationIssue,
    ValidationSeverity,
)
from coolnet.core.valve_sizing import (
    ExpansionBoundaryLeafInputSI,
    LiquidExpansionBoundaryResultSI,
    ValveSizingError,
    evaluate_liquid_expansion_boundaries_si,
)
from coolnet.project.element_params import (
    CompressorDischargeMode,
    CompressorParamsSI,
    CondenserParamsSI,
    ElementParamsError,
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    NodeDeviceKind,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    resolve_evaporator_flow_si,
    resolve_valve_node_zeta_si,
)
from coolnet.project.models import (
    PHASE2_DISABLED_FLUIDS,
    CoolNetProjectSI,
    CoupledCircuitSI,
    ProjectNodeSI,
    ProjectZoneSI,
)

CIRCUIT_MASS_FLOW_TOL_KG_S: Final[float] = 1e-6
CIRCUIT_ENTHALPY_TOL_J_KG: Final[float] = 1.0
CIRCUIT_MAX_ITER: Final[int] = 20

_PHASE2_ALIASES: Final[dict[str, str]] = {
    "CO2": "R744",
    "R744": "R744",
    "NH3": "R717",
    "AMMONIA": "R717",
    "R717": "R717",
}


class CoupledCircuitError(ValueError):
    pass


class CircuitRunStatus(StrEnum):
    SOLVED = "solved"
    NOT_READY = "not_ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class CoupledEvaporatorResultSI:
    evaporator_key: str
    liquid_node_id: str | None
    suction_node_id: str | None
    is_active: bool
    cooling_capacity_w: float
    p_evap_pa: float
    h_liquid_in_j_kg: float
    h_vapor_out_j_kg: float
    mass_flow_kg_s: float


@dataclass(frozen=True, slots=True)
class CoupledCompressorResultSI:
    p_suction_pa: float
    t_suction_k: float
    h_suction_j_kg: float
    p_discharge_pa: float
    t_discharge_k: float
    h_discharge_j_kg: float
    mass_flow_kg_s: float
    power_w: float


@dataclass(frozen=True, slots=True)
class CoupledZoneBundleSI:
    zone_id: str
    validated_network: ValidatedZoneNetworkSI | None = None
    solution: ZoneNetworkSolverResultSI | None = None
    diagnostics: ZoneNetworkDiagnosticsResultSI | None = None
    liquid_expansion: LiquidExpansionBoundaryResultSI | None = None
    issues: tuple[ValidationIssue, ...] = ()
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class CoupledCircuitReportSI:
    circuit_id: str
    circuit_name: str
    fluid_name: str
    status: CircuitRunStatus
    iterations: int = 0
    evaporators: tuple[CoupledEvaporatorResultSI, ...] = ()
    compressor: CoupledCompressorResultSI | None = None
    condenser_heat_rejection_w: float | None = None
    h_condenser_out_j_kg: float | None = None
    liquid_bundle: CoupledZoneBundleSI | None = None
    suction_bundle: CoupledZoneBundleSI | None = None
    discharge_bundle: CoupledZoneBundleSI | None = None
    issues: tuple[ValidationIssue, ...] = ()
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class _ValidatedZoneSlot:
    zone: ProjectZoneSI
    validated: ValidatedZoneNetworkSI


@dataclass(frozen=True, slots=True)
class _EvaporatorSpec:
    evaporator_key: str
    liquid_node_id: str | None
    suction_node_id: str | None
    evap_params: EvaporatorParamsSI | None
    explicit_mass_flow_kg_s: float | None
    min_load_fraction: float
    p_evap_pa: float
    h_vapor_out_j_kg: float
    is_active: bool
    distributor_dp_pa: float


def _make_issue(
    code: str,
    field: str,
    message: str,
    severity: ValidationSeverity = ValidationSeverity.ERROR,
) -> ValidationIssue:
    return ValidationIssue(field=field, code=code, message=message, severity=severity)


def _failed_report(
    circuit: CoupledCircuitSI,
    issues: list[ValidationIssue] | tuple[ValidationIssue, ...],
    *,
    liquid_bundle: CoupledZoneBundleSI | None = None,
    suction_bundle: CoupledZoneBundleSI | None = None,
    discharge_bundle: CoupledZoneBundleSI | None = None,
    iterations: int = 0,
) -> CoupledCircuitReportSI:
    issue_tuple = tuple(issues)
    msg = "; ".join(item.message for item in issue_tuple) if issue_tuple else "Circuit failed."
    return CoupledCircuitReportSI(
        circuit_id=circuit.circuit_id,
        circuit_name=circuit.name,
        fluid_name=circuit.fluid_name,
        status=CircuitRunStatus.FAILED,
        iterations=iterations,
        liquid_bundle=liquid_bundle,
        suction_bundle=suction_bundle,
        discharge_bundle=discharge_bundle,
        issues=issue_tuple,
        error_message=msg,
    )


def _not_ready_report(
    circuit: CoupledCircuitSI,
    issues: list[ValidationIssue] | tuple[ValidationIssue, ...],
    *,
    liquid_bundle: CoupledZoneBundleSI | None = None,
    suction_bundle: CoupledZoneBundleSI | None = None,
    discharge_bundle: CoupledZoneBundleSI | None = None,
) -> CoupledCircuitReportSI:
    issue_tuple = tuple(issues)
    msg = "; ".join(item.message for item in issue_tuple) if issue_tuple else "Circuit not ready."
    return CoupledCircuitReportSI(
        circuit_id=circuit.circuit_id,
        circuit_name=circuit.name,
        fluid_name=circuit.fluid_name,
        status=CircuitRunStatus.NOT_READY,
        liquid_bundle=liquid_bundle,
        suction_bundle=suction_bundle,
        discharge_bundle=discharge_bundle,
        issues=issue_tuple,
        error_message=msg,
    )


def _canonical_phase2_token(fluid_name: str) -> str:
    norm = normalize_fluid_token(fluid_name)
    return _PHASE2_ALIASES.get(norm, norm)


def _compute_valve_zeta_additions(zone: ProjectZoneSI) -> dict[str, float]:
    out_edges: dict[str, list[str]] = {n.node_id: [] for n in zone.nodes}
    in_edges: dict[str, list[str]] = {n.node_id: [] for n in zone.nodes}
    edge_by_id = {e.edge_id: e for e in zone.edges}
    for edge in zone.edges:
        out_edges.setdefault(edge.source_node_id, []).append(edge.edge_id)
        in_edges.setdefault(edge.target_node_id, []).append(edge.edge_id)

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


def _build_zone_network_input(zone: ProjectZoneSI) -> ZoneNetworkInputSI:
    valve_zeta = _compute_valve_zeta_additions(zone)
    nodes = tuple(
        NetworkNodeInputSI(
            node_id=node.node_id,
            role=node.role,
            label=node.label,
            elevation_m=node.elevation_m,
        )
        for node in zone.nodes
    )
    edges = tuple(
        NetworkEdgeInputSI(
            edge_id=edge.edge_id,
            source_node_id=edge.source_node_id,
            target_node_id=edge.target_node_id,
            pipe=edge.pipe,
            length_m=edge.length_m,
            elevation_change_m=edge.elevation_change_m,
            fittings=edge.fittings,
            area_changes=edge.area_changes,
            zeta_extra=edge.zeta_extra + valve_zeta.get(edge.edge_id, 0.0),
            ambient_heat_w=edge.ambient_heat_w,
        )
        for edge in zone.edges
    )
    return ZoneNetworkInputSI(
        zone=zone.zone_type,
        nodes=nodes,
        edges=edges,
        fluid_name=zone.fluid_name,
        secondary_fluid=zone.secondary_fluid,
        archetype_hint=zone.archetype_hint,
    )


def _get_sat_ref(zone: ProjectZoneSI) -> SaturationReference:
    override = zone.calculation.criteria_override
    if override is not None and override.sat_reference is not None:
        return override.sat_reference
    return SaturationReference.DEW


def _check_subcritical_pressure(
    p_pa: float,
    meta: FluidMetadata,
    field: str,
    issues: list[ValidationIssue],
) -> bool:
    if p_pa >= meta.p_crit_pa:
        issues.append(
            _make_issue(
                "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                field,
                f"Pressure {p_pa:.1f} Pa >= critical pressure {meta.p_crit_pa:.1f} Pa.",
            )
        )
        return False
    return True


def _validate_and_prepare_zone(
    project: CoolNetProjectSI,
    zone_id: str | None,
    expected_type: PipelineZone,
    circuit_fluid: str,
) -> tuple[_ValidatedZoneSlot | None, CoupledZoneBundleSI | None, bool, list[ValidationIssue]]:
    if zone_id is None:
        return None, None, False, []
    def _err_ret(
        zid: str, iss: ValidationIssue, not_ready: bool
    ) -> tuple[_ValidatedZoneSlot | None, CoupledZoneBundleSI, bool, list[ValidationIssue]]:
        bundle = CoupledZoneBundleSI(zone_id=zid, issues=(iss,), error_message=iss.message)
        return None, bundle, not_ready, [iss]

    try:
        zone = project.get_zone(zone_id)
    except KeyError:
        iss = _make_issue(
            "MISSING_ZONE",
            f"circuits.{zone_id}",
            f"Zone {zone_id!r} referenced by circuit does not exist.",
        )
        return _err_ret(zone_id, iss, True)

    if zone.zone_type != expected_type:
        iss = _make_issue(
            "ZONE_TYPE_MISMATCH",
            f"zones.{zone.zone_id}.zone_type",
            f"Expected {expected_type.value}, got {zone.zone_type.value}.",
        )
        return _err_ret(zone.zone_id, iss, False)

    if zone.secondary_fluid is not None:
        iss = _make_issue(
            "SECONDARY_FLUID_IN_CIRCUIT",
            f"zones.{zone.zone_id}.secondary_fluid",
            "Secondary fluid is not allowed in a coupled refrigerant circuit.",
        )
        return _err_ret(zone.zone_id, iss, False)

    if zone.fluid_name is None or not zone.fluid_name.strip():
        iss = _make_issue(
            "CIRCUIT_FLUID_MISMATCH",
            f"zones.{zone.zone_id}.fluid_name",
            f"Zone {zone.zone_id!r} has no refrigerant assigned.",
        )
        return _err_ret(zone.zone_id, iss, False)

    if normalize_fluid_token(zone.fluid_name) != normalize_fluid_token(circuit_fluid):
        iss = _make_issue(
            "CIRCUIT_FLUID_MISMATCH",
            f"zones.{zone.zone_id}.fluid_name",
            f"Zone fluid {zone.fluid_name!r} does not match circuit fluid {circuit_fluid!r}.",
        )
        return _err_ret(zone.zone_id, iss, False)

    if len(zone.nodes) < 2 or len(zone.edges) < 1:
        iss = _make_issue(
            "TOPOLOGY_INCOMPLETE",
            f"zones.{zone.zone_id}",
            f"Zone {zone.zone_id!r} requires at least 2 nodes and 1 edge.",
        )
        return _err_ret(zone.zone_id, iss, True)

    chem_issues: list[ValidationIssue] = []
    for edge in zone.edges:
        try:
            check_material_compatibility(
                edge.pipe.incompatible_fluids,
                circuit_fluid,
                material_name=edge.pipe.material_name,
            )
        except ChemicalIncompatibilityError as exc:
            chem_issues.append(
                _make_issue(
                    "chemical_incompatibility",
                    f"zones.{zone.zone_id}.edges.{edge.edge_id}",
                    str(exc),
                )
            )
    if chem_issues:
        msg = "; ".join(i.message for i in chem_issues)
        return (
            None,
            CoupledZoneBundleSI(zone_id=zone.zone_id, issues=tuple(chem_issues), error_message=msg),
            False,
            chem_issues,
        )

    try:
        net_input = _build_zone_network_input(zone)
        validated = validate_zone_network_si(net_input)
    except (NetworkTopologyError, ElementParamsError, HydraulicsError, InputValidationError) as exc:
        iss = _make_issue("TOPOLOGY_INVALID", f"zones.{zone.zone_id}", str(exc))
        return (
            None,
            CoupledZoneBundleSI(zone_id=zone.zone_id, issues=(iss,), error_message=str(exc)),
            True,
            [iss],
        )

    return _ValidatedZoneSlot(zone=zone, validated=validated), None, False, []


def _apply_simultaneity_to_solution(
    zone: ProjectZoneSI,
    validated: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    simultaneity_factor: float,
) -> ZoneNetworkSolverResultSI:
    bal = solution.balance
    leaf_id_set = set(validated.leaf_node_ids)
    leaf_flows = [
        b_node.nominal_mass_flow_kg_s
        for b_node in bal.nodes
        if b_node.node_id in leaf_id_set
        and b_node.nominal_mass_flow_kg_s > MASS_FLOW_ZERO_THRESHOLD_KG_S
    ]

    n_active = len(leaf_flows)
    sum_flow = sum(leaf_flows)
    max_flow = max(leaf_flows) if leaf_flows else 0.0
    target_root_flow = compute_diversified_edge_flow_si(
        sum_flow,
        max_flow,
        n_active,
        simultaneity_factor,
    )
    scale = (target_root_flow / sum_flow) if sum_flow > MASS_FLOW_ZERO_THRESHOLD_KG_S else 1.0

    new_bal_edges: list[BalancedEdgeSI] = []
    for b_edge in bal.edges:
        v_edge = validated.get_edge(b_edge.edge_id)
        is_root_connected = (
            v_edge.source_node_id == validated.root_node_id
            or v_edge.target_node_id == validated.root_node_id
        )
        m_div = (
            target_root_flow
            if is_root_connected and b_edge.nominal_mass_flow_kg_s > MASS_FLOW_ZERO_THRESHOLD_KG_S
            else b_edge.nominal_mass_flow_kg_s * scale
        )
        is_act = m_div > MASS_FLOW_ZERO_THRESHOLD_KG_S
        h_out = (
            b_edge.inlet_enthalpy_j_kg + v_edge.ambient_heat_w / m_div
            if is_act
            else b_edge.inlet_enthalpy_j_kg
        )
        min_flow = min(b_edge.min_mass_flow_kg_s, m_div)
        eff_frac = (min_flow / m_div) if is_act else 1.0
        new_bal_edges.append(
            replace(
                b_edge,
                nominal_mass_flow_kg_s=m_div,
                min_mass_flow_kg_s=min_flow,
                effective_min_load_fraction=eff_frac,
                is_active=is_act,
                outlet_enthalpy_j_kg=h_out,
            )
        )

    new_bal_nodes = tuple(
        replace(
            b_node,
            nominal_mass_flow_kg_s=target_root_flow,
            min_mass_flow_kg_s=min(b_node.min_mass_flow_kg_s, target_root_flow),
            is_active=target_root_flow > MASS_FLOW_ZERO_THRESHOLD_KG_S,
        )
        if b_node.node_id == validated.root_node_id
        else b_node
        for b_node in bal.nodes
    )

    new_bal = replace(
        bal,
        nodes=new_bal_nodes,
        edges=tuple(new_bal_edges),
        total_nominal_mass_flow_kg_s=target_root_flow,
        total_min_mass_flow_kg_s=min(bal.total_min_mass_flow_kg_s, target_root_flow),
    )

    bal_edge_map = {e.edge_id: e for e in new_bal.edges}
    new_solved_edges: list[SolvedNetworkEdgeSI] = []
    for s_edge in solution.edges:
        be = bal_edge_map[s_edge.edge_id]
        new_solved_edges.append(
            replace(
                s_edge,
                nominal_mass_flow_kg_s=be.nominal_mass_flow_kg_s,
                min_mass_flow_kg_s=be.min_mass_flow_kg_s,
                effective_min_load_fraction=be.effective_min_load_fraction,
                is_active=be.is_active,
            )
        )

    new_solved_nodes: list[SolvedNetworkNodeSI] = []
    for s_node in solution.nodes:
        if s_node.node_id == validated.root_node_id:
            new_solved_nodes.append(
                replace(
                    s_node,
                    nominal_mass_flow_kg_s=target_root_flow,
                    is_active=target_root_flow > MASS_FLOW_ZERO_THRESHOLD_KG_S,
                )
            )
        else:
            new_solved_nodes.append(s_node)

    return replace(
        solution,
        balance=new_bal,
        nodes=tuple(new_solved_nodes),
        edges=tuple(new_solved_edges),
    )


def _pair_evaporators(
    circuit: CoupledCircuitSI,
    liq_slot: _ValidatedZoneSlot | None,
    suc_slot: _ValidatedZoneSlot | None,
) -> tuple[list[tuple[str, str | None, str | None]], list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    liq_leaves = set(liq_slot.validated.leaf_node_ids) if liq_slot is not None else set()
    suc_leaves = set(suc_slot.validated.leaf_node_ids) if suc_slot is not None else set()
    liq_nodes = {n.node_id: n for n in liq_slot.zone.nodes} if liq_slot is not None else {}
    suc_nodes = {n.node_id: n for n in suc_slot.zone.nodes} if suc_slot is not None else {}

    def _node_evap_key(node: ProjectNodeSI | None) -> str | None:
        if (
            node is not None
            and node.engineering is not None
            and node.engineering.evaporator is not None
            and node.engineering.evaporator.evaporator_key is not None
        ):
            k = node.engineering.evaporator.evaporator_key.strip()
            return k if k else None
        return None

    if circuit.evaporator_links:
        seen_keys: set[str] = set()
        seen_liq: set[str] = set()
        seen_suc: set[str] = set()
        pairs: list[tuple[str, str | None, str | None]] = []

        for idx, link in enumerate(circuit.evaporator_links):
            key = link.evaporator_key.strip()
            if key in seen_keys:
                issues.append(
                    _make_issue(
                        "DUPLICATE_EVAPORATOR_KEY",
                        f"circuits.evaporator_links[{idx}].evaporator_key",
                        f"Duplicate evaporator_key {key!r} in circuit links.",
                    )
                )
            seen_keys.add(key)

            if liq_slot is not None:
                if link.liquid_node_id not in liq_leaves or link.liquid_node_id in seen_liq:
                    issues.append(
                        _make_issue(
                            "UNPAIRED_EVAPORATOR",
                            f"circuits.evaporator_links[{idx}].liquid_node_id",
                            f"Liquid leaf {link.liquid_node_id!r} is missing or duplicated.",
                        )
                    )
                else:
                    seen_liq.add(link.liquid_node_id)
                    lk_node = _node_evap_key(liq_nodes.get(link.liquid_node_id))
                    if lk_node is not None and lk_node != key:
                        issues.append(
                            _make_issue(
                                "EVAPORATOR_KEY_MISMATCH",
                                f"zones.{liq_slot.zone.zone_id}.nodes.{link.liquid_node_id}",
                                f"Node evaporator_key {lk_node!r} != link key {key!r}.",
                            )
                        )

            if suc_slot is not None:
                if link.suction_node_id not in suc_leaves or link.suction_node_id in seen_suc:
                    issues.append(
                        _make_issue(
                            "UNPAIRED_EVAPORATOR",
                            f"circuits.evaporator_links[{idx}].suction_node_id",
                            f"Suction leaf {link.suction_node_id!r} is missing or duplicated.",
                        )
                    )
                else:
                    seen_suc.add(link.suction_node_id)
                    sk_node = _node_evap_key(suc_nodes.get(link.suction_node_id))
                    if sk_node is not None and sk_node != key:
                        issues.append(
                            _make_issue(
                                "EVAPORATOR_KEY_MISMATCH",
                                f"zones.{suc_slot.zone.zone_id}.nodes.{link.suction_node_id}",
                                f"Node evaporator_key {sk_node!r} != link key {key!r}.",
                            )
                        )

            pairs.append(
                (
                    key,
                    link.liquid_node_id if liq_slot is not None else None,
                    link.suction_node_id if suc_slot is not None else None,
                )
            )

        if liq_slot is not None and seen_liq != liq_leaves:
            missing_l = sorted(liq_leaves - seen_liq)
            issues.append(
                _make_issue(
                    "UNPAIRED_EVAPORATOR",
                    f"zones.{liq_slot.zone.zone_id}.leaves",
                    f"Unpaired liquid leaves: {missing_l}.",
                )
            )
        if suc_slot is not None and seen_suc != suc_leaves:
            missing_s = sorted(suc_leaves - seen_suc)
            issues.append(
                _make_issue(
                    "UNPAIRED_EVAPORATOR",
                    f"zones.{suc_slot.zone.zone_id}.leaves",
                    f"Unpaired suction leaves: {missing_s}.",
                )
            )
        return pairs, issues

    # Fallback pairing by evaporator_key on leaf evaporator cards
    if liq_slot is not None and suc_slot is not None:
        liq_by_key: dict[str, str] = {}
        for lid in liq_slot.validated.leaf_node_ids:
            k = _node_evap_key(liq_nodes.get(lid))
            if k is None:
                issues.append(
                    _make_issue(
                        "UNPAIRED_EVAPORATOR",
                        f"zones.{liq_slot.zone.zone_id}.nodes.{lid}",
                        f"Liquid leaf {lid!r} has no evaporator_key for fallback pairing.",
                    )
                )
            elif k in liq_by_key:
                issues.append(
                    _make_issue(
                        "DUPLICATE_EVAPORATOR_KEY",
                        f"zones.{liq_slot.zone.zone_id}.nodes.{lid}",
                        f"Duplicate evaporator_key {k!r} in liquid zone.",
                    )
                )
            else:
                liq_by_key[k] = lid

        suc_by_key: dict[str, str] = {}
        for sid in suc_slot.validated.leaf_node_ids:
            k = _node_evap_key(suc_nodes.get(sid))
            if k is None:
                issues.append(
                    _make_issue(
                        "UNPAIRED_EVAPORATOR",
                        f"zones.{suc_slot.zone.zone_id}.nodes.{sid}",
                        f"Suction leaf {sid!r} has no evaporator_key for fallback pairing.",
                    )
                )
            elif k in suc_by_key:
                issues.append(
                    _make_issue(
                        "DUPLICATE_EVAPORATOR_KEY",
                        f"zones.{suc_slot.zone.zone_id}.nodes.{sid}",
                        f"Duplicate evaporator_key {k!r} in suction zone.",
                    )
                )
            else:
                suc_by_key[k] = sid

        if set(liq_by_key.keys()) != set(suc_by_key.keys()):
            issues.append(
                _make_issue(
                    "UNPAIRED_EVAPORATOR",
                    f"circuits.{circuit.circuit_id}.evaporator_links",
                    "Liquid and suction evaporator_key sets do not match 1-to-1.",
                )
            )
            return [], issues

        pairs = [
            (k, liq_by_key[k], suc_by_key[k])
            for k in sorted(liq_by_key.keys())
        ]
        return pairs, issues

    active_slot = suc_slot if suc_slot is not None else liq_slot
    if active_slot is None:
        return [], issues

    pairs = []
    seen_single: set[str] = set()
    for idx, nid in enumerate(active_slot.validated.leaf_node_ids):
        k = _node_evap_key(
            (suc_nodes if suc_slot is not None else liq_nodes).get(nid)
        ) or f"evap_{idx + 1}"
        if k in seen_single:
            issues.append(
                _make_issue(
                    "DUPLICATE_EVAPORATOR_KEY",
                    f"zones.{active_slot.zone.zone_id}.nodes.{nid}",
                    f"Duplicate evaporator_key {k!r}.",
                )
            )
        seen_single.add(k)
        pairs.append(
            (
                k,
                nid if liq_slot is not None else None,
                nid if suc_slot is not None else None,
            )
        )
    return pairs, issues


def _resolve_condenser_outlet_state(
    fluid_name: str,
    meta: FluidMetadata,
    dis_slot: _ValidatedZoneSlot | None,
    liq_slot: _ValidatedZoneSlot | None,
    issues: list[ValidationIssue],
) -> tuple[float, float] | None:
    sat_ref = (
        _get_sat_ref(dis_slot.zone)
        if dis_slot is not None
        else (_get_sat_ref(liq_slot.zone) if liq_slot is not None else SaturationReference.DEW)
    )

    cond_params: CondenserParamsSI | None = None
    if dis_slot is not None:
        for node in dis_slot.zone.nodes:
            if (
                node.engineering is not None
                and node.engineering.device_kind == NodeDeviceKind.CONDENSER
                and node.engineering.condenser is not None
            ):
                cond_params = node.engineering.condenser
                break

    if cond_params is not None:
        if cond_params.is_transcritical_gas_cooler:
            issues.append(
                _make_issue(
                    "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                    "condenser.is_transcritical_gas_cooler",
                    "Transcritical gas cooler is not supported in subcritical circuit solver.",
                )
            )
            return None
        try:
            if cond_params.p_high_pa is not None:
                p_high = cond_params.p_high_pa
            elif cond_params.t_cond_sat_k is not None:
                sat = saturation_from_temperature_si(fluid_name, cond_params.t_cond_sat_k, sat_ref)
                p_high = sat.p_sat_pa
            else:
                issues.append(
                    _make_issue(
                        "MISSING_HIGH_PRESSURE",
                        "condenser",
                        "Condenser requires p_high_pa or t_cond_sat_k.",
                    )
                )
                return None

            if not _check_subcritical_pressure(p_high, meta, "condenser.p_high_pa", issues):
                return None

            st_out = state_from_p_subcooling_si(fluid_name, p_high, cond_params.subcooling_k)
            if st_out.phase == PhaseRegion.SUPERCRITICAL:
                issues.append(
                    _make_issue(
                        "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                        "condenser.p_high_pa",
                        "Condenser outlet state is supercritical.",
                    )
                )
                return None
            return p_high, st_out.h_j_kg
        except ThermoError as exc:
            issues.append(_make_issue("THERMO_ERROR", "condenser", str(exc)))
            return None

    # Fallback when discharge_zone has no condenser card or only liquid+suction zones exist
    if liq_slot is not None:
        l_zone = liq_slot.zone
        l_eng = l_zone.engineering if l_zone.engineering is not None else ZoneEngineeringParamsSI()
        l_calc = l_zone.calculation
        try:
            p_high: float | None = l_calc.root_pressure_pa
            if p_high is None:
                p_high = l_eng.liquid_supply_p_high_pa
            if p_high is None and l_eng.liquid_supply_t_cond_sat_k is not None:
                sat = saturation_from_temperature_si(
                    fluid_name, l_eng.liquid_supply_t_cond_sat_k, _get_sat_ref(l_zone)
                )
                p_high = sat.p_sat_pa
            if p_high is None:
                issues.append(
                    _make_issue(
                        "MISSING_HIGH_PRESSURE",
                        f"zones.{l_zone.zone_id}",
                        "Liquid zone lacks high-side pressure or condensation temperature.",
                    )
                )
                return None

            if not _check_subcritical_pressure(
                p_high, meta, f"zones.{l_zone.zone_id}.p_high_pa", issues
            ):
                return None

            l_root_tb = getattr(l_calc, "root_thermal_spec", getattr(l_calc, "root_thermal", None))
            if l_root_tb is not None:
                tb = l_root_tb
                if tb.enthalpy_j_kg is not None:
                    st_out = state_from_ph_si(fluid_name, p_high, tb.enthalpy_j_kg)
                elif tb.subcooling_k is not None:
                    st_out = state_from_p_subcooling_si(fluid_name, p_high, tb.subcooling_k)
                elif tb.temperature_k is not None:
                    st_out = state_from_pt_si(fluid_name, p_high, tb.temperature_k)
                else:
                    st_out = state_from_p_subcooling_si(
                        fluid_name, p_high, l_eng.liquid_supply_subcooling_k or 0.0
                    )
            elif l_eng.liquid_supply_t_k is not None:
                st_out = state_from_pt_si(fluid_name, p_high, l_eng.liquid_supply_t_k)
            else:
                sc = (
                    l_eng.liquid_supply_subcooling_k
                    if l_eng.liquid_supply_subcooling_k is not None
                    else 0.0
                )
                st_out = state_from_p_subcooling_si(fluid_name, p_high, sc)

            if st_out.phase == PhaseRegion.SUPERCRITICAL:
                issues.append(
                    _make_issue(
                        "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                        f"zones.{l_zone.zone_id}",
                        "Liquid supply state is supercritical.",
                    )
                )
                return None
            return p_high, st_out.h_j_kg
        except ThermoError as exc:
            issues.append(_make_issue("THERMO_ERROR", f"zones.{l_zone.zone_id}", str(exc)))
            return None

    issues.append(
        _make_issue(
            "MISSING_HIGH_PRESSURE",
            f"circuits.{liq_slot.zone.zone_id if liq_slot else 'circuit'}",
            "Cannot determine condenser outlet pressure and enthalpy.",
        )
    )
    return None


def _build_evaporator_specs(
    fluid_name: str,
    meta: FluidMetadata,
    pairs: list[tuple[str, str | None, str | None]],
    liq_slot: _ValidatedZoneSlot | None,
    suc_slot: _ValidatedZoneSlot | None,
    issues: list[ValidationIssue],
) -> list[_EvaporatorSpec]:
    liq_nodes = {n.node_id: n for n in liq_slot.zone.nodes} if liq_slot is not None else {}
    suc_nodes = {n.node_id: n for n in suc_slot.zone.nodes} if suc_slot is not None else {}
    liq_lf_map = (
        {lf.node_id: lf for lf in liq_slot.zone.calculation.leaf_flows}
        if liq_slot is not None
        else {}
    )
    suc_lf_map = (
        {lf.node_id: lf for lf in suc_slot.zone.calculation.leaf_flows}
        if suc_slot is not None
        else {}
    )
    suc_tb_map = (
        {tb.node_id: tb for tb in suc_slot.zone.calculation.leaf_thermal_specs}
        if suc_slot is not None
        else {}
    )

    ref_zone = suc_slot.zone if suc_slot is not None else (liq_slot.zone if liq_slot else None)
    sat_ref = _get_sat_ref(ref_zone) if ref_zone is not None else SaturationReference.DEW
    z_eng = (
        ref_zone.engineering
        if ref_zone is not None and ref_zone.engineering is not None
        else ZoneEngineeringParamsSI()
    )
    fallback_p = (
        suc_slot.zone.calculation.root_pressure_pa
        if suc_slot is not None and suc_slot.zone.calculation.root_pressure_pa is not None
        else 300_000.0
    )

    specs: list[_EvaporatorSpec] = []
    for key, lid, sid in pairs:
        s_node = suc_nodes.get(sid) if sid is not None else None
        l_node = liq_nodes.get(lid) if lid is not None else None

        evap_card: EvaporatorParamsSI | None = None
        for cand in (s_node, l_node):
            if (
                cand is not None
                and cand.engineering is not None
                and cand.engineering.device_kind == NodeDeviceKind.EVAPORATOR
                and cand.engineering.evaporator is not None
            ):
                evap_card = cand.engineering.evaporator
                break

        lf_explicit: LeafFlowBoundarySI | None = None
        if sid is not None and sid in suc_lf_map:
            lf_explicit = suc_lf_map[sid]
        elif lid is not None and lid in liq_lf_map:
            lf_explicit = liq_lf_map[lid]

        if evap_card is not None:
            try:
                resolved = resolve_evaporator_flow_si(
                    evap_card,
                    z_eng,
                    fluid_name=fluid_name,
                    secondary_fluid=None,
                    sat_ref=sat_ref,
                    fallback_p_pa=fallback_p,
                )
            except (ElementParamsError, ThermoError) as exc:
                issues.append(_make_issue("EVAPORATOR_PARAM_ERROR", f"evaporator.{key}", str(exc)))
                continue

            if not _check_subcritical_pressure(
                resolved.p_evap_pa, meta, f"evaporator.{key}.p_evap_pa", issues
            ):
                continue

            is_act = evap_card.is_enabled and (
                evap_card.capacity_mode != EvaporatorCapacityMode.COOLING_POWER
                or evap_card.cooling_capacity_w > 0.0
            )
            if evap_card.capacity_mode == EvaporatorCapacityMode.DIRECT_MASS_FLOW:
                explicit_flow = resolved.mass_flow_kg_s if is_act else 0.0
            elif evap_card.capacity_mode == EvaporatorCapacityMode.SECONDARY_VOLUME_FLOW:
                explicit_flow = resolved.mass_flow_kg_s if is_act else 0.0
            else:
                explicit_flow = 0.0 if not is_act else None

            specs.append(
                _EvaporatorSpec(
                    evaporator_key=key,
                    liquid_node_id=lid,
                    suction_node_id=sid,
                    evap_params=evap_card,
                    explicit_mass_flow_kg_s=explicit_flow,
                    min_load_fraction=resolved.min_load_fraction,
                    p_evap_pa=resolved.p_evap_pa,
                    h_vapor_out_j_kg=resolved.outlet_enthalpy_j_kg,
                    is_active=is_act,
                    distributor_dp_pa=evap_card.distributor_dp_pa,
                )
            )
        else:
            p_ev = fallback_p
            if not _check_subcritical_pressure(
                p_ev, meta, f"evaporator.{key}.p_evap_pa", issues
            ):
                continue
            m_flow = lf_explicit.nominal_mass_flow_kg_s if lf_explicit is not None else 0.0
            min_lf = lf_explicit.min_load_fraction if lf_explicit is not None else 1.0
            h_vap: float | None = (
                lf_explicit.inlet_enthalpy_j_kg if lf_explicit is not None else None
            )
            if h_vap is None and sid is not None and sid in suc_tb_map:
                tb_item = suc_tb_map[sid]
                tb = getattr(tb_item, "boundary", getattr(tb_item, "thermal", None))
                try:
                    if tb is None:
                        pass
                    if tb.enthalpy_j_kg is not None:
                        h_vap = tb.enthalpy_j_kg
                    elif tb.superheat_k is not None:
                        h_vap = state_from_p_superheat_si(fluid_name, p_ev, tb.superheat_k).h_j_kg
                    elif tb.temperature_k is not None:
                        h_vap = state_from_pt_si(fluid_name, p_ev, tb.temperature_k).h_j_kg
                except ThermoError as exc:
                    issues.append(_make_issue("THERMO_ERROR", f"evaporator.{key}", str(exc)))
                    continue
            if h_vap is None:
                try:
                    h_vap = state_from_p_superheat_si(fluid_name, p_ev, 5.0).h_j_kg
                except ThermoError as exc:
                    issues.append(_make_issue("THERMO_ERROR", f"evaporator.{key}", str(exc)))
                    continue

            specs.append(
                _EvaporatorSpec(
                    evaporator_key=key,
                    liquid_node_id=lid,
                    suction_node_id=sid,
                    evap_params=None,
                    explicit_mass_flow_kg_s=m_flow,
                    min_load_fraction=min_lf,
                    p_evap_pa=p_ev,
                    h_vapor_out_j_kg=h_vap,
                    is_active=m_flow > MASS_FLOW_ZERO_THRESHOLD_KG_S,
                    distributor_dp_pa=0.0,
                )
            )
    return specs


def _solve_liquid_evaporator_loop(
    fluid_name: str,
    meta: FluidMetadata,
    p_cond_pa: float,
    h_cond_out_j_kg: float,
    liq_slot: _ValidatedZoneSlot | None,
    specs: list[_EvaporatorSpec],
) -> tuple[
    list[float],
    list[float],
    list[float],
    int,
    CoupledZoneBundleSI | None,
    list[ValidationIssue],
]:
    issues: list[ValidationIssue] = []
    n_evap = len(specs)
    h_liq_in = [h_cond_out_j_kg for _ in range(n_evap)]
    m_flows = [0.0 for _ in range(n_evap)]
    q_cools = [0.0 for _ in range(n_evap)]

    liq_solution: ZoneNetworkSolverResultSI | None = None
    liq_diagnostics: ZoneNetworkDiagnosticsResultSI | None = None
    liq_expansion: LiquidExpansionBoundaryResultSI | None = None
    iterations = 0
    converged = False

    for k in range(1, CIRCUIT_MAX_ITER + 1):
        iterations = k
        new_m_flows: list[float] = []
        new_q_cools: list[float] = []

        for idx, spec in enumerate(specs):
            h_in = h_liq_in[idx]
            dh = spec.h_vapor_out_j_kg - h_in
            if spec.is_active and dh <= 0.0:
                issues.append(
                    _make_issue(
                        "LOSS_OF_REFRIGERATION_EFFECT",
                        f"evaporator.{spec.evaporator_key}",
                        f"Vapor outlet enthalpy ({spec.h_vapor_out_j_kg:.1f} J/kg) <= "
                        f"liquid inlet enthalpy ({h_in:.1f} J/kg).",
                    )
                )
                bundle = (
                    CoupledZoneBundleSI(
                        zone_id=liq_slot.zone.zone_id,
                        validated_network=liq_slot.validated,
                        solution=liq_solution,
                        issues=tuple(issues),
                        error_message=issues[0].message,
                    )
                    if liq_slot is not None
                    else None
                )
                return m_flows, h_liq_in, q_cools, iterations, bundle, issues

            if not spec.is_active:
                m_k = 0.0
                q_k = 0.0
            elif spec.explicit_mass_flow_kg_s is not None:
                m_k = spec.explicit_mass_flow_kg_s
                q_k = m_k * dh
            else:
                assert spec.evap_params is not None
                q_k = spec.evap_params.cooling_capacity_w
                m_k = (q_k / dh) if q_k > 0.0 else 0.0

            new_m_flows.append(m_k)
            new_q_cools.append(q_k)

        new_h_liq_in = list(h_liq_in)
        if liq_slot is not None:
            l_zone = liq_slot.zone
            l_calc = l_zone.calculation
            leaf_flow_map: dict[str, tuple[float, float]] = {}
            for idx, spec in enumerate(specs):
                if spec.liquid_node_id is not None:
                    leaf_flow_map[spec.liquid_node_id] = (
                        new_m_flows[idx],
                        spec.min_load_fraction,
                    )
            leaf_boundaries = tuple(
                LeafFlowBoundarySI(
                    node_id=lid,
                    nominal_mass_flow_kg_s=leaf_flow_map.get(lid, (0.0, 1.0))[0],
                    min_load_fraction=leaf_flow_map.get(lid, (0.0, 1.0))[1],
                )
                for lid in liq_slot.validated.leaf_node_ids
            )
            p_mode = l_calc.pressure_mode
            if p_mode not in (
                NetworkPressureMode.DIVERGING_KNOWN_ROOT,
                NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            ):
                p_mode = NetworkPressureMode.DIVERGING_KNOWN_ROOT

            root_p = (
                p_cond_pa
                if p_mode == NetworkPressureMode.DIVERGING_KNOWN_ROOT
                else l_calc.root_pressure_pa
            )
            root_tb = ThermalBoundarySpecSI(enthalpy_j_kg=h_cond_out_j_kg)

            solver_req = ZoneNetworkSolverInputSI(
                network=liq_slot.validated,
                pressure_mode=p_mode,
                root_pressure_pa=root_p,
                root_thermal=root_tb,
                leaf_flows=leaf_boundaries,
                leaf_thermal_specs=l_calc.leaf_thermal_specs,
                leaf_pressure_limits=l_calc.leaf_pressure_limits,
                root_check_mass_flow_kg_s=l_calc.root_check_mass_flow_kg_s,
                part_load_mode=l_calc.part_load_mode,
                zone_min_load_fraction=l_calc.zone_min_load_fraction,
                auto_node_area_changes=l_calc.auto_node_area_changes,
                pressure_tol_pa=l_calc.pressure_tol_pa,
                enthalpy_tol_j_kg=l_calc.enthalpy_tol_j_kg,
                max_iterations=l_calc.max_iterations,
            )
            try:
                liq_solution = solve_zone_network_si(solver_req)
                if (
                    l_zone.engineering is not None
                    and l_zone.engineering.simultaneity_factor < 1.0
                ):
                    liq_solution = _apply_simultaneity_to_solution(
                        l_zone,
                        liq_slot.validated,
                        liq_solution,
                        l_zone.engineering.simultaneity_factor,
                    )
            except (
                NetworkSolverError,
                NetworkBalanceError,
                HydraulicsError,
                ThermoError,
                InputValidationError,
            ) as exc:
                iss = _make_issue("LIQUID_SOLVER_FAILED", f"zones.{l_zone.zone_id}", str(exc))
                issues.append(iss)
                bundle = CoupledZoneBundleSI(
                    zone_id=l_zone.zone_id,
                    validated_network=liq_slot.validated,
                    issues=tuple(issues),
                    error_message=str(exc),
                )
                return new_m_flows, new_h_liq_in, new_q_cools, iterations, bundle, issues

            solved_node_map = {n.node_id: n for n in liq_solution.nodes}
            for idx, spec in enumerate(specs):
                if spec.liquid_node_id is not None and spec.liquid_node_id in solved_node_map:
                    sn = solved_node_map[spec.liquid_node_id]
                    node_field = f"zones.{l_zone.zone_id}.nodes.{spec.liquid_node_id}.p_abs_pa"
                    is_super = sn.phase == PhaseRegion.SUPERCRITICAL
                    if is_super:
                        issues.append(
                            _make_issue(
                                "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                                node_field,
                                f"Liquid node {spec.liquid_node_id!r} is supercritical.",
                            )
                        )
                    if is_super or not _check_subcritical_pressure(
                        sn.p_abs_pa,
                        meta,
                        node_field,
                        issues,
                    ):
                        bundle = CoupledZoneBundleSI(
                            zone_id=l_zone.zone_id,
                            validated_network=liq_slot.validated,
                            solution=liq_solution,
                            issues=tuple(issues),
                            error_message=issues[-1].message,
                        )
                        return new_m_flows, new_h_liq_in, new_q_cools, iterations, bundle, issues
                    new_h_liq_in[idx] = sn.h_j_kg

        max_dm = max((abs(a - b) for a, b in zip(new_m_flows, m_flows, strict=True)), default=0.0)
        max_dh = max((abs(a - b) for a, b in zip(new_h_liq_in, h_liq_in, strict=True)), default=0.0)

        m_flows = new_m_flows
        h_liq_in = new_h_liq_in
        q_cools = new_q_cools

        if max_dm <= CIRCUIT_MASS_FLOW_TOL_KG_S and max_dh <= CIRCUIT_ENTHALPY_TOL_J_KG:
            converged = True
            break

    if not converged:
        iss = _make_issue(
            "CIRCUIT_CONVERGENCE_FAILED",
            "circuit.loop",
            f"Liquid-evaporator loop did not converge within {CIRCUIT_MAX_ITER} iterations.",
        )
        issues.append(iss)
        bundle = (
            CoupledZoneBundleSI(
                zone_id=liq_slot.zone.zone_id,
                validated_network=liq_slot.validated,
                solution=liq_solution,
                issues=tuple(issues),
                error_message=iss.message,
            )
            if liq_slot is not None
            else None
        )
        return m_flows, h_liq_in, q_cools, iterations, bundle, issues

    liq_bundle: CoupledZoneBundleSI | None = None
    if liq_slot is not None and liq_solution is not None:
        l_zone = liq_slot.zone
        l_calc = l_zone.calculation
        l_eng = l_zone.engineering if l_zone.engineering is not None else ZoneEngineeringParamsSI()
        try:
            liq_diagnostics = evaluate_zone_network_diagnostics_si(
                network=liq_slot.validated,
                solution=liq_solution,
                criteria=l_calc.criteria_override,
                zone_max_delta_t_sat_k=l_calc.zone_max_delta_t_sat_k,
            )
        except (NetworkDiagnosticsError, RefrigerationDiagError, ThermoError) as exc:
            iss = _make_issue("LIQUID_DIAGNOSTICS_FAILED", f"zones.{l_zone.zone_id}", str(exc))
            issues.append(iss)
            liq_bundle = CoupledZoneBundleSI(
                zone_id=l_zone.zone_id,
                validated_network=liq_slot.validated,
                solution=liq_solution,
                issues=tuple(issues),
                error_message=str(exc),
            )
            return m_flows, h_liq_in, q_cools, iterations, liq_bundle, issues

        exp_specs = tuple(
            ExpansionBoundaryLeafInputSI(
                leaf_node_id=spec.liquid_node_id,
                p_evap_pa=spec.p_evap_pa,
                cooling_capacity_w=q_cools[idx],
                distributor_dp_pa=spec.distributor_dp_pa,
            )
            for idx, spec in enumerate(specs)
            if spec.liquid_node_id is not None
        )
        if exp_specs:
            try:
                liq_expansion = evaluate_liquid_expansion_boundaries_si(
                    network=liq_slot.validated,
                    solution=liq_solution,
                    diagnostics=liq_diagnostics,
                    leaf_specs=exp_specs,
                    min_exp_dp_pa=l_eng.min_expansion_dp_pa,
                )
            except (ValveSizingError, InputValidationError, ThermoError) as exc:
                iss = _make_issue(
                    "LIQUID_EXPANSION_FAILED", f"zones.{l_zone.zone_id}", str(exc)
                )
                issues.append(iss)
                liq_bundle = CoupledZoneBundleSI(
                    zone_id=l_zone.zone_id,
                    validated_network=liq_slot.validated,
                    solution=liq_solution,
                    diagnostics=liq_diagnostics,
                    issues=tuple(issues),
                    error_message=str(exc),
                )
                return m_flows, h_liq_in, q_cools, iterations, liq_bundle, issues

        liq_bundle = CoupledZoneBundleSI(
            zone_id=l_zone.zone_id,
            validated_network=liq_slot.validated,
            solution=liq_solution,
            diagnostics=liq_diagnostics,
            liquid_expansion=liq_expansion,
        )

    return m_flows, h_liq_in, q_cools, iterations, liq_bundle, issues


def _solve_suction_zone(
    fluid_name: str,
    meta: FluidMetadata,
    suc_slot: _ValidatedZoneSlot,
    specs: list[_EvaporatorSpec],
    m_flows: list[float],
) -> tuple[CoupledZoneBundleSI, float, list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    s_zone = suc_slot.zone
    s_calc = s_zone.calculation
    s_eng = s_zone.engineering if s_zone.engineering is not None else ZoneEngineeringParamsSI()

    by_suc_id: dict[str, tuple[float, float, float]] = {}
    for idx, spec in enumerate(specs):
        if spec.suction_node_id is not None:
            by_suc_id[spec.suction_node_id] = (
                m_flows[idx],
                spec.min_load_fraction,
                spec.h_vapor_out_j_kg,
            )

    leaf_flows = tuple(
        LeafFlowBoundarySI(
            node_id=sid,
            nominal_mass_flow_kg_s=by_suc_id.get(sid, (0.0, 1.0, 0.0))[0],
            min_load_fraction=by_suc_id.get(sid, (0.0, 1.0, 0.0))[1],
            inlet_enthalpy_j_kg=(
                by_suc_id[sid][2] if sid in by_suc_id else None
            ),
        )
        for sid in suc_slot.validated.leaf_node_ids
    )
    leaf_thermals = tuple(
        LeafThermalBoundarySI(
            sid,
            ThermalBoundarySpecSI(enthalpy_j_kg=by_suc_id[sid][2]),
        )
        for sid in suc_slot.validated.leaf_node_ids
        if sid in by_suc_id
    )

    p_mode = s_calc.pressure_mode
    if p_mode not in (
        NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
    ):
        p_mode = NetworkPressureMode.CONVERGING_KNOWN_ROOT

    root_p = s_calc.root_pressure_pa
    if p_mode == NetworkPressureMode.CONVERGING_KNOWN_ROOT and root_p is None:
        active_p = [spec.p_evap_pa for spec in specs if spec.is_active]
        root_p = min(active_p) if active_p else 300_000.0

    s_root_tb = getattr(s_calc, "root_thermal_spec", getattr(s_calc, "root_thermal", None))
    solver_req = ZoneNetworkSolverInputSI(
        network=suc_slot.validated,
        pressure_mode=p_mode,
        root_pressure_pa=root_p,
        root_thermal=s_root_tb,
        leaf_flows=leaf_flows,
        leaf_thermal_specs=leaf_thermals,
        leaf_pressure_limits=s_calc.leaf_pressure_limits,
        root_check_mass_flow_kg_s=s_calc.root_check_mass_flow_kg_s,
        part_load_mode=s_calc.part_load_mode,
        zone_min_load_fraction=s_calc.zone_min_load_fraction,
        auto_node_area_changes=s_calc.auto_node_area_changes,
        pressure_tol_pa=s_calc.pressure_tol_pa,
        enthalpy_tol_j_kg=s_calc.enthalpy_tol_j_kg,
        max_iterations=s_calc.max_iterations,
    )

    try:
        suc_solution = solve_zone_network_si(solver_req)
        if s_eng.simultaneity_factor < 1.0:
            suc_solution = _apply_simultaneity_to_solution(
                s_zone, suc_slot.validated, suc_solution, s_eng.simultaneity_factor
            )
        suc_diagnostics = evaluate_zone_network_diagnostics_si(
            network=suc_slot.validated,
            solution=suc_solution,
            criteria=s_calc.criteria_override,
            zone_max_delta_t_sat_k=s_calc.zone_max_delta_t_sat_k,
        )
    except (
        NetworkSolverError,
        NetworkBalanceError,
        NetworkDiagnosticsError,
        RefrigerationDiagError,
        HydraulicsError,
        ThermoError,
        InputValidationError,
    ) as exc:
        iss = _make_issue("SUCTION_SOLVER_FAILED", f"zones.{s_zone.zone_id}", str(exc))
        issues.append(iss)
        return (
            CoupledZoneBundleSI(
                zone_id=s_zone.zone_id,
                validated_network=suc_slot.validated,
                issues=tuple(issues),
                error_message=str(exc),
            ),
            0.0,
            issues,
        )

    for s_node in suc_solution.nodes:
        node_field = f"zones.{s_zone.zone_id}.nodes.{s_node.node_id}.p_abs_pa"
        is_super = s_node.phase == PhaseRegion.SUPERCRITICAL
        if is_super:
            issues.append(
                _make_issue(
                    "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                    node_field,
                    f"Suction node {s_node.node_id!r} is supercritical.",
                )
            )
        if is_super or not _check_subcritical_pressure(
            s_node.p_abs_pa,
            meta,
            node_field,
            issues,
        ):
            return (
                CoupledZoneBundleSI(
                    zone_id=s_zone.zone_id,
                    validated_network=suc_slot.validated,
                    solution=suc_solution,
                    diagnostics=suc_diagnostics,
                    issues=tuple(issues),
                    error_message=issues[-1].message,
                ),
                0.0,
                issues,
            )

    active_flows = [m for m in m_flows if m > MASS_FLOW_ZERO_THRESHOLD_KG_S]
    n_act = len(active_flows)
    sum_m = sum(active_flows)
    max_m = max(active_flows) if active_flows else 0.0
    m_comp = compute_diversified_edge_flow_si(
        sum_m,
        max_m,
        n_act,
        s_eng.simultaneity_factor,
    )

    bundle = CoupledZoneBundleSI(
        zone_id=s_zone.zone_id,
        validated_network=suc_slot.validated,
        solution=suc_solution,
        diagnostics=suc_diagnostics,
    )
    return bundle, m_comp, issues


def _find_compressor_params(
    suc_slot: _ValidatedZoneSlot | None,
    dis_slot: _ValidatedZoneSlot | None,
) -> CompressorParamsSI | None:
    for slot in (dis_slot, suc_slot):
        if slot is None:
            continue
        for node in slot.zone.nodes:
            if (
                node.engineering is not None
                and node.engineering.device_kind == NodeDeviceKind.COMPRESSOR
                and node.engineering.compressor is not None
            ):
                return node.engineering.compressor
    return None


def _compute_compression_step(
    fluid_name: str,
    meta: FluidMetadata,
    p_suction_pa: float,
    h_suction_j_kg: float,
    p_discharge_pa: float,
    m_comp_kg_s: float,
    comp_params: CompressorParamsSI | None,
    issues: list[ValidationIssue],
) -> CoupledCompressorResultSI | None:
    if not _check_subcritical_pressure(p_suction_pa, meta, "compressor.p_suction_pa", issues):
        return None
    if not _check_subcritical_pressure(p_discharge_pa, meta, "compressor.p_discharge_pa", issues):
        return None

    try:
        st_suc = state_from_ph_si(fluid_name, p_suction_pa, h_suction_j_kg)
    except ThermoError as exc:
        issues.append(_make_issue("THERMO_ERROR", "compressor.suction", str(exc)))
        return None

    if st_suc.phase == PhaseRegion.SUPERCRITICAL:
        issues.append(
            _make_issue(
                "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                "compressor.suction",
                "Compressor suction state is supercritical.",
            )
        )
        return None

    mode = (
        comp_params.discharge_mode
        if comp_params is not None
        else CompressorDischargeMode.ISENTROPIC_EFFICIENCY
    )
    eta_s = comp_params.isentropic_efficiency if comp_params is not None else 0.70

    try:
        if mode == CompressorDischargeMode.DIRECT_TEMP:
            t_dis = comp_params.discharge_temp_k if comp_params is not None else 358.15
            st_dis = state_from_pt_si(fluid_name, p_discharge_pa, t_dis)
            h_dis = st_dis.h_j_kg
            t_dis_out = st_dis.t_k
        else:
            if eta_s <= 0.0 or eta_s > 1.0 or not math.isfinite(eta_s):
                issues.append(
                    _make_issue(
                        "INVALID_COMPRESSOR_EFFICIENCY",
                        "compressor.isentropic_efficiency",
                        f"Invalid isentropic efficiency: {eta_s}.",
                    )
                )
                return None
            st_cp = _get_state(meta.canonical_name)
            st_cp.update(CP.PSmass_INPUTS, p_discharge_pa, st_suc.s_j_kg_k)
            h_is = float(st_cp.hmass())
            if not math.isfinite(h_is):
                raise ThermoError("Non-finite isentropic discharge enthalpy from CoolProp.")
            h_dis = st_suc.h_j_kg + (h_is - st_suc.h_j_kg) / eta_s
            st_dis = state_from_ph_si(fluid_name, p_discharge_pa, h_dis)
            t_dis_out = st_dis.t_k
    except (ThermoError, ValueError, RuntimeError) as exc:
        issues.append(_make_issue("COMPRESSOR_CALC_FAILED", "compressor", str(exc)))
        return None

    if st_dis.phase == PhaseRegion.SUPERCRITICAL:
        issues.append(
            _make_issue(
                "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                "compressor.discharge",
                "Compressor discharge state is supercritical.",
            )
        )
        return None

    power_w = max(0.0, m_comp_kg_s * (h_dis - st_suc.h_j_kg))
    return CoupledCompressorResultSI(
        p_suction_pa=p_suction_pa,
        t_suction_k=st_suc.t_k,
        h_suction_j_kg=st_suc.h_j_kg,
        p_discharge_pa=p_discharge_pa,
        t_discharge_k=t_dis_out,
        h_discharge_j_kg=h_dis,
        mass_flow_kg_s=m_comp_kg_s,
        power_w=power_w,
    )


def _solve_discharge_zone(
    fluid_name: str,
    meta: FluidMetadata,
    dis_slot: _ValidatedZoneSlot,
    m_comp_kg_s: float,
    h_discharge_start_j_kg: float,
    h_condenser_out_j_kg: float,
) -> tuple[CoupledZoneBundleSI, float | None, list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    d_zone = dis_slot.zone
    d_calc = d_zone.calculation
    d_eng = d_zone.engineering if d_zone.engineering is not None else ZoneEngineeringParamsSI()

    leaf_ids = dis_slot.validated.leaf_node_ids
    n_leaves = len(leaf_ids)
    per_leaf_flow = (m_comp_kg_s / n_leaves) if n_leaves > 0 else 0.0
    leaf_flows = tuple(
        LeafFlowBoundarySI(
            node_id=lid,
            nominal_mass_flow_kg_s=per_leaf_flow,
            min_load_fraction=1.0,
        )
        for lid in leaf_ids
    )

    p_mode = d_calc.pressure_mode
    if p_mode not in (
        NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
    ):
        p_mode = NetworkPressureMode.DIVERGING_KNOWN_ROOT

    root_p = d_calc.root_pressure_pa
    if p_mode == NetworkPressureMode.DIVERGING_KNOWN_ROOT and root_p is None:
        sat_ref = _get_sat_ref(d_zone)
        try:
            if d_eng.liquid_supply_p_high_pa is not None:
                root_p = d_eng.liquid_supply_p_high_pa
            elif d_eng.liquid_supply_t_cond_sat_k is not None:
                root_p = saturation_from_temperature_si(
                    fluid_name, d_eng.liquid_supply_t_cond_sat_k, sat_ref
                ).p_sat_pa
        except ThermoError as exc:
            iss = _make_issue("THERMO_ERROR", f"zones.{d_zone.zone_id}", str(exc))
            issues.append(iss)
            return (
                CoupledZoneBundleSI(
                    zone_id=d_zone.zone_id,
                    validated_network=dis_slot.validated,
                    issues=tuple(issues),
                    error_message=str(exc),
                ),
                None,
                issues,
            )

    root_tb = ThermalBoundarySpecSI(enthalpy_j_kg=h_discharge_start_j_kg)
    solver_req = ZoneNetworkSolverInputSI(
        network=dis_slot.validated,
        pressure_mode=p_mode,
        root_pressure_pa=root_p,
        root_thermal=root_tb,
        leaf_flows=leaf_flows,
        leaf_thermal_specs=d_calc.leaf_thermal_specs,
        leaf_pressure_limits=d_calc.leaf_pressure_limits,
        root_check_mass_flow_kg_s=d_calc.root_check_mass_flow_kg_s,
        part_load_mode=d_calc.part_load_mode,
        zone_min_load_fraction=d_calc.zone_min_load_fraction,
        auto_node_area_changes=d_calc.auto_node_area_changes,
        pressure_tol_pa=d_calc.pressure_tol_pa,
        enthalpy_tol_j_kg=d_calc.enthalpy_tol_j_kg,
        max_iterations=d_calc.max_iterations,
    )

    try:
        dis_solution = solve_zone_network_si(solver_req)
        dis_diagnostics = evaluate_zone_network_diagnostics_si(
            network=dis_slot.validated,
            solution=dis_solution,
            criteria=d_calc.criteria_override,
            zone_max_delta_t_sat_k=d_calc.zone_max_delta_t_sat_k,
        )
    except (
        NetworkSolverError,
        NetworkBalanceError,
        NetworkDiagnosticsError,
        RefrigerationDiagError,
        HydraulicsError,
        ThermoError,
        InputValidationError,
    ) as exc:
        iss = _make_issue("DISCHARGE_SOLVER_FAILED", f"zones.{d_zone.zone_id}", str(exc))
        issues.append(iss)
        return (
            CoupledZoneBundleSI(
                zone_id=d_zone.zone_id,
                validated_network=dis_slot.validated,
                issues=tuple(issues),
                error_message=str(exc),
            ),
            None,
            issues,
        )

    for d_node in dis_solution.nodes:
        node_field = f"zones.{d_zone.zone_id}.nodes.{d_node.node_id}.p_abs_pa"
        is_super = d_node.phase == PhaseRegion.SUPERCRITICAL
        if is_super:
            issues.append(
                _make_issue(
                    "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED",
                    node_field,
                    f"Discharge node {d_node.node_id!r} is supercritical.",
                )
            )
        if is_super or not _check_subcritical_pressure(
            d_node.p_abs_pa,
            meta,
            node_field,
            issues,
        ):
            return (
                CoupledZoneBundleSI(
                    zone_id=d_zone.zone_id,
                    validated_network=dis_slot.validated,
                    solution=dis_solution,
                    diagnostics=dis_diagnostics,
                    issues=tuple(issues),
                    error_message=issues[-1].message,
                ),
                None,
                issues,
            )

    node_map = {n.node_id: n for n in dis_solution.nodes}
    cond_node_id: str | None = None
    for node in d_zone.nodes:
        if (
            node.engineering is not None
            and node.engineering.device_kind == NodeDeviceKind.CONDENSER
            and node.node_id in node_map
        ):
            cond_node_id = node.node_id
            break
    if cond_node_id is None and leaf_ids:
        cond_node_id = leaf_ids[0]

    h_dis_end = (
        node_map[cond_node_id].h_j_kg
        if cond_node_id is not None and cond_node_id in node_map
        else h_discharge_start_j_kg
    )
    q_cond = max(0.0, m_comp_kg_s * (h_dis_end - h_condenser_out_j_kg))

    bundle = CoupledZoneBundleSI(
        zone_id=d_zone.zone_id,
        validated_network=dis_slot.validated,
        solution=dis_solution,
        diagnostics=dis_diagnostics,
    )
    return bundle, q_cond, issues


def evaluate_coupled_circuit_si(
    project: CoolNetProjectSI,
    circuit: CoupledCircuitSI,
) -> CoupledCircuitReportSI:
    if not isinstance(project, CoolNetProjectSI):
        raise CoupledCircuitError("project must be CoolNetProjectSI.")
    if not isinstance(circuit, CoupledCircuitSI):
        raise CoupledCircuitError("circuit must be CoupledCircuitSI.")

    canon_p2 = _canonical_phase2_token(circuit.fluid_name)
    if canon_p2 in PHASE2_DISABLED_FLUIDS:
        return _failed_report(
            circuit,
            [
                _make_issue(
                    "UNSUPPORTED_PHASE2_FLUID",
                    f"circuits.{circuit.circuit_id}.fluid_name",
                    f"Fluid {circuit.fluid_name!r} ({canon_p2}) is disabled in Phase 1.",
                )
            ],
        )

    try:
        meta = resolve_fluid(circuit.fluid_name)
    except ThermoError as exc:
        return _failed_report(
            circuit,
            [
                _make_issue(
                    "CIRCUIT_FLUID_MISMATCH",
                    f"circuits.{circuit.circuit_id}.fluid_name",
                    str(exc),
                )
            ],
        )

    liq_slot, liq_bundle_err, liq_not_ready, liq_issues = _validate_and_prepare_zone(
        project, circuit.liquid_zone_id, PipelineZone.LIQUID, circuit.fluid_name
    )
    suc_slot, suc_bundle_err, suc_not_ready, suc_issues = _validate_and_prepare_zone(
        project, circuit.suction_zone_id, PipelineZone.SUCTION, circuit.fluid_name
    )
    dis_slot, dis_bundle_err, dis_not_ready, dis_issues = _validate_and_prepare_zone(
        project, circuit.discharge_zone_id, PipelineZone.DISCHARGE, circuit.fluid_name
    )

    all_zone_issues = [*liq_issues, *suc_issues, *dis_issues]
    if all_zone_issues:
        if liq_not_ready or suc_not_ready or dis_not_ready:
            return _not_ready_report(
                circuit,
                all_zone_issues,
                liquid_bundle=liq_bundle_err,
                suction_bundle=suc_bundle_err,
                discharge_bundle=dis_bundle_err,
            )
        return _failed_report(
            circuit,
            all_zone_issues,
            liquid_bundle=liq_bundle_err,
            suction_bundle=suc_bundle_err,
            discharge_bundle=dis_bundle_err,
        )

    if suc_slot is None and liq_slot is None:
        return _not_ready_report(
            circuit,
            [
                _make_issue(
                    "CIRCUIT_INCOMPLETE",
                    f"circuits.{circuit.circuit_id}",
                    "Circuit requires at least a suction or liquid zone.",
                )
            ],
        )

    pairs, pair_issues = _pair_evaporators(circuit, liq_slot, suc_slot)
    if pair_issues:
        return _failed_report(circuit, pair_issues)

    cond_issues: list[ValidationIssue] = []
    cond_state = _resolve_condenser_outlet_state(
        circuit.fluid_name, meta, dis_slot, liq_slot, cond_issues
    )
    if cond_state is None:
        return _failed_report(circuit, cond_issues)
    p_cond_pa, h_cond_out_j_kg = cond_state

    spec_issues: list[ValidationIssue] = []
    specs = _build_evaporator_specs(
        circuit.fluid_name, meta, pairs, liq_slot, suc_slot, spec_issues
    )
    if spec_issues:
        return _failed_report(circuit, spec_issues)

    m_flows, h_liq_in, q_cools, iterations, liq_bundle, loop_issues = (
        _solve_liquid_evaporator_loop(
            circuit.fluid_name,
            meta,
            p_cond_pa,
            h_cond_out_j_kg,
            liq_slot,
            specs,
        )
    )
    if loop_issues:
        return _failed_report(
            circuit,
            loop_issues,
            liquid_bundle=liq_bundle,
            iterations=iterations,
        )

    suc_bundle: CoupledZoneBundleSI | None = None
    m_comp_kg_s = sum(m for m in m_flows if m > MASS_FLOW_ZERO_THRESHOLD_KG_S)
    if suc_slot is not None:
        suc_bundle, m_comp_kg_s, suc_run_issues = _solve_suction_zone(
            circuit.fluid_name, meta, suc_slot, specs, m_flows
        )
        if suc_run_issues:
            return _failed_report(
                circuit,
                suc_run_issues,
                liquid_bundle=liq_bundle,
                suction_bundle=suc_bundle,
                iterations=iterations,
            )

    comp_result: CoupledCompressorResultSI | None = None
    dis_bundle: CoupledZoneBundleSI | None = None
    q_condenser_w: float | None = None

    if suc_slot is not None and suc_bundle is not None and suc_bundle.solution is not None:
        suc_node_map = {n.node_id: n for n in suc_bundle.solution.nodes}
        suc_end_node = suc_node_map[suc_slot.validated.root_node_id]
        p_suc_end = suc_end_node.p_abs_pa
        h_suc_end = suc_end_node.h_j_kg

        comp_params = _find_compressor_params(suc_slot, dis_slot)
        p_dis_start = p_cond_pa
        if dis_slot is not None and dis_slot.zone.calculation.root_pressure_pa is not None:
            p_dis_start = dis_slot.zone.calculation.root_pressure_pa
        elif comp_params is not None and comp_params.discharge_p_abs_pa is not None:
            p_dis_start = comp_params.discharge_p_abs_pa

        comp_issues: list[ValidationIssue] = []
        comp_result = _compute_compression_step(
            circuit.fluid_name,
            meta,
            p_suc_end,
            h_suc_end,
            p_dis_start,
            m_comp_kg_s,
            comp_params,
            comp_issues,
        )
        if comp_issues or comp_result is None:
            return _failed_report(
                circuit,
                comp_issues,
                liquid_bundle=liq_bundle,
                suction_bundle=suc_bundle,
                iterations=iterations,
            )

        if dis_slot is not None:
            dis_bundle, q_condenser_w, dis_run_issues = _solve_discharge_zone(
                circuit.fluid_name,
                meta,
                dis_slot,
                m_comp_kg_s,
                comp_result.h_discharge_j_kg,
                h_cond_out_j_kg,
            )
            if dis_run_issues:
                return _failed_report(
                    circuit,
                    dis_run_issues,
                    liquid_bundle=liq_bundle,
                    suction_bundle=suc_bundle,
                    discharge_bundle=dis_bundle,
                    iterations=iterations,
                )

    evap_results = tuple(
        CoupledEvaporatorResultSI(
            evaporator_key=spec.evaporator_key,
            liquid_node_id=spec.liquid_node_id,
            suction_node_id=spec.suction_node_id,
            is_active=spec.is_active,
            cooling_capacity_w=q_cools[idx],
            p_evap_pa=spec.p_evap_pa,
            h_liquid_in_j_kg=h_liq_in[idx],
            h_vapor_out_j_kg=spec.h_vapor_out_j_kg,
            mass_flow_kg_s=m_flows[idx],
        )
        for idx, spec in enumerate(specs)
    )

    return CoupledCircuitReportSI(
        circuit_id=circuit.circuit_id,
        circuit_name=circuit.name,
        fluid_name=circuit.fluid_name,
        status=CircuitRunStatus.SOLVED,
        iterations=iterations,
        evaporators=evap_results,
        compressor=comp_result,
        condenser_heat_rejection_w=q_condenser_w,
        h_condenser_out_j_kg=h_cond_out_j_kg,
        liquid_bundle=liq_bundle,
        suction_bundle=suc_bundle,
        discharge_bundle=dis_bundle,
    )