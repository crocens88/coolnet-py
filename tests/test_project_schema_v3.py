from __future__ import annotations

import copy
import json
import warnings
from dataclasses import replace
from typing import Any

import pytest

from coolnet.project.models import (
    PROJECT_FORMAT_ID,
    PROJECT_SCHEMA_VERSION,
    ProjectUnderlaySI,
)
from coolnet.project.persistence import (
    MIN_MIGRATABLE_SCHEMA_VERSION,
    ProjectPersistenceError,
    UnsupportedSchemaVersionError,
    migrate_project_payload,
    project_from_dict,
    project_from_json,
    project_to_dict,
    project_to_json,
)
from coolnet.project.templates import (
    ProjectTemplateId,
    create_project_from_template_si,
    list_factory_templates,
)

LEGACY_V2_ZONE_KEYS: dict[str, Any] = {
    "ambient_temp_k": 298.15,
    "ambient_rh": 0.60,
    "ambient_air_velocity_m_s": 0.5,
    "dew_point_margin_k": 2.0,
    "room_volume_m3": 120.0,
    "access_category": "general_a",
    "location_class": "class_ii",
    "equipment_extra_charge_kg": 1.5,
    "is_hermetic": False,
    "has_leak_detection": True,
    "has_additional_safety_measures": False,
}

LEGACY_V2_EDGE_KEYS: dict[str, Any] = {
    "heat_gain_mode": "insulation_model",
    "insulation_preset_id": "elastomeric_foam",
    "insulation_thickness_m": 0.025,
    "insulation_conductivity_w_m_k": 0.036,
    "ambient_temp_k_override": 305.15,
    "ambient_rh_override": 0.70,
    "air_velocity_m_s_override": 1.0,
}


def _sample_populated_project():
    for template_id in ProjectTemplateId:
        project = create_project_from_template_si(template_id)
        if project.zones and project.zones[0].edges:
            return project
    raise AssertionError("No factory template with zones and edges found")


def _sample_v3_dict() -> dict[str, Any]:
    return project_to_dict(_sample_populated_project())


def test_schema_version_constants() -> None:
    assert PROJECT_FORMAT_ID == "coolnet-project"
    assert PROJECT_SCHEMA_VERSION == 3
    assert MIN_MIGRATABLE_SCHEMA_VERSION == 0


@pytest.mark.parametrize("legacy_version", [0, 1])
def test_silent_migration_from_v0_and_v1_to_v3(legacy_version: int) -> None:
    payload = _sample_v3_dict()
    payload["schema_version"] = legacy_version
    if legacy_version == 0:
        payload.pop("preferences", None)
        for zone in payload["zones"]:
            for node in zone["nodes"]:
                node.pop("canvas_pos", None)
            for edge in zone["edges"]:
                edge.pop("waypoints", None)
    for zone in payload["zones"]:
        zone["engineering"] = {**(zone.get("engineering") or {}), **LEGACY_V2_ZONE_KEYS}
        for edge in zone["edges"]:
            edge["engineering"] = {**(edge.get("engineering") or {}), **LEGACY_V2_EDGE_KEYS}

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        migrated = migrate_project_payload(payload)
        project = project_from_dict(payload)

    assert caught == []
    assert migrated["schema_version"] == 3
    for zone in migrated["zones"]:
        assert not (set(zone.get("engineering") or {}) & set(LEGACY_V2_ZONE_KEYS))
        for edge in zone["edges"]:
            assert not (set(edge.get("engineering") or {}) & set(LEGACY_V2_EDGE_KEYS))
    reserialized = project_to_dict(project)
    assert reserialized["schema_version"] == 3
    for zone in reserialized["zones"]:
        assert not (set(zone.get("engineering") or {}) & set(LEGACY_V2_ZONE_KEYS))
        for edge in zone["edges"]:
            assert not (set(edge.get("engineering") or {}) & set(LEGACY_V2_EDGE_KEYS))


