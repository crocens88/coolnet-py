"""Unit, integration, and property-based tests for coolnet.ui.unit_presenter."""

# Patch 1/2: Removed unused ZoneCalculationReportSI import, wrapped an E501 line,
# and aligned unit sets in tests/Hypothesis strategies with metric/SI units
# actually supported by coolnet.core.units (no ft/in/psi/F).

from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.units import P_ATM_MAX_PA, P_ATM_MIN_PA, STANDARD_ATMOSPHERE_PA
from coolnet.core.validation import ValidationIssue, ValidationSeverity
from coolnet.project.models import DisplayPreferencesSI
from coolnet.project.runner import ZoneRunStatus, evaluate_project_zone_si
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.unit_presenter import (
    DisplayQuantityKind,
    UnitPresenterError,
    VisualDiagnosticLevel,
    build_zone_presentation,
    classify_edge_visual_level,
    classify_node_visual_level,
    create_inspector_field,
    display_text_to_si,
    display_value_to_si,
    edit_inspector_field_text,
    format_number_for_input,
    format_quantity_display,
    parse_localized_float,
    refresh_inspector_field_units,
    resolve_inspector_field_si,
    si_to_display_value,
    style_for_visual_level,
    unit_for_kind,
    validate_p_atm_pa,
)


def test_parse_localized_float_valid_cases() -> None:
    assert parse_localized_float("12.5") == pytest.approx(12.5)
    assert parse_localized_float("  -0,75  ") == pytest.approx(-0.75)
    assert parse_localized_float("+1,5e-3") == pytest.approx(1.5e-3)
    assert parse_localized_float("2.5E+2") == pytest.approx(250.0)
    assert parse_localized_float(".25") == pytest.approx(0.25)
    assert parse_localized_float(",5") == pytest.approx(0.5)
    assert parse_localized_float("-0,0") == 0.0


@pytest.mark.parametrize(
    "raw_text",
    [
        "",
        "   ",
        "1,234.56",
        "1.234,56",
        "1,234,567",
        "1.2.3",
        "1 000",
        "1_000",
        "nan",
        "NaN",
        "inf",
        "-inf",
        "abc",
        ".",
        ",",
    ],
)
def test_parse_localized_float_rejects_invalid(raw_text: str) -> None:
    with pytest.raises(UnitPresenterError):
        parse_localized_float(raw_text)


def test_validate_p_atm_pa_bounds() -> None:
    assert validate_p_atm_pa(STANDARD_ATMOSPHERE_PA) == STANDARD_ATMOSPHERE_PA
    assert validate_p_atm_pa(P_ATM_MIN_PA) == P_ATM_MIN_PA
    assert validate_p_atm_pa(P_ATM_MAX_PA) == P_ATM_MAX_PA
    for bad in (P_ATM_MIN_PA - 1.0, P_ATM_MAX_PA + 1.0, math.nan, math.inf, True):
        with pytest.raises(UnitPresenterError):
            validate_p_atm_pa(bad)


def test_pressure_state_vs_pressure_drop_and_vacuum_formatting() -> None:
    prefs_std = DisplayPreferencesSI(
        p_atm_pa=101_325.0,
        pressure_unit="bar(g)",
        pressure_drop_unit="kPa",
    )
    prefs_high_alt = DisplayPreferencesSI(
        p_atm_pa=85_000.0,
        pressure_unit="bar(g)",
        pressure_drop_unit="kPa",
    )

    # Vacuum pressure: 50_000 Pa < 101_325 Pa -> negative bar(g) with (vac) suffix
    p_vac_disp = si_to_display_value(50_000.0, DisplayQuantityKind.PRESSURE_STATE, prefs_std)
    assert p_vac_disp == pytest.approx(-0.51325, rel=1e-9)
    formatted_vac = format_quantity_display(
        50_000.0, DisplayQuantityKind.PRESSURE_STATE, prefs_std, decimals=3
    )
    assert formatted_vac == "-0.513 bar(g) (vac)"

    # Gauge pressure depends on p_atm_pa
    p_alt_disp = si_to_display_value(50_000.0, DisplayQuantityKind.PRESSURE_STATE, prefs_high_alt)
    assert p_alt_disp == pytest.approx(-0.35, rel=1e-9)
    assert p_alt_disp != p_vac_disp

    # Pressure drop is invariant to p_atm_pa
    dp_std = si_to_display_value(12_500.0, DisplayQuantityKind.PRESSURE_DROP, prefs_std)
    dp_alt = si_to_display_value(12_500.0, DisplayQuantityKind.PRESSURE_DROP, prefs_high_alt)
    assert dp_std == pytest.approx(12.5, rel=1e-12)
    assert dp_alt == dp_std

    # Absolute pressure <= 0 Pa is blocked
    with pytest.raises(UnitPresenterError):
        display_value_to_si(-1.01325, DisplayQuantityKind.PRESSURE_STATE, prefs_std)
    with pytest.raises(UnitPresenterError):
        display_text_to_si("-2,0", DisplayQuantityKind.PRESSURE_STATE, prefs_std)


