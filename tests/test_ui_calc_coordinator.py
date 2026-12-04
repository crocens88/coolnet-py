# Patch: added explicit strict=False to zip() in the monotonicity property test
# to satisfy ruff rule B905 without changing pairwise comparison semantics.
from __future__ import annotations

import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.validation import ValidationIssue, ValidationSeverity
from coolnet.project.models import (
    CanvasPoint2D,
    CoolNetProjectSI,
    ProjectZoneSI,
    create_empty_project_si,
    replace_project_zone,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.project.runner import (
    ProjectCalculationReportSI,
    ZoneCalculationReportSI,
    ZoneRunStatus,
    evaluate_project_si,
    evaluate_project_zone_si,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.calc_coordinator import (
    CalculationCoordinator,
    CoordinatorError,
    CoordinatorSnapshot,
    CoordinatorState,
    DiagnosticCenterEntry,
    DiagnosticTargetKind,
    build_diagnostic_center_entries,
    zone_physics_signature,
)


def _with_shifted_first_edge_length(project: CoolNetProjectSI, delta_m: float) -> CoolNetProjectSI:
    zone = project.zones[0]
    edge = zone.edges[0]
    updated_edge = replace(edge, length_m=edge.length_m + delta_m)
    updated_zone = upsert_zone_edge(zone, updated_edge)
    return replace_project_zone(project, updated_zone)


def _with_shifted_canvas(project: CoolNetProjectSI, offset: float) -> CoolNetProjectSI:
    zone = project.zones[0]
    node = zone.nodes[0]
    edge = zone.edges[0]
    updated_node = replace(node, canvas_pos=CanvasPoint2D(x=10.0 + offset, y=20.0 + offset))
    updated_edge = replace(edge, waypoints=(CanvasPoint2D(x=15.0 + offset, y=25.0),))
    updated_zone = upsert_zone_edge(upsert_zone_node(zone, updated_node), updated_edge)
    return replace_project_zone(project, updated_zone)


def test_revision_race_discards_stale_revision_deterministically() -> None:
    base_project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    rev1_project = _with_shifted_first_edge_length(base_project, 1.0)
    rev2_project = _with_shifted_first_edge_length(base_project, 5.0)

    rev1_length = rev1_project.zones[0].edges[0].length_m
    rev1_entered = threading.Event()
    rev1_release = threading.Event()
    published_snapshots: list[CoordinatorSnapshot] = []
    history_lock = threading.Lock()

    def controlled_evaluator(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        if zone.edges and zone.edges[0].length_m == rev1_length:
            rev1_entered.set()
            rev1_release.wait(timeout=5.0)
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.SOLVED,
        )

    def on_snapshot(snap: CoordinatorSnapshot) -> None:
        with history_lock:
            published_snapshots.append(snap)

    coord = CalculationCoordinator(
        debounce_s=0.0,
        zone_evaluator=controlled_evaluator,
        on_snapshot=on_snapshot,
    )
    try:
        snap1 = coord.submit(1, rev1_project, immediate=True)
        assert snap1.state == CoordinatorState.CALCULATING
        assert snap1.report is None
        assert snap1.diagnostic_entries == ()
        assert rev1_entered.wait(timeout=3.0)

        snap2 = coord.submit(2, rev2_project, immediate=True)
        assert snap2.state == CoordinatorState.CALCULATING
        assert snap2.latest_revision_id == 2
        assert snap2.report is None
        assert snap2.diagnostic_entries == ()

        rev1_release.set()
        final_snap = coord.wait_until_idle(timeout=5.0)

        assert final_snap.state == CoordinatorState.UP_TO_DATE
        assert final_snap.latest_revision_id == 2
        assert final_snap.result_revision_id == 2
        assert final_snap.report is not None

        with history_lock:
            up_to_date_revs = [
                s.result_revision_id
                for s in published_snapshots
                if s.state == CoordinatorState.UP_TO_DATE
            ]
        assert up_to_date_revs == [2]
    finally:
        rev1_release.set()
        coord.shutdown()


def test_cache_fast_path_for_preferences_canvas_and_single_zone_edit() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    call_count = 0
    call_lock = threading.Lock()

    def counting_evaluator(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        nonlocal call_count
        with call_lock:
            call_count += 1
        return evaluate_project_zone_si(zone)

    coord = CalculationCoordinator(debounce_s=0.0, zone_evaluator=counting_evaluator)
    try:
        coord.submit(1, project, immediate=True)
        snap1 = coord.wait_until_idle(timeout=10.0)
        assert snap1.state == CoordinatorState.UP_TO_DATE
        assert call_count == 3

        # DisplayPreferencesSI change: 0 additional evaluator calls, immediate UP_TO_DATE.
        pref_changed = replace(
            project,
            preferences=replace(
                project.preferences,
                p_atm_pa=98500.0,
                pressure_unit="psi(g)",
                temperature_unit="\u00b0F",
            ),
        )
        snap2 = coord.submit(2, pref_changed)
        assert snap2.state == CoordinatorState.UP_TO_DATE
        assert snap2.result_revision_id == 2
        assert snap2.report is not None
        assert call_count == 3

        # 2D canvas_pos and waypoints change: 0 additional evaluator calls.
        canvas_changed = _with_shifted_canvas(pref_changed, 42.0)
        assert zone_physics_signature(canvas_changed.zones[0]) == zone_physics_signature(
            project.zones[0]
        )
        snap3 = coord.submit(3, canvas_changed)
        assert snap3.state == CoordinatorState.UP_TO_DATE
        assert snap3.result_revision_id == 3
        assert snap3.report is not None
        assert call_count == 3

        # Physical edit in 1 of 3 zones: only 1 additional evaluator call.
        one_zone_changed = _with_shifted_first_edge_length(canvas_changed, 2.5)
        coord.submit(4, one_zone_changed, immediate=True)
        snap4 = coord.wait_until_idle(timeout=10.0)
        assert snap4.state == CoordinatorState.UP_TO_DATE
        assert snap4.result_revision_id == 4
        assert call_count == 4
    finally:
        coord.shutdown()


def test_zone_failure_isolation_preserves_other_zones_and_reports_error() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    failing_zone_id = project.zones[1].zone_id

    def flaky_evaluator(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        if zone.zone_id == failing_zone_id:
            raise RuntimeError("Simulated CoolProp crash")
        return evaluate_project_zone_si(zone)

    coord = CalculationCoordinator(debounce_s=0.0, zone_evaluator=flaky_evaluator)
    try:
        coord.submit(1, project, immediate=True)
        snap = coord.wait_until_idle(timeout=10.0)
        assert snap.state == CoordinatorState.UP_TO_DATE
        assert snap.report is not None
        assert snap.report.solved_count == 2
        assert snap.report.failed_count == 1
        assert not snap.report.is_all_solved

        failed_report = snap.report.get_zone_report(failing_zone_id)
        assert failed_report.status == ZoneRunStatus.FAILED
        assert failed_report.error_message == "Simulated CoolProp crash"

        zone_errors = [
            e
            for e in snap.diagnostic_entries
            if e.zone_id == failing_zone_id and e.severity == ValidationSeverity.ERROR
        ]
        assert len(zone_errors) == 1
        assert zone_errors[0].target_kind == DiagnosticTargetKind.ZONE
        assert "Simulated CoolProp crash" in zone_errors[0].message
    finally:
        coord.shutdown()


def test_coordinator_matches_direct_evaluate_project_si() -> None:
    empty_project = create_empty_project_si(name="Empty Test")
    three_zone_project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)

    coord = CalculationCoordinator(debounce_s=0.0)
    try:
        snap_empty = coord.submit(1, empty_project)
        assert snap_empty.state == CoordinatorState.UP_TO_DATE
        assert snap_empty.report == evaluate_project_si(empty_project)

        coord.submit(2, three_zone_project, immediate=True)
        snap_three = coord.wait_until_idle(timeout=15.0)
        assert snap_three.state == CoordinatorState.UP_TO_DATE
        assert snap_three.report == evaluate_project_si(three_zone_project)
    finally:
        coord.shutdown()


def test_build_diagnostic_center_entries_classification_dedup_and_sorting() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    z0, z1, z2 = project.zones
    edge0_id = z0.edges[0].edge_id
    node0_id = z0.nodes[0].node_id
    edge1_id = z1.edges[0].edge_id

    shared_edge_warn = ValidationIssue(
        field="velocity_m_s",
        code="HIGH_VELOCITY",
        message="Velocity exceeds guideline.",
        severity=ValidationSeverity.WARNING,
    )
    node_err = ValidationIssue(
        field=f"nodes[{node0_id}].elevation_m",
        code="NODE_ELEVATION_MISSING",
        message="Missing elevation on node.",
        severity=ValidationSeverity.ERROR,
    )
    edge_bracket_warn = ValidationIssue(
        field=f"edges[{edge0_id}].length_m",
        code="LONG_RUN",
        message="Pipe run is long.",
        severity=ValidationSeverity.WARNING,
    )
    prefix_edge_err = ValidationIssue(
        field=f"{edge1_id}.diameter_m",
        code="SMALL_DIAMETER",
        message="Diameter too small.",
        severity=ValidationSeverity.ERROR,
    )
    zone_warn = ValidationIssue(
        field="calculation",
        code="SUBCOOLING_LOW",
        message="Low subcooling margin.",
        severity=ValidationSeverity.WARNING,
    )

    fake_solution_z0 = SimpleNamespace(
        edges=(SimpleNamespace(edge_id=edge0_id, warnings=(shared_edge_warn,)),),
        warnings=(shared_edge_warn, edge_bracket_warn),
    )
    fake_diag_z0 = SimpleNamespace(
        edge_summaries=(SimpleNamespace(edge_id=edge0_id, issues=(shared_edge_warn,)),),
        issues=(shared_edge_warn, zone_warn),
    )
    zr0 = ZoneCalculationReportSI(
        zone_id=z0.zone_id,
        zone_name=z0.name,
        zone_type=z0.zone_type,
        status=ZoneRunStatus.SOLVED,
        solution=fake_solution_z0,  # type: ignore[arg-type]
        diagnostics=fake_diag_z0,  # type: ignore[arg-type]
        issues=(node_err,),
    )
    zr1 = ZoneCalculationReportSI(
        zone_id=z1.zone_id,
        zone_name=z1.name,
        zone_type=z1.zone_type,
        status=ZoneRunStatus.NOT_READY,
        issues=(prefix_edge_err,),
    )
    zr2 = ZoneCalculationReportSI(
        zone_id=z2.zone_id,
        zone_name=z2.name,
        zone_type=z2.zone_type,
        status=ZoneRunStatus.FAILED,
        error_message="Unexpected solver error.",
    )
    report = ProjectCalculationReportSI(
        project_id=project.metadata.project_id,
        project_name=project.metadata.name,
        zone_reports=(zr0, zr1, zr2),
        solved_count=1,
        not_ready_count=1,
        failed_count=1,
        is_all_solved=False,
        is_all_diagnostics_ok=False,
    )

    entries = build_diagnostic_center_entries(project, report)

    severities = [e.severity for e in entries]
    first_warn_idx = severities.index(ValidationSeverity.WARNING)
    assert all(s == ValidationSeverity.ERROR for s in severities[:first_warn_idx])
    assert all(s == ValidationSeverity.WARNING for s in severities[first_warn_idx:])

    error_entries = entries[:first_warn_idx]
    assert [e.zone_id for e in error_entries] == [z0.zone_id, z1.zone_id, z2.zone_id]
    assert error_entries[0] == DiagnosticCenterEntry(
        zone_id=z0.zone_id,
        zone_name=z0.name,
        target_kind=DiagnosticTargetKind.NODE,
        target_id=node0_id,
        field_name="elevation_m",
        code="NODE_ELEVATION_MISSING",
        severity=ValidationSeverity.ERROR,
        message="Missing elevation on node.",
    )
    assert error_entries[1] == DiagnosticCenterEntry(
        zone_id=z1.zone_id,
        zone_name=z1.name,
        target_kind=DiagnosticTargetKind.EDGE,
        target_id=edge1_id,
        field_name="diameter_m",
        code="SMALL_DIAMETER",
        severity=ValidationSeverity.ERROR,
        message="Diameter too small.",
    )
    assert error_entries[2].target_kind == DiagnosticTargetKind.ZONE
    assert error_entries[2].code == "ZONE_CALCULATION_FAILED"

    # shared_edge_warn should appear exactly once (as EDGE, not duplicated as ZONE).
    high_vel_entries = [e for e in entries if e.code == "HIGH_VELOCITY"]
    assert len(high_vel_entries) == 1
    assert high_vel_entries[0].target_kind == DiagnosticTargetKind.EDGE
    assert high_vel_entries[0].target_id == edge0_id


def test_coupled_circuit_fast_path_and_leaf_target(monkeypatch: object) -> None:
    from dataclasses import fields

    import coolnet.ui.calc_coordinator as coord_mod

    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    assert project.circuits

    circuit_calls: list[str] = []
    orig_eval_circuit = coord_mod.evaluate_coupled_circuit_si

    def _counting_eval_circuit(proj: CoolNetProjectSI, circuit: object) -> object:
        circuit_calls.append(getattr(circuit, "circuit_id", ""))
        return orig_eval_circuit(proj, circuit)  # type: ignore[arg-type]

    monkeypatch.setattr(coord_mod, "evaluate_coupled_circuit_si", _counting_eval_circuit)  # type: ignore[attr-defined]

    prefs_field_name = next(
        f.name
        for f in fields(project)
        if type(getattr(project, f.name)).__name__ == "DisplayPreferencesSI"
    )
    orig_prefs = getattr(project, prefs_field_name)
    changed_prefs = replace(orig_prefs, p_atm_pa=100000.0)
    assert changed_prefs != orig_prefs
    project_prefs = replace(project, **{prefs_field_name: changed_prefs})
    project_shifted = _with_shifted_canvas(project_prefs, 35.0)

    coord = CalculationCoordinator(debounce_s=0.0)
    try:
        coord.submit(1, project, immediate=True)
        snap1 = coord.wait_until_idle(timeout=15.0)
        assert snap1.state == CoordinatorState.UP_TO_DATE
        assert snap1.report == evaluate_project_si(project)
        calls_after_first = len(circuit_calls)
        assert calls_after_first == len(project.circuits)

        snap_prefs = coord.submit(2, project_prefs)
        assert snap_prefs.state == CoordinatorState.UP_TO_DATE
        assert snap_prefs.report == evaluate_project_si(project_prefs)
        assert len(circuit_calls) == calls_after_first

        snap_shifted = coord.submit(3, project_shifted)
        assert snap_shifted.state == CoordinatorState.UP_TO_DATE
        assert snap_shifted.report == evaluate_project_si(project_shifted)
        assert len(circuit_calls) == calls_after_first
    finally:
        coord.shutdown()

    z0 = project.zones[0]
    node0_id = z0.nodes[0].node_id
    leaf_issue = ValidationIssue(
        field=f"leaf:{node0_id}",
        code="LEAF_VALVE_OUT_OF_RANGE",
        message="Leaf valve authority low.",
        severity=ValidationSeverity.WARNING,
    )
    zr0 = ZoneCalculationReportSI(
        zone_id=z0.zone_id,
        zone_name=z0.name,
        zone_type=z0.zone_type,
        status=ZoneRunStatus.SOLVED,
        issues=(leaf_issue,),
    )
    rep = ProjectCalculationReportSI(
        project_id=project.metadata.project_id,
        project_name=project.metadata.name,
        zone_reports=(zr0,),
        solved_count=1,
        not_ready_count=0,
        failed_count=0,
        is_all_solved=True,
        is_all_diagnostics_ok=True,
    )
    leaf_entries = build_diagnostic_center_entries(project, rep)
    assert len(leaf_entries) == 1
    assert leaf_entries[0].target_kind == DiagnosticTargetKind.NODE
    assert leaf_entries[0].target_id == node0_id
    assert leaf_entries[0].field_name == "leaf"


def test_coordinator_validation_and_shutdown_guards() -> None:
    with pytest.raises(CoordinatorError):
        CalculationCoordinator(debounce_s=-0.1)
    with pytest.raises(CoordinatorError):
        CalculationCoordinator(debounce_s=float("nan"))
    with pytest.raises(CoordinatorError):
        CalculationCoordinator(debounce_s=True)

    project = create_empty_project_si()
    coord = CalculationCoordinator(debounce_s=0.05)
    try:
        assert coord.debounce_s == pytest.approx(0.05)
        with pytest.raises(CoordinatorError):
            coord.submit(-1, project)
        with pytest.raises(CoordinatorError):
            coord.submit(True, project)

        coord.submit(5, project)
        with pytest.raises(CoordinatorError):
            coord.submit(4, project)
    finally:
        coord.shutdown()

    with pytest.raises(CoordinatorError):
        coord.submit(6, project)


_BASE_TEMPLATE_PROJECT = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)


@settings(max_examples=50, deadline=None)
@given(
    steps=st.lists(
        st.tuples(
            st.integers(min_value=1, max_value=5),
            st.booleans(),
            st.floats(min_value=0.1, max_value=20.0, allow_nan=False, allow_infinity=False),
        ),
        min_size=1,
        max_size=12,
    )
)
def test_property_monotonic_published_revisions_and_final_consistency(
    steps: list[tuple[int, bool, float]],
) -> None:
    published_up_to_date: list[int] = []
    pub_lock = threading.Lock()

    def fast_stub_evaluator(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.SOLVED,
        )

    def on_snapshot(snap: CoordinatorSnapshot) -> None:
        if snap.state == CoordinatorState.UP_TO_DATE:
            assert snap.result_revision_id is not None
            assert snap.report is not None
            with pub_lock:
                published_up_to_date.append(snap.result_revision_id)
        elif snap.state == CoordinatorState.CALCULATING:
            assert snap.report is None
            assert snap.diagnostic_entries == ()

    coord = CalculationCoordinator(
        debounce_s=0.0,
        zone_evaluator=fast_stub_evaluator,
        on_snapshot=on_snapshot,
    )
    try:
        current_rev = 0
        current_project = _BASE_TEMPLATE_PROJECT
        for rev_delta, is_physical_edit, param_val in steps:
            current_rev += rev_delta
            if is_physical_edit:
                current_project = _with_shifted_first_edge_length(
                    _BASE_TEMPLATE_PROJECT,
                    param_val,
                )
            else:
                current_project = replace(
                    _with_shifted_canvas(current_project, param_val),
                    preferences=replace(
                        current_project.preferences,
                        p_atm_pa=100000.0 + param_val * 10.0,
                    ),
                )
            coord.submit(current_rev, current_project, immediate=True)

        final_snap = coord.wait_until_idle(timeout=5.0)
        assert final_snap.state == CoordinatorState.UP_TO_DATE
        assert final_snap.latest_revision_id == current_rev
        assert final_snap.result_revision_id == current_rev
        assert final_snap.report is not None

        with pub_lock:
            assert published_up_to_date, "Expected at least one UP_TO_DATE publication."
            assert published_up_to_date[-1] == current_rev
            assert all(
                earlier < later
                for earlier, later in zip(
                    published_up_to_date,
                    published_up_to_date[1:],
                    strict=False,
                )
            )
    finally:
        coord.shutdown()


def test_zone_physics_signature_ignores_symbol_kind_and_label_offset() -> None:
    base_project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    base_zone = base_project.zones[0]
    updated_nodes = tuple(
        replace(
            node,
            canvas_pos=CanvasPoint2D(x=120.0, y=80.0),
            symbol_kind="valve" if idx == 0 else "compressor",
        )
        for idx, node in enumerate(base_zone.nodes)
    )
    updated_edges = tuple(
        replace(
            edge,
            waypoints=(CanvasPoint2D(x=50.0, y=60.0),),
            label_offset=CanvasPoint2D(x=32.0, y=-14.5),
        )
        for edge in base_zone.edges
    )
    ui_edited_zone = replace(base_zone, nodes=updated_nodes, edges=updated_edges)

    assert zone_physics_signature(ui_edited_zone) == zone_physics_signature(base_zone)

    eval_calls = 0

    def counting_evaluator(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        nonlocal eval_calls
        eval_calls += 1
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.SOLVED,
        )

    coord = CalculationCoordinator(debounce_s=0.15, zone_evaluator=counting_evaluator)
    try:
        coord.submit(1, base_project, immediate=True)
        snap1 = coord.wait_until_idle(timeout=5.0)
        assert snap1.state == CoordinatorState.UP_TO_DATE
        assert eval_calls == 1

        edited_project = replace_project_zone(base_project, ui_edited_zone)
        snap2 = coord.submit(2, edited_project, immediate=False)
        assert snap2.state == CoordinatorState.UP_TO_DATE
        assert snap2.result_revision_id == 2
        assert eval_calls == 1
    finally:
        coord.shutdown()