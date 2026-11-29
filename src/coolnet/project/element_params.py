from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from typing import Any

from CoolProp.CoolProp import PropsSI

from coolnet.catalog.losses import KV_ZETA_FACTOR_SI, crane_turbulent_friction_factor
from coolnet.catalog.models import PipeSnapshotSI, pipe_snapshot_from_dict, pipe_snapshot_to_dict
from coolnet.core.compliance import AccessCategory, LocationClass
from coolnet.core.cycle_balance import (
    CycleBalanceError,
    CycleBalanceInputSI,
    CycleMode,
    solve_cycle_balance_si,
)
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.secondary_fluids import (
    SecondaryFluidError,
    mass_flow_from_heat_power_si,
    secondary_fluid_state_si,
)
from coolnet.core.thermal_insulation import (
    DEFAULT_DEW_MARGIN_K,
    DEFAULT_ELASTOMERIC_LAMBDA_W_M_K,
    PipeInsulationInputSI,
    PipeInsulationResultSI,
    ThermalInsulationError,
    evaluate_pipe_insulation_si,
)
from coolnet.core.thermo import (
    FluidStateSI,
    SaturationReference,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)
from coolnet.core.validation import ValidationIssue


class ElementParamsError(ValueError):
    pass


class NodeDeviceKind(StrEnum):
    NONE = "none"
    EVAPORATOR = "evaporator"
    COMPRESSOR = "compressor"
    CONDENSER = "condenser"
    JUNCTION = "junction"
    VALVE = "valve"


class EvaporatorCapacityMode(StrEnum):
    COOLING_POWER = "cooling_power"
    DIRECT_MASS_FLOW = "direct_mass_flow"
    SECONDARY_VOLUME_FLOW = "secondary_volume_flow"


class CompressorDischargeMode(StrEnum):
    DIRECT_TEMP = "direct_temp"
    ISENTROPIC_EFFICIENCY = "isentropic_efficiency"


class JunctionFittingKind(StrEnum):
    TEE_STRAIGHT = "tee_straight"
    TEE_REDUCING = "tee_reducing"
    MANIFOLD = "manifold"
    INLINE_REDUCER = "inline_reducer"


class ValveFunctionKind(StrEnum):
    SHUTOFF = "shutoff"
    CHECK = "check"
    SOLENOID = "solenoid"
    FILTER_DRIER = "filter_drier"
    SIGHT_GLASS = "sight_glass"
    REGULATING = "regulating"
    EXPANSION = "expansion"


class ValveNodeLossMode(StrEnum):
    KV = "kv"
    ZETA = "zeta"
    LEQ_OVER_D = "leq_over_d"


class EdgeHeatGainMode(StrEnum):
    MANUAL_WATTS = "manual_watts"
    INSULATION_CALC = "insulation_calc"


class RiserConfigurationMode(StrEnum):
    SINGLE = "single"
    DOUBLE_RISER = "double_riser"


def _check_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ElementParamsError(f"{name} must be a real number, got {type(value).__name__}")
    val = float(value)
    if not math.isfinite(val):
        raise ElementParamsError(f"{name} must be finite, got {val}")
    return val


def _check_optional_finite_number(value: Any, name: str) -> float | None:
    if value is None:
        return None
    return _check_finite_number(value, name)


def _check_positive(value: float, name: str) -> float:
    if value <= 0.0:
        raise ElementParamsError(f"{name} must be > 0, got {value}")
    return value


def _check_non_negative(value: float, name: str) -> float:
    if value < 0.0:
        raise ElementParamsError(f"{name} must be >= 0, got {value}")
    return value


def _check_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ElementParamsError(f"{name} must be a bool, got {type(value).__name__}")
    return value


def _parse_enum(value: Any, enum_cls: type[StrEnum], name: str) -> Any:
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        try:
            return enum_cls(value)
        except ValueError as exc:
            raise ElementParamsError(f"Invalid {name}: {value!r}") from exc
    raise ElementParamsError(f"Invalid {name} type: {type(value).__name__}")


def _parse_optional_enum(value: Any, enum_cls: type[StrEnum], name: str) -> Any:
    if value is None:
        return None
    return _parse_enum(value, enum_cls, name)


@dataclass(frozen=True)
class ZoneEngineeringParamsSI:
    ambient_temp_k: float = 298.15
    ambient_rh: float = 0.60
    ambient_air_velocity_m_s: float = 0.0
    dew_point_margin_k: float = DEFAULT_DEW_MARGIN_K
    simultaneity_factor: float = 1.0
    liquid_supply_p_high_pa: float | None = None
    liquid_supply_t_cond_sat_k: float | None = 313.15
    liquid_supply_subcooling_k: float | None = 4.0
    liquid_supply_t_k: float | None = None
    room_volume_m3: float = 100.0
    access_category: AccessCategory = AccessCategory.GENERAL_A
    location_class: LocationClass = LocationClass.CLASS_II
    equipment_extra_charge_kg: float = 0.0
    is_hermetic: bool = False
    has_leak_detection: bool = False
    has_additional_safety_measures: bool = False


@dataclass(frozen=True)
class EvaporatorParamsSI:
    is_enabled: bool = True
    capacity_mode: EvaporatorCapacityMode = EvaporatorCapacityMode.COOLING_POWER
    cooling_capacity_w: float = 5000.0
    direct_mass_flow_kg_s: float = 0.03
    secondary_volume_flow_m3_s: float = 0.0005
    cycle_mode: CycleMode = CycleMode.SUBCRITICAL_DX
    p_evap_pa: float | None = None
    t_evap_sat_k: float | None = 263.15
    useful_superheat_k: float = 6.0
    recirculation_ratio: float = 1.0
    secondary_delta_t_k: float = 5.0
    secondary_supply_temp_k: float = 265.15
    liquid_p_high_pa_override: float | None = None
    liquid_t_cond_sat_k_override: float | None = None
    liquid_subcooling_k_override: float | None = None
    liquid_t_k_override: float | None = None
    min_load_fraction: float = 1.0
    internal_dp_pa: float = 0.0


@dataclass(frozen=True)
class CompressorParamsSI:
    suction_p_abs_pa: float | None = None
    suction_t_sat_k: float | None = 263.15
    suction_superheat_k: float = 8.0
    discharge_p_abs_pa: float | None = None
    discharge_t_sat_k: float | None = 313.15
    discharge_mode: CompressorDischargeMode = CompressorDischargeMode.ISENTROPIC_EFFICIENCY
    discharge_temp_k: float = 358.15
    isentropic_efficiency: float = 0.70
    nominal_mass_flow_kg_s: float | None = None
    min_capacity_fraction: float = 0.35
    oil_circulation_ratio: float = 0.015


@dataclass(frozen=True)
class CondenserParamsSI:
    is_transcritical_gas_cooler: bool = False
    p_high_pa: float | None = None
    t_cond_sat_k: float | None = 313.15
    subcooling_k: float = 4.0
    outlet_temp_k: float = 308.15
    heat_rejection_w: float | None = None
    internal_dp_pa: float = 0.0


@dataclass(frozen=True)
class JunctionParamsSI:
    junction_kind: JunctionFittingKind = JunctionFittingKind.TEE_STRAIGHT
    reducer_cone_angle_deg: float = 30.0
    auto_area_change_loss: bool = True
    extra_zeta: float = 0.0


@dataclass(frozen=True)
class ValveNodeParamsSI:
    valve_function: ValveFunctionKind = ValveFunctionKind.SHUTOFF
    loss_mode: ValveNodeLossMode = ValveNodeLossMode.KV
    kv_m3_h: float = 10.0
    zeta: float = 2.5
    leq_over_d: float = 35.0
    max_working_pressure_pa: float = 4_500_000.0
    is_open: bool = True


@dataclass(frozen=True)
class NodeEngineeringParamsSI:
    device_kind: NodeDeviceKind = NodeDeviceKind.NONE
    evaporator: EvaporatorParamsSI | None = None
    compressor: CompressorParamsSI | None = None
    condenser: CondenserParamsSI | None = None
    junction: JunctionParamsSI | None = None
    valve: ValveNodeParamsSI | None = None


