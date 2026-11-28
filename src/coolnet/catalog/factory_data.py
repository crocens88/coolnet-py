"""Niemodyfikowalna baza fabryczna (Warstwa 1 katalogu) w jednostkach SI."""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from coolnet.catalog.models import (
    CatalogError,
    CatalogSource,
    FittingSpecSI,
    LossModelType,
    MaterialSpecSI,
    PipeSpecSI,
)

MAT_CU_DHP: Final[str] = "cu_dhp"
MAT_CUFE2P_K65: Final[str] = "cufe2p_k65"
MAT_STEEL_CARBON: Final[str] = "steel_carbon"
MAT_STEEL_STAINLESS: Final[str] = "steel_stainless"
MAT_PPR: Final[str] = "ppr"
MAT_PE100: Final[str] = "pe100"

type _RawPipeRow = tuple[str, str, str, float, float, float]
type _RawFittingRow = tuple[str, str, str, LossModelType, float]

_FACTORY_MATERIALS: Final[tuple[MaterialSpecSI, ...]] = (
    MaterialSpecSI(
        material_id=MAT_CU_DHP,
        name="Miedź chłodnicza Cu-DHP",
        standard="PN-EN 12735-1",
        roughness_m=1.5e-6,
        density_kg_m3=8940.0,
        incompatible_fluids=("R717",),
        source=CatalogSource.FACTORY,
    ),
    MaterialSpecSI(
        material_id=MAT_CUFE2P_K65,
        name="Stop miedziowo-żelazny CuFe2P (K65)",
        standard="EN 12449",
        roughness_m=1.5e-6,
        density_kg_m3=8800.0,
        incompatible_fluids=("R717",),
        source=CatalogSource.FACTORY,
    ),
    MaterialSpecSI(
        material_id=MAT_STEEL_CARBON,
        name="Stal węglowa bez szwu",
        standard="PN-EN 10216-2",
        roughness_m=4.5e-5,
        density_kg_m3=7850.0,
        incompatible_fluids=(),
        source=CatalogSource.FACTORY,
    ),
    MaterialSpecSI(
        material_id=MAT_STEEL_STAINLESS,
        name="Stal kwasoodporna / nierdzewna",
        standard="PN-EN 10216-5 / PN-EN 10217-7",
        roughness_m=1.5e-5,
        density_kg_m3=7900.0,
        incompatible_fluids=(),
        source=CatalogSource.FACTORY,
    ),
    MaterialSpecSI(
        material_id=MAT_PPR,
        name="Polipropylen PP-R",
        standard="PN-EN ISO 15874",
        roughness_m=7.0e-6,
        density_kg_m3=905.0,
        incompatible_fluids=(),
        source=CatalogSource.FACTORY,
    ),
    MaterialSpecSI(
        material_id=MAT_PE100,
        name="Polietylen PE100",
        standard="PN-EN 12201",
        roughness_m=7.0e-6,
        density_kg_m3=955.0,
        incompatible_fluids=(),
        source=CatalogSource.FACTORY,
    ),
)

