"""Wlasciwosci termodynamiczne i transportowe czynnikow chlodniczych (CoolProp, SI)."""

# PATCH (QA M3): Zastapiono wielokrotne wywolania wysokopoziomowego CP.PropsSI buforowanymi
# instancjami CP.AbstractState("HEOS", fluid) w _STATE_CACHE. Eliminuje to kosztowne ponowne
# parsowanie i inicjalizacje mieszanin zeotropowych (.mix) przy kazdym zapytaniu o stan.

import math
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

import CoolProp.CoolProp as CP

from coolnet.core.validation import (
    P_ABS_MAX_PA,
    REL_TOLERANCE,
    TEMP_MAX_K,
    TEMP_MIN_K,
)

_GLIDE_THRESHOLD_K: Final[float] = 0.05
_SAT_GUARD_K: Final[float] = 0.02
_SAT_SOLVE_TOL_K: Final[float] = 1e-4

_FLUID_ALIASES: Final[dict[str, str]] = {
    "CO2": "R744",
    "R744": "R744",
    "NH3": "R717",
    "AMMONIA": "R717",
    "R717": "R717",
    "R134A": "R134a",
    "R404A": "R404A",
    "R407C": "R407C",
    "R410A": "R410A",
    "R448A": "R448A",
    "R449A": "R449A",
    "R452A": "R452A",
    "R507A": "R507A",
    "R290": "R290",
    "PROPANE": "R290",
    "R600A": "R600a",
    "R1234YF": "R1234yf",
    "R1234ZE(E)": "R1234ze(E)",
}


class ThermoError(ValueError):
    """Blad wyznaczania wlasciwosci termodynamicznych czynnika."""


class SaturationReference(StrEnum):
    """Punkt odniesienia dla wyznaczania krzywej nasycenia z temperatury."""

    DEW = "dew"
    BUBBLE = "bubble"
    MIDPOINT = "midpoint"


class PhaseRegion(StrEnum):
    """Strefa fazowa czynnika chlodniczego."""

    SUBCOOLED_LIQUID = "subcooled_liquid"
    SATURATED_LIQUID = "saturated_liquid"
    TWO_PHASE = "two_phase"
    SATURATED_VAPOR = "saturated_vapor"
    SUPERHEATED_VAPOR = "superheated_vapor"
    SUPERCRITICAL = "supercritical"


class ExpectedPhase(StrEnum):
    """Oczekiwana faza jednofazowa dla ochrony pasma przy linii nasycenia."""

    LIQUID = "liquid"
    VAPOR = "vapor"


@dataclass(frozen=True, slots=True)
class FluidMetadata:
    """Metadane fizyczne czynnika chlodniczego w jednostkach SI."""

    input_name: str
    canonical_name: str
    molar_mass_kg_mol: float
    t_crit_k: float
    p_crit_pa: float
    t_min_k: float
    t_max_k: float
    p_max_pa: float
    is_zeotropic: bool
    glide_test_k: float
    has_viscosity: bool


@dataclass(frozen=True, slots=True)
class SaturationStateSI:
    """Stan na krzywej nasycenia (wrzenie i rosa) w jednostkach SI."""

    fluid: str
    p_sat_pa: float
    t_bubble_k: float
    t_dew_k: float
    glide_k: float
    rho_liq_kg_m3: float
    rho_vap_kg_m3: float
    mu_liq_pa_s: float | None
    mu_vap_pa_s: float | None
    h_liq_j_kg: float
    h_vap_j_kg: float
    h_vap_latent_j_kg: float
    surface_tension_n_m: float | None
    is_supercritical: bool = False


@dataclass(frozen=True, slots=True)
class FluidStateSI:
    """Stan termodynamiczny i transportowy punktu pracy czynnika w SI."""

    fluid: str
    p_abs_pa: float
    t_k: float
    rho_kg_m3: float
    mu_pa_s: float | None
    h_j_kg: float
    s_j_kg_k: float
    quality: float | None
    phase: PhaseRegion
    warnings: tuple[str, ...] = ()


_STATE_CACHE: dict[str, CP.AbstractState] = {}
_META_CACHE: dict[str, FluidMetadata] = {}
_SAT_P_CACHE: dict[tuple[str, int], SaturationStateSI] = {}
_PT_CACHE: dict[tuple[str, int, int, ExpectedPhase | None], FluidStateSI] = {}
_PH_CACHE: dict[tuple[str, int, int], FluidStateSI] = {}


