# PATCH (QA M3): Dodano cisnieniowy fallback wyznaczania dolnej granicy nasycenia w
# _saturation_bounds_si oraz bezposredni odczyt nasycenia dla p_in - delta_p_friction_pa.
# Naprawia to blad wyznaczania krzywej nasycenia dla mieszanin zeotropowych (.mix), dla ktorych
# CoolProp odrzuca wywolania QT_INPUTS w poblizu dolnej granicy temperatury.

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from coolnet.core.pipe_solver import PipeSegmentRunResultSI
from coolnet.core.thermo import (
    FluidMetadata,
    SaturationReference,
    SaturationStateSI,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
    saturation_from_temperature_si,
    state_from_ph_si,
)
from coolnet.core.validation import (
    LENGTH_TOLERANCE_M,
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    STANDARD_GRAVITY_M_S2,
    ValidationIssue,
    ValidationSeverity,
)


class RefrigerationDiagError(ValueError):
    """Błąd walidacji lub obliczeń diagnostyki chłodniczej."""


DEFAULT_OIL_DENSITY_KG_M3: Final[float] = 950.0
RISER_SLOPE_THRESHOLD: Final[float] = 0.02
WALLIS_JG_STAR_RISER: Final[float] = 0.80
WALLIS_JG_STAR_HORIZONTAL: Final[float] = 0.50
MIN_OIL_VELOCITY_FLOOR_M_S: Final[float] = 1.0
DEFAULT_MIN_SUBCOOLING_K: Final[float] = 2.0
FLASH_PRESSURE_TOL_PA: Final[float] = 0.1
FLASH_PRESSURE_MAX_ITER: Final[int] = 60


class PipelineZone(StrEnum):
    SUCTION = "suction"
    DISCHARGE = "discharge"
    LIQUID = "liquid"
    CONDENSATE_DRAIN = "condensate_drain"
    TWO_PHASE = "two_phase"
    SECONDARY_FLUID = "secondary_fluid"


class PipeOrientation(StrEnum):
    RISER = "riser"
    HORIZONTAL_OR_DOWN = "horizontal_or_down"


@dataclass(frozen=True, slots=True)
class ZoneDesignCriteriaSI:
    zone: PipelineZone
    max_delta_t_sat_k: float | None
    min_subcooling_k: float | None
    max_velocity_m_s: float
    check_oil_return: bool
    oil_density_kg_m3: float = DEFAULT_OIL_DENSITY_KG_M3
    wallis_jg_riser: float = WALLIS_JG_STAR_RISER
    wallis_jg_horizontal: float = WALLIS_JG_STAR_HORIZONTAL
    min_oil_velocity_floor_m_s: float = MIN_OIL_VELOCITY_FLOOR_M_S
    sat_reference: SaturationReference | None = None


@dataclass(frozen=True, slots=True)
class SaturationDropResultSI:
    fluid: str | None
    sat_reference: SaturationReference | None
    t_sat_in_k: float | None
    t_sat_out_k: float | None
    delta_t_sat_tot_k: float | None
    delta_t_sat_friction_k: float | None
    subcooling_in_k: float | None
    subcooling_out_k: float | None
    p_flash_pa: float | None
    flash_pressure_margin_pa: float | None
    missing_subcooling_k: float | None
    has_flash_gas: bool
    is_delta_t_sat_ok: bool
    is_subcooling_ok: bool
    issues: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class VelocityOilResultSI:
    orientation: PipeOrientation
    v_min_nominal_m_s: float
    v_max_nominal_m_s: float
    v_min_part_load_m_s: float
    v_max_limit_m_s: float
    is_max_velocity_ok: bool
    oil_return_checked: bool
    v_min_oil_m_s: float | None
    wallis_jg_star_nominal: float | None
    wallis_jg_star_part_load: float | None
    is_oil_return_nominal_ok: bool
    is_oil_return_part_load_ok: bool
    issues: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class SegmentDiagnosticsResultSI:
    zone: PipelineZone
    criteria: ZoneDesignCriteriaSI
    saturation_diag: SaturationDropResultSI
    velocity_oil_diag: VelocityOilResultSI
    is_all_ok: bool
    issues: tuple[ValidationIssue, ...] = ()


