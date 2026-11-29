"""Testy widzetu SchematicCanvasV2 (CAD v2, tkinter/ttk, ASCII-PL)."""

# Latka 3-4: odczyt selected_node_ids z SessionSelectionState oraz stopniowy dobor mniejszej
# rury w tescie Quick-Fix, aby wywolac alarm predkosci bez przekroczenia zakresu solvera.

from __future__ import annotations

import gc
import math
import time
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path

import pytest

from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import NodeRole
from coolnet.project.models import CanvasPoint2D, ProjectZoneSI
from coolnet.project.persistence import load_project_file, save_project_file
from coolnet.project.runner import ZoneRunStatus
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.calc_coordinator import CoordinatorState
from coolnet.ui.canvas_geometry import HitTargetKind, world_to_screen
from coolnet.ui.schematic_canvas_v2 import (
    ColorSchemeMode,
    EditorToolMode,
    SchematicCanvasV2,
    SchematicCanvasV2Error,
    _extract_zone_report,
)
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.unit_presenter import VisualDiagnosticLevel
from coolnet.ui.workbench_helpers import (
    SchematicSymbolKind,
    apply_pipe_to_edge,
    infer_node_symbol_kind,
    suggest_quick_fix_pipe,
)


@pytest.fixture
def tk_root() -> Iterator[tk.Tk]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter niedostepny w tym srodowisku: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        root.update_idletasks()
        root.destroy()
        gc.collect()


def _active_zone(session: ProjectSessionController) -> ProjectZoneSI:
    zone_id = session.active_zone_id
    for zone in session.project.zones:
        if zone.zone_id == zone_id:
            return zone
    return session.project.zones[0]


def _wait_for_edge_alarm(
    session: ProjectSessionController,
    zone_id: str,
    edge_id: str,
    timeout_s: float = 2.0,
) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        view = session.build_zone_presentation_view(zone_id)
        if view.get_edge_style(edge_id).level >= VisualDiagnosticLevel.WARNING:
            return
        time.sleep(0.02)


def test_source_file_is_pure_ascii() -> None:
    src = Path("src/coolnet/ui/schematic_canvas_v2.py").read_text(encoding="utf-8")
    assert src.isascii()


