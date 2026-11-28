from __future__ import annotations

import math
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.pipe_solver import PipeSegmentRunResultSI
from coolnet.core.refrigeration_diag import (
    DEFAULT_MIN_SUBCOOLING_K,
    DEFAULT_OIL_DENSITY_KG_M3,
    MIN_OIL_VELOCITY_FLOOR_M_S,
    PipelineZone,
    PipeOrientation,
    RefrigerationDiagError,
    classify_pipe_orientation,
    compute_flash_pressure_si,
    default_zone_criteria_si,
    evaluate_pipe_segment_diagnostics_si,
    evaluate_saturation_and_subcooling_si,
    evaluate_velocity_and_oil_return_si,
)
from coolnet.core.thermo import (
    SaturationReference,
    saturation_from_pressure_si,
    state_from_p_subcooling_si,
    state_from_ph_si,
)
from coolnet.core.validation import ValidationSeverity


def test_default_zone_criteria_all_zones_and_fluids() -> None:
    suction_r134a = default_zone_criteria_si(PipelineZone.SUCTION, "R134a")
    assert suction_r134a.max_delta_t_sat_k == 1.0
    assert suction_r134a.max_velocity_m_s == 15.0
    assert suction_r134a.check_oil_return is True
    assert suction_r134a.sat_reference == SaturationReference.DEW

    suction_r744 = default_zone_criteria_si(PipelineZone.SUCTION, "CO2")
    assert suction_r744.max_velocity_m_s == 10.0
    assert suction_r744.check_oil_return is True

    discharge_r744 = default_zone_criteria_si(PipelineZone.DISCHARGE, "R744")
    assert discharge_r744.max_velocity_m_s == 12.0

    suction_r717 = default_zone_criteria_si(PipelineZone.SUCTION, "NH3")
    discharge_r717 = default_zone_criteria_si(PipelineZone.DISCHARGE, "R717")
    assert suction_r717.check_oil_return is False
    assert discharge_r717.check_oil_return is False
    assert discharge_r717.max_velocity_m_s == 18.0

    liquid = default_zone_criteria_si(PipelineZone.LIQUID, "R134a")
    assert liquid.max_delta_t_sat_k == 0.5
    assert liquid.min_subcooling_k == DEFAULT_MIN_SUBCOOLING_K
    assert liquid.max_velocity_m_s == 1.5
    assert liquid.check_oil_return is False
    assert liquid.sat_reference == SaturationReference.BUBBLE

    drain = default_zone_criteria_si(PipelineZone.CONDENSATE_DRAIN, "R134a")
    assert drain.max_velocity_m_s == 0.5
    assert drain.max_delta_t_sat_k is None

    two_phase = default_zone_criteria_si(PipelineZone.TWO_PHASE, "R134a")
    assert two_phase.max_velocity_m_s == 15.0
    assert two_phase.sat_reference == SaturationReference.DEW

    secondary = default_zone_criteria_si(PipelineZone.SECONDARY_FLUID, "Water")
    assert secondary.max_velocity_m_s == 2.0
    assert secondary.sat_reference is None
    assert secondary.check_oil_return is False


def test_classify_pipe_orientation_cases_and_validation() -> None:
    assert classify_pipe_orientation(10.0, 0.0) == PipeOrientation.HORIZONTAL_OR_DOWN
    assert classify_pipe_orientation(10.0, -5.0) == PipeOrientation.HORIZONTAL_OR_DOWN
    assert classify_pipe_orientation(10.0, 0.2) == PipeOrientation.HORIZONTAL_OR_DOWN
    assert classify_pipe_orientation(10.0, 0.25) == PipeOrientation.RISER
    assert classify_pipe_orientation(0.0, 0.0) == PipeOrientation.HORIZONTAL_OR_DOWN

    with pytest.raises(RefrigerationDiagError):
        classify_pipe_orientation(-1.0, 0.0)
    with pytest.raises(RefrigerationDiagError):
        classify_pipe_orientation(5.0, 6.0)
    with pytest.raises(RefrigerationDiagError):
        classify_pipe_orientation(math.nan, 0.0)
    with pytest.raises(RefrigerationDiagError):
        classify_pipe_orientation(True, 0.0)  # type: ignore[arg-type]


