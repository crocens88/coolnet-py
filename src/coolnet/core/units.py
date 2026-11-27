"""Bezstanowy modul konwersji jednostek inzynierskich na uklad SI i z powrotem."""

import math
from enum import StrEnum
from typing import Final


class UnitConversionError(ValueError):
    """Blad konwersji jednostek, niezgodnosci wymiarowej lub wartosci."""


STANDARD_ATMOSPHERE_PA: Final[float] = 101_325.0
KELVIN_OFFSET: Final[float] = 273.15
P_ATM_MIN_PA: Final[float] = 30_000.0
P_ATM_MAX_PA: Final[float] = 115_000.0


class QuantityCategory(StrEnum):
    """Kategorie wielkosci proporcjonalnych z zerem bezwzglednym."""

    LENGTH = "length"
    AREA = "area"
    VOLUME = "volume"
    MASS_FLOW = "mass_flow"
    VOLUME_FLOW = "volume_flow"
    VELOCITY = "velocity"
    DENSITY = "density"
    DYNAMIC_VISCOSITY = "dynamic_viscosity"
    SPECIFIC_ENTHALPY = "specific_enthalpy"
    POWER = "power"


_PROPORTIONAL_FACTORS: Final[dict[QuantityCategory, dict[str, float]]] = {
    QuantityCategory.LENGTH: {
        "m": 1.0,
        "cm": 1e-2,
        "mm": 1e-3,
        "um": 1e-6,
        "\u00b5m": 1e-6,
        "\u03bcm": 1e-6,
    },
    QuantityCategory.AREA: {"m2": 1.0, "cm2": 1e-4, "mm2": 1e-6},
    QuantityCategory.VOLUME: {"m3": 1.0, "dm3": 1e-3, "L": 1e-3, "cm3": 1e-6},
    QuantityCategory.MASS_FLOW: {"kg/s": 1.0, "kg/h": 1.0 / 3600.0, "g/s": 1e-3},
    QuantityCategory.VOLUME_FLOW: {
        "m3/s": 1.0,
        "m3/h": 1.0 / 3600.0,
        "L/s": 1e-3,
        "L/min": 1e-3 / 60.0,
    },
    QuantityCategory.VELOCITY: {"m/s": 1.0},
    QuantityCategory.DENSITY: {"kg/m3": 1.0, "g/cm3": 1000.0},
    QuantityCategory.DYNAMIC_VISCOSITY: {"Pa*s": 1.0, "mPa*s": 1e-3, "cP": 1e-3},
    QuantityCategory.SPECIFIC_ENTHALPY: {"J/kg": 1.0, "kJ/kg": 1000.0},
    QuantityCategory.POWER: {"W": 1.0, "kW": 1000.0},
}

_TEMP_UNITS: Final[frozenset[str]] = frozenset({"K", "C", "°C"})

_PRESSURE_ABS_FACTORS: Final[dict[str, float]] = {
    "Pa(a)": 1.0,
    "kPa(a)": 1e3,
    "MPa(a)": 1e6,
    "bar(a)": 1e5,
}

_PRESSURE_GAUGE_FACTORS: Final[dict[str, float]] = {
    "Pa(g)": 1.0,
    "kPa(g)": 1e3,
    "MPa(g)": 1e6,
    "bar(g)": 1e5,
}

_PRESSURE_DELTA_FACTORS: Final[dict[str, float]] = {
    "Pa": 1.0,
    "hPa": 100.0,
    "mbar": 100.0,
    "kPa": 1e3,
    "MPa": 1e6,
    "bar": 1e5,
}


def _validate_number(value: float, name: str = "value") -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        msg = f"Parametr '{name}' musi byc liczba rzeczywista."
        raise UnitConversionError(msg)
    result = float(value)
    if not math.isfinite(result):
        msg = f"Parametr '{name}' musi byc skonczony (otrzymano {value})."
        raise UnitConversionError(msg)
    return result


