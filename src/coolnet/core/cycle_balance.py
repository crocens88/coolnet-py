"""Stateless evaporator energy balance and refrigerant mass flow calculations (SI)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from coolnet.core.thermo import (
    ExpectedPhase,
    FluidMetadata,
    FluidStateSI,
    PhaseRegion,
    SaturationReference,
    SaturationStateSI,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)
from coolnet.core.validation import (
    REL_TOLERANCE,
    ValidationIssue,
    ValidationSeverity,
    normalize_mass_flow_si,
)

_SATURATION_H_TOL_J_KG = 1e-3


class CycleBalanceError(ValueError):
    """Raised when cycle balance inputs or thermodynamic states are invalid."""


class CycleMode(StrEnum):
    """Supported evaporator cycle operating modes."""

    SUBCRITICAL_DX = "subcritical_dx"
    TRANSCRITICAL_DX = "transcritical_dx"
    PUMPED_RECIRCULATION = "pumped_recirculation"


@dataclass(frozen=True, slots=True)
class CycleBalanceInputSI:
    """Input specification for evaporator energy balance in SI units."""

    fluid_name: str
    cooling_capacity_w: float
    mode: CycleMode = CycleMode.SUBCRITICAL_DX
    p_evap_pa: float | None = None
    t_evap_sat_k: float | None = None
    evap_sat_ref: SaturationReference = SaturationReference.DEW
    p_high_pa: float | None = None
    t_cond_sat_k: float | None = None
    cond_sat_ref: SaturationReference = SaturationReference.DEW
    subcooling_k: float | None = None
    t_liquid_k: float | None = None
    useful_superheat_k: float = 0.0
    line_superheat_k: float = 0.0
    recirculation_ratio: float = 1.0


@dataclass(frozen=True, slots=True)
class CycleBalanceResultSI:
    """Computed evaporator energy balance and mass flow rates in SI units."""

    fluid: str
    mode: CycleMode
    cooling_capacity_w: float
    p_evap_pa: float
    evap_saturation: SaturationStateSI
    p_high_pa: float | None
    high_side_state: FluidStateSI | None
    evap_inlet_state: FluidStateSI
    evap_outlet_state: FluidStateSI
    suction_line_end_state: FluidStateSI | None
    h_evap_in_j_kg: float
    h_evap_out_j_kg: float
    specific_refrigeration_effect_j_kg: float
    evap_inlet_quality: float
    evap_outlet_quality: float | None
    mass_flow_kg_s: float
    evaporated_mass_flow_kg_s: float
    warnings: tuple[ValidationIssue, ...] = ()


def _validate_finite_number(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CycleBalanceError(f"Field '{name}' must be a finite real number.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise CycleBalanceError(f"Field '{name}' must be finite (got {value!r}).")
    return numeric


def _validate_request_numbers(request: CycleBalanceInputSI) -> None:
    q_w = _validate_finite_number("cooling_capacity_w", request.cooling_capacity_w)
    sh_useful = _validate_finite_number("useful_superheat_k", request.useful_superheat_k)
    sh_line = _validate_finite_number("line_superheat_k", request.line_superheat_k)
    n_rec = _validate_finite_number("recirculation_ratio", request.recirculation_ratio)

    if q_w < 0.0:
        raise CycleBalanceError("cooling_capacity_w must be >= 0.0 W.")
    if sh_useful < 0.0:
        raise CycleBalanceError("useful_superheat_k must be >= 0.0 K.")
    if sh_line < 0.0:
        raise CycleBalanceError("line_superheat_k must be >= 0.0 K.")
    if n_rec < 1.0:
        raise CycleBalanceError("recirculation_ratio must be >= 1.0.")

    optional_fields = (
        ("p_evap_pa", request.p_evap_pa),
        ("t_evap_sat_k", request.t_evap_sat_k),
        ("p_high_pa", request.p_high_pa),
        ("t_cond_sat_k", request.t_cond_sat_k),
        ("subcooling_k", request.subcooling_k),
        ("t_liquid_k", request.t_liquid_k),
    )
    for field_name, field_value in optional_fields:
        if field_value is not None:
            _validate_finite_number(field_name, field_value)

    if request.subcooling_k is not None and request.subcooling_k < 0.0:
        raise CycleBalanceError("subcooling_k must be >= 0.0 K.")


def _collect_warnings(
    base_warnings: list[ValidationIssue],
    states: tuple[FluidStateSI | None, ...],
) -> tuple[ValidationIssue, ...]:
    warnings = list(base_warnings)
    seen_messages: set[str] = set()
    for state in states:
        if state is None:
            continue
        for msg in state.warnings:
            if msg not in seen_messages:
                seen_messages.add(msg)
                warnings.append(
                    ValidationIssue(
                        field="thermo",
                        code="THERMO_WARNING",
                        message=msg,
                        severity=ValidationSeverity.WARNING,
                    )
                )
    return tuple(warnings)


def _resolve_evap_saturation(
    meta: FluidMetadata,
    request: CycleBalanceInputSI,
) -> SaturationStateSI:
    has_p = request.p_evap_pa is not None
    has_t = request.t_evap_sat_k is not None
    if has_p == has_t:
        raise CycleBalanceError("Specify exactly one of 'p_evap_pa' or 't_evap_sat_k'.")

    if request.p_evap_pa is not None:
        evap_sat = saturation_from_pressure_si(meta.canonical_name, request.p_evap_pa)
    else:
        assert request.t_evap_sat_k is not None
        evap_sat = saturation_from_temperature_si(
            meta.canonical_name,
            request.t_evap_sat_k,
            reference=request.evap_sat_ref,
        )

    if evap_sat.is_supercritical or evap_sat.p_sat_pa >= meta.p_crit_pa:
        raise CycleBalanceError(
            "Evaporating state is supercritical; boiling cannot occur in the evaporator."
        )
    return evap_sat


def _solve_dx_evaporator(
    meta: FluidMetadata,
    request: CycleBalanceInputSI,
    evap_sat: SaturationStateSI,
    p_high_pa: float,
    high_side_state: FluidStateSI,
    base_warnings: list[ValidationIssue],
) -> CycleBalanceResultSI:
    h_in = high_side_state.h_j_kg
    if h_in >= evap_sat.h_vap_j_kg:
        raise CycleBalanceError(
            "Isenthalpic expansion produces complete flash vapor (h_in >= h_vap at p_evap)."
        )

    if abs(h_in - evap_sat.h_liq_j_kg) <= _SATURATION_H_TOL_J_KG:
        evap_inlet_state = state_from_p_subcooling_si(meta.canonical_name, evap_sat.p_sat_pa, 0.0)
        evap_inlet_quality = 0.0
    elif h_in < evap_sat.h_liq_j_kg:
        evap_inlet_state = state_from_ph_si(meta.canonical_name, evap_sat.p_sat_pa, h_in)
        evap_inlet_quality = 0.0
    else:
        evap_inlet_state = state_from_ph_si(meta.canonical_name, evap_sat.p_sat_pa, h_in)
        latent_h = evap_sat.h_vap_j_kg - evap_sat.h_liq_j_kg
        if latent_h <= 0.0:
            raise CycleBalanceError("Evaporator latent heat must be strictly positive.")
        evap_inlet_quality = (h_in - evap_sat.h_liq_j_kg) / latent_h

    evap_outlet_state = state_from_p_superheat_si(
        meta.canonical_name,
        evap_sat.p_sat_pa,
        request.useful_superheat_k,
    )
    suction_line_end_state = state_from_p_superheat_si(
        meta.canonical_name,
        evap_sat.p_sat_pa,
        request.useful_superheat_k + request.line_superheat_k,
    )
    evap_outlet_quality = 1.0 if request.useful_superheat_k == 0.0 else None

    h_out = evap_outlet_state.h_j_kg
    delta_h = h_out - h_in
    if delta_h <= 0.0:
        raise CycleBalanceError("Specific refrigeration effect (h_out - h_in) must be > 0.")

    mass_flow = normalize_mass_flow_si(request.cooling_capacity_w / delta_h)
    warnings = _collect_warnings(
        base_warnings,
        (high_side_state, evap_inlet_state, evap_outlet_state, suction_line_end_state),
    )

    return CycleBalanceResultSI(
        fluid=meta.canonical_name,
        mode=request.mode,
        cooling_capacity_w=float(request.cooling_capacity_w),
        p_evap_pa=evap_sat.p_sat_pa,
        evap_saturation=evap_sat,
        p_high_pa=p_high_pa,
        high_side_state=high_side_state,
        evap_inlet_state=evap_inlet_state,
        evap_outlet_state=evap_outlet_state,
        suction_line_end_state=suction_line_end_state,
        h_evap_in_j_kg=h_in,
        h_evap_out_j_kg=h_out,
        specific_refrigeration_effect_j_kg=delta_h,
        evap_inlet_quality=evap_inlet_quality,
        evap_outlet_quality=evap_outlet_quality,
        mass_flow_kg_s=mass_flow,
        evaporated_mass_flow_kg_s=mass_flow,
        warnings=warnings,
    )


def _solve_subcritical_dx(
    meta: FluidMetadata,
    request: CycleBalanceInputSI,
    evap_sat: SaturationStateSI,
) -> CycleBalanceResultSI:
    has_p_high = request.p_high_pa is not None
    has_t_cond = request.t_cond_sat_k is not None
    if has_p_high == has_t_cond:
        raise CycleBalanceError(
            "SUBCRITICAL_DX requires exactly one of 'p_high_pa' or 't_cond_sat_k'."
        )
    if request.subcooling_k is not None and request.t_liquid_k is not None:
        raise CycleBalanceError("Cannot specify both 'subcooling_k' and 't_liquid_k'.")

    if request.p_high_pa is not None:
        cond_sat = saturation_from_pressure_si(meta.canonical_name, request.p_high_pa)
    else:
        assert request.t_cond_sat_k is not None
        cond_sat = saturation_from_temperature_si(
            meta.canonical_name,
            request.t_cond_sat_k,
            reference=request.cond_sat_ref,
        )

    if cond_sat.is_supercritical or cond_sat.p_sat_pa >= meta.p_crit_pa:
        raise CycleBalanceError(
            "High-side pressure is supercritical; use CycleMode.TRANSCRITICAL_DX instead."
        )
    if cond_sat.p_sat_pa <= evap_sat.p_sat_pa:
        raise CycleBalanceError("High-side pressure must exceed evaporating pressure.")

    base_warnings: list[ValidationIssue] = []
    if request.t_liquid_k is not None:
        high_side_state = state_from_pt_si(
            meta.canonical_name,
            cond_sat.p_sat_pa,
            request.t_liquid_k,
            expected_phase=ExpectedPhase.LIQUID,
        )
        max_liq_h = cond_sat.h_liq_j_kg * (1.0 + REL_TOLERANCE) + _SATURATION_H_TOL_J_KG
        valid_liquid_phases = (PhaseRegion.SUBCOOLED_LIQUID, PhaseRegion.SATURATED_LIQUID)
        if high_side_state.phase not in valid_liquid_phases or high_side_state.h_j_kg > max_liq_h:
            raise CycleBalanceError(
                "Vapor detected before expansion device; liquid state is required."
            )
    else:
        sc = 0.0 if request.subcooling_k is None else request.subcooling_k
        high_side_state = state_from_p_subcooling_si(meta.canonical_name, cond_sat.p_sat_pa, sc)
        if sc == 0.0:
            base_warnings.append(
                ValidationIssue(
                    field="subcooling_k",
                    code="ZERO_SUBCOOLING",
                    message="Zero liquid subcooling before expansion device risks flash gas.",
                    severity=ValidationSeverity.WARNING,
                )
            )

    return _solve_dx_evaporator(
        meta=meta,
        request=request,
        evap_sat=evap_sat,
        p_high_pa=cond_sat.p_sat_pa,
        high_side_state=high_side_state,
        base_warnings=base_warnings,
    )


def _solve_transcritical_dx(
    meta: FluidMetadata,
    request: CycleBalanceInputSI,
    evap_sat: SaturationStateSI,
) -> CycleBalanceResultSI:
    if request.t_cond_sat_k is not None or request.subcooling_k is not None:
        raise CycleBalanceError(
            "TRANSCRITICAL_DX forbids 't_cond_sat_k' and 'subcooling_k'."
        )
    if request.p_high_pa is None or request.t_liquid_k is None:
        raise CycleBalanceError(
            "TRANSCRITICAL_DX requires both 'p_high_pa' and 't_liquid_k'."
        )
    if request.p_high_pa < meta.p_crit_pa:
        raise CycleBalanceError(
            "TRANSCRITICAL_DX requires p_high_pa >= critical pressure."
        )
    if request.p_high_pa <= evap_sat.p_sat_pa:
        raise CycleBalanceError("High-side pressure must exceed evaporating pressure.")

    high_side_state = state_from_pt_si(meta.canonical_name, request.p_high_pa, request.t_liquid_k)
    return _solve_dx_evaporator(
        meta=meta,
        request=request,
        evap_sat=evap_sat,
        p_high_pa=float(request.p_high_pa),
        high_side_state=high_side_state,
        base_warnings=[],
    )


def _solve_pumped_recirculation(
    meta: FluidMetadata,
    request: CycleBalanceInputSI,
    evap_sat: SaturationStateSI,
) -> CycleBalanceResultSI:
    if (
        request.p_high_pa is not None
        or request.t_cond_sat_k is not None
        or request.t_liquid_k is not None
    ):
        raise CycleBalanceError(
            "PUMPED_RECIRCULATION forbids 'p_high_pa', 't_cond_sat_k', and 't_liquid_k'."
        )
    if request.useful_superheat_k != 0.0 or request.line_superheat_k != 0.0:
        raise CycleBalanceError(
            "PUMPED_RECIRCULATION requires useful_superheat_k == 0 and line_superheat_k == 0."
        )

    sc = 0.0 if request.subcooling_k is None else request.subcooling_k
    evap_inlet_state = state_from_p_subcooling_si(meta.canonical_name, evap_sat.p_sat_pa, sc)
    h_in = evap_inlet_state.h_j_kg
    evap_inlet_quality = 0.0

    delta_h_evap = evap_sat.h_vap_j_kg - h_in
    if delta_h_evap <= 0.0:
        raise CycleBalanceError("Evaporative enthalpy difference (h_vap - h_in) must be > 0.")

    n_rec = float(request.recirculation_ratio)
    delta_h = delta_h_evap / n_rec
    h_out = h_in + delta_h

    raw_evap_flow = request.cooling_capacity_w / delta_h_evap
    evaporated_mass_flow = normalize_mass_flow_si(raw_evap_flow)
    mass_flow = normalize_mass_flow_si(n_rec * raw_evap_flow)

    if abs(h_out - evap_sat.h_vap_j_kg) <= _SATURATION_H_TOL_J_KG:
        evap_outlet_state = state_from_p_superheat_si(meta.canonical_name, evap_sat.p_sat_pa, 0.0)
        evap_outlet_quality = 1.0
    else:
        evap_outlet_state = state_from_ph_si(meta.canonical_name, evap_sat.p_sat_pa, h_out)
        if h_out <= evap_sat.h_liq_j_kg:
            evap_outlet_quality = 0.0
        else:
            latent_h = evap_sat.h_vap_j_kg - evap_sat.h_liq_j_kg
            if latent_h <= 0.0:
                raise CycleBalanceError("Evaporator latent heat must be strictly positive.")
            evap_outlet_quality = (h_out - evap_sat.h_liq_j_kg) / latent_h

    warnings = _collect_warnings([], (evap_inlet_state, evap_outlet_state))
    return CycleBalanceResultSI(
        fluid=meta.canonical_name,
        mode=request.mode,
        cooling_capacity_w=float(request.cooling_capacity_w),
        p_evap_pa=evap_sat.p_sat_pa,
        evap_saturation=evap_sat,
        p_high_pa=None,
        high_side_state=None,
        evap_inlet_state=evap_inlet_state,
        evap_outlet_state=evap_outlet_state,
        suction_line_end_state=None,
        h_evap_in_j_kg=h_in,
        h_evap_out_j_kg=h_out,
        specific_refrigeration_effect_j_kg=delta_h,
        evap_inlet_quality=evap_inlet_quality,
        evap_outlet_quality=evap_outlet_quality,
        mass_flow_kg_s=mass_flow,
        evaporated_mass_flow_kg_s=evaporated_mass_flow,
        warnings=warnings,
    )


def solve_cycle_balance_si(request: CycleBalanceInputSI) -> CycleBalanceResultSI:
    """Solve evaporator energy balance and refrigerant mass flow in SI units."""
    _validate_request_numbers(request)

    try:
        meta = resolve_fluid(request.fluid_name)
        evap_sat = _resolve_evap_saturation(meta, request)

        if request.mode is CycleMode.SUBCRITICAL_DX:
            return _solve_subcritical_dx(meta, request, evap_sat)
        if request.mode is CycleMode.TRANSCRITICAL_DX:
            return _solve_transcritical_dx(meta, request, evap_sat)
        if request.mode is CycleMode.PUMPED_RECIRCULATION:
            return _solve_pumped_recirculation(meta, request, evap_sat)
    except ThermoError as exc:
        raise CycleBalanceError(str(exc)) from exc

    raise CycleBalanceError(f"Unsupported cycle mode: {request.mode!r}.")