from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from coolnet.catalog.losses import KV_DELTA_P_FACTOR_SI
from coolnet.core.network_diagnostics import ZoneNetworkDiagnosticsResultSI
from coolnet.core.network_solver import ZoneNetworkSolverResultSI
from coolnet.core.network_topology import ValidatedZoneNetworkSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    ValidationIssue,
    ValidationSeverity,
)

KV_FLOW_FACTOR_SI: Final[float] = math.sqrt(KV_DELTA_P_FACTOR_SI)
DEFAULT_MIN_BALANCING_VALVE_DP_PA: Final[float] = 3000.0
DEFAULT_MIN_VALVE_AUTHORITY: Final[float] = 0.25
DEFAULT_MIN_EXPANSION_DP_PA: Final[float] = 100000.0


class ValveSizingError(ValueError):
    pass


def _require_finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValveSizingError(f"{name} must be a finite float, got {type(value).__name__}.")
    result = float(value)
    if not math.isfinite(result):
        raise ValveSizingError(f"{name} must be finite, got {value!r}.")
    return result


def _validate_zone_inputs(
    *,
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    diagnostics: ZoneNetworkDiagnosticsResultSI,
    expected_zone: PipelineZone,
) -> set[str]:
    if not isinstance(network, ValidatedZoneNetworkSI):
        raise ValveSizingError("network must be a ValidatedZoneNetworkSI.")
    if not isinstance(solution, ZoneNetworkSolverResultSI):
        raise ValveSizingError("solution must be a ZoneNetworkSolverResultSI.")
    if not isinstance(diagnostics, ZoneNetworkDiagnosticsResultSI):
        raise ValveSizingError("diagnostics must be a ZoneNetworkDiagnosticsResultSI.")

    if network.zone != expected_zone:
        raise ValveSizingError(
            f"network.zone must be {expected_zone.value}, got {network.zone.value}."
        )
    if solution.zone != expected_zone:
        raise ValveSizingError(
            f"solution.zone must be {expected_zone.value}, got {solution.zone.value}."
        )
    if diagnostics.zone != expected_zone:
        raise ValveSizingError(
            f"diagnostics.zone must be {expected_zone.value}, got {diagnostics.zone.value}."
        )

    net_leaves = set(network.leaf_node_ids)
    diag_leaf_list = [path.leaf_node_id for path in diagnostics.paths]
    diag_leaves = set(diag_leaf_list)
    if len(diag_leaves) != len(diag_leaf_list):
        raise ValveSizingError("diagnostics.paths contains duplicate leaf_node_id entries.")
    if diag_leaves != net_leaves:
        raise ValveSizingError("Leaf node set mismatch between network and diagnostics.")

    for leaf_id in net_leaves:
        try:
            solution.get_node(leaf_id)
        except KeyError as exc:
            raise ValveSizingError(
                f"Leaf node '{leaf_id}' is missing in solution."
            ) from exc

    return net_leaves


def compute_kv_si(mass_flow_kg_s: float, rho_kg_m3: float, delta_p_pa: float) -> float:
    m_dot = _require_finite_float(mass_flow_kg_s, "mass_flow_kg_s")
    rho = _require_finite_float(rho_kg_m3, "rho_kg_m3")
    dp = _require_finite_float(delta_p_pa, "delta_p_pa")

    if m_dot < 0.0:
        raise ValveSizingError(f"mass_flow_kg_s must be >= 0, got {m_dot}.")
    if rho <= 0.0:
        raise ValveSizingError(f"rho_kg_m3 must be > 0, got {rho}.")
    if dp <= 0.0:
        raise ValveSizingError(f"delta_p_pa must be > 0, got {dp}.")

    if m_dot <= MASS_FLOW_ZERO_THRESHOLD_KG_S:
        return 0.0
    return KV_FLOW_FACTOR_SI * m_dot / math.sqrt(rho * dp)


