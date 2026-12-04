"""Unit and Hypothesis round-trip tests for coolnet.project.persistence."""

# Patch 1 (2026-11-29): Provided non-empty UTC timestamps in test ProjectMetadataSI instances
# to satisfy ProjectMetadataSI.__post_init__ validation.
# Patch 2 (2026-11-29): Bounded Hypothesis p_atm_pa and physical strategy ranges to valid SI
# model domains so generated CoolNetProjectSI instances always pass model validation.

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.losses import FittingSnapshotSI, InstalledFittingSI, LossModelType
from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_solver import (
    LeafPressureLimitSI,
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone, ZoneDesignCriteriaSI
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.thermo import SaturationReference
from coolnet.project.models import (
    PROJECT_FORMAT_ID,
    PROJECT_SCHEMA_VERSION,
    CanvasPoint2D,
    CoolNetProjectSI,
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectMetadataSI,
    ProjectModelError,
    ProjectNodeSI,
    ProjectZoneSI,
    ZoneCalculationConfigSI,
    validate_zone_document_si,
)
from coolnet.project.persistence import (
    AUTOSAVE_SUFFIX,
    MIN_MIGRATABLE_SCHEMA_VERSION,
    ProjectPersistenceError,
    UnsupportedSchemaVersionError,
    discard_autosave_file,
    get_autosave_path,
    has_autosave_file,
    load_autosave_file,
    load_project_file,
    migrate_project_payload,
    project_from_dict,
    project_from_json,
    project_to_dict,
    project_to_json,
    save_autosave_file,
    save_project_file,
)


def _sample_pipe(pipe_id: str = "cu_22x1") -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="cu_en12735",
        material_name="Copper EN 12735",
        label="22 x 1.0 mm",
        outer_diameter_m=0.022,
        wall_thickness_m=0.001,
        inner_diameter_m=0.020,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=4_500_000.0,
        incompatible_fluids=("R717",),
    )


def _sample_fitting() -> InstalledFittingSI:
    return InstalledFittingSI(
        fitting=FittingSnapshotSI(
            fitting_id="elbow_90_lr",
            name="90 deg long-radius elbow",
            category="elbows",
            model_type=LossModelType.ZETA,
            parameter_value=0.35,
        ),
        count=2,
    )


