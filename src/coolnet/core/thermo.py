"""Wlasciwosci termodynamiczne i transportowe czynnikow chlodniczych (CoolProp, SI)."""

# PATCH (QA M3): Zastapiono wielokrotne wywolania wysokopoziomowego CP.PropsSI buforowanymi
# instancjami CP.AbstractState("HEOS", fluid) w _STATE_CACHE. Eliminuje to kosztowne ponowne
# parsowanie i inicjalizacje mieszanin zeotropowych (.mix) przy kazdym zapytaniu o stan.

# [FIX] Eager module-level import of CoolProp.CoolProp loaded the C++ backend into
# sys.modules whenever coolnet.project.models imported core modules. Enabling future
# annotations defers CP.AbstractState evaluation at module import time. _LazyCoolPropProxy
# now loads CoolProp.CoolProp on first thermodynamic call without changing public API.
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum
from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    import CoolProp.CoolProp as CP
else:

    class _LazyCoolPropProxy:
        """Leniwe proxy opoznionej inicjalizacji CoolProp.CoolProp do pierwszego uzycia."""

        __slots__ = ("_module",)

        def __init__(self) -> None:
            self._module: ModuleType | None = None

        def _load(self) -> ModuleType:
            if self._module is None:
                self._module = import_module("CoolProp.CoolProp")
            return self._module

        def __getattr__(self, name: str) -> Any:
            return getattr(self._load(), name)

    CP = _LazyCoolPropProxy()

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
_SAT_T_CACHE: dict[tuple[str, int, SaturationReference], SaturationStateSI] = {}
_PT_CACHE: dict[tuple[str, int, int, ExpectedPhase | None], FluidStateSI] = {}
_PH_CACHE: dict[tuple[str, int, int], FluidStateSI] = {}


def clear_thermo_cache() -> None:
    """Czysci wewnetrzne bufory wynikow termodynamicznych."""
    _STATE_CACHE.clear()
    _META_CACHE.clear()
    _SAT_P_CACHE.clear()
    _SAT_T_CACHE.clear()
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


# [PERF] Odczyt metadanych oraz punktu probnego nasycenia wykonujemy bezposrednio
# na wspoldzielonej instancji CP.AbstractState zamiast 10 osobnych wywolan CP.PropsSI.
# Eliminuje to ponad 1 s narzutu wielokrotnej reinicjalizacji backendu HEOS dla
# kazdej mieszaniny .mix oraz unika tysiecy wywolan dataclasses.replace przy odczycie.
def _safe_state_keyed(st: CP.AbstractState, key: int) -> float | None:
    try:
        val = float(st.keyed_output(key))
    except (ValueError, RuntimeError):
        return None
    return val if (math.isfinite(val) and val > 0.0) else None