def _require_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RefrigerationDiagError(f"Parametr '{name}' musi być liczbą rzeczywistą.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise RefrigerationDiagError(f"Parametr '{name}' musi być skończony (nie NaN/inf).")
    return numeric


def _resolve_fluid_safe(fluid_name: str) -> FluidMetadata:
    try:
        return resolve_fluid(fluid_name)
    except ThermoError as exc:
        raise RefrigerationDiagError(f"Nieprawidłowy czynnik '{fluid_name}': {exc}") from exc


def _saturation_bounds_si(meta: FluidMetadata) -> tuple[SaturationStateSI, SaturationStateSI]:
    sat_lo: SaturationStateSI | None = None
    for delta in (0.5, 2.0, 5.0, 15.0):
        t_try = max(meta.t_min_k + delta, 50.5)
        try:
            sat_lo = saturation_from_temperature_si(
                meta.canonical_name, t_try, reference=SaturationReference.BUBBLE
            )
            break
        except ThermoError:
            continue
    if sat_lo is None:
        for p_try in (500.0, 1_000.0, 2_000.0, 5_000.0, 10_000.0, 20_000.0, 50_000.0, 100_000.0):
            if p_try >= meta.p_crit_pa:
                break
            try:
                candidate = saturation_from_pressure_si(meta.canonical_name, p_try)
            except ThermoError:
                continue
            if not candidate.is_supercritical:
                sat_lo = candidate
                break
    if sat_lo is None:
        raise RefrigerationDiagError(
            f"Nie udało się wyznaczyć dolnej granicy nasycenia dla '{meta.canonical_name}'."
        )

    sat_hi: SaturationStateSI | None = None
    for factor in (0.999, 0.995, 0.99, 0.98, 0.95):
        try:
            candidate = saturation_from_pressure_si(meta.canonical_name, meta.p_crit_pa * factor)
        except ThermoError:
            continue
        if not candidate.is_supercritical:
            sat_hi = candidate
            break
    if sat_hi is None:
        raise RefrigerationDiagError(
            f"Nie udało się wyznaczyć górnej granicy nasycenia dla '{meta.canonical_name}'."
        )
    return sat_lo, sat_hi


def _extract_t_sat(sat: SaturationStateSI, ref: SaturationReference) -> float:
    if ref == SaturationReference.DEW:
        return sat.t_dew_k
    if ref == SaturationReference.BUBBLE:
        return sat.t_bubble_k
    return 0.5 * (sat.t_bubble_k + sat.t_dew_k)


def default_zone_criteria_si(
    zone: PipelineZone, fluid_name: str | None = None
) -> ZoneDesignCriteriaSI:
    if not isinstance(zone, PipelineZone):
        raise RefrigerationDiagError(f"Nieznana strefa rurociągu: {zone!r}.")

    canonical: str | None = None
    if fluid_name is not None and zone != PipelineZone.SECONDARY_FLUID:
        canonical = _resolve_fluid_safe(fluid_name).canonical_name

    is_r744 = canonical in {"R744", "CO2"}
    is_r717 = canonical in {"R717", "NH3"}

    if zone == PipelineZone.SUCTION:
        return ZoneDesignCriteriaSI(
            zone=zone,
            max_delta_t_sat_k=1.0,
            min_subcooling_k=None,
            max_velocity_m_s=10.0 if is_r744 else 15.0,
            check_oil_return=not is_r717,
            sat_reference=SaturationReference.DEW,
        )
    if zone == PipelineZone.DISCHARGE:
        return ZoneDesignCriteriaSI(
            zone=zone,
            max_delta_t_sat_k=1.0,
            min_subcooling_k=None,
            max_velocity_m_s=12.0 if is_r744 else 18.0,
            check_oil_return=not is_r717,
            sat_reference=SaturationReference.DEW,
        )
    if zone == PipelineZone.LIQUID:
        return ZoneDesignCriteriaSI(
            zone=zone,
            max_delta_t_sat_k=0.5,
            min_subcooling_k=DEFAULT_MIN_SUBCOOLING_K,
            max_velocity_m_s=1.5,
            check_oil_return=False,
            sat_reference=SaturationReference.BUBBLE,
        )
    if zone == PipelineZone.CONDENSATE_DRAIN:
        return ZoneDesignCriteriaSI(
            zone=zone,
            max_delta_t_sat_k=None,
            min_subcooling_k=None,
            max_velocity_m_s=0.5,
            check_oil_return=False,
            sat_reference=SaturationReference.BUBBLE,
        )
    if zone == PipelineZone.TWO_PHASE:
        return ZoneDesignCriteriaSI(
            zone=zone,
            max_delta_t_sat_k=None,
            min_subcooling_k=None,
            max_velocity_m_s=15.0,
            check_oil_return=False,
            sat_reference=SaturationReference.DEW,
        )
    return ZoneDesignCriteriaSI(
        zone=zone,
        max_delta_t_sat_k=None,
        min_subcooling_k=None,
        max_velocity_m_s=2.0,
        check_oil_return=False,
        sat_reference=None,
    )


def classify_pipe_orientation(length_m: float, elevation_change_m: float) -> PipeOrientation:
    length = _require_finite(length_m, "length_m")
    dz = _require_finite(elevation_change_m, "elevation_change_m")
    if length < 0.0:
        raise RefrigerationDiagError("Długość odcinka 'length_m' nie może być ujemna.")
    if abs(dz) > length + LENGTH_TOLERANCE_M:
        raise RefrigerationDiagError("Zmiana wysokości '|elevation_change_m|' przekracza długość.")
    if length > LENGTH_TOLERANCE_M and (dz / length) > RISER_SLOPE_THRESHOLD:
        return PipeOrientation.RISER
    return PipeOrientation.HORIZONTAL_OR_DOWN


def compute_flash_pressure_si(fluid_name: str, enthalpy_j_kg: float) -> float:
    h_target = _require_finite(enthalpy_j_kg, "enthalpy_j_kg")
    meta = _resolve_fluid_safe(fluid_name)
    sat_lo, sat_hi = _saturation_bounds_si(meta)

    p_lo, h_lo = sat_lo.p_sat_pa, sat_lo.h_liq_j_kg
    p_hi, h_hi = sat_hi.p_sat_pa, sat_hi.h_liq_j_kg
    if h_target <= h_lo:
        return p_lo
    if h_target >= h_hi:
        return p_hi

    for _ in range(FLASH_PRESSURE_MAX_ITER):
        if p_hi - p_lo <= FLASH_PRESSURE_TOL_PA:
            break
        p_mid = 0.5 * (p_lo + p_hi)
        try:
            sat_mid = saturation_from_pressure_si(meta.canonical_name, p_mid)
        except ThermoError as exc:
            raise RefrigerationDiagError(f"Błąd nasycenia przy p={p_mid} Pa: {exc}") from exc
        if sat_mid.h_liq_j_kg < h_target:
            p_lo = p_mid
        else:
            p_hi = p_mid
    return 0.5 * (p_lo + p_hi)


def _empty_saturation_result(
    fluid: str | None = None, sat_reference: SaturationReference | None = None
) -> SaturationDropResultSI:
    return SaturationDropResultSI(
        fluid=fluid,
        sat_reference=sat_reference,
        t_sat_in_k=None,
        t_sat_out_k=None,
        delta_t_sat_tot_k=None,
        delta_t_sat_friction_k=None,
        subcooling_in_k=None,
        subcooling_out_k=None,
        p_flash_pa=None,
        flash_pressure_margin_pa=None,
        missing_subcooling_k=None,
        has_flash_gas=False,
        is_delta_t_sat_ok=True,
        is_subcooling_ok=True,
        issues=(),
    )


def evaluate_saturation_and_subcooling_si(
    *,
    fluid_name: str | None,
    zone: PipelineZone,
    p_in_pa: float,
    p_out_pa: float,
    delta_p_friction_pa: float,
    enthalpy_j_kg: float | None = None,
    criteria: ZoneDesignCriteriaSI | None = None,
) -> SaturationDropResultSI:
    if not isinstance(zone, PipelineZone):
        raise RefrigerationDiagError(f"Nieznana strefa rurociągu: {zone!r}.")
    p_in = _require_finite(p_in_pa, "p_in_pa")
    p_out = _require_finite(p_out_pa, "p_out_pa")
    dp_fric = _require_finite(delta_p_friction_pa, "delta_p_friction_pa")
    if p_in <= 0.0 or p_out <= 0.0:
        raise RefrigerationDiagError("Ciśnienia 'p_in_pa' i 'p_out_pa' muszą być dodatnie.")
    if dp_fric < 0.0:
        raise RefrigerationDiagError("Strata tarciowa 'delta_p_friction_pa' nie może być ujemna.")
    h_val = _require_finite(enthalpy_j_kg, "enthalpy_j_kg") if enthalpy_j_kg is not None else None

    if zone == PipelineZone.SECONDARY_FLUID or fluid_name is None:
        return _empty_saturation_result()

    meta = _resolve_fluid_safe(fluid_name)
    default_crit = default_zone_criteria_si(zone, meta.canonical_name)
    crit = criteria if criteria is not None else default_crit
    ref = crit.sat_reference if crit.sat_reference is not None else default_crit.sat_reference
    if ref is None:
        ref = SaturationReference.DEW

    if p_in >= meta.p_crit_pa or p_out >= meta.p_crit_pa:
        return _empty_saturation_result(fluid=meta.canonical_name, sat_reference=ref)

    try:
        sat_in = saturation_from_pressure_si(meta.canonical_name, p_in)
        sat_out = saturation_from_pressure_si(meta.canonical_name, p_out)
    except ThermoError as exc:
        raise RefrigerationDiagError(f"Błąd wyznaczenia nasycenia: {exc}") from exc

    if sat_in.is_supercritical or sat_out.is_supercritical:
        return _empty_saturation_result(fluid=meta.canonical_name, sat_reference=ref)

    t_sat_in = _extract_t_sat(sat_in, ref)
    t_sat_out = _extract_t_sat(sat_out, ref)
    delta_t_sat_tot = t_sat_in - t_sat_out

    if dp_fric == 0.0:
        delta_t_sat_f = 0.0
    else:
        p_fric_candidate = p_in - dp_fric
        sat_fric: SaturationStateSI | None = None
        if p_fric_candidate > 0.0:
            try:
                sat_fric = saturation_from_pressure_si(meta.canonical_name, p_fric_candidate)
            except ThermoError:
                sat_fric = None
        if sat_fric is None:
            sat_lo, _ = _saturation_bounds_si(meta)
            p_fric_out = max(sat_lo.p_sat_pa, p_fric_candidate)
            try:
                sat_fric = saturation_from_pressure_si(meta.canonical_name, p_fric_out)
            except ThermoError as exc:
                raise RefrigerationDiagError(
                    f"Błąd nasycenia dla składowej tarciowej: {exc}"
                ) from exc
        delta_t_sat_f = t_sat_in - _extract_t_sat(sat_fric, ref)

    issues: list[ValidationIssue] = []
    is_delta_t_sat_ok = True
    if crit.max_delta_t_sat_k is not None:
        metric = delta_t_sat_f if zone == PipelineZone.LIQUID else delta_t_sat_tot
        if metric > crit.max_delta_t_sat_k:
            is_delta_t_sat_ok = False
            issues.append(
                ValidationIssue(
                    field="delta_t_sat",
                    code="DELTA_T_SAT_EXCEEDED",
                    message=(
                        f"Przekroczono dopuszczalny spadek dT_sat "
                        f"({metric:.3f} K > {crit.max_delta_t_sat_k:.3f} K)."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )

    sc_in: float | None = None
    sc_out: float | None = None
    p_flash: float | None = None
    flash_margin: float | None = None
    missing_sc: float | None = None
    has_flash_gas = False
    is_subcooling_ok = True

    if zone == PipelineZone.LIQUID and h_val is not None:
        p_flash = compute_flash_pressure_si(meta.canonical_name, h_val)
        flash_margin = p_out - p_flash
        if h_val < sat_in.h_liq_j_kg:
            try:
                state_in = state_from_ph_si(meta.canonical_name, p_in, h_val)
            except ThermoError as exc:
                raise RefrigerationDiagError(f"Błąd stanu p-h na wlocie: {exc}") from exc
            sc_in = max(0.0, sat_in.t_bubble_k - state_in.t_k)
        else:
            sc_in = 0.0

        min_sc = crit.min_subcooling_k or 0.0
        if p_out <= p_flash or h_val >= sat_out.h_liq_j_kg:
            has_flash_gas = True
            sc_out = 0.0
            is_subcooling_ok = False
            try:
                t_flash = saturation_from_pressure_si(meta.canonical_name, p_flash).t_bubble_k
            except ThermoError as exc:
                raise RefrigerationDiagError(f"Błąd temperatury wrzenia p_flash: {exc}") from exc
            missing_sc = max(0.0, t_flash - (sat_out.t_bubble_k - min_sc))
            issues.append(
                ValidationIssue(
                    field="subcooling",
                    code="FLASH_GAS_DETECTED",
                    message=(
                        f"Wykryto odparowanie wtórne (p_out={p_out:.1f} Pa <= "
                        f"p_flash={p_flash:.1f} Pa; brakuje {missing_sc:.2f} K dochłodzenia)."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )
        else:
            try:
                state_out = state_from_ph_si(meta.canonical_name, p_out, h_val)
            except ThermoError as exc:
                raise RefrigerationDiagError(f"Błąd stanu p-h na wylocie: {exc}") from exc
            sc_out = max(0.0, sat_out.t_bubble_k - state_out.t_k)
            missing_sc = max(0.0, min_sc - sc_out)
            if crit.min_subcooling_k is not None and sc_out < crit.min_subcooling_k:
                is_subcooling_ok = False
                issues.append(
                    ValidationIssue(
                        field="subcooling",
                        code="LOW_SUBCOOLING_MARGIN",
                        message=(
                            f"Niski zapas dochłodzenia na wylocie "
                            f"({sc_out:.2f} K < {crit.min_subcooling_k:.2f} K)."
                        ),
                        severity=ValidationSeverity.WARNING,
                    )
                )

    return SaturationDropResultSI(
        fluid=meta.canonical_name,
        sat_reference=ref,
        t_sat_in_k=t_sat_in,
        t_sat_out_k=t_sat_out,
        delta_t_sat_tot_k=delta_t_sat_tot,
        delta_t_sat_friction_k=delta_t_sat_f,
        subcooling_in_k=sc_in,
        subcooling_out_k=sc_out,
        p_flash_pa=p_flash,
        flash_pressure_margin_pa=flash_margin,
        missing_subcooling_k=missing_sc,
        has_flash_gas=has_flash_gas,
        is_delta_t_sat_ok=is_delta_t_sat_ok,
        is_subcooling_ok=is_subcooling_ok,
        issues=tuple(issues),
    )


def evaluate_velocity_and_oil_return_si(
    *,
    zone: PipelineZone,
    inner_diameter_m: float,
    length_m: float,
    elevation_change_m: float,
    rho_kg_m3: float,
    v_min_nominal_m_s: float,
    v_max_nominal_m_s: float,
    fluid_name: str | None = None,
    min_load_fraction: float = 1.0,
    mass_flow_kg_s: float | None = None,
    criteria: ZoneDesignCriteriaSI | None = None,
) -> VelocityOilResultSI:
    d_w = _require_finite(inner_diameter_m, "inner_diameter_m")
    length = _require_finite(length_m, "length_m")
    dz = _require_finite(elevation_change_m, "elevation_change_m")
    rho = _require_finite(rho_kg_m3, "rho_kg_m3")
    v_min = _require_finite(v_min_nominal_m_s, "v_min_nominal_m_s")
    v_max = _require_finite(v_max_nominal_m_s, "v_max_nominal_m_s")
    load_frac = _require_finite(min_load_fraction, "min_load_fraction")
    m_dot = (
        _require_finite(mass_flow_kg_s, "mass_flow_kg_s")
        if mass_flow_kg_s is not None
        else None
    )

    if d_w <= 0.0:
        raise RefrigerationDiagError("Średnica 'inner_diameter_m' musi być dodatnia.")
    if rho <= 0.0:
        raise RefrigerationDiagError("Gęstość 'rho_kg_m3' musi być dodatnia.")
    if v_min < 0.0 or v_max < v_min:
        raise RefrigerationDiagError("Wymagane: 0 <= v_min_nominal_m_s <= v_max_nominal_m_s.")
    if not (0.0 < load_frac <= 1.0):
        raise RefrigerationDiagError("Wymagane: 0 < min_load_fraction <= 1.")
    if m_dot is not None and m_dot < 0.0:
        raise RefrigerationDiagError("Strumień masy 'mass_flow_kg_s' nie może być ujemny.")

    crit = criteria if criteria is not None else default_zone_criteria_si(zone, fluid_name)
    orientation = classify_pipe_orientation(length, dz)
    issues: list[ValidationIssue] = []

    is_max_vel_ok = v_max <= crit.max_velocity_m_s
    if not is_max_vel_ok:
        issues.append(
            ValidationIssue(
                field="velocity",
                code="MAX_VELOCITY_EXCEEDED",
                message=(
                    f"Przekroczono prędkość maksymalną "
                    f"({v_max:.2f} m/s > {crit.max_velocity_m_s:.2f} m/s)."
                ),
                severity=ValidationSeverity.ERROR,
            )
        )

    v_part = load_frac * v_min
    is_idle = (m_dot is not None and m_dot < MASS_FLOW_ZERO_THRESHOLD_KG_S) or (
        v_min == 0.0 and v_max == 0.0
    )

    oil_checked = False
    v_min_oil: float | None = None
    jg_nom: float | None = None
    jg_part: float | None = None
    is_oil_nom_ok = True
    is_oil_part_ok = True

    if not is_idle and crit.check_oil_return:
        oil_checked = True
        if rho < crit.oil_density_kg_m3:
            v_char = math.sqrt(
                STANDARD_GRAVITY_M_S2 * d_w * (crit.oil_density_kg_m3 - rho) / rho
            )
            if orientation == PipeOrientation.RISER:
                v_min_oil = crit.wallis_jg_riser * v_char
            else:
                v_min_oil = max(
                    crit.min_oil_velocity_floor_m_s, crit.wallis_jg_horizontal * v_char
                )
            jg_nom = v_min / v_char
            jg_part = v_part / v_char
        else:
            v_min_oil = crit.min_oil_velocity_floor_m_s

        is_oil_nom_ok = v_min >= v_min_oil
        if not is_oil_nom_ok:
            issues.append(
                ValidationIssue(
                    field="oil_return",
                    code="OIL_RETURN_NOMINAL_FAILED",
                    message=(
                        f"Zbyt niska prędkość nominalna dla powrotu oleju "
                        f"({v_min:.2f} m/s < {v_min_oil:.2f} m/s)."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )

        is_oil_part_ok = v_part >= v_min_oil
        if load_frac < 1.0 and not is_oil_part_ok:
            issues.append(
                ValidationIssue(
                    field="oil_return",
                    code="OIL_RETURN_PART_LOAD_FAILED",
                    message=(
                        f"Brak powrotu oleju przy obciążeniu częściowym "
                        f"({v_part:.2f} m/s < {v_min_oil:.2f} m/s)."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )

    return VelocityOilResultSI(
        orientation=orientation,
        v_min_nominal_m_s=v_min,
        v_max_nominal_m_s=v_max,
        v_min_part_load_m_s=v_part,
        v_max_limit_m_s=crit.max_velocity_m_s,
        is_max_velocity_ok=is_max_vel_ok,
        oil_return_checked=oil_checked,
        v_min_oil_m_s=v_min_oil,
        wallis_jg_star_nominal=jg_nom,
        wallis_jg_star_part_load=jg_part,
        is_oil_return_nominal_ok=is_oil_nom_ok,
        is_oil_return_part_load_ok=is_oil_part_ok,
        issues=tuple(issues),
    )


def evaluate_pipe_segment_diagnostics_si(
    *,
    result: PipeSegmentRunResultSI,
    zone: PipelineZone,
    inner_diameter_m: float,
    length_m: float,
    elevation_change_m: float = 0.0,
    fluid_name: str | None = None,
    min_load_fraction: float = 1.0,
    criteria: ZoneDesignCriteriaSI | None = None,
) -> SegmentDiagnosticsResultSI:
    eff_fluid = None if zone == PipelineZone.SECONDARY_FLUID else (fluid_name or result.fluid_label)
    crit = criteria if criteria is not None else default_zone_criteria_si(zone, eff_fluid)

    v_in = result.inlet.velocity_m_s
    v_out = result.outlet.velocity_m_s
    v_min_nom = min(v_in, v_out)
    rho_crit = result.inlet.rho_kg_m3 if v_in <= v_out else result.outlet.rho_kg_m3

    sat_diag = evaluate_saturation_and_subcooling_si(
        fluid_name=eff_fluid,
        zone=zone,
        p_in_pa=result.inlet.p_abs_pa,
        p_out_pa=result.outlet.p_abs_pa,
        delta_p_friction_pa=result.delta_p_friction_pa,
        enthalpy_j_kg=result.inlet.h_j_kg,
        criteria=crit,
    )
    vel_diag = evaluate_velocity_and_oil_return_si(
        zone=zone,
        inner_diameter_m=inner_diameter_m,
        length_m=length_m,
        elevation_change_m=elevation_change_m,
        rho_kg_m3=rho_crit,
        v_min_nominal_m_s=v_min_nom,
        v_max_nominal_m_s=result.v_max_m_s,
        fluid_name=eff_fluid,
        min_load_fraction=min_load_fraction,
        mass_flow_kg_s=result.mass_flow_kg_s,
        criteria=crit,
    )
    issues = sat_diag.issues + vel_diag.issues
    is_all_ok = (
        sat_diag.is_delta_t_sat_ok
        and sat_diag.is_subcooling_ok
        and vel_diag.is_max_velocity_ok
        and vel_diag.is_oil_return_nominal_ok
        and vel_diag.is_oil_return_part_load_ok
    )
    return SegmentDiagnosticsResultSI(
        zone=zone,
        criteria=crit,
        saturation_diag=sat_diag,
        velocity_oil_diag=vel_diag,
        is_all_ok=is_all_ok,
        issues=issues,
    )