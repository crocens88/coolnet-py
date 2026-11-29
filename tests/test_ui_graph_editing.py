"""Unit and property-based tests for coolnet.ui.graph_editing."""

# Patch note: sorted imports for ruff I001 and extracted default CanvasPoint2D
# test helper arguments to module-level constants to satisfy ruff B008.

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import FittingSnapshotSI, LossModelType
from coolnet.core.network_topology import NodeRole
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.models import (
    CanvasPoint2D,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.canvas_geometry import (
    DEFAULT_GRID_STEP,
    GEOM_POINT_EPS,
    count_orthogonal_bends,
    resolve_edge_polyline,
)
from coolnet.ui.graph_editing import (
    DEFAULT_MIN_SEGMENT_LENGTH_M,
    GraphEditingError,
    auto_layout_zone_tree,
    compare_edge_bends_to_elbows,
    delete_elements,
    move_nodes,
    split_edge_with_node,
    sync_edge_elbows_to_bends,
)


def _sample_pipe():
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    return project.zones[0].edges[0].pipe


def _elbow_90_snapshot() -> FittingSnapshotSI:
    return FittingSnapshotSI(
        fitting_id="elbow_90_std",
        name="Elbow 90 deg standard",
        category="elbow",
        model_type=LossModelType.ZETA,
        parameter_value=0.9,
    )


def _elbow_45_snapshot() -> FittingSnapshotSI:
    return FittingSnapshotSI(
        fitting_id="elbow_45_std",
        name="Elbow 45 deg standard",
        category="elbow",
        model_type=LossModelType.ZETA,
        parameter_value=0.4,
    )


def _valve_snapshot() -> FittingSnapshotSI:
    return FittingSnapshotSI(
        fitting_id="ball_valve_full",
        name="Ball valve full bore",
        category="valve",
        model_type=LossModelType.ZETA,
        parameter_value=0.2,
    )


_DEFAULT_START_POS = CanvasPoint2D(0.0, 0.0)
_DEFAULT_END_POS = CanvasPoint2D(200.0, 100.0)
_DEFAULT_WAYPOINTS = (
    CanvasPoint2D(100.0, 0.0),
    CanvasPoint2D(100.0, 100.0),
)


def _build_single_edge_zone(
    *,
    length_m: float = 10.0,
    elevation_change_m: float | None = 2.0,
    ambient_heat_w: float = 120.0,
    fittings: tuple[InstalledFittingSI, ...] = (),
    zeta_extra: float = 0.35,
    start_pos: CanvasPoint2D | None = _DEFAULT_START_POS,
    end_pos: CanvasPoint2D | None = _DEFAULT_END_POS,
    waypoints: tuple[CanvasPoint2D, ...] = _DEFAULT_WAYPOINTS,
    start_elev: float | None = 1.0,
    end_elev: float | None = 3.0,
) -> ProjectZoneSI:
    pipe = _sample_pipe()
    n1 = ProjectNodeSI(
        node_id="n1",
        role=NodeRole.SOURCE,
        label="Source",
        elevation_m=start_elev,
        canvas_pos=start_pos,
    )
    n2 = ProjectNodeSI(
        node_id="n2",
        role=NodeRole.SINK,
        label="Sink",
        elevation_m=end_elev,
        canvas_pos=end_pos,
    )
    e1 = ProjectEdgeSI(
        edge_id="e1",
        source_node_id="n1",
        target_node_id="n2",
        pipe=pipe,
        length_m=length_m,
        elevation_change_m=elevation_change_m,
        fittings=fittings,
        zeta_extra=zeta_extra,
        ambient_heat_w=ambient_heat_w,
        waypoints=waypoints,
    )
    return ProjectZoneSI(
        zone_id="z1",
        name="Test Zone",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R449A",
        nodes=(n1, n2),
        edges=(e1,),
    )


def test_split_edge_with_node_preserves_physics_fittings_and_2d() -> None:
    fittings = (
        InstalledFittingSI(fitting=_elbow_90_snapshot(), count=3),
        InstalledFittingSI(fitting=_valve_snapshot(), count=1),
    )
    zone = _build_single_edge_zone(
        length_m=12.0,
        elevation_change_m=4.0,
        ambient_heat_w=240.0,
        fittings=fittings,
        zeta_extra=0.5,
        start_elev=1.0,
        end_elev=5.0,
    )

    result = split_edge_with_node(zone, "e1", alpha=0.25, new_node_label="Tee")

    assert result.removed_edge_id == "e1"
    assert result.clamped_alpha == pytest.approx(0.25)
    new_zone = result.zone
    first_edge = new_zone.get_edge(result.first_edge_id)
    second_edge = new_zone.get_edge(result.second_edge_id)
    new_node = new_zone.get_node(result.new_node_id)

    assert first_edge.source_node_id == "n1"
    assert first_edge.target_node_id == result.new_node_id
    assert second_edge.source_node_id == result.new_node_id
    assert second_edge.target_node_id == "n2"

    assert first_edge.length_m == pytest.approx(3.0)
    assert second_edge.length_m == pytest.approx(9.0)
    assert first_edge.elevation_change_m == pytest.approx(1.0)
    assert second_edge.elevation_change_m == pytest.approx(3.0)
    assert first_edge.ambient_heat_w == pytest.approx(60.0)
    assert second_edge.ambient_heat_w == pytest.approx(180.0)
    assert new_node.elevation_m == pytest.approx(2.0)
    assert new_node.label == "Tee"
    assert new_node.canvas_pos is not None

    assert first_edge.fittings == fittings
    assert first_edge.zeta_extra == pytest.approx(0.5)
    assert second_edge.fittings == ()
    assert second_edge.area_changes == ()
    assert second_edge.zeta_extra == 0.0


def test_split_edge_rejects_short_pipe_and_id_collisions() -> None:
    short_zone = _build_single_edge_zone(length_m=0.0015)
    with pytest.raises(GraphEditingError, match="shorter"):
        split_edge_with_node(short_zone, "e1", min_segment_length_m=0.001)

    zone = _build_single_edge_zone(length_m=10.0)
    with pytest.raises(GraphEditingError, match="collides"):
        split_edge_with_node(zone, "e1", new_node_id="n1")
    with pytest.raises(GraphEditingError, match="distinct"):
        split_edge_with_node(zone, "e1", first_edge_id="e_dup", second_edge_id="e_dup")
    with pytest.raises(GraphEditingError, match="does not exist"):
        split_edge_with_node(zone, "missing_edge")
    with pytest.raises(GraphEditingError, match="alpha"):
        split_edge_with_node(zone, "e1", alpha=1.5)
    with pytest.raises(GraphEditingError, match="finite"):
        split_edge_with_node(zone, "e1", alpha=math.nan)


def test_move_nodes_group_preserves_waypoints_and_single_reroutes() -> None:
    zone = _build_single_edge_zone(
        start_pos=CanvasPoint2D(20.0, 20.0),
        end_pos=CanvasPoint2D(220.0, 120.0),
        waypoints=(CanvasPoint2D(120.0, 20.0), CanvasPoint2D(120.0, 120.0)),
    )

    moved_both = move_nodes(zone, ("n1", "n2"), 40.0, -20.0, snap_to_grid=False)
    edge_both = moved_both.get_edge("e1")
    assert moved_both.get_node("n1").canvas_pos == CanvasPoint2D(60.0, 0.0)
    assert moved_both.get_node("n2").canvas_pos == CanvasPoint2D(260.0, 100.0)
    assert edge_both.waypoints == (
        CanvasPoint2D(160.0, 0.0),
        CanvasPoint2D(160.0, 100.0),
    )
    assert edge_both.length_m == zone.get_edge("e1").length_m
    assert edge_both.elevation_change_m == zone.get_edge("e1").elevation_change_m

    moved_one = move_nodes(zone, ("n2",), 0.0, 60.0, snap_to_grid=True, grid_step=20.0)
    edge_one = moved_one.get_edge("e1")
    assert moved_one.get_node("n1").canvas_pos == CanvasPoint2D(20.0, 20.0)
    assert moved_one.get_node("n2").canvas_pos == CanvasPoint2D(220.0, 180.0)
    poly = resolve_edge_polyline(moved_one, edge_one, grid_step=20.0)
    for p0, p1 in zip(poly, poly[1:], strict=False):
        assert abs(p0.x - p1.x) <= GEOM_POINT_EPS or abs(p0.y - p1.y) <= GEOM_POINT_EPS
    assert edge_one.length_m == zone.get_edge("e1").length_m

    with pytest.raises(GraphEditingError, match="Unknown"):
        move_nodes(zone, ("no_such_node",), 10.0, 10.0)


def test_delete_elements_cascades_edges_and_leaf_boundaries() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = project.zones[0]
    assert len(zone.calculation.leaf_flows) >= 1

    leaf_id = zone.calculation.leaf_flows[0].node_id
    incident_edges = {
        edge.edge_id
        for edge in zone.edges
        if edge.source_node_id == leaf_id or edge.target_node_id == leaf_id
    }
    assert len(incident_edges) >= 1

    updated = delete_elements(zone, node_ids=(leaf_id,))
    remaining_node_ids = {node.node_id for node in updated.nodes}
    remaining_edge_ids = {edge.edge_id for edge in updated.edges}

    assert leaf_id not in remaining_node_ids
    assert incident_edges.isdisjoint(remaining_edge_ids)
    assert all(item.node_id != leaf_id for item in updated.calculation.leaf_flows)
    assert all(item.node_id != leaf_id for item in updated.calculation.leaf_thermal_specs)
    assert all(item.node_id != leaf_id for item in updated.calculation.leaf_pressure_limits)

    with pytest.raises(GraphEditingError, match="Unknown node_ids"):
        delete_elements(zone, node_ids=("missing_node",))
    with pytest.raises(GraphEditingError, match="Unknown edge_ids"):
        delete_elements(zone, edge_ids=("missing_edge",))


def test_compare_and_sync_edge_elbows_to_bends() -> None:
    elbow_90 = _elbow_90_snapshot()
    elbow_45 = _elbow_45_snapshot()
    valve = _valve_snapshot()
    zone = _build_single_edge_zone(
        start_pos=CanvasPoint2D(0.0, 0.0),
        end_pos=CanvasPoint2D(200.0, 100.0),
        waypoints=(CanvasPoint2D(100.0, 0.0), CanvasPoint2D(100.0, 100.0)),
        fittings=(
            InstalledFittingSI(fitting=elbow_45, count=2),
            InstalledFittingSI(fitting=valve, count=1),
        ),
    )

    comparison = compare_edge_bends_to_elbows(zone, "e1")
    assert comparison.bends_2d == 2
    assert comparison.installed_elbows_90 == 0
    assert comparison.discrepancy == 2

    synced = sync_edge_elbows_to_bends(zone, "e1", elbow_90)
    synced_comp = compare_edge_bends_to_elbows(synced, "e1")
    assert synced_comp.bends_2d == 2
    assert synced_comp.installed_elbows_90 == 2
    assert synced_comp.discrepancy == 0
    fitting_counts = {
        item.fitting.fitting_id: item.count for item in synced.get_edge("e1").fittings
    }
    assert fitting_counts[elbow_90.fitting_id] == 2
    assert fitting_counts[valve.fitting_id] == 1
    assert fitting_counts[elbow_45.fitting_id] == 2

    straight_n2 = replace(synced.get_node("n2"), canvas_pos=CanvasPoint2D(200.0, 0.0))
    straight_edge = replace(synced.get_edge("e1"), waypoints=())
    straight_zone = replace(
        synced,
        nodes=(synced.get_node("n1"), straight_n2),
        edges=(straight_edge,),
    )
    assert count_orthogonal_bends(resolve_edge_polyline(straight_zone, straight_edge)) == 0

    resynced = sync_edge_elbows_to_bends(straight_zone, "e1", elbow_90)
    resynced_ids = {item.fitting.fitting_id for item in resynced.get_edge("e1").fittings}
    assert elbow_90.fitting_id not in resynced_ids
    assert valve.fitting_id in resynced_ids
    assert elbow_45.fitting_id in resynced_ids


def test_auto_layout_zone_tree_on_template() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    original = project.zones[0]
    cleared = replace(
        original,
        nodes=tuple(replace(node, canvas_pos=None) for node in original.nodes),
        edges=tuple(replace(edge, waypoints=()) for edge in original.edges),
    )

    laid_out = auto_layout_zone_tree(cleared, grid_step=DEFAULT_GRID_STEP)

    positions = [node.canvas_pos for node in laid_out.nodes]
    assert all(pos is not None for pos in positions)
    assert len(set(positions)) == len(positions)
    for pos in positions:
        assert pos is not None
        assert math.isclose(pos.x % DEFAULT_GRID_STEP, 0.0, abs_tol=1e-9) or math.isclose(
            pos.x % DEFAULT_GRID_STEP, DEFAULT_GRID_STEP, abs_tol=1e-9
        )
        assert math.isclose(pos.y % DEFAULT_GRID_STEP, 0.0, abs_tol=1e-9) or math.isclose(
            pos.y % DEFAULT_GRID_STEP, DEFAULT_GRID_STEP, abs_tol=1e-9
        )

    for orig_edge, new_edge in zip(original.edges, laid_out.edges, strict=True):
        poly = resolve_edge_polyline(laid_out, new_edge, grid_step=DEFAULT_GRID_STEP)
        for p0, p1 in zip(poly, poly[1:], strict=False):
            assert abs(p0.x - p1.x) <= GEOM_POINT_EPS or abs(p0.y - p1.y) <= GEOM_POINT_EPS
        assert new_edge.length_m == orig_edge.length_m
        assert new_edge.elevation_change_m == orig_edge.elevation_change_m
        assert new_edge.ambient_heat_w == orig_edge.ambient_heat_w
        assert new_edge.fittings == orig_edge.fittings
    assert laid_out.calculation == original.calculation

    unchanged = auto_layout_zone_tree(laid_out, only_missing_positions=True)
    assert unchanged == laid_out


@settings(max_examples=80, deadline=None)
@given(
    length_m=st.floats(min_value=0.05, max_value=500.0, allow_nan=False, allow_infinity=False),
    dz_m=st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
    heat_w=st.floats(min_value=-5000.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
    alpha=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
    fitting_count=st.integers(min_value=0, max_value=20),
)
def test_property_split_edge_preserves_continuous_and_discrete_invariants(
    length_m: float,
    dz_m: float,
    heat_w: float,
    alpha: float,
    fitting_count: int,
) -> None:
    fittings = (
        (InstalledFittingSI(fitting=_elbow_90_snapshot(), count=fitting_count),)
        if fitting_count > 0
        else ()
    )
    zone = _build_single_edge_zone(
        length_m=length_m,
        elevation_change_m=dz_m,
        ambient_heat_w=heat_w,
        fittings=fittings,
    )

    result = split_edge_with_node(zone, "e1", alpha=alpha)
    e_first = result.zone.get_edge(result.first_edge_id)
    e_second = result.zone.get_edge(result.second_edge_id)

    assert abs((e_first.length_m + e_second.length_m) - length_m) <= 1e-12 * max(1.0, length_m)
    assert e_first.length_m >= DEFAULT_MIN_SEGMENT_LENGTH_M
    assert e_second.length_m >= DEFAULT_MIN_SEGMENT_LENGTH_M

    assert e_first.elevation_change_m is not None
    assert e_second.elevation_change_m is not None
    assert abs((e_first.elevation_change_m + e_second.elevation_change_m) - dz_m) <= 1e-12 * max(
        1.0, abs(dz_m)
    )
    assert abs((e_first.ambient_heat_w + e_second.ambient_heat_w) - heat_w) <= 1e-12 * max(
        1.0, abs(heat_w)
    )

    total_fittings = sum(
        item.count for edge in result.zone.edges for item in edge.fittings
    )
    assert isinstance(total_fittings, int)
    assert total_fittings == fitting_count


@settings(max_examples=80, deadline=None)
@given(
    dx=st.floats(min_value=-2000.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    dy=st.floats(min_value=-2000.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    snap=st.booleans(),
)
def test_property_move_nodes_preserves_physical_dimensions_bit_for_bit(
    dx: float,
    dy: float,
    snap: bool,
) -> None:
    fittings = (InstalledFittingSI(fitting=_elbow_90_snapshot(), count=2),)
    zone = _build_single_edge_zone(
        length_m=17.5,
        elevation_change_m=-3.25,
        ambient_heat_w=415.0,
        fittings=fittings,
        start_elev=4.5,
        end_elev=1.25,
    )

    moved = move_nodes(zone, ("n1",), dx, dy, snap_to_grid=snap)
    orig_edge = zone.get_edge("e1")
    new_edge = moved.get_edge("e1")

    assert new_edge.length_m == orig_edge.length_m
    assert new_edge.elevation_change_m == orig_edge.elevation_change_m
    assert new_edge.ambient_heat_w == orig_edge.ambient_heat_w
    assert new_edge.fittings == orig_edge.fittings
    assert moved.get_node("n1").elevation_m == zone.get_node("n1").elevation_m
    assert moved.get_node("n2").elevation_m == zone.get_node("n2").elevation_m