def _validate_p_atm(p_atm_pa: float) -> float:
    p_atm = _validate_number(p_atm_pa, "p_atm_pa")
    if not (P_ATM_MIN_PA <= p_atm <= P_ATM_MAX_PA):
        msg = (
            f"Cisnienie atmosferyczne {p_atm} Pa poza zakresem "
            f"[{P_ATM_MIN_PA}, {P_ATM_MAX_PA}] Pa."
        )
        raise UnitConversionError(msg)
    return p_atm


def _get_proportional_factor(unit: str, category: QuantityCategory) -> float:
    if (
        not isinstance(category, QuantityCategory)
        or category not in _PROPORTIONAL_FACTORS
    ):
        msg = f"Nieznana kategoria wielkosci: {category!r}."
        raise UnitConversionError(msg)
    if not isinstance(unit, str):
        msg = "Symbol jednostki musi byc tekstem."
        raise UnitConversionError(msg)
    factors = _PROPORTIONAL_FACTORS[category]
    if unit not in factors:
        msg = f"Nieznana jednostka '{unit}' dla kategorii '{category.value}'."
        raise UnitConversionError(msg)
    return factors[unit]


def to_si(value: float, unit: str, category: QuantityCategory) -> float:
    """Przelicza wielkosc proporcjonalna na podstawowa jednostke SI."""
    val = _validate_number(value)
    factor = _get_proportional_factor(unit, category)
    result = val * factor
    if not math.isfinite(result):
        msg = "Wynik konwersji do SI przekroczyl zakres liczb skonczonych."
        raise UnitConversionError(msg)
    return result


def from_si(
    value_si: float,
    target_unit: str,
    category: QuantityCategory,
) -> float:
    """Przelicza wielkosc proporcjonalna z SI na jednostke docelowa."""
    val = _validate_number(value_si, "value_si")
    factor = _get_proportional_factor(target_unit, category)
    result = val / factor
    if not math.isfinite(result):
        msg = "Wynik konwersji z SI przekroczyl zakres liczb skonczonych."
        raise UnitConversionError(msg)
    return result


def convert_proportional(
    value: float,
    from_unit: str,
    to_unit: str,
    category: QuantityCategory,
) -> float:
    """Przelicza wielkosc proporcjonalna w obrebie tej samej kategorii."""
    si_val = to_si(value, from_unit, category)
    return from_si(si_val, to_unit, category)


def temp_to_si(value: float, unit: str) -> float:
    """Przelicza temperature stanu na kelwiny (K), odrzucajac T <= 0 K."""
    val = _validate_number(value)
    if not isinstance(unit, str) or unit not in _TEMP_UNITS:
        msg = f"Nieznana jednostka temperatury stanu: {unit!r}."
        raise UnitConversionError(msg)
    temp_k = val if unit == "K" else val + KELVIN_OFFSET
    if temp_k <= 0.0 or not math.isfinite(temp_k):
        msg = f"Temperatura stanu musi spelniac T > 0 K (otrzymano {temp_k} K)."
        raise UnitConversionError(msg)
    return temp_k


def temp_from_si(temp_k: float, target_unit: str) -> float:
    """Przelicza temperature stanu z kelwinow (K) na jednostke docelowa."""
    val = _validate_number(temp_k, "temp_k")
    if val <= 0.0:
        msg = f"Temperatura stanu musi spelniac T > 0 K (otrzymano {val} K)."
        raise UnitConversionError(msg)
    if not isinstance(target_unit, str) or target_unit not in _TEMP_UNITS:
        msg = f"Nieznana docelowa jednostka temperatury stanu: {target_unit!r}."
        raise UnitConversionError(msg)
    return val if target_unit == "K" else val - KELVIN_OFFSET


def temp_delta_to_si(delta_value: float, unit: str) -> float:
    """Przelicza roznice temperatur na K bez przesuniecia o 273.15."""
    val = _validate_number(delta_value, "delta_value")
    if not isinstance(unit, str) or unit not in _TEMP_UNITS:
        msg = f"Nieznana jednostka roznicy temperatur: {unit!r}."
        raise UnitConversionError(msg)
    return val


