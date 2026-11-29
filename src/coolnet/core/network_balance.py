import math
from dataclasses import dataclass
from enum import StrEnum

from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.network_topology import NodeRole, TreeArchetype, ValidatedZoneNetworkSI
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    ValidationIssue,
    ValidationSeverity,
    normalize_mass_flow_si,
)


class NetworkBalanceError(ValueError):
    """Raised when network mass, part-load, or enthalpy balance inputs are invalid."""

    def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None:
        self.issues: tuple[ValidationIssue, ...] = tuple(issues)
        details = "; ".join(
            f"[{issue.code}] {issue.field}: {issue.message}" for issue in self.issues
        )
        super().__init__(f"Network balance validation failed: {details}")


class PartLoadMode(StrEnum):
    PROPORTIONAL = "proportional"
    SMALLEST_SINGLE_DEVICE = "smallest_single_device"


@dataclass(frozen=True, slots=True)
class LeafFlowBoundarySI:
    node_id: str
    nominal_mass_flow_kg_s: float
    min_load_fraction: float = 1.0
    inlet_enthalpy_j_kg: float | None = None


@dataclass(frozen=True, slots=True)
class NetworkBalanceInputSI:
    network: ValidatedZoneNetworkSI
    leaf_boundaries: tuple[LeafFlowBoundarySI, ...]
    root_enthalpy_j_kg: float | None = None
    root_check_mass_flow_kg_s: float | None = None
    part_load_mode: PartLoadMode = PartLoadMode.PROPORTIONAL
    zone_min_load_fraction: float = 1.0
    auto_node_area_changes: bool = True


@dataclass(frozen=True, slots=True)
class BalancedNodeSI:
    node_id: str
    role: NodeRole
    nominal_mass_flow_kg_s: float
    min_mass_flow_kg_s: float
    enthalpy_j_kg: float
    is_active: bool


@dataclass(frozen=True, slots=True)
class BalancedEdgeSI:
    edge_id: str
    source_node_id: str
    target_node_id: str
    nominal_mass_flow_kg_s: float
    min_mass_flow_kg_s: float
    effective_min_load_fraction: float
    is_active: bool
    inlet_enthalpy_j_kg: float
    outlet_enthalpy_j_kg: float
    effective_area_changes: tuple[AreaChangeSpecSI, ...]


@dataclass(frozen=True, slots=True)
class NetworkBalanceResultSI:
    archetype: TreeArchetype
    part_load_mode: PartLoadMode
    total_nominal_mass_flow_kg_s: float
    total_min_mass_flow_kg_s: float
    is_idle: bool
    nodes: tuple[BalancedNodeSI, ...]
    edges: tuple[BalancedEdgeSI, ...]
    warnings: tuple[ValidationIssue, ...] = ()

    def get_node(self, node_id: str) -> BalancedNodeSI:
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise KeyError(f"Unknown node_id: {node_id!r}")

    def get_edge(self, edge_id: str) -> BalancedEdgeSI:
        for edge in self.edges:
            if edge.edge_id == edge_id:
                return edge
        raise KeyError(f"Unknown edge_id: {edge_id!r}")


def _err(field: str, code: str, message: str) -> ValidationIssue:
    return ValidationIssue(
        field=field,
        code=code,
        message=message,
        severity=ValidationSeverity.ERROR,
    )


def _warn(field: str, code: str, message: str) -> ValidationIssue:
    return ValidationIssue(
        field=field,
        code=code,
        message=message,
        severity=ValidationSeverity.WARNING,
    )


