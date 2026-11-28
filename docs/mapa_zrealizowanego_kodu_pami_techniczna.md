# MAPA ZREALIZOWANEGO KODU (PAMIĘĆ TECHNICZNA): COOLNET-PY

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
│   ├── zeszyt_04_hydraulika_odcinka.md
│   └── zeszyt_05_kryteria_chlodnicze_i_dwufaza.md
├── src/
│   └── coolnet/
│       ├── __init__.py
│       ├── core/
│       │   ├── __init__.py
│       │   ├── units.py
│       │   ├── validation.py
│       │   ├── thermo.py
│       │   ├── secondary_fluids.py
│       │   ├── offline_tables.py
│       │   ├── hydraulics.py
│       │   └── pipe_solver.py
│       ├── catalog/
│       │   ├── __init__.py
│       │   ├── models.py
│       │   ├── losses.py
│       │   ├── factory_data.py
│       │   └── repository.py
│       └── cli/
│           ├── __init__.py
│           └── main.py
└── tests/
    ├── test_units.py
    ├── test_validation.py
    ├── test_thermo.py
    ├── test_secondary_fluids.py
    ├── test_offline_tables.py
    ├── test_catalog_models.py
    ├── test_catalog_losses.py
    ├── test_catalog_factory_data.py
    ├── test_catalog_repository.py
    ├── test_hydraulics.py
    ├── test_pipe_solver.py
    ├── test_cli.py
    └── test_m1_acceptance.py
