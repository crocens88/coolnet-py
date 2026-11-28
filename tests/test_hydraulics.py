from __future__ import annotations

import math

import pytest

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import FittingSnapshotSI, LossModelType
from coolnet.core.hydraulics import (
    RE_LAMINAR_MAX,
    RE_TURBULENT_MIN,
    AreaChangeSpecSI,
    FlowRegime,
    HydraulicsError,
    PressureChokingError,
    area_change_zeta_si,
    compute_kinematics_si,
    evaluate_elementary_segment_si,
    friction_factor_si,
)
from coolnet.core.validation import STANDARD_GRAVITY_M_S2


@pytest.mark.parametrize("mass_flow", [0.0, 1e-12])
def test_kinematics_rest_regime(mass_flow: float) -> None:
    res = compute_kinematics_si(
        mass_flow_kg_s=mass_flow,
        inner_diameter_m=0.02,
        rho_kg_m3=1000.0,
        mu_pa_s=1e-3,
    )
    assert res.regime is FlowRegime.REST
    assert res.mass_flow_kg_s == 0.0
    assert res.mass_flux_kg_m2_s == 0.0
    assert res.volume_flow_m3_s == 0.0
    assert res.velocity_m_s == 0.0
    assert res.dynamic_pressure_pa == 0.0
    assert res.reynolds == 0.0
    assert res.area_m2 == pytest.approx(math.pi * 0.02**2 / 4.0)


def test_kinematics_regimes_and_explicit_area() -> None:
    d_in = 0.01
    area = 1e-4
    mu = 1e-3
    rho = 1000.0

    # Re = (m_dot / area) * d_in / mu => m_dot = Re * mu * area / d_in
    m_lam = 1500.0 * mu * area / d_in
    kin_lam = compute_kinematics_si(m_lam, d_in, rho, mu, area_m2=area)
    assert kin_lam.regime is FlowRegime.LAMINAR
    assert kin_lam.area_m2 == pytest.approx(area)
    assert kin_lam.reynolds == pytest.approx(1500.0)
    assert kin_lam.velocity_m_s == pytest.approx(m_lam / (rho * area))
    assert kin_lam.dynamic_pressure_pa == pytest.approx(0.5 * rho * kin_lam.velocity_m_s**2)

    m_re2300 = RE_LAMINAR_MAX * mu * area / d_in
    kin_2300 = compute_kinematics_si(m_re2300, d_in, rho, mu, area_m2=area)
    assert kin_2300.regime is FlowRegime.LAMINAR

    m_trans = 3000.0 * mu * area / d_in
    kin_trans = compute_kinematics_si(m_trans, d_in, rho, mu, area_m2=area)
    assert kin_trans.regime is FlowRegime.TRANSITIONAL

    m_re4000 = RE_TURBULENT_MIN * mu * area / d_in
    kin_4000 = compute_kinematics_si(m_re4000, d_in, rho, mu, area_m2=area)
    assert kin_4000.regime is FlowRegime.TURBULENT


def test_friction_factor_rest_and_laminar() -> None:
    assert friction_factor_si(0.0, 0.001) == 0.0
    assert friction_factor_si(1000.0, 0.01) == pytest.approx(64.0 / 1000.0)
    assert friction_factor_si(RE_LAMINAR_MAX, 0.0) == pytest.approx(64.0 / RE_LAMINAR_MAX)


@pytest.mark.parametrize(
    ("reynolds", "eps_r"),
    [
        (4000.0, 0.0),
        (1e5, 0.0),
        (1e7, 0.0),
        (4000.0, 0.01),
        (5e5, 0.002),
    ],
)
def test_friction_factor_colebrook_residual(reynolds: float, eps_r: float) -> None:
    lam = friction_factor_si(reynolds, eps_r)
    assert lam > 0.0
    lhs = 1.0 / math.sqrt(lam)
    rhs = -2.0 * math.log10(eps_r / 3.7 + 2.51 / (reynolds * math.sqrt(lam)))
    assert abs(lhs - rhs) < 1e-12


@pytest.mark.parametrize("eps_r", [0.0, 0.01])
@pytest.mark.parametrize("re_boundary", [RE_LAMINAR_MAX, RE_TURBULENT_MIN])
def test_friction_factor_c1_continuity_at_boundaries(eps_r: float, re_boundary: float) -> None:
    h = 1e-4
    f_center = friction_factor_si(re_boundary, eps_r)
    f_left = friction_factor_si(re_boundary - h, eps_r)
    f_right = friction_factor_si(re_boundary + h, eps_r)

    assert f_left == pytest.approx(f_center, rel=1e-6)
    assert f_right == pytest.approx(f_center, rel=1e-6)

    slope_left = (f_center - f_left) / h
    slope_right = (f_right - f_center) / h
    assert slope_right == pytest.approx(slope_left, rel=1e-4)


