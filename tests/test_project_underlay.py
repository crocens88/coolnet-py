from __future__ import annotations

import math
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.models import (
    PROJECT_SCHEMA_VERSION,
    CanvasPoint2D,
    CoolNetProjectSI,
    ProjectMetadataSI,
    ProjectModelError,
    ProjectUnderlaySI,
    ProjectZoneSI,
    has_same_content,
    validate_project_underlay_si,
    validate_zone_document_si,
)
from coolnet.project.persistence import (
    ProjectPersistenceError,
    project_from_dict,
    project_from_json,
    project_to_dict,
    project_to_json,
)
from coolnet.ui.calc_coordinator import zone_physics_signature

_ZONE_TYPES = tuple(PipelineZone)
_ZT_A = _ZONE_TYPES[0]
_ZT_B = _ZONE_TYPES[1 if len(_ZONE_TYPES) > 1 else 0]


def _make_project_with_zones(*zones: ProjectZoneSI) -> CoolNetProjectSI:
    meta = ProjectMetadataSI(
        project_id="00000000-0000-4000-8000-000000000001",
        name="Underlay Test Project",
        author="Tester",
        description="",
        created_at_utc="2026-11-30T12:00:00+00:00",
        updated_at_utc="2026-11-30T12:00:00+00:00",
    )
    return CoolNetProjectSI(metadata=meta, zones=tuple(zones))


def _sample_underlay() -> ProjectUnderlaySI:
    return ProjectUnderlaySI(
        image_path="plans/ground_floor.png",
        image_width_px=2400,
        image_height_px=1600,
        origin_world=CanvasPoint2D(-120.5, 45.25),
        world_units_per_image_px=0.5,
        meters_per_world_unit=0.02,
        opacity=0.65,
        visible=True,
        locked=False,
    )


def test_schema_version_stays_v2() -> None:
    assert PROJECT_SCHEMA_VERSION == 2


def test_valid_project_underlay_defaults_and_custom() -> None:
    default_u = ProjectUnderlaySI(
        image_path="bg.png",
        image_width_px=800,
        image_height_px=600,
    )
    validate_project_underlay_si(default_u)
    assert default_u.origin_world == CanvasPoint2D(0.0, 0.0)
    assert default_u.world_units_per_image_px == 1.0
    assert default_u.meters_per_world_unit is None
    assert default_u.opacity == 0.55
    assert default_u.visible is True
    assert default_u.locked is True
    assert default_u.pdf_page_index == 0
    assert default_u.pdf_render_dpi == 150.0

    custom_u = _sample_underlay()
    validate_project_underlay_si(custom_u)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"image_path": ""},
        {"image_path": "   "},
        {"image_width_px": 0},
        {"image_width_px": -10},
        {"image_width_px": True},
        {"image_height_px": 0},
        {"image_height_px": -1},
        {"image_height_px": False},
        {"origin_world": "not_a_point"},
        {"world_units_per_image_px": 0.0},
        {"world_units_per_image_px": -0.5},
        {"world_units_per_image_px": math.nan},
        {"world_units_per_image_px": math.inf},
        {"world_units_per_image_px": True},
        {"meters_per_world_unit": 0.0},
        {"meters_per_world_unit": -1.0},
        {"meters_per_world_unit": math.nan},
        {"meters_per_world_unit": math.inf},
        {"meters_per_world_unit": False},
        {"opacity": 0.049},
        {"opacity": 1.001},
        {"opacity": 0.0},
        {"opacity": -0.2},
        {"opacity": math.nan},
        {"opacity": math.inf},
        {"opacity": True},
        {"visible": 1},
        {"locked": "yes"},
        {"pdf_page_index": -1},
        {"pdf_page_index": True},
        {"pdf_page_index": False},
        {"pdf_page_index": 1.5},
        {"pdf_render_dpi": 35.9},
        {"pdf_render_dpi": 600.1},
        {"pdf_render_dpi": 0.0},
        {"pdf_render_dpi": math.nan},
        {"pdf_render_dpi": math.inf},
        {"pdf_render_dpi": True},
    ],
)
def test_invalid_project_underlay_raises_model_error(kwargs: dict[str, object]) -> None:
    base_kwargs: dict[str, object] = {
        "image_path": "floor.png",
        "image_width_px": 1000,
        "image_height_px": 800,
    }
    base_kwargs.update(kwargs)
    with pytest.raises(ProjectModelError):
        ProjectUnderlaySI(**base_kwargs)  # type: ignore[arg-type]


