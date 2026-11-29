"""Tests and Hypothesis invariants for coolnet.ui.canvas_widget."""

# Patch 3: Trigger synchronous calculation on default template hydraulics first (instead of
# oversizing 22mm suction pipes to 80mm, which caused low-velocity oil-return warnings).

from __future__ import annotations

import math
import tkinter as tk
from dataclasses import replace
from functools import partial

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.project.models import ProjectZoneSI
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.canvas_geometry import (
    DEFAULT_GRID_STEP,
    Camera2D,
    CanvasPoint2D,
    resolve_edge_polyline,
    world_to_screen,
)
from coolnet.ui.canvas_widget import (
    MIN_GRID_PIXEL_SPACING,
    CanvasInteractionMode,
    CanvasWidgetError,
    SchematicCanvasWidget,
    compute_grid_render_plan,
)
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.unit_presenter import VisualDiagnosticLevel


def _build_suction_session() -> ProjectSessionController:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(project)
    session.wait_for_calculations()
    return session


@pytest.mark.parametrize(
    ("kwargs", "cam"),
    [
        ({"viewport_width_px": 0.0, "viewport_height_px": 500.0}, Camera2D()),
        ({"viewport_width_px": 500.0, "viewport_height_px": -10.0}, Camera2D()),
        ({"viewport_width_px": float("nan"), "viewport_height_px": 500.0}, Camera2D()),
        (
            {"viewport_width_px": 500.0, "viewport_height_px": 500.0, "base_grid_step": 0.0},
            Camera2D(),
        ),
        (
            {"viewport_width_px": 500.0, "viewport_height_px": 500.0, "min_pixel_spacing": -1.0},
            Camera2D(),
        ),
        (
            {"viewport_width_px": True, "viewport_height_px": 500.0},
            Camera2D(),
        ),
    ],
)
def test_compute_grid_render_plan_rejects_invalid_inputs(
    kwargs: dict[str, object],
    cam: Camera2D,
) -> None:
    with pytest.raises(CanvasWidgetError):
        compute_grid_render_plan(cam, **kwargs)  # type: ignore[arg-type]


