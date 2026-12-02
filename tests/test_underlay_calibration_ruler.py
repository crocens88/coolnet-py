from __future__ import annotations

import dataclasses
import tkinter as tk
from pathlib import Path

import pytest
from PIL import Image

from coolnet.catalog.repository import CatalogRepository
from coolnet.project.models import CanvasPoint2D, ProjectUnderlaySI
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.canvas_geometry import world_to_screen
from coolnet.ui.main_window import CoolNetMainWindow
from coolnet.ui.schematic_canvas_v2 import (
    EditorToolMode,
    SchematicCanvasV2,
    SchematicCanvasV2Error,
)
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.underlay_geometry import UnderlayGeometryError


def _create_sample_png(tmp_path: Path) -> Path:
    img_path = tmp_path / "plan.png"
    Image.new("RGB", (400, 300), color=(240, 240, 240)).save(img_path)
    return img_path


def _attach_underlay(session: ProjectSessionController, img_path: Path) -> str:
    zone_id = session.active_zone_id
    assert zone_id is not None
    underlay = ProjectUnderlaySI(
        image_path=str(img_path),
        image_width_px=400,
        image_height_px=300,
    )
    session.apply_zone_edit(
        zone_id,
        lambda z: dataclasses.replace(z, underlay=underlay),
        "Attach underlay",
    )
    return zone_id


