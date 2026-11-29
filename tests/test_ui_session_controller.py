"""Unit and property-based tests for ProjectSessionController."""

# Patch note: removed unused CoolNetProjectSI import to satisfy ruff F401.

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.project.models import (
    DisplayPreferencesSI,
    ProjectZoneSI,
    create_empty_project_si,
)
from coolnet.project.persistence import has_autosave_file
from coolnet.project.runner import ZoneCalculationReportSI, evaluate_project_zone_si
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.calc_coordinator import (
    CoordinatorState,
    DiagnosticCenterEntry,
    DiagnosticTargetKind,
)
from coolnet.ui.session_controller import (
    ProjectSessionController,
    RecoveryChoice,
    SessionControllerError,
    inspect_project_recovery,
)


def test_edit_undo_redo_and_grouped_transaction() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    controller = ProjectSessionController(project, debounce_s=0.01)
    try:
        snap0 = controller.wait_for_calculations()
        assert snap0.state == CoordinatorState.UP_TO_DATE
        assert not controller.is_dirty
        assert not controller.can_undo

        controller.update_display_preferences(
            DisplayPreferencesSI(pressure_unit="bar(g)"),
            description="Switch to gauge pressure",
        )
        assert controller.is_dirty
        assert controller.can_undo
        assert controller.project.preferences.pressure_unit == "bar(g)"

        controller.undo(immediate_calc=True)
        assert not controller.is_dirty
        assert controller.can_redo
        assert controller.project.preferences.pressure_unit == "bar(a)"

        controller.redo(immediate_calc=True)
        assert controller.is_dirty
        assert controller.project.preferences.pressure_unit == "bar(g)"

        with controller.transaction("Batch display preferences"):
            controller.update_display_preferences(
                DisplayPreferencesSI(pressure_unit="kPa(a)", length_unit="m")
            )
            controller.update_display_preferences(
                DisplayPreferencesSI(pressure_unit="kPa(g)", temperature_unit="K")
            )
            controller.update_display_preferences(
                DisplayPreferencesSI(
                    pressure_unit="kPa(g)",
                    temperature_unit="K",
                    power_unit="W",
                )
            )

        assert len(controller.undo_entries) == 2
        assert controller.project.preferences.power_unit == "W"
        snap_after_tx = controller.wait_for_calculations()
        assert snap_after_tx.state == CoordinatorState.UP_TO_DATE

        controller.undo(immediate_calc=True)
        assert controller.project.preferences.pressure_unit == "bar(g)"
        assert controller.project.preferences.power_unit == "kW"
        assert controller.wait_for_calculations().state == CoordinatorState.UP_TO_DATE

        with pytest.raises(RuntimeError, match="abort tx"):
            with controller.transaction("Failed transaction"):
                controller.update_display_preferences(DisplayPreferencesSI(power_unit="W"))
                raise RuntimeError("abort tx")

        assert controller.project.preferences.power_unit == "kW"
    finally:
        controller.close()


def test_apply_zone_edit_and_missing_zone_error() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    controller = ProjectSessionController(project, debounce_s=0.01)
    try:
        zone_id = project.zones[0].zone_id
        controller.apply_zone_edit(
            zone_id,
            lambda zone: zone,
            "Touch zone",
            immediate_calc=True,
        )
        assert controller.wait_for_calculations().state == CoordinatorState.UP_TO_DATE

        with pytest.raises(SessionControllerError, match="Zone not found"):
            controller.apply_zone_edit("missing_zone", lambda zone: zone, "Invalid")
    finally:
        controller.close()