def test_validate_zone_document_checks_underlay() -> None:
    zone = ProjectZoneSI(
        zone_id="z1",
        name="Suction",
        zone_type=_ZT_A,
        underlay=_sample_underlay(),
    )
    validate_zone_document_si(zone)

    broken_underlay = object.__new__(ProjectUnderlaySI)
    object.__setattr__(broken_underlay, "image_path", "")
    object.__setattr__(broken_underlay, "image_width_px", 100)
    object.__setattr__(broken_underlay, "image_height_px", 100)
    object.__setattr__(broken_underlay, "origin_world", CanvasPoint2D(0.0, 0.0))
    object.__setattr__(broken_underlay, "world_units_per_image_px", 1.0)
    object.__setattr__(broken_underlay, "meters_per_world_unit", None)
    object.__setattr__(broken_underlay, "opacity", 0.55)
    object.__setattr__(broken_underlay, "visible", True)
    object.__setattr__(broken_underlay, "locked", True)
    object.__setattr__(broken_underlay, "pdf_page_index", 0)
    object.__setattr__(broken_underlay, "pdf_render_dpi", 150.0)

    broken_zone = object.__new__(ProjectZoneSI)
    for field_name in zone.__dataclass_fields__:
        val = broken_underlay if field_name == "underlay" else getattr(zone, field_name)
        object.__setattr__(broken_zone, field_name, val)

    with pytest.raises(ProjectModelError) as exc_info:
        validate_zone_document_si(broken_zone)
    assert any(iss.field.startswith("underlay") for iss in exc_info.value.issues)


def test_json_round_trip_with_and_without_underlay() -> None:
    zone_with = ProjectZoneSI(
        zone_id="z_with",
        name="Zone With Underlay",
        zone_type=_ZT_A,
        underlay=_sample_underlay(),
    )
    zone_without = ProjectZoneSI(
        zone_id="z_without",
        name="Zone Without Underlay",
        zone_type=_ZT_B,
        underlay=None,
    )
    project = _make_project_with_zones(zone_with, zone_without)

    raw_json = project_to_json(project)
    restored = project_from_json(raw_json)

    assert restored.get_zone("z_with").underlay == _sample_underlay()
    assert restored.get_zone("z_without").underlay is None
    assert has_same_content(project, restored)


def test_backward_compatibility_v2_payload_without_underlay_key() -> None:
    zone = ProjectZoneSI(
        zone_id="z_legacy",
        name="Legacy Zone",
        zone_type=_ZT_B,
    )
    payload = project_to_dict(_make_project_with_zones(zone))
    del payload["zones"][0]["underlay"]
    assert "underlay" not in payload["zones"][0]

    restored = project_from_dict(payload)
    assert restored.get_zone("z_legacy").underlay is None


def test_json_round_trip_with_custom_pdf_params() -> None:
    pdf_underlay = replace(
        _sample_underlay(),
        image_path="plans/layout.pdf",
        pdf_page_index=2,
        pdf_render_dpi=200.0,
    )
    zone = ProjectZoneSI(
        zone_id="z_pdf",
        name="PDF Zone",
        zone_type=_ZT_A,
        underlay=pdf_underlay,
    )
    project = _make_project_with_zones(zone)
    raw_json = project_to_json(project)
    restored = project_from_json(raw_json)
    restored_underlay = restored.get_zone("z_pdf").underlay
    assert restored_underlay == pdf_underlay
    assert restored_underlay is not None
    assert restored_underlay.pdf_page_index == 2
    assert restored_underlay.pdf_render_dpi == 200.0


