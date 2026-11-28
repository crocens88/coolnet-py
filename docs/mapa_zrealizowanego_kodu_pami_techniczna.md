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
│       │   ├── thermo.py
│       │   ├── secondary_fluids.py
│       │   └── offline_tables.py
│       ├── catalog/
│       │   └── __init__.py
│       └── cli/
│           └── __init__.py
└── tests/
    ├── test_units.py
    ├── test_validation.py
    ├── test_thermo.py
    ├── test_secondary_fluids.py
    └── test_offline_tables.py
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

### `src/coolnet/core/thermo.py`
Właściwości termodynamiczne i transportowe czynników chłodniczych w SI na bazie CoolProp wraz z buforowaniem zapytań (Zeszyt 02, Moduły 2.1–2.3 oraz bufor z Modułu 2.5).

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

### `src/coolnet/core/secondary_fluids.py`
Bezstanowy moduł właściwości termodynamicznych i transportowych jednofazowych nośników ciepła w jednostkach SI (woda czysta, MEG, MPG) z kontrolą zamarzania i wrzenia (prawo Raoulta), konwersją stężenia objętościowego na masowe, bilansem mocy cieplnej na strumień masy oraz buforem sesji `@lru_cache(maxsize=4096)` (Zeszyt 02, Moduł 2.4).

* **Zależności wewnętrzne:** `P_ABS_MAX_PA`, `REL_TOLERANCE`, `TEMP_MAX_K`, `TEMP_MIN_K` z `coolnet.core.validation`.
* **Zależności zewnętrzne:** `PropsSI` z `CoolProp.CoolProp`.
* **Wyjątek i typ wyliczeniowy:**
  * `class SecondaryFluidError(ValueError)`
  * `class SecondaryFluidType(StrEnum)`: `WATER = "water"`, `ETHYLENE_GLYCOL = "MEG"`, `PROPYLENE_GLYCOL = "MPG"`
* **Stałe publiczne (`Final[float]`):**
  * `GLYCOL_MASS_FRACTION_MAX = 0.60`
  * `FREEZE_MARGIN_WARN_K = 5.0`
  * `WATER_FREEZE_TEMP_K = 273.15`
  * `WATER_CRIT_PRESSURE_PA = 22_064_000.0`
  * `MOLAR_MASS_WATER_KG_MOL = 0.01801528`
  * `MOLAR_MASS_MEG_KG_MOL = 0.062068`
  * `MOLAR_MASS_MPG_KG_MOL = 0.076095`
  * `RHO_WATER_20C_KG_M3 = 998.21`
  * `RHO_MEG_20C_KG_M3 = 1113.2`
  * `RHO_MPG_20C_KG_M3 = 1036.2`
* **Struktura wyjściowa SI (`@dataclass(frozen=True, slots=True)`):**
  * `SecondaryFluidStateSI(carrier: SecondaryFluidType, mass_fraction: float, p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float, cp_j_kg_k: float, h_j_kg: float, t_freeze_k: float, freeze_margin_k: float, t_boil_k: float | None, warnings: tuple[str, ...] = ())`
* **Funkcje publiczne:**
  * `clear_secondary_fluid_cache() -> None`
  * `resolve_secondary_fluid_type(carrier: SecondaryFluidType | str) -> SecondaryFluidType`
  * `glycol_volume_to_mass_fraction(carrier: SecondaryFluidType | str, volume_fraction: float) -> float`
  * `secondary_fluid_state_si(carrier: SecondaryFluidType | str, p_abs_pa: float, t_k: float, mass_fraction: float = 0.0) -> SecondaryFluidStateSI`
  * `mass_flow_from_heat_power_si(heat_power_w: float, cp_j_kg_k: float, temp_delta_k: float) -> float`

### `src/coolnet/core/offline_tables.py`
Bezstanowy moduł stabelaryzowanych kart właściwości czynników w jednostkach SI (tryb offline, Zeszyt 02, Moduł 2.5): interpolacja odcinkami monotoniczna 1D (Fritsch-Carlson PCHIP) na krzywej nasycenia, interpolacja dwuliniowa 2D na siatce `(p, delta_T_wzgledem_nasycenia)`, twardy zakaz ekstrapolacji oraz serializacja pod *snapshot* projektu.

* **Zależności wewnętrzne:** `REL_TOLERANCE` z `coolnet.core.validation`; `ExpectedPhase`, `FluidStateSI`, `PhaseRegion`, `SaturationReference`, `SaturationStateSI` z `coolnet.core.thermo`.
* **Wyjątek i stałe publiczne:**
  * `class OfflineTableError(ValueError)`
  * `SATURATION_GUARD_K: Final[float] = 0.02`
  * `ZEOTROPIC_GLIDE_THRESHOLD_K: Final[float] = 0.05`
* **Struktury danych SI (`@dataclass(frozen=True, slots=True)`):**
  * `SaturationTable1DSI(p_pa: tuple[float, ...], t_bubble_k: tuple[float, ...], t_dew_k: tuple[float, ...], rho_liq_kg_m3: tuple[float, ...], rho_vap_kg_m3: tuple[float, ...], mu_liq_pa_s: tuple[float, ...], mu_vap_pa_s: tuple[float, ...], h_liq_j_kg: tuple[float, ...], h_vap_j_kg: tuple[float, ...], surface_tension_n_m: tuple[float, ...] | None = None)`
  * `SinglePhaseGrid2DSI(p_pa: tuple[float, ...], delta_t_k: tuple[float, ...], rho_kg_m3: tuple[tuple[float, ...], ...], mu_pa_s: tuple[tuple[float, ...], ...], h_j_kg: tuple[tuple[float, ...], ...], s_j_kg_k: tuple[tuple[float, ...], ...])`
  * `OfflineFluidTableSI(fluid: str, saturation: SaturationTable1DSI, subcooled_liquid: SinglePhaseGrid2DSI, superheated_vapor: SinglePhaseGrid2DSI)`
* **Funkcje publiczne:**
  * `validate_offline_table_si(table: OfflineFluidTableSI) -> None`
  * `offline_saturation_from_pressure_si(table: OfflineFluidTableSI, p_abs_pa: float) -> SaturationStateSI`
  * `offline_saturation_from_temperature_si(table: OfflineFluidTableSI, t_sat_k: float, reference: SaturationReference = SaturationReference.DEW) -> SaturationStateSI`
  * `offline_state_from_p_subcooling_si(table: OfflineFluidTableSI, p_abs_pa: float, subcooling_k: float) -> FluidStateSI`
  * `offline_state_from_p_superheat_si(table: OfflineFluidTableSI, p_abs_pa: float, superheat_k: float) -> FluidStateSI`
  * `offline_state_from_pt_si(table: OfflineFluidTableSI, p_abs_pa: float, t_k: float, expected_phase: ExpectedPhase | None = None) -> FluidStateSI`
  * `offline_table_to_dict(table: OfflineFluidTableSI) -> dict[str, Any]`
  * `offline_table_from_dict(payload: Mapping[str, Any]) -> OfflineFluidTableSI`