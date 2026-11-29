"""Unit and property-based tests for coolnet.ui.canvas_geometry."""

# Patch 1: Reordered third-party imports for ruff I001, wrapped a >100-char assertion,
# and adjusted snap_point_to_grid validation test because CanvasPoint2D rejects NaN itself.

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.network_topology import NodeRole
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.models import CanvasPoint2D, ProjectEdgeSI, ProjectNodeSI, ProjectZoneSI
from coolnet.ui.canvas_geometry import (
    DEFAULT_FIT_MARGIN_PX,
    DEFAULT_GRID_STEP,
    DEFAULT_SCALE_MAX,
    DEFAULT_SCALE_MIN,
    WORLD_COORD_LIMIT,
    Camera2D,
    CanvasGeometryError,
    CanvasRect2D,
    HitTargetKind,
    PortOrientation,
    compute_zone_world_bounds,
    count_orthogonal_bends,
    fit_camera_to_bounds,
    hit_test_zone,
    is_polyline_orthogonal,
    normalize_orthogonal_waypoints,
    pan_camera,
    project_point_onto_polyline,
    resolve_edge_polyline,
    route_orthogonal_polyline,
    screen_rect_to_world,
    screen_to_world,
    simplify_polyline,
    snap_point_to_grid,
    snap_scalar_to_grid,
    split_polyline_at_alpha,
    validate_world_point,
    world_rect_to_screen,
    world_to_screen,
    zoom_camera_at_screen_point,
)


def _sample_pipe() -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id="cu_22x1",
        material_id="copper",
        material_name="Copper",
        label="Cu 22x1.0",
        outer_diameter_m=0.022,
        wall_thickness_m=0.001,
        inner_diameter_m=0.020,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=4.5e6,
    )


def _polyline_length(points: tuple[CanvasPoint2D, ...]) -> float:
    return sum(
        math.hypot(points[i + 1].x - points[i].x, points[i + 1].y - points[i].y)
        for i in range(len(points) - 1)
    )


def test_camera_and_rect_validation() -> None:
    with pytest.raises(CanvasGeometryError):
        CanvasRect2D(10.0, 0.0, 5.0, 10.0)
    with pytest.raises(CanvasGeometryError):
        CanvasRect2D(0.0, 10.0, 10.0, 5.0)
    with pytest.raises(CanvasGeometryError):
        CanvasRect2D(math.nan, 0.0, 10.0, 10.0)
    with pytest.raises(CanvasGeometryError):
        CanvasRect2D(0.0, 0.0, math.inf, 10.0)

    with pytest.raises(CanvasGeometryError):
        Camera2D(scale=0.0)
    with pytest.raises(CanvasGeometryError):
        Camera2D(scale=0.05, scale_min=0.10, scale_max=5.0)
    with pytest.raises(CanvasGeometryError):
        Camera2D(scale=6.0, scale_min=0.10, scale_max=5.0)
    with pytest.raises(CanvasGeometryError):
        Camera2D(scale=1.0, offset_x_px=math.nan)
    with pytest.raises(CanvasGeometryError):
        Camera2D(scale=1.0, offset_y_px=math.inf)

    with pytest.raises(CanvasGeometryError):
        validate_world_point(CanvasPoint2D(WORLD_COORD_LIMIT + 1.0, 0.0), check_bounds=True)
    with pytest.raises(CanvasGeometryError):
        snap_scalar_to_grid(10.0, 0.0, enabled=False)
    with pytest.raises(CanvasGeometryError):
        snap_scalar_to_grid(math.nan, 20.0, enabled=False)
    with pytest.raises(CanvasGeometryError):
        snap_point_to_grid(CanvasPoint2D(10.0, 0.0), -5.0, enabled=False)
    with pytest.raises(CanvasGeometryError):
        fit_camera_to_bounds(None, -100.0, 600.0)
    with pytest.raises(CanvasGeometryError):
        fit_camera_to_bounds(None, 800.0, 600.0, grid_step=0.0)
    with pytest.raises(CanvasGeometryError):
        zoom_camera_at_screen_point(Camera2D(), 0.0, CanvasPoint2D(100.0, 100.0))