def clear_thermo_cache() -> None:
    """Czysci wewnetrzne bufory wynikow termodynamicznych."""
    _STATE_CACHE.clear()
    _META_CACHE.clear()
    _SAT_P_CACHE.clear()
    _PT_CACHE.clear()
    _PH_CACHE.clear()


def _get_state(fluid: str) -> CP.AbstractState:
    st = _STATE_CACHE.get(fluid)
    if st is None:
        try:
            st = CP.AbstractState("HEOS", fluid)
        except (ValueError, RuntimeError) as exc:
            raise ThermoError(f"Blad CoolProp dla inicjalizacji {fluid!r}: {exc}") from exc
        _STATE_CACHE[fluid] = st
    return st


def _safe_state_viscosity(st: CP.AbstractState) -> float | None:
    try:
        val = float(st.viscosity())
    except (ValueError, RuntimeError):
        return None
    return val if math.isfinite(val) else None


def _safe_state_surface_tension(st: CP.AbstractState) -> float | None:
    try:
        val = float(st.surface_tension())
    except (ValueError, RuntimeError):
        return None
    return val if math.isfinite(val) else None


def _check_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ThermoError(f"Parametr '{name}' musi byc liczba rzeczywista.")
    val = float(value)
    if not math.isfinite(val):
        raise ThermoError(f"Parametr '{name}' musi byc skonczony (otrzymano {value}).")
    return val


def _props(out: str, *args: object) -> float:
    try:
        val = float(CP.PropsSI(out, *args))
    except (ValueError, RuntimeError) as exc:
        raise ThermoError(f"Blad CoolProp dla {out}{args}: {exc}") from exc
    if not math.isfinite(val):
        raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona dla {out}{args}.")
    return val


def _safe_props(out: str, *args: object) -> float | None:
    try:
        val = float(CP.PropsSI(out, *args))
    except (ValueError, RuntimeError):
        return None
    return val if math.isfinite(val) else None


def _normalize_name(fluid_name: str) -> str:
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        raise ThermoError("Nazwa czynnika musi byc niepustym tekstem.")
    stripped = fluid_name.strip()
    key = stripped.upper().replace(" ", "").replace("-", "")
    if key in _FLUID_ALIASES:
        return _FLUID_ALIASES[key]
    if stripped[:2].upper() == "R-":
        return "R" + stripped[2:].replace(" ", "")
    return stripped


def resolve_fluid(fluid_name: str) -> FluidMetadata:
    """Identyfikuje czynnik w CoolProp i zwraca jego metadane w SI."""
    canonical = _normalize_name(fluid_name)
    if canonical in _META_CACHE:
        cached = _META_CACHE[canonical]
        return (
            cached
            if cached.input_name == fluid_name
            else replace(cached, input_name=fluid_name)
        )

    resolved_name = canonical
    try:
        molar_mass = _props("M", resolved_name)
    except ThermoError:
        if resolved_name.lower().endswith(".mix"):
            raise
        resolved_name = f"{resolved_name}.mix"
        molar_mass = _props("M", resolved_name)

    t_crit = _props("Tcrit", resolved_name)
    p_crit = _props("Pcrit", resolved_name)
    t_min = _props("Tmin", resolved_name)
    t_max = _props("Tmax", resolved_name)
    p_max = _safe_props("pmax", resolved_name) or P_ABS_MAX_PA

    p_test = min(101_325.0, 0.5 * p_crit)
    p_triple = _safe_props("ptriple", resolved_name)
    if p_triple is not None and p_test <= p_triple:
        p_test = min(0.5 * p_crit, p_triple * 1.1)

    t_bubble = _props("T", "P", p_test, "Q", 0.0, resolved_name)
    t_dew = _props("T", "P", p_test, "Q", 1.0, resolved_name)
    glide_test = max(0.0, t_dew - t_bubble)
    mu_liq = _safe_props("V", "P", p_test, "Q", 0.0, resolved_name)
    mu_vap = _safe_props("V", "P", p_test, "Q", 1.0, resolved_name)

    meta = FluidMetadata(
        input_name=fluid_name,
        canonical_name=resolved_name,
        molar_mass_kg_mol=molar_mass,
        t_crit_k=t_crit,
        p_crit_pa=p_crit,
        t_min_k=t_min,
        t_max_k=t_max,
        p_max_pa=p_max,
        is_zeotropic=glide_test > _GLIDE_THRESHOLD_K,
        glide_test_k=glide_test,
        has_viscosity=(mu_liq is not None and mu_vap is not None),
    )
    _META_CACHE[canonical] = meta
    _META_CACHE[resolved_name] = meta
    return meta


