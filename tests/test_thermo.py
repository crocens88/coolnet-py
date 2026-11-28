"""Testy jednostkowe modulu termodynamiki czynnikow (Zadanie M1.3)."""

import math

import pytest

from coolnet.core.thermo import (
    ExpectedPhase,
    PhaseRegion,
    SaturationReference,
    ThermoError,
    clear_thermo_cache,
    resolve_fluid,
    saturation_from_pressure_si,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_thermo_cache()


def test_resolve_fluids_aliases_and_zeotropic_classification() -> None:
    r134a = resolve_fluid("R134a")
    assert r134a.canonical_name == "R134a"
    assert not r134a.is_zeotropic
    assert r134a.glide_test_k == pytest.approx(0.0, abs=1e-6)
    assert r134a.has_viscosity

    co2 = resolve_fluid("CO2")
    assert co2.canonical_name == "R744"
    assert not co2.is_zeotropic

    nh3 = resolve_fluid("NH3")
    assert nh3.canonical_name == "R717"
    assert not nh3.is_zeotropic

    r290 = resolve_fluid("R-290")
    assert r290.canonical_name == "R290"
    assert not r290.is_zeotropic

    r407c = resolve_fluid("R407C")
    assert r407c.canonical_name == "R407C"
    assert r407c.is_zeotropic
    assert r407c.glide_test_k > 4.0

    with pytest.raises(ThermoError):
        resolve_fluid("NIEISTNIEJACY_CZYNNIK_XYZ")


def test_r407c_saturation_dew_bubble_midpoint_differences() -> None:
    t_target = 273.15
    sat_dew = saturation_from_temperature_si("R407C", t_target, SaturationReference.DEW)
    sat_mid = saturation_from_temperature_si("R407C", t_target, SaturationReference.MIDPOINT)
    sat_bub = saturation_from_temperature_si("R407C", t_target, SaturationReference.BUBBLE)

    assert sat_dew.t_dew_k == pytest.approx(t_target, abs=1e-3)
    assert sat_bub.t_bubble_k == pytest.approx(t_target, abs=1e-3)
    assert 0.5 * (sat_mid.t_bubble_k + sat_mid.t_dew_k) == pytest.approx(t_target, abs=1e-3)
    assert sat_dew.p_sat_pa < sat_mid.p_sat_pa < sat_bub.p_sat_pa
    assert sat_dew.glide_k > 4.0
    assert sat_dew.h_vap_latent_j_kg > 0.0


def test_supercritical_co2_detection() -> None:
    sat_sc = saturation_from_pressure_si("CO2", 9_000_000.0)
    assert sat_sc.is_supercritical
    assert sat_sc.glide_k == 0.0
    assert sat_sc.h_vap_latent_j_kg == 0.0
    assert sat_sc.surface_tension_n_m is None

    state_sc = state_from_pt_si("CO2", 9_000_000.0, 315.0)
    assert state_sc.phase == PhaseRegion.SUPERCRITICAL
    assert state_sc.quality is None
    assert state_sc.rho_kg_m3 > 100.0

    with pytest.raises(ThermoError):
        state_from_p_superheat_si("CO2", 9_000_000.0, 5.0)


def test_saturation_guard_band_002k() -> None:
    sat = saturation_from_pressure_si("R134a", 300_000.0)
    t_near = sat.t_dew_k + 0.005

    with pytest.raises(ThermoError):
        state_from_pt_si("R134a", 300_000.0, t_near)

    vap = state_from_pt_si("R134a", 300_000.0, t_near, expected_phase=ExpectedPhase.VAPOR)
    assert vap.phase == PhaseRegion.SUPERHEATED_VAPOR
    assert vap.t_k == pytest.approx(sat.t_dew_k + 0.02, abs=1e-9)
    assert len(vap.warnings) == 1

    liq = state_from_pt_si("R134a", 300_000.0, t_near, expected_phase=ExpectedPhase.LIQUID)
    assert liq.phase == PhaseRegion.SUBCOOLED_LIQUID
    assert liq.t_k == pytest.approx(sat.t_dew_k - 0.02, abs=1e-9)
    assert len(liq.warnings) == 1


def test_superheat_subcooling_and_ph_two_phase() -> None:
    p_pa = 400_000.0
    sat_v = state_from_p_superheat_si("R134a", p_pa, 0.0)
    assert sat_v.phase == PhaseRegion.SATURATED_VAPOR
    assert sat_v.quality == 1.0

    sh_v = state_from_p_superheat_si("R134a", p_pa, 8.0)
    assert sh_v.phase == PhaseRegion.SUPERHEATED_VAPOR
    assert sh_v.quality is None

    sat_l = state_from_p_subcooling_si("R134a", p_pa, 0.0)
    assert sat_l.phase == PhaseRegion.SATURATED_LIQUID
    assert sat_l.quality == 0.0

    sc_l = state_from_p_subcooling_si("R134a", p_pa, 5.0)
    assert sc_l.phase == PhaseRegion.SUBCOOLED_LIQUID
    assert sc_l.quality is None

    h_mid = 0.5 * (sat_l.h_j_kg + sat_v.h_j_kg)
    two_phase = state_from_ph_si("R134a", p_pa, h_mid)
    assert two_phase.phase == PhaseRegion.TWO_PHASE
    assert two_phase.quality == pytest.approx(0.5, abs=1e-3)


def test_cache_and_invalid_numeric_inputs() -> None:
    s1 = state_from_pt_si("R717", 500_000.0, 300.0)
    s2 = state_from_pt_si("R717", 500_000.01, 300.00001)
    assert s1 is s2

    clear_thermo_cache()
    s3 = state_from_pt_si("R717", 500_000.0, 300.0)
    assert s3 is not s1
    assert s3 == s1

    for bad in (math.nan, math.inf, -math.inf, True, False):
        with pytest.raises(ThermoError):
            saturation_from_pressure_si("R134a", bad)
        with pytest.raises(ThermoError):
            state_from_pt_si("R134a", 300_000.0, bad)
        with pytest.raises(ThermoError):
            state_from_ph_si("R134a", 300_000.0, bad)