def test_backward_compatibility_v2_underlay_without_pdf_keys() -> None:
    zone = ProjectZoneSI(
        zone_id="z_old_u",
        name="Old Underlay Zone",
        zone_type=_ZT_A,
        underlay=_sample_underlay(),
    )
    payload = project_to_dict(_make_project_with_zones(zone))
    underlay_dict = payload["zones"][0]["underlay"]
    del underlay_dict["pdf_page_index"]
    del underlay_dict["pdf_render_dpi"]

    restored = project_from_dict(payload)
    restored_underlay = restored.get_zone("z_old_u").underlay
    assert restored_underlay is not None
    assert restored_underlay.pdf_page_index == 0
    assert restored_underlay.pdf_render_dpi == 150.0


@pytest.mark.parametrize(
    ("bad_underlay", "expected_path_prefix"),
    [
        ("not-a-dict", "zones[0].underlay"),
        (
            {"image_path": "", "image_width_px": 100, "image_height_px": 100},
            "zones[0].underlay.image_path",
        ),
        (
            {"image_path": "a.png", "image_width_px": True, "image_height_px": 100},
            "zones[0].underlay.image_width_px",
        ),
        (
            {"image_path": "a.png", "image_width_px": 100, "image_height_px": 0},
            "zones[0].underlay.image_height_px",
        ),
        (
            {"image_path": "a.png", "image_width_px": 100, "image_height_px": 100, "opacity": 1.5},
            "zones[0].underlay.opacity",
        ),
        (
            {
                "image_path": "a.png",
                "image_width_px": 100,
                "image_height_px": 100,
                "world_units_per_image_px": 0.0,
            },
            "zones[0].underlay.world_units_per_image_px",
        ),
        (
            {
                "image_path": "a.png",
                "image_width_px": 100,
                "image_height_px": 100,
                "meters_per_world_unit": -0.1,
            },
            "zones[0].underlay.meters_per_world_unit",
        ),
        (
            {
                "image_path": "a.png",
                "image_width_px": 100,
                "image_height_px": 100,
                "visible": "true",
            },
            "zones[0].underlay.visible",
        ),
        (
            {
                "image_path": "a.pdf",
                "image_width_px": 100,
                "image_height_px": 100,
                "pdf_page_index": -1,
            },
            "zones[0].underlay.pdf_page_index",
        ),
        (
            {
                "image_path": "a.pdf",
                "image_width_px": 100,
                "image_height_px": 100,
                "pdf_page_index": True,
            },
            "zones[0].underlay.pdf_page_index",
        ),
        (
            {
                "image_path": "a.pdf",
                "image_width_px": 100,
                "image_height_px": 100,
                "pdf_render_dpi": 35.0,
            },
            "zones[0].underlay.pdf_render_dpi",
        ),
        (
            {
                "image_path": "a.pdf",
                "image_width_px": 100,
                "image_height_px": 100,
                "pdf_render_dpi": 601.0,
            },
            "zones[0].underlay.pdf_render_dpi",
        ),
        (
            {
                "image_path": "a.pdf",
                "image_width_px": 100,
                "image_height_px": 100,
                "pdf_render_dpi": math.nan,
            },
            "zones[0].underlay.pdf_render_dpi",
        ),
    ],
)
def test_persistence_rejects_invalid_underlay_with_field_path(
    bad_underlay: object,
    expected_path_prefix: str,
) -> None:
    zone = ProjectZoneSI(
        zone_id="z1",
        name="Zone 1",
        zone_type=_ZT_A,
    )
    payload = project_to_dict(_make_project_with_zones(zone))
    payload["zones"][0]["underlay"] = bad_underlay

    with pytest.raises(ProjectPersistenceError) as exc_info:
        project_from_dict(payload)
    assert exc_info.value.field_path is not None
    assert exc_info.value.field_path.startswith(expected_path_prefix)