# (pipe_id, material_id, label, d_z_mm, e_mm, p_max_bar)
_RAW_FACTORY_PIPES: Final[tuple[_RawPipeRow, ...]] = (
    # Miedź Cu-DHP — szereg calowy chłodniczy
    ("cu_imp_1_4", MAT_CU_DHP, 'Cu 1/4" (6.35x0.80 mm)', 6.35, 0.80, 110.0),
    ("cu_imp_3_8", MAT_CU_DHP, 'Cu 3/8" (9.52x0.80 mm)', 9.52, 0.80, 75.0),
    ("cu_imp_1_2", MAT_CU_DHP, 'Cu 1/2" (12.70x0.80 mm)', 12.70, 0.80, 58.0),
    ("cu_imp_5_8", MAT_CU_DHP, 'Cu 5/8" (15.88x1.00 mm)', 15.88, 1.00, 58.0),
    ("cu_imp_3_4", MAT_CU_DHP, 'Cu 3/4" (19.05x1.00 mm)', 19.05, 1.00, 48.0),
    ("cu_imp_7_8", MAT_CU_DHP, 'Cu 7/8" (22.22x1.14 mm)', 22.22, 1.14, 47.0),
    ("cu_imp_1_1_8", MAT_CU_DHP, 'Cu 1 1/8" (28.58x1.27 mm)', 28.58, 1.27, 45.0),
    ("cu_imp_1_3_8", MAT_CU_DHP, 'Cu 1 3/8" (34.92x1.40 mm)', 34.92, 1.40, 42.0),
    ("cu_imp_1_5_8", MAT_CU_DHP, 'Cu 1 5/8" (41.28x1.52 mm)', 41.28, 1.52, 40.0),
    ("cu_imp_2_1_8", MAT_CU_DHP, 'Cu 2 1/8" (53.98x1.78 mm)', 53.98, 1.78, 38.0),
    ("cu_imp_2_5_8", MAT_CU_DHP, 'Cu 2 5/8" (66.68x2.03 mm)', 66.68, 2.03, 36.0),
    ("cu_imp_3_1_8", MAT_CU_DHP, 'Cu 3 1/8" (79.38x2.29 mm)', 79.38, 2.29, 35.0),
    ("cu_imp_3_5_8", MAT_CU_DHP, 'Cu 3 5/8" (92.08x2.54 mm)', 92.08, 2.54, 34.0),
    ("cu_imp_4_1_8", MAT_CU_DHP, 'Cu 4 1/8" (104.78x2.79 mm)', 104.78, 2.79, 33.0),
    # Miedź Cu-DHP — szereg metryczny
    ("cu_met_6x1", MAT_CU_DHP, "Cu 6x1.0 mm", 6.0, 1.0, 130.0),
    ("cu_met_10x1", MAT_CU_DHP, "Cu 10x1.0 mm", 10.0, 1.0, 82.0),
    ("cu_met_12x1", MAT_CU_DHP, "Cu 12x1.0 mm", 12.0, 1.0, 67.0),
    ("cu_met_15x1", MAT_CU_DHP, "Cu 15x1.0 mm", 15.0, 1.0, 53.0),
    ("cu_met_18x1", MAT_CU_DHP, "Cu 18x1.0 mm", 18.0, 1.0, 44.0),
    ("cu_met_22x1", MAT_CU_DHP, "Cu 22x1.0 mm", 22.0, 1.0, 36.0),
    ("cu_met_28x1_5", MAT_CU_DHP, "Cu 28x1.5 mm", 28.0, 1.5, 42.0),
    ("cu_met_35x1_5", MAT_CU_DHP, "Cu 35x1.5 mm", 35.0, 1.5, 34.0),
    ("cu_met_42x1_5", MAT_CU_DHP, "Cu 42x1.5 mm", 42.0, 1.5, 28.0),
    ("cu_met_54x2", MAT_CU_DHP, "Cu 54x2.0 mm", 54.0, 2.0, 29.0),
    ("cu_met_76_1x2", MAT_CU_DHP, "Cu 76.1x2.0 mm", 76.1, 2.0, 20.0),
    # Stop CuFe2P (K65) pod CO2 — PN80 / PN120 / PN130
    ("k65_pn80_3_8", MAT_CUFE2P_K65, 'K65 3/8" (9.52x0.65 mm) PN80', 9.52, 0.65, 80.0),
    ("k65_pn80_5_8", MAT_CUFE2P_K65, 'K65 5/8" (15.88x0.85 mm) PN80', 15.88, 0.85, 80.0),
    ("k65_pn80_7_8", MAT_CUFE2P_K65, 'K65 7/8" (22.22x1.15 mm) PN80', 22.22, 1.15, 80.0),
    ("k65_pn80_1_1_8", MAT_CUFE2P_K65, 'K65 1 1/8" (28.58x1.50 mm) PN80', 28.58, 1.50, 80.0),
    ("k65_pn120_3_8", MAT_CUFE2P_K65, 'K65 3/8" (9.52x0.90 mm) PN120', 9.52, 0.90, 120.0),
    ("k65_pn120_1_2", MAT_CUFE2P_K65, 'K65 1/2" (12.70x1.05 mm) PN120', 12.70, 1.05, 120.0),
    ("k65_pn120_5_8", MAT_CUFE2P_K65, 'K65 5/8" (15.88x1.30 mm) PN120', 15.88, 1.30, 120.0),
    ("k65_pn120_7_8", MAT_CUFE2P_K65, 'K65 7/8" (22.22x1.80 mm) PN120', 22.22, 1.80, 120.0),
    ("k65_pn120_1_1_8", MAT_CUFE2P_K65, 'K65 1 1/8" (28.58x2.30 mm) PN120', 28.58, 2.30, 120.0),
    ("k65_pn130_3_8", MAT_CUFE2P_K65, 'K65 3/8" (9.52x1.00 mm) PN130', 9.52, 1.00, 130.0),
    ("k65_pn130_1_2", MAT_CUFE2P_K65, 'K65 1/2" (12.70x1.15 mm) PN130', 12.70, 1.15, 130.0),
    ("k65_pn130_5_8", MAT_CUFE2P_K65, 'K65 5/8" (15.88x1.45 mm) PN130', 15.88, 1.45, 130.0),
    ("k65_pn130_7_8", MAT_CUFE2P_K65, 'K65 7/8" (22.22x2.00 mm) PN130', 22.22, 2.00, 130.0),
    # Stal węglowa bez szwu (PN40)
    ("cs_dn15", MAT_STEEL_CARBON, "Stal DN15 (21.3x2.3 mm)", 21.3, 2.3, 40.0),
    ("cs_dn20", MAT_STEEL_CARBON, "Stal DN20 (26.9x2.3 mm)", 26.9, 2.3, 40.0),
    ("cs_dn25", MAT_STEEL_CARBON, "Stal DN25 (33.7x2.6 mm)", 33.7, 2.6, 40.0),
    ("cs_dn32", MAT_STEEL_CARBON, "Stal DN32 (42.4x2.6 mm)", 42.4, 2.6, 40.0),
    ("cs_dn40", MAT_STEEL_CARBON, "Stal DN40 (48.3x2.6 mm)", 48.3, 2.6, 40.0),
    ("cs_dn50", MAT_STEEL_CARBON, "Stal DN50 (60.3x2.9 mm)", 60.3, 2.9, 40.0),
    ("cs_dn65", MAT_STEEL_CARBON, "Stal DN65 (76.1x2.9 mm)", 76.1, 2.9, 40.0),
    ("cs_dn80", MAT_STEEL_CARBON, "Stal DN80 (88.9x3.2 mm)", 88.9, 3.2, 40.0),
    ("cs_dn100", MAT_STEEL_CARBON, "Stal DN100 (114.3x3.6 mm)", 114.3, 3.6, 40.0),
    # Stal kwasoodporna / nierdzewna (PN40)
    ("ss_dn15", MAT_STEEL_STAINLESS, "INOX DN15 (21.3x2.0 mm)", 21.3, 2.0, 40.0),
    ("ss_dn20", MAT_STEEL_STAINLESS, "INOX DN20 (26.9x2.0 mm)", 26.9, 2.0, 40.0),
    ("ss_dn25", MAT_STEEL_STAINLESS, "INOX DN25 (33.7x2.0 mm)", 33.7, 2.0, 40.0),
    ("ss_dn32", MAT_STEEL_STAINLESS, "INOX DN32 (42.4x2.0 mm)", 42.4, 2.0, 40.0),
    ("ss_dn40", MAT_STEEL_STAINLESS, "INOX DN40 (48.3x2.0 mm)", 48.3, 2.0, 40.0),
    ("ss_dn50", MAT_STEEL_STAINLESS, "INOX DN50 (60.3x2.0 mm)", 60.3, 2.0, 40.0),
    ("ss_dn80", MAT_STEEL_STAINLESS, "INOX DN80 (88.9x2.0 mm)", 88.9, 2.0, 40.0),
    # Polipropylen PP-R (SDR11 PN10)
    ("ppr_sdr11_25", MAT_PPR, "PP-R 25x2.3 mm SDR11", 25.0, 2.3, 10.0),
    ("ppr_sdr11_32", MAT_PPR, "PP-R 32x2.9 mm SDR11", 32.0, 2.9, 10.0),
    ("ppr_sdr11_40", MAT_PPR, "PP-R 40x3.7 mm SDR11", 40.0, 3.7, 10.0),
    ("ppr_sdr11_50", MAT_PPR, "PP-R 50x4.6 mm SDR11", 50.0, 4.6, 10.0),
    ("ppr_sdr11_63", MAT_PPR, "PP-R 63x5.8 mm SDR11", 63.0, 5.8, 10.0),
    ("ppr_sdr11_90", MAT_PPR, "PP-R 90x8.2 mm SDR11", 90.0, 8.2, 10.0),
    # Polietylen PE100 (SDR11 PN16)
    ("pe100_sdr11_32", MAT_PE100, "PE100 32x3.0 mm SDR11", 32.0, 3.0, 16.0),
    ("pe100_sdr11_40", MAT_PE100, "PE100 40x3.7 mm SDR11", 40.0, 3.7, 16.0),
    ("pe100_sdr11_50", MAT_PE100, "PE100 50x4.6 mm SDR11", 50.0, 4.6, 16.0),
    ("pe100_sdr11_63", MAT_PE100, "PE100 63x5.8 mm SDR11", 63.0, 5.8, 16.0),
    ("pe100_sdr11_90", MAT_PE100, "PE100 90x8.2 mm SDR11", 90.0, 8.2, 16.0),
    ("pe100_sdr11_110", MAT_PE100, "PE100 110x10.0 mm SDR11", 110.0, 10.0, 16.0),
)

