from __future__ import annotations

import inspect
import tkinter as tk

import pytest

from coolnet.catalog.repository import CatalogRepository
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui import workbench_helpers
from coolnet.ui.canvas_geometry import HitTargetKind
from coolnet.ui.schematic_canvas_v2 import SchematicCanvasV2
from coolnet.ui.session_controller import ProjectSessionController


def test_workbench_helpers_removes_fittings_converter_and_keeps_core_api() -> None:
    assert not hasattr(workbench_helpers, "ValveLossConversionSI")
    assert not hasattr(workbench_helpers, "convert_local_loss_metrics_si")
    for expected in (
        "SchematicSymbolKind",
        "QuickFixSuggestion",
        "SaturationRowSI",
        "FluidStateCalcResultSI",
        "suggest_quick_fix_pipe",
        "build_saturation_table_si",
        "evaluate_fluid_point_si",
    ):
        assert hasattr(workbench_helpers, expected)


def test_schematic_canvas_init_signature_omits_open_in_fittings() -> None:
    params = inspect.signature(SchematicCanvasV2.__init__).parameters
    assert "on_open_in_fittings" not in params
    assert "on_open_in_quick_pipe" in params
    assert not hasattr(SchematicCanvasV2, "_open_fittings_cmd")


def test_edge_context_menu_keeps_quick_pipe_and_omits_fittings() -> None:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    root.withdraw()

    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    try:
        canvas = SchematicCanvasV2(root, session, repo, width=900, height=640)
        canvas.ensure_active_zone_positions(record_history=False)
        canvas.fit_to_zone()

        zone = next(
            (z for z in session.project.zones if z.zone_id == session.active_zone_id),
            session.project.zones[0],
        )
        assert len(zone.edges) > 0
        edge_ids = {edge.edge_id for edge in zone.edges}
        edge_hit_pt: tuple[float, float] | None = None
        for y_px in range(16, 624, 16):
            for x_px in range(16, 884, 16):
                hit = canvas.hit_test_direct(float(x_px), float(y_px))
                if hit.kind == HitTargetKind.EDGE and hit.target_id in edge_ids:
                    edge_hit_pt = (float(x_px), float(y_px))
                    break
            if edge_hit_pt is not None:
                break
        assert edge_hit_pt is not None
        actions = canvas.build_context_menu_actions(edge_hit_pt[0], edge_hit_pt[1])

        assert "Otworz w Szybka rura" in actions
        assert "Odwroc kierunek rury" in actions
        assert "Usun rure" in actions
        assert "Otworz w Ksztaltki" not in actions
    finally:
        root.destroy()