@dataclass(frozen=True)
class EdgeEngineeringParamsSI:
    lock_diameter: bool = False
    riser_mode: RiserConfigurationMode = RiserConfigurationMode.SINGLE
    auxiliary_riser_pipe: PipeSnapshotSI | None = None
    heat_gain_mode: EdgeHeatGainMode = EdgeHeatGainMode.MANUAL_WATTS
    insulation_preset_id: str = "elastomeric_foam"
    insulation_thickness_m: float = 0.019
    insulation_conductivity_w_m_k: float = DEFAULT_ELASTOMERIC_LAMBDA_W_M_K
    ambient_temp_k_override: float | None = None
    ambient_rh_override: float | None = None
    air_velocity_m_s_override: float | None = None


@dataclass(frozen=True)
class ResolvedEvaporatorFlowSI:
    mass_flow_kg_s: float
    min_load_fraction: float
    outlet_temp_k: float | None
    outlet_enthalpy_j_kg: float | None
    p_evap_pa: float | None
    warnings: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True)
class ResolvedCompressorDischargeSI:
    p_discharge_pa: float
    t_discharge_k: float
    h_discharge_j_kg: float
    p_suction_pa: float


def default_node_params_for_kind(kind: NodeDeviceKind) -> NodeEngineeringParamsSI:
    parsed_kind = _parse_enum(kind, NodeDeviceKind, "device_kind")
    if parsed_kind == NodeDeviceKind.NONE:
        return NodeEngineeringParamsSI(device_kind=NodeDeviceKind.NONE)
    if parsed_kind == NodeDeviceKind.EVAPORATOR:
        return NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.EVAPORATOR,
            evaporator=EvaporatorParamsSI(),
        )
    if parsed_kind == NodeDeviceKind.COMPRESSOR:
        return NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.COMPRESSOR,
            compressor=CompressorParamsSI(),
        )
    if parsed_kind == NodeDeviceKind.CONDENSER:
        return NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.CONDENSER,
            condenser=CondenserParamsSI(),
        )
    if parsed_kind == NodeDeviceKind.JUNCTION:
        return NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.JUNCTION,
            junction=JunctionParamsSI(),
        )
    if parsed_kind == NodeDeviceKind.VALVE:
        return NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.VALVE,
            valve=ValveNodeParamsSI(),
        )
    raise ElementParamsError(f"Unsupported device_kind: {parsed_kind}")


def validate_zone_engineering_params_si(
    params: ZoneEngineeringParamsSI,
) -> ZoneEngineeringParamsSI:
    if not isinstance(params, ZoneEngineeringParamsSI):
        raise ElementParamsError(f"Expected ZoneEngineeringParamsSI, got {type(params).__name__}")
    amb_t = _check_positive(
        _check_finite_number(params.ambient_temp_k, "ambient_temp_k"), "ambient_temp_k"
    )
    amb_rh = _check_finite_number(params.ambient_rh, "ambient_rh")
    if not (0.0 <= amb_rh <= 1.0):
        raise ElementParamsError(f"ambient_rh must be in [0.0, 1.0], got {amb_rh}")
    amb_v = _check_non_negative(
        _check_finite_number(params.ambient_air_velocity_m_s, "ambient_air_velocity_m_s"),
        "ambient_air_velocity_m_s",
    )
    dew_margin = _check_non_negative(
        _check_finite_number(params.dew_point_margin_k, "dew_point_margin_k"),
        "dew_point_margin_k",
    )
    sim = _check_finite_number(params.simultaneity_factor, "simultaneity_factor")
    if not (0.1 <= sim <= 1.0):
        raise ElementParamsError(f"simultaneity_factor must be in [0.1, 1.0], got {sim}")
    p_high = _check_optional_finite_number(
        params.liquid_supply_p_high_pa, "liquid_supply_p_high_pa"
    )
    if p_high is not None:
        _check_positive(p_high, "liquid_supply_p_high_pa")
    t_cond = _check_optional_finite_number(
        params.liquid_supply_t_cond_sat_k, "liquid_supply_t_cond_sat_k"
    )
    if t_cond is not None:
        _check_positive(t_cond, "liquid_supply_t_cond_sat_k")
    sc_k = _check_optional_finite_number(
        params.liquid_supply_subcooling_k, "liquid_supply_subcooling_k"
    )
    if sc_k is not None:
        _check_non_negative(sc_k, "liquid_supply_subcooling_k")
    t_liq = _check_optional_finite_number(params.liquid_supply_t_k, "liquid_supply_t_k")
    if t_liq is not None:
        _check_positive(t_liq, "liquid_supply_t_k")
    room_vol = _check_positive(
        _check_finite_number(params.room_volume_m3, "room_volume_m3"), "room_volume_m3"
    )
    access_cat = _parse_enum(params.access_category, AccessCategory, "access_category")
    loc_class = _parse_enum(params.location_class, LocationClass, "location_class")
    extra_charge = _check_non_negative(
        _check_finite_number(params.equipment_extra_charge_kg, "equipment_extra_charge_kg"),
        "equipment_extra_charge_kg",
    )
    is_hermetic = _check_bool(params.is_hermetic, "is_hermetic")
    has_leak = _check_bool(params.has_leak_detection, "has_leak_detection")
    has_safety = _check_bool(
        params.has_additional_safety_measures, "has_additional_safety_measures"
    )
    return ZoneEngineeringParamsSI(
        ambient_temp_k=amb_t,
        ambient_rh=amb_rh,
        ambient_air_velocity_m_s=amb_v,
        dew_point_margin_k=dew_margin,
        simultaneity_factor=sim,
        liquid_supply_p_high_pa=p_high,
        liquid_supply_t_cond_sat_k=t_cond,
        liquid_supply_subcooling_k=sc_k,
        liquid_supply_t_k=t_liq,
        room_volume_m3=room_vol,
        access_category=access_cat,
        location_class=loc_class,
        equipment_extra_charge_kg=extra_charge,
        is_hermetic=is_hermetic,
        has_leak_detection=has_leak,
        has_additional_safety_measures=has_safety,
    )


def _validate_evaporator_params(evap: EvaporatorParamsSI) -> EvaporatorParamsSI:
    if not isinstance(evap, EvaporatorParamsSI):
        raise ElementParamsError(f"Expected EvaporatorParamsSI, got {type(evap).__name__}")
    is_enabled = _check_bool(evap.is_enabled, "is_enabled")
    cap_mode = _parse_enum(evap.capacity_mode, EvaporatorCapacityMode, "capacity_mode")
    q_cool = _check_non_negative(
        _check_finite_number(evap.cooling_capacity_w, "cooling_capacity_w"), "cooling_capacity_w"
    )
    m_dir = _check_non_negative(
        _check_finite_number(evap.direct_mass_flow_kg_s, "direct_mass_flow_kg_s"),
        "direct_mass_flow_kg_s",
    )
    v_sec = _check_non_negative(
        _check_finite_number(evap.secondary_volume_flow_m3_s, "secondary_volume_flow_m3_s"),
        "secondary_volume_flow_m3_s",
    )
    cyc_mode = _parse_enum(evap.cycle_mode, CycleMode, "cycle_mode")
    p_evap = _check_optional_finite_number(evap.p_evap_pa, "p_evap_pa")
    if p_evap is not None:
        _check_positive(p_evap, "p_evap_pa")
    t_evap = _check_optional_finite_number(evap.t_evap_sat_k, "t_evap_sat_k")
    if t_evap is not None:
        _check_positive(t_evap, "t_evap_sat_k")
    sh_k = _check_non_negative(
        _check_finite_number(evap.useful_superheat_k, "useful_superheat_k"), "useful_superheat_k"
    )
    n_rec = _check_positive(
        _check_finite_number(evap.recirculation_ratio, "recirculation_ratio"), "recirculation_ratio"
    )
    dt_sec = _check_positive(
        _check_finite_number(evap.secondary_delta_t_k, "secondary_delta_t_k"), "secondary_delta_t_k"
    )
    t_sec = _check_positive(
        _check_finite_number(evap.secondary_supply_temp_k, "secondary_supply_temp_k"),
        "secondary_supply_temp_k",
    )
    p_high_ov = _check_optional_finite_number(
        evap.liquid_p_high_pa_override, "liquid_p_high_pa_override"
    )
    if p_high_ov is not None:
        _check_positive(p_high_ov, "liquid_p_high_pa_override")
    t_cond_ov = _check_optional_finite_number(
        evap.liquid_t_cond_sat_k_override, "liquid_t_cond_sat_k_override"
    )
    if t_cond_ov is not None:
        _check_positive(t_cond_ov, "liquid_t_cond_sat_k_override")
    sc_ov = _check_optional_finite_number(
        evap.liquid_subcooling_k_override, "liquid_subcooling_k_override"
    )
    if sc_ov is not None:
        _check_non_negative(sc_ov, "liquid_subcooling_k_override")
    t_liq_ov = _check_optional_finite_number(evap.liquid_t_k_override, "liquid_t_k_override")
    if t_liq_ov is not None:
        _check_positive(t_liq_ov, "liquid_t_k_override")
    min_load = _check_finite_number(evap.min_load_fraction, "min_load_fraction")
    if not (0.0 < min_load <= 1.0):
        raise ElementParamsError(f"min_load_fraction must be in (0.0, 1.0], got {min_load}")
    dp_int = _check_non_negative(
        _check_finite_number(evap.internal_dp_pa, "internal_dp_pa"), "internal_dp_pa"
    )
    return EvaporatorParamsSI(
        is_enabled=is_enabled,
        capacity_mode=cap_mode,
        cooling_capacity_w=q_cool,
        direct_mass_flow_kg_s=m_dir,
        secondary_volume_flow_m3_s=v_sec,
        cycle_mode=cyc_mode,
        p_evap_pa=p_evap,
        t_evap_sat_k=t_evap,
        useful_superheat_k=sh_k,
        recirculation_ratio=n_rec,
        secondary_delta_t_k=dt_sec,
        secondary_supply_temp_k=t_sec,
        liquid_p_high_pa_override=p_high_ov,
        liquid_t_cond_sat_k_override=t_cond_ov,
        liquid_subcooling_k_override=sc_ov,
        liquid_t_k_override=t_liq_ov,
        min_load_fraction=min_load,
        internal_dp_pa=dp_int,
    )


