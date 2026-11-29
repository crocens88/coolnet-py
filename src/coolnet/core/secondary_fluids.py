"""Bezstanowy moduł właściwości termodynamicznych i transportowych nośników ciepła (SI)."""

import math
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final

from coolnet.core.validation import (
    P_ABS_MAX_PA,
    REL_TOLERANCE,
    TEMP_MAX_K,
    TEMP_MIN_K,
)

# [FIX] Importing PropsSI from CoolProp.CoolProp at module import time pulled CoolProp
# into sys.modules through pipe_solver when importing coolnet.project models. A lazy
# callable wrapper loads CoolProp.CoolProp via importlib on first call without adding new
# coolnet dependencies. Public signatures and monkeypatch compatibility remain intact.
if TYPE_CHECKING:
    from CoolProp.CoolProp import PropsSI
else:

    class _LazyPropsSI:
        """Leniwy wrapper opoznionej inicjalizacji CoolProp.CoolProp.PropsSI."""

        __slots__ = ("_module",)

        def __init__(self) -> None:
            self._module: ModuleType | None = None

        def __call__(self, *args: Any) -> Any:
            if self._module is None:
                self._module = import_module("CoolProp.CoolProp")
            return self._module.PropsSI(*args)

    PropsSI = _LazyPropsSI()


class SecondaryFluidError(ValueError):
    """Wyjątek domenowy dla błędów walidacji i obliczeń nośników ciepła."""


class SecondaryFluidType(StrEnum):
    """Obsługiwane jednofazowe nośniki ciepła."""

    WATER = "water"
    ETHYLENE_GLYCOL = "MEG"
    PROPYLENE_GLYCOL = "MPG"


GLYCOL_MASS_FRACTION_MAX: Final[float] = 0.60
FREEZE_MARGIN_WARN_K: Final[float] = 5.0
WATER_FREEZE_TEMP_K: Final[float] = 273.15
WATER_CRIT_PRESSURE_PA: Final[float] = 22_064_000.0
MOLAR_MASS_WATER_KG_MOL: Final[float] = 0.01801528
MOLAR_MASS_MEG_KG_MOL: Final[float] = 0.062068
MOLAR_MASS_MPG_KG_MOL: Final[float] = 0.076095
RHO_WATER_20C_KG_M3: Final[float] = 998.21
RHO_MEG_20C_KG_M3: Final[float] = 1113.2
RHO_MPG_20C_KG_M3: Final[float] = 1036.2

_WATER_CRIT_TEMP_K: Final[float] = 647.096
_WATER_BOIL_BUFFER_K: Final[float] = 0.02
_INCOMP_TMIN_ARTIFACT_SPAN_K: Final[float] = 0.5
_INCOMP_TMIN_SHIFT_K: Final[float] = 1e-4

_CARRIER_ALIASES: Final[dict[str, SecondaryFluidType]] = {
    "water": SecondaryFluidType.WATER,
    "woda": SecondaryFluidType.WATER,
    "h2o": SecondaryFluidType.WATER,
    "r718": SecondaryFluidType.WATER,
    "meg": SecondaryFluidType.ETHYLENE_GLYCOL,
    "eg": SecondaryFluidType.ETHYLENE_GLYCOL,
    "ethylene_glycol": SecondaryFluidType.ETHYLENE_GLYCOL,
    "glikol_etylenowy": SecondaryFluidType.ETHYLENE_GLYCOL,
    "mpg": SecondaryFluidType.PROPYLENE_GLYCOL,
    "pg": SecondaryFluidType.PROPYLENE_GLYCOL,
    "propylene_glycol": SecondaryFluidType.PROPYLENE_GLYCOL,
    "glikol_propylenowy": SecondaryFluidType.PROPYLENE_GLYCOL,
}


@dataclass(frozen=True, slots=True)
class SecondaryFluidStateSI:
    """Stan termodynamiczny i transportowy jednofazowego nośnika ciepła w SI."""

    carrier: SecondaryFluidType
    mass_fraction: float
    p_abs_pa: float
    t_k: float
    rho_kg_m3: float
    mu_pa_s: float
    cp_j_kg_k: float
    h_j_kg: float
    t_freeze_k: float
    freeze_margin_k: float
    t_boil_k: float | None
    warnings: tuple[str, ...] = ()


