"""Unit tests for SI local hydraulic loss calculations in coolnet.catalog.losses."""

from __future__ import annotations

import json
import math

import pytest

from coolnet.catalog.losses import (
    CRANE_MIN_ROUGHNESS_M,
    KV_COMPRESSIBILITY_WARN_RATIO,
    KV_DELTA_P_FACTOR_SI,
    KV_ZETA_FACTOR_SI,
    InstalledFittingSI,
    crane_turbulent_friction_factor,
    effective_zeta_si,
    evaluate_local_losses_si,
    installed_fitting_from_dict,
    installed_fitting_to_dict,
)
from coolnet.catalog.models import (
    CatalogError,
    FittingSnapshotSI,
    FittingSpecSI,
    LossModelType,
)
from coolnet.core.validation import ValidationSeverity


def _make_snapshot(
    fitting_id: str,
    model_type: LossModelType,
    parameter_value: float,
    name: str = "Test Fitting",
    category: str = "elbow",
) -> FittingSnapshotSI:
    return FittingSnapshotSI(
        fitting_id=fitting_id,
        name=name,
        category=category,
        model_type=model_type,
        parameter_value=parameter_value,
    )


def test_all_five_loss_models_reference_values() -> None:
    d_w = 0.05
    area = (math.pi * d_w**2) / 4.0
    rho = 1000.0
    m_dot = 2.0
    roughness = 4.5e-5
    ff = 0.02
    dyn_factor = (m_dot**2) / (2.0 * rho * area**2)

    items = (
        InstalledFittingSI(_make_snapshot("f_zeta", LossModelType.ZETA, 0.9), count=3),
        InstalledFittingSI(_make_snapshot("f_leq_d", LossModelType.LEQ_OVER_D, 30.0), count=2),
        InstalledFittingSI(_make_snapshot("f_leq_m", LossModelType.LEQ_M, 1.5), count=2),
        InstalledFittingSI(_make_snapshot("f_kft", LossModelType.K_FT, 20.0), count=2),
        InstalledFittingSI(_make_snapshot("f_kv", LossModelType.KV, 10.0), count=2),
    )

    result = evaluate_local_losses_si(
        fittings=items,
        inner_diameter_m=d_w,
        rho_kg_m3=rho,
        mass_flow_kg_s=m_dot,
        roughness_m=roughness,
        friction_factor=ff,
    )

    assert len(result.items) == 5
    assert result.warnings == ()

    # Model 1: ZETA
    r_zeta = result.items[0]
    assert r_zeta.zeta_unit == pytest.approx(0.9)
    assert r_zeta.zeta_total == pytest.approx(2.7)
    assert r_zeta.delta_p_unit_pa == pytest.approx(0.9 * dyn_factor)
    assert r_zeta.delta_p_total_pa == pytest.approx(2.7 * dyn_factor)

    # Model 2a: LEQ_OVER_D
    r_leq_d = result.items[1]
    assert r_leq_d.zeta_unit == pytest.approx(0.6)
    assert r_leq_d.zeta_total == pytest.approx(1.2)
    assert r_leq_d.delta_p_unit_pa == pytest.approx(0.6 * dyn_factor)
    assert r_leq_d.delta_p_total_pa == pytest.approx(1.2 * dyn_factor)

    # Model 2b: LEQ_M
    r_leq_m = result.items[2]
    assert r_leq_m.zeta_unit == pytest.approx(0.6)
    assert r_leq_m.zeta_total == pytest.approx(1.2)
    assert r_leq_m.delta_p_unit_pa == pytest.approx(0.6 * dyn_factor)
    assert r_leq_m.delta_p_total_pa == pytest.approx(1.2 * dyn_factor)

    # Model 3: K_FT (Crane TP-410)
    expected_lambda_t = 1.0 / ((-2.0 * math.log10((roughness / d_w) / 3.7)) ** 2)
    r_kft = result.items[3]
    assert r_kft.zeta_unit == pytest.approx(20.0 * expected_lambda_t)
    assert r_kft.zeta_total == pytest.approx(40.0 * expected_lambda_t)
    assert r_kft.delta_p_unit_pa == pytest.approx(20.0 * expected_lambda_t * dyn_factor)
    assert r_kft.delta_p_total_pa == pytest.approx(40.0 * expected_lambda_t * dyn_factor)

    # Model 4: KV
    expected_kv_zeta = (KV_ZETA_FACTOR_SI * (area**2)) / (10.0**2)
    expected_kv_dp = (KV_DELTA_P_FACTOR_SI * (m_dot**2)) / (rho * (10.0**2))
    r_kv = result.items[4]
    assert r_kv.zeta_unit == pytest.approx(expected_kv_zeta)
    assert r_kv.zeta_total == pytest.approx(2.0 * expected_kv_zeta)
    assert r_kv.delta_p_unit_pa == pytest.approx(expected_kv_dp)
    assert r_kv.delta_p_total_pa == pytest.approx(2.0 * expected_kv_dp)

    assert result.zeta_sum == pytest.approx(sum(item.zeta_total for item in result.items))
    assert result.delta_p_miejsc_pa == pytest.approx(
        sum(item.delta_p_total_pa for item in result.items)
    )