def _sample_multizone_project() -> CoolNetProjectSI:
    suction_nodes = (
        ProjectNodeSI(
            node_id="n_comp",
            role=NodeRole.SINK,
            label="Compressor Header",
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(x=10.5, y=20.0),
        ),
        ProjectNodeSI(
            node_id="n_evap",
            role=NodeRole.SOURCE,
            label="Evaporator 1",
            elevation_m=2.5,
            canvas_pos=CanvasPoint2D(x=120.0, y=45.25),
        ),
    )
    suction_edges = (
        ProjectEdgeSI(
            edge_id="e_suction_1",
            source_node_id="n_evap",
            target_node_id="n_comp",
            pipe=_sample_pipe(),
            length_m=18.5,
            elevation_change_m=-2.5,
            fittings=(_sample_fitting(),),
            area_changes=(
                AreaChangeSpecSI(
                    inlet_diameter_m=0.020,
                    outlet_diameter_m=0.026,
                    cone_angle_deg=30.0,
                ),
            ),
            zeta_extra=0.25,
            ambient_heat_w=120.0,
            waypoints=(
                CanvasPoint2D(x=50.0, y=45.25),
                CanvasPoint2D(x=50.0, y=20.0),
            ),
        ),
    )
    suction_criteria = ZoneDesignCriteriaSI(
        zone=PipelineZone.SUCTION,
        max_delta_t_sat_k=1.2,
        min_subcooling_k=None,
        max_velocity_m_s=14.0,
        check_oil_return=True,
        oil_density_kg_m3=960.0,
        wallis_jg_riser=0.85,
        wallis_jg_horizontal=0.55,
        min_oil_velocity_floor_m_s=1.2,
        sat_reference=SaturationReference.DEW,
    )
    suction_calc = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=320_000.0,
        root_thermal=ThermalBoundarySpecSI(superheat_k=8.0),
        leaf_flows=(
            LeafFlowBoundarySI(
                node_id="n_evap",
                nominal_mass_flow_kg_s=0.14,
                min_load_fraction=0.5,
                inlet_enthalpy_j_kg=410_000.0,
            ),
        ),
        leaf_thermal_specs=(
            LeafThermalBoundarySI(
                node_id="n_evap",
                thermal=ThermalBoundarySpecSI(t_k=268.15),
            ),
        ),
        leaf_pressure_limits=(
            LeafPressureLimitSI(node_id="n_evap", pressure_pa=350_000.0),
        ),
        root_check_mass_flow_kg_s=0.14,
        part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
        zone_min_load_fraction=0.5,
        auto_node_area_changes=False,
        pressure_tol_pa=2.5,
        enthalpy_tol_j_kg=5.0,
        max_iterations=80,
        criteria_override=suction_criteria,
        zone_max_delta_t_sat_k=1.5,
    )
    zone_suction = ProjectZoneSI(
        zone_id="z_suction",
        name="MT Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R449A",
        secondary_fluid=None,
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=suction_nodes,
        edges=suction_edges,
        calculation=suction_calc,
    )
    zone_glycol = ProjectZoneSI(
        zone_id="z_glycol",
        name="Glycol Loop",
        zone_type=PipelineZone.SECONDARY_FLUID,
        fluid_name=None,
        secondary_fluid=SecondaryFluidSpecSI(
            carrier=SecondaryFluidType.ETHYLENE_GLYCOL,
            mass_fraction=0.35,
        ),
        archetype_hint=TreeArchetype.DIVERGING,
        nodes=(
            ProjectNodeSI(node_id="g_pump", role=NodeRole.SOURCE, label="Pump"),
            ProjectNodeSI(node_id="g_coil", role=NodeRole.SINK, label="Coil"),
        ),
        edges=(
            ProjectEdgeSI(
                edge_id="e_glycol_1",
                source_node_id="g_pump",
                target_node_id="g_coil",
                pipe=_sample_pipe("pe_32"),
                length_m=12.0,
            ),
        ),
        calculation=ZoneCalculationConfigSI(
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            root_pressure_pa=250_000.0,
        ),
    )
    zone_draft = ProjectZoneSI(
        zone_id="z_draft",
        name="Early Draft Without Edges",
        zone_type=PipelineZone.LIQUID,
        fluid_name="R290",
        nodes=(ProjectNodeSI(node_id="d_recv", role=NodeRole.SOURCE),),
        edges=(),
    )
    return CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="proj-m4-01",
            name="Supermarket Rack A",
            author="Engineer",
            description="Multi-zone refrigeration test project",
            created_at_utc="2026-01-10T08:00:00Z",
            updated_at_utc="2026-01-10T09:30:00Z",
        ),
        preferences=DisplayPreferencesSI(
            p_atm_pa=98_500.0,
            pressure_unit="bar(g)",
            temperature_unit="°C",
        ),
        zones=(zone_suction, zone_glycol, zone_draft),
    )


def test_multizone_file_roundtrip_and_format(tmp_path: Path) -> None:
    project = _sample_multizone_project()
    file_path = tmp_path / "rack_a.coolnet.json"

    saved_path = save_project_file(project, file_path)
    assert saved_path == file_path

    raw_text = file_path.read_text(encoding="utf-8")
    assert raw_text.endswith("\n")
    assert "°C" in raw_text

    parsed = json.loads(raw_text)
    assert parsed["format"] == PROJECT_FORMAT_ID
    assert parsed["schema_version"] == PROJECT_SCHEMA_VERSION
    assert len(parsed["zones"]) == 3
    assert parsed["zones"][0]["calculation"]["criteria_override"]["sat_reference"] == "dew"

    reloaded = load_project_file(file_path)
    assert reloaded == project
    assert reloaded.zones[1].secondary_fluid is not None
    assert reloaded.zones[1].secondary_fluid.carrier is SecondaryFluidType.ETHYLENE_GLYCOL