def test_calibration_two_points_mouse_and_undo_redo(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(project, auto_calculate_on_init=False)
    repo = CatalogRepository()
    zone_id = _attach_underlay(session, _create_sample_png(tmp_path))

    captured: list[tuple[CanvasPoint2D, CanvasPoint2D]] = []
    canvas = SchematicCanvasV2(
        tk_root,
        session,
        repo,
        on_calibration_points_selected=lambda p1, p2: captured.append((p1, p2)),
    )
    try:
        canvas.set_tool_calibrate_underlay()
        assert canvas.tool_mode == EditorToolMode.CALIBRATE_UNDERLAY

        s1 = world_to_screen(canvas.camera, CanvasPoint2D(0.0, 0.0))
        s2 = world_to_screen(canvas.camera, CanvasPoint2D(200.0, 0.0))
        canvas.handle_pointer_down(s1.x, s1.y)
        assert len(canvas.calibration_points_world) == 1
        assert len(captured) == 0

        canvas.handle_pointer_down(s2.x, s2.y)
        assert len(canvas.calibration_points_world) == 2
        assert len(captured) == 1

        updated = canvas.apply_underlay_calibration(10.0)
        assert updated.meters_per_world_unit == pytest.approx(0.05)
        assert canvas.tool_mode == EditorToolMode.SELECT
        assert len(canvas.calibration_points_world) == 0

        zone = session.project.get_zone(zone_id)
        assert zone.underlay is not None
        assert zone.underlay.meters_per_world_unit == pytest.approx(0.05)

        session.undo()
        zone_undo = session.project.get_zone(zone_id)
        assert zone_undo.underlay is not None
        assert zone_undo.underlay.meters_per_world_unit is None

        session.redo()
        zone_redo = session.project.get_zone(zone_id)
        assert zone_redo.underlay is not None
        assert zone_redo.underlay.meters_per_world_unit == pytest.approx(0.05)
    finally:
        canvas.destroy()
        session.close(discard_unsaved=True)


def test_calibration_rejects_missing_underlay_and_invalid_inputs(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(project, auto_calculate_on_init=False)
    repo = CatalogRepository()
    canvas = SchematicCanvasV2(tk_root, session, repo)
    try:
        with pytest.raises(SchematicCanvasV2Error):
            canvas.set_tool_calibrate_underlay()

        zone_id = _attach_underlay(session, _create_sample_png(tmp_path))
        rev_before = session.revision_id

        with pytest.raises(UnderlayGeometryError):
            canvas.apply_underlay_calibration(
                5.0,
                p1_world=CanvasPoint2D(10.0, 10.0),
                p2_world=CanvasPoint2D(10.0, 10.0),
            )

        with pytest.raises(UnderlayGeometryError):
            canvas.apply_underlay_calibration(
                0.0,
                p1_world=CanvasPoint2D(0.0, 0.0),
                p2_world=CanvasPoint2D(100.0, 0.0),
            )

        assert session.revision_id == rev_before
        zone = session.project.get_zone(zone_id)
        assert zone.underlay is not None
        assert zone.underlay.meters_per_world_unit is None
    finally:
        canvas.destroy()
        session.close(discard_unsaved=True)


def test_measure_ruler_and_apply_length_with_undo_and_node_move_invariant(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(project, auto_calculate_on_init=False)
    repo = CatalogRepository()
    zone_id = _attach_underlay(session, _create_sample_png(tmp_path))
    canvas = SchematicCanvasV2(tk_root, session, repo)
    try:
        canvas.set_tool_measure_ruler()
        assert canvas.tool_mode == EditorToolMode.MEASURE_RULER

        for pt in (
            CanvasPoint2D(0.0, 0.0),
            CanvasPoint2D(60.0, 0.0),
            CanvasPoint2D(60.0, 80.0),
        ):
            sp = world_to_screen(canvas.camera, pt)
            canvas.handle_pointer_down(sp.x, sp.y)

        uncalibrated = canvas.ruler_measurement
        assert uncalibrated is not None
        assert not uncalibrated.is_calibrated
        assert uncalibrated.total_world_length == pytest.approx(140.0)
        assert uncalibrated.total_physical_length_m is None

        edge = session.project.get_zone(zone_id).edges[0]
        orig_len = edge.length_m
        session.set_selection(edge_ids=(edge.edge_id,))
        with pytest.raises(SchematicCanvasV2Error):
            canvas.apply_ruler_length_to_selected_edge()

        canvas.apply_underlay_calibration(
            10.0,
            p1_world=CanvasPoint2D(0.0, 0.0),
            p2_world=CanvasPoint2D(100.0, 0.0),
        )
        calibrated = canvas.ruler_measurement
        assert calibrated is not None
        assert calibrated.is_calibrated
        assert calibrated.total_physical_length_m == pytest.approx(14.0)

        applied = canvas.apply_ruler_length_to_selected_edge()
        assert applied == pytest.approx(14.0)
        assert session.project.get_zone(zone_id).get_edge(
            edge.edge_id
        ).length_m == pytest.approx(14.0)

        node = session.project.get_zone(zone_id).nodes[0]
        node_pos = node.canvas_pos or CanvasPoint2D(0.0, 0.0)
        s_start = world_to_screen(canvas.camera, node_pos)
        s_end = world_to_screen(
            canvas.camera,
            CanvasPoint2D(node_pos.x + 40.0, node_pos.y + 20.0),
        )
        canvas.handle_pointer_down(s_start.x, s_start.y)
        canvas.handle_pointer_move(s_end.x, s_end.y)
        canvas.handle_pointer_up(s_end.x, s_end.y)
        assert session.project.get_zone(zone_id).get_edge(
            edge.edge_id
        ).length_m == pytest.approx(14.0)

        session.undo()
        session.undo()
        assert session.project.get_zone(zone_id).get_edge(
            edge.edge_id
        ).length_m == pytest.approx(orig_len)
    finally:
        canvas.destroy()
        session.close(discard_unsaved=True)


def test_main_window_underlay_calibration_and_ruler_api(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(project, auto_calculate_on_init=False)
    win = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        assert not win.start_underlay_calibration_tool()
        loaded = win.load_zone_underlay(_create_sample_png(tmp_path))
        assert loaded is not None

        assert win.start_underlay_calibration_tool()
        calibrated = win.calibrate_zone_underlay_from_points(
            CanvasPoint2D(0.0, 0.0),
            CanvasPoint2D(200.0, 0.0),
            20.0,
        )
        assert calibrated.meters_per_world_unit == pytest.approx(0.1)

        assert win.start_measure_ruler_tool()
        for pt in (CanvasPoint2D(0.0, 0.0), CanvasPoint2D(50.0, 0.0)):
            sp = world_to_screen(win.canvas_widget.camera, pt)
            win.canvas_widget.handle_pointer_down(sp.x, sp.y)

        zone_id = session.active_zone_id
        assert zone_id is not None
        edge_id = session.project.get_zone(zone_id).edges[0].edge_id
        session.set_selection(edge_ids=(edge_id,))

        applied = win.apply_ruler_length_to_selected_edge()
        assert applied == pytest.approx(5.0)
        assert session.project.get_zone(zone_id).get_edge(
            edge_id
        ).length_m == pytest.approx(5.0)
    finally:
        win.destroy()
        session.close(discard_unsaved=True)
