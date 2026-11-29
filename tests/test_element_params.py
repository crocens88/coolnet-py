from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.losses import KV_ZETA_FACTOR_SI, crane_turbulent_friction_factor
from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.compliance import AccessCategory, LocationClass
from coolnet.core.cycle_balance import CycleMode
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.thermo import SaturationReference
from coolnet.project.element_params import (
    CompressorDischargeMode,
    CompressorParamsSI,
    CondenserParamsSI,
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    ElementParamsError,
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    JunctionFittingKind,
    JunctionParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    RiserConfigurationMode,
    ValveNodeLossMode,
    ValveNodeParamsSI,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    default_node_params_for_kind,
    edge_engineering_params_from_dict,
    edge_engineering_params_to_dict,
    node_engineering_params_from_dict,
    node_engineering_params_to_dict,
    resolve_compressor_discharge_state_si,
    resolve_condenser_outlet_state_si,
    resolve_edge_insulation_heat_si,
    resolve_evaporator_flow_si,
    resolve_valve_node_zeta_si,
    validate_edge_engineering_params_si,
    validate_node_engineering_params_si,
    validate_zone_engineering_params_si,
    zone_engineering_params_from_dict,
    zone_engineering_params_to_dict,
)


def _sample_pipe() -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id="cu_22",
        material_id="copper",
        material_name="Copper",
        label="Cu 22x1.0",
        outer_diameter_m=0.022,
        wall_thickness_m=0.001,
        inner_diameter_m=0.020,
        roughness_m=1.5e-6,
        material_density_kg_m3=8920.0,
        max_pressure_pa=4_500_000.0,
    )


def test_evaporator_dx_r448a_and_disabled() -> None:
    zone = ZoneEngineeringParamsSI(
        liquid_supply_t_cond_sat_k=313.15,
        liquid_supply_subcooling_k=4.0,
    )
    evap = EvaporatorParamsSI(
        is_enabled=True,
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=5000.0,
        cycle_mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=263.15,
        useful_superheat_k=6.0,
    )
    res = resolve_evaporator_flow_si(
        evap, zone, fluid_name="R448A", sat_ref=SaturationReference.DEW
    )
    assert res.mass_flow_kg_s > 0.0
    assert res.outlet_temp_k is not None
    assert res.outlet_temp_k == pytest.approx(269.15, abs=0.5)
    assert res.outlet_enthalpy_j_kg is not None
    assert res.p_evap_pa is not None and res.p_evap_pa > 0.0

    disabled = EvaporatorParamsSI(is_enabled=False, cooling_capacity_w=5000.0)
    res_off = resolve_evaporator_flow_si(disabled, zone, fluid_name="R448A")
    assert res_off.mass_flow_kg_s == 0.0
    assert res_off.outlet_temp_k is None
    assert res_off.outlet_enthalpy_j_kg is None
    assert res_off.p_evap_pa is None


def test_evaporator_pumped_r717_and_secondary_mpg() -> None:
    zone = ZoneEngineeringParamsSI(
        liquid_supply_t_cond_sat_k=308.15,
        liquid_supply_subcooling_k=4.0,
    )
    pumped_evap = EvaporatorParamsSI(
        is_enabled=True,
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=20_000.0,
        cycle_mode=CycleMode.PUMPED_RECIRCULATION,
        t_evap_sat_k=268.15,
        useful_superheat_k=0.0,
        recirculation_ratio=3.0,
    )
    res_pumped = resolve_evaporator_flow_si(pumped_evap, zone, fluid_name="R717")
    assert res_pumped.mass_flow_kg_s > 0.0

    mpg_spec = SecondaryFluidSpecSI(carrier=SecondaryFluidType.PROPYLENE_GLYCOL, mass_fraction=0.35)
    mpg_power_evap = EvaporatorParamsSI(
        is_enabled=True,
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=10_000.0,
        secondary_delta_t_k=5.0,
        secondary_supply_temp_k=273.15,
    )
    res_mpg_p = resolve_evaporator_flow_si(mpg_power_evap, zone, secondary_fluid=mpg_spec)
    assert res_mpg_p.mass_flow_kg_s > 0.0

    mpg_vol_evap = EvaporatorParamsSI(
        is_enabled=True,
        capacity_mode=EvaporatorCapacityMode.SECONDARY_VOLUME_FLOW,
        secondary_volume_flow_m3_s=0.0006,
        secondary_supply_temp_k=273.15,
    )
    res_mpg_v = resolve_evaporator_flow_si(mpg_vol_evap, zone, secondary_fluid=mpg_spec)
    assert res_mpg_v.mass_flow_kg_s == pytest.approx(0.6, rel=0.1)