def _validate_compressor_params(comp: CompressorParamsSI) -> CompressorParamsSI:
    if not isinstance(comp, CompressorParamsSI):
        raise ElementParamsError(f"Expected CompressorParamsSI, got {type(comp).__name__}")
    p_suc = _check_optional_finite_number(comp.suction_p_abs_pa, "suction_p_abs_pa")
    if p_suc is not None:
        _check_positive(p_suc, "suction_p_abs_pa")
    t_suc = _check_optional_finite_number(comp.suction_t_sat_k, "suction_t_sat_k")
    if t_suc is not None:
        _check_positive(t_suc, "suction_t_sat_k")
    sh_suc = _check_non_negative(
        _check_finite_number(comp.suction_superheat_k, "suction_superheat_k"),
        "suction_superheat_k",
    )
    p_dis = _check_optional_finite_number(comp.discharge_p_abs_pa, "discharge_p_abs_pa")
    if p_dis is not None:
        _check_positive(p_dis, "discharge_p_abs_pa")
    t_dis_sat = _check_optional_finite_number(comp.discharge_t_sat_k, "discharge_t_sat_k")
    if t_dis_sat is not None:
        _check_positive(t_dis_sat, "discharge_t_sat_k")
    dis_mode = _parse_enum(comp.discharge_mode, CompressorDischargeMode, "discharge_mode")
    t_dis = _check_positive(
        _check_finite_number(comp.discharge_temp_k, "discharge_temp_k"), "discharge_temp_k"
    )
    eta_is = _check_finite_number(comp.isentropic_efficiency, "isentropic_efficiency")
    if not (0.30 <= eta_is <= 1.0):
        raise ElementParamsError(f"isentropic_efficiency must be in [0.30, 1.0], got {eta_is}")
    m_nom = _check_optional_finite_number(comp.nominal_mass_flow_kg_s, "nominal_mass_flow_kg_s")
    if m_nom is not None:
        _check_non_negative(m_nom, "nominal_mass_flow_kg_s")
    min_cap = _check_finite_number(comp.min_capacity_fraction, "min_capacity_fraction")
    if not (0.0 < min_cap <= 1.0):
        raise ElementParamsError(f"min_capacity_fraction must be in (0.0, 1.0], got {min_cap}")
    ocr = _check_finite_number(comp.oil_circulation_ratio, "oil_circulation_ratio")
    if not (0.0 <= ocr <= 0.25):
        raise ElementParamsError(f"oil_circulation_ratio must be in [0.0, 0.25], got {ocr}")
    return CompressorParamsSI(
        suction_p_abs_pa=p_suc,
        suction_t_sat_k=t_suc,
        suction_superheat_k=sh_suc,
        discharge_p_abs_pa=p_dis,
        discharge_t_sat_k=t_dis_sat,
        discharge_mode=dis_mode,
        discharge_temp_k=t_dis,
        isentropic_efficiency=eta_is,
        nominal_mass_flow_kg_s=m_nom,
        min_capacity_fraction=min_cap,
        oil_circulation_ratio=ocr,
    )


def _validate_condenser_params(cond: CondenserParamsSI) -> CondenserParamsSI:
    if not isinstance(cond, CondenserParamsSI):
        raise ElementParamsError(f"Expected CondenserParamsSI, got {type(cond).__name__}")
    is_gc = _check_bool(cond.is_transcritical_gas_cooler, "is_transcritical_gas_cooler")
    p_high = _check_optional_finite_number(cond.p_high_pa, "p_high_pa")
    if p_high is not None:
        _check_positive(p_high, "p_high_pa")
    t_cond = _check_optional_finite_number(cond.t_cond_sat_k, "t_cond_sat_k")
    if t_cond is not None:
        _check_positive(t_cond, "t_cond_sat_k")
    sc_k = _check_non_negative(
        _check_finite_number(cond.subcooling_k, "subcooling_k"), "subcooling_k"
    )
    t_out = _check_positive(
        _check_finite_number(cond.outlet_temp_k, "outlet_temp_k"), "outlet_temp_k"
    )
    q_rej = _check_optional_finite_number(cond.heat_rejection_w, "heat_rejection_w")
    if q_rej is not None:
        _check_non_negative(q_rej, "heat_rejection_w")
    dp_int = _check_non_negative(
        _check_finite_number(cond.internal_dp_pa, "internal_dp_pa"), "internal_dp_pa"
    )
    return CondenserParamsSI(
        is_transcritical_gas_cooler=is_gc,
        p_high_pa=p_high,
        t_cond_sat_k=t_cond,
        subcooling_k=sc_k,
        outlet_temp_k=t_out,
        heat_rejection_w=q_rej,
        internal_dp_pa=dp_int,
    )


def _validate_junction_params(junc: JunctionParamsSI) -> JunctionParamsSI:
    if not isinstance(junc, JunctionParamsSI):
        raise ElementParamsError(f"Expected JunctionParamsSI, got {type(junc).__name__}")
    j_kind = _parse_enum(junc.junction_kind, JunctionFittingKind, "junction_kind")
    angle = _check_finite_number(junc.reducer_cone_angle_deg, "reducer_cone_angle_deg")
    if not (0.0 < angle <= 180.0):
        raise ElementParamsError(f"reducer_cone_angle_deg must be in (0.0, 180.0], got {angle}")
    auto_loss = _check_bool(junc.auto_area_change_loss, "auto_area_change_loss")
    extra_z = _check_non_negative(
        _check_finite_number(junc.extra_zeta, "extra_zeta"), "extra_zeta"
    )
    return JunctionParamsSI(
        junction_kind=j_kind,
        reducer_cone_angle_deg=angle,
        auto_area_change_loss=auto_loss,
        extra_zeta=extra_z,
    )


def _validate_valve_params(valve: ValveNodeParamsSI) -> ValveNodeParamsSI:
    if not isinstance(valve, ValveNodeParamsSI):
        raise ElementParamsError(f"Expected ValveNodeParamsSI, got {type(valve).__name__}")
    v_func = _parse_enum(valve.valve_function, ValveFunctionKind, "valve_function")
    l_mode = _parse_enum(valve.loss_mode, ValveNodeLossMode, "loss_mode")
    kv = _check_positive(_check_finite_number(valve.kv_m3_h, "kv_m3_h"), "kv_m3_h")
    zeta = _check_non_negative(_check_finite_number(valve.zeta, "zeta"), "zeta")
    leq = _check_non_negative(_check_finite_number(valve.leq_over_d, "leq_over_d"), "leq_over_d")
    p_max = _check_positive(
        _check_finite_number(valve.max_working_pressure_pa, "max_working_pressure_pa"),
        "max_working_pressure_pa",
    )
    is_open = _check_bool(valve.is_open, "is_open")
    return ValveNodeParamsSI(
        valve_function=v_func,
        loss_mode=l_mode,
        kv_m3_h=kv,
        zeta=zeta,
        leq_over_d=leq,
        max_working_pressure_pa=p_max,
        is_open=is_open,
    )