_RAW_FACTORY_FITTINGS: Final[tuple[_RawFittingRow, ...]] = (
    ("elbow_90_long", "Łuk chłodniczy 90° długi (R/d=1.5)", "bend", LossModelType.K_FT, 14.0),
    ("elbow_90_std", "Kolano 90° standardowe (R/d=1.0)", "bend", LossModelType.K_FT, 20.0),
    ("elbow_90_miter", "Kolano 90° ostre", "bend", LossModelType.K_FT, 30.0),
    ("elbow_45_long", "Łuk chłodniczy 45° (R/d=1.5)", "bend", LossModelType.K_FT, 9.5),
    ("u_bend_180", "Łuk powrotny 180° (syfon olejowy)", "bend", LossModelType.K_FT, 50.0),
    ("tee_run", "Trójnik — przelot prosty", "tee", LossModelType.K_FT, 20.0),
    ("tee_branch", "Trójnik — odgałęzienie 90°", "tee", LossModelType.K_FT, 60.0),
    (
        "valve_ball_full",
        "Zawór kulowy odcinający pełnoprzelotowy",
        "valve",
        LossModelType.K_FT,
        3.0,
    ),
    (
        "valve_globe_straight",
        "Zawór grzybkowy odcinający prosty",
        "valve",
        LossModelType.K_FT,
        340.0,
    ),
    ("valve_globe_angle", "Zawór grzybkowy odcinający kątowy", "valve", LossModelType.K_FT, 150.0),
    ("valve_check_swing", "Zawór zwrotny klapowy", "valve", LossModelType.K_FT, 100.0),
    ("valve_check_lift", "Zawór zwrotny grzybkowy", "valve", LossModelType.K_FT, 400.0),
    ("sight_glass", "Wziernik cieczy prosty", "accessory", LossModelType.ZETA, 0.8),
    ("filter_drier", "Filtr-osuszacz linii cieczowej", "accessory", LossModelType.ZETA, 2.5),
    ("strainer_y", "Filtr siatkowy skośny Y", "accessory", LossModelType.ZETA, 2.0),
    ("entrance_sharp", "Wlot ostry ze zbiornika do rury", "transition", LossModelType.ZETA, 0.5),
    ("exit_to_vessel", "Wylot z rury do zbiornika", "transition", LossModelType.ZETA, 1.0),
)