def test_custom_secondary_fluid_carrier_string_preserved() -> None:
    project = CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="p-sec",
            name="Custom Brine",
            created_at_utc="2026-01-10T08:00:00Z",
            updated_at_utc="2026-01-10T08:00:00Z",
        ),
        zones=(
            ProjectZoneSI(
                zone_id="z_custom",
                name="Potassium Formate Loop",
                zone_type=PipelineZone.SECONDARY_FLUID,
                secondary_fluid=SecondaryFluidSpecSI(
                    carrier="CustomFormate40",
                    mass_fraction=0.40,
                ),
            ),
        ),
    )
    reloaded = project_from_json(project_to_json(project))
    assert reloaded == project
    assert reloaded.zones[0].secondary_fluid is not None
    assert reloaded.zones[0].secondary_fluid.carrier == "CustomFormate40"
    assert type(reloaded.zones[0].secondary_fluid.carrier) is str


def test_migrate_v0_to_v1_without_mutating_input() -> None:
    v1_payload = project_to_dict(_sample_multizone_project())
    v0_payload = copy.deepcopy(v1_payload)
    v0_payload["schema_version"] = 0
    del v0_payload["preferences"]
    for zone in v0_payload["zones"]:
        for node in zone["nodes"]:
            del node["canvas_pos"]
        for edge in zone["edges"]:
            del edge["waypoints"]

    original_snapshot = copy.deepcopy(v0_payload)
    migrated = migrate_project_payload(v0_payload)

    assert v0_payload == original_snapshot
    assert migrated["schema_version"] == 4
    assert migrated["preferences"]["p_atm_pa"] == DisplayPreferencesSI().p_atm_pa
    for zone in migrated["zones"]:
        for node in zone["nodes"]:
            assert "canvas_pos" in node
            assert node["canvas_pos"] is None
        for edge in zone["edges"]:
            assert "waypoints" in edge
            assert edge["waypoints"] == []

    project = project_from_dict(v0_payload)
    assert project.preferences == DisplayPreferencesSI()
    assert project.zones[0].nodes[0].canvas_pos is None
    assert project.zones[0].edges[0].waypoints == ()


@pytest.mark.parametrize("bad_version", [999, -1, MIN_MIGRATABLE_SCHEMA_VERSION - 1])
def test_rejects_unsupported_schema_version(bad_version: int) -> None:
    payload = project_to_dict(_sample_multizone_project())
    payload["schema_version"] = bad_version
    with pytest.raises(UnsupportedSchemaVersionError) as exc_info:
        project_from_dict(payload)
    assert exc_info.value.field_path == "schema_version"


def test_rejects_corrupted_json_and_nan_inf() -> None:
    with pytest.raises(ProjectPersistenceError):
        project_from_json("{not valid json")

    valid_json = project_to_json(_sample_multizone_project())
    nan_json = valid_json.replace("98500.0", "NaN", 1)
    with pytest.raises(ProjectPersistenceError):
        project_from_json(nan_json)

    inf_json = valid_json.replace("98500.0", "Infinity", 1)
    with pytest.raises(ProjectPersistenceError):
        project_from_json(inf_json)