def test_temperature_vs_temp_delta_separation() -> None:
    prefs_c = DisplayPreferencesSI(temperature_unit="\u00b0C", temp_delta_unit="\u00b0C")
    prefs_k = DisplayPreferencesSI(temperature_unit="K", temp_delta_unit="K")

    assert si_to_display_value(273.15, DisplayQuantityKind.TEMPERATURE, prefs_c) == pytest.approx(
        0.0, abs=1e-12
    )
    assert si_to_display_value(5.0, DisplayQuantityKind.TEMP_DELTA, prefs_c) == pytest.approx(
        5.0, rel=1e-12
    )
    assert si_to_display_value(5.0, DisplayQuantityKind.TEMP_DELTA, prefs_k) == pytest.approx(
        5.0, rel=1e-12
    )

    with pytest.raises(UnitPresenterError):
        display_value_to_si(-273.15, DisplayQuantityKind.TEMPERATURE, prefs_c)


def test_format_number_and_fixed_helper_units() -> None:
    prefs = DisplayPreferencesSI()
    assert unit_for_kind(DisplayQuantityKind.VELOCITY, prefs) == "m/s"
    assert unit_for_kind(DisplayQuantityKind.ENTHALPY, prefs) == "kJ/kg"
    assert unit_for_kind(DisplayQuantityKind.DENSITY, prefs) == "kg/m3"
    assert format_number_for_input(-0.0) == "0"
    assert parse_localized_float(format_number_for_input(123.456789, precision=6)) == pytest.approx(
        123.457
    )
    assert format_quantity_display(None, DisplayQuantityKind.LENGTH, prefs) == "-"


def test_inspector_field_edit_and_refresh_flow() -> None:
    prefs_bar_a = DisplayPreferencesSI(pressure_unit="bar(a)")
    prefs_bar_g = DisplayPreferencesSI(pressure_unit="bar(g)", p_atm_pa=101_325.0)

    field = create_inspector_field(
        "p_in", 450_000.0, DisplayQuantityKind.PRESSURE_STATE, prefs_bar_a
    )
    assert not field.is_edited
    # Editing with identical text keeps is_edited == False
    same_field = edit_inspector_field_text(field, field.display_text)
    assert same_field is field
    assert not same_field.is_edited

    # User enters localized value with comma
    edited = edit_inspector_field_text(field, "6,0")
    assert edited.is_edited
    assert edited.original_si == 450_000.0
    refreshed = refresh_inspector_field_units(edited, prefs_bar_a, prefs_bar_g)
    assert refreshed.is_edited
    assert refreshed.original_si == 450_000.0
    assert refreshed.unit_symbol == "bar(g)"
    assert resolve_inspector_field_si(refreshed, prefs_bar_g) == pytest.approx(600_000.0, rel=1e-5)