def _is_finite_real(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_inputs(
    request: NetworkBalanceInputSI,
    issues: list[ValidationIssue],
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    network = request.network
    if not _is_finite_real(request.zone_min_load_fraction) or not (
        0.0 < float(request.zone_min_load_fraction) <= 1.0
    ):
        issues.append(
            _err("zone_min_load_fraction", "invalid_fraction", "Must be in (0.0, 1.0].")
        )
    if request.root_check_mass_flow_kg_s is not None and (
        not _is_finite_real(request.root_check_mass_flow_kg_s)
        or float(request.root_check_mass_flow_kg_s) < 0.0
    ):
        issues.append(
            _err("root_check_mass_flow_kg_s", "invalid_mass_flow", "Must be finite and >= 0.")
        )
    if request.root_enthalpy_j_kg is not None and not _is_finite_real(request.root_enthalpy_j_kg):
        issues.append(_err("root_enthalpy_j_kg", "invalid_enthalpy", "Must be finite."))
    if network.archetype == TreeArchetype.DIVERGING and request.root_enthalpy_j_kg is None:
        issues.append(
            _err("root_enthalpy_j_kg", "missing_root_enthalpy", "Required for diverging network.")
        )

    leaf_set = set(network.leaf_node_ids)
    seen_leaves: dict[str, LeafFlowBoundarySI] = {}
    for idx, bnd in enumerate(request.leaf_boundaries):
        if not isinstance(bnd.node_id, str) or not bnd.node_id:
            issues.append(_err(f"leaf_boundaries[{idx}]", "invalid_node_id", "Invalid node_id."))
            continue
        if bnd.node_id in seen_leaves:
            issues.append(_err(bnd.node_id, "duplicate_leaf_boundary", "Duplicate leaf boundary."))
            continue
        if bnd.node_id not in leaf_set:
            issues.append(_err(bnd.node_id, "not_a_leaf_node", "Node is not a network leaf."))
            continue
        seen_leaves[bnd.node_id] = bnd

    missing = sorted(leaf_set - set(seen_leaves))
    for nid in missing:
        issues.append(_err(nid, "missing_leaf_boundary", "Missing boundary for leaf node."))

    leaf_nom: dict[str, float] = {}
    leaf_frac: dict[str, float] = {}
    raw_leaf_h: dict[str, float | None] = {}
    for nid, bnd in seen_leaves.items():
        if not _is_finite_real(bnd.nominal_mass_flow_kg_s) or float(bnd.nominal_mass_flow_kg_s) < 0:
            issues.append(
                _err(f"{nid}.nominal_mass_flow_kg_s", "invalid_mass_flow", "Must be finite >= 0.")
            )
        else:
            leaf_nom[nid] = normalize_mass_flow_si(float(bnd.nominal_mass_flow_kg_s))
        if not _is_finite_real(bnd.min_load_fraction) or not (
            0.0 < float(bnd.min_load_fraction) <= 1.0
        ):
            issues.append(
                _err(f"{nid}.min_load_fraction", "invalid_fraction", "Must be in (0.0, 1.0].")
            )
        else:
            leaf_frac[nid] = float(bnd.min_load_fraction)
        if bnd.inlet_enthalpy_j_kg is not None and not _is_finite_real(bnd.inlet_enthalpy_j_kg):
            issues.append(
                _err(f"{nid}.inlet_enthalpy_j_kg", "invalid_enthalpy", "Must be finite.")
            )
            raw_leaf_h[nid] = None
        else:
            raw_leaf_h[nid] = (
                None if bnd.inlet_enthalpy_j_kg is None else float(bnd.inlet_enthalpy_j_kg)
            )

    leaf_h: dict[str, float] = {}
    if network.archetype == TreeArchetype.CONVERGING and not issues:
        active_h: list[float] = []
        for nid in network.leaf_node_ids:
            is_act = leaf_nom[nid] > MASS_FLOW_ZERO_THRESHOLD_KG_S
            h_val = raw_leaf_h[nid]
            if is_act and h_val is None:
                issues.append(
                    _err(f"{nid}.inlet_enthalpy_j_kg", "missing_leaf_enthalpy", "Required active.")
                )
            elif is_act and h_val is not None:
                active_h.append(h_val)
        if not issues:
            fallback_h = (sum(active_h) / len(active_h)) if active_h else 0.0
            for nid in network.leaf_node_ids:
                h_val = raw_leaf_h[nid]
                leaf_h[nid] = h_val if h_val is not None else fallback_h
    return leaf_nom, leaf_frac, leaf_h


def _compute_area_changes(
    network: ValidatedZoneNetworkSI,
    auto_node_area_changes: bool,
) -> dict[str, tuple[AreaChangeSpecSI, ...]]:
    eff_changes = {edge.edge_id: edge.area_changes for edge in network.edges}
    if not auto_node_area_changes:
        return eff_changes
    for node in network.nodes:
        if node.role == NodeRole.THROUGH and node.in_degree == 1 and node.out_degree == 1:
            in_edge = network.incoming_edges(node.node_id)[0]
            out_edge = network.outgoing_edges(node.node_id)[0]
            d_in = in_edge.pipe.inner_diameter_m
            d_out = out_edge.pipe.inner_diameter_m
            if abs(d_in - d_out) > 1e-9 and len(out_edge.area_changes) == 0:
                eff_changes[out_edge.edge_id] = (
                    AreaChangeSpecSI(
                        inlet_diameter_m=d_in,
                        outlet_diameter_m=d_out,
                        cone_angle_deg=180.0,
                    ),
                )
    return eff_changes


def solve_network_balance_si(request: NetworkBalanceInputSI) -> NetworkBalanceResultSI:
    """Solve steady-state mass, part-load, enthalpy, and through-node area changes on a zone."""
    issues: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []
    leaf_nom, leaf_frac, leaf_h = _validate_inputs(request, issues)
    if issues:
        raise NetworkBalanceError(issues)

    net = request.network
    in_map: dict[str, list[str]] = {n.node_id: [] for n in net.nodes}
    out_map: dict[str, list[str]] = {n.node_id: [] for n in net.nodes}
    edge_lookup = {e.edge_id: e for e in net.edges}
    node_lookup = {n.node_id: n for n in net.nodes}
    for edge in net.edges:
        out_map[edge.source_node_id].append(edge.edge_id)
        in_map[edge.target_node_id].append(edge.edge_id)

    node_nom: dict[str, float] = {}
    edge_nom: dict[str, float] = {}
    if net.archetype == TreeArchetype.DIVERGING:
        for nid in reversed(net.topological_node_order):
            if nid in leaf_nom:
                m_val = leaf_nom[nid]
            else:
                m_val = normalize_mass_flow_si(sum(edge_nom[eid] for eid in out_map[nid]))
            node_nom[nid] = m_val
            if in_map[nid]:
                edge_nom[in_map[nid][0]] = m_val
    else:
        for nid in net.topological_node_order:
            if nid in leaf_nom:
                m_val = leaf_nom[nid]
            else:
                m_val = normalize_mass_flow_si(sum(edge_nom[eid] for eid in in_map[nid]))
            node_nom[nid] = m_val
            if out_map[nid]:
                edge_nom[out_map[nid][0]] = m_val

    root_nom = node_nom[net.root_node_id]
    if request.root_check_mass_flow_kg_s is not None:
        chk = normalize_mass_flow_si(float(request.root_check_mass_flow_kg_s))
        tol = max(MASS_FLOW_ZERO_THRESHOLD_KG_S, 1e-6 * root_nom)
        if abs(root_nom - chk) > tol:
            msg = f"Root mass flow {root_nom:.6g} kg/s differs from check {chk:.6g} kg/s."
            raise NetworkBalanceError(
                [_err("root_check_mass_flow_kg_s", "root_flow_mismatch", msg)]
            )

    edge_active = {eid: m > MASS_FLOW_ZERO_THRESHOLD_KG_S for eid, m in edge_nom.items()}
    node_active = {nid: m > MASS_FLOW_ZERO_THRESHOLD_KG_S for nid, m in node_nom.items()}
    is_idle = not node_active[net.root_node_id]

    edge_dep_leaves: dict[str, list[str]] = {e.edge_id: [] for e in net.edges}
    for path in net.paths:
        if node_active[path.leaf_node_id]:
            for eid in path.edge_ids:
                edge_dep_leaves[eid].append(path.leaf_node_id)

    zone_frac = float(request.zone_min_load_fraction)
    edge_min: dict[str, float] = {}
    edge_eff_frac: dict[str, float] = {}
    for eid in net.topological_edge_order:
        if not edge_active[eid]:
            edge_min[eid] = 0.0
            edge_eff_frac[eid] = 1.0
        elif request.part_load_mode == PartLoadMode.PROPORTIONAL:
            edge_min[eid] = zone_frac * edge_nom[eid]
            edge_eff_frac[eid] = zone_frac
        else:
            m_min = min(leaf_frac[w] * leaf_nom[w] for w in edge_dep_leaves[eid])
            edge_min[eid] = m_min
            edge_eff_frac[eid] = m_min / edge_nom[eid]

    node_min: dict[str, float] = {}
    for nid in net.topological_node_order:
        if not node_active[nid]:
            node_min[nid] = 0.0
        elif nid in leaf_nom:
            if request.part_load_mode == PartLoadMode.PROPORTIONAL:
                node_min[nid] = zone_frac * leaf_nom[nid]
            else:
                node_min[nid] = leaf_frac[nid] * leaf_nom[nid]
        elif in_map[nid]:
            node_min[nid] = sum(edge_min[eid] for eid in in_map[nid])
        else:
            node_min[nid] = sum(edge_min[eid] for eid in out_map[nid])

    if is_idle:
        total_min = 0.0
    elif request.part_load_mode == PartLoadMode.PROPORTIONAL:
        total_min = zone_frac * root_nom
    else:
        total_min = min(
            leaf_frac[w] * leaf_nom[w] for w in net.leaf_node_ids if node_active[w]
        )

    node_h: dict[str, float] = {}
    edge_h_in: dict[str, float] = {}
    edge_h_out: dict[str, float] = {}
    root_h = float(request.root_enthalpy_j_kg) if request.root_enthalpy_j_kg is not None else 0.0
    for nid in net.topological_node_order:
        n_obj = node_lookup[nid]
        if n_obj.in_degree == 0:
            node_h[nid] = root_h if net.archetype == TreeArchetype.DIVERGING else leaf_h[nid]
        elif n_obj.in_degree == 1:
            node_h[nid] = edge_h_out[in_map[nid][0]]
        else:
            act_in = [eid for eid in in_map[nid] if edge_active[eid]]
            if act_in:
                num = sum(edge_nom[eid] * edge_h_out[eid] for eid in act_in)
                den = sum(edge_nom[eid] for eid in act_in)
                node_h[nid] = num / den
            else:
                node_h[nid] = sum(edge_h_out[eid] for eid in in_map[nid]) / len(in_map[nid])

        for eid in out_map[nid]:
            edge = edge_lookup[eid]
            h_in = node_h[nid]
            edge_h_in[eid] = h_in
            if edge_active[eid]:
                edge_h_out[eid] = h_in + edge.ambient_heat_w / edge_nom[eid]
            else:
                edge_h_out[eid] = h_in
                if abs(edge.ambient_heat_w) > 0.0:
                    warnings.append(
                        _warn(
                            eid,
                            "inactive_edge_heat_ignored",
                            "Ambient heat on inactive edge was ignored in enthalpy propagation.",
                        )
                    )

    eff_area = _compute_area_changes(net, request.auto_node_area_changes)
    balanced_nodes = tuple(
        BalancedNodeSI(
            node_id=nid,
            role=node_lookup[nid].role,
            nominal_mass_flow_kg_s=node_nom[nid],
            min_mass_flow_kg_s=node_min[nid],
            enthalpy_j_kg=node_h[nid],
            is_active=node_active[nid],
        )
        for nid in net.topological_node_order
    )
    balanced_edges = tuple(
        BalancedEdgeSI(
            edge_id=eid,
            source_node_id=edge_lookup[eid].source_node_id,
            target_node_id=edge_lookup[eid].target_node_id,
            nominal_mass_flow_kg_s=edge_nom[eid],
            min_mass_flow_kg_s=edge_min[eid],
            effective_min_load_fraction=edge_eff_frac[eid],
            is_active=edge_active[eid],
            inlet_enthalpy_j_kg=edge_h_in[eid],
            outlet_enthalpy_j_kg=edge_h_out[eid],
            effective_area_changes=eff_area[eid],
        )
        for eid in net.topological_edge_order
    )

    return NetworkBalanceResultSI(
        archetype=net.archetype,
        part_load_mode=request.part_load_mode,
        total_nominal_mass_flow_kg_s=root_nom,
        total_min_mass_flow_kg_s=total_min,
        is_idle=is_idle,
        nodes=balanced_nodes,
        edges=balanced_edges,
        warnings=tuple(warnings),
    )