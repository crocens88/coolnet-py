"""Unit and property-based tests for coolnet.core.cycle_balance."""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.cycle_balance import (
    CycleBalanceError,
    CycleBalanceInputSI,
    CycleMode,
    solve_cycle_balance_si,
)
from coolnet.core.thermo import PhaseRegion, SaturationReference, resolve_fluid
from coolnet.core.validation import ValidationSeverity


def test_subcritical_dx_r134a_nominal_point() -> None:
    req = CycleBalanceInputSI(
        fluid_name="R134a",
        cooling_capacity_w=10_000.0,
        mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=263.15,
        t_cond_sat_k=318.15,
        subcooling_k=3.0,
        useful_superheat_k=5.0,
        line_superheat_k=7.0,
    )
    res = solve_cycle_balance_si(req)

    assert res.mode is CycleMode.SUBCRITICAL_DX
    assert res.high_side_state is not None
    assert res.suction_line_end_state is not None
    assert res.p_high_pa is not None
    assert res.p_high_pa > res.p_evap_pa
    assert res.h_evap_in_j_kg == pytest.approx(res.high_side_state.h_j_kg, rel=1e-12)
    assert 0.0 < res.evap_inlet_quality < 1.0
    assert res.evap_outlet_quality is None
    assert res.evap_outlet_state.t_k == pytest.approx(268.15, abs=0.05)
    assert res.suction_line_end_state.t_k == pytest.approx(275.15, abs=0.05)
    assert res.specific_refrigeration_effect_j_kg == pytest.approx(
        res.h_evap_out_j_kg - res.h_evap_in_j_kg,
        rel=1e-12,
    )
    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        10_000.0,
        rel=1e-9,
    )
    assert res.evaporated_mass_flow_kg_s == res.mass_flow_kg_s
    assert all(w.code != "ZERO_SUBCOOLING" for w in res.warnings)


def test_subcritical_dx_zero_subcooling_warning_and_saturated_outlet() -> None:
    req = CycleBalanceInputSI(
        fluid_name="R134a",
        cooling_capacity_w=5_000.0,
        mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=268.15,
        t_cond_sat_k=313.15,
        subcooling_k=0.0,
        useful_superheat_k=0.0,
    )
    res = solve_cycle_balance_si(req)

    assert res.evap_outlet_quality == 1.0
    zero_sc_warnings = [w for w in res.warnings if w.code == "ZERO_SUBCOOLING"]
    assert len(zero_sc_warnings) == 1
    assert zero_sc_warnings[0].field == "subcooling_k"
    assert zero_sc_warnings[0].severity is ValidationSeverity.WARNING


def test_subcritical_dx_zeotropic_blend_r407c() -> None:
    req = CycleBalanceInputSI(
        fluid_name="R407C",
        cooling_capacity_w=12_000.0,
        mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=268.15,
        evap_sat_ref=SaturationReference.DEW,
        t_cond_sat_k=318.15,
        cond_sat_ref=SaturationReference.BUBBLE,
        subcooling_k=4.0,
        useful_superheat_k=6.0,
    )
    res = solve_cycle_balance_si(req)

    assert res.evap_saturation.glide_k > 0.5
    assert 0.0 < res.evap_inlet_quality < 1.0
    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        12_000.0,
        rel=1e-9,
    )


def test_subcritical_dx_explicit_t_liquid_matches_subcooling() -> None:
    res_sc = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=8_000.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=263.15,
            t_cond_sat_k=318.15,
            subcooling_k=5.0,
            useful_superheat_k=5.0,
        )
    )
    res_tliq = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=8_000.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=263.15,
            t_cond_sat_k=318.15,
            t_liquid_k=313.15,
            useful_superheat_k=5.0,
        )
    )

    assert res_tliq.h_evap_in_j_kg == pytest.approx(res_sc.h_evap_in_j_kg, rel=1e-6)
    assert res_tliq.mass_flow_kg_s == pytest.approx(res_sc.mass_flow_kg_s, rel=1e-6)


def test_transcritical_dx_r744_nominal_and_flash_vapor_rejection() -> None:
    res = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R744",
            cooling_capacity_w=25_000.0,
            mode=CycleMode.TRANSCRITICAL_DX,
            t_evap_sat_k=263.15,
            p_high_pa=90e5,
            t_liquid_k=308.15,
            useful_superheat_k=8.0,
        )
    )

    assert res.mode is CycleMode.TRANSCRITICAL_DX
    assert res.high_side_state is not None
    assert res.high_side_state.phase is PhaseRegion.SUPERCRITICAL
    assert 0.0 <= res.evap_inlet_quality < 1.0
    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        25_000.0,
        rel=1e-9,
    )

    with pytest.raises(CycleBalanceError):
        solve_cycle_balance_si(
            CycleBalanceInputSI(
                fluid_name="R744",
                cooling_capacity_w=25_000.0,
                mode=CycleMode.TRANSCRITICAL_DX,
                t_evap_sat_k=263.15,
                p_high_pa=90e5,
                t_liquid_k=450.0,
            )
        )