def test_compressor_r448a_and_r717_isentropic_vs_direct() -> None:
    for fluid in ("R448A", "R717"):
        comp_is = CompressorParamsSI(
            suction_t_sat_k=263.15,
            suction_superheat_k=8.0,
            discharge_t_sat_k=313.15,
            discharge_mode=CompressorDischargeMode.ISENTROPIC_EFFICIENCY,
            isentropic_efficiency=0.70,
        )
        res_is = resolve_compressor_discharge_state_si(comp_is, fluid)
        assert res_is.p_discharge_pa > res_is.p_suction_pa
        assert res_is.t_discharge_k > 313.15

        comp_dir = CompressorParamsSI(
            suction_t_sat_k=263.15,
            discharge_t_sat_k=313.15,
            discharge_mode=CompressorDischargeMode.DIRECT_TEMP,
            discharge_temp_k=355.0,
        )
        res_dir = resolve_compressor_discharge_state_si(comp_dir, fluid)
        assert res_dir.t_discharge_k == pytest.approx(355.0, abs=1e-6)


def test_condenser_subcritical_and_r744_gas_cooler() -> None:
    sub_cond = CondenserParamsSI(
        is_transcritical_gas_cooler=False,
        t_cond_sat_k=313.15,
        subcooling_k=4.0,
    )
    sub_out = resolve_condenser_outlet_state_si(sub_cond, "R448A")
    assert sub_out.t_k < 313.15

    gc = CondenserParamsSI(
        is_transcritical_gas_cooler=True,
        p_high_pa=9_500_000.0,
        outlet_temp_k=308.15,
    )
    gc_out = resolve_condenser_outlet_state_si(gc, "R744")
    assert gc_out.p_abs_pa == pytest.approx(9_500_000.0)
    assert gc_out.t_k == pytest.approx(308.15)


def test_valve_zeta_modes_and_closed_error() -> None:
    pipe = _sample_pipe()
    v_kv = ValveNodeParamsSI(loss_mode=ValveNodeLossMode.KV, kv_m3_h=8.0, is_open=True)
    expected_kv = KV_ZETA_FACTOR_SI * (pipe.inner_diameter_m**4) / (8.0**2)
    z_kv = resolve_valve_node_zeta_si(v_kv, pipe.inner_diameter_m, pipe.roughness_m)
    assert z_kv == pytest.approx(expected_kv)

    v_leq = ValveNodeParamsSI(loss_mode=ValveNodeLossMode.LEQ_OVER_D, leq_over_d=40.0, is_open=True)
    expected_leq = (
        crane_turbulent_friction_factor(pipe.inner_diameter_m, pipe.roughness_m) * 40.0
    )
    assert resolve_valve_node_zeta_si(
        v_leq, pipe.inner_diameter_m, pipe.roughness_m
    ) == pytest.approx(expected_leq)

    v_z = ValveNodeParamsSI(loss_mode=ValveNodeLossMode.ZETA, zeta=3.2, is_open=True)
    assert resolve_valve_node_zeta_si(v_z, pipe.inner_diameter_m) == pytest.approx(3.2)

    v_closed = ValveNodeParamsSI(is_open=False)
    with pytest.raises(ElementParamsError):
        resolve_valve_node_zeta_si(v_closed, pipe.inner_diameter_m)


