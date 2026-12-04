"""Unit and property-based tests for factory project templates."""

# Patch note: updated attribute assertions to match models.py and network_balance.py
# (source_node_id/target_node_id, zone_type, archetype_hint, calculation, preferences,
# created_at_utc/updated_at_utc, nominal_mass_flow_kg_s).

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import TreeArchetype
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.models import CanvasPoint2D, CoolNetProjectSI
from coolnet.project.templates import (
    ProjectTemplateId,
    ProjectTemplateInfo,
    create_project_from_template_si,
    export_project_as_template_si,
    list_factory_templates,
)


def test_list_factory_templates_returns_five_expected_entries() -> None:
    templates = list_factory_templates()
    assert len(templates) == 5
    assert all(isinstance(item, ProjectTemplateInfo) for item in templates)
    assert [(item.template_id, item.zone_count) for item in templates] == [
        (ProjectTemplateId.EMPTY, 0),
        (ProjectTemplateId.DX_SUCTION_BRANCHED, 1),
        (ProjectTemplateId.DX_LIQUID_BRANCHED, 1),
        (ProjectTemplateId.DX_THREE_ZONE_SYSTEM, 3),
        (ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, 1),
    ]


@pytest.mark.parametrize(
    ("template_id", "expected_zones"),
    [
        (ProjectTemplateId.EMPTY, 0),
        (ProjectTemplateId.DX_SUCTION_BRANCHED, 1),
        (ProjectTemplateId.DX_LIQUID_BRANCHED, 1),
        (ProjectTemplateId.DX_THREE_ZONE_SYSTEM, 3),
        (ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, 1),
    ],
)
def test_create_project_accepts_enum_and_str(
    template_id: ProjectTemplateId,
    expected_zones: int,
) -> None:
    from_enum = create_project_from_template_si(template_id)
    from_str = create_project_from_template_si(template_id.value)

    assert isinstance(from_enum, CoolNetProjectSI)
    assert isinstance(from_str, CoolNetProjectSI)
    assert len(from_enum.zones) == expected_zones
    assert len(from_str.zones) == expected_zones
    assert from_enum.zones == from_str.zones


def test_create_project_unknown_template_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Unknown project template_id"):
        create_project_from_template_si("nonexistent_template")


@pytest.mark.parametrize(
    "template_id",
    [
        ProjectTemplateId.DX_SUCTION_BRANCHED,
        ProjectTemplateId.DX_LIQUID_BRANCHED,
        ProjectTemplateId.DX_THREE_ZONE_SYSTEM,
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED,
    ],
)
def test_non_empty_templates_have_valid_geometry_snapshots_and_boundaries(
    template_id: ProjectTemplateId,
) -> None:
    repo = CatalogRepository()
    project = create_project_from_template_si(template_id, repo=repo)
    assert len(project.zones) >= 1

    for zone in project.zones:
        node_ids = {node.node_id for node in zone.nodes}
        assert len(node_ids) == len(zone.nodes)
        for node in zone.nodes:
            assert isinstance(node.canvas_pos, CanvasPoint2D)

        for edge in zone.edges:
            assert edge.source_node_id in node_ids
            assert edge.target_node_id in node_ids
            assert isinstance(edge.pipe, PipeSnapshotSI)
            assert edge.length_m > 0.0
            assert len(edge.fittings) >= 1

        assert len(zone.calculation.leaf_flows) >= 1
        for flow in zone.calculation.leaf_flows:
            assert flow.node_id in node_ids
            assert flow.nominal_mass_flow_kg_s > 0.0


def test_dx_three_zone_system_contains_suction_discharge_liquid() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    zones = project.zones
    assert [zone.zone_id for zone in zones] == ["Z-SUCTION", "Z-DISCHARGE", "Z-LIQUID"]
    assert [zone.zone_type for zone in zones] == [
        PipelineZone.SUCTION,
        PipelineZone.DISCHARGE,
        PipelineZone.LIQUID,
    ]
    assert [zone.archetype_hint for zone in zones] == [
        TreeArchetype.CONVERGING,
        TreeArchetype.DIVERGING,
        TreeArchetype.DIVERGING,
    ]
    assert all(zone.fluid_name == "R448A" for zone in zones)
    assert len(project.circuits) == 1
    assert project.circuits[0].circuit_id == "CIRC-DX-1"


def test_consecutive_calls_generate_unique_ids_with_identical_zones() -> None:
    first = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    second = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)

    assert first.metadata.project_id != second.metadata.project_id
    assert first.zones == second.zones


def test_export_project_as_template_preserves_zones_and_preferences_with_new_id() -> None:
    source = create_project_from_template_si(
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED,
        name="Source Plant",
        author="Engineer A",
        now_utc="2026-01-01T00:00:00Z",
    )
    exported = export_project_as_template_si(
        source,
        name="Reusable Glycol Template",
        author="Engineer B",
        now_utc="2026-02-01T12:00:00Z",
    )

    assert exported.zones == source.zones
    assert exported.preferences == source.preferences
    assert exported.metadata.project_id != source.metadata.project_id
    assert exported.metadata.name == "Reusable Glycol Template"
    assert exported.metadata.author == "Engineer B"
    assert exported.metadata.created_at_utc == "2026-02-01T12:00:00Z"
    assert exported.metadata.updated_at_utc == "2026-02-01T12:00:00Z"


# [PERF] Cached a single read-only CatalogRepository instance and zone-count lookup
# table outside the Hypothesis loop so CatalogRepository is not rebuilt 25 times.
# Both max_examples=25 and all generated input domains remain strictly unchanged.
_SHARED_REPO = CatalogRepository()
_EXPECTED_ZONE_COUNTS = {
    info.template_id: info.zone_count for info in list_factory_templates()
}
_SAFE_TEXT = st.text(
    alphabet=st.characters(min_codepoint=32, max_codepoint=126),
    min_size=1,
    max_size=40,
).filter(lambda value: value.strip() != "")


@settings(max_examples=25, deadline=None)
@given(
    template_id=st.sampled_from(list(ProjectTemplateId)),
    name=_SAFE_TEXT,
    author=_SAFE_TEXT,
)
def test_property_create_and_export_preserve_zones_and_rotate_id(
    template_id: ProjectTemplateId,
    name: str,
    author: str,
) -> None:
    expected_zone_count = _EXPECTED_ZONE_COUNTS[template_id]

    project = create_project_from_template_si(
        template_id, name=name, author=author, repo=_SHARED_REPO
    )
    assert isinstance(project, CoolNetProjectSI)
    assert len(project.zones) == expected_zone_count

    exported = export_project_as_template_si(project, name=name, author=author)
    assert isinstance(exported, CoolNetProjectSI)
    assert exported.zones == project.zones
    assert exported.preferences == project.preferences
    assert exported.metadata.project_id != project.metadata.project_id