from __future__ import annotations

import math

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.core.thermal_insulation import (
    AMBIENT_TEMP_MAX_K,
    AMBIENT_TEMP_MIN_K,
    STANDARD_INSULATION_THICKNESSES_M,
    PipeInsulationInputSI,
    ThermalInsulationError,
    compute_dew_point_temp_si,
    compute_external_convection_h_si,
    evaluate_pipe_insulation_si,
    get_insulation_presets_si,
    select_min_anti_sweat_thickness_si,
)
from coolnet.core.validation import TEMP_MAX_K, TEMP_MIN_K, ValidationSeverity


def test_presets_cover_required_materials() -> None:
    presets = get_insulation_presets_si()
    assert len(presets) >= 4
    lambdas = {round(p.thermal_conductivity_w_m_k, 3) for p in presets}
    assert {0.036, 0.024, 0.040, 0.042}.issubset(lambdas)
    for preset in presets:
        assert preset.name_ascii_pl.isascii()
        assert preset.min_temp_k < preset.max_temp_k


def test_suction_line_minus_10c_hall_25c_rh_60() -> None:
    spec = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        length_m=10.0,
        fluid_temp_k=263.15,
        ambient_temp_k=298.15,
        relative_humidity=0.60,
        thickness_m=0.0,
        air_velocity_m_s=0.0,
    )
    res_bare = evaluate_pipe_insulation_si(spec)
    assert res_bare.h_ext_w_m2_k == pytest.approx(8.5)
    assert res_bare.dew_point_temp_k == pytest.approx(289.8477, abs=0.05)
    assert res_bare.ambient_heat_w > 0.0
    assert res_bare.is_condensing is True
    assert res_bare.is_dew_margin_ok is False
    assert any(
        w.code == "SURFACE_CONDENSATION" and w.severity == ValidationSeverity.WARNING
        for w in res_bare.warnings
    )

    res_ins = evaluate_pipe_insulation_si(
        PipeInsulationInputSI(
            outer_diameter_m=0.028,
            length_m=10.0,
            fluid_temp_k=263.15,
            ambient_temp_k=298.15,
            relative_humidity=0.60,
            thickness_m=0.019,
            air_velocity_m_s=0.0,
        )
    )
    assert res_ins.is_condensing is False
    assert res_ins.is_dew_margin_ok is True
    assert res_ins.warnings == ()
    assert res_ins.ambient_heat_w < res_bare.ambient_heat_w


def test_hot_gas_line_plus_85c_loses_heat_no_condensation() -> None:
    spec = PipeInsulationInputSI(
        outer_diameter_m=0.022,
        length_m=5.0,
        fluid_temp_k=358.15,
        ambient_temp_k=298.15,
        relative_humidity=0.90,
        thickness_m=0.0,
    )
    res = evaluate_pipe_insulation_si(spec)
    assert res.linear_heat_flux_w_m < 0.0
    assert res.ambient_heat_w < 0.0
    assert res.surface_temp_k > spec.ambient_temp_k
    assert res.is_condensing is False
    assert res.is_dew_margin_ok is True
    assert res.warnings == ()

    selected, sel_res = select_min_anti_sweat_thickness_si(spec)
    assert selected == 0.0
    assert sel_res.is_dew_margin_ok is True


def test_select_min_anti_sweat_thickness_19mm_and_25mm() -> None:
    spec_19 = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        length_m=10.0,
        fluid_temp_k=263.15,
        ambient_temp_k=298.15,
        relative_humidity=0.70,
        air_velocity_m_s=0.0,
    )
    thick_19, res_19 = select_min_anti_sweat_thickness_si(spec_19)
    assert thick_19 == 0.019
    assert res_19.is_dew_margin_ok is True

    spec_25 = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        length_m=10.0,
        fluid_temp_k=248.15,
        ambient_temp_k=298.15,
        relative_humidity=0.70,
        air_velocity_m_s=0.0,
    )
    thick_25, res_25 = select_min_anti_sweat_thickness_si(spec_25)
    assert thick_25 == 0.025
    assert res_25.is_dew_margin_ok is True