@dataclass(frozen=True, slots=True)
class SecondaryBranchBalanceSI:
    leaf_node_id: str
    is_active: bool
    mass_flow_kg_s: float
    rho_kg_m3: float
    path_delta_p_pa: float
    throttle_delta_p_pa: float | None
    required_kv_m3_h: float | None
    valve_authority: float | None
    is_critical: bool
    is_authority_ok: bool
    issues: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class SecondaryBalancingResultSI:
    critical_leaf_node_id: str | None
    critical_path_dp_pa: float
    required_source_dp_pa: float
    reference_dp_pa: float
    source_available_dp_pa: float | None
    min_valve_dp_pa: float
    min_authority_threshold: float
    source_dp_deficit_pa: float
    branches: tuple[SecondaryBranchBalanceSI, ...]
    is_source_dp_ok: bool
    is_all_ok: bool
    issues: tuple[ValidationIssue, ...] = ()

    def get_branch(self, leaf_node_id: str) -> SecondaryBranchBalanceSI:
        for branch in self.branches:
            if branch.leaf_node_id == leaf_node_id:
                return branch
        raise KeyError(f"Unknown branch leaf_node_id: {leaf_node_id!r}")


def evaluate_secondary_balancing_si(
    *,
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    diagnostics: ZoneNetworkDiagnosticsResultSI,
    source_available_dp_pa: float | None = None,
    min_valve_dp_pa: float = DEFAULT_MIN_BALANCING_VALVE_DP_PA,
    min_authority: float = DEFAULT_MIN_VALVE_AUTHORITY,
) -> SecondaryBalancingResultSI:
    _validate_zone_inputs(
        network=network,
        solution=solution,
        diagnostics=diagnostics,
        expected_zone=PipelineZone.SECONDARY_FLUID,
    )

    min_dp = _require_finite_float(min_valve_dp_pa, "min_valve_dp_pa")
    if min_dp < 0.0:
        raise ValveSizingError(f"min_valve_dp_pa must be >= 0, got {min_dp}.")

    source_avail: float | None = None
    if source_available_dp_pa is not None:
        source_avail = _require_finite_float(source_available_dp_pa, "source_available_dp_pa")
        if source_avail <= 0.0:
            raise ValveSizingError(
                f"source_available_dp_pa must be > 0, got {source_avail}."
            )

    min_auth = _require_finite_float(min_authority, "min_authority")
    if min_auth <= 0.0 or min_auth > 1.0:
        raise ValveSizingError(f"min_authority must be in (0, 1], got {min_auth}.")

    active_entries: list[tuple[str, float]] = []
    nodes_by_leaf = {}
    for path in diagnostics.paths:
        node = solution.get_node(path.leaf_node_id)
        nodes_by_leaf[path.leaf_node_id] = node
        if path.is_active and node.nominal_mass_flow_kg_s > MASS_FLOW_ZERO_THRESHOLD_KG_S:
            active_entries.append((path.leaf_node_id, path.delta_p_tot_pa))

    if not active_entries:
        branches = tuple(
            SecondaryBranchBalanceSI(
                leaf_node_id=path.leaf_node_id,
                is_active=False,
                mass_flow_kg_s=nodes_by_leaf[path.leaf_node_id].nominal_mass_flow_kg_s,
                rho_kg_m3=nodes_by_leaf[path.leaf_node_id].rho_kg_m3,
                path_delta_p_pa=path.delta_p_tot_pa,
                throttle_delta_p_pa=None,
                required_kv_m3_h=None,
                valve_authority=None,
                is_critical=False,
                is_authority_ok=True,
                issues=(),
            )
            for path in diagnostics.paths
        )
        ref_dp = source_avail if source_avail is not None else min_dp
        return SecondaryBalancingResultSI(
            critical_leaf_node_id=None,
            critical_path_dp_pa=0.0,
            required_source_dp_pa=min_dp,
            reference_dp_pa=ref_dp,
            source_available_dp_pa=source_avail,
            min_valve_dp_pa=min_dp,
            min_authority_threshold=min_auth,
            source_dp_deficit_pa=0.0,
            branches=branches,
            is_source_dp_ok=True,
            is_all_ok=True,
            issues=(),
        )

    critical_path_dp = max(dp for _, dp in active_entries)
    critical_leaf_id = next(leaf_id for leaf_id, dp in active_entries if dp == critical_path_dp)
    required_source_dp = critical_path_dp + min_dp
    reference_dp = source_avail if source_avail is not None else required_source_dp

    global_issues: list[ValidationIssue] = []
    source_dp_deficit = 0.0
    is_source_dp_ok = True
    if source_avail is not None and source_avail < critical_path_dp:
        source_dp_deficit = critical_path_dp - source_avail
        is_source_dp_ok = False
        global_issues.append(
            ValidationIssue(
                field="source_available_dp_pa",
                code="INSUFFICIENT_SOURCE_DP",
                message=(
                    "Source available pressure drop is insufficient by "
                    f"{source_dp_deficit:.2f} Pa."
                ),
                severity=ValidationSeverity.ERROR,
            )
        )

    active_ids = {leaf_id for leaf_id, _ in active_entries}
    branch_results: list[SecondaryBranchBalanceSI] = []
    all_branch_issues: list[ValidationIssue] = []

    for path in diagnostics.paths:
        leaf_id = path.leaf_node_id
        node = nodes_by_leaf[leaf_id]
        m_dot = node.nominal_mass_flow_kg_s
        rho = node.rho_kg_m3
        is_active = leaf_id in active_ids

        if not is_active:
            branch_results.append(
                SecondaryBranchBalanceSI(
                    leaf_node_id=leaf_id,
                    is_active=False,
                    mass_flow_kg_s=m_dot,
                    rho_kg_m3=rho,
                    path_delta_p_pa=path.delta_p_tot_pa,
                    throttle_delta_p_pa=None,
                    required_kv_m3_h=None,
                    valve_authority=None,
                    is_critical=False,
                    is_authority_ok=True,
                    issues=(),
                )
            )
            continue

        throttle_dp = reference_dp - path.delta_p_tot_pa
        branch_issues: list[ValidationIssue] = []
        is_authority_ok = True

        if throttle_dp > 0.0:
            kv: float | None = compute_kv_si(m_dot, rho, throttle_dp)
            authority: float | None = throttle_dp / reference_dp if reference_dp > 0.0 else 0.0
        elif throttle_dp == 0.0:
            kv = None
            authority = 0.0
        else:
            kv = None
            authority = None
            is_authority_ok = False

        if authority is not None and authority < min_auth:
            is_authority_ok = False
            branch_issues.append(
                ValidationIssue(
                    field=f"leaf:{leaf_id}",
                    code="LOW_VALVE_AUTHORITY",
                    message=(
                        f"Valve authority {authority:.4f} is below minimum threshold "
                        f"{min_auth:.4f}."
                    ),
                    severity=ValidationSeverity.WARNING,
                )
            )

        all_branch_issues.extend(branch_issues)
        branch_results.append(
            SecondaryBranchBalanceSI(
                leaf_node_id=leaf_id,
                is_active=True,
                mass_flow_kg_s=m_dot,
                rho_kg_m3=rho,
                path_delta_p_pa=path.delta_p_tot_pa,
                throttle_delta_p_pa=throttle_dp,
                required_kv_m3_h=kv,
                valve_authority=authority,
                is_critical=(leaf_id == critical_leaf_id),
                is_authority_ok=is_authority_ok,
                issues=tuple(branch_issues),
            )
        )

    combined_issues = tuple(global_issues + all_branch_issues)
    is_all_ok = is_source_dp_ok and all(
        iss.severity != ValidationSeverity.ERROR for iss in combined_issues
    )

    return SecondaryBalancingResultSI(
        critical_leaf_node_id=critical_leaf_id,
        critical_path_dp_pa=critical_path_dp,
        required_source_dp_pa=required_source_dp,
        reference_dp_pa=reference_dp,
        source_available_dp_pa=source_avail,
        min_valve_dp_pa=min_dp,
        min_authority_threshold=min_auth,
        source_dp_deficit_pa=source_dp_deficit,
        branches=tuple(branch_results),
        is_source_dp_ok=is_source_dp_ok,
        is_all_ok=is_all_ok,
        issues=combined_issues,
    )