def test_delta_t_sat_r134a_r407c_supercritical_and_secondary() -> None:
    res_r134a = evaluate_saturation_and_subcooling_si(
        fluid_name="R134a",
        zone=PipelineZone.SUCTION,
        p_in_pa=3.0e5,
        p_out_pa=2.85e5,
        delta_p_friction_pa=0.15e5,
    )
    assert res_r134a.delta_t_sat_tot_k is not None
    assert res_r134a.delta_t_sat_tot_k > 1.0
    assert res_r134a.is_delta_t_sat_ok is False
    assert any(issue.code == "DELTA_T_SAT_EXCEEDED" for issue in res_r134a.issues)

    r407c_dew = evaluate_saturation_and_subcooling_si(
        fluid_name="R407C",
        zone=PipelineZone.SUCTION,
        p_in_pa=4.5e5,
        p_out_pa=4.3e5,
        delta_p_friction_pa=0.2e5,
    )
    r407c_bub = evaluate_saturation_and_subcooling_si(
        fluid_name="R407C",
        zone=PipelineZone.LIQUID,
        p_in_pa=4.5e5,
        p_out_pa=4.3e5,
        delta_p_friction_pa=0.2e5,
    )
    assert r407c_dew.t_sat_in_k is not None and r407c_bub.t_sat_in_k is not None
    assert r407c_dew.t_sat_in_k > r407c_bub.t_sat_in_k + 3.0

    # Odzysk hydrostatyczny (p_out > p_in) daje ujemne dT_sat_tot
    recovery = evaluate_saturation_and_subcooling_si(
        fluid_name="R134a",
        zone=PipelineZone.LIQUID,
        p_in_pa=10.0e5,
        p_out_pa=10.8e5,
        delta_p_friction_pa=0.05e5,
    )
    assert recovery.delta_t_sat_tot_k is not None and recovery.delta_t_sat_tot_k < 0.0
    assert recovery.delta_t_sat_friction_k is not None and recovery.delta_t_sat_friction_k > 0.0
    assert recovery.is_delta_t_sat_ok is True

    # Nadkrytyczny R744 (p_crit ~ 73.77 bar)
    supercrit = evaluate_saturation_and_subcooling_si(
        fluid_name="R744",
        zone=PipelineZone.DISCHARGE,
        p_in_pa=95.0e5,
        p_out_pa=92.0e5,
        delta_p_friction_pa=3.0e5,
    )
    assert supercrit.delta_t_sat_tot_k is None
    assert supercrit.is_delta_t_sat_ok is True
    assert supercrit.issues == ()

    # Nośnik pośredni
    sec = evaluate_saturation_and_subcooling_si(
        fluid_name=None,
        zone=PipelineZone.SECONDARY_FLUID,
        p_in_pa=3.0e5,
        p_out_pa=2.5e5,
        delta_p_friction_pa=0.5e5,
    )
    assert sec.fluid is None
    assert sec.is_delta_t_sat_ok is True
    assert sec.is_subcooling_ok is True


def test_liquid_subcooling_ok_low_margin_and_flash_gas() -> None:
    p_in = 12.0e5
    state_ok = state_from_p_subcooling_si("R134a", p_in, 6.0)
    res_ok = evaluate_saturation_and_subcooling_si(
        fluid_name="R134a",
        zone=PipelineZone.LIQUID,
        p_in_pa=p_in,
        p_out_pa=11.8e5,
        delta_p_friction_pa=0.05e5,
        enthalpy_j_kg=state_ok.h_j_kg,
    )
    assert res_ok.has_flash_gas is False
    assert res_ok.is_subcooling_ok is True
    assert res_ok.subcooling_out_k is not None and res_ok.subcooling_out_k > 2.0
    assert res_ok.missing_subcooling_k == 0.0

    # Niski zapas dochłodzenia (0 < sc < 2 K) -> WARNING
    state_low = state_from_p_subcooling_si("R134a", p_in, 1.5)
    res_low = evaluate_saturation_and_subcooling_si(
        fluid_name="R134a",
        zone=PipelineZone.LIQUID,
        p_in_pa=p_in,
        p_out_pa=11.9e5,
        delta_p_friction_pa=0.05e5,
        enthalpy_j_kg=state_low.h_j_kg,
    )
    assert res_low.has_flash_gas is False
    assert res_low.is_subcooling_ok is False
    assert any(
        i.code == "LOW_SUBCOOLING_MARGIN" and i.severity == ValidationSeverity.WARNING
        for i in res_low.issues
    )

    # Przekroczenie progu p_out <= p_flash -> FLASH_GAS_DETECTED (ERROR)
    res_flash = evaluate_saturation_and_subcooling_si(
        fluid_name="R134a",
        zone=PipelineZone.LIQUID,
        p_in_pa=p_in,
        p_out_pa=9.5e5,
        delta_p_friction_pa=0.1e5,
        enthalpy_j_kg=state_low.h_j_kg,
    )
    assert res_flash.has_flash_gas is True
    assert res_flash.is_subcooling_ok is False
    assert res_flash.missing_subcooling_k is not None and res_flash.missing_subcooling_k > 0.0
    assert any(
        i.code == "FLASH_GAS_DETECTED" and i.severity == ValidationSeverity.ERROR
        for i in res_flash.issues
    )