def test_rejects_bad_format_and_missing_required_fields() -> None:
    payload = project_to_dict(_sample_multizone_project())
    payload["format"] = "wrong-format"
    with pytest.raises(ProjectPersistenceError) as exc_fmt:
        project_from_dict(payload)
    assert exc_fmt.value.field_path == "format"

    payload_no_name = project_to_dict(_sample_multizone_project())
    del payload_no_name["metadata"]["name"]
    with pytest.raises(ProjectPersistenceError) as exc_name:
        project_from_dict(payload_no_name)
    assert exc_name.value.field_path == "metadata.name"

    payload_no_len = project_to_dict(_sample_multizone_project())
    del payload_no_len["zones"][0]["edges"][0]["length_m"]
    with pytest.raises(ProjectPersistenceError) as exc_len:
        project_from_dict(payload_no_len)
    assert exc_len.value.field_path == "zones[0].edges[0].length_m"

    payload_no_prefs = project_to_dict(_sample_multizone_project())
    del payload_no_prefs["preferences"]
    with pytest.raises(ProjectPersistenceError) as exc_prefs:
        project_from_dict(payload_no_prefs)
    assert exc_prefs.value.field_path == "preferences"


def test_rejects_bool_in_numeric_fields_with_field_path() -> None:
    base = project_to_dict(_sample_multizone_project())

    p1 = copy.deepcopy(base)
    p1["schema_version"] = True
    with pytest.raises(ProjectPersistenceError) as exc1:
        project_from_dict(p1)
    assert exc1.value.field_path == "schema_version"

    p2 = copy.deepcopy(base)
    p2["preferences"]["p_atm_pa"] = False
    with pytest.raises(ProjectPersistenceError) as exc2:
        project_from_dict(p2)
    assert exc2.value.field_path == "preferences.p_atm_pa"

    p3 = copy.deepcopy(base)
    p3["zones"][0]["edges"][0]["length_m"] = True
    with pytest.raises(ProjectPersistenceError) as exc3:
        project_from_dict(p3)
    assert exc3.value.field_path == "zones[0].edges[0].length_m"

    p4 = copy.deepcopy(base)
    p4["zones"][0]["calculation"]["max_iterations"] = True
    with pytest.raises(ProjectPersistenceError) as exc4:
        project_from_dict(p4)
    assert exc4.value.field_path == "zones[0].calculation.max_iterations"

    p5 = copy.deepcopy(base)
    p5["zones"][0]["edges"][0]["pipe"]["inner_diameter_m"] = True
    with pytest.raises(ProjectPersistenceError) as exc5:
        project_from_dict(p5)
    assert exc5.value.field_path == "zones[0].edges[0].pipe.inner_diameter_m"


def test_atomic_save_preserves_previous_file_and_cleans_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_a = _sample_multizone_project()
    project_b = CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="proj-b",
            name="Updated Project",
            created_at_utc="2026-01-10T08:00:00Z",
            updated_at_utc="2026-01-10T08:00:00Z",
        ),
    )
    target = tmp_path / "plant.coolnet.json"
    save_project_file(project_a, target)
    original_bytes = target.read_bytes()

    def _failing_replace(_src: Path, _dst: Path) -> None:
        raise PermissionError("Simulated OS lock during replace")

    monkeypatch.setattr(os, "replace", _failing_replace)
    with pytest.raises(ProjectPersistenceError):
        save_project_file(project_b, target)

    assert target.read_bytes() == original_bytes
    assert list(tmp_path.glob("*.tmp")) == []

    bad_object: Any = object()
    with pytest.raises(ProjectPersistenceError):
        save_project_file(bad_object, target)

    assert target.read_bytes() == original_bytes
    assert list(tmp_path.glob("*.tmp")) == []