def test_select_infeasible_rh_99_returns_none_with_warning() -> None:
    spec = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        length_m=10.0,
        fluid_temp_k=263.15,
        ambient_temp_k=298.15,
        relative_humidity=0.99,
        dew_point_margin_k=0.5,
    )
    thick, res = select_min_anti_sweat_thickness_si(spec)
    assert thick is None
    assert res.insulated_outer_diameter_m == pytest.approx(
        0.028 + 2.0 * max(STANDARD_INSULATION_THICKNESSES_M)
    )
    assert any(w.code == "ANTI_SWEAT_INFEASIBLE" for w in res.warnings)


def test_dew_margin_too_low_warning_without_condensation() -> None:
    spec = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        length_m=1.0,
        fluid_temp_k=263.15,
        ambient_temp_k=298.15,
        relative_humidity=0.60,
        thickness_m=0.013,
        dew_point_margin_k=2.0,
    )
    res = evaluate_pipe_insulation_si(spec)
    assert res.is_condensing is False
    assert res.is_dew_margin_ok is False
    assert [w.code for w in res.warnings] == ["DEW_MARGIN_TOO_LOW"]


def test_pipe_wall_resistance_and_h_override() -> None:
    spec = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        inner_diameter_m=0.025,
        pipe_wall_conductivity_w_m_k=15.0,
        length_m=2.0,
        fluid_temp_k=268.15,
        ambient_temp_k=298.15,
        thickness_m=0.019,
        h_ext_override_w_m2_k=12.0,
    )
    res = evaluate_pipe_insulation_si(spec)
    assert res.h_ext_w_m2_k == pytest.approx(12.0)
    expected_r_wall = math.log(0.028 / 0.025) / (2.0 * math.pi * 15.0)
    assert res.r_wall_m_k_w == pytest.approx(expected_r_wall)
    assert res.r_total_m_k_w == pytest.approx(
        res.r_wall_m_k_w + res.r_insulation_m_k_w + res.r_ext_m_k_w
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"relative_humidity": 60.0},
        {"relative_humidity": 0.0},
        {"relative_humidity": True},
        {"outer_diameter_m": math.nan},
        {"length_m": math.inf},
        {"thickness_m": False},
        {"air_velocity_m_s": -0.1},
        {"h_ext_override_w_m2_k": 0.0},
        {"pipe_wall_conductivity_w_m_k": 15.0},
        {"inner_diameter_m": 0.030, "pipe_wall_conductivity_w_m_k": 15.0},
    ],
)
def test_validation_rejects_invalid_inputs(kwargs: dict[str, object]) -> None:
    base: dict[str, object] = {
        "outer_diameter_m": 0.028,
        "length_m": 10.0,
        "fluid_temp_k": 263.15,
    }
    base.update(kwargs)
    with pytest.raises(ThermalInsulationError):
        evaluate_pipe_insulation_si(PipeInsulationInputSI(**base))  # type: ignore[arg-type]


def test_validation_functions_and_candidates() -> None:
    with pytest.raises(ThermalInsulationError):
        compute_dew_point_temp_si(298.15, True)
    with pytest.raises(ThermalInsulationError):
        compute_external_convection_h_si(math.nan)
    spec = PipeInsulationInputSI(outer_diameter_m=0.028, length_m=1.0, fluid_temp_k=263.15)
    with pytest.raises(ThermalInsulationError):
        select_min_anti_sweat_thickness_si(spec, candidates_m=())
    with pytest.raises(ThermalInsulationError):
        select_min_anti_sweat_thickness_si(spec, candidates_m=(0.019, math.nan))


def _flt(lo: float, hi: float) -> st.SearchStrategy[float]:
    return st.floats(min_value=lo, max_value=hi, allow_nan=False, allow_infinity=False)


@settings(max_examples=80, deadline=None)
@given(
    t1=_flt(AMBIENT_TEMP_MIN_K, AMBIENT_TEMP_MAX_K - 0.1),
    dt=_flt(0.05, 10.0),
    rh1=_flt(0.05, 0.95),
    drh=_flt(0.01, 0.05),
)
def test_prop_dew_point_identity_and_monotonicity(
    t1: float, dt: float, rh1: float, drh: float
) -> None:
    t2 = min(t1 + dt, AMBIENT_TEMP_MAX_K)
    rh2 = min(rh1 + drh, 1.0)
    assert abs(compute_dew_point_temp_si(t1, 1.0) - t1) < 1e-9
    assert compute_dew_point_temp_si(t1, rh2) > compute_dew_point_temp_si(t1, rh1)
    assert compute_dew_point_temp_si(t2, rh1) > compute_dew_point_temp_si(t1, rh1)


