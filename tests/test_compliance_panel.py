from __future__ import annotations

import gc
import tkinter as tk
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from coolnet.core.compliance import (
    AccessCategory,
    FGasRegulationGroup,
    LocationClass,
    PedCategory,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.compliance_panel import ComplianceModulePanel, CompliancePanelError
from coolnet.ui.session_controller import ProjectSessionController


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
        gc.collect()
        root.destroy()


def _open_session(
    template_id: ProjectTemplateId,
    *,
    auto_calculate_on_init: bool = True,
) -> ProjectSessionController:
    project = create_project_from_template_si(template_id)
    return ProjectSessionController(
        project,
        auto_calculate_on_init=auto_calculate_on_init,
    )


def _get_zone(session: ProjectSessionController, zone_id: str | None) -> Any:
    if not zone_id:
        return None
    zones = getattr(session.project, "zones", None)
    if isinstance(zones, dict):
        return zones.get(zone_id)
    if isinstance(zones, list | tuple):
        for item in zones:
            if getattr(item, "zone_id", None) == zone_id:
                return item
    return None


def test_dx_suction_branched_compliance_and_ped_table(tk_root: tk.Tk) -> None:
    session = _open_session(ProjectTemplateId.DX_SUCTION_BRANCHED, auto_calculate_on_init=True)
    try:
        session.wait_for_calculations()
        panel = ComplianceModulePanel(tk_root, session)
        report = panel.refresh_compliance()

        assert report is not None
        assert panel.last_report is report
        assert report.en378 is not None
        assert report.fgas is not None
        assert isinstance(report.highest_ped_category, PedCategory)

        zone = _get_zone(session, session.active_zone_id)
        assert zone is not None
        edges = getattr(zone, "edges", {}) or {}
        expected_edges = len(edges) if isinstance(edges, dict | list | tuple) else 0
        assert len(report.ped_items) == expected_edges
        assert len(panel._ped_tree.get_children()) == len(report.ped_items)
    finally:
        session.close()


def test_edit_room_params_and_undo_redo(tk_root: tk.Tk) -> None:
    session = _open_session(ProjectTemplateId.DX_SUCTION_BRANCHED, auto_calculate_on_init=True)
    mutated_calls = 0

    def _on_mutated() -> None:
        nonlocal mutated_calls
        mutated_calls += 1

    try:
        session.wait_for_calculations()
        panel = ComplianceModulePanel(tk_root, session, on_project_mutated=_on_mutated)
        panel.refresh_compliance()

        zone_before = _get_zone(session, session.active_zone_id)
        eng_before = zone_before.engineering
        rev_before = session.revision_id

        panel._room_volume_var.set("250.0")
        panel._access_var.set("c - Autoryzowany (maszynownia)")
        panel._location_var.set("III - Caly uklad w maszynowni lub na zewnatrz")
        panel._extra_charge_var.set("4.5")
        panel._leak_det_var.set(True)

        applied = panel.apply_room_params_to_active_zone()
        assert applied is True
        assert mutated_calls == 1
        assert session.revision_id != rev_before
        assert panel.last_report is not None

        zone_after = _get_zone(session, session.active_zone_id)
        eng_after = zone_after.engineering
        assert pytest.approx(eng_after.room_volume_m3) == 250.0
        assert str(getattr(eng_after.access_category, "value", eng_after.access_category)) == (
            AccessCategory.AUTHORIZED_C.value
        )
        assert str(getattr(eng_after.location_class, "value", eng_after.location_class)) == (
            LocationClass.CLASS_III.value
        )
        assert pytest.approx(eng_after.equipment_extra_charge_kg) == 4.5
        assert eng_after.has_leak_detection is True

        session.undo()
        panel.on_session_updated()
        zone_undone = _get_zone(session, session.active_zone_id)
        assert pytest.approx(zone_undone.engineering.room_volume_m3) == eng_before.room_volume_m3
        assert pytest.approx(
            zone_undone.engineering.equipment_extra_charge_kg
        ) == eng_before.equipment_extra_charge_kg
        assert bool(zone_undone.engineering.has_leak_detection) is bool(
            eng_before.has_leak_detection
        )
    finally:
        session.close()


@pytest.mark.parametrize(
    ("bad_volume", "bad_extra"),
    [
        ("0.0", "1.0"),
        ("-10.0", "1.0"),
        ("120.0", "-2.5"),
    ],
)
def test_invalid_form_params_rejected_without_mutation(
    tk_root: tk.Tk,
    bad_volume: str,
    bad_extra: str,
) -> None:
    session = _open_session(ProjectTemplateId.DX_SUCTION_BRANCHED, auto_calculate_on_init=True)
    mutated_calls = 0

    def _on_mutated() -> None:
        nonlocal mutated_calls
        mutated_calls += 1

    try:
        session.wait_for_calculations()
        panel = ComplianceModulePanel(tk_root, session, on_project_mutated=_on_mutated)
        panel.refresh_compliance()

        rev_before = session.revision_id
        vol_before = _get_zone(session, session.active_zone_id).engineering.room_volume_m3
        chg_before = _get_zone(
            session, session.active_zone_id
        ).engineering.equipment_extra_charge_kg

        panel._room_volume_var.set(bad_volume)
        panel._extra_charge_var.set(bad_extra)

        with pytest.raises(CompliancePanelError):
            panel._parse_form_params_si()

        ok = panel.apply_room_params_to_active_zone()
        assert ok is False
        assert mutated_calls == 0
        assert session.revision_id == rev_before
        eng_now = _get_zone(session, session.active_zone_id).engineering
        assert pytest.approx(eng_now.room_volume_m3) == vol_before
        assert pytest.approx(eng_now.equipment_extra_charge_kg) == chg_before
    finally:
        session.close()


def test_glycol_secondary_branched_compliance(tk_root: tk.Tk) -> None:
    session = _open_session(
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED,
        auto_calculate_on_init=True,
    )
    try:
        session.wait_for_calculations()
        panel = ComplianceModulePanel(tk_root, session)
        report = panel.refresh_compliance()

        assert report is not None
        assert panel.last_report is report
        assert report.fgas.fgas_group == FGasRegulationGroup.NATURAL_OR_EXEMPT
        assert str(report.fluid_spec.ped_fluid_group.value) == "group_2"
        ped_cats = {item.category for item in report.ped_items}
        assert ped_cats
        assert len(panel._ped_tree.get_children()) == len(report.ped_items)
    finally:
        session.close()


def test_edge_states_empty_unsolved_and_unknown_fluid(tk_root: tk.Tk) -> None:
    empty_session = _open_session(ProjectTemplateId.EMPTY, auto_calculate_on_init=False)
    unsolved_session = _open_session(
        ProjectTemplateId.DX_SUCTION_BRANCHED, auto_calculate_on_init=False
    )
    unknown_session = _open_session(
        ProjectTemplateId.DX_SUCTION_BRANCHED, auto_calculate_on_init=False
    )
    try:
        empty_panel = ComplianceModulePanel(tk_root, empty_session)
        assert empty_panel.refresh_compliance() is None
        assert empty_panel.last_report is None

        unsolved_panel = ComplianceModulePanel(tk_root, unsolved_session)
        unsolved_report = unsolved_panel.refresh_compliance()
        assert unsolved_report is not None
        unsolved_zone = _get_zone(unsolved_session, unsolved_session.active_zone_id)
        expected_extra = float(unsolved_zone.engineering.equipment_extra_charge_kg)
        assert pytest.approx(unsolved_report.en378.total_charge_kg) == expected_extra
        assert "0.000 kg" in unsolved_panel._status_banner_var.get()

        zid = unknown_session.active_zone_id
        assert zid is not None
        unknown_session.apply_zone_edit(
            zid,
            lambda z: replace(z, fluid_name="NONEXISTENT_FLUID_XYZ_999", secondary_fluid=None),
            "Ustawienie nieznanego czynnika",
            immediate_calc=False,
        )
        unknown_panel = ComplianceModulePanel(tk_root, unknown_session)
        assert unknown_panel.refresh_compliance() is None
        assert unknown_panel.last_report is None
    finally:
        empty_session.close()
        unsolved_session.close()
        unknown_session.close()