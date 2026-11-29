"""Headless, immutable 2D/SI graph editing operations for pipeline zones."""

# Patch note: sorted stdlib imports for ruff I001 and moved the default
# layout origin CanvasPoint2D(0.0, 0.0) into a module-level constant to
# satisfy ruff B008 while preserving the exact default value.

from __future__ import annotations

import math
from collections import deque
from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import Final

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import FittingSnapshotSI
from coolnet.core.network_topology import NodeRole
from coolnet.core.validation import LENGTH_TOLERANCE_M
from coolnet.project.models import (
    CanvasPoint2D,
    ProjectEdgeSI,
    ProjectModelError,
    ProjectNodeSI,
    ProjectZoneSI,
    validate_zone_document_si,
)
from coolnet.ui.canvas_geometry import (
    DEFAULT_GRID_STEP,
    CanvasGeometryError,
    count_orthogonal_bends,
    normalize_orthogonal_waypoints,
    resolve_edge_polyline,
    snap_point_to_grid,
    split_polyline_at_alpha,
)

DEFAULT_MIN_SEGMENT_LENGTH_M: Final[float] = 1e-3
DEFAULT_SPLIT_ALPHA_MIN: Final[float] = 1e-3
DEFAULT_LAYOUT_LAYER_SPACING: Final[float] = 180.0
DEFAULT_LAYOUT_BRANCH_SPACING: Final[float] = 120.0
_DEFAULT_LAYOUT_ORIGIN: Final[CanvasPoint2D] = CanvasPoint2D(0.0, 0.0)


class GraphEditingError(ValueError):
    """Raised when a 2D/topological graph editing operation violates domain invariants."""


@dataclass(frozen=True, slots=True)
class EdgeSplitResult:
    """Result of splitting a single pipe edge into two sequential edges."""

    zone: ProjectZoneSI
    removed_edge_id: str
    new_node_id: str
    first_edge_id: str
    second_edge_id: str
    clamped_alpha: float


@dataclass(frozen=True, slots=True)
class EdgeBendComparison:
    """Comparison between geometric 2D orthogonal bends and installed 90-degree elbows."""

    edge_id: str
    bends_2d: int
    installed_elbows_90: int
    discrepancy: int


