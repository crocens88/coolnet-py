import math
from collections import deque
from dataclasses import dataclass
from enum import StrEnum
from itertools import pairwise
from typing import Final

import networkx as nx

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import CatalogError, PipeSnapshotSI, check_material_compatibility
from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.validation import LENGTH_TOLERANCE_M, ValidationIssue, ValidationSeverity

ELEVATION_CONSISTENCY_TOL_M: Final[float] = 1e-4


class NetworkTopologyError(ValueError):
    """Raised when a pressure-zone pipeline graph fails topological or elevation validation."""

    def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None:
        self.issues: tuple[ValidationIssue, ...] = tuple(issues)
        details = "; ".join(
            f"[{issue.code}] {issue.field}: {issue.message}" for issue in self.issues
        )
        super().__init__(f"Network topology validation failed: {details}")


class TreeArchetype(StrEnum):
    DIVERGING = "diverging"
    CONVERGING = "converging"


class NodeRole(StrEnum):
    SOURCE = "source"
    SINK = "sink"
    THROUGH = "through"
    JUNCTION = "junction"


@dataclass(frozen=True, slots=True)
class NetworkNodeInputSI:
    node_id: str
    role: NodeRole
    label: str = ""
    elevation_m: float | None = None


@dataclass(frozen=True, slots=True)
class NetworkEdgeInputSI:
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


@dataclass(frozen=True, slots=True)
class ZoneNetworkInputSI:
    zone: PipelineZone
    nodes: tuple[NetworkNodeInputSI, ...]
    edges: tuple[NetworkEdgeInputSI, ...]
    fluid_name: str | None = None
    secondary_fluid: SecondaryFluidSpecSI | None = None
    archetype_hint: TreeArchetype | None = None


@dataclass(frozen=True, slots=True)
class ValidatedNetworkNodeSI:
    node_id: str
    role: NodeRole
    label: str
    elevation_m: float
    in_degree: int
    out_degree: int
    is_root: bool
    is_leaf: bool


@dataclass(frozen=True, slots=True)
class ValidatedNetworkEdgeSI:
    edge_id: str
    source_node_id: str
    target_node_id: str
    pipe: PipeSnapshotSI
    length_m: float
    elevation_change_m: float
    fittings: tuple[InstalledFittingSI, ...]
    area_changes: tuple[AreaChangeSpecSI, ...]
    zeta_extra: float
    ambient_heat_w: float


@dataclass(frozen=True, slots=True)
class RootToLeafPathSI:
    leaf_node_id: str
    node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    total_length_m: float
    total_elevation_change_m: float


@dataclass(frozen=True, slots=True)
class ValidatedZoneNetworkSI:
    zone: PipelineZone
    archetype: TreeArchetype
    fluid_name: str | None
    secondary_fluid: SecondaryFluidSpecSI | None
    root_node_id: str
    leaf_node_ids: tuple[str, ...]
    topological_node_order: tuple[str, ...]
    topological_edge_order: tuple[str, ...]
    nodes: tuple[ValidatedNetworkNodeSI, ...]
    edges: tuple[ValidatedNetworkEdgeSI, ...]
    paths: tuple[RootToLeafPathSI, ...]
    warnings: tuple[ValidationIssue, ...] = ()

    def get_node(self, node_id: str) -> ValidatedNetworkNodeSI:
        for node in self.nodes:
            if node.node_id == node_id:
                return node
        raise KeyError(f"Unknown node_id: {node_id!r}")

    def get_edge(self, edge_id: str) -> ValidatedNetworkEdgeSI:
        for edge in self.edges:
            if edge.edge_id == edge_id:
                return edge
        raise KeyError(f"Unknown edge_id: {edge_id!r}")

    def incoming_edges(self, node_id: str) -> tuple[ValidatedNetworkEdgeSI, ...]:
        self.get_node(node_id)
        return tuple(edge for edge in self.edges if edge.target_node_id == node_id)

    def outgoing_edges(self, node_id: str) -> tuple[ValidatedNetworkEdgeSI, ...]:
        self.get_node(node_id)
        return tuple(edge for edge in self.edges if edge.source_node_id == node_id)