def validate_node_engineering_params_si(
    params: NodeEngineeringParamsSI,
) -> NodeEngineeringParamsSI:
    if not isinstance(params, NodeEngineeringParamsSI):
        raise ElementParamsError(f"Expected NodeEngineeringParamsSI, got {type(params).__name__}")
    kind = _parse_enum(params.device_kind, NodeDeviceKind, "device_kind")
    slot_map: dict[NodeDeviceKind, Any] = {
        NodeDeviceKind.EVAPORATOR: params.evaporator,
        NodeDeviceKind.COMPRESSOR: params.compressor,
        NodeDeviceKind.CONDENSER: params.condenser,
        NodeDeviceKind.JUNCTION: params.junction,
        NodeDeviceKind.VALVE: params.valve,
    }
    if kind == NodeDeviceKind.NONE:
        if any(v is not None for v in slot_map.values()):
            raise ElementParamsError(
                "device_kind='none' requires all sub-device parameter slots to be None"
            )
        return NodeEngineeringParamsSI(device_kind=NodeDeviceKind.NONE)

    active_val = slot_map[kind]
    if active_val is None:
        raise ElementParamsError(
            f"device_kind={kind.value!r} requires non-None {kind.value} parameters"
        )
    for other_kind, other_val in slot_map.items():
        if other_kind != kind and other_val is not None:
            raise ElementParamsError(
                f"device_kind={kind.value!r} cannot have non-None {other_kind.value} parameters"
            )

    if kind == NodeDeviceKind.EVAPORATOR:
        return NodeEngineeringParamsSI(
            device_kind=kind, evaporator=_validate_evaporator_params(active_val)
        )
    if kind == NodeDeviceKind.COMPRESSOR:
        return NodeEngineeringParamsSI(
            device_kind=kind, compressor=_validate_compressor_params(active_val)
        )
    if kind == NodeDeviceKind.CONDENSER:
        return NodeEngineeringParamsSI(
            device_kind=kind, condenser=_validate_condenser_params(active_val)
        )
    if kind == NodeDeviceKind.JUNCTION:
        return NodeEngineeringParamsSI(
            device_kind=kind, junction=_validate_junction_params(active_val)
        )
    return NodeEngineeringParamsSI(device_kind=kind, valve=_validate_valve_params(active_val))


def validate_edge_engineering_params_si(
    params: EdgeEngineeringParamsSI,
) -> EdgeEngineeringParamsSI:
    if not isinstance(params, EdgeEngineeringParamsSI):
        raise ElementParamsError(f"Expected EdgeEngineeringParamsSI, got {type(params).__name__}")
    lock_diam = _check_bool(params.lock_diameter, "lock_diameter")
    riser_mode = _parse_enum(params.riser_mode, RiserConfigurationMode, "riser_mode")
    aux_pipe = params.auxiliary_riser_pipe
    if aux_pipe is not None and not isinstance(aux_pipe, PipeSnapshotSI):
        raise ElementParamsError(
            f"auxiliary_riser_pipe must be PipeSnapshotSI or None, got {type(aux_pipe).__name__}"
        )
    heat_mode = _parse_enum(params.heat_gain_mode, EdgeHeatGainMode, "heat_gain_mode")
    if not isinstance(params.insulation_preset_id, str) or not params.insulation_preset_id.strip():
        raise ElementParamsError("insulation_preset_id must be a non-empty string")
    thick = _check_non_negative(
        _check_finite_number(params.insulation_thickness_m, "insulation_thickness_m"),
        "insulation_thickness_m",
    )
    cond_w = _check_positive(
        _check_finite_number(
            params.insulation_conductivity_w_m_k, "insulation_conductivity_w_m_k"
        ),
        "insulation_conductivity_w_m_k",
    )
    amb_t_ov = _check_optional_finite_number(
        params.ambient_temp_k_override, "ambient_temp_k_override"
    )
    if amb_t_ov is not None:
        _check_positive(amb_t_ov, "ambient_temp_k_override")
    amb_rh_ov = _check_optional_finite_number(
        params.ambient_rh_override, "ambient_rh_override"
    )
    if amb_rh_ov is not None and not (0.0 <= amb_rh_ov <= 1.0):
        raise ElementParamsError(f"ambient_rh_override must be in [0.0, 1.0], got {amb_rh_ov}")
    amb_v_ov = _check_optional_finite_number(
        params.air_velocity_m_s_override, "air_velocity_m_s_override"
    )
    if amb_v_ov is not None:
        _check_non_negative(amb_v_ov, "air_velocity_m_s_override")
    return EdgeEngineeringParamsSI(
        lock_diameter=lock_diam,
        riser_mode=riser_mode,
        auxiliary_riser_pipe=aux_pipe,
        heat_gain_mode=heat_mode,
        insulation_preset_id=params.insulation_preset_id,
        insulation_thickness_m=thick,
        insulation_conductivity_w_m_k=cond_w,
        ambient_temp_k_override=amb_t_ov,
        ambient_rh_override=amb_rh_ov,
        air_velocity_m_s_override=amb_v_ov,
    )


def zone_engineering_params_to_dict(params: ZoneEngineeringParamsSI) -> dict[str, Any]:
    validated = validate_zone_engineering_params_si(params)
    return {
        "ambient_temp_k": validated.ambient_temp_k,
        "ambient_rh": validated.ambient_rh,
        "ambient_air_velocity_m_s": validated.ambient_air_velocity_m_s,
        "dew_point_margin_k": validated.dew_point_margin_k,
        "simultaneity_factor": validated.simultaneity_factor,
        "liquid_supply_p_high_pa": validated.liquid_supply_p_high_pa,
        "liquid_supply_t_cond_sat_k": validated.liquid_supply_t_cond_sat_k,
        "liquid_supply_subcooling_k": validated.liquid_supply_subcooling_k,
        "liquid_supply_t_k": validated.liquid_supply_t_k,
        "room_volume_m3": validated.room_volume_m3,
        "access_category": validated.access_category.value,
        "location_class": validated.location_class.value,
        "equipment_extra_charge_kg": validated.equipment_extra_charge_kg,
        "is_hermetic": validated.is_hermetic,
        "has_leak_detection": validated.has_leak_detection,
        "has_additional_safety_measures": validated.has_additional_safety_measures,
    }


def zone_engineering_params_from_dict(
    payload: Mapping[str, Any] | None,
) -> ZoneEngineeringParamsSI:
    if payload is None:
        return validate_zone_engineering_params_si(ZoneEngineeringParamsSI())
    if not isinstance(payload, Mapping):
        raise ElementParamsError(f"Expected Mapping or None, got {type(payload).__name__}")
    defaults = ZoneEngineeringParamsSI()
    obj = ZoneEngineeringParamsSI(
        ambient_temp_k=payload.get("ambient_temp_k", defaults.ambient_temp_k),
        ambient_rh=payload.get("ambient_rh", defaults.ambient_rh),
        ambient_air_velocity_m_s=payload.get(
            "ambient_air_velocity_m_s", defaults.ambient_air_velocity_m_s
        ),
        dew_point_margin_k=payload.get("dew_point_margin_k", defaults.dew_point_margin_k),
        simultaneity_factor=payload.get("simultaneity_factor", defaults.simultaneity_factor),
        liquid_supply_p_high_pa=payload.get(
            "liquid_supply_p_high_pa", defaults.liquid_supply_p_high_pa
        ),
        liquid_supply_t_cond_sat_k=payload.get(
            "liquid_supply_t_cond_sat_k", defaults.liquid_supply_t_cond_sat_k
        ),
        liquid_supply_subcooling_k=payload.get(
            "liquid_supply_subcooling_k", defaults.liquid_supply_subcooling_k
        ),
        liquid_supply_t_k=payload.get("liquid_supply_t_k", defaults.liquid_supply_t_k),
        room_volume_m3=payload.get("room_volume_m3", defaults.room_volume_m3),
        access_category=payload.get("access_category", defaults.access_category),
        location_class=payload.get("location_class", defaults.location_class),
        equipment_extra_charge_kg=payload.get(
            "equipment_extra_charge_kg", defaults.equipment_extra_charge_kg
        ),
        is_hermetic=payload.get("is_hermetic", defaults.is_hermetic),
        has_leak_detection=payload.get("has_leak_detection", defaults.has_leak_detection),
        has_additional_safety_measures=payload.get(
            "has_additional_safety_measures", defaults.has_additional_safety_measures
        ),
    )
    return validate_zone_engineering_params_si(obj)


