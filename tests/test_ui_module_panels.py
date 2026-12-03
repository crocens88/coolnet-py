"""Integration and invariant tests for the 6 ASCII-PL workbench module panels."""

# Patch 1: Updated _select_edge_on_session to inspect SessionSelectionState
# fields and all selection methods on ProjectSessionController, shared one Tk
# root per test module to avoid Tcl thread GC warnings, and wrapped E501 lines.

from __future__ import annotations

import contextlib
import inspect
import tkinter as tk
from collections.abc import Iterator
from dataclasses import fields, is_dataclass, replace
from enum import Enum
from pathlib import Path
from tkinter import ttk

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.repository import CatalogRepository
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.module_panels import (
    WORKBENCH_MODULE_KEYS,
    FluidModulePanel,
    QuickPipeModulePanel,
    to_ascii_pl,
)
from coolnet.ui.session_controller import ProjectSessionController


@pytest.fixture
def catalog_repo() -> CatalogRepository:
    """Provide the default CoolNet factory catalog repository."""
    return CatalogRepository()


@pytest.fixture
def dx_session() -> Iterator[ProjectSessionController]:
    """Create a ProjectSessionController on DX_SUCTION_BRANCHED and wait for solver."""
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(project)
    session.wait_for_calculations()
    try:
        yield session
    finally:
        for cleanup_name in ("shutdown", "close", "dispose"):
            cleanup_fn = getattr(session, cleanup_name, None)
            if callable(cleanup_fn):
                cleanup_fn()
                break


def _build_edge_selection(sel: object, zone_id: str | None, edge_id: str) -> object:
    """Construct a modified SessionSelectionState dataclass targeting edge_id."""
    if not is_dataclass(sel):
        return sel
    updates: dict[str, object] = {}
    for fld in fields(sel):
        name = fld.name
        cur = getattr(sel, name)
        if name in ("edge_id", "selected_edge_id", "primary_edge_id", "active_edge_id"):
            updates[name] = edge_id
        elif "edge" in name.lower() and isinstance(cur, (tuple, list, set, frozenset)):
            updates[name] = type(cur)([edge_id])
        elif name in ("zone_id", "active_zone_id") and zone_id is not None:
            updates[name] = zone_id
        elif name in ("kind", "item_kind", "element_kind", "selection_kind"):
            if isinstance(cur, Enum):
                for member in type(cur):
                    if member.value == "edge" or member.name.lower() == "edge":
                        updates[name] = member
                        break
            else:
                updates[name] = "edge"
        elif name in ("item_id", "element_id", "target_id", "selected_id"):
            updates[name] = edge_id
    return replace(sel, **updates) if updates else sel