def test_kv_water_standard_definition_exact_1_bar() -> None:
    kv_value = 12.5
    rho_water = 1000.0
    m_dot_water = kv_value * 1000.0 / 3600.0
    valve = InstalledFittingSI(_make_snapshot("v1", LossModelType.KV, kv_value), count=1)

    result = evaluate_local_losses_si(
        fittings=(valve,),
        inner_diameter_m=0.05,
        rho_kg_m3=rho_water,
        mass_flow_kg_s=m_dot_water,
    )

    assert result.items[0].delta_p_unit_pa == pytest.approx(100_000.0, rel=1e-12)
    assert result.delta_p_miejsc_pa == pytest.approx(100_000.0, rel=1e-12)


def test_effective_zeta_accepts_fitting_spec_si() -> None:
    spec = FittingSpecSI(
        fitting_id="spec_1",
        name="Elbow 90",
        category="elbow",
        model_type=LossModelType.ZETA,
        parameter_value=0.75,
    )
    assert effective_zeta_si(spec, inner_diameter_m=0.04) == pytest.approx(0.75)


def test_k_ft_smooth_pipe_protection_uses_crane_min_roughness() -> None:
    d_w = 0.05
    expected_lambda_t = 1.0 / ((-2.0 * math.log10((CRANE_MIN_ROUGHNESS_M / d_w) / 3.7)) ** 2)

    assert crane_turbulent_friction_factor(d_w, 0.0) == pytest.approx(expected_lambda_t)
    assert crane_turbulent_friction_factor(d_w, 1e-9) == pytest.approx(expected_lambda_t)

    fitting = _make_snapshot("kft_smooth", LossModelType.K_FT, 30.0)
    zeta_smooth = effective_zeta_si(fitting, inner_diameter_m=d_w, roughness_m=0.0)
    assert zeta_smooth == pytest.approx(30.0 * expected_lambda_t)


@pytest.mark.parametrize("mass_flow", [0.0, 5e-10])
def test_stagnation_zero_pressure_drop_for_all_models(mass_flow: float) -> None:
    items = (
        InstalledFittingSI(_make_snapshot("z", LossModelType.ZETA, 1.0), count=2),
        InstalledFittingSI(_make_snapshot("ld", LossModelType.LEQ_OVER_D, 25.0), count=1),
        InstalledFittingSI(_make_snapshot("lm", LossModelType.LEQ_M, 2.0), count=1),
        InstalledFittingSI(_make_snapshot("kf", LossModelType.K_FT, 16.0), count=1),
        InstalledFittingSI(_make_snapshot("kv", LossModelType.KV, 8.0), count=1),
    )

    result = evaluate_local_losses_si(
        fittings=items,
        inner_diameter_m=0.05,
        rho_kg_m3=1000.0,
        mass_flow_kg_s=mass_flow,
        roughness_m=0.0,
        friction_factor=None,
        inlet_pressure_pa=100_000.0,
        is_compressible=True,
    )

    assert result.delta_p_miejsc_pa == 0.0
    assert result.warnings == ()
    assert all(item.delta_p_unit_pa == 0.0 for item in result.items)
    assert all(item.delta_p_total_pa == 0.0 for item in result.items)
    assert result.items[1].zeta_unit == 0.0
    assert result.items[2].zeta_unit == 0.0


def test_empty_fittings_sequence() -> None:
    result = evaluate_local_losses_si(
        fittings=(),
        inner_diameter_m=0.05,
        rho_kg_m3=1000.0,
        mass_flow_kg_s=1.5,
    )

    assert result.items == ()
    assert result.zeta_sum == 0.0
    assert result.delta_p_miejsc_pa == 0.0
    assert result.warnings == ()