def temp_delta_from_si(delta_k: float, target_unit: str) -> float:
    """Przelicza roznice temperatur z K na jednostke docelowa."""
    val = _validate_number(delta_k, "delta_k")
    if not isinstance(target_unit, str) or target_unit not in _TEMP_UNITS:
        msg = f"Nieznana docelowa jednostka roznicy temperatur: {target_unit!r}."
        raise UnitConversionError(msg)
    return val


def pressure_state_to_si(
    value: float,
    unit: str,
    p_atm_pa: float = STANDARD_ATMOSPHERE_PA,
) -> float:
    """Przelicza cisnienie stanu (a)/(g) na cisnienie absolutne w Pa."""
    val = _validate_number(value)
    p_atm = _validate_p_atm(p_atm_pa)
    if not isinstance(unit, str):
        msg = "Symbol jednostki cisnienia musi byc tekstem."
        raise UnitConversionError(msg)
    if unit in _PRESSURE_ABS_FACTORS:
        p_abs = val * _PRESSURE_ABS_FACTORS[unit]
    elif unit in _PRESSURE_GAUGE_FACTORS:
        p_abs = val * _PRESSURE_GAUGE_FACTORS[unit] + p_atm
    else:
        msg = f"Niejednoznaczna lub nieznana jednostka stanu: {unit!r}."
        raise UnitConversionError(msg)
    if p_abs <= 0.0 or not math.isfinite(p_abs):
        msg = f"Cisnienie absolutne musi byc > 0 Pa (otrzymano {p_abs} Pa)."
        raise UnitConversionError(msg)
    return p_abs


def pressure_state_from_si(
    p_abs_pa: float,
    target_unit: str,
    p_atm_pa: float = STANDARD_ATMOSPHERE_PA,
) -> float:
    """Przelicza cisnienie absolutne w Pa na docelowa jednostke stanu (a)/(g)."""
    p_abs = _validate_number(p_abs_pa, "p_abs_pa")
    p_atm = _validate_p_atm(p_atm_pa)
    if p_abs <= 0.0:
        msg = f"Cisnienie absolutne musi byc > 0 Pa (otrzymano {p_abs} Pa)."
        raise UnitConversionError(msg)
    if not isinstance(target_unit, str):
        msg = "Docelowy symbol jednostki cisnienia musi byc tekstem."
        raise UnitConversionError(msg)
    if target_unit in _PRESSURE_ABS_FACTORS:
        return p_abs / _PRESSURE_ABS_FACTORS[target_unit]
    if target_unit in _PRESSURE_GAUGE_FACTORS:
        return (p_abs - p_atm) / _PRESSURE_GAUGE_FACTORS[target_unit]
    msg = f"Docelowa jednostka stanu wymaga (a) lub (g): {target_unit!r}."
    raise UnitConversionError(msg)


def pressure_delta_to_si(delta_value: float, unit: str) -> float:
    """Przelicza roznice/spadek cisnienia na Pa (bez jednostek (a) i (g))."""
    val = _validate_number(delta_value, "delta_value")
    if not isinstance(unit, str) or unit not in _PRESSURE_DELTA_FACTORS:
        msg = f"Nieprawidlowa jednostka roznicy cisnien: {unit!r}."
        raise UnitConversionError(msg)
    result = val * _PRESSURE_DELTA_FACTORS[unit]
    if not math.isfinite(result):
        msg = "Wynik konwersji roznicy cisnien przekroczyl zakres skonczony."
        raise UnitConversionError(msg)
    return result


def pressure_delta_from_si(delta_pa: float, target_unit: str) -> float:
    """Przelicza roznice/spadek cisnienia z Pa na jednostke docelowa."""
    val = _validate_number(delta_pa, "delta_pa")
    if (
        not isinstance(target_unit, str)
        or target_unit not in _PRESSURE_DELTA_FACTORS
    ):
        msg = f"Nieprawidlowa docelowa jednostka roznicy cisnien: {target_unit!r}."
        raise UnitConversionError(msg)
    return val / _PRESSURE_DELTA_FACTORS[target_unit]