def test_autosave_path_conventions_and_lifecycle(tmp_path: Path) -> None:
    assert get_autosave_path(tmp_path / "foo.coolnet.json") == (
        tmp_path / f"foo{AUTOSAVE_SUFFIX}"
    )
    assert get_autosave_path(tmp_path / "bar.json") == tmp_path / "bar.autosave.json"
    assert get_autosave_path(tmp_path / "plain") == tmp_path / "plain.autosave.json"
    assert get_autosave_path(tmp_path / "notes.txt") == tmp_path / "notes.txt.autosave.json"

    project_main = _sample_multizone_project()
    project_edited = CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="proj-m4-01",
            name="Unsaved Recovery State",
            created_at_utc="2026-01-10T08:00:00Z",
            updated_at_utc="2026-01-10T08:00:00Z",
        ),
    )
    main_path = tmp_path / "system.coolnet.json"
    save_project_file(project_main, main_path)

    assert has_autosave_file(main_path) is False
    assert discard_autosave_file(main_path) is False

    autosave_path = save_autosave_file(project_edited, main_path)
    assert autosave_path == tmp_path / "system.coolnet.autosave.json"
    assert has_autosave_file(main_path) is True
    assert load_project_file(main_path) == project_main
    assert load_autosave_file(main_path) == project_edited

    save_project_file(project_edited, main_path, clear_autosave=True)
    assert has_autosave_file(main_path) is False
    assert load_project_file(main_path) == project_edited

    save_autosave_file(project_main, main_path)
    assert has_autosave_file(main_path) is True
    assert discard_autosave_file(main_path) is True
    assert has_autosave_file(main_path) is False


def _clean_float(min_value: float, max_value: float) -> st.SearchStrategy[float]:
    return st.floats(
        min_value=min_value,
        max_value=max_value,
        allow_nan=False,
        allow_infinity=False,
    ).map(lambda value: 0.0 if value == 0.0 else value)


@st.composite
def _canvas_point_strategy(draw: st.DrawFn) -> CanvasPoint2D:
    return CanvasPoint2D(
        x=draw(_clean_float(-10_000.0, 10_000.0)),
        y=draw(_clean_float(-10_000.0, 10_000.0)),
    )