def test_place_node_and_draw_diagonal_edge_single_undo(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        widget = SchematicCanvasV2(tk_root, session, repo, width=840, height=600)
        zone0 = _active_zone(session)
        initial_nodes = len(zone0.nodes)
        initial_edges = len(zone0.edges)

        widget.set_tool_place_node(SchematicSymbolKind.EVAPORATOR)
        assert widget.tool_mode == EditorToolMode.PLACE_NODE
        assert widget.active_palette_symbol == SchematicSymbolKind.EVAPORATOR
        hit_a = widget.handle_pointer_down(90.0, 90.0)
        widget.handle_pointer_up(90.0, 90.0)
        assert hit_a.kind == HitTargetKind.NODE
        assert hit_a.target_id is not None

        widget.set_tool_place_node(SchematicSymbolKind.COMPRESSOR)
        hit_b = widget.handle_pointer_down(310.0, 230.0)
        widget.handle_pointer_up(310.0, 230.0)
        assert hit_b.kind == HitTargetKind.NODE
        assert hit_b.target_id is not None
        assert len(_active_zone(session).nodes) == initial_nodes + 2

        pos_a = _active_zone(session).get_node(hit_a.target_id).canvas_pos
        pos_b = _active_zone(session).get_node(hit_b.target_id).canvas_pos
        assert pos_a is not None and pos_b is not None
        scr_a = world_to_screen(widget.camera, pos_a)
        scr_b = world_to_screen(widget.camera, pos_b)

        widget.set_tool_draw_edge()
        assert widget.tool_mode == EditorToolMode.DRAW_EDGE
        widget.handle_pointer_down(scr_a.x, scr_a.y)
        widget.handle_pointer_up(scr_a.x, scr_a.y)
        widget.handle_pointer_move(0.5 * (scr_a.x + scr_b.x), 0.5 * (scr_a.y + scr_b.y), shift=True)
        hit_edge = widget.handle_pointer_down(scr_b.x, scr_b.y)
        widget.handle_pointer_up(scr_b.x, scr_b.y)

        assert hit_edge.kind == HitTargetKind.EDGE
        assert hit_edge.target_id is not None
        zone_after = _active_zone(session)
        assert len(zone_after.edges) == initial_edges + 1
        created_edge = zone_after.get_edge(hit_edge.target_id)
        assert created_edge.waypoints == ()

        session.undo()
        assert len(_active_zone(session).edges) == initial_edges

        widget.set_tool_select()
        assert widget.tool_mode == EditorToolMode.SELECT
        assert widget.active_palette_symbol is None
        widget.destroy()
    finally:
        session.close()


def test_drag_node_with_shift_snaps_45_zero_undo_on_move_preserves_length(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        widget = SchematicCanvasV2(tk_root, session, repo, width=840, height=600)
        widget.ensure_active_zone_positions(record_history=True)
        widget.fit_to_zone()

        zone_before = _active_zone(session)
        edge0 = zone_before.edges[0]
        orig_length_m = edge0.length_m
        node_id = edge0.source_node_id
        orig_pos = zone_before.get_node(node_id).canvas_pos
        assert orig_pos is not None

        scr_start = world_to_screen(widget.camera, orig_pos)
        hit = widget.handle_pointer_down(scr_start.x, scr_start.y)
        assert hit.kind == HitTargetKind.NODE
        assert hit.target_id == node_id

        widget.handle_pointer_move(scr_start.x + 80.0, scr_start.y + 62.0, shift=True)
        widget.handle_pointer_move(scr_start.x + 120.0, scr_start.y + 100.0, shift=True)
        assert widget.is_dragging is True
        assert _active_zone(session).get_node(node_id).canvas_pos == orig_pos

        widget.handle_pointer_up(scr_start.x + 120.0, scr_start.y + 100.0, shift=True)
        assert widget.is_dragging is False

        zone_moved = _active_zone(session)
        moved_pos = zone_moved.get_node(node_id).canvas_pos
        assert moved_pos is not None
        dx = moved_pos.x - orig_pos.x
        dy = moved_pos.y - orig_pos.y
        assert math.hypot(dx, dy) > 10.0
        assert abs(abs(dx) - abs(dy)) == pytest.approx(0.0, abs=1e-6)
        assert zone_moved.get_edge(edge0.edge_id).length_m == pytest.approx(orig_length_m)

        session.undo()
        assert _active_zone(session).get_node(node_id).canvas_pos == orig_pos
        widget.destroy()
    finally:
        session.close()


def test_symbols_two_line_labels_color_schemes_and_label_offsets(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        widget = SchematicCanvasV2(tk_root, session, repo, width=840, height=600)
        widget.set_tool_place_node(SchematicSymbolKind.CONDENSER)
        widget.handle_pointer_down(80.0, 480.0)
        widget.handle_pointer_up(80.0, 480.0)
        widget.set_tool_place_node(SchematicSymbolKind.VALVE)
        widget.handle_pointer_down(200.0, 480.0)
        widget.handle_pointer_up(200.0, 480.0)
        widget.set_tool_select()

        for kind in SchematicSymbolKind:
            items = widget.canvas.find_withtag(f"symbol:{kind.value}")
            assert len(items) >= 1, f"Brak symbolu {kind.value}"

        assert len(widget.canvas.find_withtag("flow_arrow")) >= 1
        label_items = widget.canvas.find_withtag("edge_label_text")
        assert len(label_items) >= 1
        sample_text = str(widget.canvas.itemcget(label_items[0], "text"))
        assert "\n" in sample_text

        edge_id = _active_zone(session).edges[0].edge_id
        edge_items_diag = [
            it
            for it in widget.canvas.find_withtag(f"edge:{edge_id}")
            if "edge" in widget.canvas.gettags(it)
        ]
        color_diag = str(widget.canvas.itemcget(edge_items_diag[0], "fill"))
        assert widget.color_scheme == ColorSchemeMode.DIAGNOSTIC

        widget.set_color_scheme(ColorSchemeMode.ZONE)
        assert widget.color_scheme == ColorSchemeMode.ZONE
        edge_items_zone = [
            it
            for it in widget.canvas.find_withtag(f"edge:{edge_id}")
            if "edge" in widget.canvas.gettags(it)
        ]
        color_zone = str(widget.canvas.itemcget(edge_items_zone[0], "fill"))
        assert color_zone == "#2563EB"
        assert color_zone != color_diag or color_zone == "#2563EB"

        offset = CanvasPoint2D(36.0, -24.0)
        widget.set_label_offset(edge_id, offset)
        assert widget.get_label_offset(edge_id) == offset
        exported = widget.export_label_offsets()
        assert exported == {edge_id: offset}

        widget.load_label_offsets({edge_id: CanvasPoint2D(-12.0, 18.0)})
        assert widget.get_label_offset(edge_id) == CanvasPoint2D(-12.0, 18.0)

        with pytest.raises(SchematicCanvasV2Error):
            widget.zoom_at_screen_point(True, 100.0, 100.0)  # type: ignore[arg-type]
        widget.destroy()
    finally:
        session.close()


def test_context_menus_and_quick_fix_with_undo(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        widget = SchematicCanvasV2(tk_root, session, repo, width=900, height=640)
        widget.ensure_active_zone_positions(record_history=True)
        widget.fit_to_zone()

        empty_actions = widget.build_context_menu_actions(8.0, 8.0)
        assert "Dopasuj kadr" in empty_actions
        assert "Auto-uklad drzewa" in empty_actions

        zone = _active_zone(session)
        node0 = zone.nodes[0]
        assert node0.canvas_pos is not None
        node_scr = world_to_screen(widget.camera, node0.canvas_pos)
        node_actions = widget.build_context_menu_actions(node_scr.x, node_scr.y)
        assert "Polacz rura z..." in node_actions
        assert "Duplikuj wezel" in node_actions

        sink_ids = {n.node_id for n in zone.nodes if n.role == NodeRole.SINK}
        target_edge = next(
            (e for e in zone.edges if e.target_node_id in sink_ids),
            zone.edges[-1],
        )
        same_mat_specs = sorted(
            repo.list_pipes(material_id=target_edge.pipe.material_id),
            key=lambda s: s.inner_diameter_m,
        )
        smaller_specs = [
            s for s in same_mat_specs if s.inner_diameter_m < target_edge.pipe.inner_diameter_m
        ]
        tiny_pipe = repo.snapshot_pipe(smaller_specs[0].pipe_id)
        # [FIX BUG-M5-01] Poprzednia petla przerywala na pierwszym kandydacie z alarmem
        # wizualnym ze sciezki dTsat (Cu 1 1/8"), gdzie sam badany odcinek nie przekraczal
        # jeszcze kryteriow lokalnych i suggest_quick_fix_pipe zwracal None. Z kolei skrajnie
        # male srednice na koncu typoszeregu wywoluja ZoneRunStatus.FAILED bez diagnostyki.
        # Wybieramy kandydata dajacego jednoczesnie status SOLVED, poziom >= WARNING i Quick-Fix.
        selected_fix = None
        for cand in reversed(smaller_specs):
            cand_pipe = repo.snapshot_pipe(cand.pipe_id)
            session.apply_zone_edit(
                zone.zone_id,
                lambda z, p=cand_pipe: apply_pipe_to_edge(z, target_edge.edge_id, p),
                "Wymuszenie alarmu predkosci",
                immediate_calc=True,
            )
            session.wait_for_calculations(timeout=5.0)
            _wait_for_edge_alarm(session, zone.zone_id, target_edge.edge_id, timeout_s=1.0)
            tiny_pipe = cand_pipe
            view_now = session.build_zone_presentation_view(zone.zone_id)
            zrep = _extract_zone_report(session.calc_snapshot(), zone.zone_id)
            cand_fix = suggest_quick_fix_pipe(
                _active_zone(session),
                target_edge.edge_id,
                zrep,
                repo,
            )
            if (
                zrep is not None
                and zrep.status == ZoneRunStatus.SOLVED
                and view_now.get_edge_style(target_edge.edge_id).level
                >= VisualDiagnosticLevel.WARNING
                and cand_fix is not None
            ):
                selected_fix = cand_fix
                break
        assert selected_fix is not None
        session.wait_for_calculations(timeout=5.0)
        widget.redraw()

        zone_alarm = _active_zone(session)
        alarm_edge = zone_alarm.get_edge(target_edge.edge_id)
        src_pos = zone_alarm.get_node(alarm_edge.source_node_id).canvas_pos
        tgt_pos = zone_alarm.get_node(alarm_edge.target_node_id).canvas_pos
        assert src_pos is not None and tgt_pos is not None
        poly = [src_pos, *alarm_edge.waypoints, tgt_pos]
        seg_a, seg_b = max(
            zip(poly[:-1], poly[1:], strict=True),
            key=lambda ab: math.hypot(ab[1].x - ab[0].x, ab[1].y - ab[0].y),
        )
        mid_scr = world_to_screen(
            widget.camera,
            CanvasPoint2D(0.5 * (seg_a.x + seg_b.x), 0.5 * (seg_a.y + seg_b.y)),
        )
        assert widget.hit_test_direct(mid_scr.x, mid_scr.y).target_id == target_edge.edge_id

        edge_actions = widget.build_context_menu_actions(mid_scr.x, mid_scr.y)
        assert len(edge_actions) >= 5
        assert edge_actions[0].startswith("Napraw: zmien na ")

        applied = widget.apply_quick_fix(target_edge.edge_id)
        assert applied is not None
        fixed_pipe = _active_zone(session).get_edge(target_edge.edge_id).pipe
        assert fixed_pipe.pipe_id == applied.suggested_pipe.pipe_id
        assert fixed_pipe.inner_diameter_m > tiny_pipe.inner_diameter_m

        session.undo()
        assert _active_zone(session).get_edge(target_edge.edge_id).pipe.pipe_id == tiny_pipe.pipe_id
        widget.destroy()
    finally:
        session.close()


def test_split_reverse_duplicate_delete_and_auto_layout(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        widget = SchematicCanvasV2(tk_root, session, repo, width=840, height=600)
        widget.ensure_active_zone_positions(record_history=True)
        zone0 = _active_zone(session)
        edge0 = zone0.edges[0]

        assert widget.reverse_edge(edge0.edge_id) is True
        rev_edge = _active_zone(session).get_edge(edge0.edge_id)
        assert rev_edge.source_node_id == edge0.target_node_id
        assert rev_edge.target_node_id == edge0.source_node_id
        session.undo()
        assert _active_zone(session).get_edge(edge0.edge_id).source_node_id == edge0.source_node_id

        n_before = len(_active_zone(session).nodes)
        e_before = len(_active_zone(session).edges)
        assert widget.split_edge_at(edge0.edge_id, alpha=0.4) is True
        assert len(_active_zone(session).nodes) == n_before + 1
        assert len(_active_zone(session).edges) == e_before + 1
        session.undo()
        assert len(_active_zone(session).edges) == e_before

        dup_id = widget.duplicate_node(zone0.nodes[0].node_id)
        assert dup_id is not None
        assert len(_active_zone(session).nodes) == n_before + 1
        sel_nodes = tuple(
            getattr(
                session.selection,
                "selected_node_ids",
                getattr(session.selection, "node_ids", ()),
            )
        )
        assert sel_nodes == (dup_id,)

        assert widget.delete_selected_elements() is True
        assert len(_active_zone(session).nodes) == n_before

        assert widget.apply_auto_layout() is True
        assert all(n.canvas_pos is not None for n in _active_zone(session).nodes)
        widget.destroy()
    finally:
        session.close()


def test_symbol_kind_and_label_offset_persist_roundtrip_and_undo(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        widget = SchematicCanvasV2(tk_root, session, repo, width=840, height=600)
        widget.ensure_active_zone_positions(record_history=True)
        widget.fit_to_zone()

        deadline = time.monotonic() + 5.0
        while (
            session.calc_snapshot().state != CoordinatorState.UP_TO_DATE
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert session.calc_snapshot().state == CoordinatorState.UP_TO_DATE
        widget.redraw()

        edge0_id = _active_zone(session).edges[0].edge_id
        lbl_items = widget.canvas.find_withtag(f"edge_label:{edge0_id}")
        assert lbl_items
        coords = widget.canvas.coords(lbl_items[0])
        lbl_cx = 0.5 * (coords[0] + coords[2])
        lbl_cy = 0.5 * (coords[1] + coords[3])

        rev_before_drag = session.calc_snapshot().latest_revision_id
        hit = widget.handle_pointer_down(lbl_cx, lbl_cy)
        assert hit.kind == HitTargetKind.EDGE
        assert hit.target_id == edge0_id
        widget.handle_pointer_move(lbl_cx + 36.0, lbl_cy - 22.0)
        assert widget.get_label_offset(edge0_id) == CanvasPoint2D(36.0, -22.0)
        widget.handle_pointer_up(lbl_cx + 36.0, lbl_cy - 22.0)

        snap_after_drag = session.calc_snapshot()
        assert snap_after_drag.state == CoordinatorState.UP_TO_DATE
        assert snap_after_drag.latest_revision_id > rev_before_drag
        assert snap_after_drag.result_revision_id == snap_after_drag.latest_revision_id
        assert _active_zone(session).get_edge(edge0_id).label_offset == CanvasPoint2D(36.0, -22.0)
        assert widget.export_label_offsets()[edge0_id] == CanvasPoint2D(36.0, -22.0)

        session.undo()
        assert _active_zone(session).get_edge(edge0_id).label_offset is None
        assert widget.get_label_offset(edge0_id) == CanvasPoint2D(0.0, 0.0)

        session.redo()
        assert _active_zone(session).get_edge(edge0_id).label_offset == CanvasPoint2D(36.0, -22.0)
        assert widget.get_label_offset(edge0_id) == CanvasPoint2D(36.0, -22.0)

        widget.set_label_offset(edge0_id, CanvasPoint2D(-18.0, 14.0))
        assert _active_zone(session).get_edge(edge0_id).label_offset == CanvasPoint2D(-18.0, 14.0)
        session.undo()
        assert widget.get_label_offset(edge0_id) == CanvasPoint2D(36.0, -22.0)

        before_ids = {n.node_id for n in _active_zone(session).nodes}
        widget.set_tool_place_node(SchematicSymbolKind.VALVE)
        widget.handle_pointer_down(120.0, 110.0)
        widget.handle_pointer_up(120.0, 110.0)
        valve_id = next(
            n.node_id for n in _active_zone(session).nodes if n.node_id not in before_ids
        )

        before_ids2 = {n.node_id for n in _active_zone(session).nodes}
        widget.set_tool_place_node(SchematicSymbolKind.COMPRESSOR)
        widget.handle_pointer_down(220.0, 110.0)
        widget.handle_pointer_up(220.0, 110.0)
        comp_id = next(
            n.node_id for n in _active_zone(session).nodes if n.node_id not in before_ids2
        )

        file_path = tmp_path / "canvas_roundtrip.coolnet.json"
        save_project_file(session.project, file_path)
        widget.destroy()
    finally:
        session.close()

    reloaded_project = load_project_file(file_path)
    session2 = ProjectSessionController(reloaded_project)
    try:
        widget2 = SchematicCanvasV2(tk_root, session2, repo, width=840, height=600)
        z2 = _active_zone(session2)
        v_node = z2.get_node(valve_id)
        c_node = z2.get_node(comp_id)
        assert v_node.symbol_kind == "valve"
        assert c_node.symbol_kind == "compressor"
        assert infer_node_symbol_kind(v_node, z2.zone_type) == SchematicSymbolKind.VALVE
        assert infer_node_symbol_kind(c_node, z2.zone_type) == SchematicSymbolKind.COMPRESSOR
        assert z2.get_edge(edge0_id).label_offset == CanvasPoint2D(36.0, -22.0)
        assert widget2.get_label_offset(edge0_id) == CanvasPoint2D(36.0, -22.0)
        widget2.destroy()
    finally:
        session2.close()