def _evaporator_to_dict(evap: EvaporatorParamsSI) -> dict[str, Any]:
    return {
        "is_enabled": evap.is_enabled,
        "capacity_mode": evap.capacity_mode.value,
        "cooling_capacity_w": evap.cooling_capacity_w,
        "direct_mass_flow_kg_s": evap.direct_mass_flow_kg_s,
        "secondary_volume_flow_m3_s": evap.secondary_volume_flow_m3_s,
        "cycle_mode": evap.cycle_mode.value,
        "p_evap_pa": evap.p_evap_pa,
        "t_evap_sat_k": evap.t_evap_sat_k,
        "useful_superheat_k": evap.useful_superheat_k,
        "recirculation_ratio": evap.recirculation_ratio,
        "secondary_delta_t_k": evap.secondary_delta_t_k,
        "secondary_supply_temp_k": evap.secondary_supply_temp_k,
        "liquid_p_high_pa_override": evap.liquid_p_high_pa_override,
        "liquid_t_cond_sat_k_override": evap.liquid_t_cond_sat_k_override,
        "liquid_subcooling_k_override": evap.liquid_subcooling_k_override,
        "liquid_t_k_override": evap.liquid_t_k_override,
        "min_load_fraction": evap.min_load_fraction,
        "internal_dp_pa": evap.internal_dp_pa,
    }


def _evaporator_from_dict(data: Mapping[str, Any]) -> EvaporatorParamsSI:
    d = EvaporatorParamsSI()
    return EvaporatorParamsSI(
        is_enabled=data.get("is_enabled", d.is_enabled),
        capacity_mode=data.get("capacity_mode", d.capacity_mode),
        cooling_capacity_w=data.get("cooling_capacity_w", d.cooling_capacity_w),
        direct_mass_flow_kg_s=data.get("direct_mass_flow_kg_s", d.direct_mass_flow_kg_s),
        secondary_volume_flow_m3_s=data.get(
            "secondary_volume_flow_m3_s", d.secondary_volume_flow_m3_s
        ),
        cycle_mode=data.get("cycle_mode", d.cycle_mode),
        p_evap_pa=data.get("p_evap_pa", d.p_evap_pa),
        t_evap_sat_k=data.get("t_evap_sat_k", d.t_evap_sat_k),
        useful_superheat_k=data.get("useful_superheat_k", d.useful_superheat_k),
        recirculation_ratio=data.get("recirculation_ratio", d.recirculation_ratio),
        secondary_delta_t_k=data.get("secondary_delta_t_k", d.secondary_delta_t_k),
        secondary_supply_temp_k=data.get("secondary_supply_temp_k", d.secondary_supply_temp_k),
        liquid_p_high_pa_override=data.get(
            "liquid_p_high_pa_override", d.liquid_p_high_pa_override
        ),
        liquid_t_cond_sat_k_override=data.get(
            "liquid_t_cond_sat_k_override", d.liquid_t_cond_sat_k_override
        ),
        liquid_subcooling_k_override=data.get(
            "liquid_subcooling_k_override", d.liquid_subcooling_k_override
        ),
        liquid_t_k_override=data.get("liquid_t_k_override", d.liquid_t_k_override),
        min_load_fraction=data.get("min_load_fraction", d.min_load_fraction),
        internal_dp_pa=data.get("internal_dp_pa", d.internal_dp_pa),
    )


def _compressor_to_dict(comp: CompressorParamsSI) -> dict[str, Any]:
    return {
        "suction_p_abs_pa": comp.suction_p_abs_pa,
        "suction_t_sat_k": comp.suction_t_sat_k,
        "suction_superheat_k": comp.suction_superheat_k,
        "discharge_p_abs_pa": comp.discharge_p_abs_pa,
        "discharge_t_sat_k": comp.discharge_t_sat_k,
        "discharge_mode": comp.discharge_mode.value,
        "discharge_temp_k": comp.discharge_temp_k,
        "isentropic_efficiency": comp.isentropic_efficiency,
        "nominal_mass_flow_kg_s": comp.nominal_mass_flow_kg_s,
        "min_capacity_fraction": comp.min_capacity_fraction,
        "oil_circulation_ratio": comp.oil_circulation_ratio,
    }


def _compressor_from_dict(data: Mapping[str, Any]) -> CompressorParamsSI:
    d = CompressorParamsSI()
    return CompressorParamsSI(
        suction_p_abs_pa=data.get("suction_p_abs_pa", d.suction_p_abs_pa),
        suction_t_sat_k=data.get("suction_t_sat_k", d.suction_t_sat_k),
        suction_superheat_k=data.get("suction_superheat_k", d.suction_superheat_k),
        discharge_p_abs_pa=data.get("discharge_p_abs_pa", d.discharge_p_abs_pa),
        discharge_t_sat_k=data.get("discharge_t_sat_k", d.discharge_t_sat_k),
        discharge_mode=data.get("discharge_mode", d.discharge_mode),
        discharge_temp_k=data.get("discharge_temp_k", d.discharge_temp_k),
        isentropic_efficiency=data.get("isentropic_efficiency", d.isentropic_efficiency),
        nominal_mass_flow_kg_s=data.get("nominal_mass_flow_kg_s", d.nominal_mass_flow_kg_s),
        min_capacity_fraction=data.get("min_capacity_fraction", d.min_capacity_fraction),
        oil_circulation_ratio=data.get("oil_circulation_ratio", d.oil_circulation_ratio),
    )


def _condenser_to_dict(cond: CondenserParamsSI) -> dict[str, Any]:
    return {
        "is_transcritical_gas_cooler": cond.is_transcritical_gas_cooler,
        "p_high_pa": cond.p_high_pa,
        "t_cond_sat_k": cond.t_cond_sat_k,
        "subcooling_k": cond.subcooling_k,
        "outlet_temp_k": cond.outlet_temp_k,
        "heat_rejection_w": cond.heat_rejection_w,
        "internal_dp_pa": cond.internal_dp_pa,
    }


def _condenser_from_dict(data: Mapping[str, Any]) -> CondenserParamsSI:
    d = CondenserParamsSI()
    return CondenserParamsSI(
        is_transcritical_gas_cooler=data.get(
            "is_transcritical_gas_cooler", d.is_transcritical_gas_cooler
        ),
        p_high_pa=data.get("p_high_pa", d.p_high_pa),
        t_cond_sat_k=data.get("t_cond_sat_k", d.t_cond_sat_k),
        subcooling_k=data.get("subcooling_k", d.subcooling_k),
        outlet_temp_k=data.get("outlet_temp_k", d.outlet_temp_k),
        heat_rejection_w=data.get("heat_rejection_w", d.heat_rejection_w),
        internal_dp_pa=data.get("internal_dp_pa", d.internal_dp_pa),
    )


def _junction_to_dict(junc: JunctionParamsSI) -> dict[str, Any]:
    return {
        "junction_kind": junc.junction_kind.value,
        "reducer_cone_angle_deg": junc.reducer_cone_angle_deg,
        "auto_area_change_loss": junc.auto_area_change_loss,
        "extra_zeta": junc.extra_zeta,
    }


def _junction_from_dict(data: Mapping[str, Any]) -> JunctionParamsSI:
    d = JunctionParamsSI()
    return JunctionParamsSI(
        junction_kind=data.get("junction_kind", d.junction_kind),
        reducer_cone_angle_deg=data.get("reducer_cone_angle_deg", d.reducer_cone_angle_deg),
        auto_area_change_loss=data.get("auto_area_change_loss", d.auto_area_change_loss),
        extra_zeta=data.get("extra_zeta", d.extra_zeta),
    )