@st.composite
def _project_zone_strategy(draw: st.DrawFn, zone_idx: int) -> ProjectZoneSI:
    zone_type = draw(st.sampled_from(list(PipelineZone)))
    if zone_type is PipelineZone.SECONDARY_FLUID:
        fluid_name = None
        carrier = draw(
            st.sampled_from(
                [
                    SecondaryFluidType.WATER,
                    SecondaryFluidType.ETHYLENE_GLYCOL,
                    SecondaryFluidType.PROPYLENE_GLYCOL,
                    "CustomBrine",
                ]
            )
        )
        mass_fraction = (
            0.0
            if carrier is SecondaryFluidType.WATER
            else draw(_clean_float(0.10, 0.50))
        )
        secondary_fluid: SecondaryFluidSpecSI | None = SecondaryFluidSpecSI(
            carrier=carrier,
            mass_fraction=mass_fraction,
        )
    else:
        fluid_name = draw(st.sampled_from(["R290", "R449A", "R134a", None]))
        secondary_fluid = None

    node_count = draw(st.integers(min_value=0, max_value=4))
    nodes: list[ProjectNodeSI] = []
    for n_idx in range(node_count):
        if n_idx == 0:
            role = NodeRole.SOURCE
        elif n_idx == node_count - 1:
            role = NodeRole.SINK
        else:
            role = NodeRole.THROUGH
        nodes.append(
            ProjectNodeSI(
                node_id=f"z{zone_idx}_n{n_idx}",
                role=role,
                label=f"Node {n_idx}",
                elevation_m=draw(st.one_of(st.none(), _clean_float(-50.0, 50.0))),
                canvas_pos=draw(st.one_of(st.none(), _canvas_point_strategy())),
                symbol_kind=draw(
                    st.one_of(
                        st.none(),
                        st.sampled_from(
                            ["evaporator", "compressor", "condenser", "tee", "valve"]
                        ),
                    )
                ),
            )
        )

    edges: list[ProjectEdgeSI] = []
    if node_count >= 2 and draw(st.booleans()):
        for e_idx in range(node_count - 1):
            length_m = draw(_clean_float(1.0, 200.0))
            max_dz = min(length_m * 0.9, 20.0)
            elev_delta = draw(st.one_of(st.none(), _clean_float(-max_dz, max_dz)))
            waypoints = tuple(
                draw(st.lists(_canvas_point_strategy(), min_size=0, max_size=3))
            )
            edges.append(
                ProjectEdgeSI(
                    edge_id=f"z{zone_idx}_e{e_idx}",
                    source_node_id=nodes[e_idx].node_id,
                    target_node_id=nodes[e_idx + 1].node_id,
                    pipe=_sample_pipe(f"pipe_{zone_idx}_{e_idx}"),
                    length_m=length_m,
                    elevation_change_m=elev_delta,
                    fittings=(_sample_fitting(),) if draw(st.booleans()) else (),
                    area_changes=(
                        (
                            AreaChangeSpecSI(
                                inlet_diameter_m=0.020,
                                outlet_diameter_m=0.026,
                                cone_angle_deg=draw(_clean_float(15.0, 180.0)),
                            ),
                        )
                        if draw(st.booleans())
                        else ()
                    ),
                    zeta_extra=draw(_clean_float(0.0, 15.0)),
                    ambient_heat_w=draw(_clean_float(-500.0, 500.0)),
                    waypoints=waypoints,
                    label_offset=draw(st.one_of(st.none(), _canvas_point_strategy())),
                )
            )

    criteria_override: ZoneDesignCriteriaSI | None = None
    if draw(st.booleans()):
        criteria_override = ZoneDesignCriteriaSI(
            zone=zone_type,
            max_delta_t_sat_k=draw(st.one_of(st.none(), _clean_float(0.5, 5.0))),
            min_subcooling_k=draw(st.one_of(st.none(), _clean_float(0.5, 10.0))),
            max_velocity_m_s=draw(_clean_float(1.0, 30.0)),
            check_oil_return=draw(st.booleans()),
            oil_density_kg_m3=draw(_clean_float(800.0, 1100.0)),
            wallis_jg_riser=draw(_clean_float(0.4, 1.2)),
            wallis_jg_horizontal=draw(_clean_float(0.3, 1.0)),
            min_oil_velocity_floor_m_s=draw(_clean_float(0.5, 4.0)),
            sat_reference=draw(
                st.one_of(st.none(), st.sampled_from(list(SaturationReference)))
            ),
        )

    calc = ZoneCalculationConfigSI(
        pressure_mode=draw(st.sampled_from(list(NetworkPressureMode))),
        root_pressure_pa=draw(st.one_of(st.none(), _clean_float(100_000.0, 4_000_000.0))),
        root_thermal=(
            ThermalBoundarySpecSI(t_k=draw(_clean_float(240.0, 340.0)))
            if draw(st.booleans())
            else None
        ),
        part_load_mode=draw(st.sampled_from(list(PartLoadMode))),
        zone_min_load_fraction=draw(_clean_float(0.2, 1.0)),
        auto_node_area_changes=draw(st.booleans()),
        pressure_tol_pa=draw(_clean_float(0.5, 50.0)),
        enthalpy_tol_j_kg=draw(_clean_float(0.5, 50.0)),
        max_iterations=draw(st.integers(min_value=5, max_value=200)),
        criteria_override=criteria_override,
        zone_max_delta_t_sat_k=draw(st.one_of(st.none(), _clean_float(0.5, 5.0))),
    )

    return ProjectZoneSI(
        zone_id=f"zone_{zone_idx}",
        name=f"Zone {zone_idx}",
        zone_type=zone_type,
        fluid_name=fluid_name,
        secondary_fluid=secondary_fluid,
        archetype_hint=draw(st.one_of(st.none(), st.sampled_from(list(TreeArchetype)))),
        nodes=tuple(nodes),
        edges=tuple(edges),
        calculation=calc,
    )