def test_rect_transforms_and_pan() -> None:
    cam = Camera2D(scale=2.0, offset_x_px=50.0, offset_y_px=-30.0)
    rect = CanvasRect2D(-10.0, 5.0, 40.0, 25.0)
    s_rect = world_rect_to_screen(cam, rect)
    back = screen_rect_to_world(cam, s_rect)
    assert back.x_min == pytest.approx(rect.x_min)
    assert back.y_min == pytest.approx(rect.y_min)
    assert back.x_max == pytest.approx(rect.x_max)
    assert back.y_max == pytest.approx(rect.y_max)

    panned = pan_camera(cam, 15.0, -25.0)
    assert panned.offset_x_px == pytest.approx(65.0)
    assert panned.offset_y_px == pytest.approx(-55.0)


def test_fit_camera_to_bounds_cases() -> None:
    empty_cam = fit_camera_to_bounds(None, 800.0, 600.0)
    assert empty_cam.scale == pytest.approx(1.0)
    origin_screen = world_to_screen(empty_cam, CanvasPoint2D(0.0, 0.0))
    assert origin_screen.x == pytest.approx(400.0)
    assert origin_screen.y == pytest.approx(300.0)

    single_node = CanvasRect2D(100.0, 50.0, 100.0, 50.0)
    single_cam = fit_camera_to_bounds(single_node, 800.0, 600.0, grid_step=20.0)
    assert single_cam.scale == pytest.approx(DEFAULT_SCALE_MAX)
    center_screen = world_to_screen(single_cam, single_node.center)
    assert center_screen.x == pytest.approx(400.0)
    assert center_screen.y == pytest.approx(300.0)

    wide_bounds = CanvasRect2D(-5000.0, -2000.0, 5000.0, 2000.0)
    wide_cam = fit_camera_to_bounds(wide_bounds, 800.0, 600.0)
    assert DEFAULT_SCALE_MIN <= wide_cam.scale <= DEFAULT_SCALE_MAX
    assert wide_cam.scale == pytest.approx(DEFAULT_SCALE_MIN)

    tiny_cam = fit_camera_to_bounds(
        CanvasRect2D(0.0, 0.0, 100.0, 100.0),
        60.0,
        50.0,
        margin_px=DEFAULT_FIT_MARGIN_PX,
    )
    assert DEFAULT_SCALE_MIN <= tiny_cam.scale <= DEFAULT_SCALE_MAX
    assert tiny_cam.scale == pytest.approx(25.0 / 100.0)


def test_routing_all_orientations_and_bend_counting() -> None:
    start = CanvasPoint2D(0.0, 0.0)
    end = CanvasPoint2D(100.0, 60.0)

    poly_hh = route_orthogonal_polyline(
        start,
        end,
        start_orientation=PortOrientation.HORIZONTAL,
        end_orientation=PortOrientation.HORIZONTAL,
        grid_step=20.0,
    )
    assert poly_hh == (
        CanvasPoint2D(0.0, 0.0),
        CanvasPoint2D(60.0, 0.0),
        CanvasPoint2D(60.0, 60.0),
        CanvasPoint2D(100.0, 60.0),
    )
    assert count_orthogonal_bends(poly_hh) == 2

    poly_vv = route_orthogonal_polyline(
        start,
        end,
        start_orientation=PortOrientation.VERTICAL,
        end_orientation=PortOrientation.VERTICAL,
        grid_step=20.0,
    )
    assert poly_vv == (
        CanvasPoint2D(0.0, 0.0),
        CanvasPoint2D(0.0, 40.0),
        CanvasPoint2D(100.0, 40.0),
        CanvasPoint2D(100.0, 60.0),
    )
    assert count_orthogonal_bends(poly_vv) == 2

    poly_hv = route_orthogonal_polyline(
        start,
        end,
        start_orientation=PortOrientation.HORIZONTAL,
        end_orientation=PortOrientation.VERTICAL,
    )
    assert poly_hv == (start, CanvasPoint2D(100.0, 0.0), end)
    assert count_orthogonal_bends(poly_hv) == 1

    poly_vh = route_orthogonal_polyline(
        start,
        end,
        start_orientation=PortOrientation.VERTICAL,
        end_orientation=PortOrientation.HORIZONTAL,
    )
    assert poly_vh == (start, CanvasPoint2D(0.0, 60.0), end)
    assert count_orthogonal_bends(poly_vh) == 1

    straight = route_orthogonal_polyline(start, CanvasPoint2D(100.0, 0.0))
    assert straight == (start, CanvasPoint2D(100.0, 0.0))
    assert count_orthogonal_bends(straight) == 0

    collinear_simplified = simplify_polyline(
        (
            CanvasPoint2D(0.0, 0.0),
            CanvasPoint2D(25.0, 0.0),
            CanvasPoint2D(50.0, 0.0),
            CanvasPoint2D(100.0, 0.0),
        )
    )
    assert collinear_simplified == (CanvasPoint2D(0.0, 0.0), CanvasPoint2D(100.0, 0.0))

    stairs = (
        CanvasPoint2D(0.0, 0.0),
        CanvasPoint2D(20.0, 0.0),
        CanvasPoint2D(20.0, 20.0),
        CanvasPoint2D(40.0, 20.0),
        CanvasPoint2D(40.0, 40.0),
        CanvasPoint2D(60.0, 40.0),
    )
    assert count_orthogonal_bends(stairs) == 4


