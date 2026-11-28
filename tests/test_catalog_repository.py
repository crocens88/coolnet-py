"""Testy jednostkowe dwuwarstwowego repozytorium katalogowego."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from coolnet.catalog.models import (
    CatalogError,
    CatalogSource,
    FittingSpecSI,
    LossModelType,
    MaterialSpecSI,
    PipeSpecSI,
)
from coolnet.catalog.repository import (
    USER_CATALOG_SCHEMA_VERSION,
    CatalogRepository,
    FactoryRecordProtectedError,
)


def _sample_user_material(material_id: str = "user_cu_special") -> MaterialSpecSI:
    return MaterialSpecSI(
        material_id=material_id,
        name="Miedź specjalna użytkownika",
        standard="Specyfikacja własna",
        roughness_m=2.0e-6,
        density_kg_m3=8920.0,
        incompatible_fluids=("R717",),
        source=CatalogSource.USER,
    )


def _sample_user_pipe(
    pipe_id: str = "user_pipe_1",
    material_id: str = "user_cu_special",
) -> PipeSpecSI:
    return PipeSpecSI(
        pipe_id=pipe_id,
        material_id=material_id,
        label="Rura użytkownika 20x1.5 mm",
        outer_diameter_m=0.020,
        wall_thickness_m=0.0015,
        max_pressure_pa=50.0e5,
        source=CatalogSource.USER,
    )


def _sample_user_fitting(fitting_id: str = "user_danfoss_evr6") -> FittingSpecSI:
    return FittingSpecSI(
        fitting_id=fitting_id,
        name="Elektrozawór Danfoss EVR 6",
        category="valve",
        model_type=LossModelType.KV,
        parameter_value=0.8,
        source=CatalogSource.USER,
    )


def test_combined_view_and_filtering() -> None:
    user_mat = _sample_user_material()
    user_pipe = _sample_user_pipe()
    user_fit = _sample_user_fitting()
    repo = CatalogRepository(
        user_materials=(user_mat,),
        user_pipes=(user_pipe,),
        user_fittings=(user_fit,),
    )

    all_mats = repo.list_materials()
    assert len(all_mats) == 7
    assert all_mats[-1] == user_mat
    assert len(repo.list_materials(source=CatalogSource.FACTORY)) == 6
    assert repo.list_materials(source=CatalogSource.USER) == (user_mat,)

    user_pipes = repo.list_pipes(material_id="user_cu_special")
    assert user_pipes == (user_pipe,)
    assert repo.list_pipes(material_id="user_cu_special", source=CatalogSource.FACTORY) == ()

    cu_pipes = repo.list_pipes(material_id="cu_dhp")
    keys = [(p.inner_diameter_m, p.max_pressure_pa, p.pipe_id) for p in cu_pipes]
    assert keys == sorted(keys)

    valves = repo.list_fittings(category="  valve  ")
    assert all(f.category == "valve" for f in valves)
    assert valves[-1] == user_fit
    assert repo.list_fittings(category="valve", source=CatalogSource.USER) == (user_fit,)

    with pytest.raises(CatalogError):
        repo.list_pipes(material_id="missing_material")


def test_factory_records_are_protected_against_upsert_delete_and_load() -> None:
    repo = CatalogRepository()

    fake_factory_mat = _sample_user_material(material_id="cu_dhp")
    with pytest.raises(FactoryRecordProtectedError):
        repo.upsert_user_material(fake_factory_mat)
    with pytest.raises(FactoryRecordProtectedError):
        repo.delete_material("cu_dhp")

    fake_factory_pipe = _sample_user_pipe(pipe_id="cu_imp_7_8", material_id="cu_dhp")
    with pytest.raises(FactoryRecordProtectedError):
        repo.upsert_user_pipe(fake_factory_pipe)
    with pytest.raises(FactoryRecordProtectedError):
        repo.delete_pipe("cu_imp_7_8")

    fake_factory_fit = _sample_user_fitting(fitting_id="elbow_90_long")
    with pytest.raises(FactoryRecordProtectedError):
        repo.upsert_user_fitting(fake_factory_fit)
    with pytest.raises(FactoryRecordProtectedError):
        repo.delete_fitting("elbow_90_long")

    colliding_payload = {
        "schema_version": USER_CATALOG_SCHEMA_VERSION,
        "materials": [],
        "pipes": [
            {
                "pipe_id": "cu_imp_7_8",
                "material_id": "cu_dhp",
                "label": "Kolizja",
                "outer_diameter_m": 0.02222,
                "wall_thickness_m": 0.00114,
                "max_pressure_pa": 47.0e5,
            }
        ],
        "fittings": [],
    }
    with pytest.raises(FactoryRecordProtectedError):
        CatalogRepository.from_user_layer_dict(colliding_payload)


def test_cloning_editing_and_deleting_user_items() -> None:
    repo = CatalogRepository()

    cloned_pipe = repo.clone_pipe_to_user(
        "cu_imp_7_8",
        "cu_7_8_heavy",
        label='Cu 7/8" wzmocniona',
        wall_thickness_m=0.0015,
        max_pressure_pa=60.0e5,
    )
    assert cloned_pipe.source is CatalogSource.USER
    assert cloned_pipe.material_id == "cu_dhp"
    assert cloned_pipe.outer_diameter_m == pytest.approx(0.02222, rel=1e-12)
    assert cloned_pipe.wall_thickness_m == pytest.approx(0.0015, rel=1e-12)
    assert repo.get_pipe("cu_7_8_heavy") == cloned_pipe

    cloned_valve = repo.clone_fitting_to_user(
        "valve_globe_straight",
        "castel_valve_kv42",
        name="Zawór Castel Kv=4.2",
        model_type=LossModelType.KV,
        parameter_value=4.2,
    )
    assert cloned_valve.source is CatalogSource.USER
    assert cloned_valve.category == "valve"
    assert cloned_valve.model_type is LossModelType.KV
    assert cloned_valve.parameter_value == pytest.approx(4.2, rel=1e-12)

    updated_valve = FittingSpecSI(
        fitting_id="castel_valve_kv42",
        name="Zawór Castel Kv=4.5",
        category="valve",
        model_type=LossModelType.KV,
        parameter_value=4.5,
        source=CatalogSource.USER,
    )
    repo.upsert_user_fitting(updated_valve)
    assert repo.get_fitting("castel_valve_kv42").parameter_value == pytest.approx(4.5, rel=1e-12)

    repo.delete_pipe("cu_7_8_heavy")
    repo.delete_fitting("castel_valve_kv42")
    with pytest.raises(CatalogError):
        repo.get_pipe("cu_7_8_heavy")
    with pytest.raises(CatalogError):
        repo.get_fitting("castel_valve_kv42")


def test_cannot_delete_user_material_referenced_by_user_pipe() -> None:
    repo = CatalogRepository(
        user_materials=(_sample_user_material(),),
        user_pipes=(_sample_user_pipe(),),
    )

    with pytest.raises(CatalogError):
        repo.delete_material("user_cu_special")

    repo.delete_pipe("user_pipe_1")
    repo.delete_material("user_cu_special")
    with pytest.raises(CatalogError):
        repo.get_material("user_cu_special")


def test_snapshots_remain_self_contained_after_user_item_deletion() -> None:
    repo = CatalogRepository(
        user_materials=(_sample_user_material(),),
        user_pipes=(_sample_user_pipe(),),
        user_fittings=(_sample_user_fitting(),),
    )

    pipe_snap = repo.snapshot_pipe("user_pipe_1")
    fit_snap = repo.snapshot_fitting("user_danfoss_evr6")

    repo.delete_pipe("user_pipe_1")
    repo.delete_material("user_cu_special")
    repo.delete_fitting("user_danfoss_evr6")

    assert pipe_snap.pipe_id == "user_pipe_1"
    assert pipe_snap.material_id == "user_cu_special"
    assert pipe_snap.inner_diameter_m == pytest.approx(0.017, rel=1e-12)
    assert pipe_snap.roughness_m == pytest.approx(2.0e-6, rel=1e-12)
    assert pipe_snap.max_pressure_pa == pytest.approx(50.0e5, rel=1e-12)

    assert fit_snap.fitting_id == "user_danfoss_evr6"
    assert fit_snap.model_type is LossModelType.KV
    assert fit_snap.parameter_value == pytest.approx(0.8, rel=1e-12)


def test_json_persistence_and_error_handling(tmp_path: Path) -> None:
    json_path = tmp_path / "nested" / "user_catalog.json"

    empty_repo = CatalogRepository.load_user_layer_json(json_path, missing_ok=True)
    assert empty_repo.list_materials(source=CatalogSource.USER) == ()
    assert len(empty_repo.list_materials(source=CatalogSource.FACTORY)) == 6

    with pytest.raises(CatalogError):
        CatalogRepository.load_user_layer_json(json_path, missing_ok=False)

    repo = CatalogRepository(
        user_materials=(_sample_user_material(),),
        user_pipes=(_sample_user_pipe(),),
        user_fittings=(_sample_user_fitting(),),
    )
    repo.save_user_layer_json(json_path)

    raw_data = json.loads(json_path.read_text(encoding="utf-8"))
    assert raw_data["schema_version"] == USER_CATALOG_SCHEMA_VERSION
    assert [m["material_id"] for m in raw_data["materials"]] == ["user_cu_special"]
    assert [p["pipe_id"] for p in raw_data["pipes"]] == ["user_pipe_1"]
    assert [f["fitting_id"] for f in raw_data["fittings"]] == ["user_danfoss_evr6"]

    reloaded = CatalogRepository.load_user_layer_json(json_path, missing_ok=False)
    assert reloaded.get_material("user_cu_special") == _sample_user_material()
    assert reloaded.get_pipe("user_pipe_1") == _sample_user_pipe()
    assert reloaded.get_fitting("user_danfoss_evr6") == _sample_user_fitting()

    bad_json_path = tmp_path / "broken.json"
    bad_json_path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(CatalogError):
        CatalogRepository.load_user_layer_json(bad_json_path, missing_ok=False)

    bad_version_path = tmp_path / "bad_version.json"
    bad_version_path.write_text(
        json.dumps({"schema_version": 99, "materials": [], "pipes": [], "fittings": []}),
        encoding="utf-8",
    )
    with pytest.raises(CatalogError):
        CatalogRepository.load_user_layer_json(bad_version_path, missing_ok=False)

    bool_version_payload = {
        "schema_version": True,
        "materials": [],
        "pipes": [],
        "fittings": [],
    }
    with pytest.raises(CatalogError):
        CatalogRepository.from_user_layer_dict(bool_version_payload)