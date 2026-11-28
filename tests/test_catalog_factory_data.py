"""Testy jednostkowe bazy fabrycznej katalogu (src/coolnet/catalog/factory_data.py)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from coolnet.catalog.factory_data import (
    MAT_CU_DHP,
    MAT_CUFE2P_K65,
    MAT_PE100,
    MAT_PPR,
    MAT_STEEL_CARBON,
    MAT_STEEL_STAINLESS,
    get_factory_fitting,
    get_factory_fittings,
    get_factory_material,
    get_factory_materials,
    get_factory_pipe,
    get_factory_pipes,
    get_factory_pipes_by_material,
)
from coolnet.catalog.models import CatalogError, CatalogSource, LossModelType


def test_factory_materials_complete_roughness_and_r717_rules() -> None:
    materials = get_factory_materials()
    assert len(materials) == 6

    expected_roughness = {
        MAT_CU_DHP: 1.5e-6,
        MAT_CUFE2P_K65: 1.5e-6,
        MAT_STEEL_CARBON: 4.5e-5,
        MAT_STEEL_STAINLESS: 1.5e-5,
        MAT_PPR: 7.0e-6,
        MAT_PE100: 7.0e-6,
    }
    copper_ids = {MAT_CU_DHP, MAT_CUFE2P_K65}

    assert {m.material_id for m in materials} == set(expected_roughness)

    for mat in materials:
        assert mat.source is CatalogSource.FACTORY
        assert mat.roughness_m == pytest.approx(expected_roughness[mat.material_id], rel=1e-12)
        if mat.material_id in copper_ids:
            assert mat.incompatible_fluids == ("R717",)
        else:
            assert "R717" not in mat.incompatible_fluids
            assert mat.incompatible_fluids == ()


def test_unique_ids_referential_integrity_and_factory_source() -> None:
    materials = get_factory_materials()
    pipes = get_factory_pipes()
    fittings = get_factory_fittings()

    material_ids = [m.material_id for m in materials]
    pipe_ids = [p.pipe_id for p in pipes]
    fitting_ids = [f.fitting_id for f in fittings]

    assert len(material_ids) == len(set(material_ids))
    assert len(pipe_ids) == len(set(pipe_ids))
    assert len(fitting_ids) == len(set(fitting_ids))

    material_id_set = set(material_ids)
    for pipe in pipes:
        assert pipe.material_id in material_id_set
        assert pipe.source is CatalogSource.FACTORY

    for fitting in fittings:
        assert fitting.source is CatalogSource.FACTORY


def test_representative_pipes_si_dimensions_and_k65_pressure_classes() -> None:
    cu_7_8 = get_factory_pipe("cu_imp_7_8")
    assert cu_7_8.material_id == MAT_CU_DHP
    assert cu_7_8.outer_diameter_m == pytest.approx(0.02222, rel=1e-12)
    assert cu_7_8.wall_thickness_m == pytest.approx(0.00114, rel=1e-12)
    assert cu_7_8.max_pressure_pa == pytest.approx(47.0e5, rel=1e-12)

    cu_22 = get_factory_pipe("cu_met_22x1")
    assert cu_22.outer_diameter_m == pytest.approx(0.022, rel=1e-12)
    assert cu_22.wall_thickness_m == pytest.approx(0.001, rel=1e-12)
    assert cu_22.inner_diameter_m == pytest.approx(0.020, rel=1e-12)

    expected_imperial_ids = (
        "cu_imp_1_4",
        "cu_imp_3_8",
        "cu_imp_1_2",
        "cu_imp_5_8",
        "cu_imp_3_4",
        "cu_imp_7_8",
        "cu_imp_1_1_8",
        "cu_imp_1_3_8",
        "cu_imp_1_5_8",
        "cu_imp_2_1_8",
        "cu_imp_2_5_8",
        "cu_imp_3_1_8",
        "cu_imp_3_5_8",
        "cu_imp_4_1_8",
    )
    for pipe_id in expected_imperial_ids:
        pipe = get_factory_pipe(pipe_id)
        assert pipe.material_id == MAT_CU_DHP

    k65_pipes = get_factory_pipes_by_material(MAT_CUFE2P_K65)
    k65_pressures = {pipe.max_pressure_pa for pipe in k65_pipes}
    assert k65_pressures == {80.0e5, 120.0e5, 130.0e5}


def test_fittings_categories_and_models() -> None:
    fittings = get_factory_fittings()
    assert len(fittings) == 17
    assert {f.category for f in fittings} == {
        "bend",
        "tee",
        "valve",
        "accessory",
        "transition",
    }

    elbow = get_factory_fitting("elbow_90_long")
    assert elbow.model_type is LossModelType.K_FT
    assert elbow.parameter_value == pytest.approx(14.0, rel=1e-12)

    sight = get_factory_fitting("  sight_glass  ")
    assert sight.model_type is LossModelType.ZETA
    assert sight.parameter_value == pytest.approx(0.8, rel=1e-12)


def test_pipes_by_material_sorting_and_lookup_errors() -> None:
    for mat in get_factory_materials():
        pipes = get_factory_pipes_by_material(mat.material_id)
        assert len(pipes) > 0
        keys = [(p.inner_diameter_m, p.max_pressure_pa) for p in pipes]
        assert keys == sorted(keys)

    assert get_factory_material("  cu_dhp  ").material_id == MAT_CU_DHP
    assert get_factory_pipe("  cs_dn50 ").pipe_id == "cs_dn50"
    assert len(get_factory_pipes_by_material("  ppr ")) == 6

    with pytest.raises(CatalogError):
        get_factory_material("unknown_mat")

    with pytest.raises(CatalogError):
        get_factory_material("   ")

    with pytest.raises(CatalogError):
        get_factory_pipe("unknown_pipe")

    with pytest.raises(CatalogError):
        get_factory_fitting("unknown_fitting")

    with pytest.raises(CatalogError):
        get_factory_pipes_by_material("unknown_mat")


def test_immutability_of_factory_collections_and_objects() -> None:
    materials = get_factory_materials()
    pipes = get_factory_pipes()
    fittings = get_factory_fittings()
    cu_pipes = get_factory_pipes_by_material(MAT_CU_DHP)

    assert isinstance(materials, tuple)
    assert isinstance(pipes, tuple)
    assert isinstance(fittings, tuple)
    assert isinstance(cu_pipes, tuple)

    with pytest.raises(FrozenInstanceError):
        materials[0].roughness_m = 0.0  # type: ignore[misc]

    with pytest.raises(FrozenInstanceError):
        pipes[0].max_pressure_pa = 0.0  # type: ignore[misc]

    with pytest.raises(FrozenInstanceError):
        fittings[0].parameter_value = 0.0  # type: ignore[misc]