@st.composite
def _project_strategy(draw: st.DrawFn) -> CoolNetProjectSI:
    zone_count = draw(st.integers(min_value=0, max_value=3))
    zones = tuple(draw(_project_zone_strategy(idx)) for idx in range(zone_count))
    prefs = DisplayPreferencesSI(
        p_atm_pa=draw(_clean_float(80_000.0, 110_000.0)),
        pressure_unit=draw(st.sampled_from(["bar(a)", "bar(g)", "kPa", "Pa"])),
        pressure_drop_unit=draw(st.sampled_from(["kPa", "Pa"])),
        temperature_unit=draw(st.sampled_from(["°C", "K"])),
        temp_delta_unit="K",
        length_unit=draw(st.sampled_from(["m", "mm"])),
        diameter_unit=draw(st.sampled_from(["mm", "m"])),
        mass_flow_unit=draw(st.sampled_from(["kg/h", "kg/s"])),
        power_unit=draw(st.sampled_from(["kW", "W"])),
    )
    # [PERF] Replaced repeated per-draw regex compilation in st.from_regex with a
    # pre-built module-level character strategy generating the exact same proj-[a-z0-9]{2,8}
    # domain. This eliminates regex parser overhead across all 100 Hypothesis examples
    # without changing max_examples=50 or narrowing any generated values.
    meta = ProjectMetadataSI(
        project_id=draw(_PROJECT_ID_STRATEGY),
        name=draw(st.sampled_from(["Rack A", "MT Suction", "Glycol Loop", "CO2 Plant"])),
        author=draw(st.sampled_from(["", "Alice", "Bob"])),
        description=draw(st.sampled_from(["", "Line sizing", "Rack upgrade"])),
        created_at_utc="2026-01-10T08:00:00Z",
        updated_at_utc="2026-01-10T08:00:00Z",
    )
    return CoolNetProjectSI(metadata=meta, preferences=prefs, zones=zones)


_PROJECT_ID_STRATEGY = st.text(
    alphabet="abcdefghijklmnopqrstuvwxyz0123456789",
    min_size=2,
    max_size=8,
).map(lambda suffix: f"proj-{suffix}")


@settings(max_examples=50, deadline=None)
@given(project=_project_strategy())
def test_hypothesis_lossless_json_roundtrip(project: CoolNetProjectSI) -> None:
    encoded = project_to_json(project)
    decoded = project_from_json(encoded)
    assert decoded == project


@settings(max_examples=50, deadline=None)
@given(project=_project_strategy())
def test_hypothesis_deterministic_json_serialization(project: CoolNetProjectSI) -> None:
    first_json = project_to_json(project)
    second_json = project_to_json(project_from_json(first_json))
    assert second_json == first_json


def _build_ui_metadata_sample_project() -> CoolNetProjectSI:
    n_src = ProjectNodeSI(
        node_id="N1",
        role=NodeRole.SOURCE,
        label="Evap 1",
        canvas_pos=CanvasPoint2D(x=10.0, y=20.0),
        symbol_kind="evaporator",
    )
    n_mid = ProjectNodeSI(
        node_id="N2",
        role=NodeRole.THROUGH,
        label="Inline valve",
        canvas_pos=CanvasPoint2D(x=110.0, y=20.0),
        symbol_kind="valve",
    )
    n_snk = ProjectNodeSI(
        node_id="N3",
        role=NodeRole.SINK,
        label="Compressor",
    )
    e1 = ProjectEdgeSI(
        edge_id="E1",
        source_node_id="N1",
        target_node_id="N2",
        pipe=_sample_pipe("cu_22"),
        length_m=6.0,
        label_offset=CanvasPoint2D(x=24.5, y=-18.25),
    )
    e2 = ProjectEdgeSI(
        edge_id="E2",
        source_node_id="N2",
        target_node_id="N3",
        pipe=_sample_pipe("cu_22"),
        length_m=4.0,
    )
    zone = ProjectZoneSI(
        zone_id="Z1",
        name="Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R449A",
        nodes=(n_src, n_mid, n_snk),
        edges=(e1, e2),
    )
    meta = ProjectMetadataSI(
        project_id="proj-ui-meta",
        name="UI Metadata Test",
        created_at_utc="2026-01-10T08:00:00Z",
        updated_at_utc="2026-01-10T08:00:00Z",
    )
    return CoolNetProjectSI(metadata=meta, zones=(zone,))