@settings(max_examples=80, deadline=None)
@given(
    d_out=_flt(0.005, 1.0),
    length=_flt(0.1, 500.0),
    t_fluid=_flt(TEMP_MIN_K, TEMP_MAX_K),
    t_amb=_flt(AMBIENT_TEMP_MIN_K, AMBIENT_TEMP_MAX_K),
    thickness=_flt(0.0, 0.2),
    v_air=_flt(0.0, 20.0),
)
def test_prop_surface_temp_within_bounds(
    d_out: float, length: float, t_fluid: float, t_amb: float, thickness: float, v_air: float
) -> None:
    res = evaluate_pipe_insulation_si(
        PipeInsulationInputSI(
            outer_diameter_m=d_out,
            length_m=length,
            fluid_temp_k=t_fluid,
            ambient_temp_k=t_amb,
            thickness_m=thickness,
            air_velocity_m_s=v_air,
        )
    )
    assert min(t_fluid, t_amb) - 1e-9 <= res.surface_temp_k <= max(t_fluid, t_amb) + 1e-9


@settings(max_examples=80, deadline=None)
@given(
    d_out=_flt(0.015, 1.0),
    t_fluid=_flt(200.0, 400.0),
    t_amb=_flt(AMBIENT_TEMP_MIN_K, AMBIENT_TEMP_MAX_K),
    k_ins=_flt(0.015, 0.050),
    thick1=_flt(0.0, 0.15),
    d_thick=_flt(0.005, 0.10),
    v_air=_flt(0.0, 20.0),
)
def test_prop_thicker_insulation_reduces_flux_and_approaches_ambient(
    d_out: float,
    t_fluid: float,
    t_amb: float,
    k_ins: float,
    thick1: float,
    d_thick: float,
    v_air: float,
) -> None:
    base = PipeInsulationInputSI(
        outer_diameter_m=d_out,
        length_m=1.0,
        fluid_temp_k=t_fluid,
        ambient_temp_k=t_amb,
        conductivity_w_m_k=k_ins,
        thickness_m=thick1,
        air_velocity_m_s=v_air,
    )
    res1 = evaluate_pipe_insulation_si(base)
    res2 = evaluate_pipe_insulation_si(
        PipeInsulationInputSI(
            outer_diameter_m=d_out,
            length_m=1.0,
            fluid_temp_k=t_fluid,
            ambient_temp_k=t_amb,
            conductivity_w_m_k=k_ins,
            thickness_m=thick1 + d_thick,
            air_velocity_m_s=v_air,
        )
    )
    assert abs(res2.linear_heat_flux_w_m) <= abs(res1.linear_heat_flux_w_m) + 1e-12
    assert abs(res2.surface_temp_k - t_amb) <= abs(res1.surface_temp_k - t_amb) + 1e-12


@settings(max_examples=80, deadline=None)
@given(
    d_out=_flt(0.01, 0.5),
    length=_flt(0.5, 100.0),
    scale=_flt(0.1, 20.0),
    t_fluid=_flt(220.0, 380.0),
    thickness=_flt(0.0, 0.1),
)
def test_prop_ambient_heat_scales_linearly_with_length(
    d_out: float, length: float, scale: float, t_fluid: float, thickness: float
) -> None:
    res1 = evaluate_pipe_insulation_si(
        PipeInsulationInputSI(
            outer_diameter_m=d_out, length_m=length, fluid_temp_k=t_fluid, thickness_m=thickness
        )
    )
    res2 = evaluate_pipe_insulation_si(
        PipeInsulationInputSI(
            outer_diameter_m=d_out,
            length_m=length * scale,
            fluid_temp_k=t_fluid,
            thickness_m=thickness,
        )
    )
    assert res2.ambient_heat_w == pytest.approx(res1.ambient_heat_w * scale, rel=1e-9, abs=1e-9)