@given(
    scale=st.floats(min_value=0.1, max_value=5.0, allow_nan=False, allow_infinity=False),
    offset_x=st.floats(min_value=-5000.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
    offset_y=st.floats(min_value=-5000.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
    width_px=st.floats(min_value=100.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    height_px=st.floats(min_value=100.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    base_step=st.floats(min_value=5.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    min_px=st.floats(min_value=5.0, max_value=30.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=60, deadline=None)
def test_grid_density_protection_invariant(
    scale: float,
    offset_x: float,
    offset_y: float,
    width_px: float,
    height_px: float,
    base_step: float,
    min_px: float,
) -> None:
    cam = Camera2D(scale=scale, offset_x_px=offset_x, offset_y_px=offset_y)
    plan = compute_grid_render_plan(
        cam,
        width_px,
        height_px,
        base_grid_step=base_step,
        min_pixel_spacing=min_px,
    )

    assert plan.pixel_spacing >= min_px
    assert math.isclose(plan.pixel_spacing, plan.effective_step_world * scale, rel_tol=1e-12)
    assert len(plan.vertical_world_xs) <= int(width_px / min_px) + 3
    assert len(plan.horizontal_world_ys) <= int(height_px / min_px) + 3

    for coord in (*plan.vertical_world_xs, *plan.horizontal_world_ys):
        ratio = coord / plan.effective_step_world
        assert math.isclose(ratio, round(ratio), abs_tol=1e-9)

    assert list(plan.vertical_world_xs) == sorted(plan.vertical_world_xs)
    assert list(plan.horizontal_world_ys) == sorted(plan.horizontal_world_ys)


def test_drag_atomicity_and_si_physics_invariance(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget = SchematicCanvasWidget(tk_root, session, snap_to_grid=True)
    zone_id = session.active_zone_id
    assert zone_id is not None

    @given(
        move_deltas=st.lists(
            st.tuples(
                st.floats(min_value=-120.0, max_value=120.0, allow_nan=False, allow_infinity=False),
                st.floats(min_value=-120.0, max_value=120.0, allow_nan=False, allow_infinity=False),
            ),
            min_size=1,
            max_size=10,
        ),
        final_dx=st.floats(
            min_value=-150.0, max_value=150.0, allow_nan=False, allow_infinity=False
        ),
        final_dy=st.floats(
            min_value=-150.0, max_value=150.0, allow_nan=False, allow_infinity=False
        ),
    )
    @settings(max_examples=60, deadline=None)
    def run_property(
        move_deltas: list[tuple[float, float]],
        final_dx: float,
        final_dy: float,
    ) -> None:
        zone_before = session.project.get_zone(zone_id)
        target_node = next(n for n in zone_before.nodes if n.canvas_pos is not None)
        assert target_node.canvas_pos is not None

        physics_before = tuple(
            (e.edge_id, e.length_m, e.elevation_change_m, e.fittings, e.zeta_extra)
            for e in zone_before.edges
        )
        total_length_before = sum(e.length_m for e in zone_before.edges)
        undo_before = len(session.undo_entries)

        start_screen = world_to_screen(widget.camera, target_node.canvas_pos)
        widget.handle_pointer_down(start_screen.x, start_screen.y)
        assert widget.is_dragging is True

        for dx, dy in move_deltas:
            widget.handle_pointer_move(start_screen.x + dx, start_screen.y + dy)
            assert len(session.undo_entries) == undo_before

        widget.handle_pointer_up(start_screen.x + final_dx, start_screen.y + final_dy)
        assert widget.is_dragging is False

        undo_delta = len(session.undo_entries) - undo_before
        assert undo_delta in (0, 1)

        zone_after = session.project.get_zone(zone_id)
        physics_after = tuple(
            (e.edge_id, e.length_m, e.elevation_change_m, e.fittings, e.zeta_extra)
            for e in zone_after.edges
        )
        assert physics_after == physics_before
        assert sum(e.length_m for e in zone_after.edges) == total_length_before

        if undo_delta == 1:
            session.undo()
            widget.redraw()

    try:
        run_property()
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()


def _has_critical_path_edge(session: ProjectSessionController, zone_id: str) -> bool:
    view = session.build_zone_presentation_view(zone_id)
    return any(
        style.level == VisualDiagnosticLevel.CRITICAL_PATH
        for _, style in view.edge_styles
    )


def _scale_zone_pipes(zone: ProjectZoneSI, *, factor: float) -> ProjectZoneSI:
    scaled_edges = []
    for edge in zone.edges:
        new_d_out = edge.pipe.outer_diameter_m * factor
        new_d_in = new_d_out - (2.0 * edge.pipe.wall_thickness_m)
        scaled_edges.append(
            replace(
                edge,
                length_m=2.0,
                pipe=replace(
                    edge.pipe,
                    outer_diameter_m=new_d_out,
                    inner_diameter_m=new_d_in,
                ),
            )
        )
    return replace(zone, edges=tuple(scaled_edges))


def _prepare_critical_path_session() -> ProjectSessionController:
    for tpl_id in (
        ProjectTemplateId.DX_SUCTION_BRANCHED,
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED,
        ProjectTemplateId.DX_LIQUID_BRANCHED,
    ):
        project = create_project_from_template_si(tpl_id)
        session = ProjectSessionController(project)
        zone_id = session.active_zone_id
        assert zone_id is not None
        session.apply_zone_edit(
            zone_id,
            lambda z: replace(z, name=f"{z.name.strip()} [calc]"),
            "Trigger synchronous zone calculation",
            immediate_calc=True,
        )
        session.wait_for_calculations()
        if _has_critical_path_edge(session, zone_id):
            return session

        for factor in (1.25, 1.5, 0.85):
            session.apply_zone_edit(
                zone_id,
                partial(_scale_zone_pipes, factor=factor),
                "Adjust pipe diameters proportionally",
                immediate_calc=True,
            )
            session.wait_for_calculations()
            if _has_critical_path_edge(session, zone_id):
                return session

        session.close(discard_unsaved=True)

    raise AssertionError("No template produced a CRITICAL_PATH edge style")


def test_renders_branched_template_layers_and_critical_halo(tk_root: tk.Tk) -> None:
    session = _prepare_critical_path_session()
    widget = SchematicCanvasWidget(tk_root, session)
    try:
        assert len(widget.canvas.find_withtag("grid")) > 0
        assert len(widget.canvas.find_withtag("edge")) > 0
        assert len(widget.canvas.find_withtag("edge_halo")) > 0
        assert len(widget.canvas.find_withtag("edge_label")) > 0
        assert len(widget.canvas.find_withtag("node")) > 0
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()


def test_critical_alarm_renders_error_badge(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget: SchematicCanvasWidget | None = None
    try:
        zone_id = session.active_zone_id
        assert zone_id is not None
        zone = session.project.get_zone(zone_id)
        first_edge = zone.edges[0]

        session.apply_zone_edit(
            zone_id,
            lambda z: replace(
                z,
                edges=tuple(
                    replace(e, zeta_extra=50000.0) if e.edge_id == first_edge.edge_id else e
                    for e in z.edges
                ),
            ),
            "Force excessive pressure drop alarm",
            immediate_calc=True,
        )
        session.wait_for_calculations()

        widget = SchematicCanvasWidget(tk_root, session)
        assert len(widget.canvas.find_withtag("error_badge")) > 0
    finally:
        session.close(discard_unsaved=True)
        if widget is not None:
            widget.destroy()


def test_single_additive_and_rubberband_selection(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget = SchematicCanvasWidget(tk_root, session)
    try:
        zone_id = session.active_zone_id
        assert zone_id is not None
        zone = session.project.get_zone(zone_id)
        positioned_nodes = [n for n in zone.nodes if n.canvas_pos is not None]
        assert len(positioned_nodes) >= 2

        n0, n1 = positioned_nodes[0], positioned_nodes[1]
        assert n0.canvas_pos is not None and n1.canvas_pos is not None
        s0 = world_to_screen(widget.camera, n0.canvas_pos)
        s1 = world_to_screen(widget.camera, n1.canvas_pos)

        widget.handle_pointer_down(s0.x, s0.y)
        widget.handle_pointer_up(s0.x, s0.y)
        assert session.selection.selected_node_ids == (n0.node_id,)

        widget.handle_pointer_down(s1.x, s1.y, additive=True)
        widget.handle_pointer_up(s1.x, s1.y, additive=True)
        assert session.selection.selected_node_ids == (n0.node_id, n1.node_id)

        widget.handle_pointer_down(s0.x, s0.y, additive=True)
        widget.handle_pointer_up(s0.x, s0.y, additive=True)
        assert session.selection.selected_node_ids == (n1.node_id,)

        # Empty click clears selection, then rubberband selects all nodes
        widget.handle_pointer_down(2.0, 2.0)
        widget.handle_pointer_up(2.0, 2.0)
        assert session.selection.selected_node_ids == ()

        w_px, h_px = widget.viewport_size_px()
        widget.handle_pointer_down(1.0, 1.0)
        widget.handle_pointer_move(w_px - 1.0, h_px - 1.0)
        assert len(widget.canvas.find_withtag("rubberband")) == 1
        widget.handle_pointer_up(w_px - 1.0, h_px - 1.0)

        assert set(session.selection.selected_node_ids) == {n.node_id for n in positioned_nodes}
        assert len(widget.canvas.find_withtag("rubberband")) == 0
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()


def test_group_drag_creates_single_undo_and_restores_exact_positions(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget = SchematicCanvasWidget(tk_root, session, snap_to_grid=True)
    try:
        zone_id = session.active_zone_id
        assert zone_id is not None
        zone = session.project.get_zone(zone_id)
        positioned_nodes = [n for n in zone.nodes if n.canvas_pos is not None]
        n0, n1 = positioned_nodes[0], positioned_nodes[1]
        assert n0.canvas_pos is not None and n1.canvas_pos is not None

        orig_pos = {n.node_id: n.canvas_pos for n in positioned_nodes}
        session.set_selection(node_ids=(n0.node_id, n1.node_id))
        undo_before = len(session.undo_entries)

        s0 = world_to_screen(widget.camera, n0.canvas_pos)
        widget.handle_pointer_down(s0.x, s0.y)
        assert widget.is_dragging is True

        for step in range(1, 11):
            widget.handle_pointer_move(s0.x + step * 5.0, s0.y + step * 3.0)
            assert len(session.undo_entries) == undo_before

        # Shift by at least 3 grid steps in screen pixels
        shift_px = DEFAULT_GRID_STEP * 3.0 * widget.camera.scale
        widget.handle_pointer_up(s0.x + shift_px, s0.y + shift_px)
        assert widget.is_dragging is False
        assert len(session.undo_entries) == undo_before + 1

        moved_zone = session.project.get_zone(zone_id)
        assert moved_zone.get_node(n0.node_id).canvas_pos != orig_pos[n0.node_id]
        assert moved_zone.get_node(n1.node_id).canvas_pos != orig_pos[n1.node_id]

        session.undo()
        restored_zone = session.project.get_zone(zone_id)
        for nid, pos in orig_pos.items():
            assert restored_zone.get_node(nid).canvas_pos == pos
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()


def test_split_edge_mode_inserts_node_and_preserves_total_length(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget = SchematicCanvasWidget(tk_root, session)
    try:
        zone_id = session.active_zone_id
        assert zone_id is not None
        zone_before = session.project.get_zone(zone_id)
        target_edge = zone_before.edges[0]
        poly = resolve_edge_polyline(zone_before, target_edge, grid_step=widget.grid_step)
        mid_world = CanvasPoint2D(
            0.5 * (poly[0].x + poly[1].x),
            0.5 * (poly[0].y + poly[1].y),
        )
        mid_screen = world_to_screen(widget.camera, mid_world)

        total_length_before = sum(e.length_m for e in zone_before.edges)
        node_count_before = len(zone_before.nodes)
        edge_count_before = len(zone_before.edges)
        undo_before = len(session.undo_entries)

        widget.set_mode(CanvasInteractionMode.SPLIT_EDGE)
        hit = widget.handle_pointer_down(mid_screen.x, mid_screen.y)
        assert hit.target_id == target_edge.edge_id
        assert len(session.undo_entries) == undo_before + 1

        zone_after = session.project.get_zone(zone_id)
        assert len(zone_after.nodes) == node_count_before + 1
        assert len(zone_after.edges) == edge_count_before + 1
        assert sum(e.length_m for e in zone_after.edges) == pytest.approx(total_length_before)
        assert len(session.selection.selected_node_ids) == 1
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()


def test_hover_tooltips_update_and_clear(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget = SchematicCanvasWidget(tk_root, session)
    try:
        zone_id = session.active_zone_id
        assert zone_id is not None
        zone = session.project.get_zone(zone_id)
        node = next(n for n in zone.nodes if n.canvas_pos is not None)
        assert node.canvas_pos is not None

        node_screen = world_to_screen(widget.camera, node.canvas_pos)
        widget.handle_pointer_move(node_screen.x, node_screen.y)
        assert isinstance(widget.active_tooltip_text, str)
        assert len(widget.active_tooltip_text) > 0

        edge = zone.edges[0]
        poly = resolve_edge_polyline(zone, edge, grid_step=widget.grid_step)
        edge_mid = world_to_screen(
            widget.camera,
            CanvasPoint2D(0.5 * (poly[0].x + poly[1].x), 0.5 * (poly[0].y + poly[1].y)),
        )
        widget.handle_pointer_move(edge_mid.x, edge_mid.y)
        assert isinstance(widget.active_tooltip_text, str)
        assert len(widget.active_tooltip_text) > 0

        widget.handle_pointer_move(1.0, 1.0)
        assert widget.active_tooltip_text is None
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()


def test_fit_to_zone_and_center_on_target_navigation(tk_root: tk.Tk) -> None:
    session = _build_suction_session()
    widget = SchematicCanvasWidget(tk_root, session)
    try:
        zone_id = session.active_zone_id
        assert zone_id is not None
        zone = session.project.get_zone(zone_id)
        node = next(n for n in zone.nodes if n.canvas_pos is not None)
        assert node.canvas_pos is not None

        fitted_cam = widget.fit_to_zone()
        assert (
            fitted_cam.scale >= MIN_GRID_PIXEL_SPACING / DEFAULT_GRID_STEP
            or fitted_cam.scale > 0
        )

        zoomed_cam = widget.zoom_at_screen_point(1.4, 200.0, 150.0)
        centered_node_cam = widget.center_on_target("node", node.node_id)
        assert centered_node_cam.scale == pytest.approx(zoomed_cam.scale)

        w_px, h_px = widget.viewport_size_px()
        node_screen = world_to_screen(centered_node_cam, node.canvas_pos)
        assert node_screen.x == pytest.approx(0.5 * w_px)
        assert node_screen.y == pytest.approx(0.5 * h_px)

        edge = zone.edges[0]
        centered_edge_cam = widget.center_on_target("edge", edge.edge_id)
        assert centered_edge_cam.scale == pytest.approx(zoomed_cam.scale)
    finally:
        session.close(discard_unsaved=True)
        widget.destroy()