def saturation_from_pressure_si(
    fluid_name: str,
    p_abs_pa: float,
) -> SaturationStateSI:
    """Wyznacza parametry nasycenia z cisnienia absolutnego w Pa."""
    p_val = _check_finite(p_abs_pa, "p_abs_pa")
    if p_val <= 0.0 or p_val > P_ABS_MAX_PA:
        raise ThermoError(f"Cisnienie {p_val} Pa poza zakresem (0, {P_ABS_MAX_PA}] Pa.")

    meta = resolve_fluid(fluid_name)
    key = (meta.canonical_name, round(p_val * 10.0))
    if key in _SAT_P_CACHE:
        return _SAT_P_CACHE[key]

    fluid = meta.canonical_name
    st = _get_state(fluid)
    if p_val >= meta.p_crit_pa:
        t_ref = meta.t_crit_k
        try:
            st.update(CP.PT_INPUTS, p_val, t_ref)
            rho = float(st.rhomass())
            h_val = float(st.hmass())
        except (ValueError, RuntimeError) as exc:
            raise ThermoError(f"Blad CoolProp dla (P={p_val}, T={t_ref}, {fluid}): {exc}") from exc
        if not (math.isfinite(rho) and math.isfinite(h_val)):
            raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona dla {fluid}.")
        mu = _safe_state_viscosity(st)
        sat = SaturationStateSI(
            fluid,
            p_val,
            t_ref,
            t_ref,
            0.0,
            rho,
            rho,
            mu,
            mu,
            h_val,
            h_val,
            0.0,
            None,
            True,
        )
    else:
        try:
            st.update(CP.PQ_INPUTS, p_val, 0.0)
            t_b = float(st.T())
            h_l = float(st.hmass())
            rho_l = float(st.rhomass())
            mu_l = _safe_state_viscosity(st)
            sigma = _safe_state_surface_tension(st)

            st.update(CP.PQ_INPUTS, p_val, 1.0)
            t_d = float(st.T())
            h_v = float(st.hmass())
            rho_v = float(st.rhomass())
            mu_v = _safe_state_viscosity(st)
        except (ValueError, RuntimeError) as exc:
            raise ThermoError(f"Blad CoolProp nasycenia dla P={p_val}, {fluid}: {exc}") from exc
        if not all(math.isfinite(v) for v in (t_b, t_d, h_l, h_v, rho_l, rho_v)):
            raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona nasycenia dla {fluid}.")
        sat = SaturationStateSI(
            fluid,
            p_val,
            t_b,
            t_d,
            max(0.0, t_d - t_b),
            rho_l,
            rho_v,
            mu_l,
            mu_v,
            h_l,
            h_v,
            h_v - h_l,
            sigma,
            False,
        )

    _SAT_P_CACHE[key] = sat
    return sat


def _solve_p_sat_bisection(
    meta: FluidMetadata,
    t_sat_k: float,
    reference: SaturationReference,
) -> float:
    fluid = meta.canonical_name
    st = _get_state(fluid)
    p_triple = _safe_props("ptriple", fluid)
    p_lo = max(100.0, p_triple * 1.001) if p_triple is not None else 100.0
    p_hi = 0.999 * meta.p_crit_pa

    def _sat_t(p_val: float, q_val: float) -> float:
        try:
            st.update(CP.PQ_INPUTS, p_val, q_val)
            val = float(st.T())
        except (ValueError, RuntimeError) as exc:
            raise ThermoError(f"Blad CoolProp dla (P={p_val}, Q={q_val}, {fluid}): {exc}") from exc
        if not math.isfinite(val):
            raise ThermoError(f"CoolProp zwrocil nieskonczona temperature dla {fluid}.")
        return val

    def _ref_temp(p_val: float) -> float:
        if reference == SaturationReference.BUBBLE:
            return _sat_t(p_val, 0.0)
        if reference == SaturationReference.DEW:
            return _sat_t(p_val, 1.0)
        return 0.5 * (_sat_t(p_val, 0.0) + _sat_t(p_val, 1.0))

    t_lo, t_hi = _ref_temp(p_lo), _ref_temp(p_hi)
    if t_sat_k < t_lo or t_sat_k > t_hi:
        raise ThermoError(
            f"Temperatura {t_sat_k} K poza zakresem [{t_lo:.2f}, {t_hi:.2f}] K."
        )

    for _ in range(80):
        p_mid = 0.5 * (p_lo + p_hi)
        t_mid = _ref_temp(p_mid)
        if abs(t_mid - t_sat_k) <= _SAT_SOLVE_TOL_K:
            return p_mid
        if t_mid < t_sat_k:
            p_lo = p_mid
        else:
            p_hi = p_mid
    return 0.5 * (p_lo + p_hi)


