from __future__ import annotations

import copy
import json
import warnings
from dataclasses import replace

import pytest

from coolnet.core.cycle_balance import CycleMode
from coolnet.project.models import (
    PROJECT_FORMAT_ID,
    PROJECT_SCHEMA_VERSION,
    CircuitEvaporatorLinkSI,
    CoupledCircuitSI,
    ProjectUnderlaySI,
)
from coolnet.project.persistence import (
    ProjectPersistenceError,
    UnsupportedSchemaVersionError,
    migrate_project_payload,
    project_from_dict,
    project_from_json,
    project_to_dict,
    project_to_json,
)
from coolnet.project.runner import ZoneRunStatus, evaluate_project_zone_si
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si


def _sample_single_zone_with_underlay_and_heat():
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    underlay = ProjectUnderlaySI(
        image_path="C:/coolnet_test/floorplan_v4.png",
        image_width_px=1600,
        image_height_px=900,
    )
    edge0 = replace(project.zones[0].edges[0], ambient_heat_w=125.0)
    zone0 = replace(
        project.zones[0],
        underlay=underlay,
        edges=(edge0, *project.zones[0].edges[1:]),
    )
    return replace(project, zones=(zone0,))


@pytest.mark.parametrize("legacy_version", [0, 1, 2, 3])
def test_silent_migration_v0_to_v3_into_v4(legacy_version: int) -> None:
    base = _sample_single_zone_with_underlay_and_heat()
    payload = project_to_dict(base)
    payload["schema_version"] = legacy_version
    payload.pop("circuits", None)
    if legacy_version == 0:
        payload.pop("preferences", None)
    snapshot = copy.deepcopy(payload)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        migrated = migrate_project_payload(payload)
        restored = project_from_dict(payload)

    assert caught == []
    assert payload == snapshot
    assert migrated["schema_version"] == 4
    assert migrated["circuits"] == []
    assert restored.circuits == ()
    assert restored.zones[0].underlay == base.zones[0].underlay
    assert restored.zones[0].edges[0].ambient_heat_w == pytest.approx(125.0)
    assert [n.canvas_pos for n in restored.zones[0].nodes] == [
        n.canvas_pos for n in base.zones[0].nodes
    ]
    assert [e.waypoints for e in restored.zones[0].edges] == [
        e.waypoints for e in base.zones[0].edges
    ]


def test_full_v4_json_roundtrip_with_coupled_circuit_and_engineering() -> None:
    assert PROJECT_FORMAT_ID == "coolnet-project"
    assert PROJECT_SCHEMA_VERSION == 4

    base_project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    suc_zone = base_project.get_zone("Z-SUCTION")
    assert suc_zone.engineering is not None
    updated_suc_eng = replace(
        suc_zone.engineering,
        source_available_dp_pa=180_000.0,
        min_balancing_valve_dp_pa=12_000.0,
        min_expansion_dp_pa=250_000.0,
    )
    evap1 = suc_zone.get_node("EVAP-1")
    assert evap1.engineering is not None and evap1.engineering.evaporator is not None
    updated_evap1 = replace(
        evap1,
        engineering=replace(
            evap1.engineering,
            evaporator=replace(evap1.engineering.evaporator, distributor_dp_pa=65_000.0),
        ),
    )
    updated_suc_zone = replace(
        suc_zone,
        engineering=updated_suc_eng,
        nodes=tuple(updated_evap1 if n.node_id == "EVAP-1" else n for n in suc_zone.nodes),
    )
    project = replace(
        base_project,
        zones=tuple(
            updated_suc_zone if z.zone_id == "Z-SUCTION" else z for z in base_project.zones
        ),
    )
    raw_json = project_to_json(project)
    parsed = json.loads(raw_json)
    assert parsed["schema_version"] == 4
    assert len(parsed["circuits"]) == 1
    assert set(parsed["circuits"][0].keys()) == {
        "circuit_id",
        "name",
        "fluid_name",
        "liquid_zone_id",
        "suction_zone_id",
        "discharge_zone_id",
        "evaporator_links",
    }
    assert set(parsed["circuits"][0]["evaporator_links"][0].keys()) == {
        "evaporator_key",
        "liquid_node_id",
        "suction_node_id",
    }

    restored = project_from_json(raw_json)
    assert restored == project
    assert restored.circuits == (
        CoupledCircuitSI(
            circuit_id="CIRC-DX-1",
            name="DX Coupled Circuit (R448A)",
            fluid_name="R448A",
            liquid_zone_id="Z-LIQUID",
            suction_zone_id="Z-SUCTION",
            discharge_zone_id="Z-DISCHARGE",
            evaporator_links=(
                CircuitEvaporatorLinkSI("EVAP-1", "TXV-1", "EVAP-1"),
                CircuitEvaporatorLinkSI("EVAP-2", "TXV-2", "EVAP-2"),
            ),
        ),
    )
    restored_suc = restored.get_zone("Z-SUCTION")
    assert restored_suc.engineering is not None
    assert restored_suc.engineering.source_available_dp_pa == pytest.approx(180_000.0)
    assert restored_suc.engineering.min_balancing_valve_dp_pa == pytest.approx(12_000.0)
    assert restored_suc.engineering.min_expansion_dp_pa == pytest.approx(250_000.0)
    suc_evap1 = restored_suc.get_node("EVAP-1")
    assert suc_evap1.engineering is not None
    assert suc_evap1.engineering.evaporator is not None
    assert suc_evap1.engineering.evaporator.evaporator_key == "EVAP-1"
    assert suc_evap1.engineering.evaporator.distributor_dp_pa == pytest.approx(65_000.0)