def _valve_to_dict(valve: ValveNodeParamsSI) -> dict[str, Any]:
    return {
        "valve_function": valve.valve_function.value,
        "loss_mode": valve.loss_mode.value,
        "kv_m3_h": valve.kv_m3_h,
        "zeta": valve.zeta,
        "leq_over_d": valve.leq_over_d,
        "max_working_pressure_pa": valve.max_working_pressure_pa,
        "is_open": valve.is_open,
    }


def _valve_from_dict(data: Mapping[str, Any]) -> ValveNodeParamsSI:
    d = ValveNodeParamsSI()
    return ValveNodeParamsSI(
        valve_function=data.get("valve_function", d.valve_function),
        loss_mode=data.get("loss_mode", d.loss_mode),
        kv_m3_h=data.get("kv_m3_h", d.kv_m3_h),
        zeta=data.get("zeta", d.zeta),
        leq_over_d=data.get("leq_over_d", d.leq_over_d),
        max_working_pressure_pa=data.get("max_working_pressure_pa", d.max_working_pressure_pa),
        is_open=data.get("is_open", d.is_open),
    )


def node_engineering_params_to_dict(params: NodeEngineeringParamsSI) -> dict[str, Any]:
    validated = validate_node_engineering_params_si(params)
    return {
        "device_kind": validated.device_kind.value,
        "evaporator": (
            _evaporator_to_dict(validated.evaporator)
            if validated.evaporator is not None
            else None
        ),
        "compressor": (
            _compressor_to_dict(validated.compressor)
            if validated.compressor is not None
            else None
        ),
        "condenser": (
            _condenser_to_dict(validated.condenser)
            if validated.condenser is not None
            else None
        ),
        "junction": (
            _junction_to_dict(validated.junction) if validated.junction is not None else None
        ),
        "valve": _valve_to_dict(validated.valve) if validated.valve is not None else None,
    }


def node_engineering_params_from_dict(
    payload: Mapping[str, Any] | None,
) -> NodeEngineeringParamsSI:
    if payload is None:
        return validate_node_engineering_params_si(NodeEngineeringParamsSI())
    if not isinstance(payload, Mapping):
        raise ElementParamsError(f"Expected Mapping or None, got {type(payload).__name__}")
    kind = _parse_enum(
        payload.get("device_kind", NodeDeviceKind.NONE), NodeDeviceKind, "device_kind"
    )
    if kind == NodeDeviceKind.NONE:
        return validate_node_engineering_params_si(
            NodeEngineeringParamsSI(device_kind=NodeDeviceKind.NONE)
        )

    def _sub_mapping(key: str) -> Mapping[str, Any]:
        raw = payload.get(key)
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            raise ElementParamsError(f"{key} must be a Mapping or None, got {type(raw).__name__}")
        return raw

    if kind == NodeDeviceKind.EVAPORATOR:
        obj = NodeEngineeringParamsSI(
            device_kind=kind, evaporator=_evaporator_from_dict(_sub_mapping("evaporator"))
        )
    elif kind == NodeDeviceKind.COMPRESSOR:
        obj = NodeEngineeringParamsSI(
            device_kind=kind, compressor=_compressor_from_dict(_sub_mapping("compressor"))
        )
    elif kind == NodeDeviceKind.CONDENSER:
        obj = NodeEngineeringParamsSI(
            device_kind=kind, condenser=_condenser_from_dict(_sub_mapping("condenser"))
        )
    elif kind == NodeDeviceKind.JUNCTION:
        obj = NodeEngineeringParamsSI(
            device_kind=kind, junction=_junction_from_dict(_sub_mapping("junction"))
        )
    else:
        obj = NodeEngineeringParamsSI(
            device_kind=kind, valve=_valve_from_dict(_sub_mapping("valve"))
        )
    return validate_node_engineering_params_si(obj)


def edge_engineering_params_to_dict(params: EdgeEngineeringParamsSI) -> dict[str, Any]:
    validated = validate_edge_engineering_params_si(params)
    return {
        "lock_diameter": validated.lock_diameter,
        "riser_mode": validated.riser_mode.value,
        "auxiliary_riser_pipe": (
            pipe_snapshot_to_dict(validated.auxiliary_riser_pipe)
            if validated.auxiliary_riser_pipe is not None
            else None
        ),
        "heat_gain_mode": validated.heat_gain_mode.value,
        "insulation_preset_id": validated.insulation_preset_id,
        "insulation_thickness_m": validated.insulation_thickness_m,
        "insulation_conductivity_w_m_k": validated.insulation_conductivity_w_m_k,
        "ambient_temp_k_override": validated.ambient_temp_k_override,
        "ambient_rh_override": validated.ambient_rh_override,
        "air_velocity_m_s_override": validated.air_velocity_m_s_override,
    }


def edge_engineering_params_from_dict(
    payload: Mapping[str, Any] | None,
) -> EdgeEngineeringParamsSI:
    if payload is None:
        return validate_edge_engineering_params_si(EdgeEngineeringParamsSI())
    if not isinstance(payload, Mapping):
        raise ElementParamsError(f"Expected Mapping or None, got {type(payload).__name__}")
    d = EdgeEngineeringParamsSI()
    raw_aux = payload.get("auxiliary_riser_pipe", d.auxiliary_riser_pipe)
    if raw_aux is None or isinstance(raw_aux, PipeSnapshotSI):
        aux_pipe = raw_aux
    elif isinstance(raw_aux, Mapping):
        aux_pipe = pipe_snapshot_from_dict(raw_aux)
    else:
        raise ElementParamsError(
            "auxiliary_riser_pipe must be Mapping, PipeSnapshotSI or None, "
            f"got {type(raw_aux).__name__}"
        )
    obj = EdgeEngineeringParamsSI(
        lock_diameter=payload.get("lock_diameter", d.lock_diameter),
        riser_mode=payload.get("riser_mode", d.riser_mode),
        auxiliary_riser_pipe=aux_pipe,
        heat_gain_mode=payload.get("heat_gain_mode", d.heat_gain_mode),
        insulation_preset_id=payload.get("insulation_preset_id", d.insulation_preset_id),
        insulation_thickness_m=payload.get("insulation_thickness_m", d.insulation_thickness_m),
        insulation_conductivity_w_m_k=payload.get(
            "insulation_conductivity_w_m_k", d.insulation_conductivity_w_m_k
        ),
        ambient_temp_k_override=payload.get(
            "ambient_temp_k_override", d.ambient_temp_k_override
        ),
        ambient_rh_override=payload.get("ambient_rh_override", d.ambient_rh_override),
        air_velocity_m_s_override=payload.get(
            "air_velocity_m_s_override", d.air_velocity_m_s_override
        ),
    )
    return validate_edge_engineering_params_si(obj)


@lru_cache(maxsize=256)
def _safe_p_sat_from_temp_si(
    fluid_name: str,
    t_sat_k: float,
    sat_ref: SaturationReference,
) -> float:
    try:
        return saturation_from_temperature_si(fluid_name, t_sat_k, sat_ref).p_sat_pa
    except ThermoError:
        meta = resolve_fluid(fluid_name)
        if not (meta.t_min_k <= t_sat_k < meta.t_crit_k):
            raise

        def _ref_t(p_pa: float) -> float:
            sat = saturation_from_pressure_si(fluid_name, p_pa)
            if sat_ref == SaturationReference.BUBBLE:
                return sat.t_bubble_k
            if sat_ref == SaturationReference.DEW:
                return sat.t_dew_k
            return 0.5 * (sat.t_bubble_k + sat.t_dew_k)

        # FIX: CoolProp PQ_INPUTS fails near p_crit for zeotropic mixtures like R448A
        p_hi = 0.92 * meta.p_crit_pa
        while p_hi > 10_000.0:
            try:
                t_hi = _ref_t(p_hi)
                break
            except ThermoError:
                p_hi *= 0.90
        else:
            raise

        p_lo = max(500.0, 1e-4 * meta.p_crit_pa)
        while p_lo < p_hi:
            try:
                t_lo = _ref_t(p_lo)
                break
            except ThermoError:
                p_lo *= 2.0
        else:
            raise

        if not (t_lo <= t_sat_k <= t_hi):
            raise
        lo, hi = p_lo, p_hi
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            if _ref_t(mid) < t_sat_k:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)