def test_pumped_recirculation_r717_nominal_and_boundary() -> None:
    res = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=50_000.0,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=248.15,
            recirculation_ratio=4.0,
        )
    )

    assert res.p_high_pa is None
    assert res.high_side_state is None
    assert res.suction_line_end_state is None
    assert res.evap_inlet_quality == 0.0
    assert res.evap_outlet_quality == pytest.approx(0.25, abs=1e-4)
    assert res.mass_flow_kg_s == pytest.approx(4.0 * res.evaporated_mass_flow_kg_s, rel=1e-9)
    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        50_000.0,
        rel=1e-9,
    )

    res_n1 = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=50_000.0,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=248.15,
            recirculation_ratio=1.0,
        )
    )
    assert res_n1.evap_outlet_quality == 1.0
    assert res_n1.mass_flow_kg_s == pytest.approx(res_n1.evaporated_mass_flow_kg_s, rel=1e-12)


def test_zero_cooling_capacity_returns_zero_mass_flow() -> None:
    res = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=0.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
            subcooling_k=2.0,
        )
    )
    assert res.mass_flow_kg_s == 0.0
    assert res.evaporated_mass_flow_kg_s == 0.0


def test_validation_rejects_invalid_states_and_field_combinations() -> None:
    meta_r134a = resolve_fluid("R134a")

    invalid_requests = [
        # Missing evap spec
        CycleBalanceInputSI(fluid_name="R134a", cooling_capacity_w=1000.0, t_cond_sat_k=313.15),
        # Both evap specs
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=1000.0,
            p_evap_pa=2e5,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
        ),
        # Evap pressure >= critical
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=1000.0,
            p_evap_pa=meta_r134a.p_crit_pa * 1.05,
            t_cond_sat_k=313.15,
        ),
        # High pressure <= evap pressure
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=1000.0,
            t_evap_sat_k=283.15,
            t_cond_sat_k=283.15,
        ),
        # Supercritical high side in SUBCRITICAL_DX
        CycleBalanceInputSI(
            fluid_name="R744",
            cooling_capacity_w=1000.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=263.15,
            p_high_pa=90e5,
        ),
        # Vapor before expansion device (t_liquid_k > T_bubble)
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=1000.0,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
            t_liquid_k=320.0,
        ),
        # Both subcooling_k and t_liquid_k
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=1000.0,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
            subcooling_k=2.0,
            t_liquid_k=311.15,
        ),
        # Forbidden fields in TRANSCRITICAL_DX
        CycleBalanceInputSI(
            fluid_name="R744",
            cooling_capacity_w=1000.0,
            mode=CycleMode.TRANSCRITICAL_DX,
            t_evap_sat_k=263.15,
            p_high_pa=90e5,
            t_liquid_k=308.15,
            subcooling_k=2.0,
        ),
        # Subcritical pressure in TRANSCRITICAL_DX
        CycleBalanceInputSI(
            fluid_name="R744",
            cooling_capacity_w=1000.0,
            mode=CycleMode.TRANSCRITICAL_DX,
            t_evap_sat_k=263.15,
            p_high_pa=60e5,
            t_liquid_k=290.15,
        ),
        # Forbidden fields in PUMPED_RECIRCULATION
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=1000.0,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=248.15,
            p_high_pa=10e5,
        ),
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=1000.0,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=248.15,
            useful_superheat_k=2.0,
        ),
        # Numeric validation: bool, NaN, inf, out-of-range
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=True,  # type: ignore[arg-type]
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
        ),
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=math.nan,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
        ),
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=math.inf,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
        ),
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=-1.0,
            t_evap_sat_k=263.15,
            t_cond_sat_k=313.15,
        ),
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=1000.0,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=248.15,
            recirculation_ratio=0.9,
        ),
    ]

    for req in invalid_requests:
        with pytest.raises(CycleBalanceError):
            solve_cycle_balance_si(req)