def test_visual_diagnostic_levels_0_to_4_and_styles() -> None:
    expected_colors = {
        VisualDiagnosticLevel.INACTIVE_OR_DRAFT: ("#757575", True, False),
        VisualDiagnosticLevel.OK: ("#2E7D32", False, False),
        VisualDiagnosticLevel.CRITICAL_PATH: ("#1565C0", False, False),
        VisualDiagnosticLevel.WARNING: ("#EF6C00", False, False),
        VisualDiagnosticLevel.CRITICAL_ALARM: ("#C62828", False, True),
    }
    for level, (color, dashed, badge) in expected_colors.items():
        style = style_for_visual_level(level)
        assert style.level == level
        assert style.color_hex == color
        assert style.dashed is dashed
        assert style.has_error_badge is badge

    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = next(z for z in project.zones if z.zone_type == PipelineZone.SUCTION)
    report = evaluate_project_zone_si(zone)
    assert report.status == ZoneRunStatus.SOLVED
    assert report.solution is not None
    assert report.diagnostics is not None

    crit_edge_id = report.diagnostics.critical_path.edge_ids[0]
    non_crit_edge_ids = [
        e.edge_id
        for e in zone.edges
        if e.edge_id not in report.diagnostics.critical_path.edge_ids
    ]
    assert non_crit_edge_ids
    other_edge_id = non_crit_edge_ids[0]

    # Level 0: None / NOT_READY / inactive
    assert classify_edge_visual_level(crit_edge_id, None) == VisualDiagnosticLevel.INACTIVE_OR_DRAFT
    not_ready = replace(report, status=ZoneRunStatus.NOT_READY)
    assert (
        classify_edge_visual_level(crit_edge_id, not_ready)
        == VisualDiagnosticLevel.INACTIVE_OR_DRAFT
    )

    # Level 4: FAILED report
    failed = replace(report, status=ZoneRunStatus.FAILED)
    assert classify_edge_visual_level(crit_edge_id, failed) == VisualDiagnosticLevel.CRITICAL_ALARM

    # Level 1 (OK) and Level 2 (CRITICAL_PATH) on clean diagnostics
    clean_edges = tuple(replace(e, warnings=()) for e in report.solution.edges)
    clean_summaries = []
    for summary in report.diagnostics.edge_summaries:
        seg = summary.segment_diagnostics
        if seg is not None:
            clean_sat = replace(
                seg.saturation_diag,
                has_flash_gas=False,
                is_delta_t_sat_ok=True,
                is_subcooling_ok=True,
                issues=(),
            )
            clean_vel = replace(
                seg.velocity_oil_diag,
                is_max_velocity_ok=True,
                is_oil_return_nominal_ok=True,
                is_oil_return_part_load_ok=True,
                issues=(),
            )
            seg = replace(
                seg,
                saturation_diag=clean_sat,
                velocity_oil_diag=clean_vel,
                is_all_ok=True,
                issues=(),
            )
        clean_summaries.append(
            replace(
                summary,
                is_pressure_rating_ok=True,
                segment_diagnostics=seg,
                is_edge_ok=True,
                issues=(),
            )
        )
    clean_report = replace(
        report,
        solution=replace(report.solution, edges=clean_edges),
        diagnostics=replace(
            report.diagnostics,
            edge_summaries=tuple(clean_summaries),
            is_zone_delta_t_sat_ok=True,
            is_all_ok=True,
            issues=(),
        ),
    )
    assert classify_edge_visual_level(other_edge_id, clean_report) == VisualDiagnosticLevel.OK
    assert (
        classify_edge_visual_level(crit_edge_id, clean_report)
        == VisualDiagnosticLevel.CRITICAL_PATH
    )

    # Level 3 (WARNING): warning issue on non-critical edge
    warn_issue = ValidationIssue(
        field="velocity",
        code="PART_LOAD_OIL",
        message="Low part-load velocity",
        severity=ValidationSeverity.WARNING,
    )
    warn_summaries = tuple(
        replace(s, issues=(warn_issue,)) if s.edge_id == other_edge_id else s
        for s in clean_report.diagnostics.edge_summaries
    )
    warn_report = replace(
        clean_report,
        diagnostics=replace(clean_report.diagnostics, edge_summaries=warn_summaries),
    )
    assert classify_edge_visual_level(other_edge_id, warn_report) == VisualDiagnosticLevel.WARNING

    # Level 4 (CRITICAL_ALARM): critical path when is_zone_delta_t_sat_ok is False
    alarm_report = replace(
        clean_report,
        diagnostics=replace(clean_report.diagnostics, is_zone_delta_t_sat_ok=False),
    )
    assert (
        classify_edge_visual_level(crit_edge_id, alarm_report)
        == VisualDiagnosticLevel.CRITICAL_ALARM
    )

    # Node Level 4 when pressure_reserve_pa < -1e-6
    first_node_id = zone.nodes[0].node_id
    low_reserve_nodes = tuple(
        replace(n, pressure_reserve_pa=-50.0) if n.node_id == first_node_id else n
        for n in clean_report.solution.nodes
    )
    node_alarm_report = replace(
        clean_report,
        solution=replace(clean_report.solution, nodes=low_reserve_nodes),
    )
    assert (
        classify_node_visual_level(first_node_id, zone, node_alarm_report)
        == VisualDiagnosticLevel.CRITICAL_ALARM
    )