def test_edge_insulation_and_manual_heat() -> None:
    pipe = _sample_pipe()
    zone = ZoneEngineeringParamsSI(ambient_temp_k=298.15, ambient_rh=0.60)
    edge_man = EdgeEngineeringParamsSI(heat_gain_mode=EdgeHeatGainMode.MANUAL_WATTS)
    q_man, res_man = resolve_edge_insulation_heat_si(
        edge_man, zone, pipe=pipe, length_m=10.0, fluid_temp_k=268.15, manual_ambient_heat_w=125.0
    )
    assert q_man == pytest.approx(125.0)
    assert res_man is None

    edge_ins = EdgeEngineeringParamsSI(
        heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
        insulation_thickness_m=0.019,
        insulation_conductivity_w_m_k=0.036,
    )
    q_ins, res_ins = resolve_edge_insulation_heat_si(
        edge_ins, zone, pipe=pipe, length_m=10.0, fluid_temp_k=268.15
    )
    assert res_ins is not None
    assert q_ins == pytest.approx(res_ins.ambient_heat_w)
    assert q_ins > 0.0


def test_serialization_roundtrip_and_none_defaults() -> None:
    assert zone_engineering_params_from_dict(None) == validate_zone_engineering_params_si(
        ZoneEngineeringParamsSI()
    )
    assert node_engineering_params_from_dict(None) == validate_node_engineering_params_si(
        NodeEngineeringParamsSI()
    )
    assert edge_engineering_params_from_dict(None) == validate_edge_engineering_params_si(
        EdgeEngineeringParamsSI()
    )

    z = ZoneEngineeringParamsSI(
        ambient_temp_k=303.15,
        simultaneity_factor=0.75,
        access_category=AccessCategory.SUPERVISED_B,
        location_class=LocationClass.CLASS_III,
    )
    assert zone_engineering_params_from_dict(zone_engineering_params_to_dict(z)) == z

    for kind in NodeDeviceKind:
        node = default_node_params_for_kind(kind)
        assert node_engineering_params_from_dict(node_engineering_params_to_dict(node)) == node

    edge = EdgeEngineeringParamsSI(
        lock_diameter=True,
        riser_mode=RiserConfigurationMode.DOUBLE_RISER,
        auxiliary_riser_pipe=_sample_pipe(),
        heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
    )
    assert edge_engineering_params_from_dict(edge_engineering_params_to_dict(edge)) == edge


def test_validation_rejects_bool_nan_inf() -> None:
    with pytest.raises(ElementParamsError):
        validate_zone_engineering_params_si(ZoneEngineeringParamsSI(simultaneity_factor=True))  # type: ignore[arg-type]
    with pytest.raises(ElementParamsError):
        validate_zone_engineering_params_si(ZoneEngineeringParamsSI(ambient_temp_k=float("nan")))
    with pytest.raises(ElementParamsError):
        validate_zone_engineering_params_si(ZoneEngineeringParamsSI(room_volume_m3=float("inf")))
    with pytest.raises(ElementParamsError):
        validate_node_engineering_params_si(
            NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.EVAPORATOR,
                junction=JunctionParamsSI(junction_kind=JunctionFittingKind.TEE_STRAIGHT),
            )
        )


