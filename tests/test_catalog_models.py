"""Testy jednostkowe dla modułu coolnet.catalog.models."""

from __future__ import annotations

import json
import math

import pytest

from coolnet.catalog.models import (
    CatalogError,
    CatalogSource,
    ChemicalIncompatibilityError,
    FittingSnapshotSI,
    FittingSpecSI,
    LossModelType,
    MaterialSpecSI,
    PipeSnapshotSI,
    PipeSpecSI,
    check_material_compatibility,
    check_pipe_pressure_limit,
    create_fitting_snapshot,
    create_pipe_snapshot,
    fitting_snapshot_from_dict,
    fitting_snapshot_to_dict,
    normalize_fluid_token,
    pipe_snapshot_from_dict,
    pipe_snapshot_to_dict,
    relative_roughness_si,
)
from coolnet.core.validation import ValidationSeverity


@pytest.fixture
def copper_material() -> MaterialSpecSI:
    return MaterialSpecSI(
        material_id="cu_dhp",
        name="Miedź chłodnicza Cu-DHP",
        standard="EN 12735-1",
        roughness_m=1.5e-6,
        density_kg_m3=8960.0,
        incompatible_fluids=("R717",),
        source=CatalogSource.FACTORY,
    )


@pytest.fixture
def pipe_metric_22x1() -> PipeSpecSI:
    return PipeSpecSI(
        pipe_id="cu_22x1",
        material_id="cu_dhp",
        label="Cu 22x1.0 mm",
        outer_diameter_m=0.022,
        wall_thickness_m=0.001,
        max_pressure_pa=4_500_000.0,
    )


@pytest.fixture
def pipe_inch_7_8() -> PipeSpecSI:
    return PipeSpecSI(
        pipe_id="cu_7_8",
        material_id="cu_dhp",
        label='Cu 7/8" (22.22x1.14 mm)',
        outer_diameter_m=0.02222,
        wall_thickness_m=0.00114,
        max_pressure_pa=4_800_000.0,
    )


class TestPipeGeometryAndRoughness:
    def test_metric_22x1_geometry_and_relative_roughness(
        self,
        pipe_metric_22x1: PipeSpecSI,
        copper_material: MaterialSpecSI,
    ) -> None:
        expected_d_in = 0.020
        expected_area = math.pi * expected_d_in**2 / 4.0
        assert pipe_metric_22x1.inner_diameter_m == pytest.approx(expected_d_in, rel=1e-12)
        assert pipe_metric_22x1.cross_section_area_m2 == pytest.approx(expected_area, rel=1e-12)
        assert pipe_metric_22x1.unit_volume_m3_per_m == pytest.approx(expected_area, rel=1e-12)
        assert relative_roughness_si(pipe_metric_22x1, copper_material) == pytest.approx(
            1.5e-6 / expected_d_in, rel=1e-12
        )

    def test_inch_7_8_geometry_and_relative_roughness(
        self,
        pipe_inch_7_8: PipeSpecSI,
        copper_material: MaterialSpecSI,
    ) -> None:
        expected_d_in = 0.02222 - 2.0 * 0.00114
        expected_area = math.pi * expected_d_in**2 / 4.0
        assert pipe_inch_7_8.inner_diameter_m == pytest.approx(expected_d_in, rel=1e-12)
        assert pipe_inch_7_8.cross_section_area_m2 == pytest.approx(expected_area, rel=1e-12)
        assert pipe_inch_7_8.unit_volume_m3_per_m == pytest.approx(expected_area, rel=1e-12)
        assert relative_roughness_si(pipe_inch_7_8, copper_material) == pytest.approx(
            1.5e-6 / expected_d_in, rel=1e-12
        )


class TestValidationErrors:
    @pytest.mark.parametrize("bad_wall", [0.0, -0.001, 0.011, 0.015, math.nan, math.inf, True])
    def test_pipe_rejects_invalid_wall_thickness(self, bad_wall: float) -> None:
        with pytest.raises(CatalogError):
            PipeSpecSI(
                pipe_id="p1",
                material_id="cu_dhp",
                label="Cu 22",
                outer_diameter_m=0.022,
                wall_thickness_m=bad_wall,
                max_pressure_pa=4_500_000.0,
            )

    @pytest.mark.parametrize("bad_roughness", [-1e-6, math.nan, math.inf, False])
    def test_material_rejects_invalid_roughness(self, bad_roughness: float) -> None:
        with pytest.raises(CatalogError):
            MaterialSpecSI(
                material_id="cu_dhp",
                name="Cu-DHP",
                standard="EN 12735-1",
                roughness_m=bad_roughness,
                density_kg_m3=8960.0,
            )

    @pytest.mark.parametrize("bad_density", [0.0, -100.0, math.nan, math.inf, True])
    def test_material_rejects_invalid_density(self, bad_density: float) -> None:
        with pytest.raises(CatalogError):
            MaterialSpecSI(
                material_id="cu_dhp",
                name="Cu-DHP",
                standard="EN 12735-1",
                roughness_m=1.5e-6,
                density_kg_m3=bad_density,
            )

    def test_rejects_empty_ids_and_labels(self) -> None:
        with pytest.raises(CatalogError):
            MaterialSpecSI("  ", "Cu", "EN", 1e-6, 8960.0)
        with pytest.raises(CatalogError):
            PipeSpecSI("p1", "cu", "   ", 0.022, 0.001, 4_500_000.0)
        with pytest.raises(CatalogError):
            FittingSpecSI("", "Kolano", "elbow", LossModelType.ZETA, 0.5)

    def test_fitting_kv_and_zeta_bounds(self) -> None:
        zero_zeta = FittingSpecSI("f0", "Prosty przelot", "misc", LossModelType.ZETA, 0.0)
        assert zero_zeta.parameter_value == 0.0

        for bad_kv in (0.0, -1.5, math.nan, math.inf, True):
            with pytest.raises(CatalogError):
                FittingSpecSI("v1", "Zawór", "valve", LossModelType.KV, bad_kv)

        with pytest.raises(CatalogError):
            FittingSpecSI("f1", "Kolano", "elbow", LossModelType.ZETA, -0.1)