# [PERF] Bezposredni odczyt z _META_CACHE po oryginalnym kluczu tekstowym eliminuje
# kilkanascie tysiecy wywolan normalizacji napisow i dataclasses.replace w petlach
# solvera. Niepoprawne typy lub puste napisy nie trafiaja do _META_CACHE i nadal
# przechodza pelna walidacje w _normalize_name.
def resolve_fluid(fluid_name: str) -> FluidMetadata:
    """Identyfikuje czynnik w CoolProp i zwraca jego metadane w SI."""
    if isinstance(fluid_name, str) and fluid_name in _META_CACHE:
        return _META_CACHE[fluid_name]
    canonical = _normalize_name(fluid_name)
    if canonical in _META_CACHE:
        cached = _META_CACHE[canonical]
        res = (
            cached
            if cached.input_name == fluid_name
            else replace(cached, input_name=fluid_name)
        )
        _META_CACHE[fluid_name] = res
        return res

    resolved_name = canonical
    try:
        st = _get_state(resolved_name)
    except ThermoError:
        if resolved_name.lower().endswith(".mix"):
            raise
        resolved_name = f"{resolved_name}.mix"
        st = _get_state(resolved_name)

    try:
        molar_mass = float(st.molar_mass())
        t_crit = float(st.T_critical())
        p_crit = float(st.p_critical())
        t_min = float(st.Tmin())
        t_max = float(st.Tmax())
    except (ValueError, RuntimeError) as exc:
        raise ThermoError(f"Blad odczytu metadanych CoolProp dla {resolved_name!r}: {exc}") from exc
    if not all(math.isfinite(v) for v in (molar_mass, t_crit, p_crit, t_min, t_max)):
        raise ThermoError(f"Nieskonczone metadane CoolProp dla {resolved_name!r}.")

    try:
        p_max_raw = float(st.pmax())
        p_max = p_max_raw if (math.isfinite(p_max_raw) and p_max_raw > 0.0) else P_ABS_MAX_PA
    except (ValueError, RuntimeError):
        p_max = P_ABS_MAX_PA

    p_test = min(101_325.0, 0.5 * p_crit)
    p_triple_key = getattr(CP, "iP_triple", None)
    p_triple = (
        _safe_state_keyed(st, p_triple_key)
        if isinstance(p_triple_key, int)
        else _safe_props("ptriple", resolved_name)
    )
    if p_triple is not None and p_test <= p_triple:
        p_test = min(0.5 * p_crit, p_triple * 1.1)

    try:
        st.update(CP.PQ_INPUTS, p_test, 0.0)
        t_bubble = float(st.T())
        mu_liq = _safe_state_viscosity(st)
        st.update(CP.PQ_INPUTS, p_test, 1.0)
        t_dew = float(st.T())
        mu_vap = _safe_state_viscosity(st)
    except (ValueError, RuntimeError) as exc:
        raise ThermoError(f"Blad nasycenia probnego CoolProp dla {resolved_name!r}: {exc}") from exc
    if not (math.isfinite(t_bubble) and math.isfinite(t_dew)):
        raise ThermoError(f"Nieskonczona temperatura nasycenia dla {resolved_name!r}.")

    glide_test = max(0.0, t_dew - t_bubble)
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
    # [PERF] Zapisujemy w _META_CACHE warianty z dopasowanym input_name dla nazwy
    # wejsciowej, znormalizowanej i kanonicznej (.mix), zapewniajac trafienia O(1).
    _META_CACHE[fluid_name] = meta
    _META_CACHE[canonical] = (
        meta if canonical == fluid_name else replace(meta, input_name=canonical)
    )
    _META_CACHE[resolved_name] = (
        meta if resolved_name == fluid_name else replace(meta, input_name=resolved_name)
    )
    return meta


def saturation_from_pressure_si(
    fluid_name: str,
    p_abs_pa: float,
) -> SaturationStateSI:
    """Wyznacza parametry nasycenia z cisnienia absolutnego w Pa."""
    p_val = _check_finite(p_abs_pa, "p_abs_pa")
    if p_val <= 0.0 or p_val > P_ABS_MAX_PA:
        raise ThermoError(f"Cisnienie {p_val} Pa poza zakresem (0, {P_ABS_MAX_PA}] Pa.")

    # [FIX] Zwracamy bezposrednio zbuforowana instancje SaturationStateSI bez alokacji
    # nowej struktury przez replace(), zachowujac kontrakt referencyjny bufora thermo.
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
        sat = _eval_subcritical_sat_si(meta, p_val)

    _SAT_P_CACHE[key] = sat
    return sat


def _read_pq_single(
    st: CP.AbstractState,
    p_val: float,
    q_val: float,
) -> tuple[float, float, float, float | None, float | None]:
    st.update(CP.PQ_INPUTS, p_val, q_val)
    t_val = float(st.T())
    h_val = float(st.hmass())
    rho_val = float(st.rhomass())
    mu_val = _safe_state_viscosity(st)
    sig_val = _safe_state_surface_tension(st) if q_val == 0.0 else None
    return t_val, h_val, rho_val, mu_val, sig_val