def test_silent_migration_from_full_v2_preserves_physics_and_missing_underlay() -> None:
    base_project = _sample_populated_project()
    missing_path = "C:/nonexistent_coolnet_dir/missing_floorplan.pdf"
    underlay = ProjectUnderlaySI(
        image_path=missing_path,
        image_width_px=1920,
        image_height_px=1080,
    )
    first_zone = replace(base_project.zones[0], underlay=underlay)
    project_with_underlay = replace(
        base_project,
        zones=(first_zone, *base_project.zones[1:]),
    )

    v2_payload = project_to_dict(project_with_underlay)
    v2_payload["schema_version"] = 2
    zone0 = v2_payload["zones"][0]
    zone0["engineering"] = {
        **(zone0.get("engineering") or {}),
        "simultaneity_factor": 0.85,
        **LEGACY_V2_ZONE_KEYS,
    }
    zone0["edges"][0]["ambient_heat_w"] = 142.5
    zone0["edges"][0]["engineering"] = {
        **(zone0["edges"][0].get("engineering") or {}),
        "lock_diameter": True,
        **LEGACY_V2_EDGE_KEYS,
    }
    if len(zone0["edges"]) > 1:
        zone0["edges"][1].pop("ambient_heat_w", None)
        zone0["edges"][1]["engineering"] = {
            **(zone0["edges"][1].get("engineering") or {}),
            **LEGACY_V2_EDGE_KEYS,
        }

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        restored = project_from_json(json.dumps(v2_payload))

    assert caught == []
    restored_zone0 = restored.zones[0]
    assert restored_zone0.engineering.simultaneity_factor == pytest.approx(0.85)
    assert restored_zone0.underlay is not None
    assert restored_zone0.underlay.image_path == missing_path
    assert restored_zone0.edges[0].ambient_heat_w == pytest.approx(142.5)
    assert restored_zone0.edges[0].engineering.lock_diameter is True
    if len(restored_zone0.edges) > 1:
        assert restored_zone0.edges[1].ambient_heat_w == pytest.approx(0.0)

    clean_v3 = json.loads(project_to_json(restored))
    assert clean_v3["schema_version"] == 3
    assert not (set(clean_v3["zones"][0].get("engineering") or {}) & set(LEGACY_V2_ZONE_KEYS))
    for edge in clean_v3["zones"][0]["edges"]:
        assert not (set(edge.get("engineering") or {}) & set(LEGACY_V2_EDGE_KEYS))


def test_native_v3_keeps_strict_validation() -> None:
    payload_zone = _sample_v3_dict()
    payload_zone["zones"][0]["engineering"] = {
        **(payload_zone["zones"][0].get("engineering") or {}),
        "simultaneity_factor": -0.5,
    }
    with pytest.raises(ProjectPersistenceError):
        project_from_dict(payload_zone)

    payload_edge = _sample_v3_dict()
    payload_edge["zones"][0]["edges"][0]["engineering"] = {
        **(payload_edge["zones"][0]["edges"][0].get("engineering") or {}),
        "lock_diameter": "invalid-bool",
    }
    with pytest.raises(ProjectPersistenceError):
        project_from_dict(payload_edge)

    payload_heat = _sample_v3_dict()
    payload_heat["zones"][0]["edges"][0]["ambient_heat_w"] = "not-a-float"
    with pytest.raises(ProjectPersistenceError):
        project_from_dict(payload_heat)


def test_rejects_unsupported_version_and_invalid_format_or_json() -> None:
    base = _sample_v3_dict()

    future = copy.deepcopy(base)
    future["schema_version"] = 4
    with pytest.raises(UnsupportedSchemaVersionError):
        migrate_project_payload(future)

    negative = copy.deepcopy(base)
    negative["schema_version"] = -1
    with pytest.raises(UnsupportedSchemaVersionError):
        migrate_project_payload(negative)

    foreign = copy.deepcopy(base)
    foreign["format"] = "foreign-project"
    with pytest.raises(ProjectPersistenceError):
        migrate_project_payload(foreign)

    with pytest.raises(ProjectPersistenceError):
        project_from_json("{invalid json")


def test_all_factory_templates_roundtrip_v3() -> None:
    templates = list_factory_templates()
    assert len(templates) == len(ProjectTemplateId)

    for template_id in ProjectTemplateId:
        project = create_project_from_template_si(template_id)
        raw_json = project_to_json(project)
        parsed = json.loads(raw_json)
        assert parsed["format"] == PROJECT_FORMAT_ID
        assert parsed["schema_version"] == 3
        restored = project_from_json(raw_json)
        assert project_to_dict(restored) == parsed