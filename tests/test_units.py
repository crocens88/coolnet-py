"""Testy jednostkowe systemu konwersji jednostek SI (Zadanie M1.1)."""

import math

import pytest

from coolnet.core.units import (
    KELVIN_OFFSET,
    P_ATM_MAX_PA,
    P_ATM_MIN_PA,
    STANDARD_ATMOSPHERE_PA,
    QuantityCategory,
    UnitConversionError,
    convert_proportional,
    from_si,
    pressure_delta_from_si,
    pressure_delta_to_si,
    pressure_state_from_si,
    pressure_state_to_si,
    temp_delta_from_si,
    temp_delta_to_si,
    temp_from_si,
    temp_to_si,
    to_si,
)


@pytest.mark.parametrize(
    ("category", "unit", "expected_si_for_one"),
    [
        (QuantityCategory.LENGTH, "m", 1.0),
        (QuantityCategory.LENGTH, "cm", 1e-2),
        (QuantityCategory.LENGTH, "mm", 1e-3),
        (QuantityCategory.LENGTH, "um", 1e-6),
        (QuantityCategory.LENGTH, "\u00b5m", 1e-6),
        (QuantityCategory.LENGTH, "\u03bcm", 1e-6),
        (QuantityCategory.AREA, "m2", 1.0),
        (QuantityCategory.AREA, "cm2", 1e-4),
        (QuantityCategory.AREA, "mm2", 1e-6),
        (QuantityCategory.VOLUME, "m3", 1.0),
        (QuantityCategory.VOLUME, "dm3", 1e-3),
        (QuantityCategory.VOLUME, "L", 1e-3),
        (QuantityCategory.VOLUME, "cm3", 1e-6),
        (QuantityCategory.MASS_FLOW, "kg/s", 1.0),
        (QuantityCategory.MASS_FLOW, "kg/h", 1.0 / 3600.0),
        (QuantityCategory.MASS_FLOW, "g/s", 1e-3),
        (QuantityCategory.VOLUME_FLOW, "m3/s", 1.0),
        (QuantityCategory.VOLUME_FLOW, "m3/h", 1.0 / 3600.0),
        (QuantityCategory.VOLUME_FLOW, "L/s", 1e-3),
        (QuantityCategory.VOLUME_FLOW, "L/min", 1e-3 / 60.0),
        (QuantityCategory.VELOCITY, "m/s", 1.0),
        (QuantityCategory.DENSITY, "kg/m3", 1.0),
        (QuantityCategory.DENSITY, "g/cm3", 1000.0),
        (QuantityCategory.DYNAMIC_VISCOSITY, "Pa*s", 1.0),
        (QuantityCategory.DYNAMIC_VISCOSITY, "mPa*s", 1e-3),
        (QuantityCategory.DYNAMIC_VISCOSITY, "cP", 1e-3),
        (QuantityCategory.SPECIFIC_ENTHALPY, "J/kg", 1.0),
        (QuantityCategory.SPECIFIC_ENTHALPY, "kJ/kg", 1000.0),
        (QuantityCategory.POWER, "W", 1.0),
        (QuantityCategory.POWER, "kW", 1000.0),
    ],
)
def test_proportional_roundtrip_and_factors(
    category: QuantityCategory,
    unit: str,
    expected_si_for_one: float,
) -> None:
    sample = 37.425
    si_val = to_si(sample, unit, category)
    assert si_val == pytest.approx(sample * expected_si_for_one, rel=1e-14)
    restored = from_si(si_val, unit, category)
    assert restored == pytest.approx(sample, rel=1e-14)


def test_convert_proportional_and_category_mismatch() -> None:
    converted = convert_proportional(
        3600.0,
        "kg/h",
        "g/s",
        QuantityCategory.MASS_FLOW,
    )
    assert converted == pytest.approx(1000.0, rel=1e-14)
    with pytest.raises(UnitConversionError):
        to_si(1.0, "m", QuantityCategory.AREA)
    with pytest.raises(UnitConversionError):
        from_si(1.0, "psi", QuantityCategory.POWER)