def _build_pipe(row: _RawPipeRow) -> PipeSpecSI:
    pipe_id, material_id, label, d_z_mm, e_mm, p_max_bar = row
    return PipeSpecSI(
        pipe_id=pipe_id,
        material_id=material_id,
        label=label,
        outer_diameter_m=d_z_mm * 1e-3,
        wall_thickness_m=e_mm * 1e-3,
        max_pressure_pa=p_max_bar * 1e5,
        source=CatalogSource.FACTORY,
    )


def _build_fitting(row: _RawFittingRow) -> FittingSpecSI:
    fitting_id, name, category, model_type, parameter_value = row
    return FittingSpecSI(
        fitting_id=fitting_id,
        name=name,
        category=category,
        model_type=model_type,
        parameter_value=parameter_value,
        source=CatalogSource.FACTORY,
    )


_FACTORY_PIPES: Final[tuple[PipeSpecSI, ...]] = tuple(
    _build_pipe(row) for row in _RAW_FACTORY_PIPES
)
_FACTORY_FITTINGS: Final[tuple[FittingSpecSI, ...]] = tuple(
    _build_fitting(row) for row in _RAW_FACTORY_FITTINGS
)

_MATERIALS_BY_ID: Final[MappingProxyType[str, MaterialSpecSI]] = MappingProxyType(
    {material.material_id: material for material in _FACTORY_MATERIALS}
)
_PIPES_BY_ID: Final[MappingProxyType[str, PipeSpecSI]] = MappingProxyType(
    {pipe.pipe_id: pipe for pipe in _FACTORY_PIPES}
)
_FITTINGS_BY_ID: Final[MappingProxyType[str, FittingSpecSI]] = MappingProxyType(
    {fitting.fitting_id: fitting for fitting in _FACTORY_FITTINGS}
)
_PIPES_BY_MATERIAL: Final[MappingProxyType[str, tuple[PipeSpecSI, ...]]] = MappingProxyType(
    {
        material.material_id: tuple(
            sorted(
                (pipe for pipe in _FACTORY_PIPES if pipe.material_id == material.material_id),
                key=lambda p: (p.inner_diameter_m, p.max_pressure_pa),
            )
        )
        for material in _FACTORY_MATERIALS
    }
)