def test_build_zone_presentation_draft_dx_and_glycol_unit_switch() -> None:
    prefs_metric = DisplayPreferencesSI()
    prefs_alt = DisplayPreferencesSI(
        p_atm_pa=98_000.0,
        pressure_unit="kPa(g)",
        pressure_drop_unit="bar",
        temperature_unit="K",
        temp_delta_unit="\u00b0C",
        length_unit="mm",
        diameter_unit="m",
        mass_flow_unit="kg/s",
    )

    # 1. Draft zone (no report)
    dx_project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    dx_zone = next(z for z in dx_project.zones if z.zone_type == PipelineZone.SUCTION)
    draft_view = build_zone_presentation(dx_zone, prefs_metric, zone_report=None)
    assert draft_view.zone_id == dx_zone.zone_id
    for node_row in draft_view.node_rows:
        assert node_row.visual_level == VisualDiagnosticLevel.INACTIVE_OR_DRAFT
        assert node_row.pressure_display == "-"
        assert node_row.temperature_display == "-"
    for edge_label in draft_view.edge_labels:
        assert edge_label.velocity_text is None
        assert edge_label.delta_p_text is None
        assert edge_label.delta_t_sat_text is None

    # 2. Solved DX suction zone + on-the-fly unit switch without re-solving
    dx_report = evaluate_project_zone_si(dx_zone)
    assert dx_report.status == ZoneRunStatus.SOLVED
    view_metric = build_zone_presentation(dx_zone, prefs_metric, dx_report)
    view_alt = build_zone_presentation(dx_zone, prefs_alt, dx_report)

    assert "bar(a)" in view_metric.node_rows[0].pressure_display
    assert "kPa(g)" in view_alt.node_rows[0].pressure_display
    assert "\u00b0C" in view_metric.node_rows[0].temperature_display
    assert " K" in view_alt.node_rows[0].temperature_display
    assert "kPa" in view_metric.edge_rows[0].delta_p_tot_display
    assert "bar" in view_alt.edge_rows[0].delta_p_tot_display
    assert "dTsat=" in view_metric.edge_labels[0].compact_text
    assert view_metric.get_node_style(dx_zone.nodes[0].node_id).level >= VisualDiagnosticLevel.OK
    assert view_metric.get_edge_label(dx_zone.edges[0].edge_id).edge_id == dx_zone.edges[0].edge_id
    assert dx_zone.nodes[0].node_id in view_metric.get_node_tooltip(dx_zone.nodes[0].node_id)
    assert dx_zone.edges[0].edge_id in view_metric.get_edge_tooltip(dx_zone.edges[0].edge_id)

    # 3. Solved glycol secondary fluid zone (no dT_sat)
    glycol_project = create_project_from_template_si(ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED)
    glycol_zone = next(
        z for z in glycol_project.zones if z.zone_type == PipelineZone.SECONDARY_FLUID
    )
    glycol_report = evaluate_project_zone_si(glycol_zone)
    assert glycol_report.status == ZoneRunStatus.SOLVED
    glycol_view_m = build_zone_presentation(glycol_zone, prefs_metric, glycol_report)
    glycol_view_alt = build_zone_presentation(glycol_zone, prefs_alt, glycol_report)

    for label in glycol_view_m.edge_labels:
        assert label.delta_t_sat_text is None
        assert "dTsat=" not in label.compact_text
    for row in glycol_view_m.edge_rows:
        assert row.delta_t_sat_display == "-"
        assert "kPa" in row.delta_p_tot_display
    for row in glycol_view_alt.edge_rows:
        assert row.delta_t_sat_display == "-"
        assert "bar" in row.delta_p_tot_display


_PRESSURE_UNITS = st.sampled_from(["bar(a)", "bar(g)", "kPa(a)", "kPa(g)"])
_P_ATM_STRATEGY = st.floats(
    min_value=P_ATM_MIN_PA,
    max_value=P_ATM_MAX_PA,
    allow_nan=False,
    allow_infinity=False,
)
_PREFS_SEQ_STRATEGY = st.lists(
    st.builds(
        DisplayPreferencesSI,
        p_atm_pa=_P_ATM_STRATEGY,
        pressure_unit=_PRESSURE_UNITS,
    ),
    min_size=2,
    max_size=8,
)