def test_has_same_content_detects_underlay_changes() -> None:
    u_base = _sample_underlay()
    zone_base = ProjectZoneSI(
        zone_id="z1",
        name="Zone 1",
        zone_type=_ZT_A,
        underlay=u_base,
    )
    proj_base = _make_project_with_zones(zone_base)

    proj_opacity = _make_project_with_zones(
        replace(zone_base, underlay=replace(u_base, opacity=0.25))
    )
    proj_visible = _make_project_with_zones(
        replace(zone_base, underlay=replace(u_base, visible=False))
    )
    proj_path = _make_project_with_zones(
        replace(zone_base, underlay=replace(u_base, image_path="plans/roof.png"))
    )
    proj_none = _make_project_with_zones(replace(zone_base, underlay=None))

    assert not has_same_content(proj_base, proj_opacity)
    assert not has_same_content(proj_base, proj_visible)
    assert not has_same_content(proj_base, proj_path)
    assert not has_same_content(proj_base, proj_none)


def test_zone_physics_signature_ignores_underlay() -> None:
    zone_plain = ProjectZoneSI(
        zone_id="z1",
        name="Zone 1",
        zone_type=_ZT_A,
        underlay=None,
    )
    u1 = _sample_underlay()
    u2 = replace(
        u1,
        image_path="other/plan.jpg",
        opacity=0.1,
        visible=False,
        locked=True,
        world_units_per_image_px=2.5,
        meters_per_world_unit=0.5,
    )
    zone_u1 = replace(zone_plain, underlay=u1)
    zone_u2 = replace(zone_plain, underlay=u2)

    sig_plain = zone_physics_signature(zone_plain)
    sig_u1 = zone_physics_signature(zone_u1)
    sig_u2 = zone_physics_signature(zone_u2)

    assert sig_plain.underlay is None
    assert sig_plain == sig_u1 == sig_u2


_non_blank_text = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126),
    min_size=1,
    max_size=48,
)

_underlay_strategy = st.builds(
    ProjectUnderlaySI,
    image_path=_non_blank_text,
    image_width_px=st.integers(min_value=1, max_value=32768),
    image_height_px=st.integers(min_value=1, max_value=32768),
    origin_world=st.builds(
        CanvasPoint2D,
        x=st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
        y=st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
    ),
    world_units_per_image_px=st.floats(
        min_value=1e-6,
        max_value=1e6,
        allow_nan=False,
        allow_infinity=False,
    ),
    meters_per_world_unit=st.one_of(
        st.none(),
        st.floats(min_value=1e-6, max_value=1e6, allow_nan=False, allow_infinity=False),
    ),
    opacity=st.floats(
        min_value=0.05,
        max_value=1.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    visible=st.booleans(),
    locked=st.booleans(),
    pdf_page_index=st.integers(min_value=0, max_value=500),
    pdf_render_dpi=st.floats(
        min_value=36.0,
        max_value=600.0,
        allow_nan=False,
        allow_infinity=False,
    ),
)


@settings(max_examples=60, deadline=None)
@given(underlay=_underlay_strategy)
def test_hypothesis_underlay_round_trip_and_physics_invariance(
    underlay: ProjectUnderlaySI,
) -> None:
    zone_plain = ProjectZoneSI(
        zone_id="z_hyp",
        name="Hypothesis Zone",
        zone_type=_ZT_A,
        underlay=None,
    )
    zone_with = replace(zone_plain, underlay=underlay)
    project = _make_project_with_zones(zone_with)

    restored = project_from_dict(project_to_dict(project))
    assert restored.get_zone("z_hyp").underlay == underlay
    assert zone_physics_signature(zone_with) == zone_physics_signature(zone_plain)