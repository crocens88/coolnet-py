from __future__ import annotations

import gc
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

from coolnet.catalog.repository import CatalogRepository
from coolnet.project.element_params import ZoneEngineeringParamsSI
from coolnet.project.models import DisplayPreferencesSI
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.engineering_cards import EngineeringCardsSection
from coolnet.ui.schematic_panels_v2 import SchematicInspectorPanel
from coolnet.ui.session_controller import ProjectSessionController


def test_inspector_engineering_ascii_only() -> None:
    for rel in (
        "src/coolnet/ui/schematic_panels_v2.py",
        "tests/test_inspector_engineering_v2.py",
    ):
        text = Path(rel).read_text(encoding="utf-8")
        assert all(ord(ch) < 128 for ch in text)


def test_inspector_engineering_cards_in_place_and_modes(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    panel = SchematicInspectorPanel(tk_root, session, repo)
    try:
        assert isinstance(panel.engineering_cards, EngineeringCardsSection)
        assert panel.inspector_mode == "zone"
        assert panel.engineering_cards.layout_key == ("zone", "")

        zone_widget_ids = {k: id(w) for k, w in panel.engineering_cards.field_widgets.items()}
        assert len(zone_widget_ids) > 0
        panel.refresh()
        after_zone_ids = {
            k: id(w) for k, w in panel.engineering_cards.field_widgets.items()
        }
        assert after_zone_ids == zone_widget_ids

        zone = session.project.zones[0]
        node = zone.nodes[0]
        session.set_selection(node_ids=(node.node_id,))
        panel.refresh()
        assert panel.inspector_mode == "node"
        assert panel.engineering_cards.layout_key[0] == "node"

        edge = zone.edges[0]
        session.set_selection(edge_ids=(edge.edge_id,))
        panel.refresh()
        assert panel.inspector_mode == "edge"
        assert panel.engineering_cards.layout_key == ("edge", "")
        edge_widget_ids = {k: id(w) for k, w in panel.engineering_cards.field_widgets.items()}
        panel.refresh()
        after_edge_ids = {
            k: id(w) for k, w in panel.engineering_cards.field_widgets.items()
        }
        assert after_edge_ids == edge_widget_ids
    finally:
        panel.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()


def test_inspector_engineering_prefs_focus_and_set_field_text(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    panel = SchematicInspectorPanel(tk_root, session, repo)
    try:
        old_prefs = DisplayPreferencesSI(temperature_unit="\u00b0C")
        new_prefs = DisplayPreferencesSI(temperature_unit="K")
        panel.on_preferences_changed(old_prefs, new_prefs)
        temp_buf = panel.engineering_cards.quantity_buffers["liquid_supply_t_cond_sat_k"]
        assert temp_buf.unit_symbol == "K"

        assert panel.focus_field("simultaneity_factor") is True
        assert panel.focus_field("definitely_missing_field") is False

        entry_field = next(
            (
                name
                for name, w in panel.engineering_cards.field_widgets.items()
                if isinstance(w, ttk.Entry) and name == "simultaneity_factor"
            ),
            None,
        )
        assert entry_field is not None
        panel.set_field_text(entry_field, "0.85")
        assert panel.engineering_cards.field_widgets[entry_field].winfo_exists()
    finally:
        panel.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()


def test_inspector_engineering_apply_undo_redo_and_validation_error(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    session = ProjectSessionController(project)
    statuses: list[str] = []
    panel = SchematicInspectorPanel(
        tk_root,
        session,
        repo,
        on_status_message=statuses.append,
    )
    try:
        initial_eng = session.project.zones[0].engineering
        orig_sf = (
            initial_eng.simultaneity_factor
            if initial_eng is not None
            else ZoneEngineeringParamsSI().simultaneity_factor
        )
        panel.set_field_text("simultaneity_factor", "0.62")
        assert panel.apply_changes() is True
        after_apply = session.project.zones[0].engineering
        assert after_apply is not None
        assert after_apply.simultaneity_factor == pytest.approx(0.62)

        session.undo()
        panel.refresh()
        after_undo = session.project.zones[0].engineering
        if after_undo is None:
            assert ZoneEngineeringParamsSI().simultaneity_factor == pytest.approx(orig_sf)
        else:
            assert after_undo.simultaneity_factor == pytest.approx(orig_sf)

        session.redo()
        panel.refresh()
        after_redo = session.project.zones[0].engineering
        assert after_redo is not None
        assert after_redo.simultaneity_factor == pytest.approx(0.62)

        panel.set_field_text("simultaneity_factor", "1.50")
        assert panel.apply_changes() is False
        assert len(statuses) > 0
        assert all(ord(ch) < 128 for ch in statuses[-1])
    finally:
        panel.destroy()
        tk_root.update_idletasks()
        session.close()
        gc.collect()