def test_velocity_and_oil_return_riser_horizontal_part_load_dense_and_idle() -> None:
    riser = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=0.032,
        length_m=5.0,
        elevation_change_m=5.0,
        rho_kg_m3=15.0,
        v_min_nominal_m_s=7.0,
        v_max_nominal_m_s=7.5,
        fluid_name="R134a",
        min_load_fraction=0.35,
        mass_flow_kg_s=0.08,
    )
    horiz = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=0.032,
        length_m=5.0,
        elevation_change_m=0.0,
        rho_kg_m3=15.0,
        v_min_nominal_m_s=7.0,
        v_max_nominal_m_s=7.5,
        fluid_name="R134a",
        min_load_fraction=0.35,
        mass_flow_kg_s=0.08,
    )
    assert riser.orientation == PipeOrientation.RISER
    assert horiz.orientation == PipeOrientation.HORIZONTAL_OR_DOWN
    assert riser.v_min_oil_m_s is not None and horiz.v_min_oil_m_s is not None
    assert riser.v_min_oil_m_s > horiz.v_min_oil_m_s
    assert riser.is_oil_return_nominal_ok is True
    assert riser.is_oil_return_part_load_ok is False
    assert any(i.code == "OIL_RETURN_PART_LOAD_FAILED" for i in riser.issues)

    # Gęstość >= gęstości oleju -> próg podłogowy 1.0 m/s
    dense = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.DISCHARGE,
        inner_diameter_m=0.025,
        length_m=4.0,
        elevation_change_m=4.0,
        rho_kg_m3=DEFAULT_OIL_DENSITY_KG_M3 + 20.0,
        v_min_nominal_m_s=1.2,
        v_max_nominal_m_s=1.3,
        fluid_name="R744",
    )
    assert dense.v_min_oil_m_s == MIN_OIL_VELOCITY_FLOOR_M_S
    assert dense.wallis_jg_star_nominal is None
    assert dense.is_oil_return_nominal_ok is True

    # Spoczynek (mass_flow_kg_s = 0.0) -> brak alarmu powrotu oleju
    idle = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=0.032,
        length_m=5.0,
        elevation_change_m=5.0,
        rho_kg_m3=15.0,
        v_min_nominal_m_s=0.0,
        v_max_nominal_m_s=0.0,
        fluid_name="R134a",
        mass_flow_kg_s=0.0,
    )
    assert idle.oil_return_checked is False
    assert idle.is_oil_return_nominal_ok is True
    assert idle.is_oil_return_part_load_ok is True
    assert idle.issues == ()


def test_evaluate_pipe_segment_diagnostics_integration_with_segment_result() -> None:
    p_in = 3.2e5
    p_out = 3.12e5
    sat_in = saturation_from_pressure_si("R134a", p_in)
    state_in = state_from_ph_si("R134a", p_in, sat_in.h_vap_j_kg + 8_000.0)
    state_out = state_from_ph_si("R134a", p_out, sat_in.h_vap_j_kg + 8_000.0)

    d_w = 0.026
    area = 0.25 * math.pi * d_w**2
    m_dot = 0.06
    inlet_node = SimpleNamespace(
        p_abs_pa=p_in,
        rho_kg_m3=state_in.rho_kg_m3,
        h_j_kg=state_in.h_j_kg,
        velocity_m_s=m_dot / (state_in.rho_kg_m3 * area),
    )
    outlet_node = SimpleNamespace(
        p_abs_pa=p_out,
        rho_kg_m3=state_out.rho_kg_m3,
        h_j_kg=state_out.h_j_kg,
        velocity_m_s=m_dot / (state_out.rho_kg_m3 * area),
    )
    seg_result = PipeSegmentRunResultSI(
        fluid_label="R134a",
        is_compressible=True,
        direction="forward",
        num_segments=5,
        mass_flow_kg_s=m_dot,
        inlet=inlet_node,
        outlet=outlet_node,
        v_max_m_s=max(inlet_node.velocity_m_s, outlet_node.velocity_m_s),
        mach_max=0.05,
        friction_factor_mean=0.02,
        zeta_total=1.5,
        delta_p_lin_pa=6_000.0,
        delta_p_loc_pa=2_000.0,
        delta_p_friction_pa=8_000.0,
        delta_p_stat_pa=0.0,
        delta_p_acc_pa=0.0,
        delta_p_tot_pa=8_000.0,
        unit_friction_drop_pa_m=1_600.0,
        warnings=(),
    )

    diag = evaluate_pipe_segment_diagnostics_si(
        result=seg_result,
        zone=PipelineZone.SUCTION,
        inner_diameter_m=d_w,
        length_m=5.0,
        elevation_change_m=2.0,
        min_load_fraction=0.5,
    )
    assert diag.zone == PipelineZone.SUCTION
    assert diag.saturation_diag.is_delta_t_sat_ok is True
    assert diag.velocity_oil_diag.orientation == PipeOrientation.RISER
    assert diag.velocity_oil_diag.is_oil_return_nominal_ok is True
    assert diag.is_all_ok is (
        diag.saturation_diag.is_delta_t_sat_ok
        and diag.saturation_diag.is_subcooling_ok
        and diag.velocity_oil_diag.is_max_velocity_ok
        and diag.velocity_oil_diag.is_oil_return_nominal_ok
        and diag.velocity_oil_diag.is_oil_return_part_load_ok
    )