@settings(max_examples=80, deadline=None)
@given(
    original_si=st.floats(
        min_value=10_000.0,
        max_value=5_000_000.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    prefs_seq=_PREFS_SEQ_STRATEGY,
)
def test_property_unedited_inspector_field_zero_rounding_drift(
    original_si: float,
    prefs_seq: list[DisplayPreferencesSI],
) -> None:
    field = create_inspector_field(
        "p_abs",
        original_si,
        DisplayQuantityKind.PRESSURE_STATE,
        prefs_seq[0],
    )
    for prev_prefs, next_prefs in zip(prefs_seq, prefs_seq[1:], strict=False):
        field = refresh_inspector_field_units(field, prev_prefs, next_prefs)
        assert not field.is_edited
    assert resolve_inspector_field_si(field, prefs_seq[-1]) == original_si


@settings(max_examples=80, deadline=None)
@given(
    delta_p_pa=st.floats(
        min_value=-500_000.0,
        max_value=500_000.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    delta_t_k=st.floats(
        min_value=-100.0,
        max_value=100.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    p_atm_1=_P_ATM_STRATEGY,
    p_atm_2=_P_ATM_STRATEGY,
    dp_unit=st.sampled_from(["Pa", "kPa", "bar"]),
)
def test_property_delta_invariance_to_zero_offsets(
    delta_p_pa: float,
    delta_t_k: float,
    p_atm_1: float,
    p_atm_2: float,
    dp_unit: str,
) -> None:
    prefs_1 = DisplayPreferencesSI(
        p_atm_pa=p_atm_1, pressure_drop_unit=dp_unit, temp_delta_unit="K"
    )
    prefs_2 = DisplayPreferencesSI(
        p_atm_pa=p_atm_2, pressure_drop_unit=dp_unit, temp_delta_unit="\u00b0C"
    )
    assert si_to_display_value(delta_p_pa, DisplayQuantityKind.PRESSURE_DROP, prefs_1) == (
        si_to_display_value(delta_p_pa, DisplayQuantityKind.PRESSURE_DROP, prefs_2)
    )
    assert si_to_display_value(delta_t_k, DisplayQuantityKind.TEMP_DELTA, prefs_1) == (
        si_to_display_value(delta_t_k, DisplayQuantityKind.TEMP_DELTA, prefs_2)
    )


@settings(max_examples=80, deadline=None)
@given(
    kind=st.sampled_from(list(DisplayQuantityKind)),
    x_si=st.floats(
        min_value=10.0,
        max_value=1_000_000.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    p_atm_pa=_P_ATM_STRATEGY,
    p_unit=_PRESSURE_UNITS,
    dp_unit=st.sampled_from(["Pa", "kPa", "bar"]),
    t_unit=st.sampled_from(["\u00b0C", "K"]),
    dt_unit=st.sampled_from(["K", "\u00b0C"]),
    len_unit=st.sampled_from(["m", "mm"]),
    m_unit=st.sampled_from(["kg/s", "kg/h"]),
    pow_unit=st.sampled_from(["W", "kW"]),
)
def test_property_edited_conversion_reversibility(
    kind: DisplayQuantityKind,
    x_si: float,
    p_atm_pa: float,
    p_unit: str,
    dp_unit: str,
    t_unit: str,
    dt_unit: str,
    len_unit: str,
    m_unit: str,
    pow_unit: str,
) -> None:
    prefs = DisplayPreferencesSI(
        p_atm_pa=p_atm_pa,
        pressure_unit=p_unit,
        pressure_drop_unit=dp_unit,
        temperature_unit=t_unit,
        temp_delta_unit=dt_unit,
        length_unit=len_unit,
        diameter_unit=len_unit,
        mass_flow_unit=m_unit,
        power_unit=pow_unit,
    )
    displayed = si_to_display_value(x_si, kind, prefs)
    restored = display_value_to_si(displayed, kind, prefs)
    assert math.isclose(restored, x_si, rel_tol=1e-9, abs_tol=1e-12)