def test_kv_compressibility_warning_conditions() -> None:
    valve = InstalledFittingSI(_make_snapshot("kv_gas", LossModelType.KV, 10.0), count=1)
    rho = 10.0
    m_dot = 0.5
    expected_dp = (KV_DELTA_P_FACTOR_SI * (m_dot**2)) / (rho * (10.0**2))
    assert expected_dp == pytest.approx(324_000.0)

    # Gas with delta_p / p_in > 0.10 -> warning emitted
    warn_result = evaluate_local_losses_si(
        fittings=(valve,),
        inner_diameter_m=0.05,
        rho_kg_m3=rho,
        mass_flow_kg_s=m_dot,
        inlet_pressure_pa=1_000_000.0,
        is_compressible=True,
    )
    assert len(warn_result.warnings) == 1
    issue = warn_result.warnings[0]
    assert issue.field == "kv"
    assert issue.code == "KV_COMPRESSIBILITY_LIMIT_EXCEEDED"
    assert issue.severity == ValidationSeverity.WARNING

    # Liquid (is_compressible=False) -> no warning
    liquid_result = evaluate_local_losses_si(
        fittings=(valve,),
        inner_diameter_m=0.05,
        rho_kg_m3=rho,
        mass_flow_kg_s=m_dot,
        inlet_pressure_pa=1_000_000.0,
        is_compressible=False,
    )
    assert liquid_result.warnings == ()

    # Gas with delta_p / p_in == 0.10 (at boundary, not > 0.10) -> no warning
    boundary_p_in = expected_dp / KV_COMPRESSIBILITY_WARN_RATIO
    boundary_result = evaluate_local_losses_si(
        fittings=(valve,),
        inner_diameter_m=0.05,
        rho_kg_m3=rho,
        mass_flow_kg_s=m_dot,
        inlet_pressure_pa=boundary_p_in,
        is_compressible=True,
    )
    assert boundary_result.warnings == ()


def test_validation_errors_raise_catalog_error() -> None:
    snap = _make_snapshot("f1", LossModelType.ZETA, 0.5)
    leq_item = InstalledFittingSI(_make_snapshot("f2", LossModelType.LEQ_OVER_D, 20.0), count=1)

    with pytest.raises(CatalogError):
        InstalledFittingSI(snap, count=0)
    with pytest.raises(CatalogError):
        InstalledFittingSI(snap, count=-2)
    with pytest.raises(CatalogError):
        InstalledFittingSI(snap, count=True)
    with pytest.raises(CatalogError):
        crane_turbulent_friction_factor(0.01, 0.04)  # k_eff >= 3.7 * d_w
    with pytest.raises(CatalogError):
        evaluate_local_losses_si(
            fittings=(InstalledFittingSI(snap),),
            inner_diameter_m=0.05,
            rho_kg_m3=1000.0,
            mass_flow_kg_s=-0.1,
        )
    with pytest.raises(CatalogError):
        evaluate_local_losses_si(
            fittings=(leq_item,),
            inner_diameter_m=0.05,
            rho_kg_m3=1000.0,
            mass_flow_kg_s=1.0,
            friction_factor=None,
        )
    with pytest.raises(CatalogError):
        evaluate_local_losses_si(
            fittings=(leq_item,),
            inner_diameter_m=0.05,
            rho_kg_m3=1000.0,
            mass_flow_kg_s=1.0,
            friction_factor=0.0,
        )
    with pytest.raises(CatalogError):
        evaluate_local_losses_si(
            fittings=(InstalledFittingSI(snap),),
            inner_diameter_m=0.05,
            rho_kg_m3=1000.0,
            mass_flow_kg_s=1.0,
            inlet_pressure_pa=0.0,
        )
    with pytest.raises(CatalogError):
        evaluate_local_losses_si(
            fittings=(InstalledFittingSI(snap),),
            inner_diameter_m=float("nan"),
            rho_kg_m3=1000.0,
            mass_flow_kg_s=1.0,
        )


def test_installed_fitting_dict_json_round_trip_and_invalid_payload() -> None:
    original = InstalledFittingSI(
        fitting=_make_snapshot("v_ctrl", LossModelType.KV, 6.3, name="Control Valve", category="v"),
        count=4,
    )
    serialized = installed_fitting_to_dict(original)
    encoded = json.dumps(serialized)
    restored = installed_fitting_from_dict(json.loads(encoded))

    assert restored == original

    with pytest.raises(CatalogError):
        installed_fitting_from_dict({"fitting": serialized["fitting"]})
    with pytest.raises(CatalogError):
        installed_fitting_from_dict({"fitting": "not-a-dict", "count": 1})
    with pytest.raises(CatalogError):
        installed_fitting_from_dict({"fitting": serialized["fitting"], "count": True})