def test_temperature_state_vs_delta() -> None:
    assert KELVIN_OFFSET == 273.15
    assert temp_to_si(10.0, "C") == 283.15
    assert temp_to_si(10.0, "°C") == 283.15
    assert temp_to_si(283.15, "K") == 283.15
    assert temp_from_si(283.15, "°C") == pytest.approx(10.0, rel=1e-14)

    assert temp_delta_to_si(10.0, "C") == 10.0
    assert temp_delta_to_si(-15.0, "°C") == -15.0
    assert temp_delta_from_si(-15.0, "C") == -15.0
    assert temp_delta_from_si(0.0, "K") == 0.0

    with pytest.raises(UnitConversionError):
        temp_to_si(-273.15, "°C")
    with pytest.raises(UnitConversionError):
        temp_to_si(-300.0, "C")
    with pytest.raises(UnitConversionError):
        temp_from_si(0.0, "C")
    with pytest.raises(UnitConversionError):
        temp_to_si(20.0, "F")


def test_pressure_state_and_delta() -> None:
    assert STANDARD_ATMOSPHERE_PA == 101_325.0
    assert P_ATM_MIN_PA == 30_000.0
    assert P_ATM_MAX_PA == 115_000.0

    assert pressure_state_to_si(0.0, "bar(g)") == 101_325.0
    assert pressure_state_to_si(2.5, "bar(a)") == pytest.approx(250_000.0, rel=1e-14)
    assert pressure_state_from_si(201_325.0, "bar(g)") == pytest.approx(1.0, rel=1e-14)
    assert pressure_state_from_si(100_000.0, "kPa(a)") == pytest.approx(
        100.0,
        rel=1e-14,
    )

    assert pressure_delta_to_si(-0.5, "bar") == -50_000.0
    assert pressure_delta_to_si(250.0, "mbar") == pytest.approx(25_000.0, rel=1e-14)
    assert pressure_delta_to_si(250.0, "hPa") == pytest.approx(25_000.0, rel=1e-14)
    assert pressure_delta_from_si(-50_000.0, "kPa") == pytest.approx(-50.0, rel=1e-14)

    for ambiguous in ("bar", "kPa", "Pa"):
        with pytest.raises(UnitConversionError):
            pressure_state_to_si(1.0, ambiguous)
        with pytest.raises(UnitConversionError):
            pressure_state_from_si(100_000.0, ambiguous)

    with pytest.raises(UnitConversionError):
        pressure_state_to_si(-1.02, "bar(g)")
    with pytest.raises(UnitConversionError):
        pressure_state_from_si(0.0, "bar(a)")
    with pytest.raises(UnitConversionError):
        pressure_state_to_si(1.0, "bar(g)", p_atm_pa=20_000.0)
    with pytest.raises(UnitConversionError):
        pressure_state_to_si(1.0, "bar(a)", p_atm_pa=120_000.0)
    with pytest.raises(UnitConversionError):
        pressure_delta_to_si(1.0, "bar(g)")
    with pytest.raises(UnitConversionError):
        pressure_delta_from_si(1000.0, "bar(a)")


@pytest.mark.parametrize("bad_value", [math.nan, math.inf, -math.inf, True, False])
def test_rejects_non_finite_and_bool_values(bad_value: float) -> None:
    with pytest.raises(UnitConversionError):
        to_si(bad_value, "m", QuantityCategory.LENGTH)
    with pytest.raises(UnitConversionError):
        from_si(bad_value, "m", QuantityCategory.LENGTH)
    with pytest.raises(UnitConversionError):
        temp_to_si(bad_value, "C")
    with pytest.raises(UnitConversionError):
        temp_from_si(bad_value, "C")
    with pytest.raises(UnitConversionError):
        temp_delta_to_si(bad_value, "K")
    with pytest.raises(UnitConversionError):
        pressure_state_to_si(bad_value, "bar(a)")
    with pytest.raises(UnitConversionError):
        pressure_state_to_si(1.0, "bar(g)", p_atm_pa=bad_value)
    with pytest.raises(UnitConversionError):
        pressure_delta_to_si(bad_value, "Pa")