# MAPA ZREALIZOWANEGO KODU: COOLNET-PY

> **ZASADA UŻYTKOWANIA:** Ten dokument zawiera wyłącznie techniczny opis plików, klas, funkcji i struktur danych, które **zostały już fizycznie napisane, uruchomione u Użytkownika i przeszły testy automatyczne**. Nie wolno wpisywać tu planowanych modułów. Rola `boss` używa tego pliku jako jedynego źródła prawdy o istniejących importach i sygnaturach.

---

## 1. Struktura fizyczna repozytorium
```text
C:\Projekty\coolnet-py\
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
│       │   ├── units.py
│       │   ├── validation.py
│       │   └── thermo.py
│       ├── catalog/
│       │   └── __init__.py
│       └── cli/
│           └── __init__.py
└── tests/
    ├── test_units.py
    ├── test_validation.py
    └── test_thermo.py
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
  * `temp_to_si(value: float, unit: str) -> float`
  * `temp_from_si(temp_k: float, target_unit: str) -> float`
  * `temp_delta_to_si(delta_value: float, unit: str) -> float`
  * `temp_delta_from_si(delta_k: float, target_unit: str) -> float`
  * `pressure_state_to_si(value: float, unit: str, p_atm_pa: float = STANDARD_ATMOSPHERE_PA) -> float`
  * `pressure_state_from_si(p_abs_pa: float, target_unit: str, p_atm_pa: float = STANDARD_ATMOSPHERE_PA) -> float`
  * `pressure_delta_to_si(delta_value: float, unit: str) -> float`
  * `pressure_delta_from_si(delta_pa: float, target_unit: str) -> float`

---

### `src/coolnet/core/validation.py`
Bezstanowa bramka walidacji fizycznej i geometrycznej dla danych w jednostkach SI oraz stałe fizyczne/numeryczne (Zeszyt 01, Moduł 1.4).

* **Stałe:**
  * `STANDARD_GRAVITY_M_S2: Final[float] = 9.80665`
  * `REL_TOLERANCE: Final[float] = 1e-12`
  * `MASS_FLOW_ZERO_THRESHOLD_KG_S: Final[float] = 1e-9`
  * `LENGTH_TOLERANCE_M: Final[float] = 1e-6`
  * `P_ABS_MAX_PA: Final[float] = 50_000_000.0`
  * `TEMP_MIN_K: Final[float] = 50.0`
  * `TEMP_MAX_K: Final[float] = 600.0`
  * `INNER_DIAMETER_MIN_M: Final[float] = 0.0005`
  * `INNER_DIAMETER_MAX_M: Final[float] = 1.5`
  * `REL_ROUGHNESS_WARN_LIMIT: Final[float] = 0.05`
  * `PIPE_LENGTH_WARN_LIMIT_M: Final[float] = 500.0`
* **Typy diagnostyczne i wyjątek:**
  * `class ValidationSeverity(StrEnum)`: `ERROR = "error"`, `WARNING = "warning"`
  * `@dataclass(frozen=True, slots=True) class ValidationIssue(field: str, code: str, message: str, severity: ValidationSeverity)`
  * `class InputValidationError(ValueError)` z `self.issues: tuple[ValidationIssue, ...]`
* **Struktury danych SI:**
  * `@dataclass(frozen=True, slots=True) class PipeSegmentSIInput(p_abs_pa: float, inner_diameter_m: float, length_m: float, elevation_change_m: float = 0.0, roughness_m: float = 0.0, mass_flow_kg_s: float = 0.0, temp_k: float | None = None, heat_power_w: float | None = None, zeta_values: tuple[float, ...] = (), kv_values: tuple[float, ...] = ())`
  * `@dataclass(frozen=True, slots=True) class ValidatedPipeSegmentSI(data: PipeSegmentSIInput, warnings: tuple[ValidationIssue, ...])`
* **Funkcje publiczne:**
  * `normalize_mass_flow_si(mass_flow_kg_s: float) -> float`
  * `validate_thermo_bounds_si(p_abs_pa: float, temp_k: float | None = None) -> None`
  * `validate_pipe_segment_si(segment: PipeSegmentSIInput) -> ValidatedPipeSegmentSI`

---

### `src/coolnet/core/thermo.py`
Właściwości termodynamiczne i transportowe czynników chłodniczych w SI na bazie `CoolProp` wraz z buforowaniem zapytań (Zeszyt 02, Moduły 2.1–2.3 oraz bufor z Modułu 2.5).

* **Zależności wewnętrzne:** `P_ABS_MAX_PA`, `REL_TOLERANCE`, `TEMP_MAX_K`, `TEMP_MIN_K` z `coolnet.core.validation`.
* **Wyjątek i typy wyliczeniowe:**
  * `class ThermoError(ValueError)`
  * `class SaturationReference(StrEnum)`: `DEW = "dew"`, `BUBBLE = "bubble"`, `MIDPOINT = "midpoint"`
  * `class PhaseRegion(StrEnum)`: `SUBCOOLED_LIQUID`, `SATURATED_LIQUID`, `TWO_PHASE`, `SATURATED_VAPOR`, `SUPERHEATED_VAPOR`, `SUPERCRITICAL`
  * `class ExpectedPhase(StrEnum)`: `LIQUID = "liquid"`, `VAPOR = "vapor"`
* **Struktury danych SI (`@dataclass(frozen=True, slots=True)`):**
  * `FluidMetadata(input_name: str, canonical_name: str, molar_mass_kg_mol: float, t_crit_k: float, p_crit_pa: float, t_min_k: float, t_max_k: float, p_max_pa: float, is_zeotropic: bool, glide_test_k: float, has_viscosity: bool)`
  * `SaturationStateSI(fluid: str, p_sat_pa: float, t_bubble_k: float, t_dew_k: float, glide_k: float, rho_liq_kg_m3: float, rho_vap_kg_m3: float, mu_liq_pa_s: float | None, mu_vap_pa_s: float | None, h_liq_j_kg: float, h_vap_j_kg: float, h_vap_latent_j_kg: float, surface_tension_n_m: float | None, is_supercritical: bool = False)`
  * `FluidStateSI(fluid: str, p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float | None, h_j_kg: float, s_j_kg_k: float, quality: float | None, phase: PhaseRegion, warnings: tuple[str, ...] = ())`
* **Funkcje publiczne:**
  * `clear_thermo_cache() -> None`
  * `resolve_fluid(fluid_name: str) -> FluidMetadata`
  * `saturation_from_pressure_si(fluid_name: str, p_abs_pa: float) -> SaturationStateSI`
  * `saturation_from_temperature_si(fluid_name: str, t_sat_k: float, reference: SaturationReference = SaturationReference.DEW) -> SaturationStateSI`
  * `state_from_pt_si(fluid_name: str, p_abs_pa: float, t_k: float, expected_phase: ExpectedPhase | None = None) -> FluidStateSI`
  * `state_from_p_superheat_si(fluid_name: str, p_abs_pa: float, superheat_k: float) -> FluidStateSI`
  * `state_from_p_subcooling_si(fluid_name: str, p_abs_pa: float, subcooling_k: float) -> FluidStateSI`
  * `state_from_ph_si(fluid_name: str, p_abs_pa: float, enthalpy_j_kg: float) -> FluidStateSI`