@dataclass(frozen=True, slots=True)
class ExpansionBoundaryLeafInputSI:
    leaf_node_id: str
    p_evap_pa: float
    cooling_capacity_w: float | None = None
    distributor_dp_pa: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.leaf_node_id, str) or not self.leaf_node_id.strip():
            raise ValveSizingError("leaf_node_id must be a non-empty string.")
        p_evap = _require_finite_float(self.p_evap_pa, "p_evap_pa")
        if p_evap <= 0.0:
            raise ValveSizingError(f"p_evap_pa must be > 0, got {p_evap}.")
        object.__setattr__(self, "p_evap_pa", p_evap)

        dist_dp = _require_finite_float(self.distributor_dp_pa, "distributor_dp_pa")
        if dist_dp < 0.0:
            raise ValveSizingError(f"distributor_dp_pa must be >= 0, got {dist_dp}.")
        object.__setattr__(self, "distributor_dp_pa", dist_dp)

        if self.cooling_capacity_w is not None:
            q_cool = _require_finite_float(self.cooling_capacity_w, "cooling_capacity_w")
            if q_cool < 0.0:
                raise ValveSizingError(f"cooling_capacity_w must be >= 0, got {q_cool}.")
            object.__setattr__(self, "cooling_capacity_w", q_cool)


