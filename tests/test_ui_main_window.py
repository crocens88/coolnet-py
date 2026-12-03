from __future__ import annotations

import inspect
import os
import struct
import time
import tkinter as tk
from pathlib import Path

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.core.network_topology import NodeRole
from coolnet.project.models import (
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.calc_coordinator import DiagnosticTargetKind
from coolnet.ui.graph_editing import compare_edge_bends_to_elbows
from coolnet.ui.main_window import CoolNetMainWindow, MainWindowError
from coolnet.ui.module_panels import WORKBENCH_MODULE_KEYS
from coolnet.ui.schematic_canvas_v2 import SchematicCanvasV2
from coolnet.ui.session_controller import ProjectSessionController, RecoveryChoice


def _default_zone_evaluator():
    return inspect.signature(ProjectSessionController.__init__).parameters[
        "zone_evaluator"
    ].default


def test_workbench_switcher_and_v2_properties(tk_root: tk.Tk) -> None:
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        assert isinstance(window.canvas_widget, SchematicCanvasV2)
        assert window.active_module_key == "network"
        assert "p_atm=" in window.units_summary_text

        for key in WORKBENCH_MODULE_KEYS:
            window.switch_module(key)
            assert window.active_module_key == key

        with pytest.raises(MainWindowError):
            window.switch_module("nonexistent_module")

        dlg = window.open_units_preferences_dialog()
        assert dlg.winfo_exists()
        dlg.destroy()
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_inspector_no_rounding_drift_and_no_recalc_on_unit_switches(
    tk_root: tk.Tk,
) -> None:
    base_eval = _default_zone_evaluator()
    base_project = create_project_from_template_si(
        ProjectTemplateId.DX_SUCTION_BRANCHED
    )
    # FIX: Reuse one real solver report to avoid 40x CoolProp runs in unit-switch UI test.
    cached_report = base_eval(base_project.zones[0])
    eval_counter = {"calls": 0}

    def counting_evaluator(_zone: ProjectZoneSI):
        eval_counter["calls"] += 1
        return cached_report

    session = ProjectSessionController(
        base_project,
        debounce_s=0.005,
        zone_evaluator=counting_evaluator,
        auto_calculate_on_init=False,
    )
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )

    zone_id = session.active_zone_id
    assert zone_id is not None
    edge_id = session.project.get_zone(zone_id).edges[0].edge_id

    @settings(max_examples=40, deadline=None)
    @given(
        initial_length_m=st.floats(
            min_value=0.5,
            max_value=250.0,
            allow_nan=False,
            allow_infinity=False,
        ),
        unit_switches=st.lists(
            st.tuples(
                st.sampled_from(["m", "mm"]),
                st.sampled_from(["bar(a)", "bar(g)", "kPa(a)"]),
            ),
            min_size=1,
            max_size=8,
        ),
    )
    def run_property(
        initial_length_m: float,
        unit_switches: list[tuple[str, str]],
    ) -> None:
        def _set_len(z: ProjectZoneSI) -> ProjectZoneSI:
            cur = z.get_edge(edge_id)
            updated = ProjectEdgeSI(
                edge_id=cur.edge_id,
                source_node_id=cur.source_node_id,
                target_node_id=cur.target_node_id,
                pipe=cur.pipe,
                length_m=initial_length_m,
                elevation_change_m=cur.elevation_change_m,
                fittings=cur.fittings,
                area_changes=cur.area_changes,
                zeta_extra=cur.zeta_extra,
                ambient_heat_w=cur.ambient_heat_w,
                waypoints=cur.waypoints,
            )
            return upsert_zone_edge(z, updated)

        session.apply_zone_edit(
            zone_id,
            _set_len,
            "Seed edge length",
            immediate_calc=True,
        )
        session.wait_for_calculations(timeout=5.0)
        session.set_selection(edge_ids=(edge_id,))
        window.refresh_all_views()

        calls_before = eval_counter["calls"]
        for len_unit, p_unit in unit_switches:
            cur_prefs = session.project.preferences
            new_prefs = DisplayPreferencesSI(
                p_atm_pa=cur_prefs.p_atm_pa,
                pressure_unit=p_unit,
                pressure_drop_unit=cur_prefs.pressure_drop_unit,
                temperature_unit=cur_prefs.temperature_unit,
                temp_delta_unit=cur_prefs.temp_delta_unit,
                length_unit=len_unit,
                diameter_unit=cur_prefs.diameter_unit,
                mass_flow_unit=cur_prefs.mass_flow_unit,
                power_unit=cur_prefs.power_unit,
            )
            window.set_display_preferences(new_prefs)
            buf = window.inspector_buffers["length_m"]
            assert buf.is_edited is False
            assert p_unit in window.units_summary_text

        session.wait_for_calculations(timeout=2.0)
        assert eval_counter["calls"] == calls_before

        assert window.apply_inspector_changes() is True
        session.wait_for_calculations(timeout=5.0)

        after_edge = session.project.get_zone(zone_id).get_edge(edge_id)
        assert struct.pack("=d", after_edge.length_m) == struct.pack(
            "=d", initial_length_m
        )

    try:
        run_property()
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_templates_and_zone_switching_populate_tables(tk_root: tk.Tk) -> None:
    window = CoolNetMainWindow(tk_root, enable_background_timers=False)
    try:
        window.session.wait_for_calculations(timeout=5.0)
        assert window.process_pending_snapshots() in (True, False)
        window.refresh_all_views()

        first_zone = window.session.project.zones[0]
        assert len(window.nodes_tree.get_children()) == len(first_zone.nodes)
        assert len(window.edges_tree.get_children()) == len(first_zone.edges)

        proj_3z = window.load_template(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
        assert len(proj_3z.zones) == 3
        window.session.wait_for_calculations(timeout=5.0)
        window.refresh_all_views()

        for zone in proj_3z.zones:
            window.select_zone(zone.zone_id)
            assert window.session.active_zone_id == zone.zone_id
            assert len(window.nodes_tree.get_children()) == len(zone.nodes)
            assert len(window.edges_tree.get_children()) == len(zone.edges)
    finally:
        window.destroy()


def test_inspector_localized_edit_undo_and_invalid_text(tk_root: tk.Tk) -> None:
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        window.session.wait_for_calculations(timeout=5.0)
        zone_id = window.session.active_zone_id
        assert zone_id is not None
        zone = window.session.project.get_zone(zone_id)
        edge = zone.edges[0]
        orig_len = edge.length_m

        window.set_display_preferences(DisplayPreferencesSI(length_unit="m"))
        window.session.set_selection(edge_ids=(edge.edge_id,))
        window.refresh_all_views()

        window.set_inspector_field_text("length_m", "42,5")
        assert window.inspector_buffers["length_m"].is_edited is True
        assert window.apply_inspector_changes() is True

        updated = window.session.project.get_zone(zone_id).get_edge(edge.edge_id)
        assert updated.length_m == 42.5

        window.session.undo()
        window.refresh_all_views()
        restored = window.session.project.get_zone(zone_id).get_edge(edge.edge_id)
        assert restored.length_m == orig_len

        window.set_inspector_field_text("length_m", "abc")
        assert window.apply_inspector_changes() is False
        unchanged = window.session.project.get_zone(zone_id).get_edge(edge.edge_id)
        assert unchanged.length_m == orig_len
        assert "Blad" in window.status_text
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_sync_selected_edge_elbows_to_bends_single_undo(tk_root: tk.Tk) -> None:
    seed_proj = create_project_from_template_si(
        ProjectTemplateId.DX_SUCTION_BRANCHED
    )
    zone0 = seed_proj.zones[0]
    zone_id = zone0.zone_id
    edge0 = zone0.edges[0]
    src0 = zone0.get_node(edge0.source_node_id)
    tgt0 = zone0.get_node(edge0.target_node_id)
    assert src0.canvas_pos is not None
    point_cls = type(src0.canvas_pos)

    src_placed = ProjectNodeSI(
        node_id=src0.node_id,
        role=src0.role,
        label=src0.label,
        elevation_m=src0.elevation_m,
        canvas_pos=point_cls(0.0, 0.0),
    )
    tgt_placed = ProjectNodeSI(
        node_id=tgt0.node_id,
        role=tgt0.role,
        label=tgt0.label,
        elevation_m=tgt0.elevation_m,
        canvas_pos=point_cls(200.0, 200.0),
    )
    bent_edge = ProjectEdgeSI(
        edge_id=edge0.edge_id,
        source_node_id=edge0.source_node_id,
        target_node_id=edge0.target_node_id,
        pipe=edge0.pipe,
        length_m=edge0.length_m,
        elevation_change_m=edge0.elevation_change_m,
        fittings=(),
        area_changes=edge0.area_changes,
        zeta_extra=edge0.zeta_extra,
        ambient_heat_w=edge0.ambient_heat_w,
        waypoints=(point_cls(200.0, 0.0),),
    )
    mod_zone = upsert_zone_node(zone0, src_placed)
    mod_zone = upsert_zone_node(mod_zone, tgt_placed)
    mod_zone = upsert_zone_edge(mod_zone, bent_edge)

    clean_proj = create_project_from_template_si(
        ProjectTemplateId.DX_SUCTION_BRANCHED
    )
    clean_proj = type(clean_proj)(
        metadata=clean_proj.metadata,
        preferences=clean_proj.preferences,
        zones=(mod_zone, *clean_proj.zones[1:]),
    )

    session = ProjectSessionController(clean_proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        before_cmp = compare_edge_bends_to_elbows(
            session.project.get_zone(zone_id),
            bent_edge.edge_id,
        )
        assert before_cmp.bends_2d == 1
        assert before_cmp.installed_elbows_90 == 0
        assert session.can_undo is False

        session.set_selection(edge_ids=(bent_edge.edge_id,))
        window.refresh_all_views()

        assert window.sync_selected_edge_elbows_to_bends() is True
        assert session.can_undo is True

        after_cmp = compare_edge_bends_to_elbows(
            session.project.get_zone(zone_id),
            bent_edge.edge_id,
        )
        assert after_cmp.installed_elbows_90 == 1
        assert after_cmp.discrepancy == 0

        session.undo()
        assert session.can_undo is False
        reverted_cmp = compare_edge_bends_to_elbows(
            session.project.get_zone(zone_id),
            bent_edge.edge_id,
        )
        assert reverted_cmp.installed_elbows_90 == 0
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_diagnostic_center_navigation_switches_zone_and_centers(
    tk_root: tk.Tk,
) -> None:
    init_proj = create_project_from_template_si(ProjectTemplateId.EMPTY)
    session = ProjectSessionController(init_proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        proj = window.load_template(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
        first_zone = proj.zones[0]
        second_zone = proj.zones[1]

        sink_node = next(n for n in first_zone.nodes if n.role == NodeRole.SINK)
        broken_node = ProjectNodeSI(
            node_id=sink_node.node_id,
            role=NodeRole.THROUGH,
            label=sink_node.label,
            elevation_m=sink_node.elevation_m,
            canvas_pos=sink_node.canvas_pos,
        )
        window.session.apply_zone_edit(
            first_zone.zone_id,
            lambda z: upsert_zone_node(z, broken_node),
            "Force topology error in zone 0",
            immediate_calc=True,
        )
        window.session.wait_for_calculations(timeout=5.0)
        window.refresh_all_views()

        assert len(window.diagnostic_entries) >= 1
        assert len(window.diagnostics_tree.get_children()) == len(
            window.diagnostic_entries
        )
        assert window.diagnostic_entries[0].zone_id == first_zone.zone_id

        window.select_zone(second_zone.zone_id)
        window.switch_module("fluid")
        assert window.active_module_key == "fluid"
        assert window.session.active_zone_id == second_zone.zone_id

        target = window.navigate_to_diagnostic_index(0)
        assert window.active_module_key == "network"
        assert window.session.active_zone_id == target.zone_id == first_zone.zone_id
        assert window.session.selection == target.selection
        if target.target_kind == DiagnosticTargetKind.NODE and target.target_id:
            assert target.target_id in window.session.selection.selected_node_ids
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_autosave_recovery_and_unsaved_close_guards(
    tk_root: tk.Tk,
    tmp_path: Path,
) -> None:
    proj_file = tmp_path / "network.coolnet.json"

    def _prepare_saved_and_newer_autosave() -> Path:
        base = create_project_from_template_si(
            ProjectTemplateId.DX_SUCTION_BRANCHED
        )
        setup_sess = ProjectSessionController(base, auto_calculate_on_init=False)
        zid = setup_sess.active_zone_id
        assert zid is not None
        node0 = setup_sess.project.get_zone(zid).nodes[0]

        main_node = ProjectNodeSI(
            node_id=node0.node_id,
            role=node0.role,
            label="MainSavedLabel",
            elevation_m=node0.elevation_m,
            canvas_pos=node0.canvas_pos,
        )
        setup_sess.apply_zone_edit(
            zid,
            lambda z: upsert_zone_node(z, main_node),
            "Set main label",
        )
        setup_sess.save_as(proj_file)

        auto_node = ProjectNodeSI(
            node_id=node0.node_id,
            role=node0.role,
            label="RecoveredAutosaveLabel",
            elevation_m=node0.elevation_m,
            canvas_pos=node0.canvas_pos,
        )
        setup_sess.apply_zone_edit(
            zid,
            lambda z: upsert_zone_node(z, auto_node),
            "Set autosave label",
        )
        autosave_file = setup_sess.run_autosave_if_needed()
        assert autosave_file is not None and autosave_file.exists()
        future_ts = proj_file.stat().st_mtime + 10.0
        os.utime(autosave_file, (future_ts, future_ts))
        setup_sess.close(discard_unsaved=False)
        return autosave_file

    init_proj = create_project_from_template_si(ProjectTemplateId.EMPTY)
    session = ProjectSessionController(init_proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        _prepare_saved_and_newer_autosave()
        restored = window.open_project_path(
            proj_file,
            recovery_resolver=lambda _info: RecoveryChoice.RESTORE_AUTOSAVE,
        )
        assert restored.zones[0].nodes[0].label == "RecoveredAutosaveLabel"

        autosave_file = _prepare_saved_and_newer_autosave()
        opened_main = window.open_project_path(
            proj_file,
            recovery_resolver=(
                lambda _info: RecoveryChoice.DISCARD_AUTOSAVE_AND_OPEN_MAIN
            ),
        )
        assert opened_main.zones[0].nodes[0].label == "MainSavedLabel"
        assert not autosave_file.exists()

        zid = window.session.active_zone_id
        assert zid is not None
        n0 = window.session.project.get_zone(zid).nodes[0]
        dirty_node = ProjectNodeSI(
            node_id=n0.node_id,
            role=n0.role,
            label="UnsavedEdit",
            elevation_m=n0.elevation_m,
            canvas_pos=n0.canvas_pos,
        )
        window.session.apply_zone_edit(
            zid,
            lambda z: upsert_zone_node(z, dirty_node),
            "Make dirty",
        )
        dirty_autosave = window.session.run_autosave_if_needed()
        assert dirty_autosave is not None and dirty_autosave.exists()
        time.sleep(0.01)

        assert window.request_close(unsaved_resolver=lambda: "cancel") is False
        assert window.session.is_dirty is True
        assert dirty_autosave.exists()

        assert window.request_close(unsaved_resolver=lambda: "discard") is True
        assert not dirty_autosave.exists()
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_quick_calculator_tab_delegates_to_sandbox(tk_root: tk.Tk) -> None:
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        enable_background_timers=False,
    )
    try:
        output = window.run_quick_calculator()
        assert output.ok is True
        assert len(output.report_text.strip()) > 0
    finally:
        session.close(discard_unsaved=True)
        window.destroy()