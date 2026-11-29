"""Tests for right-hand SchematicInspectorPanel and bottom SchematicBottomTablesPanel (v2)."""
# Patch 1-2: Selected a moderately undersized catalog pipe (~45-68% of nominal ID) in the PoC
# Quick-Fix test so the suction network converges cleanly with excessive velocity/dTsat,
# and wrapped the list comprehension to satisfy ruff E501 (<= 100 chars).

from __future__ import annotations

import gc
import time
import tkinter as tk
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from coolnet.catalog.repository import CatalogRepository
from coolnet.project.models import (
    DisplayPreferencesSI,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.schematic_panels_v2 import (
    SchematicBottomTablesPanel,
    SchematicInspectorPanel,
    SchematicPanelsV2Error,
)
from coolnet.ui.session_controller import (
    DiagnosticNavigationTarget,
    ProjectSessionController,
    SessionSelectionState,
)
from coolnet.ui.unit_presenter import parse_localized_float


@pytest.fixture
def tk_root() -> Iterator[tk.Tk]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter display unavailable: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        for child in list(root.winfo_children()):
            child.destroy()
        root.update_idletasks()
        root.destroy()
        gc.collect()


def _wait_for_session_calc(session: ProjectSessionController, timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        snap = session.calc_snapshot()
        if snap.report is not None and snap.result_revision_id == snap.latest_revision_id:
            return
        time.sleep(0.01)


def test_source_files_are_pure_ascii() -> None:
    prod_text = Path("src/coolnet/ui/schematic_panels_v2.py").read_text(encoding="utf-8")
    assert all(ord(ch) < 128 for ch in prod_text)
    assert "tk.Canvas" not in prod_text


def test_inspector_no_empty_state_and_zone_max_delta_t_sat_undo_redo(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    panel = SchematicInspectorPanel(tk_root, session, repo)
    try:
        assert session.selection.selected_node_ids == ()
        assert session.selection.selected_edge_ids == ()
        assert panel.inspector_mode == "zone"
        assert "root_pressure_pa" in panel.inspector_buffers
        assert "zone_max_delta_t_sat_k" in panel.inspector_buffers

        zone_id = session.active_zone_id
        assert zone_id is not None
        original_dt = session.project.zones[0].calculation.zone_max_delta_t_sat_k

        panel.set_field_text("zone_max_delta_t_sat_k", "1.85")
        assert panel.apply_changes() is True
        assert session.project.zones[0].calculation.zone_max_delta_t_sat_k == pytest.approx(1.85)

        session.undo()
        panel.refresh()
        assert session.project.zones[0].calculation.zone_max_delta_t_sat_k == original_dt

        session.redo()
        panel.refresh()
        assert session.project.zones[0].calculation.zone_max_delta_t_sat_k == pytest.approx(1.85)
    finally:
        panel.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()


def test_inspector_zero_rounding_drift_on_preferences_changed(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    panel = SchematicInspectorPanel(tk_root, session, repo)
    try:
        zone = session.project.zones[0]
        edge = zone.edges[0]
        node = zone.nodes[0]
        exact_length_m = 7.123456789123
        exact_elev_m = 2.987654321987

        session.apply_zone_edit(
            zone.zone_id,
            lambda z: upsert_zone_node(
                upsert_zone_edge(z, replace(edge, length_m=exact_length_m)),
                replace(node, elevation_m=exact_elev_m),
            ),
            "Set high-precision SI geometry",
            immediate_calc=True,
        )

        old_prefs = DisplayPreferencesSI(length_unit="m", power_unit="kW")
        new_prefs = DisplayPreferencesSI(length_unit="mm", power_unit="W")

        session.set_selection(edge_ids=(edge.edge_id,))
        panel.refresh()
        assert panel.inspector_mode == "edge"
        panel.on_preferences_changed(old_prefs, new_prefs)
        assert panel.inspector_buffers["length_m"].is_edited is False
        assert panel.apply_changes() is True

        updated_edge = session.project.zones[0].get_edge(edge.edge_id)
        assert updated_edge.length_m == exact_length_m

        session.set_selection(node_ids=(node.node_id,))
        panel.refresh()
        assert panel.inspector_mode == "node"
        panel.on_preferences_changed(new_prefs, old_prefs)
        assert panel.inspector_buffers["elevation_m"].is_edited is False
        assert panel.apply_changes() is True

        updated_node = session.project.zones[0].get_node(node.node_id)
        assert updated_node.elevation_m == exact_elev_m

        if len(zone.nodes) >= 2:
            session.set_selection(node_ids=(zone.nodes[0].node_id, zone.nodes[1].node_id))
            panel.refresh()
            assert panel.inspector_mode == "multi"
            assert panel.apply_changes() is False
    finally:
        panel.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()


def test_inspector_poc_quick_fix_single_undo_step(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    panel = SchematicInspectorPanel(tk_root, session, repo)
    try:
        zone = session.project.zones[0]
        target_edge = zone.edges[0]
        candidates = sorted(
            repo.list_pipes(material_id=target_edge.pipe.material_id),
            key=lambda p: p.inner_diameter_m,
        )
        orig_d = target_edge.pipe.inner_diameter_m
        moderately_smaller = [
            p for p in candidates if 0.45 * orig_d <= p.inner_diameter_m <= 0.68 * orig_d
        ]
        chosen_spec = moderately_smaller[-1] if moderately_smaller else candidates[0]
        tiny_pipe = repo.snapshot_pipe(chosen_spec.pipe_id)

        session.apply_zone_edit(
            zone.zone_id,
            lambda z: upsert_zone_edge(
                z, replace(target_edge, pipe=tiny_pipe, length_m=max(target_edge.length_m, 12.0))
            ),
            "Force undersized pipe for Quick-Fix test",
            immediate_calc=True,
        )
        _wait_for_session_calc(session)

        session.set_selection(edge_ids=(target_edge.edge_id,))
        panel.refresh()
        assert panel.inspector_mode == "edge"
        assert panel.focus_field("length_m") is True
        assert panel.focus_field("nonexistent_field") is False

        suggestion = panel.current_quick_fix
        assert suggestion is not None
        assert suggestion.edge_id == target_edge.edge_id
        assert suggestion.step_direction > 0
        assert suggestion.suggested_pipe.inner_diameter_m > tiny_pipe.inner_diameter_m

        applied = panel.apply_quick_fix()
        assert applied == suggestion
        after_fix_pipe = session.project.zones[0].get_edge(target_edge.edge_id).pipe
        assert after_fix_pipe.pipe_id == suggestion.suggested_pipe.pipe_id

        session.undo()
        panel.refresh()
        restored_pipe = session.project.zones[0].get_edge(target_edge.edge_id).pipe
        assert restored_pipe.pipe_id == tiny_pipe.pipe_id
    finally:
        panel.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()


def test_bottom_tables_ascii_pl_sorting_and_diagnostic_navigation(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)

    selections: list[SessionSelectionState] = []
    centered: list[tuple[str, str | None]] = []
    navigated: list[DiagnosticNavigationTarget] = []

    tables = SchematicBottomTablesPanel(
        tk_root,
        session,
        on_selection_changed=selections.append,
        on_center_target=lambda kind, tid: centered.append((kind, tid)),
        on_diagnostic_navigated=navigated.append,
    )
    try:
        zone = session.project.zones[0]
        target_edge = zone.edges[0]
        smallest_spec = min(
            repo.list_pipes(material_id=target_edge.pipe.material_id),
            key=lambda p: p.inner_diameter_m,
        )
        tiny_pipe = repo.snapshot_pipe(smallest_spec.pipe_id)

        distinct_edges = [
            replace(
                e,
                pipe=tiny_pipe if idx == 0 else e.pipe,
                length_m=30.0 if idx == 0 else float(2 + idx * 5),
            )
            for idx, e in enumerate(zone.edges)
        ]
        session.apply_zone_edit(
            zone.zone_id,
            lambda z: replace(z, edges=tuple(distinct_edges)),
            "Prepare undersized edge and distinct lengths",
            immediate_calc=True,
        )
        _wait_for_session_calc(session)
        tables.refresh()

        allowed_statuses = {"SZKIC", "OK", "OK (KRYT)", "OSTRZ", "ALARM"}
        allowed_roles = {"Zrodlo", "Odbiornik", "Trojnik", "Przelot"}
        forbidden_roles = {"source", "sink", "junction", "through"}
        forbidden_codes = {"0", "1", "2", "3", "4"}

        node_iids = tables.nodes_tree.get_children("")
        assert len(node_iids) == len(zone.nodes)
        for iid in node_iids:
            role_val = str(tables.nodes_tree.set(iid, "role"))
            status_val = str(tables.nodes_tree.set(iid, "status"))
            assert role_val in allowed_roles
            assert role_val.lower() not in forbidden_roles
            assert status_val in allowed_statuses
            assert status_val not in forbidden_codes
            assert len(tables.nodes_tree.item(iid, "tags")) == 1

        edge_iids = tables.edges_tree.get_children("")
        assert len(edge_iids) == len(zone.edges)
        for iid in edge_iids:
            status_val = str(tables.edges_tree.set(iid, "status"))
            assert status_val in allowed_statuses
            assert status_val not in forbidden_codes
            assert len(tables.edges_tree.item(iid, "tags")) == 1

        assert tables.sort_tree_by_column(tables.edges_tree, "unknown_col") is False
        assert tables.sort_tree_by_column(tables.edges_tree, "length", descending=False) is True
        asc_vals = [
            parse_localized_float(str(tables.edges_tree.set(i, "length")).split()[0])
            for i in tables.edges_tree.get_children("")
        ]
        assert asc_vals == sorted(asc_vals)

        assert tables.sort_tree_by_column(tables.edges_tree, "length", descending=True) is True
        desc_vals = [
            parse_localized_float(str(tables.edges_tree.set(i, "length")).split()[0])
            for i in tables.edges_tree.get_children("")
        ]
        assert desc_vals == sorted(desc_vals, reverse=True)

        assert len(tables.diagnostic_entries) >= 1
        nav_target = tables.navigate_to_diagnostic_index(0)
        assert centered[-1] == (nav_target.target_kind.value, nav_target.target_id)
        assert navigated[-1] == nav_target
        assert selections[-1] == nav_target.selection

        with pytest.raises(SchematicPanelsV2Error):
            tables.navigate_to_diagnostic_index(9999)
    finally:
        tables.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()