def saturation_from_temperature_si(
    fluid_name: str,
    t_sat_k: float,
    reference: SaturationReference = SaturationReference.DEW,
) -> SaturationStateSI:
    """Wyznacza parametry nasycenia z zadanej temperatury w K."""
    t_val = _check_finite(t_sat_k, "t_sat_k")
    if t_val < TEMP_MIN_K or t_val > TEMP_MAX_K:
        raise ThermoError(
            f"Temperatura {t_val} K poza zakresem [{TEMP_MIN_K}, {TEMP_MAX_K}] K."
        )
    if not isinstance(reference, SaturationReference):
        raise ThermoError(f"Nieprawidlowy punkt odniesienia nasycenia: {reference!r}.")

    meta = resolve_fluid(fluid_name)
    if t_val >= meta.t_crit_k:
        return saturation_from_pressure_si(meta.canonical_name, meta.p_crit_pa)
    if not meta.is_zeotropic and reference != SaturationReference.MIDPOINT:
        q_val = 1.0 if reference == SaturationReference.DEW else 0.0
        p_sat = _props("P", "T", t_val, "Q", q_val, meta.canonical_name)
    else:
        p_sat = _solve_p_sat_bisection(meta, t_val, reference)
    return saturation_from_pressure_si(meta.canonical_name, p_sat)


def _eval_pt_single(
    st: CP.AbstractState,
    fluid: str,
    p_val: float,
    t_val: float,
) -> tuple[float, float | None, float, float]:
    try:
        st.update(CP.PT_INPUTS, p_val, t_val)
        rho = float(st.rhomass())
        h_val = float(st.hmass())
        s_val = float(st.smass())
    except (ValueError, RuntimeError) as exc:
        raise ThermoError(f"Blad CoolProp dla (P={p_val}, T={t_val}, {fluid}): {exc}") from exc
    if not (math.isfinite(rho) and math.isfinite(h_val) and math.isfinite(s_val)):
        raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona dla {fluid}.")
    return rho, _safe_state_viscosity(st), h_val, s_val


def _eval_pt_core(
    fluid: str,
    p_val: float,
    t_val: float,
    meta: FluidMetadata,
    warnings: list[str],
) -> tuple[float, float | None, float, float]:
    st = _get_state(fluid)
    near_crit = (
        abs(p_val - meta.p_crit_pa) / meta.p_crit_pa < 0.01
        and abs(t_val - meta.t_crit_k) / meta.t_crit_k < 0.005
    )
    try:
        return _eval_pt_single(st, fluid, p_val, t_val)
    except ThermoError:
        if not near_crit:
            raise
        t1, t2 = meta.t_crit_k * 0.994, meta.t_crit_k * 1.006
        w = (t_val - t1) / (t2 - t1)
        rho1, mu1, h1, s1 = _eval_pt_single(st, fluid, p_val, t1)
        rho2, mu2, h2, s2 = _eval_pt_single(st, fluid, p_val, t2)
        rho = (1.0 - w) * rho1 + w * rho2
        h_val = (1.0 - w) * h1 + w * h2
        s_val = (1.0 - w) * s1 + w * s2
        mu = (
            (1.0 - w) * mu1 + w * mu2
            if (mu1 is not None and mu2 is not None)
            else None
        )
        warnings.append("Interpolacja w strefie okolokrytycznej.")
        return rho, mu, h_val, s_val