@given(
    q1=st.floats(min_value=2000.0, max_value=15000.0, allow_nan=False, allow_infinity=False),
    scale=st.floats(min_value=0.5, max_value=2.5, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=60, deadline=None)
def test_prop_evaporator_linear_scaling_dx_and_mpg(q1: float, scale: float) -> None:
    zone = ZoneEngineeringParamsSI(
        liquid_supply_t_cond_sat_k=313.15, liquid_supply_subcooling_k=4.0
    )
    ev1 = EvaporatorParamsSI(cooling_capacity_w=q1, t_evap_sat_k=263.15, useful_superheat_k=6.0)
    ev2 = EvaporatorParamsSI(
        cooling_capacity_w=q1 * scale, t_evap_sat_k=263.15, useful_superheat_k=6.0
    )
    f1 = resolve_evaporator_flow_si(ev1, zone, fluid_name="R448A").mass_flow_kg_s
    f2 = resolve_evaporator_flow_si(ev2, zone, fluid_name="R448A").mass_flow_kg_s
    assert f2 == pytest.approx(f1 * scale, rel=1e-9)

    mpg = SecondaryFluidSpecSI(carrier=SecondaryFluidType.PROPYLENE_GLYCOL, mass_fraction=0.35)
    m1 = EvaporatorParamsSI(
        cooling_capacity_w=q1, secondary_delta_t_k=5.0, secondary_supply_temp_k=273.15
    )
    m2 = EvaporatorParamsSI(
        cooling_capacity_w=q1 * scale, secondary_delta_t_k=5.0, secondary_supply_temp_k=273.15
    )
    mf1 = resolve_evaporator_flow_si(m1, zone, secondary_fluid=mpg).mass_flow_kg_s
    mf2 = resolve_evaporator_flow_si(m2, zone, secondary_fluid=mpg).mass_flow_kg_s
    assert mf2 == pytest.approx(mf1 * scale, rel=1e-9)


@given(
    eta_high=st.floats(min_value=0.65, max_value=0.95, allow_nan=False, allow_infinity=False),
    delta_eta=st.floats(min_value=0.05, max_value=0.25, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=60, deadline=None)
def test_prop_compressor_lower_efficiency_increases_discharge_h_and_t(
    eta_high: float, delta_eta: float
) -> None:
    eta_low = max(0.30, eta_high - delta_eta)
    c_high = CompressorParamsSI(
        suction_t_sat_k=263.15,
        suction_superheat_k=8.0,
        discharge_t_sat_k=313.15,
        discharge_mode=CompressorDischargeMode.ISENTROPIC_EFFICIENCY,
        isentropic_efficiency=eta_high,
    )
    c_low = CompressorParamsSI(
        suction_t_sat_k=263.15,
        suction_superheat_k=8.0,
        discharge_t_sat_k=313.15,
        discharge_mode=CompressorDischargeMode.ISENTROPIC_EFFICIENCY,
        isentropic_efficiency=eta_low,
    )
    r_high = resolve_compressor_discharge_state_si(c_high, "R448A")
    r_low = resolve_compressor_discharge_state_si(c_low, "R448A")
    assert r_low.h_discharge_j_kg >= r_high.h_discharge_j_kg - 1e-6
    assert r_low.t_discharge_k >= r_high.t_discharge_k - 1e-6


@given(
    m_single=st.floats(min_value=0.01, max_value=0.5, allow_nan=False, allow_infinity=False),
    extra_sum=st.floats(min_value=0.0, max_value=2.0, allow_nan=False, allow_infinity=False),
    n_leaves=st.integers(min_value=0, max_value=12),
    sim=st.floats(min_value=0.1, max_value=1.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=60, deadline=None)
def test_prop_diversified_flow_bounds(
    m_single: float, extra_sum: float, n_leaves: int, sim: float
) -> None:
    m_sum = m_single + extra_sum
    res = compute_diversified_edge_flow_si(m_sum, m_single, n_leaves, sim)
    assert m_single - 1e-12 <= res <= m_sum + 1e-12


@given(
    amb_t=st.floats(min_value=250.0, max_value=325.0, allow_nan=False, allow_infinity=False),
    amb_rh=st.floats(min_value=0.05, max_value=0.95, allow_nan=False, allow_infinity=False),
    sim=st.floats(min_value=0.1, max_value=1.0, allow_nan=False, allow_infinity=False),
    thick=st.floats(min_value=0.0, max_value=0.10, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=60, deadline=None)
def test_prop_dict_roundtrip_zone_node_edge(
    amb_t: float, amb_rh: float, sim: float, thick: float
) -> None:
    z = ZoneEngineeringParamsSI(ambient_temp_k=amb_t, ambient_rh=amb_rh, simultaneity_factor=sim)
    assert zone_engineering_params_from_dict(zone_engineering_params_to_dict(z)) == z

    n = NodeEngineeringParamsSI(
        device_kind=NodeDeviceKind.VALVE,
        valve=ValveNodeParamsSI(kv_m3_h=12.5, zeta=1.8, is_open=True),
    )
    assert node_engineering_params_from_dict(node_engineering_params_to_dict(n)) == n

    e = EdgeEngineeringParamsSI(
        lock_diameter=True,
        heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
        insulation_thickness_m=thick,
    )
    assert edge_engineering_params_from_dict(edge_engineering_params_to_dict(e)) == e