@dataclass(frozen=True, slots=True)
class ExpansionBoundaryLeafResultSI:
    leaf_node_id: str
    is_active: bool
    mass_flow_kg_s: float
    cooling_capacity_w: float | None
    rho_inlet_kg_m3: float
    p_inlet_pa: float
    p_evap_pa: float | None
    distributor_dp_pa: float
    available_dp_pa: float | None
    inlet_subcooling_k: float | None
    equivalent_liquid_kv_m3_h: float | None
    is_feed_valid: bool
    issues: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class LiquidExpansionBoundaryResultSI:
    min_exp_dp_pa: float
    leaves: tuple[ExpansionBoundaryLeafResultSI, ...]
    is_all_ok: bool
    issues: tuple[ValidationIssue, ...] = ()

    def get_leaf(self, leaf_node_id: str) -> ExpansionBoundaryLeafResultSI:
        for leaf in self.leaves:
            if leaf.leaf_node_id == leaf_node_id:
                return leaf
        raise KeyError(f"Unknown leaf_node_id: {leaf_node_id!r}")


def evaluate_liquid_expansion_boundaries_si(
    *,
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    diagnostics: ZoneNetworkDiagnosticsResultSI,
    leaf_specs: Sequence[ExpansionBoundaryLeafInputSI],
    min_exp_dp_pa: float = DEFAULT_MIN_EXPANSION_DP_PA,
) -> LiquidExpansionBoundaryResultSI:
    net_leaves = _validate_zone_inputs(
        network=network,
        solution=solution,
        diagnostics=diagnostics,
        expected_zone=PipelineZone.LIQUID,
    )

    min_dp = _require_finite_float(min_exp_dp_pa, "min_exp_dp_pa")
    if min_dp <= 0.0:
        raise ValveSizingError(f"min_exp_dp_pa must be > 0, got {min_dp}.")

    if isinstance(leaf_specs, (str, bytes)) or not isinstance(leaf_specs, Sequence):
        raise ValveSizingError("leaf_specs must be a sequence of ExpansionBoundaryLeafInputSI.")

    spec_map: dict[str, ExpansionBoundaryLeafInputSI] = {}
    for spec in leaf_specs:
        if not isinstance(spec, ExpansionBoundaryLeafInputSI):
            raise ValveSizingError("Each item in leaf_specs must be ExpansionBoundaryLeafInputSI.")
        if spec.leaf_node_id in spec_map:
            raise ValveSizingError(f"Duplicate leaf_node_id in leaf_specs: {spec.leaf_node_id!r}.")
        if spec.leaf_node_id not in net_leaves:
            raise ValveSizingError(f"Unknown leaf_node_id in leaf_specs: {spec.leaf_node_id!r}.")
        spec_map[spec.leaf_node_id] = spec

    leaf_results: list[ExpansionBoundaryLeafResultSI] = []
    all_issues: list[ValidationIssue] = []

    for path in diagnostics.paths:
        leaf_id = path.leaf_node_id
        node = solution.get_node(leaf_id)
        m_dot = node.nominal_mass_flow_kg_s
        is_active = path.is_active and m_dot > MASS_FLOW_ZERO_THRESHOLD_KG_S
        spec = spec_map.get(leaf_id)

        if not is_active:
            leaf_results.append(
                ExpansionBoundaryLeafResultSI(
                    leaf_node_id=leaf_id,
                    is_active=False,
                    mass_flow_kg_s=m_dot,
                    cooling_capacity_w=spec.cooling_capacity_w if spec is not None else None,
                    rho_inlet_kg_m3=node.rho_kg_m3,
                    p_inlet_pa=node.p_abs_pa,
                    p_evap_pa=spec.p_evap_pa if spec is not None else None,
                    distributor_dp_pa=spec.distributor_dp_pa if spec is not None else 0.0,
                    available_dp_pa=None,
                    inlet_subcooling_k=path.outlet_subcooling_k,
                    equivalent_liquid_kv_m3_h=None,
                    is_feed_valid=True,
                    issues=(),
                )
            )
            continue

        if spec is None:
            raise ValveSizingError(
                f"Missing ExpansionBoundaryLeafInputSI for active leaf '{leaf_id}'."
            )

        available_dp = node.p_abs_pa - spec.p_evap_pa - spec.distributor_dp_pa
        inlet_subcooling = path.outlet_subcooling_k
        leaf_issues: list[ValidationIssue] = []
        has_error = False

        if inlet_subcooling is None or inlet_subcooling <= 0.0:
            has_error = True
            leaf_issues.append(
                ValidationIssue(
                    field=f"leaf:{leaf_id}",
                    code="FLASH_GAS_BEFORE_EXPANSION",
                    message=(
                        f"Flash gas risk before expansion valve at leaf '{leaf_id}': "
                        f"inlet_subcooling_k={inlet_subcooling!r}."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )

        if available_dp <= 0.0:
            has_error = True
            leaf_issues.append(
                ValidationIssue(
                    field=f"leaf:{leaf_id}",
                    code="NON_POSITIVE_EXPANSION_DP",
                    message=(
                        f"Available expansion pressure drop is non-positive "
                        f"({available_dp:.2f} Pa) at leaf '{leaf_id}'."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )

        if has_error:
            eq_kv: float | None = None
            is_feed_valid = False
        else:
            eq_kv = compute_kv_si(m_dot, node.rho_kg_m3, available_dp)
            is_feed_valid = True
            if available_dp < min_dp:
                leaf_issues.append(
                    ValidationIssue(
                        field=f"leaf:{leaf_id}",
                        code="LOW_EXPANSION_DP",
                        message=(
                            f"Available expansion pressure drop {available_dp:.2f} Pa is below "
                            f"minimum threshold {min_dp:.2f} Pa."
                        ),
                        severity=ValidationSeverity.WARNING,
                    )
                )

        all_issues.extend(leaf_issues)
        leaf_results.append(
            ExpansionBoundaryLeafResultSI(
                leaf_node_id=leaf_id,
                is_active=True,
                mass_flow_kg_s=m_dot,
                cooling_capacity_w=spec.cooling_capacity_w,
                rho_inlet_kg_m3=node.rho_kg_m3,
                p_inlet_pa=node.p_abs_pa,
                p_evap_pa=spec.p_evap_pa,
                distributor_dp_pa=spec.distributor_dp_pa,
                available_dp_pa=available_dp,
                inlet_subcooling_k=inlet_subcooling,
                equivalent_liquid_kv_m3_h=eq_kv,
                is_feed_valid=is_feed_valid,
                issues=tuple(leaf_issues),
            )
        )

    is_all_ok = all(leaf.is_feed_valid for leaf in leaf_results)
    return LiquidExpansionBoundaryResultSI(
        min_exp_dp_pa=min_dp,
        leaves=tuple(leaf_results),
        is_all_ok=is_all_ok,
        issues=tuple(all_issues),
    )