def test_projection_and_split_including_degenerate_polyline() -> None:
    l_poly = (
        CanvasPoint2D(0.0, 0.0),
        CanvasPoint2D(100.0, 0.0),
        CanvasPoint2D(100.0, 100.0),
    )
    proj = project_point_onto_polyline(CanvasPoint2D(50.0, 5.0), l_poly)
    assert proj.segment_index == 0
    assert proj.segment_u == pytest.approx(0.5)
    assert proj.alpha == pytest.approx(0.25)
    assert proj.closest_point == CanvasPoint2D(50.0, 0.0)
    assert proj.distance == pytest.approx(5.0)

    split_pt, first, second = split_polyline_at_alpha(l_poly, 0.75)
    assert split_pt == CanvasPoint2D(100.0, 50.0)
    assert first == (CanvasPoint2D(0.0, 0.0), CanvasPoint2D(100.0, 0.0), split_pt)
    assert second == (split_pt, CanvasPoint2D(100.0, 100.0))

    degen = (CanvasPoint2D(10.0, 20.0), CanvasPoint2D(10.0, 20.0))
    d_proj = project_point_onto_polyline(CanvasPoint2D(13.0, 24.0), degen)
    assert d_proj.segment_index == 0
    assert d_proj.segment_u == 0.0
    assert d_proj.alpha == pytest.approx(0.5)
    assert d_proj.closest_point == CanvasPoint2D(10.0, 20.0)
    assert d_proj.distance == pytest.approx(5.0)

    d_pt, d_first, d_second = split_polyline_at_alpha(degen, 0.5)
    assert d_pt == CanvasPoint2D(10.0, 20.0)
    assert len(d_first) == 2
    assert len(d_second) == 2

    with pytest.raises(CanvasGeometryError):
        split_polyline_at_alpha(l_poly, 0.0)
    with pytest.raises(CanvasGeometryError):
        split_polyline_at_alpha(l_poly, 1.0)