def _resolve_evap_pressure_pa(
    evap: EvaporatorParamsSI,
    fluid_name: str,
    sat_ref: SaturationReference,
    fallback_p_pa: float,
) -> float:
    if evap.p_evap_pa is not None:
        return evap.p_evap_pa
    if evap.t_evap_sat_k is not None:
        try:
            return _safe_p_sat_from_temp_si(fluid_name, evap.t_evap_sat_k, sat_ref)
        except ThermoError as exc:
            raise ElementParamsError(f"Failed evaporator saturation pressure: {exc}") from exc
    return fallback_p_pa


def resolve_evaporator_flow_si(
    evap: EvaporatorParamsSI,
    zone_params: ZoneEngineeringParamsSI,
    *,
    fluid_name: str | None = None,
    secondary_fluid: SecondaryFluidSpecSI | None = None,
    sat_ref: SaturationReference = SaturationReference.DEW,
    fallback_p_pa: float = 300_000.0,
) -> ResolvedEvaporatorFlowSI:
    v_evap = _validate_evaporator_params(evap)
    v_zone = validate_zone_engineering_params_si(zone_params)
    v_fallback_p = _check_positive(
        _check_finite_number(fallback_p_pa, "fallback_p_pa"), "fallback_p_pa"
    )
    parsed_sat_ref = _parse_enum(sat_ref, SaturationReference, "sat_ref")

    if not v_evap.is_enabled:
        return ResolvedEvaporatorFlowSI(
            mass_flow_kg_s=0.0,
            min_load_fraction=v_evap.min_load_fraction,
            outlet_temp_k=None,
            outlet_enthalpy_j_kg=None,
            p_evap_pa=None,
            warnings=(),
        )

    if v_evap.capacity_mode == EvaporatorCapacityMode.DIRECT_MASS_FLOW:
        if fluid_name is not None:
            p_evap = _resolve_evap_pressure_pa(v_evap, fluid_name, parsed_sat_ref, v_fallback_p)
            try:
                out_state = state_from_p_superheat_si(fluid_name, p_evap, v_evap.useful_superheat_k)
            except ThermoError as exc:
                raise ElementParamsError(f"Failed direct mass flow outlet state: {exc}") from exc
            return ResolvedEvaporatorFlowSI(
                mass_flow_kg_s=v_evap.direct_mass_flow_kg_s,
                min_load_fraction=v_evap.min_load_fraction,
                outlet_temp_k=out_state.t_k,
                outlet_enthalpy_j_kg=out_state.h_j_kg,
                p_evap_pa=p_evap,
                warnings=out_state.warnings,
            )
        return ResolvedEvaporatorFlowSI(
            mass_flow_kg_s=v_evap.direct_mass_flow_kg_s,
            min_load_fraction=v_evap.min_load_fraction,
            outlet_temp_k=None,
            outlet_enthalpy_j_kg=None,
            p_evap_pa=v_evap.p_evap_pa,
            warnings=(),
        )

    if secondary_fluid is not None:
        if not isinstance(secondary_fluid, SecondaryFluidSpecSI):
            raise ElementParamsError(
                f"Expected SecondaryFluidSpecSI, got {type(secondary_fluid).__name__}"
            )
        mass_frac = _check_non_negative(
            _check_finite_number(secondary_fluid.mass_fraction, "secondary_fluid.mass_fraction"),
            "secondary_fluid.mass_fraction",
        )
        try:
            sec_state = secondary_fluid_state_si(
                secondary_fluid.carrier,
                v_fallback_p,
                v_evap.secondary_supply_temp_k,
                mass_frac,
            )
            if v_evap.capacity_mode == EvaporatorCapacityMode.COOLING_POWER:
                m_dot = mass_flow_from_heat_power_si(
                    v_evap.cooling_capacity_w, sec_state.cp_j_kg_k, v_evap.secondary_delta_t_k
                )
            elif v_evap.capacity_mode == EvaporatorCapacityMode.SECONDARY_VOLUME_FLOW:
                m_dot = sec_state.rho_kg_m3 * v_evap.secondary_volume_flow_m3_s
            else:
                m_dot = v_evap.direct_mass_flow_kg_s
        except SecondaryFluidError as exc:
            raise ElementParamsError(f"Secondary fluid calculation failed: {exc}") from exc
        return ResolvedEvaporatorFlowSI(
            mass_flow_kg_s=m_dot,
            min_load_fraction=v_evap.min_load_fraction,
            outlet_temp_k=None,
            outlet_enthalpy_j_kg=None,
            p_evap_pa=None,
            warnings=(),
        )

    if fluid_name is not None and v_evap.capacity_mode == EvaporatorCapacityMode.COOLING_POWER:
        try:
            if v_evap.p_evap_pa is None and v_evap.t_evap_sat_k is not None:
                cb_p_evap: float | None = _safe_p_sat_from_temp_si(
                    fluid_name, v_evap.t_evap_sat_k, parsed_sat_ref
                )
                cb_t_evap: float | None = None
            else:
                cb_p_evap = v_evap.p_evap_pa
                cb_t_evap = v_evap.t_evap_sat_k

            # FIX: PUMPED_RECIRCULATION forbids high-side condenser liquid parameters
            if v_evap.cycle_mode == CycleMode.PUMPED_RECIRCULATION:
                cb_p_high: float | None = None
                cb_t_cond: float | None = None
                cb_t_liq: float | None = None
                cb_sc: float | None = None
            else:
                p_high = (
                    v_evap.liquid_p_high_pa_override
                    if v_evap.liquid_p_high_pa_override is not None
                    else v_zone.liquid_supply_p_high_pa
                )
                t_cond = (
                    v_evap.liquid_t_cond_sat_k_override
                    if v_evap.liquid_t_cond_sat_k_override is not None
                    else v_zone.liquid_supply_t_cond_sat_k
                )
                t_liq = (
                    v_evap.liquid_t_k_override
                    if v_evap.liquid_t_k_override is not None
                    else v_zone.liquid_supply_t_k
                )
                sc_k = (
                    v_evap.liquid_subcooling_k_override
                    if v_evap.liquid_subcooling_k_override is not None
                    else v_zone.liquid_supply_subcooling_k
                )
                if (
                    p_high is None
                    and t_cond is not None
                    and v_evap.cycle_mode == CycleMode.SUBCRITICAL_DX
                ):
                    cb_p_high = _safe_p_sat_from_temp_si(
                        fluid_name, t_cond, SaturationReference.DEW
                    )
                    cb_t_cond = None
                else:
                    cb_p_high = p_high
                    cb_t_cond = t_cond

                if t_liq is not None:
                    cb_t_liq = t_liq
                    cb_sc = None
                else:
                    cb_t_liq = None
                    cb_sc = sc_k

            cb_input = CycleBalanceInputSI(
                fluid_name=fluid_name,
                cooling_capacity_w=v_evap.cooling_capacity_w,
                mode=v_evap.cycle_mode,
                p_evap_pa=cb_p_evap,
                t_evap_sat_k=cb_t_evap,
                evap_sat_ref=parsed_sat_ref,
                p_high_pa=cb_p_high,
                t_cond_sat_k=cb_t_cond,
                cond_sat_ref=SaturationReference.DEW,
                subcooling_k=cb_sc,
                t_liquid_k=cb_t_liq,
                useful_superheat_k=v_evap.useful_superheat_k,
                recirculation_ratio=v_evap.recirculation_ratio,
            )
            res = solve_cycle_balance_si(cb_input)
        except (CycleBalanceError, ThermoError) as exc:
            raise ElementParamsError(f"Cycle balance failed: {exc}") from exc
        return ResolvedEvaporatorFlowSI(
            mass_flow_kg_s=res.mass_flow_kg_s,
            min_load_fraction=v_evap.min_load_fraction,
            outlet_temp_k=res.evap_outlet_state.t_k,
            outlet_enthalpy_j_kg=res.h_evap_out_j_kg,
            p_evap_pa=res.p_evap_pa,
            warnings=res.warnings,
        )

    raise ElementParamsError(
        "Insufficient evaporator parameters: provide fluid_name or secondary_fluid"
    )