```

---

## 2. Zrealizowane moduły i kontrakty techniczne

### `src/coolnet/core/units.py`
Dwukierunkowy, bezstanowy przelicznik metrycznych jednostek inżynierskich na podstawowe jednostki SI (Zeszyt 01, Moduły 1.1–1.3).

* **Wyjątki:** `class UnitConversionError(ValueError)`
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
Właściwości termodynamiczne i transportowe czynników chłodniczych w SI na bazie CoolProp wraz z buforowaniem zapytań oraz automatycznym fallbackiem `<nazwa>.mix` w `resolve_fluid` dla predefiniowanych mieszanin zeotropowych nowej generacji (`R448A`, `R449A`, `R452A`) w CoolProp 8.1.0 (Zeszyt 02, Moduły 2.1–2.3 oraz bufor z Modułu 2.5).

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

---

### `src/coolnet/core/secondary_fluids.py`
Bezstanowy moduł właściwości termodynamicznych i transportowych jednofazowych nośników ciepła w jednostkach SI (woda czysta, `MEG`, `MPG`) z kontrolą zamarzania i wrzenia (prawo Raoulta), konwersją stężenia objętościowego na masowe, bilansem mocy cieplnej na strumień masy oraz buforem sesji `@lru_cache(maxsize=4096)` (Zeszyt 02, Moduł 2.4).

* **Zależności wewnętrzne:** `P_ABS_MAX_PA`, `REL_TOLERANCE`, `TEMP_MAX_K`, `TEMP_MIN_K` z `coolnet.core.validation`.
* **Zależności zewnętrzne:** `PropsSI` z `CoolProp.CoolProp`.
* **Wyjątek i typ wyliczeniowy:**
  * `class SecondaryFluidError(ValueError)`
  * `class SecondaryFluidType(StrEnum)`: `WATER = "water"`, `ETHYLENE_GLYCOL = "MEG"`, `PROPYLENE_GLYCOL = "MPG"`
* **Stałe publiczne (`Final[float]`):**
  * `GLYCOL_MASS_FRACTION_MAX = 0.60`, `FREEZE_MARGIN_WARN_K = 5.0`, `WATER_FREEZE_TEMP_K = 273.15`, `WATER_CRIT_PRESSURE_PA = 22_064_000.0`, `MOLAR_MASS_WATER_KG_MOL = 0.01801528`, `MOLAR_MASS_MEG_KG_MOL = 0.062068`, `MOLAR_MASS_MPG_KG_MOL = 0.076095`, `RHO_WATER_20C_KG_M3 = 998.21`, `RHO_MEG_20C_KG_M3 = 1113.2`, `RHO_MPG_20C_KG_M3 = 1036.2`
* **Struktura wyjściowa SI (`@dataclass(frozen=True, slots=True)`):**
  * `SecondaryFluidStateSI(carrier: SecondaryFluidType, mass_fraction: float, p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float, cp_j_kg_k: float, h_j_kg: float, t_freeze_k: float, freeze_margin_k: float, t_boil_k: float | None, warnings: tuple[str, ...] = ())`
* **Funkcje publiczne:**
  * `clear_secondary_fluid_cache() -> None`
  * `resolve_secondary_fluid_type(carrier: SecondaryFluidType | str) -> SecondaryFluidType`
  * `glycol_volume_to_mass_fraction(carrier: SecondaryFluidType | str, volume_fraction: float) -> float`
  * `secondary_fluid_state_si(carrier: SecondaryFluidType | str, p_abs_pa: float, t_k: float, mass_fraction: float = 0.0) -> SecondaryFluidStateSI`
  * `mass_flow_from_heat_power_si(heat_power_w: float, cp_j_kg_k: float, temp_delta_k: float) -> float`

---

### `src/coolnet/core/offline_tables.py`
Bezstanowy moduł stabelaryzowanych kart właściwości czynników w jednostkach SI (tryb offline, Zeszyt 02, Moduł 2.5): interpolacja odcinkami monotoniczna 1D (Fritsch-Carlson PCHIP) na krzywej nasycenia, interpolacja dwuliniowa 2D na siatce `(p, delta_T_wzgledem_nasycenia)`, twardy zakaz ekstrapolacji oraz serializacja pod snapshot projektu.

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

---

### `src/coolnet/catalog/models.py`
Niemutowalne struktury danych katalogowych SI (materiały, rury, armatura), geometria przekroju kołowego, kontrola kompatybilności chemicznej i ciśnienia maksymalnego oraz samowystarczalne migawki projektowe (*snapshot*) z serializacją (Zeszyt 03, Moduły 3.1–3.2).

* **Zależności wewnętrzne:** `REL_TOLERANCE`, `ValidationIssue`, `ValidationSeverity` z `coolnet.core.validation`.
* **Wyjątki i typy wyliczeniowe:**
  * `class CatalogError(ValueError)`
  * `class ChemicalIncompatibilityError(CatalogError)`
  * `class CatalogSource(StrEnum)`: `FACTORY = "factory"`, `USER = "user"`
  * `class LossModelType(StrEnum)`: `ZETA = "zeta"`, `LEQ_OVER_D = "leq_over_d"`, `LEQ_M = "leq_m"`, `K_FT = "k_ft"`, `KV = "kv"`
* **Struktury danych SI (`@dataclass(frozen=True, slots=True)`):**
  * `MaterialSpecSI(material_id: str, name: str, standard: str, roughness_m: float, density_kg_m3: float, incompatible_fluids: tuple[str, ...] = (), source: CatalogSource = CatalogSource.FACTORY)`
  * `PipeSpecSI(pipe_id: str, material_id: str, label: str, outer_diameter_m: float, wall_thickness_m: float, max_pressure_pa: float, source: CatalogSource = CatalogSource.FACTORY)` + `@property`: `inner_diameter_m`, `cross_section_area_m2`, `unit_volume_m3_per_m`
  * `FittingSpecSI(fitting_id: str, name: str, category: str, model_type: LossModelType, parameter_value: float, source: CatalogSource = CatalogSource.FACTORY)`
  * `PipeSnapshotSI(pipe_id: str, material_id: str, material_name: str, label: str, outer_diameter_m: float, wall_thickness_m: float, inner_diameter_m: float, roughness_m: float, material_density_kg_m3: float, max_pressure_pa: float, incompatible_fluids: tuple[str, ...] = ())` + `@property`: `cross_section_area_m2`, `unit_volume_m3_per_m`, `relative_roughness`
  * `FittingSnapshotSI(fitting_id: str, name: str, category: str, model_type: LossModelType, parameter_value: float)`
* **Funkcje publiczne:**
  * `relative_roughness_si(pipe: PipeSpecSI, material: MaterialSpecSI) -> float`
  * `normalize_fluid_token(fluid_name: str) -> str`
  * `check_material_compatibility(incompatible_fluids: tuple[str, ...], fluid_name: str, material_name: str = "") -> None`
  * `check_pipe_pressure_limit(max_pressure_pa: float, operating_pressure_pa: float, pipe_label: str = "") -> ValidationIssue | None`
  * `create_pipe_snapshot(pipe: PipeSpecSI, material: MaterialSpecSI) -> PipeSnapshotSI`
  * `create_fitting_snapshot(fitting: FittingSpecSI) -> FittingSnapshotSI`
  * `pipe_snapshot_to_dict(snapshot: PipeSnapshotSI) -> dict[str, Any]`
  * `pipe_snapshot_from_dict(payload: Mapping[str, Any]) -> PipeSnapshotSI`
  * `fitting_snapshot_to_dict(snapshot: FittingSnapshotSI) -> dict[str, Any]`
  * `fitting_snapshot_from_dict(payload: Mapping[str, Any]) -> FittingSnapshotSI`

---

### `src/coolnet/catalog/losses.py`
Bezstanowy moduł obliczeń oporów miejscowych kształtek i armatury w jednostkach SI (`ZETA`, `LEQ_OVER_D`, `LEQ_M`, `K_FT` wg Crane TP-410, `KV` wg PN-EN 60534-2-1) z ochroną rury idealnie gładkiej, obsługą spoczynku, ostrzeżeniem o ściśliwości gazu w zaworze $K_v$ oraz serializacją pozycji armatury (Zeszyt 03, Moduł 3.3).

* **Zależności wewnętrzne:** `CatalogError`, `FittingSnapshotSI`, `FittingSpecSI`, `LossModelType`, `fitting_snapshot_from_dict`, `fitting_snapshot_to_dict` z `coolnet.catalog.models`; `MASS_FLOW_ZERO_THRESHOLD_KG_S`, `ValidationIssue`, `ValidationSeverity` z `coolnet.core.validation`.
* **Stałe publiczne (`Final[float]`):** `CRANE_MIN_ROUGHNESS_M = 1e-7`, `KV_DELTA_P_FACTOR_SI = 1.296e9`, `KV_ZETA_FACTOR_SI = 2.592e9`, `KV_COMPRESSIBILITY_WARN_RATIO = 0.10`
* **Struktury danych SI (`@dataclass(frozen=True, slots=True)`):**
  * `InstalledFittingSI(fitting: FittingSnapshotSI, count: int = 1)`
  * `FittingLossItemResultSI(fitting_id: str, name: str, model_type: LossModelType, count: int, zeta_unit: float, zeta_total: float, delta_p_unit_pa: float, delta_p_total_pa: float)`
  * `LocalLossesResultSI(items: tuple[FittingLossItemResultSI, ...], zeta_sum: float, delta_p_miejsc_pa: float, warnings: tuple[ValidationIssue, ...] = ())`
* **Funkcje publiczne:**
  * `crane_turbulent_friction_factor(inner_diameter_m: float, roughness_m: float) -> float`
  * `effective_zeta_si(fitting: FittingSnapshotSI | FittingSpecSI, inner_diameter_m: float, roughness_m: float = 0.0, friction_factor: float | None = None) -> float`
  * `evaluate_local_losses_si(fittings: Sequence[InstalledFittingSI], inner_diameter_m: float, rho_kg_m3: float, mass_flow_kg_s: float, roughness_m: float = 0.0, friction_factor: float | None = None, inlet_pressure_pa: float | None = None, is_compressible: bool = False) -> LocalLossesResultSI`
  * `installed_fitting_to_dict(item: InstalledFittingSI) -> dict[str, Any]`
  * `installed_fitting_from_dict(payload: Mapping[str, Any]) -> InstalledFittingSI`

---

### `src/coolnet/catalog/factory_data.py`
Niemodyfikowalna baza fabryczna (Warstwa 1 katalogu) dostarczająca w jednostkach SI normowe materiały rurociągowe (6 materiałów), typoszeregi rur metrycznych, calowych chłodniczych i wysokociśnieniowych K65 (66 rur) oraz armaturę miejscową (17 elementów) z indeksowaniem $O(1)$ (Zeszyt 03, Moduły 3.1–3.3).

* **Zależności wewnętrzne:** `CatalogError`, `CatalogSource`, `FittingSpecSI`, `LossModelType`, `MaterialSpecSI`, `PipeSpecSI` z `coolnet.catalog.models`.
* **Stałe publiczne (`Final[str]`):** `MAT_CU_DHP = "cu_dhp"`, `MAT_CUFE2P_K65 = "cufe2p_k65"`, `MAT_STEEL_CARBON = "steel_carbon"`, `MAT_STEEL_STAINLESS = "steel_stainless"`, `MAT_PPR = "ppr"`, `MAT_PE100 = "pe100"`
* **Funkcje publiczne:**
  * `get_factory_materials() -> tuple[MaterialSpecSI, ...]`
  * `get_factory_pipes() -> tuple[PipeSpecSI, ...]`
  * `get_factory_fittings() -> tuple[FittingSpecSI, ...]`
  * `get_factory_material(material_id: str) -> MaterialSpecSI`
  * `get_factory_pipe(pipe_id: str) -> PipeSpecSI`
  * `get_factory_fitting(fitting_id: str) -> FittingSpecSI`
  * `get_factory_pipes_by_material(material_id: str) -> tuple[PipeSpecSI, ...]`

---

### `src/coolnet/catalog/repository.py`
Dwuwarstwowe repozytorium katalogowe łączące niemodyfikowalną bazę fabryczną (Warstwa 1) z edytowalną bazą użytkownika zapisywaną osobno w JSON (Warstwa 2), wraz z ochroną rekordów fabrycznych, klonowaniem i generowaniem migawek projektowych (Zeszyt 03, Moduł 3.1).

* **Zależności wewnętrzne:** `get_factory_fittings`, `get_factory_materials`, `get_factory_pipes` z `coolnet.catalog.factory_data`; `CatalogError`, `CatalogSource`, `FittingSnapshotSI`, `FittingSpecSI`, `LossModelType`, `MaterialSpecSI`, `PipeSnapshotSI`, `PipeSpecSI`, `create_fitting_snapshot`, `create_pipe_snapshot` z `coolnet.catalog.models`.
* **Stała i wyjątek:** `USER_CATALOG_SCHEMA_VERSION: Final[int] = 1`, `class FactoryRecordProtectedError(CatalogError)`
* **Klasa publiczna `CatalogRepository`:**
  * `__init__(self, *, user_materials: Sequence[MaterialSpecSI] = (), user_pipes: Sequence[PipeSpecSI] = (), user_fittings: Sequence[FittingSpecSI] = ()) -> None`
  * `list_materials(self, source: CatalogSource | None = None) -> tuple[MaterialSpecSI, ...]`
  * `list_pipes(self, *, material_id: str | None = None, source: CatalogSource | None = None) -> tuple[PipeSpecSI, ...]`
  * `list_fittings(self, *, category: str | None = None, source: CatalogSource | None = None) -> tuple[FittingSpecSI, ...]`
  * `get_material(self, material_id: str) -> MaterialSpecSI`
  * `get_pipe(self, pipe_id: str) -> PipeSpecSI`
  * `get_fitting(self, fitting_id: str) -> FittingSpecSI`
  * `upsert_user_material(self, material: MaterialSpecSI) -> None`
  * `delete_material(self, material_id: str) -> None`
  * `upsert_user_pipe(self, pipe: PipeSpecSI) -> None`
  * `delete_pipe(self, pipe_id: str) -> None`
  * `upsert_user_fitting(self, fitting: FittingSpecSI) -> None`
  * `delete_fitting(self, fitting_id: str) -> None`
  * `clone_pipe_to_user(self, source_pipe_id: str, new_pipe_id: str, *, label: str | None = None, outer_diameter_m: float | None = None, wall_thickness_m: float | None = None, max_pressure_pa: float | None = None) -> PipeSpecSI`
  * `clone_fitting_to_user(self, source_fitting_id: str, new_fitting_id: str, *, name: str | None = None, category: str | None = None, model_type: LossModelType | None = None, parameter_value: float | None = None) -> FittingSpecSI`
  * `snapshot_pipe(self, pipe_id: str) -> PipeSnapshotSI`
  * `snapshot_fitting(self, fitting_id: str) -> FittingSnapshotSI`
  * `user_layer_to_dict(self) -> dict[str, Any]`
  * `@classmethod from_user_layer_dict(cls, payload: Mapping[str, Any]) -> CatalogRepository`
  * `save_user_layer_json(self, path: Path | str) -> None`
  * `@classmethod load_user_layer_json(cls, path: Path | str, *, missing_ok: bool = True) -> CatalogRepository`

---

### `src/coolnet/core/hydraulics.py`
Bezstanowy moduł hydrauliki jednofazowej odcinka elementarnego w jednostkach SI: kinematyka przepływu i liczba Reynoldsa ($\text{Re}$), ciągły wraz z pierwszą pochodną ($C^1$) współczynnik tarcia liniowego Darcy'ego-Weisbacha ($\lambda$), opory miejscowe zwężek i rozszerzeń wg Crane TP-410 oraz pełny bilans strat i hydrostatyki na odcinku elementarnym (Zeszyt 04, Moduły 4.1–4.4).

* **Zależności wewnętrzne:** `LENGTH_TOLERANCE_M`, `MASS_FLOW_ZERO_THRESHOLD_KG_S`, `STANDARD_GRAVITY_M_S2`, `ValidationIssue` z `coolnet.core.validation`; `InstalledFittingSI`, `LocalLossesResultSI`, `evaluate_local_losses_si` z `coolnet.catalog.losses`.
* **Wyjątki i typ wyliczeniowy:**
  * `class HydraulicsError(ValueError)`
  * `class PressureChokingError(HydraulicsError)`
  * `class FlowRegime(StrEnum)`: `REST = "rest"`, `LAMINAR = "laminar"`, `TRANSITIONAL = "transitional"`, `TURBULENT = "turbulent"`
* **Stałe publiczne:** `RE_LAMINAR_MAX: Final[float] = 2300.0`, `RE_TURBULENT_MIN: Final[float] = 4000.0`, `COLEBROOK_TOLERANCE: Final[float] = 1e-12`, `COLEBROOK_MAX_ITER: Final[int] = 50`, `CONE_ANGLE_TRANSITION_DEG: Final[float] = 45.0`
* **Struktury danych SI (`@dataclass(frozen=True, slots=True)`):**
  * `KinematicsResultSI(mass_flow_kg_s: float, area_m2: float, mass_flux_kg_m2_s: float, volume_flow_m3_s: float, velocity_m_s: float, dynamic_pressure_pa: float, reynolds: float, regime: FlowRegime)`
  * `AreaChangeSpecSI(inlet_diameter_m: float, outlet_diameter_m: float, cone_angle_deg: float = 180.0)`
  * `ElementarySegmentResultSI(kinematics: KinematicsResultSI, friction_factor: float, zeta_fittings: float, zeta_area_changes: float, zeta_extra: float, zeta_total: float, delta_p_lin_pa: float, delta_p_loc_pa: float, delta_p_friction_pa: float, delta_p_stat_pa: float, delta_p_tot_pa: float, unit_friction_drop_pa_m: float, outlet_pressure_pa: float | None, local_losses_detail: LocalLossesResultSI, warnings: tuple[ValidationIssue, ...] = ())`
* **Funkcje publiczne:**
  * `compute_kinematics_si(mass_flow_kg_s: float, inner_diameter_m: float, rho_kg_m3: float, mu_pa_s: float, area_m2: float | None = None) -> KinematicsResultSI`
  * `friction_factor_si(reynolds: float, relative_roughness: float = 0.0) -> float`
  * `area_change_zeta_si(inlet_diameter_m: float, outlet_diameter_m: float, reference_diameter_m: float, cone_angle_deg: float = 180.0) -> float`
  * `evaluate_elementary_segment_si(*, length_m: float, inner_diameter_m: float, mass_flow_kg_s: float, rho_kg_m3: float, mu_pa_s: float, roughness_m: float = 0.0, elevation_change_m: float = 0.0, fittings: Sequence[InstalledFittingSI] = (), area_changes: Sequence[AreaChangeSpecSI] = (), zeta_extra: float = 0.0, inlet_pressure_pa: float | None = None, min_valid_pressure_pa: float = 0.0, is_compressible: bool = False) -> ElementarySegmentResultSI`

---

### `src/coolnet/core/pipe_solver.py`
Bezstanowy solver pojedynczego odcinka rurociągu jednofazowego w jednostkach SI (Zeszyt 04, Moduł 4.5): przemiana izentalpowa ($h = \text{const}$), automatyczna dyskretyzacja długich rurociągów gazowych ($N \in [5, 100]$) ze składową przyspieszenia strugi ($\Delta p_{\text{acc}}$), kierunek współbieżny i przeciwbieżny (metoda siecznych do $0.1\text{ Pa}$), detekcja wtórnego odparowania cieczy (*flash gas*) oraz zdławienia akustycznego ($\text{Ma} > 0.8$).

* **Zależności wewnętrzne:** `PIPE_LENGTH_WARN_LIMIT_M`, `REL_ROUGHNESS_WARN_LIMIT`, `ValidationIssue`, `ValidationSeverity`, `normalize_mass_flow_si`, `validate_thermo_bounds_si` z `coolnet.core.validation`; `FluidMetadata`, `FluidStateSI`, `PhaseRegion`, `ThermoError`, `resolve_fluid`, `saturation_from_pressure_si`, `state_from_p_subcooling_si`, `state_from_p_superheat_si`, `state_from_ph_si`, `state_from_pt_si` z `coolnet.core.thermo`; `SecondaryFluidError`, `SecondaryFluidType`, `resolve_secondary_fluid_type`, `secondary_fluid_state_si` z `coolnet.core.secondary_fluids`; `PipeSnapshotSI`, `check_material_compatibility`, `check_pipe_pressure_limit` z `coolnet.catalog.models`; `InstalledFittingSI`, `evaluate_local_losses_si` z `coolnet.catalog.losses`; `AreaChangeSpecSI`, `FlowRegime`, `HydraulicsError`, `PressureChokingError`, `compute_kinematics_si`, `evaluate_elementary_segment_si` z `coolnet.core.hydraulics`.
* **Zależności zewnętrzne:** `PropsSI` z `CoolProp.CoolProp` (prędkość dźwięku `"A"` z fallbackiem izentropowym `"D"(P, S)`).
* **Wyjątki i typ wyliczeniowy:**
  * `class PipeSolverError(HydraulicsError)`
  * `class FlashGasError(PipeSolverError)`
  * `class AcousticChokingError(PipeSolverError)`
  * `class CalculationDirection(StrEnum)`: `FORWARD = "forward"`, `BACKWARD = "backward"`
* **Stałe publiczne:** `DISCRETIZATION_REL_DP_THRESHOLD: Final[float] = 0.02`, `DISCRETIZATION_STEP_REL_DP: Final[float] = 0.01`, `MIN_GAS_SEGMENTS: Final[int] = 5`, `MAX_GAS_SEGMENTS: Final[int] = 100`, `MACH_CHOKING_LIMIT: Final[float] = 0.8`, `SECANT_PRESSURE_TOL_PA: Final[float] = 0.1`, `SECANT_MAX_ITER: Final[int] = 40`, `FLASH_GAS_ENTHALPY_TOL_J_KG: Final[float] = 1e-2`
* **Struktury danych SI (`@dataclass(frozen=True, slots=True)`):**
  * `SecondaryFluidSpecSI(carrier: SecondaryFluidType | str, mass_fraction: float = 0.0)`
  * `BoundaryStateInputSI(p_abs_pa: float, t_k: float | None = None, enthalpy_j_kg: float | None = None, superheat_k: float | None = None, subcooling_k: float | None = None)`
  * `EndpointStateSI(p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float, h_j_kg: float, phase: PhaseRegion | None, velocity_m_s: float, reynolds: float, regime: FlowRegime, mach_number: float | None)`
  * `PipeSegmentRunInputSI(pipe: PipeSnapshotSI, length_m: float, mass_flow_kg_s: float, boundary: BoundaryStateInputSI, direction: CalculationDirection = CalculationDirection.FORWARD, fluid_name: str | None = None, secondary_fluid: SecondaryFluidSpecSI | None = None, elevation_change_m: float = 0.0, fittings: tuple[InstalledFittingSI, ...] = (), area_changes: tuple[AreaChangeSpecSI, ...] = (), zeta_extra: float = 0.0)`
  * `PipeSegmentRunResultSI(fluid_label: str, is_compressible: bool, direction: CalculationDirection, num_segments: int, mass_flow_kg_s: float, inlet: EndpointStateSI, outlet: EndpointStateSI, v_max_m_s: float, mach_max: float | None, friction_factor_mean: float, zeta_total: float, delta_p_lin_pa: float, delta_p_loc_pa: float, delta_p_friction_pa: float, delta_p_stat_pa: float, delta_p_acc_pa: float, delta_p_tot_pa: float, unit_friction_drop_pa_m: float, warnings: tuple[ValidationIssue, ...] = ())`
* **Funkcje publiczne:**
  * `compute_speed_of_sound_si(canonical_fluid: str, p_abs_pa: float, t_k: float, s_j_kg_k: float, rho_kg_m3: float, phase: PhaseRegion) -> float`
  * `solve_pipe_segment_si(run: PipeSegmentRunInputSI) -> PipeSegmentRunResultSI`

---

### `src/coolnet/cli/__init__.py` oraz `src/coolnet/cli/main.py`
Zweryfikowany interfejs wiersza poleceń dla pojedynczego odcinka rurociągu jednofazowego (podkomendy `pipes`, `fittings`, `calc`), przeliczający jednostki warsztatowe przez `coolnet.core.units`, wywołujący `solve_pipe_segment_si` i przechwytujący błędy domenowe do czytelnego komunikatu na `stderr` bez surowego `Traceback` (Zadanie M1.12 — odebrane w QA).

* **Stałe publiczne (eksportowane w `coolnet.cli` i `coolnet.cli.main`):**
  * `EXIT_OK: Final[int] = 0`
  * `EXIT_DOMAIN_ERROR: Final[int] = 2`
* **Funkcje publiczne (eksportowane w `coolnet.cli` i `coolnet.cli.main`):**
  * `parse_fitting_token(token: str) -> tuple[str, int]`
  * `build_cli_parser() -> argparse.ArgumentParser`
  * `run_result_to_display_dict(result: PipeSegmentRunResultSI, *, pipe_id: str, pipe_label: str, inner_diameter_m: float, length_m: float, elevation_change_m: float, p_unit: str = "bar(a)", dp_unit: str = "kPa", t_unit: str = "°C", flow_unit: str = "kg/h", p_atm_pa: float = STANDARD_ATMOSPHERE_PA) -> dict[str, Any]`
  * `format_run_report(payload: Mapping[str, Any]) -> str`
  * `run_cli(argv: Sequence[str] | None = None, *, stdout: TextIO | None = None, stderr: TextIO | None = None) -> int`