@settings(max_examples=25, deadline=None)
@given(
    q_w=st.floats(min_value=500.0, max_value=500_000.0, allow_nan=False, allow_infinity=False),
    t_evap_k=st.floats(min_value=243.15, max_value=283.15, allow_nan=False, allow_infinity=False),
    t_cond_k=st.floats(min_value=300.15, max_value=323.15, allow_nan=False, allow_infinity=False),
    sc_k=st.floats(min_value=0.0, max_value=10.0, allow_nan=False, allow_infinity=False),
    sh_useful_k=st.floats(min_value=0.0, max_value=15.0, allow_nan=False, allow_infinity=False),
    sh_line_k=st.floats(min_value=0.0, max_value=15.0, allow_nan=False, allow_infinity=False),
)
def test_property_subcritical_dx_energy_conservation_and_line_superheat_invariance(
    q_w: float,
    t_evap_k: float,
    t_cond_k: float,
    sc_k: float,
    sh_useful_k: float,
    sh_line_k: float,
) -> None:
    res = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=q_w,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=t_evap_k,
            t_cond_sat_k=t_cond_k,
            subcooling_k=sc_k,
            useful_superheat_k=sh_useful_k,
            line_superheat_k=sh_line_k,
        )
    )
    res_no_line_sh = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R134a",
            cooling_capacity_w=q_w,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=t_evap_k,
            t_cond_sat_k=t_cond_k,
            subcooling_k=sc_k,
            useful_superheat_k=sh_useful_k,
            line_superheat_k=0.0,
        )
    )

    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        q_w,
        rel=1e-9,
    )
    assert res.specific_refrigeration_effect_j_kg == pytest.approx(
        res_no_line_sh.specific_refrigeration_effect_j_kg,
        rel=1e-12,
    )
    assert res.mass_flow_kg_s == pytest.approx(res_no_line_sh.mass_flow_kg_s, rel=1e-12)


@settings(max_examples=25, deadline=None)
@given(
    t_evap_k=st.floats(min_value=243.15, max_value=278.15, allow_nan=False, allow_infinity=False),
    t_cond_k=st.floats(min_value=303.15, max_value=323.15, allow_nan=False, allow_infinity=False),
    sc_base_k=st.floats(min_value=0.0, max_value=6.0, allow_nan=False, allow_infinity=False),
    delta_sc_k=st.floats(min_value=1.0, max_value=8.0, allow_nan=False, allow_infinity=False),
)
def test_property_subcooling_monotonicity_r290(
    t_evap_k: float,
    t_cond_k: float,
    sc_base_k: float,
    delta_sc_k: float,
) -> None:
    res_base = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R290",
            cooling_capacity_w=15_000.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=t_evap_k,
            t_cond_sat_k=t_cond_k,
            subcooling_k=sc_base_k,
            useful_superheat_k=5.0,
        )
    )
    res_more = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R290",
            cooling_capacity_w=15_000.0,
            mode=CycleMode.SUBCRITICAL_DX,
            t_evap_sat_k=t_evap_k,
            t_cond_sat_k=t_cond_k,
            subcooling_k=sc_base_k + delta_sc_k,
            useful_superheat_k=5.0,
        )
    )

    assert res_more.specific_refrigeration_effect_j_kg > res_base.specific_refrigeration_effect_j_kg
    assert res_more.evap_inlet_quality < res_base.evap_inlet_quality
    assert res_more.mass_flow_kg_s < res_base.mass_flow_kg_s


@settings(max_examples=25, deadline=None)
@given(
    n_rec=st.floats(min_value=1.0, max_value=6.0, allow_nan=False, allow_infinity=False),
    t_evap_k=st.floats(min_value=233.15, max_value=273.15, allow_nan=False, allow_infinity=False),
)
def test_property_pumped_recirculation_r717(n_rec: float, t_evap_k: float) -> None:
    q_w = 40_000.0
    res = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R717",
            cooling_capacity_w=q_w,
            mode=CycleMode.PUMPED_RECIRCULATION,
            t_evap_sat_k=t_evap_k,
            subcooling_k=0.0,
            recirculation_ratio=n_rec,
        )
    )

    assert res.evap_outlet_quality == pytest.approx(1.0 / n_rec, abs=1e-4)
    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        q_w,
        rel=1e-9,
    )


@settings(max_examples=25, deadline=None)
@given(
    p_gc_pa=st.floats(min_value=80e5, max_value=120e5, allow_nan=False, allow_infinity=False),
    t_gc_out_k=st.floats(min_value=301.15, max_value=313.15, allow_nan=False, allow_infinity=False),
)
def test_property_transcritical_dx_r744(p_gc_pa: float, t_gc_out_k: float) -> None:
    q_w = 20_000.0
    res = solve_cycle_balance_si(
        CycleBalanceInputSI(
            fluid_name="R744",
            cooling_capacity_w=q_w,
            mode=CycleMode.TRANSCRITICAL_DX,
            t_evap_sat_k=263.15,
            p_high_pa=p_gc_pa,
            t_liquid_k=t_gc_out_k,
            useful_superheat_k=5.0,
        )
    )

    assert res.mass_flow_kg_s * res.specific_refrigeration_effect_j_kg == pytest.approx(
        q_w,
        rel=1e-9,
    )
    assert 0.0 <= res.evap_inlet_quality < 1.0