def test_area_change_zeta_cases() -> None:
    # Brak zmiany przekroju w granicach tolerancji
    assert area_change_zeta_si(0.05, 0.05 + 5e-7, 0.05) == 0.0

    # Nagłe rozszerzenie (180 deg) z przeliczeniem (d_ref / d_min)^4
    beta = 0.02 / 0.04
    expected_sudden_exp = ((1.0 - beta**2) ** 2) * ((0.04 / 0.02) ** 4)
    assert area_change_zeta_si(0.02, 0.04, 0.04, 180.0) == pytest.approx(expected_sudden_exp)

    # Stożkowe rozszerzenie (30 deg <= 45 deg)
    expected_cone_exp = 2.6 * math.sin(math.radians(15.0)) * ((1.0 - beta**2) ** 2)
    assert area_change_zeta_si(0.02, 0.04, 0.02, 30.0) == pytest.approx(expected_cone_exp)

    # Stożkowe zwężenie (30 deg <= 45 deg)
    expected_cone_con = 0.8 * math.sin(math.radians(15.0)) * (1.0 - beta**2)
    assert area_change_zeta_si(0.04, 0.02, 0.02, 30.0) == pytest.approx(expected_cone_con)

    # Nagłe zwężenie (180 deg > 45 deg) z przeliczeniem na d_ref = 0.04
    expected_sudden_con = (
        0.5 * math.sqrt(math.sin(math.radians(90.0))) * (1.0 - beta**2) * ((0.04 / 0.02) ** 4)
    )
    assert area_change_zeta_si(0.04, 0.02, 0.04, 180.0) == pytest.approx(expected_sudden_con)


def test_segment_creeping_flow_formula() -> None:
    d_in = 0.02
    length = 5.0
    rho = 900.0
    mu = 0.5
    # Dobieramy m_dot tak, aby 0 < Re < 1 (np. Re = 0.2)
    area = math.pi * d_in**2 / 4.0
    m_dot = 0.2 * mu * area / d_in

    res = evaluate_elementary_segment_si(
        length_m=length,
        inner_diameter_m=d_in,
        mass_flow_kg_s=m_dot,
        rho_kg_m3=rho,
        mu_pa_s=mu,
    )
    assert 0.0 < res.kinematics.reynolds < 1.0
    expected_dp_lin = (32.0 * mu * length * res.kinematics.velocity_m_s) / (d_in * d_in)
    assert res.delta_p_lin_pa == pytest.approx(expected_dp_lin, rel=1e-12)
    assert res.unit_friction_drop_pa_m == pytest.approx(expected_dp_lin / length)
    assert res.outlet_pressure_pa is None


def test_segment_fittings_leq_over_d_and_kv_warning_propagation() -> None:
    elbow = FittingSnapshotSI(
        fitting_id="elbow_90",
        name="Kolano 90",
        category="elbow",
        model_type=LossModelType.LEQ_OVER_D,
        parameter_value=30.0,
    )
    valve = FittingSnapshotSI(
        fitting_id="valve_kv",
        name="Zawór regulacyjny",
        category="valve",
        model_type=LossModelType.KV,
        parameter_value=1.0,
    )
    fittings = (
        InstalledFittingSI(fitting=elbow, count=2),
        InstalledFittingSI(fitting=valve, count=1),
    )
    area_changes = (
        AreaChangeSpecSI(
            inlet_diameter_m=0.025,
            outlet_diameter_m=0.04,
            cone_angle_deg=180.0,
        ),
    )

    res = evaluate_elementary_segment_si(
        length_m=2.0,
        inner_diameter_m=0.025,
        mass_flow_kg_s=0.2,
        rho_kg_m3=20.0,
        mu_pa_s=1.5e-5,
        roughness_m=1.5e-6,
        fittings=fittings,
        area_changes=area_changes,
        zeta_extra=0.5,
        inlet_pressure_pa=10_000_000.0,
        is_compressible=True,
    )
    assert res.zeta_fittings == pytest.approx(res.local_losses_detail.zeta_sum)
    assert res.zeta_area_changes > 0.0
    assert res.zeta_total == pytest.approx(res.zeta_fittings + res.zeta_area_changes + 0.5)
    assert res.delta_p_loc_pa > res.local_losses_detail.delta_p_miejsc_pa
    assert res.warnings == res.local_losses_detail.warnings
    assert len(res.warnings) >= 1
    assert res.outlet_pressure_pa == pytest.approx(10_000_000.0 - res.delta_p_tot_pa)