def _validate_finite_float(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GraphEditingError(f"{name} must be a finite number.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise GraphEditingError(f"{name} must be finite.")
    return numeric


def _validate_positive_float(value: float, name: str) -> float:
    numeric = _validate_finite_float(value, name)
    if numeric <= 0.0:
        raise GraphEditingError(f"{name} must be strictly positive.")
    return numeric


def _validate_zone(zone: ProjectZoneSI) -> ProjectZoneSI:
    try:
        validate_zone_document_si(zone)
    except ProjectModelError as exc:
        raise GraphEditingError(str(exc)) from exc
    return zone


def _generate_unique_id(base: str, used_ids: set[str]) -> str:
    if base not in used_ids:
        return base
    counter = 2
    while f"{base}_{counter}" in used_ids:
        counter += 1
    return f"{base}_{counter}"


def _resolve_custom_or_generated_id(
    requested: str | None,
    base: str,
    used_ids: set[str],
    kind: str,
) -> str:
    if requested is None:
        return _generate_unique_id(base, used_ids)
    if not isinstance(requested, str) or not requested.strip():
        raise GraphEditingError(f"{kind} must be a non-empty string.")
    if requested in used_ids:
        raise GraphEditingError(f"{kind} '{requested}' collides with an existing identifier.")
    return requested


def _is_elbow_90_fitting(fitting: FittingSnapshotSI) -> bool:
    category_id_name = f"{fitting.category} {fitting.fitting_id} {fitting.name}".lower()
    id_name = f"{fitting.fitting_id} {fitting.name}".lower()
    has_elbow_keyword = any(token in category_id_name for token in ("elbow", "kolano", "bend"))
    has_90 = "90" in id_name
    has_45 = "45" in id_name
    return has_elbow_keyword and has_90 and not has_45


def _edge_bends_2d(
    zone: ProjectZoneSI,
    edge: ProjectEdgeSI,
    *,
    grid_step: float | None,
) -> int:
    node_map = {node.node_id: node for node in zone.nodes}
    src = node_map.get(edge.source_node_id)
    dst = node_map.get(edge.target_node_id)
    if src is None or dst is None or src.canvas_pos is None or dst.canvas_pos is None:
        raise GraphEditingError(
            f"Edge '{edge.edge_id}' requires 2D canvas positions on both endpoints."
        )
    try:
        polyline = resolve_edge_polyline(zone, edge, grid_step=grid_step)
        return count_orthogonal_bends(polyline)
    except CanvasGeometryError as exc:
        raise GraphEditingError(str(exc)) from exc


def split_edge_with_node(
    zone: ProjectZoneSI,
    edge_id: str,
    *,
    alpha: float = 0.5,
    new_node_id: str | None = None,
    first_edge_id: str | None = None,
    second_edge_id: str | None = None,
    new_node_role: NodeRole = NodeRole.JUNCTION,
    new_node_label: str = "",
    min_segment_length_m: float = DEFAULT_MIN_SEGMENT_LENGTH_M,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> EdgeSplitResult:
    """Split an edge by inserting a new node at proportion alpha while preserving invariants."""
    edge_index: int | None = None
    target_edge: ProjectEdgeSI | None = None
    for idx, candidate in enumerate(zone.edges):
        if candidate.edge_id == edge_id:
            edge_index = idx
            target_edge = candidate
            break
    if target_edge is None or edge_index is None:
        raise GraphEditingError(f"Edge '{edge_id}' does not exist in zone '{zone.zone_id}'.")

    alpha_f = _validate_finite_float(alpha, "alpha")
    if alpha_f < 0.0 or alpha_f > 1.0:
        raise GraphEditingError("alpha must be within [0.0, 1.0].")

    min_seg_f = _validate_finite_float(min_segment_length_m, "min_segment_length_m")
    if min_seg_f < LENGTH_TOLERANCE_M:
        raise GraphEditingError(
            f"min_segment_length_m must be at least {LENGTH_TOLERANCE_M} m."
        )

    grid_step_f: float | None = None
    if grid_step is not None:
        grid_step_f = _validate_positive_float(grid_step, "grid_step")

    if target_edge.length_m < 2.0 * min_seg_f:
        raise GraphEditingError(
            f"Edge '{edge_id}' length ({target_edge.length_m} m) is shorter than "
            f"2 * min_segment_length_m ({2.0 * min_seg_f} m)."
        )

    alpha_min = max(DEFAULT_SPLIT_ALPHA_MIN, min_seg_f / target_edge.length_m)
    alpha_eff = min(1.0 - alpha_min, max(alpha_min, alpha_f))

    existing_node_ids = {node.node_id for node in zone.nodes}
    resolved_node_id = _resolve_custom_or_generated_id(
        new_node_id,
        f"{edge_id}_node",
        existing_node_ids,
        "new_node_id",
    )

    used_edge_ids = {edge.edge_id for edge in zone.edges if edge.edge_id != edge_id}
    if first_edge_id is not None and second_edge_id is not None and first_edge_id == second_edge_id:
        raise GraphEditingError("first_edge_id and second_edge_id must be distinct.")

    reserved_for_first = set(used_edge_ids)
    if second_edge_id is not None:
        reserved_for_first.add(second_edge_id)
    resolved_first_id = _resolve_custom_or_generated_id(
        first_edge_id,
        f"{edge_id}_a",
        reserved_for_first,
        "first_edge_id",
    )

    reserved_for_second = set(used_edge_ids)
    reserved_for_second.add(resolved_first_id)
    resolved_second_id = _resolve_custom_or_generated_id(
        second_edge_id,
        f"{edge_id}_b",
        reserved_for_second,
        "second_edge_id",
    )

    first_length_m = alpha_eff * target_edge.length_m
    if first_length_m < min_seg_f:
        first_length_m = min_seg_f
    second_length_m = target_edge.length_m - first_length_m
    if second_length_m < min_seg_f:
        second_length_m = min_seg_f
        first_length_m = target_edge.length_m - second_length_m

    if target_edge.elevation_change_m is not None:
        first_dz_m: float | None = alpha_eff * target_edge.elevation_change_m
        second_dz_m: float | None = target_edge.elevation_change_m - first_dz_m
    else:
        first_dz_m = None
        second_dz_m = None

    first_heat_w = alpha_eff * target_edge.ambient_heat_w
    second_heat_w = target_edge.ambient_heat_w - first_heat_w

    node_map = {node.node_id: node for node in zone.nodes}
    src_node = node_map[target_edge.source_node_id]
    dst_node = node_map[target_edge.target_node_id]

    if src_node.elevation_m is not None and dst_node.elevation_m is not None:
        new_elevation_m: float | None = src_node.elevation_m + alpha_eff * (
            dst_node.elevation_m - src_node.elevation_m
        )
    else:
        new_elevation_m = None

    if src_node.canvas_pos is not None and dst_node.canvas_pos is not None:
        try:
            polyline = resolve_edge_polyline(zone, target_edge, grid_step=grid_step_f)
            split_point, poly_first, poly_second = split_polyline_at_alpha(polyline, alpha_eff)
        except CanvasGeometryError as exc:
            raise GraphEditingError(str(exc)) from exc
        new_canvas_pos: CanvasPoint2D | None = split_point
        first_waypoints = poly_first[1:-1]
        second_waypoints = poly_second[1:-1]
    else:
        new_canvas_pos = None
        first_waypoints = ()
        second_waypoints = ()

    new_node = ProjectNodeSI(
        node_id=resolved_node_id,
        role=new_node_role,
        label=new_node_label,
        elevation_m=new_elevation_m,
        canvas_pos=new_canvas_pos,
    )
    first_edge = ProjectEdgeSI(
        edge_id=resolved_first_id,
        source_node_id=target_edge.source_node_id,
        target_node_id=resolved_node_id,
        pipe=target_edge.pipe,
        length_m=first_length_m,
        elevation_change_m=first_dz_m,
        fittings=target_edge.fittings,
        area_changes=target_edge.area_changes,
        zeta_extra=target_edge.zeta_extra,
        ambient_heat_w=first_heat_w,
        waypoints=first_waypoints,
    )
    second_edge = ProjectEdgeSI(
        edge_id=resolved_second_id,
        source_node_id=resolved_node_id,
        target_node_id=target_edge.target_node_id,
        pipe=target_edge.pipe,
        length_m=second_length_m,
        elevation_change_m=second_dz_m,
        fittings=(),
        area_changes=(),
        zeta_extra=0.0,
        ambient_heat_w=second_heat_w,
        waypoints=second_waypoints,
    )

    new_nodes = (*zone.nodes, new_node)
    new_edges = (
        *zone.edges[:edge_index],
        first_edge,
        second_edge,
        *zone.edges[edge_index + 1 :],
    )
    new_zone = _validate_zone(replace(zone, nodes=new_nodes, edges=new_edges))

    return EdgeSplitResult(
        zone=new_zone,
        removed_edge_id=edge_id,
        new_node_id=resolved_node_id,
        first_edge_id=resolved_first_id,
        second_edge_id=resolved_second_id,
        clamped_alpha=alpha_eff,
    )


def move_nodes(
    zone: ProjectZoneSI,
    node_ids: Collection[str],
    dx: float,
    dy: float,
    *,
    snap_to_grid: bool = False,
    grid_step: float = DEFAULT_GRID_STEP,
) -> ProjectZoneSI:
    """Move selected nodes in 2D canvas coordinates without altering any physical SI parameters."""
    dx_f = _validate_finite_float(dx, "dx")
    dy_f = _validate_finite_float(dy, "dy")
    grid_step_f = _validate_positive_float(grid_step, "grid_step")

    moved_set = set(node_ids)
    if not moved_set:
        return zone

    node_map = {node.node_id: node for node in zone.nodes}
    unknown = sorted(nid for nid in moved_set if nid not in node_map)
    if unknown:
        raise GraphEditingError(f"Unknown node_ids in move_nodes: {', '.join(unknown)}.")

    for nid in sorted(moved_set):
        if node_map[nid].canvas_pos is None:
            raise GraphEditingError(f"Node '{nid}' has no 2D canvas_pos and cannot be moved.")

    new_nodes_list: list[ProjectNodeSI] = []
    updated_pos_map: dict[str, CanvasPoint2D | None] = {}
    for node in zone.nodes:
        if node.node_id in moved_set:
            assert node.canvas_pos is not None
            shifted = CanvasPoint2D(node.canvas_pos.x + dx_f, node.canvas_pos.y + dy_f)
            if snap_to_grid:
                shifted = snap_point_to_grid(shifted, grid_step=grid_step_f, enabled=True)
            new_node = replace(node, canvas_pos=shifted)
            new_nodes_list.append(new_node)
            updated_pos_map[node.node_id] = shifted
        else:
            new_nodes_list.append(node)
            updated_pos_map[node.node_id] = node.canvas_pos

    new_edges_list: list[ProjectEdgeSI] = []
    route_grid_step = grid_step_f if snap_to_grid else None
    for edge in zone.edges:
        src_moved = edge.source_node_id in moved_set
        dst_moved = edge.target_node_id in moved_set
        if src_moved and dst_moved:
            shifted_waypoints: list[CanvasPoint2D] = []
            for wp in edge.waypoints:
                shifted_wp = CanvasPoint2D(wp.x + dx_f, wp.y + dy_f)
                if snap_to_grid:
                    shifted_wp = snap_point_to_grid(shifted_wp, grid_step=grid_step_f, enabled=True)
                shifted_waypoints.append(shifted_wp)
            new_edges_list.append(replace(edge, waypoints=tuple(shifted_waypoints)))
        elif src_moved != dst_moved:
            new_start = updated_pos_map[edge.source_node_id]
            new_end = updated_pos_map[edge.target_node_id]
            if new_start is not None and new_end is not None:
                try:
                    new_wps = normalize_orthogonal_waypoints(
                        new_start,
                        new_end,
                        (),
                        grid_step=route_grid_step,
                    )
                except CanvasGeometryError as exc:
                    raise GraphEditingError(str(exc)) from exc
                new_edges_list.append(replace(edge, waypoints=new_wps))
            else:
                new_edges_list.append(replace(edge, waypoints=()))
        else:
            new_edges_list.append(edge)

    return _validate_zone(
        replace(zone, nodes=tuple(new_nodes_list), edges=tuple(new_edges_list))
    )


def delete_elements(
    zone: ProjectZoneSI,
    *,
    node_ids: Collection[str] = (),
    edge_ids: Collection[str] = (),
) -> ProjectZoneSI:
    """Delete nodes and edges with cascading removal of incident edges and leaf boundaries."""
    node_set = set(node_ids)
    edge_set = set(edge_ids)

    existing_node_ids = {node.node_id for node in zone.nodes}
    unknown_nodes = sorted(nid for nid in node_set if nid not in existing_node_ids)
    if unknown_nodes:
        raise GraphEditingError(f"Unknown node_ids in delete_elements: {', '.join(unknown_nodes)}.")

    existing_edge_ids = {edge.edge_id for edge in zone.edges}
    unknown_edges = sorted(eid for eid in edge_set if eid not in existing_edge_ids)
    if unknown_edges:
        raise GraphEditingError(f"Unknown edge_ids in delete_elements: {', '.join(unknown_edges)}.")

    if not node_set and not edge_set:
        return zone

    new_nodes = tuple(node for node in zone.nodes if node.node_id not in node_set)
    new_edges = tuple(
        edge
        for edge in zone.edges
        if edge.edge_id not in edge_set
        and edge.source_node_id not in node_set
        and edge.target_node_id not in node_set
    )

    calc = zone.calculation
    new_calc = replace(
        calc,
        leaf_flows=tuple(item for item in calc.leaf_flows if item.node_id not in node_set),
        leaf_thermal_specs=tuple(
            item for item in calc.leaf_thermal_specs if item.node_id not in node_set
        ),
        leaf_pressure_limits=tuple(
            item for item in calc.leaf_pressure_limits if item.node_id not in node_set
        ),
    )
    return _validate_zone(replace(zone, nodes=new_nodes, edges=new_edges, calculation=new_calc))


def compare_edge_bends_to_elbows(
    zone: ProjectZoneSI,
    edge_id: str,
    *,
    elbow_fitting_ids: Collection[str] | None = None,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> EdgeBendComparison:
    """Compare 2D orthogonal bends of an edge against installed 90-degree elbows."""
    target_edge = next((edge for edge in zone.edges if edge.edge_id == edge_id), None)
    if target_edge is None:
        raise GraphEditingError(f"Edge '{edge_id}' does not exist in zone '{zone.zone_id}'.")

    grid_step_f: float | None = None
    if grid_step is not None:
        grid_step_f = _validate_positive_float(grid_step, "grid_step")

    bends_2d = _edge_bends_2d(zone, target_edge, grid_step=grid_step_f)

    if elbow_fitting_ids is not None:
        allowed_ids = set(elbow_fitting_ids)
        installed_elbows_90 = sum(
            item.count for item in target_edge.fittings if item.fitting.fitting_id in allowed_ids
        )
    else:
        installed_elbows_90 = sum(
            item.count for item in target_edge.fittings if _is_elbow_90_fitting(item.fitting)
        )

    return EdgeBendComparison(
        edge_id=edge_id,
        bends_2d=bends_2d,
        installed_elbows_90=installed_elbows_90,
        discrepancy=bends_2d - installed_elbows_90,
    )


def sync_edge_elbows_to_bends(
    zone: ProjectZoneSI,
    edge_id: str,
    elbow_snapshot: FittingSnapshotSI,
    *,
    grid_step: float | None = DEFAULT_GRID_STEP,
) -> ProjectZoneSI:
    """Synchronize the count of a specified 90-degree elbow fitting to match 2D route bends."""
    edge_index: int | None = None
    target_edge: ProjectEdgeSI | None = None
    for idx, candidate in enumerate(zone.edges):
        if candidate.edge_id == edge_id:
            edge_index = idx
            target_edge = candidate
            break
    if target_edge is None or edge_index is None:
        raise GraphEditingError(f"Edge '{edge_id}' does not exist in zone '{zone.zone_id}'.")

    grid_step_f: float | None = None
    if grid_step is not None:
        grid_step_f = _validate_positive_float(grid_step, "grid_step")

    bends_2d = _edge_bends_2d(zone, target_edge, grid_step=grid_step_f)

    kept_fittings = [
        item
        for item in target_edge.fittings
        if item.fitting.fitting_id != elbow_snapshot.fitting_id
    ]
    if bends_2d > 0:
        kept_fittings.append(InstalledFittingSI(fitting=elbow_snapshot, count=bends_2d))

    updated_edge = replace(target_edge, fittings=tuple(kept_fittings))
    new_edges = (
        *zone.edges[:edge_index],
        updated_edge,
        *zone.edges[edge_index + 1 :],
    )
    return _validate_zone(replace(zone, edges=new_edges))


def auto_layout_zone_tree(
    zone: ProjectZoneSI,
    *,
    layer_spacing: float = DEFAULT_LAYOUT_LAYER_SPACING,
    branch_spacing: float = DEFAULT_LAYOUT_BRANCH_SPACING,
    grid_step: float = DEFAULT_GRID_STEP,
    origin: CanvasPoint2D = _DEFAULT_LAYOUT_ORIGIN,
    only_missing_positions: bool = False,
) -> ProjectZoneSI:
    """Assign deterministic layered 2D positions and orthogonal routes to a zone graph."""
    layer_spacing_f = _validate_positive_float(layer_spacing, "layer_spacing")
    branch_spacing_f = _validate_positive_float(branch_spacing, "branch_spacing")
    grid_step_f = _validate_positive_float(grid_step, "grid_step")
    origin_x = _validate_finite_float(origin.x, "origin.x")
    origin_y = _validate_finite_float(origin.y, "origin.y")

    if not zone.nodes:
        return zone

    if only_missing_positions and all(node.canvas_pos is not None for node in zone.nodes):
        return zone

    all_node_ids = sorted(node.node_id for node in zone.nodes)
    outgoing: dict[str, list[str]] = {nid: [] for nid in all_node_ids}
    in_degree: dict[str, int] = {nid: 0 for nid in all_node_ids}
    for edge in zone.edges:
        outgoing[edge.source_node_id].append(edge.target_node_id)
        in_degree[edge.target_node_id] += 1
    for targets in outgoing.values():
        targets.sort()

    roots = [nid for nid in all_node_ids if in_degree[nid] == 0]
    depth: dict[str, int] = {}
    layers: dict[int, list[str]] = {}
    visited: set[str] = set()

    def _run_bfs(start_nodes: list[str]) -> None:
        queue: deque[str] = deque()
        for start_id in start_nodes:
            if start_id in visited:
                continue
            visited.add(start_id)
            depth[start_id] = 0
            layers.setdefault(0, []).append(start_id)
            queue.append(start_id)
        while queue:
            current = queue.popleft()
            next_depth = depth[current] + 1
            for nxt in outgoing[current]:
                if nxt not in visited:
                    visited.add(nxt)
                    depth[nxt] = next_depth
                    layers.setdefault(next_depth, []).append(nxt)
                    queue.append(nxt)

    _run_bfs(roots)
    for nid in all_node_ids:
        if nid not in visited:
            _run_bfs([nid])

    computed_pos: dict[str, CanvasPoint2D] = {}
    for layer_idx, layer_nodes in sorted(layers.items()):
        count = len(layer_nodes)
        for idx, nid in enumerate(layer_nodes):
            raw_x = origin_x + layer_idx * layer_spacing_f
            raw_y = origin_y + (idx - 0.5 * (count - 1)) * branch_spacing_f
            computed_pos[nid] = snap_point_to_grid(
                CanvasPoint2D(raw_x, raw_y),
                grid_step=grid_step_f,
                enabled=True,
            )

    final_pos: dict[str, CanvasPoint2D] = {}
    new_nodes: list[ProjectNodeSI] = []
    for node in zone.nodes:
        if only_missing_positions and node.canvas_pos is not None:
            pos = node.canvas_pos
        else:
            pos = computed_pos[node.node_id]
        final_pos[node.node_id] = pos
        new_nodes.append(replace(node, canvas_pos=pos))

    new_edges: list[ProjectEdgeSI] = []
    for edge in zone.edges:
        p_src = final_pos[edge.source_node_id]
        p_dst = final_pos[edge.target_node_id]
        try:
            waypoints = normalize_orthogonal_waypoints(
                p_src,
                p_dst,
                (),
                grid_step=grid_step_f,
            )
        except CanvasGeometryError as exc:
            raise GraphEditingError(str(exc)) from exc
        new_edges.append(replace(edge, waypoints=waypoints))

    return _validate_zone(replace(zone, nodes=tuple(new_nodes), edges=tuple(new_edges)))