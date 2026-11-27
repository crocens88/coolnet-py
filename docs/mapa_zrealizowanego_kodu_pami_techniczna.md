# MAPA ZREALIZOWANEGO KODU: COOLNET-PY

> **ZASADA UŻYTKOWANIA:** Ten dokument zawiera wyłącznie techniczny opis plików, klas, funkcji i struktur danych, które **zostały już fizycznie napisane, uruchomione u Użytkownika i przeszły testy automatyczne**. Nie wolno wpisywać tu planowanych modułów. Rola `boss` używa tego pliku jako jedynego źródła prawdy o istniejących importach i sygnaturach.

---

## 1. Struktura fizyczna repozytorium
```text
coolnet-py/
├── pyproject.toml
├── .gitignore
├── docs/
│   ├── plan_ramowy.md
│   ├── mapa_kodu.md
│   ├── status.md
│   ├── zeszyt_01_jednostki_i_walidacja.md
│   ├── zeszyt_02_termodynamika_czynnikow.md
│   ├── zeszyt_03_katalogi_rur_i_armatury.md
│   └── zeszyt_04_hydraulika_odcinka.md
├── src/
│   └── coolnet/
│       ├── __init__.py
│       ├── core/
│       │   ├── __init__.py
│       │   └── units.py
│       ├── catalog/
│       │   └── __init__.py
│       └── cli/
│           └── __init__.py
└── tests/
    └── test_units.py
```

---

## 2. Zrealizowane moduły i kontrakty techniczne

### `src/coolnet/core/units.py`
Dwukierunkowy, bezstanowy przelicznik metrycznych jednostek inżynierskich na podstawowe jednostki SI (Zeszyt 01, Moduły 1.1–1.3).

* **Wyjątki:**
  * `class UnitConversionError(ValueError)`
* **Stałe:**
  * `STANDARD_ATMOSPHERE_PA: Final[float] = 101_325.0`
  * `KELVIN_OFFSET: Final[float] = 273.15`
  * `P_ATM_MIN_PA: Final[float] = 30_000.0`
  * `P_ATM_MAX_PA: Final[float] = 115_000.0`
* **Typy wyliczeniowe:**
  * `class QuantityCategory(StrEnum)`: `LENGTH`, `AREA`, `VOLUME`, `MASS_FLOW`, `VOLUME_FLOW`, `VELOCITY`, `DENSITY`, `DYNAMIC_VISCOSITY`, `SPECIFIC_ENTHALPY`, `POWER`
* **Funkcje publiczne:**
  * `to_si(value: float, unit: str, category: QuantityCategory) -> float`
  * `from_si(value_si: float, target_unit: str, category: QuantityCategory) -> float`
  * `convert_proportional(value: float, from_unit: str, to_unit: str, category: QuantityCategory) -> float`
  * `temp_to_si(value: float, unit: str) -> float` *(wejście w `K`, `C`, `°C` -> wyjście w `K`, wymaga `T > 0 K`)*
  * `temp_from_si(temp_k: float, target_unit: str) -> float`
  * `temp_delta_to_si(delta_value: float, unit: str) -> float` *(różnica $\Delta T$ bez przesunięcia o `273.15`)*
  * `temp_delta_from_si(delta_k: float, target_unit: str) -> float`
  * `pressure_state_to_si(value: float, unit: str, p_atm_pa: float = STANDARD_ATMOSPHERE_PA) -> float` *(wymaga jawnego `(a)` lub `(g)`, wyjście zawsze $p_{\text{abs}}$ w `Pa > 0`)*
  * `pressure_state_from_si(p_abs_pa: float, target_unit: str, p_atm_pa: float = STANDARD_ATMOSPHERE_PA) -> float`
  * `pressure_delta_to_si(delta_value: float, unit: str) -> float` *(spadek/różnica $\Delta p$ w `Pa`, odrzuca `(a)` i `(g)`)*
  * `pressure_delta_from_si(delta_pa: float, target_unit: str) -> float`