def test_rejects_future_schema_v5_and_malformed_circuits() -> None:
    payload = project_to_dict(
        create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    )

    future = copy.deepcopy(payload)
    future["schema_version"] = 5
    with pytest.raises(UnsupportedSchemaVersionError) as exc_v5:
        project_from_dict(future)
    assert exc_v5.value.field_path == "schema_version"

    bad_circuits = copy.deepcopy(payload)
    bad_circuits["circuits"] = "not-a-list"
    with pytest.raises(ProjectPersistenceError) as exc_list:
        project_from_dict(bad_circuits)
    assert exc_list.value.field_path == "circuits"

    bad_link = copy.deepcopy(payload)
    del bad_link["circuits"][0]["evaporator_links"][0]["evaporator_key"]
    with pytest.raises(ProjectPersistenceError) as exc_link:
        project_from_dict(bad_link)
    assert exc_link.value.field_path == "circuits[0].evaporator_links[0].evaporator_key"


@pytest.mark.parametrize("disabled_fluid", ["R744", "CO2", "R717", "NH3"])
def test_rejects_v3_payload_with_phase2_disabled_fluid(disabled_fluid: str) -> None:
    payload = project_to_dict(
        create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    )
    payload["schema_version"] = 3
    payload.pop("circuits", None)
    payload["zones"][0]["fluid_name"] = disabled_fluid

    with pytest.raises(ProjectPersistenceError):
        project_from_dict(payload)


def test_rejects_v3_payload_with_transcritical_gas_cooler_or_cycle_mode() -> None:
    base = project_to_dict(
        create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    )
    base["schema_version"] = 3
    base.pop("circuits", None)

    gas_cooler_payload = copy.deepcopy(base)
    cond_node = gas_cooler_payload["zones"][1]["nodes"][1]
    cond_node["engineering"]["condenser"]["is_transcritical_gas_cooler"] = True
    with pytest.raises(ProjectPersistenceError):
        project_from_json(json.dumps(gas_cooler_payload))

    cycle_mode_payload = copy.deepcopy(base)
    evap_node = cycle_mode_payload["zones"][0]["nodes"][0]
    evap_node["engineering"]["evaporator"]["cycle_mode"] = CycleMode.TRANSCRITICAL_DX.value
    with pytest.raises(ProjectPersistenceError):
        project_from_json(json.dumps(cycle_mode_payload))


def test_dx_three_zone_template_r448a_solves_all_zones_cleanly() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    assert [z.zone_id for z in project.zones] == ["Z-SUCTION", "Z-DISCHARGE", "Z-LIQUID"]
    assert all(z.fluid_name == "R448A" for z in project.zones)
    assert len(project.circuits) == 1
    assert project.circuits[0].fluid_name == "R448A"

    for zone in project.zones:
        report = evaluate_project_zone_si(zone)
        assert report.status is ZoneRunStatus.SOLVED, f"{zone.zone_id}: {report.issues}"
        assert report.solution is not None
        assert report.diagnostics is not None