def _normalize_id(identifier: str, entity_name: str) -> str:
    if not isinstance(identifier, str):
        msg = f"Identyfikator ({entity_name}) musi być napisem."
        raise CatalogError(msg)
    cleaned = identifier.strip()
    if not cleaned:
        msg = f"Identyfikator ({entity_name}) nie może być pusty."
        raise CatalogError(msg)
    return cleaned


def get_factory_materials() -> tuple[MaterialSpecSI, ...]:
    """Zwraca niemutowalną krotkę wszystkich materiałów fabrycznych."""
    return _FACTORY_MATERIALS


def get_factory_pipes() -> tuple[PipeSpecSI, ...]:
    """Zwraca niemutowalną krotkę wszystkich rur fabrycznych."""
    return _FACTORY_PIPES


def get_factory_fittings() -> tuple[FittingSpecSI, ...]:
    """Zwraca niemutowalną krotkę całej armatury fabrycznej."""
    return _FACTORY_FITTINGS


def get_factory_material(material_id: str) -> MaterialSpecSI:
    """Zwraca materiał fabryczny o podanym identyfikatorze."""
    cleaned = _normalize_id(material_id, "materiału")
    material = _MATERIALS_BY_ID.get(cleaned)
    if material is None:
        msg = f"Nie znaleziono materiału fabrycznego o ID '{cleaned}'."
        raise CatalogError(msg)
    return material


def get_factory_pipe(pipe_id: str) -> PipeSpecSI:
    """Zwraca rurę fabryczną o podanym identyfikatorze."""
    cleaned = _normalize_id(pipe_id, "rury")
    pipe = _PIPES_BY_ID.get(cleaned)
    if pipe is None:
        msg = f"Nie znaleziono rury fabrycznej o ID '{cleaned}'."
        raise CatalogError(msg)
    return pipe


def get_factory_fitting(fitting_id: str) -> FittingSpecSI:
    """Zwraca kształtki lub zawór fabryczny o podanym identyfikatorze."""
    cleaned = _normalize_id(fitting_id, "armatury")
    fitting = _FITTINGS_BY_ID.get(cleaned)
    if fitting is None:
        msg = f"Nie znaleziono elementu armatury fabrycznej o ID '{cleaned}'."
        raise CatalogError(msg)
    return fitting


def get_factory_pipes_by_material(material_id: str) -> tuple[PipeSpecSI, ...]:
    """Zwraca rury danego materiału posortowane rosnąco po (d_w, p_max)."""
    cleaned = _normalize_id(material_id, "materiału")
    if cleaned not in _MATERIALS_BY_ID:
        msg = f"Nie znaleziono materiału fabrycznego o ID '{cleaned}'."
        raise CatalogError(msg)
    return _PIPES_BY_MATERIAL[cleaned]