def _validate_finite_float(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SecondaryFluidError(f"{name} musi być liczbą rzeczywistą, otrzymano: {value!r}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise SecondaryFluidError(f"{name} musi być wartością skończoną, otrzymano: {value!r}")
    return numeric


def _props_si(
    output: str,
    name1: str,
    prop1: float,
    name2: str,
    prop2: float,
    fluid: str,
) -> float:
    try:
        result = float(PropsSI(output, name1, prop1, name2, prop2, fluid))
    except (ValueError, RuntimeError) as exc:
        raise SecondaryFluidError(
            f"Błąd CoolProp przy wyznaczaniu {output} dla {fluid}: {exc}"
        ) from exc
    if not math.isfinite(result):
        raise SecondaryFluidError(f"CoolProp zwrócił nieskończoną wartość {output} dla {fluid}.")
    return result


def resolve_secondary_fluid_type(carrier: SecondaryFluidType | str) -> SecondaryFluidType:
    """Rozpoznaje typ nośnika ciepła z wartości enum lub synonimu tekstowego."""
    if isinstance(carrier, SecondaryFluidType):
        return carrier
    if not isinstance(carrier, str):
        raise SecondaryFluidError(f"Nieobsługiwany typ nośnika ciepła: {carrier!r}")
    normalized = carrier.strip().lower()
    resolved = _CARRIER_ALIASES.get(normalized)
    if resolved is None:
        raise SecondaryFluidError(f"Nieznany nośnik ciepła: {carrier!r}")
    return resolved


def glycol_volume_to_mass_fraction(
    carrier: SecondaryFluidType | str,
    volume_fraction: float,
) -> float:
    """Przelicza ułamek objętościowy glikolu w 20°C na ułamek masowy."""
    carrier_type = resolve_secondary_fluid_type(carrier)
    if carrier_type is SecondaryFluidType.WATER:
        raise SecondaryFluidError("Konwersja stężenia nie dotyczy czystej wody.")

    phi_g = _validate_finite_float(volume_fraction, "volume_fraction")
    if not (0.0 < phi_g < 1.0):
        raise SecondaryFluidError(
            f"Ułamek objętościowy glikolu musi należeć do (0, 1), otrzymano: {phi_g}"
        )

    rho_g = (
        RHO_MEG_20C_KG_M3
        if carrier_type is SecondaryFluidType.ETHYLENE_GLYCOL
        else RHO_MPG_20C_KG_M3
    )
    w_g = (phi_g * rho_g) / (phi_g * rho_g + (1.0 - phi_g) * RHO_WATER_20C_KG_M3)
    if w_g > GLYCOL_MASS_FRACTION_MAX:
        raise SecondaryFluidError(
            f"Wyznaczony ułamek masowy ({w_g:.4f}) przekracza limit {GLYCOL_MASS_FRACTION_MAX:.2f}."
        )
    return w_g


def _compute_water_state(p_abs_pa: float, t_k: float) -> SecondaryFluidStateSI:
    t_freeze_k = WATER_FREEZE_TEMP_K
    if t_k <= t_freeze_k:
        raise SecondaryFluidError(
            f"Temperatura wody ({t_k:.2f} K) jest równa lub niższa od punktu zamarzania."
        )

    if p_abs_pa < WATER_CRIT_PRESSURE_PA:
        t_boil_k: float | None = _props_si("T", "P", p_abs_pa, "Q", 0.0, "Water")
        if t_k >= t_boil_k - _WATER_BOIL_BUFFER_K:
            raise SecondaryFluidError(
                f"Temperatura wody ({t_k:.2f} K) osiąga lub przekracza wrzenie ({t_boil_k:.2f} K)."
            )
    else:
        t_boil_k = None
        if t_k >= _WATER_CRIT_TEMP_K:
            raise SecondaryFluidError(
                f"Temperatura wody ({t_k:.2f} K) osiąga lub przekracza punkt krytyczny."
            )

    rho = _props_si("D", "P", p_abs_pa, "T", t_k, "Water")
    mu = _props_si("V", "P", p_abs_pa, "T", t_k, "Water")
    cp = _props_si("C", "P", p_abs_pa, "T", t_k, "Water")
    h = _props_si("H", "P", p_abs_pa, "T", t_k, "Water")
    return _build_state(
        SecondaryFluidType.WATER, 0.0, p_abs_pa, t_k, rho, mu, cp, h, t_freeze_k, t_boil_k
    )


def _compute_glycol_state(
    carrier_type: SecondaryFluidType,
    p_abs_pa: float,
    t_k: float,
    w_g: float,
) -> SecondaryFluidStateSI:
    fluid_str = f"INCOMP::{carrier_type.value}[{w_g:.6f}]"
    t_freeze_raw = _props_si("T_freeze", "T", 300.0, "P", 101325.0, fluid_str)
    t_min_raw = _props_si("Tmin", "T", 300.0, "P", 101325.0, fluid_str)
    t_max_raw = _props_si("Tmax", "T", 300.0, "P", 101325.0, fluid_str)

    t_freeze_k = min(t_freeze_raw, WATER_FREEZE_TEMP_K)
    if t_k <= max(t_freeze_k, round(t_freeze_k, 4)):
        raise SecondaryFluidError(
            f"Temperatura roztworu ({t_k:.2f} K) jest równa lub niższa od krzepnięcia "
            f"({t_freeze_k:.2f} K)."
        )

    molar_mass_g = (
        MOLAR_MASS_MEG_KG_MOL
        if carrier_type is SecondaryFluidType.ETHYLENE_GLYCOL
        else MOLAR_MASS_MPG_KG_MOL
    )
    n_w = (1.0 - w_g) / MOLAR_MASS_WATER_KG_MOL
    n_g = w_g / molar_mass_g
    x_w = n_w / (n_w + n_g)
    p_eff = p_abs_pa / x_w

    if p_eff < WATER_CRIT_PRESSURE_PA:
        t_boil_k: float | None = _props_si("T", "P", p_eff, "Q", 0.0, "Water")
        if t_k >= min(t_boil_k, round(t_boil_k, 4)):
            raise SecondaryFluidError(
                f"Temperatura roztworu ({t_k:.2f} K) osiąga lub przekracza wrzenie "
                f"({t_boil_k:.2f} K) przy ciśnieniu {p_abs_pa:.1f} Pa."
            )
    else:
        t_boil_k = None

    if t_k > t_max_raw:
        raise SecondaryFluidError(
            f"Temperatura ({t_k:.2f} K) przekracza górną granicę korelacji ({t_max_raw:.2f} K)."
        )

    t_eval = t_k
    if t_k < t_min_raw:
        if t_min_raw - t_freeze_k < _INCOMP_TMIN_ARTIFACT_SPAN_K:
            t_eval = t_min_raw + _INCOMP_TMIN_SHIFT_K
        else:
            raise SecondaryFluidError(
                f"Temperatura ({t_k:.2f} K) jest poniżej zakresu korelacji ({t_min_raw:.2f} K)."
            )

    rho = _props_si("D", "T", t_eval, "P", p_abs_pa, fluid_str)
    mu = _props_si("V", "T", t_eval, "P", p_abs_pa, fluid_str)
    cp = _props_si("C", "T", t_eval, "P", p_abs_pa, fluid_str)
    h = _props_si("H", "T", t_eval, "P", p_abs_pa, fluid_str)
    return _build_state(
        carrier_type, w_g, p_abs_pa, t_k, rho, mu, cp, h, t_freeze_k, t_boil_k
    )


def _build_state(
    carrier: SecondaryFluidType,
    w_g: float,
    p_abs_pa: float,
    t_k: float,
    rho: float,
    mu: float,
    cp: float,
    h: float,
    t_freeze_k: float,
    t_boil_k: float | None,
) -> SecondaryFluidStateSI:
    freeze_margin_k = t_k - t_freeze_k
    warnings: tuple[str, ...] = ()
    if 0.0 < freeze_margin_k < FREEZE_MARGIN_WARN_K:
        warn_msg = (
            f"Mały zapas od temperatury krzepnięcia ({freeze_margin_k:.2f} K < "
            f"{FREEZE_MARGIN_WARN_K:.1f} K) — ryzyko wzrostu lepkości."
        )
        warnings = (warn_msg,)
    return SecondaryFluidStateSI(
        carrier=carrier,
        mass_fraction=w_g,
        p_abs_pa=p_abs_pa,
        t_k=t_k,
        rho_kg_m3=rho,
        mu_pa_s=mu,
        cp_j_kg_k=cp,
        h_j_kg=h,
        t_freeze_k=t_freeze_k,
        freeze_margin_k=freeze_margin_k,
        t_boil_k=t_boil_k,
        warnings=warnings,
    )


@lru_cache(maxsize=4096)
def _compute_secondary_fluid_state_cached(
    carrier_type: SecondaryFluidType,
    p_abs_pa: float,
    t_k: float,
    w_g: float,
) -> SecondaryFluidStateSI:
    if carrier_type is SecondaryFluidType.WATER:
        return _compute_water_state(p_abs_pa, t_k)
    return _compute_glycol_state(carrier_type, p_abs_pa, t_k, w_g)


def clear_secondary_fluid_cache() -> None:
    """Czyści wewnętrzny bufor obliczeń stanów nośnika ciepła."""
    _compute_secondary_fluid_state_cached.cache_clear()


def secondary_fluid_state_si(
    carrier: SecondaryFluidType | str,
    p_abs_pa: float,
    t_k: float,
    mass_fraction: float = 0.0,
) -> SecondaryFluidStateSI:
    """Wyznacza stan jednofazowego nośnika ciepła w jednostkach SI."""
    carrier_type = resolve_secondary_fluid_type(carrier)
    p_val = _validate_finite_float(p_abs_pa, "p_abs_pa")
    t_val = _validate_finite_float(t_k, "t_k")
    w_val = _validate_finite_float(mass_fraction, "mass_fraction")

    if not (0.0 < p_val <= P_ABS_MAX_PA):
        raise SecondaryFluidError(
            f"Ciśnienie absolutne poza zakresem (0, {P_ABS_MAX_PA}]: {p_val} Pa."
        )
    if not (TEMP_MIN_K <= t_val <= TEMP_MAX_K):
        raise SecondaryFluidError(
            f"Temperatura poza zakresem [{TEMP_MIN_K}, {TEMP_MAX_K}]: {t_val} K."
        )

    if carrier_type is SecondaryFluidType.WATER:
        if abs(w_val) > REL_TOLERANCE:
            raise SecondaryFluidError(
                f"Dla czystej wody mass_fraction musi wynosić 0.0, otrzymano: {w_val}"
            )
        w_g = 0.0
    else:
        if not (0.0 < w_val <= GLYCOL_MASS_FRACTION_MAX):
            raise SecondaryFluidError(
                f"Stężenie masowe glikolu musi należeć do (0, {GLYCOL_MASS_FRACTION_MAX}], "
                f"otrzymano: {w_val}"
            )
        w_g = w_val

    return _compute_secondary_fluid_state_cached(
        carrier_type,
        round(p_val, 1),
        round(t_val, 4),
        round(w_g, 6),
    )


def mass_flow_from_heat_power_si(
    heat_power_w: float,
    cp_j_kg_k: float,
    temp_delta_k: float,
) -> float:
    """Wyznacza strumień masy nośnika [kg/s] z bilansu mocy cieplnej."""
    q_val = _validate_finite_float(heat_power_w, "heat_power_w")
    cp_val = _validate_finite_float(cp_j_kg_k, "cp_j_kg_k")
    dt_val = _validate_finite_float(temp_delta_k, "temp_delta_k")

    if q_val < 0.0:
        raise SecondaryFluidError(f"Moc cieplna nie może być ujemna: {q_val} W.")
    if cp_val <= 0.0:
        raise SecondaryFluidError(f"Ciepło właściwe musi być dodatnie: {cp_val} J/(kg·K).")
    if dt_val <= 0.0:
        raise SecondaryFluidError(f"Różnica temperatur musi być dodatnia: {dt_val} K.")
    if q_val == 0.0:
        return 0.0
    return q_val / (cp_val * dt_val)