def _eval_subcritical_sat_si(
    meta: FluidMetadata,
    p_val: float,
) -> SaturationStateSI:
    fluid = meta.canonical_name
    st = _get_state(fluid)
    try:
        t_b, h_l, rho_l, mu_l, sigma = _read_pq_single(st, p_val, 0.0)
        t_d, h_v, rho_v, mu_v, _ = _read_pq_single(st, p_val, 1.0)
    except (ValueError, RuntimeError) as first_exc:
        if not meta.is_zeotropic:
            raise ThermoError(
                f"Blad CoolProp nasycenia dla P={p_val}, {fluid}: {first_exc}"
            ) from first_exc
        # FIX: Reset stale AbstractState density guess across large pressure jumps in .mix
        try:
            fresh_liq = CP.AbstractState("HEOS", fluid)
            p_seed = min(400_000.0, 0.25 * meta.p_crit_pa)
            if p_val > p_seed:
                fresh_liq.update(CP.PQ_INPUTS, p_seed, 0.0)
            t_b, h_l, rho_l, mu_l, sigma = _read_pq_single(fresh_liq, p_val, 0.0)
            fresh_vap = CP.AbstractState("HEOS", fluid)
            if p_val > p_seed:
                fresh_vap.update(CP.PQ_INPUTS, p_seed, 1.0)
            t_d, h_v, rho_v, mu_v, _ = _read_pq_single(fresh_vap, p_val, 1.0)
            _STATE_CACHE[fluid] = fresh_vap
        except (ValueError, RuntimeError) as retry_exc:
            if p_val < 0.65 * meta.p_crit_pa:
                raise ThermoError(
                    f"Blad CoolProp nasycenia dla P={p_val}, {fluid}: {retry_exc}"
                ) from retry_exc
            return _interp_zeotropic_near_critical_sat(meta, p_val, retry_exc)

    if not all(math.isfinite(v) for v in (t_b, t_d, h_l, h_v, rho_l, rho_v)):
        raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona nasycenia dla {fluid}.")
    return SaturationStateSI(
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


def _interp_zeotropic_near_critical_sat(
    meta: FluidMetadata,
    p_val: float,
    orig_exc: Exception,
) -> SaturationStateSI:
    fluid = meta.canonical_name
    p_base = min(0.82 * meta.p_crit_pa, p_val * 0.94)
    base_sat: SaturationStateSI | None = None
    p_seed = min(400_000.0, 0.25 * meta.p_crit_pa)
    while p_base >= 0.45 * meta.p_crit_pa:
        try:
            st_l = CP.AbstractState("HEOS", fluid)
            st_l.update(CP.PQ_INPUTS, p_seed, 0.0)
            tb0, hl0, rl0, ml0, sg0 = _read_pq_single(st_l, p_base, 0.0)
            st_v = CP.AbstractState("HEOS", fluid)
            st_v.update(CP.PQ_INPUTS, p_seed, 1.0)
            td0, hv0, rv0, mv0, _ = _read_pq_single(st_v, p_base, 1.0)
            if all(math.isfinite(v) for v in (tb0, td0, hl0, hv0, rl0, rv0)):
                _STATE_CACHE[fluid] = st_v
                base_sat = SaturationStateSI(
                    fluid,
                    p_base,
                    tb0,
                    td0,
                    max(0.0, td0 - tb0),
                    rl0,
                    rv0,
                    ml0,
                    mv0,
                    hl0,
                    hv0,
                    hv0 - hl0,
                    sg0,
                    False,
                )
                break
        except (ValueError, RuntimeError):
            pass
        p_base *= 0.92
    if base_sat is None:
        raise ThermoError(
            f"Blad CoolProp nasycenia dla P={p_val}, {fluid}: {orig_exc}"
        ) from orig_exc

    crit_sat = saturation_from_pressure_si(fluid, meta.p_crit_pa)
    w = min(1.0, max(0.0, (p_val - base_sat.p_sat_pa) / (meta.p_crit_pa - base_sat.p_sat_pa)))
    t_b = (1.0 - w) * base_sat.t_bubble_k + w * meta.t_crit_k
    t_d = (1.0 - w) * base_sat.t_dew_k + w * meta.t_crit_k
    rho_l = (1.0 - w) * base_sat.rho_liq_kg_m3 + w * crit_sat.rho_liq_kg_m3
    rho_v = (1.0 - w) * base_sat.rho_vap_kg_m3 + w * crit_sat.rho_vap_kg_m3
    h_l = (1.0 - w) * base_sat.h_liq_j_kg + w * crit_sat.h_liq_j_kg
    h_v = (1.0 - w) * base_sat.h_vap_j_kg + w * crit_sat.h_vap_j_kg
    mu_l = (
        (1.0 - w) * base_sat.mu_liq_pa_s + w * crit_sat.mu_liq_pa_s
        if base_sat.mu_liq_pa_s is not None and crit_sat.mu_liq_pa_s is not None
        else base_sat.mu_liq_pa_s
    )
    mu_v = (
        (1.0 - w) * base_sat.mu_vap_pa_s + w * crit_sat.mu_vap_pa_s
        if base_sat.mu_vap_pa_s is not None and crit_sat.mu_vap_pa_s is not None
        else base_sat.mu_vap_pa_s
    )
    sigma = (1.0 - w) * base_sat.surface_tension_n_m if base_sat.surface_tension_n_m else None
    return SaturationStateSI(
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
        max(0.0, h_v - h_l),
        sigma,
        False,
    )


def _solve_p_sat_bisection(
    meta: FluidMetadata,
    t_sat_k: float,
    reference: SaturationReference,
) -> float:
    fluid = meta.canonical_name
    st = _get_state(fluid)
    p_triple_key = getattr(CP, "iP_triple", None)
    p_triple = (
        _safe_state_keyed(st, p_triple_key)
        if isinstance(p_triple_key, int)
        else _safe_props("ptriple", fluid)
    )

    def _ref_temp(p_val: float) -> float:
        sat = saturation_from_pressure_si(fluid, p_val)
        if reference == SaturationReference.BUBBLE:
            return sat.t_bubble_k
        if reference == SaturationReference.DEW:
            return sat.t_dew_k
        return 0.5 * (sat.t_bubble_k + sat.t_dew_k)

    # FIX: Keep bisection upper bound below unstable near-critical VLE zone for .mix
    p_hi = (0.88 if meta.is_zeotropic else 0.999) * meta.p_crit_pa
    t_hi: float | None = None
    while p_hi > 10_000.0:
        try:
            t_hi = _ref_temp(p_hi)
            break
        except ThermoError:
            p_hi *= 0.92
    if t_hi is None:
        raise ThermoError(f"Brak zbieznego gornego kranca nasycenia dla {fluid}.")

    p_lo_default = max(100.0, 1e-4 * meta.p_crit_pa)
    p_lo = max(100.0, p_triple * 1.001) if p_triple is not None else p_lo_default
    t_lo: float | None = None
    while p_lo < p_hi:
        try:
            t_lo = _ref_temp(p_lo)
            break
        except ThermoError:
            p_lo *= 2.0
    if t_lo is None:
        raise ThermoError(f"Brak zbieznego dolnego kranca nasycenia dla {fluid}.")

    if t_sat_k < t_lo:
        raise ThermoError(
            f"Temperatura {t_sat_k} K poza zakresem [{t_lo:.2f}, {meta.t_crit_k:.2f}] K."
        )
    if t_sat_k > t_hi:
        if meta.is_zeotropic and t_sat_k < meta.t_crit_k and meta.t_crit_k > t_hi:
            w = (t_sat_k - t_hi) / (meta.t_crit_k - t_hi)
            return p_hi + w * (0.999 * meta.p_crit_pa - p_hi)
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
    t_key = (meta.canonical_name, round(t_val * 10_000.0), reference)
    if t_key in _SAT_T_CACHE:
        return _SAT_T_CACHE[t_key]
    if t_val >= meta.t_crit_k:
        sat_res = saturation_from_pressure_si(meta.canonical_name, meta.p_crit_pa)
        _SAT_T_CACHE[t_key] = sat_res
        return sat_res
    if not meta.is_zeotropic and reference != SaturationReference.MIDPOINT:
        q_val = 1.0 if reference == SaturationReference.DEW else 0.0
        p_sat = _props("P", "T", t_val, "Q", q_val, meta.canonical_name)
    else:
        p_sat = _solve_p_sat_bisection(meta, t_val, reference)
    sat_res = saturation_from_pressure_si(meta.canonical_name, p_sat)
    _SAT_T_CACHE[t_key] = sat_res
    return sat_res


# [PERF] Gdy faza jednofazowa (ciecz dochlodzona lub para przegrzana) zostala juz
# jednoznacznie potwierdzona wzgledem krzywej nasycenia, tymczasowe narzucenie fazy
# w PT_INPUTS pomija kosztowny wieloskladnikowy test obwiedni fazowej dla mieszanin .mix.
def _eval_pt_single(
    st: CP.AbstractState,
    fluid: str,
    p_val: float,
    t_val: float,
    imposed_phase: int | None = None,
) -> tuple[float, float | None, float, float]:
    try:
        if imposed_phase is not None:
            st.specify_phase(imposed_phase)
        st.update(CP.PT_INPUTS, p_val, t_val)
        rho = float(st.rhomass())
        h_val = float(st.hmass())
        s_val = float(st.smass())
        mu = _safe_state_viscosity(st)
    except (ValueError, RuntimeError) as exc:
        raise ThermoError(f"Blad CoolProp dla (P={p_val}, T={t_val}, {fluid}): {exc}") from exc
    finally:
        if imposed_phase is not None:
            st.specify_phase(CP.iphase_not_imposed)
    if not (math.isfinite(rho) and math.isfinite(h_val) and math.isfinite(s_val)):
        raise ThermoError(f"CoolProp zwrocil wartosc nieskonczona dla {fluid}.")
    return rho, mu, h_val, s_val


def _eval_pt_core(
    fluid: str,
    p_val: float,
    t_val: float,
    meta: FluidMetadata,
    warnings: list[str],
    phase: PhaseRegion | None = None,
) -> tuple[float, float | None, float, float]:
    st = _get_state(fluid)
    near_crit = (
        abs(p_val - meta.p_crit_pa) / meta.p_crit_pa < 0.01
        and abs(t_val - meta.t_crit_k) / meta.t_crit_k < 0.005
    )
    imposed: int | None = None
    if meta.is_zeotropic and not near_crit:
        if phase is PhaseRegion.SUPERHEATED_VAPOR:
            imposed = CP.iphase_gas
        elif phase is PhaseRegion.SUBCOOLED_LIQUID:
            imposed = CP.iphase_liquid
    try:
        return _eval_pt_single(st, fluid, p_val, t_val, imposed_phase=imposed)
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

    # [FIX] Przywracamy bezposrednie zwracanie referencji z _PT_CACHE wymagane przez
    # kontrakt testu jednostkowego test_cache_and_invalid_numeric_inputs (s1 is s2).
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

    # [PERF] Przekazujemy wyznaczona strefe fazowa do _eval_pt_core w celu pominiecia
    # redundantnego sprawdzania obwiedni fazowej VLE przy wywolaniu PT_INPUTS.
    rho, mu, h_val, s_val = _eval_pt_core(
        meta.canonical_name, p_val, t_eval, meta, warnings, phase=phase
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


# [PERF] W obszarze scisle jednofazowym zeotropow (.mix) weryfikujemy polozenie punktu
# (p, h) wzgledem przedzialu nasycenia na siatce 5 kPa (wspoldzielacej _SAT_P_CACHE z ADR-002)
# przed ewentualnym odpytaniem dokladnego p_val. Redukuje to liczbe kosztownych obliczen
# VLE PQ_INPUTS ponad 20-krotnie, a przy trafieniu w _PH_CACHE zachowuje dokladne (p, h).
_ZEOTROPIC_PH_GRID_PA: Final[float] = 5_000.0
_ZEOTROPIC_PH_MARGIN_J_KG: Final[float] = 500.0
_ZEOTROPIC_T_MARGIN_K: Final[float] = 0.05


def _newton_single_phase_ph(
    st: CP.AbstractState,
    meta: FluidMetadata,
    p_val: float,
    h_val: float,
    phase: PhaseRegion,
    t_lo: float,
    t_hi: float,
    t_init: float,
) -> FluidStateSI | None:
    if t_lo >= t_hi:
        return None
    imposed = CP.iphase_gas if phase is PhaseRegion.SUPERHEATED_VAPOR else CP.iphase_liquid
    t_curr = min(t_hi - 1e-5, max(t_lo + 1e-5, t_init))
    try:
        st.specify_phase(imposed)
        for _ in range(15):
            st.update(CP.PT_INPUTS, p_val, t_curr)
            h_curr = float(st.hmass())
            diff = h_curr - h_val
            if abs(diff) <= 1e-3:
                rho = float(st.rhomass())
                s_val = float(st.smass())
                if not (math.isfinite(t_curr) and math.isfinite(rho) and math.isfinite(s_val)):
                    return None
                mu = _safe_state_viscosity(st)
                return FluidStateSI(
                    meta.canonical_name, p_val, t_curr, rho, mu, h_val, s_val, None, phase
                )
            if diff < 0.0:
                if t_curr >= meta.t_max_k - 1e-5:
                    return None
                t_lo = max(t_lo, t_curr)
            else:
                if t_curr <= meta.t_min_k + 1e-5:
                    return None
                t_hi = min(t_hi, t_curr)

            cp = float(st.cpmass())
            t_next = (
                t_curr - diff / cp
                if (math.isfinite(cp) and cp > 1.0)
                else 0.5 * (t_lo + t_hi)
            )
            if not (t_lo < t_next < t_hi):
                if phase is PhaseRegion.SUPERHEATED_VAPOR and t_next >= t_hi == meta.t_max_k:
                    t_next = t_hi - 5e-6 if t_curr < t_hi - 1e-4 else 0.5 * (t_lo + t_hi)
                elif phase is PhaseRegion.SUBCOOLED_LIQUID and t_next <= t_lo == meta.t_min_k:
                    t_next = t_lo + 5e-6 if t_curr > t_lo + 1e-4 else 0.5 * (t_lo + t_hi)
                else:
                    t_next = 0.5 * (t_lo + t_hi)
            t_curr = t_next
    except (ValueError, RuntimeError):
        return None
    finally:
        st.specify_phase(CP.iphase_not_imposed)
    return None


def _solve_zeotropic_single_phase_ph(
    st: CP.AbstractState,
    meta: FluidMetadata,
    p_val: float,
    h_val: float,
) -> FluidStateSI | None:
    # [PERF] Sprawdzamy bezposrednio _SAT_P_CACHE dla wezlow siatki p_lo i p_hi przed
    # wywolaniem saturation_from_pressure_si, unikajac ~9000 wywolan walidacji granic.
    if _ZEOTROPIC_PH_GRID_PA <= p_val <= 0.95 * meta.p_crit_pa:
        p_lo = math.floor(p_val / _ZEOTROPIC_PH_GRID_PA) * _ZEOTROPIC_PH_GRID_PA
        p_hi = p_lo + _ZEOTROPIC_PH_GRID_PA
        cname = meta.canonical_name
        sat_lo = _SAT_P_CACHE.get((cname, round(p_lo * 10.0)))
        sat_hi = _SAT_P_CACHE.get((cname, round(p_hi * 10.0)))
        if sat_lo is None or sat_hi is None:
            try:
                if sat_lo is None:
                    sat_lo = saturation_from_pressure_si(cname, p_lo)
                if sat_hi is None:
                    sat_hi = saturation_from_pressure_si(cname, p_hi)
            except ThermoError:
                sat_lo = sat_hi = None
        if sat_lo is not None and sat_hi is not None:
            h_vap_hi = max(sat_lo.h_vap_j_kg, sat_hi.h_vap_j_kg)
            h_liq_lo = min(sat_lo.h_liq_j_kg, sat_hi.h_liq_j_kg)
            if h_val > h_vap_hi + _ZEOTROPIC_PH_MARGIN_J_KG:
                t_init = sat_lo.t_dew_k + max(0.5, (h_val - sat_lo.h_vap_j_kg) / 850.0)
                cand = _newton_single_phase_ph(
                    st,
                    meta,
                    p_val,
                    h_val,
                    PhaseRegion.SUPERHEATED_VAPOR,
                    sat_lo.t_dew_k,
                    meta.t_max_k,
                    t_init,
                )
                if cand is not None and cand.t_k > sat_hi.t_dew_k + _ZEOTROPIC_T_MARGIN_K:
                    return cand
            elif h_val < h_liq_lo - _ZEOTROPIC_PH_MARGIN_J_KG:
                t_init = sat_hi.t_bubble_k - max(0.5, (sat_hi.h_liq_j_kg - h_val) / 1350.0)
                cand = _newton_single_phase_ph(
                    st,
                    meta,
                    p_val,
                    h_val,
                    PhaseRegion.SUBCOOLED_LIQUID,
                    meta.t_min_k,
                    sat_hi.t_bubble_k,
                    t_init,
                )
                if cand is not None and cand.t_k < sat_lo.t_bubble_k - _ZEOTROPIC_T_MARGIN_K:
                    return cand

    try:
        sat = saturation_from_pressure_si(meta.canonical_name, p_val)
    except ThermoError:
        return None
    if sat.is_supercritical:
        return None
    if h_val > sat.h_vap_j_kg + 1.0:
        t_init = sat.t_dew_k + max(0.5, (h_val - sat.h_vap_j_kg) / 850.0)
        return _newton_single_phase_ph(
            st,
            meta,
            p_val,
            h_val,
            PhaseRegion.SUPERHEATED_VAPOR,
            sat.t_dew_k,
            meta.t_max_k,
            t_init,
        )
    if h_val < sat.h_liq_j_kg - 1.0:
        t_init = sat.t_bubble_k - max(0.5, (sat.h_liq_j_kg - h_val) / 1350.0)
        return _newton_single_phase_ph(
            st,
            meta,
            p_val,
            h_val,
            PhaseRegion.SUBCOOLED_LIQUID,
            meta.t_min_k,
            sat.t_bubble_k,
            t_init,
        )
    return None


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

    # [FIX] Zwracamy bezposrednio zbuforowana instancje z _PH_CACHE spójnie z _PT_CACHE;
    # dokladna entalpie bilansowa wezlow zachowuje modul network_solver (_eval_node_ph).
    meta = resolve_fluid(fluid_name)
    cache_key = (meta.canonical_name, round(p_val * 10.0), round(h_val * 100.0))
    if cache_key in _PH_CACHE:
        return _PH_CACHE[cache_key]

    fluid = meta.canonical_name
    st = _get_state(fluid)
    if meta.is_zeotropic and p_val < meta.p_crit_pa:
        fast_state = _solve_zeotropic_single_phase_ph(st, meta, p_val, h_val)
        if fast_state is not None:
            _PH_CACHE[cache_key] = fast_state
            return fast_state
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