def state_from_pt_si(
    fluid_name: str,
    p_abs_pa: float,
    t_k: float,
    expected_phase: ExpectedPhase | None = None,
) -> FluidStateSI:
    """Wyznacza stan punktu pracy z pary (p, T) w SI z ochrona linii nasycenia."""
    p_val = _check_finite(p_abs_pa, "p_abs_pa")
    t_val = _check_finite(t_k, "t_k")
    if p_val <= 0.0 or p_val > P_ABS_MAX_PA:
        raise ThermoError(f"Cisnienie {p_val} Pa poza zakresem (0, {P_ABS_MAX_PA}] Pa.")
    if expected_phase is not None and not isinstance(expected_phase, ExpectedPhase):
        raise ThermoError(f"Nieprawidlowa oczekiwana faza: {expected_phase!r}.")

    meta = resolve_fluid(fluid_name)
    if t_val < meta.t_min_k or t_val > meta.t_max_k:
        raise ThermoError(
            f"Temperatura {t_val} K poza zakresem czynnika "
            f"[{meta.t_min_k}, {meta.t_max_k}] K."
        )

    cache_key = (
        meta.canonical_name,
        round(p_val * 10.0),
        round(t_val * 10_000.0),
        expected_phase,
    )
    if cache_key in _PT_CACHE:
        return _PT_CACHE[cache_key]

    warnings: list[str] = []
    t_eval, quality = t_val, None
    if p_val >= meta.p_crit_pa:
        phase = PhaseRegion.SUPERCRITICAL
    else:
        sat = saturation_from_pressure_si(meta.canonical_name, p_val)
        if not meta.is_zeotropic:
            t_sat = sat.t_dew_k
            if abs(t_val - t_sat) < _SAT_GUARD_K:
                if expected_phase is None:
                    raise ThermoError(
                        "Punkt (p, T) w pasmie ochronnym 0.02 K bez expected_phase."
                    )
                if expected_phase == ExpectedPhase.LIQUID:
                    t_eval, phase = t_sat - _SAT_GUARD_K, PhaseRegion.SUBCOOLED_LIQUID
                else:
                    t_eval, phase = t_sat + _SAT_GUARD_K, PhaseRegion.SUPERHEATED_VAPOR
                warnings.append(
                    f"Temperatura przesunieta o {_SAT_GUARD_K} K od nasycenia."
                )
            else:
                phase = (
                    PhaseRegion.SUBCOOLED_LIQUID
                    if t_val < t_sat
                    else PhaseRegion.SUPERHEATED_VAPOR
                )
        elif abs(t_val - sat.t_bubble_k) <= REL_TOLERANCE * sat.t_bubble_k:
            phase, quality = PhaseRegion.SATURATED_LIQUID, 0.0
        elif abs(t_val - sat.t_dew_k) <= REL_TOLERANCE * sat.t_dew_k:
            phase, quality = PhaseRegion.SATURATED_VAPOR, 1.0
        elif sat.t_bubble_k < t_val < sat.t_dew_k:
            phase = PhaseRegion.TWO_PHASE
            quality = _props("Q", "P", p_val, "T", t_eval, meta.canonical_name)
        else:
            phase = (
                PhaseRegion.SUBCOOLED_LIQUID
                if t_val < sat.t_bubble_k
                else PhaseRegion.SUPERHEATED_VAPOR
            )

    rho, mu, h_val, s_val = _eval_pt_core(
        meta.canonical_name, p_val, t_eval, meta, warnings
    )
    state = FluidStateSI(
        meta.canonical_name,
        p_val,
        t_eval,
        rho,
        mu,
        h_val,
        s_val,
        quality,
        phase,
        tuple(warnings),
    )
    _PT_CACHE[cache_key] = state
    return state


def state_from_p_superheat_si(
    fluid_name: str,
    p_abs_pa: float,
    superheat_k: float,
) -> FluidStateSI:
    """Wyznacza stan pary z cisnienia i przegrzania ponad linie rosy."""
    sh = _check_finite(superheat_k, "superheat_k")
    if sh < 0.0:
        raise ThermoError(f"Przegrzanie nie moze byc ujemne ({sh} K).")
    sat = saturation_from_pressure_si(fluid_name, p_abs_pa)
    if sat.is_supercritical:
        raise ThermoError("Przegrzanie nie jest zdefiniowane w obszarze nadkrytycznym.")
    if sh == 0.0:
        return FluidStateSI(
            sat.fluid,
            sat.p_sat_pa,
            sat.t_dew_k,
            sat.rho_vap_kg_m3,
            sat.mu_vap_pa_s,
            sat.h_vap_j_kg,
            _props("S", "P", sat.p_sat_pa, "Q", 1.0, sat.fluid),
            1.0,
            PhaseRegion.SATURATED_VAPOR,
        )
    return state_from_pt_si(
        sat.fluid, sat.p_sat_pa, sat.t_dew_k + sh, ExpectedPhase.VAPOR
    )