def _select_edge_on_session(session: ProjectSessionController, edge_id: str) -> None:
    """Select an edge on ProjectSessionController using its public selection API."""
    zone_id = session.active_zone_id
    for name in ("select_edge", "set_selected_edge", "select_only_edge", "set_active_edge"):
        fn = getattr(session, name, None)
        if callable(fn):
            params = list(inspect.signature(fn).parameters.values())
            needs_zone = any(
                p.name == "zone_id" and p.default is inspect.Parameter.empty
                for p in params
            )
            if needs_zone:
                try:
                    fn(edge_id, zone_id=zone_id)
                except TypeError:
                    fn(zone_id, edge_id)
            else:
                fn(edge_id)
            return

    for name in ("select_edges", "set_selected_edges"):
        fn = getattr(session, name, None)
        if callable(fn):
            fn((edge_id,))
            return

    prefixes = ("select", "set_select", "update_select", "change_select", "focus_edge")
    candidates = [
        m for m in dir(session) if not m.startswith("_") and m.lower().startswith(prefixes)
    ]
    for name in candidates:
        if name == "selection":
            continue
        fn = getattr(session, name, None)
        if not callable(fn):
            continue
        p_map = inspect.signature(fn).parameters
        req_kw: dict[str, object] = {}
        if "zone_id" in p_map and p_map["zone_id"].default is inspect.Parameter.empty:
            req_kw["zone_id"] = zone_id
        if "edge_id" in p_map:
            fn(edge_id=edge_id, **req_kw)
            return
        if "edge_ids" in p_map:
            fn(edge_ids=(edge_id,), **req_kw)
            return
        if "edges" in p_map:
            fn(edges=(edge_id,), **req_kw)
            return
        pos_params = [
            p
            for p in p_map.values()
            if p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(pos_params) == 1:
            new_sel = _build_edge_selection(session.selection, zone_id, edge_id)
            if new_sel != session.selection:
                with contextlib.suppress(TypeError, ValueError):
                    fn(new_sel)
                    return
        if len(pos_params) == 2:
            p0, p1 = pos_params[0].name.lower(), pos_params[1].name.lower()
            if ("kind" in p0 or "type" in p0) and "id" in p1:
                with contextlib.suppress(TypeError, ValueError):
                    fn("edge", edge_id)
                    return

    sel_prop = getattr(type(session), "selection", None)
    if isinstance(sel_prop, property) and sel_prop.fset is not None:
        session.selection = _build_edge_selection(  # type: ignore[misc]
            session.selection, zone_id, edge_id
        )
        return

    pub = [m for m in dir(session) if not m.startswith("_")]
    raise AssertionError(
        f"No edge selection API matched on ProjectSessionController: {pub}; "
        f"selection={session.selection!r}"
    )


def _active_zone(session: ProjectSessionController):
    zone_id = session.active_zone_id
    assert zone_id is not None
    for zone in session.project.zones:
        if zone.zone_id == zone_id:
            return zone
    raise AssertionError("Active zone not found in session.project.")


def _assert_widget_tree_ascii(widget: tk.Misc) -> None:
    """Recursively verify that every widget label/heading/row in the tree is pure ASCII."""
    for child in widget.winfo_children():
        with contextlib.suppress(tk.TclError):
            txt = str(child.cget("text"))
            assert all(ord(ch) < 128 for ch in txt), f"Non-ASCII widget text: {txt!r}"
        if isinstance(child, ttk.Treeview):
            cols = child["columns"]
            if cols:
                for col in cols:
                    heading_txt = str(child.heading(col, "text"))
                    assert all(ord(ch) < 128 for ch in heading_txt)
            for iid in child.get_children():
                vals = child.item(iid, "values")
                for val in vals:
                    s_val = str(val)
                    assert all(ord(ch) < 128 for ch in s_val), f"Non-ASCII cell: {s_val!r}"
        _assert_widget_tree_ascii(child)


def test_source_files_are_pure_ascii() -> None:
    """Both production and test files must contain strictly 7-bit ASCII characters."""
    for rel_path in ("src/coolnet/ui/module_panels.py", "tests/test_ui_module_panels.py"):
        text = Path(rel_path).read_text(encoding="utf-8")
        assert all(ord(ch) < 128 for ch in text), f"Non-ASCII char found in {rel_path}"


def test_workbench_module_keys_contract() -> None:
    assert WORKBENCH_MODULE_KEYS == ("network", "quick_pipe", "fluid")


def test_quick_pipe_panel_roundtrip_and_undo(
    tk_root: tk.Tk,
    dx_session: ProjectSessionController,
    catalog_repo: CatalogRepository,
) -> None:
    """QuickPipeModulePanel loads edge, calculates ok=True, and applies pipe with 1 Undo step."""
    mutated_calls: list[int] = []
    panel = QuickPipeModulePanel(
        tk_root,
        dx_session,
        catalog_repo,
        on_project_mutated=lambda: mutated_calls.append(1),
    )

    zone_before = _active_zone(dx_session)
    first_edge = zone_before.edges[0]
    original_pipe_id = first_edge.pipe.pipe_id
    _select_edge_on_session(dx_session, first_edge.edge_id)

    assert panel.load_from_selected_edge() is True
    calc_out = panel.run_calculation()
    assert calc_out.ok is True
    assert calc_out.result is not None

    same_mat_pipes = catalog_repo.list_pipes(material_id=first_edge.pipe.material_id)
    alt_pipe = next(p for p in same_mat_pipes if p.pipe_id != original_pipe_id)
    panel.select_pipe(alt_pipe.pipe_id)

    assert panel.apply_to_selected_edge() is True
    assert len(mutated_calls) == 1
    assert _active_zone(dx_session).get_edge(first_edge.edge_id).pipe.pipe_id == alt_pipe.pipe_id

    dx_session.undo()
    assert _active_zone(dx_session).get_edge(first_edge.edge_id).pipe.pipe_id == original_pipe_id

    dx_session.redo()
    assert _active_zone(dx_session).get_edge(first_edge.edge_id).pipe.pipe_id == alt_pipe.pipe_id

    _assert_widget_tree_ascii(panel)


def test_fluid_module_panel_saturation_state_and_zone_apply(
    tk_root: tk.Tk,
    dx_session: ProjectSessionController,
) -> None:
    """FluidModulePanel builds saturation table, state point, and updates zone with Undo."""
    mutated_calls: list[int] = []
    panel = FluidModulePanel(
        tk_root,
        dx_session,
        on_project_mutated=lambda: mutated_calls.append(1),
    )

    orig_zone = _active_zone(dx_session)
    orig_fluid = orig_zone.fluid_name
    orig_p = orig_zone.calculation.root_pressure_pa

    panel.fluid_var.set("R134a")
    rows = panel.refresh_saturation_table()
    assert len(rows) > 0
    assert len(panel.sat_tree.get_children()) == len(rows)
    for col_id in panel.sat_tree["columns"]:
        assert str(panel.sat_tree.column(col_id, "anchor")) == "e"

    panel.p_bar_var.set("4.20")
    panel.point_mode_var.set("superheat")
    panel.point_value_var.set("9.5")
    state = panel.calculate_state_point()
    assert state is not None
    assert state.fluid == "R134a"
    assert state.p_abs_pa == pytest.approx(420_000.0)

    assert panel.apply_to_active_zone() is True
    assert len(mutated_calls) == 1

    updated_zone = _active_zone(dx_session)
    assert updated_zone.fluid_name == "R134a"
    assert updated_zone.calculation.root_pressure_pa == pytest.approx(420_000.0)
    assert updated_zone.calculation.root_thermal is not None
    assert updated_zone.calculation.root_thermal.superheat_k == pytest.approx(9.5)

    dx_session.undo()
    restored_zone = _active_zone(dx_session)
    assert restored_zone.fluid_name == orig_fluid
    assert restored_zone.calculation.root_pressure_pa == orig_p

    _assert_widget_tree_ascii(panel)


@settings(max_examples=30, deadline=None)
@given(
    raw_text=st.text(min_size=0, max_size=80),
    polish_sample=st.sampled_from(
        [
            "Rura miedziana chlodnicza",
            "Zazolc gesla jazn",
            "\u017b\u00f3\u0142\u0107 \u0142\u0105\u0107 "
            "\u015b\u0107 \u017a\u0144 \u0119\u00b0\u00b2\u00b3",
        ]
    ),
)
def test_to_ascii_pl_property_always_7bit_ascii(raw_text: str, polish_sample: str) -> None:
    """Property: to_ascii_pl always produces pure 7-bit ASCII strings."""
    converted = to_ascii_pl(raw_text + polish_sample)
    assert all(ord(ch) < 128 for ch in converted)
    assert "Zolc" in to_ascii_pl("\u017b\u00f3\u0142\u0107")