def _err(field: str, code: str, message: str) -> ValidationIssue:
    return ValidationIssue(
        field=field,
        code=code,
        message=message,
        severity=ValidationSeverity.ERROR,
    )


def _is_finite_real(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_fluid(network: ZoneNetworkInputSI, issues: list[ValidationIssue]) -> str | None:
    if network.zone == PipelineZone.SECONDARY_FLUID:
        if network.secondary_fluid is None:
            issues.append(
                _err("secondary_fluid", "missing_secondary_fluid", "Required for secondary zone.")
            )
        if network.fluid_name is not None:
            issues.append(
                _err("fluid_name", "unexpected_fluid_name", "Must be None for secondary zone.")
            )
        return None
    if network.secondary_fluid is not None:
        issues.append(_err("secondary_fluid", "unexpected_secondary_fluid", "Must be None here."))
    if not isinstance(network.fluid_name, str) or not network.fluid_name.strip():
        issues.append(_err("fluid_name", "missing_fluid_name", "Non-empty fluid_name is required."))
        return None
    return network.fluid_name.strip()


def _validate_nodes_and_edges(
    network: ZoneNetworkInputSI,
    fluid_name: str | None,
    issues: list[ValidationIssue],
) -> tuple[dict[str, NetworkNodeInputSI], dict[str, NetworkEdgeInputSI]]:
    if len(network.nodes) < 2:
        issues.append(_err("nodes", "too_few_nodes", "At least 2 nodes are required."))
    if len(network.edges) < 1:
        issues.append(_err("edges", "too_few_edges", "At least 1 edge is required."))

    node_map: dict[str, NetworkNodeInputSI] = {}
    for idx, node in enumerate(network.nodes):
        if not isinstance(node.node_id, str) or not node.node_id.strip():
            issues.append(
                _err(f"nodes[{idx}].node_id", "invalid_node_id", "Must be non-empty string.")
            )
            continue
        if node.node_id != node.node_id.strip():
            issues.append(_err(f"nodes[{idx}].node_id", "untrimmed_node_id", "Must be trimmed."))
            continue
        if node.node_id in node_map:
            issues.append(_err(node.node_id, "duplicate_node_id", "Duplicate node_id."))
            continue
        if node.elevation_m is not None and not _is_finite_real(node.elevation_m):
            issues.append(_err(f"{node.node_id}.elevation_m", "invalid_number", "Must be finite."))
        node_map[node.node_id] = node

    edge_map: dict[str, NetworkEdgeInputSI] = {}
    seen_pairs: dict[frozenset[str], str] = {}
    for idx, edge in enumerate(network.edges):
        if not isinstance(edge.edge_id, str) or not edge.edge_id.strip():
            issues.append(
                _err(f"edges[{idx}].edge_id", "invalid_edge_id", "Must be non-empty string.")
            )
            continue
        if edge.edge_id != edge.edge_id.strip():
            issues.append(_err(f"edges[{idx}].edge_id", "untrimmed_edge_id", "Must be trimmed."))
            continue
        eid = edge.edge_id
        if eid in edge_map:
            issues.append(_err(eid, "duplicate_edge_id", "Duplicate edge_id."))
            continue
        if not _is_finite_real(edge.length_m) or float(edge.length_m) <= 0.0:
            issues.append(_err(f"{eid}.length_m", "invalid_length", "Must be finite and > 0."))
        if edge.elevation_change_m is not None and not _is_finite_real(edge.elevation_change_m):
            issues.append(_err(f"{eid}.elevation_change_m", "invalid_number", "Must be finite."))
        if not _is_finite_real(edge.zeta_extra) or float(edge.zeta_extra) < 0.0:
            issues.append(_err(f"{eid}.zeta_extra", "invalid_zeta_extra", "Must be finite >= 0."))
        if not _is_finite_real(edge.ambient_heat_w):
            issues.append(_err(f"{eid}.ambient_heat_w", "invalid_number", "Must be finite."))
        if edge.source_node_id not in node_map:
            issues.append(_err(f"{eid}.source_node_id", "unknown_node", "Source node not found."))
        if edge.target_node_id not in node_map:
            issues.append(_err(f"{eid}.target_node_id", "unknown_node", "Target node not found."))
        if edge.source_node_id == edge.target_node_id:
            issues.append(_err(eid, "self_loop", "Self-loops are forbidden."))
        else:
            pair = frozenset((edge.source_node_id, edge.target_node_id))
            if pair in seen_pairs:
                issues.append(_err(eid, "parallel_edge", f"Duplicates pair of {seen_pairs[pair]}."))
            else:
                seen_pairs[pair] = eid
        if fluid_name is not None:
            try:
                check_material_compatibility(
                    edge.pipe.incompatible_fluids,
                    fluid_name,
                    edge.pipe.material_name,
                )
            except CatalogError as exc:
                issues.append(_err(eid, "incompatible_material", str(exc)))
        edge_map[eid] = edge
    return node_map, edge_map


def _build_and_check_tree(
    node_map: dict[str, NetworkNodeInputSI],
    edge_map: dict[str, NetworkEdgeInputSI],
    issues: list[ValidationIssue],
) -> nx.DiGraph:
    graph: nx.DiGraph = nx.DiGraph()
    for nid in sorted(node_map):
        graph.add_node(nid)
    for eid in sorted(edge_map):
        edge = edge_map[eid]
        graph.add_edge(edge.source_node_id, edge.target_node_id, edge_id=eid)

    if not nx.is_weakly_connected(graph):
        comps = [sorted(c) for c in nx.weakly_connected_components(graph)]
        issues.append(_err("graph", "disconnected_graph", f"Graph has {len(comps)} components."))
    if graph.number_of_edges() != graph.number_of_nodes() - 1:
        undirected = graph.to_undirected()
        cycles = nx.cycle_basis(undirected)
        for cycle in cycles:
            cycle_edges = [
                undirected.edges[u, v]["edge_id"] for u, v in pairwise([*cycle, cycle[0]])
            ]
            issues.append(_err("graph", "cycle_detected", f"Cycle edges: {', '.join(cycle_edges)}"))
        if not cycles:
            issues.append(_err("graph", "not_a_tree", "Tree requires |E| == |V| - 1."))
    return graph


def _classify_and_verify_roles(
    graph: nx.DiGraph,
    node_map: dict[str, NetworkNodeInputSI],
    archetype_hint: TreeArchetype | None,
    issues: list[ValidationIssue],
) -> tuple[TreeArchetype, str, tuple[str, ...]]:
    in_deg = dict(graph.in_degree())
    out_deg = dict(graph.out_degree())
    zero_in = [n for n, d in in_deg.items() if d == 0]
    zero_out = [n for n, d in out_deg.items() if d == 0]

    is_div = len(zero_in) == 1 and all(in_deg[n] == 1 for n in node_map if n != zero_in[0])
    is_conv = len(zero_out) == 1 and all(out_deg[n] == 1 for n in node_map if n != zero_out[0])

    if is_div and is_conv:
        archetype = archetype_hint or TreeArchetype.DIVERGING
    elif is_div:
        if archetype_hint == TreeArchetype.CONVERGING:
            issues.append(_err("archetype_hint", "archetype_mismatch", "Graph is diverging."))
        archetype = TreeArchetype.DIVERGING
    elif is_conv:
        if archetype_hint == TreeArchetype.DIVERGING:
            issues.append(_err("archetype_hint", "archetype_mismatch", "Graph is converging."))
        archetype = TreeArchetype.CONVERGING
    else:
        issues.append(_err("graph", "invalid_tree_orientation", "Not a diverging/converging tree."))
        raise NetworkTopologyError(issues)

    root_id = zero_in[0] if archetype == TreeArchetype.DIVERGING else zero_out[0]
    leaves = tuple(sorted(zero_out if archetype == TreeArchetype.DIVERGING else zero_in))

    for nid in sorted(node_map):
        node = node_map[nid]
        if archetype == TreeArchetype.DIVERGING:
            if in_deg[nid] == 0:
                expected = NodeRole.SOURCE
            elif out_deg[nid] == 0:
                expected = NodeRole.SINK
            elif out_deg[nid] == 1:
                expected = NodeRole.THROUGH
            else:
                expected = NodeRole.JUNCTION
        else:
            if out_deg[nid] == 0:
                expected = NodeRole.SINK
            elif in_deg[nid] == 0:
                expected = NodeRole.SOURCE
            elif in_deg[nid] == 1:
                expected = NodeRole.THROUGH
            else:
                expected = NodeRole.JUNCTION
        if node.role != expected:
            issues.append(
                _err(nid, "role_degree_mismatch", f"Expected {expected.value}, got {node.role}.")
            )
    return archetype, root_id, leaves


def _resolve_elevations(
    node_map: dict[str, NetworkNodeInputSI],
    edge_map: dict[str, NetworkEdgeInputSI],
    root_id: str,
    issues: list[ValidationIssue],
) -> tuple[dict[str, float], dict[str, float]]:
    adj: dict[str, list[tuple[str, str, float]]] = {nid: [] for nid in sorted(node_map)}
    for eid in sorted(edge_map):
        edge = edge_map[eid]
        adj[edge.source_node_id].append((edge.target_node_id, eid, 1.0))
        adj[edge.target_node_id].append((edge.source_node_id, eid, -1.0))

    anchored = {
        nid: float(n.elevation_m)
        for nid, n in sorted(node_map.items())
        if n.elevation_m is not None
    }
    resolved_z: dict[str, float] = dict(anchored) if anchored else {root_id: 0.0}
    resolved_dz: dict[str, float] = {}

    # Phase 1: propagate known elevations across edges with explicit elevation_change_m.
    queue: deque[str] = deque(sorted(resolved_z))
    while queue:
        curr = queue.popleft()
        for nxt, eid, sign in adj[curr]:
            edge = edge_map[eid]
            if edge.elevation_change_m is None or eid in resolved_dz:
                continue
            dz = float(edge.elevation_change_m)
            if nxt in resolved_z:
                implied = resolved_z[edge.target_node_id] - resolved_z[edge.source_node_id]
                if abs(implied - dz) > ELEVATION_CONSISTENCY_TOL_M:
                    msg = f"Expected dz={implied:.6g}, got {dz}."
                    issues.append(_err(eid, "elevation_inconsistency", msg))
                resolved_dz[eid] = dz
            else:
                resolved_z[nxt] = resolved_z[curr] + sign * dz
                resolved_dz[eid] = dz
                queue.append(nxt)

    # Phase 2: deterministic BFS to resolve remaining edges (default dz = 0.0 m).
    start = min(anchored) if anchored else root_id
    bfs_queue: deque[str] = deque([start])
    visited_nodes: set[str] = {start}
    while bfs_queue:
        curr = bfs_queue.popleft()
        for nxt, eid, sign in adj[curr]:
            edge = edge_map[eid]
            if eid not in resolved_dz:
                if nxt in resolved_z:
                    implied = resolved_z[edge.target_node_id] - resolved_z[edge.source_node_id]
                    if edge.elevation_change_m is None:
                        resolved_dz[eid] = implied
                    else:
                        dz = float(edge.elevation_change_m)
                        if abs(implied - dz) > ELEVATION_CONSISTENCY_TOL_M:
                            msg = f"dz mismatch: {implied:.6g} vs {dz}"
                            issues.append(_err(eid, "elevation_inconsistency", msg))
                        resolved_dz[eid] = dz
                else:
                    dz = 0.0 if edge.elevation_change_m is None else float(edge.elevation_change_m)
                    resolved_z[nxt] = resolved_z[curr] + sign * dz
                    resolved_dz[eid] = dz
            if nxt not in visited_nodes:
                visited_nodes.add(nxt)
                bfs_queue.append(nxt)

    for eid in sorted(edge_map):
        edge = edge_map[eid]
        dz = resolved_dz[eid]
        if abs(dz) > float(edge.length_m) + LENGTH_TOLERANCE_M:
            issues.append(
                _err(eid, "elevation_exceeds_length", f"|dz|={abs(dz)} exceeds L={edge.length_m}.")
            )
    return resolved_z, resolved_dz


def validate_zone_network_si(network: ZoneNetworkInputSI) -> ValidatedZoneNetworkSI:
    """Validate a single-zone pipeline tree and compute deterministic topology and elevations."""
    issues: list[ValidationIssue] = []
    fluid_name = _validate_fluid(network, issues)
    node_map, edge_map = _validate_nodes_and_edges(network, fluid_name, issues)
    if issues:
        raise NetworkTopologyError(issues)

    graph = _build_and_check_tree(node_map, edge_map, issues)
    if issues:
        raise NetworkTopologyError(issues)

    archetype, root_id, leaf_ids = _classify_and_verify_roles(
        graph, node_map, network.archetype_hint, issues
    )
    if issues:
        raise NetworkTopologyError(issues)

    resolved_z, resolved_dz = _resolve_elevations(node_map, edge_map, root_id, issues)
    if issues:
        raise NetworkTopologyError(issues)

    topo_nodes = tuple(nx.lexicographical_topological_sort(graph))
    pos = {nid: idx for idx, nid in enumerate(topo_nodes)}
    topo_edges = tuple(
        sorted(
            edge_map,
            key=lambda eid: (
                pos[edge_map[eid].source_node_id],
                pos[edge_map[eid].target_node_id],
                eid,
            ),
        )
    )
    in_deg = dict(graph.in_degree())
    out_deg = dict(graph.out_degree())
    leaf_set = set(leaf_ids)

    validated_nodes = tuple(
        ValidatedNetworkNodeSI(
            node_id=nid,
            role=node_map[nid].role,
            label=node_map[nid].label,
            elevation_m=resolved_z[nid],
            in_degree=in_deg[nid],
            out_degree=out_deg[nid],
            is_root=(nid == root_id),
            is_leaf=(nid in leaf_set),
        )
        for nid in topo_nodes
    )
    validated_edges = tuple(
        ValidatedNetworkEdgeSI(
            edge_id=eid,
            source_node_id=edge_map[eid].source_node_id,
            target_node_id=edge_map[eid].target_node_id,
            pipe=edge_map[eid].pipe,
            length_m=float(edge_map[eid].length_m),
            elevation_change_m=resolved_dz[eid],
            fittings=edge_map[eid].fittings,
            area_changes=edge_map[eid].area_changes,
            zeta_extra=float(edge_map[eid].zeta_extra),
            ambient_heat_w=float(edge_map[eid].ambient_heat_w),
        )
        for eid in topo_edges
    )
    validated_edge_map = {e.edge_id: e for e in validated_edges}

    paths: list[RootToLeafPathSI] = []
    for leaf_id in leaf_ids:
        start_n, end_n = (
            (root_id, leaf_id) if archetype == TreeArchetype.DIVERGING else (leaf_id, root_id)
        )
        p_nodes = tuple(nx.shortest_path(graph, start_n, end_n))
        p_edges = tuple(graph.edges[u, v]["edge_id"] for u, v in pairwise(p_nodes))
        paths.append(
            RootToLeafPathSI(
                leaf_node_id=leaf_id,
                node_ids=p_nodes,
                edge_ids=p_edges,
                total_length_m=sum(validated_edge_map[eid].length_m for eid in p_edges),
                total_elevation_change_m=resolved_z[p_nodes[-1]] - resolved_z[p_nodes[0]],
            )
        )

    return ValidatedZoneNetworkSI(
        zone=network.zone,
        archetype=archetype,
        fluid_name=fluid_name,
        secondary_fluid=network.secondary_fluid,
        root_node_id=root_id,
        leaf_node_ids=leaf_ids,
        topological_node_order=topo_nodes,
        topological_edge_order=topo_edges,
        nodes=validated_nodes,
        edges=validated_edges,
        paths=tuple(paths),
    )