class TestChemicalCompatibilityAndPressureLimit:
    @pytest.mark.parametrize("ammonia_alias", ["R717", "r-717", "NH3", "Ammonia", " nh_3 "])
    def test_copper_blocks_ammonia_variants(
        self,
        copper_material: MaterialSpecSI,
        ammonia_alias: str,
    ) -> None:
        assert normalize_fluid_token(ammonia_alias) == "R717"
        with pytest.raises(ChemicalIncompatibilityError):
            check_material_compatibility(
                copper_material.incompatible_fluids,
                ammonia_alias,
                copper_material.name,
            )

    @pytest.mark.parametrize("allowed_fluid", ["R134a", "R410A", "R744"])
    def test_copper_allows_compatible_fluids(
        self,
        copper_material: MaterialSpecSI,
        allowed_fluid: str,
    ) -> None:
        check_material_compatibility(
            copper_material.incompatible_fluids,
            allowed_fluid,
            copper_material.name,
        )

    def test_check_pipe_pressure_limit_cases(self) -> None:
        assert check_pipe_pressure_limit(4_500_000.0, 3_000_000.0, "Cu 22x1") is None
        assert check_pipe_pressure_limit(4_500_000.0, 4_500_000.0, "Cu 22x1") is None

        issue = check_pipe_pressure_limit(4_500_000.0, 4_600_000.0, "Cu 22x1")
        assert issue is not None
        assert issue.field == "p_abs_pa"
        assert issue.code == "PIPE_PRESSURE_LIMIT_EXCEEDED"
        assert issue.severity is ValidationSeverity.ERROR

        with pytest.raises(CatalogError):
            check_pipe_pressure_limit(0.0, 1_000_000.0)
        with pytest.raises(CatalogError):
            check_pipe_pressure_limit(4_500_000.0, True)


class TestSnapshotsAndSerialization:
    def test_pipe_snapshot_creation_and_json_roundtrip(
        self,
        pipe_inch_7_8: PipeSpecSI,
        copper_material: MaterialSpecSI,
    ) -> None:
        snap = create_pipe_snapshot(pipe_inch_7_8, copper_material)
        assert isinstance(snap, PipeSnapshotSI)
        assert snap.cross_section_area_m2 == pytest.approx(
            pipe_inch_7_8.cross_section_area_m2, rel=1e-12
        )
        assert snap.unit_volume_m3_per_m == pytest.approx(snap.cross_section_area_m2, rel=1e-12)
        assert snap.relative_roughness == pytest.approx(
            copper_material.roughness_m / pipe_inch_7_8.inner_diameter_m, rel=1e-12
        )

        raw = json.dumps(pipe_snapshot_to_dict(snap))
        restored = pipe_snapshot_from_dict(json.loads(raw))
        assert restored == snap

    def test_pipe_snapshot_rejects_mismatched_material_and_tampered_inner_diameter(
        self,
        pipe_metric_22x1: PipeSpecSI,
        copper_material: MaterialSpecSI,
    ) -> None:
        other_mat = MaterialSpecSI("steel_304", "Stal 304", "EN", 1.5e-5, 7900.0)
        with pytest.raises(CatalogError):
            create_pipe_snapshot(pipe_metric_22x1, other_mat)
        with pytest.raises(CatalogError):
            relative_roughness_si(pipe_metric_22x1, other_mat)

        payload = pipe_snapshot_to_dict(create_pipe_snapshot(pipe_metric_22x1, copper_material))
        payload["inner_diameter_m"] = 0.019
        with pytest.raises(CatalogError):
            pipe_snapshot_from_dict(payload)

    def test_fitting_snapshot_creation_and_json_roundtrip(self) -> None:
        fitting = FittingSpecSI(
            fitting_id="valve_danfoss_evr6",
            name="Elektrozawór EVR 6",
            category="solenoid_valve",
            model_type=LossModelType.KV,
            parameter_value=0.8,
            source=CatalogSource.USER,
        )
        snap = create_fitting_snapshot(fitting)
        assert isinstance(snap, FittingSnapshotSI)

        raw = json.dumps(fitting_snapshot_to_dict(snap))
        restored = fitting_snapshot_from_dict(json.loads(raw))
        assert restored == snap

        with pytest.raises(CatalogError):
            fitting_snapshot_from_dict({"fitting_id": "x"})