def state_from_p_subcooling_si(
    fluid_name: str,
    p_abs_pa: float,
    subcooling_k: float,
) -> FluidStateSI:
    """Wyznacza stan cieczy z cisnienia i dochlodzenia ponizej linii wrzenia."""
    sc = _check_finite(subcooling_k, "subcooling_k")
    if sc < 0.0:
        raise ThermoError(f"Dochlodzenie nie moze byc ujemne ({sc} K).")
    sat = saturation_from_pressure_si(fluid_name, p_abs_pa)
    if sat.is_supercritical:
        raise ThermoError("Dochlodzenie nie jest zdefiniowane w obszarze nadkrytycznym.")
    if sc == 0.0:
        return FluidStateSI(
            sat.fluid,
            sat.p_sat_pa,
            sat.t_bubble_k,
            sat.rho_liq_kg_m3,
            sat.mu_liq_pa_s,
            sat.h_liq_j_kg,
            _props("S", "P", sat.p_sat_pa, "Q", 0.0, sat.fluid),
            0.0,
            PhaseRegion.SATURATED_LIQUID,
        )
    return state_from_pt_si(
        sat.fluid, sat.p_sat_pa, sat.t_bubble_k - sc, ExpectedPhase.LIQUID
    )


def state_from_ph_si(
    fluid_name: str,
    p_abs_pa: float,
    enthalpy_j_kg: float,
) -> FluidStateSI:
    """Wyznacza stan punktu pracy z pary (p, h) w jednostkach SI."""
    p_val = _check_finite(p_abs_pa, "p_abs_pa")
    h_val = _check_finite(enthalpy_j_kg, "enthalpy_j_kg")
    if p_val <= 0.0 or p_val > P_ABS_MAX_PA:
        raise ThermoError(f"Cisnienie {p_val} Pa poza zakresem (0, {P_ABS_MAX_PA}] Pa.")

    meta = resolve_fluid(fluid_name)
    cache_key = (meta.canonical_name, round(p_val * 10.0), round(h_val * 100.0))
    if cache_key in _PH_CACHE:
        return _PH_CACHE[cache_key]

    fluid = meta.canonical_name
    st = _get_state(fluid)
    try:
        st.update(CP.HmassP_INPUTS, h_val, p_val)
        t_val = float(st.T())
        rho = float(st.rhomass())
        s_val = float(st.smass())
    except (ValueError, RuntimeError) as exc:
        raise ThermoError(f"Blad CoolProp dla (P={p_val}, H={h_val}, {fluid}): {exc}") from exc
    if not (math.isfinite(t_val) and math.isfinite(rho) and math.isfinite(s_val)):
        raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona dla {fluid}.")
    mu = _safe_state_viscosity(st)
    quality: float | None = None

    if p_val >= meta.p_crit_pa:
        phase = PhaseRegion.SUPERCRITICAL
    else:
        try:
            q_cand = float(st.Q())
            q_raw: float | None = q_cand if math.isfinite(q_cand) else None
        except (ValueError, RuntimeError):
            q_raw = None
        if q_raw is not None and 0.0 <= q_raw <= 1.0:
            quality = q_raw
            if q_raw <= REL_TOLERANCE:
                phase = PhaseRegion.SATURATED_LIQUID
            elif q_raw >= 1.0 - REL_TOLERANCE:
                phase = PhaseRegion.SATURATED_VAPOR
            else:
                phase = PhaseRegion.TWO_PHASE
        else:
            sat = saturation_from_pressure_si(fluid, p_val)
            phase = (
                PhaseRegion.SUBCOOLED_LIQUID
                if h_val <= sat.h_liq_j_kg
                else PhaseRegion.SUPERHEATED_VAPOR
            )

    state = FluidStateSI(fluid, p_val, t_val, rho, mu, h_val, s_val, quality, phase)
    _PH_CACHE[cache_key] = state
    return state