def test_hit_test_zone_priorities_ties_and_bounds() -> None:
    pipe = _sample_pipe()
    zone = ProjectZoneSI(
        zone_id="z1",
        name="Suction",
        zone_type=PipelineZone.SUCTION,
        nodes=(
            ProjectNodeSI("n_b", NodeRole.SOURCE, canvas_pos=CanvasPoint2D(0.0, 0.0)),
            ProjectNodeSI("n_a", NodeRole.THROUGH, canvas_pos=CanvasPoint2D(0.0, 0.0)),
            ProjectNodeSI("n_c", NodeRole.SINK, canvas_pos=CanvasPoint2D(100.0, 60.0)),
        ),
        edges=(
            ProjectEdgeSI(
                edge_id="e1",
                source_node_id="n_a",
                target_node_id="n_c",
                pipe=pipe,
                length_m=10.0,
            ),
        ),
    )
    bounds = compute_zone_world_bounds(zone)
    assert bounds == CanvasRect2D(0.0, 0.0, 100.0, 60.0)

    cam = Camera2D(scale=1.0, offset_x_px=0.0, offset_y_px=0.0)

    # Priority 1: node over edge, and lexicographic tie-break n_a < n_b.
    hit_node = hit_test_zone(cam, zone, CanvasPoint2D(0.0, 0.0))
    assert hit_node.kind is HitTargetKind.NODE
    assert hit_node.target_id == "n_a"
    assert hit_node.distance_world == pytest.approx(0.0)

    # Priority 2: hit middle vertical leg of Z-route (x=60, y=30), total len = 60 + 60 + 40 = 160.
    poly = resolve_edge_polyline(zone, zone.edges[0], grid_step=20.0)
    assert poly == (
        CanvasPoint2D(0.0, 0.0),
        CanvasPoint2D(60.0, 0.0),
        CanvasPoint2D(60.0, 60.0),
        CanvasPoint2D(100.0, 60.0),
    )
    hit_edge = hit_test_zone(cam, zone, CanvasPoint2D(62.0, 30.0), hit_radius_px=8.0)
    assert hit_edge.kind is HitTargetKind.EDGE
    assert hit_edge.target_id == "e1"
    assert hit_edge.alpha == pytest.approx(90.0 / 160.0)
    assert hit_edge.projected_world == CanvasPoint2D(60.0, 30.0)
    assert hit_edge.distance_world == pytest.approx(2.0)

    # Miss outside hit radius.
    miss = hit_test_zone(cam, zone, CanvasPoint2D(500.0, 500.0), hit_radius_px=8.0)
    assert miss.kind is HitTargetKind.NONE
    assert miss.target_id is None

    # Normalize diagonal waypoints into orthogonal interior vertices.
    norm_wps = normalize_orthogonal_waypoints(
        CanvasPoint2D(0.0, 0.0),
        CanvasPoint2D(100.0, 100.0),
        (CanvasPoint2D(40.0, 40.0),),
        grid_step=20.0,
    )
    assert is_polyline_orthogonal((CanvasPoint2D(0.0, 0.0), *norm_wps, CanvasPoint2D(100.0, 100.0)))


_COORDS = st.floats(min_value=-1e4, max_value=1e4, allow_nan=False, allow_infinity=False)
_SCALES = st.floats(
    min_value=DEFAULT_SCALE_MIN,
    max_value=DEFAULT_SCALE_MAX,
    allow_nan=False,
    allow_infinity=False,
)
_OFFSETS = st.floats(min_value=-1e4, max_value=1e4, allow_nan=False, allow_infinity=False)
_ORIENTATIONS = st.sampled_from((PortOrientation.HORIZONTAL, PortOrientation.VERTICAL))


@settings(max_examples=80, deadline=None)
@given(
    scale=_SCALES,
    ox=_OFFSETS,
    oy=_OFFSETS,
    px=_COORDS,
    py=_COORDS,
)
def test_prop_world_screen_roundtrip(
    scale: float,
    ox: float,
    oy: float,
    px: float,
    py: float,
) -> None:
    cam = Camera2D(scale=scale, offset_x_px=ox, offset_y_px=oy)
    pt = CanvasPoint2D(px, py)
    recovered = screen_to_world(cam, world_to_screen(cam, pt))
    assert abs(recovered.x - pt.x) <= 1e-7
    assert abs(recovered.y - pt.y) <= 1e-7