def test_segment_hydrostatic_recovery_and_rest() -> None:
    # Odzysk hydrostatyczny przy opadaniu (elevation_change_m < 0)
    res_down = evaluate_elementary_segment_si(
        length_m=10.0,
        inner_diameter_m=0.05,
        mass_flow_kg_s=0.1,
        rho_kg_m3=1000.0,
        mu_pa_s=1e-3,
        elevation_change_m=-10.0,
        inlet_pressure_pa=500_000.0,
    )
    expected_stat = 1000.0 * STANDARD_GRAVITY_M_S2 * (-10.0)
    assert res_down.delta_p_stat_pa == pytest.approx(expected_stat)
    assert res_down.delta_p_tot_pa < 0.0
    assert res_down.outlet_pressure_pa is not None
    assert res_down.outlet_pressure_pa > 500_000.0

    # Hydrostatyka w spoczynku
    res_rest = evaluate_elementary_segment_si(
        length_m=5.0,
        inner_diameter_m=0.05,
        mass_flow_kg_s=0.0,
        rho_kg_m3=1000.0,
        mu_pa_s=1e-3,
        elevation_change_m=4.0,
        inlet_pressure_pa=200_000.0,
    )
    assert res_rest.kinematics.regime is FlowRegime.REST
    assert res_rest.delta_p_lin_pa == 0.0
    assert res_rest.delta_p_loc_pa == 0.0
    assert res_rest.delta_p_stat_pa == pytest.approx(1000.0 * STANDARD_GRAVITY_M_S2 * 4.0)
    assert res_rest.outlet_pressure_pa == pytest.approx(200_000.0 - res_rest.delta_p_stat_pa)


def test_segment_pressure_choking_errors() -> None:
    # Spadek ciśnienia wylotowego <= 0 Pa
    with pytest.raises(PressureChokingError):
        evaluate_elementary_segment_si(
            length_m=50.0,
            inner_diameter_m=0.01,
            mass_flow_kg_s=0.5,
            rho_kg_m3=1000.0,
            mu_pa_s=1e-3,
            inlet_pressure_pa=50_000.0,
        )

    # Spadek ciśnienia wylotowego poniżej min_valid_pressure_pa
    with pytest.raises(PressureChokingError):
        evaluate_elementary_segment_si(
            length_m=5.0,
            inner_diameter_m=0.05,
            mass_flow_kg_s=0.0,
            rho_kg_m3=1000.0,
            mu_pa_s=1e-3,
            elevation_change_m=5.0,
            inlet_pressure_pa=200_000.0,
            min_valid_pressure_pa=180_000.0,
        )

    # Ciśnienie wlotowe poniżej min_valid_pressure_pa
    with pytest.raises(PressureChokingError):
        evaluate_elementary_segment_si(
            length_m=1.0,
            inner_diameter_m=0.05,
            mass_flow_kg_s=0.0,
            rho_kg_m3=1000.0,
            mu_pa_s=1e-3,
            inlet_pressure_pa=90_000.0,
            min_valid_pressure_pa=100_000.0,
        )


def test_invalid_inputs_raise_hydraulics_error() -> None:
    with pytest.raises(HydraulicsError):
        compute_kinematics_si(math.nan, 0.02, 1000.0, 1e-3)
    with pytest.raises(HydraulicsError):
        compute_kinematics_si(1.0, -0.02, 1000.0, 1e-3)
    with pytest.raises(HydraulicsError):
        compute_kinematics_si(True, 0.02, 1000.0, 1e-3)  # type: ignore[arg-type]

    with pytest.raises(HydraulicsError):
        friction_factor_si(-1.0)
    with pytest.raises(HydraulicsError):
        friction_factor_si(5000.0, math.inf)

    with pytest.raises(HydraulicsError):
        AreaChangeSpecSI(0.02, 0.04, 0.0)
    with pytest.raises(HydraulicsError):
        AreaChangeSpecSI(0.02, 0.04, 181.0)
    with pytest.raises(HydraulicsError):
        area_change_zeta_si(0.02, 0.04, -0.02, 90.0)

    with pytest.raises(HydraulicsError):
        evaluate_elementary_segment_si(
            length_m=-1.0,
            inner_diameter_m=0.02,
            mass_flow_kg_s=0.1,
            rho_kg_m3=1000.0,
            mu_pa_s=1e-3,
        )