def test_ui_layout_metadata_roundtrip_and_legacy_v1_compat(tmp_path: Path) -> None:
    project = _build_ui_metadata_sample_project()
    payload = project_to_dict(project)
    assert payload["schema_version"] == 4
    assert payload["zones"][0]["nodes"][0]["symbol_kind"] == "evaporator"
    assert payload["zones"][0]["nodes"][1]["symbol_kind"] == "valve"
    assert payload["zones"][0]["nodes"][2]["symbol_kind"] is None
    assert payload["zones"][0]["edges"][0]["label_offset"] == {"x": 24.5, "y": -18.25}
    assert payload["zones"][0]["edges"][1]["label_offset"] is None

    file_path = tmp_path / "ui_meta.coolnet.json"
    save_project_file(project, file_path)
    reloaded = load_project_file(file_path)
    assert reloaded == project

    legacy_payload = copy.deepcopy(payload)
    for node_dict in legacy_payload["zones"][0]["nodes"]:
        node_dict.pop("symbol_kind", None)
    for edge_dict in legacy_payload["zones"][0]["edges"]:
        edge_dict.pop("label_offset", None)

    legacy_loaded = project_from_json(json.dumps(legacy_payload))
    z_legacy = legacy_loaded.zones[0]
    assert all(n.symbol_kind is None for n in z_legacy.nodes)
    assert all(e.label_offset is None for e in z_legacy.edges)


def test_malformed_symbol_kind_and_label_offset_validation() -> None:
    base_payload = project_to_dict(_build_ui_metadata_sample_project())

    for bad_offset in (
        "10,20",
        [10.0, 20.0],
        {"x": 10.0},
        {"x": "bad", "y": 5.0},
        {"x": True, "y": 5.0},
        {"x": float("inf"), "y": 5.0},
    ):
        broken = copy.deepcopy(base_payload)
        broken["zones"][0]["edges"][0]["label_offset"] = bad_offset
        with pytest.raises(ProjectPersistenceError) as exc_info:
            project_from_dict(broken)
        assert exc_info.value.field_path is not None
        assert exc_info.value.field_path.startswith("zones[0].edges[0].label_offset")

    for bad_symbol in (123, "", "   "):
        broken_sym = copy.deepcopy(base_payload)
        broken_sym["zones"][0]["nodes"][0]["symbol_kind"] = bad_symbol
        with pytest.raises(ProjectPersistenceError) as sym_exc:
            project_from_dict(broken_sym)
        assert sym_exc.value.field_path == "zones[0].nodes[0].symbol_kind"

    with pytest.raises(ProjectModelError):
        ProjectNodeSI(node_id="BAD", role=NodeRole.SOURCE, symbol_kind="   ")

    with pytest.raises(ProjectModelError):
        ProjectEdgeSI(
            edge_id="BAD_E",
            source_node_id="N1",
            target_node_id="N2",
            pipe=_sample_pipe("cu_22"),
            length_m=2.0,
            label_offset="invalid",  # type: ignore[arg-type]
        )

    valid_zone = _build_ui_metadata_sample_project().zones[0]
    mut_node = copy.copy(valid_zone.nodes[0])
    object.__setattr__(mut_node, "symbol_kind", "  ")
    mut_zone = copy.copy(valid_zone)
    object.__setattr__(mut_zone, "nodes", (mut_node, *valid_zone.nodes[1:]))
    with pytest.raises(ProjectModelError):
        validate_zone_document_si(mut_zone)