@settings(max_examples=25, deadline=None)
@given(
    p_pa=st.floats(min_value=3.0e5, max_value=18.0e5, allow_nan=False, allow_infinity=False),
    subcooling_k=st.floats(min_value=1.0, max_value=12.0, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_flash_pressure_invariant_r134a(p_pa: float, subcooling_k: float) -> None:
    state = state_from_p_subcooling_si("R134a", p_pa, subcooling_k)
    p_flash = compute_flash_pressure_si("R134a", state.h_j_kg)
    assert p_flash < p_pa
    sat_flash = saturation_from_pressure_si("R134a", p_flash)
    assert sat_flash.h_liq_j_kg == pytest.approx(state.h_j_kg, rel=1e-4)


@settings(max_examples=25, deadline=None)
@given(
    p_in=st.floats(min_value=3.0e5, max_value=15.0e5, allow_nan=False, allow_infinity=False),
    frac1=st.floats(min_value=0.01, max_value=0.10, allow_nan=False, allow_infinity=False),
    frac2=st.floats(min_value=0.12, max_value=0.24, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_delta_t_sat_monotonicity_r407c(
    p_in: float, frac1: float, frac2: float
) -> None:
    dp1 = frac1 * p_in
    dp2 = frac2 * p_in
    res1 = evaluate_saturation_and_subcooling_si(
        fluid_name="R407C",
        zone=PipelineZone.SUCTION,
        p_in_pa=p_in,
        p_out_pa=p_in - dp1,
        delta_p_friction_pa=dp1,
    )
    res2 = evaluate_saturation_and_subcooling_si(
        fluid_name="R407C",
        zone=PipelineZone.SUCTION,
        p_in_pa=p_in,
        p_out_pa=p_in - dp2,
        delta_p_friction_pa=dp2,
    )
    assert res1.delta_t_sat_tot_k is not None and res2.delta_t_sat_tot_k is not None
    assert 0.0 < res1.delta_t_sat_tot_k < res2.delta_t_sat_tot_k


@settings(max_examples=25, deadline=None)
@given(
    d_w=st.floats(min_value=0.008, max_value=0.14, allow_nan=False, allow_infinity=False),
    delta_d=st.floats(min_value=0.001, max_value=0.01, allow_nan=False, allow_infinity=False),
    rho=st.floats(min_value=1.0, max_value=400.0, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_wallis_oil_return_invariant(d_w: float, delta_d: float, rho: float) -> None:
    riser_1 = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=d_w,
        length_m=5.0,
        elevation_change_m=5.0,
        rho_kg_m3=rho,
        v_min_nominal_m_s=10.0,
        v_max_nominal_m_s=10.0,
        fluid_name="R134a",
    )
    riser_2 = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=d_w + delta_d,
        length_m=5.0,
        elevation_change_m=5.0,
        rho_kg_m3=rho,
        v_min_nominal_m_s=10.0,
        v_max_nominal_m_s=10.0,
        fluid_name="R134a",
    )
    horiz_1 = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=d_w,
        length_m=5.0,
        elevation_change_m=0.0,
        rho_kg_m3=rho,
        v_min_nominal_m_s=10.0,
        v_max_nominal_m_s=10.0,
        fluid_name="R134a",
    )
    horiz_2 = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=d_w + delta_d,
        length_m=5.0,
        elevation_change_m=0.0,
        rho_kg_m3=rho,
        v_min_nominal_m_s=10.0,
        v_max_nominal_m_s=10.0,
        fluid_name="R134a",
    )
    assert riser_1.v_min_oil_m_s is not None and riser_2.v_min_oil_m_s is not None
    assert horiz_1.v_min_oil_m_s is not None and horiz_2.v_min_oil_m_s is not None

    assert riser_2.v_min_oil_m_s >= riser_1.v_min_oil_m_s
    assert horiz_2.v_min_oil_m_s >= horiz_1.v_min_oil_m_s
    if riser_1.v_min_oil_m_s >= MIN_OIL_VELOCITY_FLOOR_M_S:
        assert riser_1.v_min_oil_m_s >= horiz_1.v_min_oil_m_s