def resolve_compressor_discharge_state_si(
    comp: CompressorParamsSI,
    fluid_name: str,
    *,
    sat_ref: SaturationReference = SaturationReference.DEW,
) -> ResolvedCompressorDischargeSI:
    v_comp = _validate_compressor_params(comp)
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        raise ElementParamsError("fluid_name must be a non-empty string")
    parsed_sat_ref = _parse_enum(sat_ref, SaturationReference, "sat_ref")

    try:
        if v_comp.suction_p_abs_pa is not None:
            p_suc = v_comp.suction_p_abs_pa
        elif v_comp.suction_t_sat_k is not None:
            p_suc = _safe_p_sat_from_temp_si(
                fluid_name, v_comp.suction_t_sat_k, parsed_sat_ref
            )
        else:
            raise ElementParamsError(
                "Either suction_p_abs_pa or suction_t_sat_k must be provided"
            )

        if v_comp.discharge_p_abs_pa is not None:
            p_dis = v_comp.discharge_p_abs_pa
        elif v_comp.discharge_t_sat_k is not None:
            p_dis = _safe_p_sat_from_temp_si(
                fluid_name, v_comp.discharge_t_sat_k, parsed_sat_ref
            )
        else:
            raise ElementParamsError(
                "Either discharge_p_abs_pa or discharge_t_sat_k must be provided"
            )

        if not (p_dis > p_suc):
            raise ElementParamsError(
                f"discharge pressure ({p_dis} Pa) must exceed suction pressure ({p_suc} Pa)"
            )

        if v_comp.discharge_mode == CompressorDischargeMode.DIRECT_TEMP:
            dis_state = state_from_pt_si(fluid_name, p_dis, v_comp.discharge_temp_k)
        else:
            suc_state = state_from_p_superheat_si(fluid_name, p_suc, v_comp.suction_superheat_k)
            meta = resolve_fluid(fluid_name)
            h_is = float(
                PropsSI("H", "P", p_dis, "S", suc_state.s_j_kg_k, meta.canonical_name)
            )
            h_dis = suc_state.h_j_kg + (h_is - suc_state.h_j_kg) / v_comp.isentropic_efficiency
            dis_state = state_from_ph_si(fluid_name, p_dis, h_dis)
    except ThermoError as exc:
        raise ElementParamsError(f"Compressor thermodynamic calculation failed: {exc}") from exc
    except ValueError as exc:
        if isinstance(exc, ElementParamsError):
            raise
        raise ElementParamsError(f"CoolProp evaluation error: {exc}") from exc

    return ResolvedCompressorDischargeSI(
        p_discharge_pa=p_dis,
        t_discharge_k=dis_state.t_k,
        h_discharge_j_kg=dis_state.h_j_kg,
        p_suction_pa=p_suc,
    )


def resolve_condenser_outlet_state_si(
    cond: CondenserParamsSI,
    fluid_name: str,
    *,
    sat_ref: SaturationReference = SaturationReference.BUBBLE,
) -> FluidStateSI:
    v_cond = _validate_condenser_params(cond)
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        raise ElementParamsError("fluid_name must be a non-empty string")
    parsed_sat_ref = _parse_enum(sat_ref, SaturationReference, "sat_ref")

    try:
        if v_cond.is_transcritical_gas_cooler:
            if v_cond.p_high_pa is None:
                raise ElementParamsError(
                    "p_high_pa is required when is_transcritical_gas_cooler is True"
                )
            return state_from_pt_si(fluid_name, v_cond.p_high_pa, v_cond.outlet_temp_k)

        if v_cond.p_high_pa is not None:
            p_high = v_cond.p_high_pa
        elif v_cond.t_cond_sat_k is not None:
            p_high = _safe_p_sat_from_temp_si(
                fluid_name, v_cond.t_cond_sat_k, parsed_sat_ref
            )
        else:
            raise ElementParamsError(
                "Either p_high_pa or t_cond_sat_k must be provided for subcritical condenser"
            )
        return state_from_p_subcooling_si(fluid_name, p_high, v_cond.subcooling_k)
    except ThermoError as exc:
        raise ElementParamsError(f"Condenser outlet calculation failed: {exc}") from exc


def resolve_valve_node_zeta_si(
    valve: ValveNodeParamsSI,
    inner_diameter_m: float,
    roughness_m: float = 1.5e-6,
) -> float:
    v_valve = _validate_valve_params(valve)
    d_in = _check_positive(
        _check_finite_number(inner_diameter_m, "inner_diameter_m"), "inner_diameter_m"
    )
    rough = _check_non_negative(
        _check_finite_number(roughness_m, "roughness_m"), "roughness_m"
    )
    if not v_valve.is_open:
        raise ElementParamsError("Valve is closed (is_open=False); resistance is undefined")

    if v_valve.loss_mode == ValveNodeLossMode.ZETA:
        return v_valve.zeta
    if v_valve.loss_mode == ValveNodeLossMode.LEQ_OVER_D:
        f_turb = crane_turbulent_friction_factor(d_in, rough)
        return f_turb * v_valve.leq_over_d
    return KV_ZETA_FACTOR_SI * (d_in**4) / (v_valve.kv_m3_h**2)


def resolve_edge_insulation_heat_si(
    edge_params: EdgeEngineeringParamsSI,
    zone_params: ZoneEngineeringParamsSI,
    *,
    pipe: PipeSnapshotSI,
    length_m: float,
    fluid_temp_k: float,
    manual_ambient_heat_w: float = 0.0,
) -> tuple[float, PipeInsulationResultSI | None]:
    v_edge = validate_edge_engineering_params_si(edge_params)
    v_zone = validate_zone_engineering_params_si(zone_params)
    if not isinstance(pipe, PipeSnapshotSI):
        raise ElementParamsError(f"Expected PipeSnapshotSI, got {type(pipe).__name__}")
    l_m = _check_positive(_check_finite_number(length_m, "length_m"), "length_m")
    t_fluid = _check_positive(_check_finite_number(fluid_temp_k, "fluid_temp_k"), "fluid_temp_k")
    q_man = _check_finite_number(manual_ambient_heat_w, "manual_ambient_heat_w")

    if v_edge.heat_gain_mode == EdgeHeatGainMode.MANUAL_WATTS:
        return (q_man, None)

    amb_t = (
        v_edge.ambient_temp_k_override
        if v_edge.ambient_temp_k_override is not None
        else v_zone.ambient_temp_k
    )
    amb_rh = (
        v_edge.ambient_rh_override
        if v_edge.ambient_rh_override is not None
        else v_zone.ambient_rh
    )
    amb_v = (
        v_edge.air_velocity_m_s_override
        if v_edge.air_velocity_m_s_override is not None
        else v_zone.ambient_air_velocity_m_s
    )
    ins_input = PipeInsulationInputSI(
        outer_diameter_m=pipe.outer_diameter_m,
        length_m=l_m,
        fluid_temp_k=t_fluid,
        ambient_temp_k=amb_t,
        relative_humidity=amb_rh,
        thickness_m=v_edge.insulation_thickness_m,
        conductivity_w_m_k=v_edge.insulation_conductivity_w_m_k,
        air_velocity_m_s=amb_v,
        inner_diameter_m=pipe.inner_diameter_m,
        dew_point_margin_k=v_zone.dew_point_margin_k,
    )
    try:
        res = evaluate_pipe_insulation_si(ins_input)
    except ThermalInsulationError as exc:
        raise ElementParamsError(f"Pipe insulation evaluation failed: {exc}") from exc
    return (res.ambient_heat_w, res)


def compute_diversified_edge_flow_si(
    sum_leaf_flows_kg_s: float,
    max_single_leaf_flow_kg_s: float,
    active_leaf_count: int,
    simultaneity_factor: float = 1.0,
) -> float:
    m_sum = _check_non_negative(
        _check_finite_number(sum_leaf_flows_kg_s, "sum_leaf_flows_kg_s"),
        "sum_leaf_flows_kg_s",
    )
    m_max = _check_non_negative(
        _check_finite_number(max_single_leaf_flow_kg_s, "max_single_leaf_flow_kg_s"),
        "max_single_leaf_flow_kg_s",
    )
    if isinstance(active_leaf_count, bool) or not isinstance(active_leaf_count, int):
        raise ElementParamsError(
            f"active_leaf_count must be an int, got {type(active_leaf_count).__name__}"
        )
    if active_leaf_count < 0:
        raise ElementParamsError(f"active_leaf_count must be >= 0, got {active_leaf_count}")
    sim = _check_finite_number(simultaneity_factor, "simultaneity_factor")
    if not (0.1 <= sim <= 1.0):
        raise ElementParamsError(f"simultaneity_factor must be in [0.1, 1.0], got {sim}")

    if active_leaf_count <= 1 or sim == 1.0 or m_sum == 0.0:
        return m_sum
    return max(m_max, sim * m_sum)