@settings(max_examples=80, deadline=None)
@given(
    scale=_SCALES,
    ox=_OFFSETS,
    oy=_OFFSETS,
    gamma=st.floats(min_value=0.05, max_value=20.0, allow_nan=False, allow_infinity=False),
    ax=_OFFSETS,
    ay=_OFFSETS,
)
def test_prop_zoom_anchor_invariant(
    scale: float,
    ox: float,
    oy: float,
    gamma: float,
    ax: float,
    ay: float,
) -> None:
    cam = Camera2D(scale=scale, offset_x_px=ox, offset_y_px=oy)
    anchor = CanvasPoint2D(ax, ay)
    world_before = screen_to_world(cam, anchor)
    zoomed = zoom_camera_at_screen_point(cam, gamma, anchor)
    assert cam.scale_min <= zoomed.scale <= cam.scale_max
    if cam.scale_min <= scale * gamma <= cam.scale_max:
        screen_after = world_to_screen(zoomed, world_before)
        assert abs(screen_after.x - anchor.x) <= 1e-7
        assert abs(screen_after.y - anchor.y) <= 1e-7


@settings(max_examples=80, deadline=None)
@given(
    px=_COORDS,
    py=_COORDS,
    grid_step=st.floats(min_value=0.5, max_value=500.0, allow_nan=False, allow_infinity=False),
)
def test_prop_snap_grid_idempotence_and_bounds(
    px: float,
    py: float,
    grid_step: float,
) -> None:
    pt = CanvasPoint2D(px, py)
    snapped = snap_point_to_grid(pt, grid_step, enabled=True)
    assert abs(snapped.x - pt.x) <= 0.5 * grid_step + 1e-9
    assert abs(snapped.y - pt.y) <= 0.5 * grid_step + 1e-9
    snapped_twice = snap_point_to_grid(snapped, grid_step, enabled=True)
    assert snapped_twice == snapped


@settings(max_examples=80, deadline=None)
@given(
    sx=_COORDS,
    sy=_COORDS,
    ex=_COORDS,
    ey=_COORDS,
    start_ori=_ORIENTATIONS,
    end_ori=_ORIENTATIONS,
    grid_step=st.one_of(
        st.none(),
        st.floats(min_value=1.0, max_value=200.0, allow_nan=False, allow_infinity=False),
    ),
)
def test_prop_orthogonal_routing_and_bends(
    sx: float,
    sy: float,
    ex: float,
    ey: float,
    start_ori: PortOrientation,
    end_ori: PortOrientation,
    grid_step: float | None,
) -> None:
    start = CanvasPoint2D(sx, sy)
    end = CanvasPoint2D(ex, ey)
    poly = route_orthogonal_polyline(
        start,
        end,
        start_orientation=start_ori,
        end_orientation=end_ori,
        grid_step=grid_step,
    )
    assert is_polyline_orthogonal(poly) is True
    assert poly[0] == start
    assert poly[-1] == end
    assert count_orthogonal_bends(poly) == max(0, len(poly) - 2)


@settings(max_examples=80, deadline=None)
@given(
    sx=_COORDS,
    sy=_COORDS,
    ex=_COORDS,
    ey=_COORDS,
    start_ori=_ORIENTATIONS,
    end_ori=_ORIENTATIONS,
    alpha=st.floats(min_value=0.01, max_value=0.99, allow_nan=False, allow_infinity=False),
)
def test_prop_split_polyline_preserves_length_and_orthogonality(
    sx: float,
    sy: float,
    ex: float,
    ey: float,
    start_ori: PortOrientation,
    end_ori: PortOrientation,
    alpha: float,
) -> None:
    start = CanvasPoint2D(sx, sy)
    end = CanvasPoint2D(ex, ey)
    poly = route_orthogonal_polyline(
        start,
        end,
        start_orientation=start_ori,
        end_orientation=end_ori,
        grid_step=DEFAULT_GRID_STEP,
    )
    split_pt, first, second = split_polyline_at_alpha(poly, alpha)
    assert is_polyline_orthogonal(first) is True
    assert is_polyline_orthogonal(second) is True
    assert first[0] == poly[0]
    assert first[-1] == split_pt
    assert second[0] == split_pt
    assert second[-1] == poly[-1]
    split_len = _polyline_length(first) + _polyline_length(second)
    assert abs(split_len - _polyline_length(poly)) <= 1e-7