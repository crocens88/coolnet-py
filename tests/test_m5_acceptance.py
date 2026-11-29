from __future__ import annotations

import inspect
import subprocess
import sys
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path

import pytest

from coolnet.catalog.factory_data import MAT_CU_DHP
from coolnet.project.models import (
    CanvasPoint2D,
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.project.runner import evaluate_project_zone_si
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.main_window import CoolNetMainWindow
from coolnet.ui.module_panels import WORKBENCH_MODULE_KEYS
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.workbench_helpers import SchematicSymbolKind, suggest_quick_fix_pipe


@pytest.fixture
def tk_root() -> Iterator[tk.Tk]:
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")

    try:
        yield root
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass


def _default_zone_evaluator():
    return inspect.signature(ProjectSessionController.__init__).parameters[
        "zone_evaluator"
    ].default


def test_m5_lazy_imports_do_not_load_tkinter() -> None:
    code = (
        "import sys; "
        "import coolnet.ui; "
        "import coolnet.ui.bom_opex; "
        "import coolnet.cli; "
        "assert 'tkinter' not in sys.modules, 'tkinter was eagerly imported'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_m5_e2e_workbench_cross_actions_quickfix_units_and_persistence(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    base_eval = _default_zone_evaluator()
    eval_counter = {"calls": 0}

    def counting_evaluator(zone: ProjectZoneSI):
        eval_counter["calls"] += 1
        return base_eval(zone)

    proj_3z = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    session = ProjectSessionController(
        proj_3z,
        debounce_s=0.005,
        zone_evaluator=counting_evaluator,
        auto_calculate_on_init=True,
    )
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        session.wait_for_calculations(timeout=5.0)
        window.refresh_all_views()

        assert len(session.project.zones) == 3
        for mod_key in WORKBENCH_MODULE_KEYS:
            window.switch_module(mod_key)
            assert window.active_module_key == mod_key
        window.switch_module("network")

        zone_id = session.active_zone_id
        assert zone_id is not None
        zone0 = session.project.get_zone(zone_id)
        edge0 = zone0.edges[0]
        session.set_selection(edge_ids=(edge0.edge_id,))
        window.refresh_all_views()

        window.switch_module("quick_pipe")
        assert window.quick_pipe_panel.load_from_selected_edge(edge0.edge_id) is True
        cu_pipes = sorted(
            window.catalog_repo.list_pipes(material_id=MAT_CU_DHP),
            key=lambda p: p.inner_diameter_m,
        )
        alt_pipe = next(
            (p for p in cu_pipes if p.inner_diameter_m > edge0.pipe.inner_diameter_m),
            cu_pipes[-1],
        )
        window.quick_pipe_panel.select_pipe(alt_pipe.pipe_id)
        qc_out = window.quick_pipe_panel.run_calculation()
        assert qc_out.ok is True
        assert window.quick_pipe_panel.apply_to_selected_edge(edge0.edge_id) is True
        assert (
            session.project.get_zone(zone_id).get_edge(edge0.edge_id).pipe.pipe_id
            == alt_pipe.pipe_id
        )
        session.undo()
        assert (
            session.project.get_zone(zone_id).get_edge(edge0.edge_id).pipe.pipe_id
            == edge0.pipe.pipe_id
        )
        session.redo()
        assert (
            session.project.get_zone(zone_id).get_edge(edge0.edge_id).pipe.pipe_id
            == alt_pipe.pipe_id
        )
        session.undo()

        window.switch_module("fluid")
        sat_rows = window.fluid_panel.refresh_saturation_table()
        assert len(sat_rows) > 0
        pt = window.fluid_panel.calculate_state_point()
        assert pt is not None
        if window.fluid_panel.apply_to_active_zone():
            session.undo()

        window.switch_module("fittings")
        conv = window.fittings_panel.convert_current_input()
        assert conv is not None
        added_sum = window.fittings_panel.add_converted_to_basket("Zawor testowy")
        assert added_sum > 0.0
        zeta_before = session.project.get_zone(zone_id).get_edge(edge0.edge_id).zeta_extra
        assert window.fittings_panel.apply_sum_to_selected_edge(edge0.edge_id) is True
        zeta_after = session.project.get_zone(zone_id).get_edge(edge0.edge_id).zeta_extra
        assert zeta_after > zeta_before
        session.undo()
        assert (
            session.project.get_zone(zone_id).get_edge(edge0.edge_id).zeta_extra
            == pytest.approx(zeta_before)
        )

        window.switch_module("bom")
        bom_rep = window.bom_panel.refresh_bom()
        assert bom_rep.total_net_length_m > 0.0

        window.switch_module("opex")
        assert window.opex_panel.load_from_selected_edge(edge0.edge_id) is True
        opex_res = window.opex_panel.run_comparison()
        assert opex_res is not None
        if window.opex_panel.apply_winner_to_selected_edge(edge0.edge_id):
            session.undo()

        window.switch_module("network")
        qf_target_edge: ProjectEdgeSI | None = None
        qf_pipe_snap = None
        cur_zone0 = session.project.get_zone(zone_id)
        for cand_edge in cur_zone0.edges:
            smaller = [
                p
                for p in reversed(cu_pipes)
                if p.inner_diameter_m < cand_edge.pipe.inner_diameter_m
            ]
            larger = [
                p
                for p in reversed(cu_pipes)
                if p.inner_diameter_m > cand_edge.pipe.inner_diameter_m
            ]
            for cand_pipe in (*smaller, *larger):
                cand_snap = window.catalog_repo.snapshot_pipe(cand_pipe.pipe_id)
                probe_zone = upsert_zone_edge(
                    cur_zone0,
                    ProjectEdgeSI(
                        edge_id=cand_edge.edge_id,
                        source_node_id=cand_edge.source_node_id,
                        target_node_id=cand_edge.target_node_id,
                        pipe=cand_snap,
                        length_m=cand_edge.length_m,
                        elevation_change_m=cand_edge.elevation_change_m,
                        fittings=cand_edge.fittings,
                        area_changes=cand_edge.area_changes,
                        zeta_extra=cand_edge.zeta_extra,
                        ambient_heat_w=cand_edge.ambient_heat_w,
                        waypoints=cand_edge.waypoints,
                    ),
                )
                probe_rep = evaluate_project_zone_si(probe_zone)
                if (
                    suggest_quick_fix_pipe(
                        probe_zone,
                        cand_edge.edge_id,
                        probe_rep,
                        window.catalog_repo,
                    )
                    is not None
                ):
                    qf_target_edge = cand_edge
                    qf_pipe_snap = cand_snap
                    break
            if qf_target_edge is not None:
                break

        assert qf_target_edge is not None and qf_pipe_snap is not None
        session.apply_zone_edit(
            zone_id,
            lambda z: upsert_zone_edge(
                z,
                ProjectEdgeSI(
                    edge_id=qf_target_edge.edge_id,
                    source_node_id=qf_target_edge.source_node_id,
                    target_node_id=qf_target_edge.target_node_id,
                    pipe=qf_pipe_snap,
                    length_m=qf_target_edge.length_m,
                    elevation_change_m=qf_target_edge.elevation_change_m,
                    fittings=qf_target_edge.fittings,
                    area_changes=qf_target_edge.area_changes,
                    zeta_extra=qf_target_edge.zeta_extra,
                    ambient_heat_w=qf_target_edge.ambient_heat_w,
                    waypoints=qf_target_edge.waypoints,
                ),
            ),
            "Trigger quick-fix on solvable pipe",
            immediate_calc=True,
        )
        session.wait_for_calculations(timeout=5.0)
        session.set_selection(edge_ids=(qf_target_edge.edge_id,))
        window.refresh_all_views()

        qf = window.inspector_panel.current_quick_fix
        assert qf is not None
        applied_qf = window.inspector_panel.apply_quick_fix()
        assert applied_qf is not None
        assert (
            session.project.get_zone(zone_id)
            .get_edge(qf_target_edge.edge_id)
            .pipe.pipe_id
            == applied_qf.suggested_pipe.pipe_id
        )
        session.undo()

        session.wait_for_calculations(timeout=5.0)
        calls_before_units = eval_counter["calls"]
        new_prefs = DisplayPreferencesSI(
            p_atm_pa=100_000.0,
            pressure_unit="bar(g)",
            pressure_drop_unit="bar",
            temperature_unit="K",
            temp_delta_unit="K",
            length_unit="mm",
            mass_flow_unit="kg/s",
        )
        window.set_display_preferences(new_prefs)
        session.wait_for_calculations(timeout=2.0)
        assert eval_counter["calls"] == calls_before_units
        assert "bar(g)" in window.units_summary_text
        assert "p_atm=100000 Pa" in window.units_summary_text

        cur_zone = session.project.get_zone(zone_id)
        node0 = cur_zone.nodes[0]
        cur_edge0 = cur_zone.get_edge(edge0.edge_id)
        saved_offset = CanvasPoint2D(24.0, -18.0)
        session.apply_zone_edit(
            zone_id,
            lambda z: upsert_zone_edge(
                upsert_zone_node(
                    z,
                    ProjectNodeSI(
                        node_id=node0.node_id,
                        role=node0.role,
                        label=node0.label,
                        elevation_m=node0.elevation_m,
                        canvas_pos=node0.canvas_pos,
                        symbol_kind=SchematicSymbolKind.COMPRESSOR.value,
                    ),
                ),
                ProjectEdgeSI(
                    edge_id=cur_edge0.edge_id,
                    source_node_id=cur_edge0.source_node_id,
                    target_node_id=cur_edge0.target_node_id,
                    pipe=cur_edge0.pipe,
                    length_m=cur_edge0.length_m,
                    elevation_change_m=cur_edge0.elevation_change_m,
                    fittings=cur_edge0.fittings,
                    area_changes=cur_edge0.area_changes,
                    zeta_extra=cur_edge0.zeta_extra,
                    ambient_heat_w=cur_edge0.ambient_heat_w,
                    waypoints=cur_edge0.waypoints,
                    label_offset=saved_offset,
                ),
            ),
            "Persist symbol_kind and label_offset",
        )

        out_file = tmp_path / "m5_acceptance.coolnet.json"
        window.save_project_to_path(out_file)
        assert out_file.is_file()

        reloaded = window.open_project_path(out_file)
        reloaded_zone = reloaded.get_zone(zone_id)
        assert (
            reloaded_zone.get_node(node0.node_id).symbol_kind
            == SchematicSymbolKind.COMPRESSOR.value
        )
        assert reloaded_zone.get_edge(edge0.edge_id).label_offset == saved_offset
    finally:
        session.close(discard_unsaved=True)
        window.destroy()