def test_display_preferences_change_without_recomputing_physics() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    eval_calls = 0

    def counting_evaluator(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        nonlocal eval_calls
        eval_calls += 1
        return evaluate_project_zone_si(zone)

    controller = ProjectSessionController(
        project,
        debounce_s=0.01,
        zone_evaluator=counting_evaluator,
        auto_calculate_on_init=True,
    )
    try:
        snap_init = controller.wait_for_calculations()
        assert snap_init.state == CoordinatorState.UP_TO_DATE
        calls_after_init = eval_calls
        assert calls_after_init == len(project.zones)

        view_abs = controller.build_zone_presentation_view()

        controller.update_display_preferences(
            DisplayPreferencesSI(pressure_unit="bar(g)", p_atm_pa=101325.0)
        )
        snap_gauge = controller.wait_for_calculations()
        assert snap_gauge.state == CoordinatorState.UP_TO_DATE
        assert eval_calls == calls_after_init
        view_gauge = controller.build_zone_presentation_view()
        assert view_gauge != view_abs

        controller.update_display_preferences(
            DisplayPreferencesSI(pressure_unit="bar(g)", p_atm_pa=95000.0)
        )
        snap_alt_atm = controller.wait_for_calculations()
        assert snap_alt_atm.state == CoordinatorState.UP_TO_DATE
        assert eval_calls == calls_after_init
        view_alt_atm = controller.build_zone_presentation_view()
        assert view_alt_atm != view_gauge
    finally:
        controller.close()


def test_navigate_to_diagnostic_on_three_zone_project() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    controller = ProjectSessionController(project, debounce_s=0.01, auto_calculate_on_init=False)
    try:
        assert len(project.zones) >= 2
        first_zone_id = project.zones[0].zone_id
        target_zone = project.zones[-1]
        assert controller.active_zone_id == first_zone_id

        node_entry = DiagnosticCenterEntry(
            zone_id=target_zone.zone_id,
            zone_name="Target Zone",
            target_kind=DiagnosticTargetKind.NODE,
            target_id="N_TEST",
            field_name="pressure_pa",
            code="DIAG_NODE",
            severity="error",  # type: ignore[arg-type]
            message="Invalid node pressure",
        )
        nav_node = controller.navigate_to_diagnostic(node_entry)
        assert nav_node.zone_id == target_zone.zone_id
        assert controller.active_zone_id == target_zone.zone_id
        assert controller.selection.selected_node_ids == ("N_TEST",)
        assert controller.selection.selected_edge_ids == ()
        assert controller.selection.focused_field == "pressure_pa"

        edge_entry = DiagnosticCenterEntry(
            zone_id=first_zone_id,
            zone_name="First Zone",
            target_kind=DiagnosticTargetKind.EDGE,
            target_id="E_TEST",
            field_name="diameter_m",
            code="DIAG_EDGE",
            severity="warning",  # type: ignore[arg-type]
            message="High velocity",
        )
        nav_edge = controller.navigate_to_diagnostic(edge_entry)
        assert nav_edge.zone_id == first_zone_id
        assert controller.selection.selected_node_ids == ()
        assert controller.selection.selected_edge_ids == ("E_TEST",)
        assert controller.selection.focused_field == "diameter_m"

        zone_entry = DiagnosticCenterEntry(
            zone_id=target_zone.zone_id,
            zone_name="Target Zone",
            target_kind=DiagnosticTargetKind.ZONE,
            target_id=None,
            field_name="fluid",
            code="DIAG_ZONE",
            severity="error",  # type: ignore[arg-type]
            message="Zone issue",
        )
        controller.navigate_to_diagnostic(zone_entry)
        assert controller.active_zone_id == target_zone.zone_id
        assert controller.selection.selected_node_ids == ()
        assert controller.selection.selected_edge_ids == ()
        assert controller.selection.focused_field == "fluid"

        bad_entry = DiagnosticCenterEntry(
            zone_id="nonexistent_zone",
            zone_name="Missing",
            target_kind=DiagnosticTargetKind.ZONE,
            target_id=None,
            field_name="fluid",
            code="DIAG_BAD",
            severity="error",  # type: ignore[arg-type]
            message="Missing zone",
        )
        with pytest.raises(SessionControllerError, match="Zone not found"):
            controller.navigate_to_diagnostic(bad_entry)
    finally:
        controller.close()


def test_persistence_autosave_recovery_and_close_cleanup(tmp_path: Path) -> None:
    project_file = tmp_path / "cooling_plant.coolnet.json"
    with pytest.raises(SessionControllerError, match="does not exist"):
        inspect_project_recovery(project_file)

    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    controller = ProjectSessionController(project, debounce_s=0.01, auto_calculate_on_init=False)
    try:
        with pytest.raises(SessionControllerError, match="save_as"):
            controller.save()

        saved_path = controller.save_as(project_file)
        assert saved_path == project_file
        assert controller.project_path == project_file
        assert not controller.is_dirty
        assert controller.run_autosave_if_needed() is None

        controller.update_display_preferences(
            DisplayPreferencesSI(pressure_unit="kPa(g)", power_unit="W")
        )
        assert controller.is_dirty

        autosave_path = controller.run_autosave_if_needed()
        assert autosave_path is not None
        assert autosave_path.is_file()
        assert controller.is_dirty
        assert controller.last_autosave_revision_id == controller.revision_id
        assert controller.run_autosave_if_needed() is None

        main_mtime = project_file.stat().st_mtime
        os.utime(autosave_path, (main_mtime + 10.0, main_mtime + 10.0))

        recovery_info = inspect_project_recovery(project_file)
        assert recovery_info.project_path == project_file
        assert recovery_info.autosave_path == autosave_path
        assert recovery_info.has_autosave is True
        assert recovery_info.autosave_is_newer is True

        # Variant 1: OPEN_MAIN loads clean main file and preserves autosave sidecar.
        controller.open_project(project_file, recovery_choice=RecoveryChoice.OPEN_MAIN)
        assert not controller.is_dirty
        assert controller.project.preferences.pressure_unit == "bar(a)"
        assert has_autosave_file(project_file)

        # Variant 2: RESTORE_AUTOSAVE marks dirty and allows undo back to saved main state.
        controller.open_project(project_file, recovery_choice=RecoveryChoice.RESTORE_AUTOSAVE)
        assert controller.is_dirty
        assert controller.project.preferences.pressure_unit == "kPa(g)"
        assert controller.project.preferences.power_unit == "W"
        assert controller.can_undo
        controller.undo(immediate_calc=True)
        assert not controller.is_dirty
        assert controller.project.preferences.pressure_unit == "bar(a)"

        # Variant 3: DISCARD_AUTOSAVE_AND_OPEN_MAIN removes autosave sidecar.
        controller.open_project(
            project_file,
            recovery_choice=RecoveryChoice.DISCARD_AUTOSAVE_AND_OPEN_MAIN,
        )
        assert not controller.is_dirty
        assert not has_autosave_file(project_file)

        with pytest.raises(SessionControllerError, match="No autosave file"):
            controller.open_project(project_file, recovery_choice=RecoveryChoice.RESTORE_AUTOSAVE)

        # Verify close(discard_unsaved=True) deletes active autosave file.
        controller.update_display_preferences(DisplayPreferencesSI(length_unit="m", power_unit="W"))
        created_autosave = controller.run_autosave_if_needed()
        assert created_autosave is not None
        assert has_autosave_file(project_file)
    finally:
        controller.close(discard_unsaved=True)

    assert not has_autosave_file(project_file)


def test_new_project_resets_session_state(tmp_path: Path) -> None:
    project_file = tmp_path / "existing.coolnet.json"
    controller = ProjectSessionController(
        create_empty_project_si(),
        debounce_s=0.01,
        auto_calculate_on_init=False,
    )
    try:
        controller.save_as(project_file)
        assert controller.project_path == project_file

        with pytest.raises(SessionControllerError, match="No active zone"):
            controller.build_zone_presentation_view()

        template = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
        controller.new_project(template, immediate_calc=True)
        assert controller.project_path is None
        assert controller.last_autosave_revision_id is None
        assert not controller.is_dirty
        assert controller.active_zone_id == template.zones[0].zone_id
        assert controller.wait_for_calculations().state == CoordinatorState.UP_TO_DATE
    finally:
        controller.close()


_PRESSURE_UNITS = ("bar(a)", "bar(g)", "kPa(a)", "kPa(g)")
_COMMANDS_STRATEGY = st.lists(
    st.tuples(
        st.sampled_from(["edit_pref", "undo", "redo"]),
        st.sampled_from(_PRESSURE_UNITS),
        st.floats(
            min_value=85000.0,
            max_value=110000.0,
            allow_nan=False,
            allow_infinity=False,
        ),
    ),
    min_size=1,
    max_size=25,
)


@settings(max_examples=50, deadline=None)
@given(commands=_COMMANDS_STRATEGY)
def test_property_undo_redo_and_coordinator_consistency(
    commands: list[tuple[str, str, float]],
) -> None:
    controller = ProjectSessionController(
        create_empty_project_si(),
        debounce_s=0.005,
        auto_calculate_on_init=True,
    )
    saved_revision = controller.revision_id
    try:
        for cmd, pressure_unit, p_atm_pa in commands:
            if cmd == "edit_pref":
                new_prefs = replace(
                    controller.project.preferences,
                    pressure_unit=pressure_unit,
                    p_atm_pa=round(p_atm_pa, 2),
                )
                controller.update_display_preferences(new_prefs)
            elif cmd == "undo" and controller.can_undo:
                controller.undo(immediate_calc=False)
            elif cmd == "redo" and controller.can_redo:
                controller.redo(immediate_calc=False)

            assert controller.is_dirty == (controller.revision_id != saved_revision)

        snapshot = controller.wait_for_calculations(timeout=5.0)
        assert snapshot.state == CoordinatorState.UP_TO_DATE
    finally:
        controller.close()