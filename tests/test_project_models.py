"""Testy jednostkowe (pytest) i własnościowe (hypothesis) modelu projektu CoolNet SI."""

import math
from dataclasses import FrozenInstanceError, replace

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_solver import (
    LeafPressureLimitSI,
    LeafThermalBoundarySI,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.pipe_solver import SecondaryFluidSpecSI, SecondaryFluidType
from coolnet.core.refrigeration_diag import PipelineZone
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
    add_project_zone,
    create_empty_project_si,
    has_same_content,
    remove_project_zone,
    remove_zone_edge,
    remove_zone_node,
    replace_project_zone,
    upsert_zone_edge,
    upsert_zone_node,
    validate_project_si,
    validate_zone_document_si,
)


def _sample_pipe() -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id="CU_25x2.5",
        material_id="CU",
        material_name="Miedź chłodnicza",
        label="25x2.5 mm",
        outer_diameter_m=0.025,
        wall_thickness_m=0.0025,
        inner_diameter_m=0.020,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=4_500_000.0,
    )


def _sample_zone_type() -> PipelineZone:
    return tuple(PipelineZone)[0]


def _sample_secondary_fluid() -> SecondaryFluidSpecSI:
    for member in SecondaryFluidType:
        for frac in (0.30, 0.0):
            try:
                return SecondaryFluidSpecSI(carrier=member, mass_fraction=frac)
            except ValueError:
                continue
    raise AssertionError("Nie udało się utworzyć poprawnego SecondaryFluidSpecSI.")


def test_empty_project_and_draft_zone_creation() -> None:
    assert PROJECT_FORMAT_ID == "coolnet-project"
    assert PROJECT_SCHEMA_VERSION == 3

    prefs = DisplayPreferencesSI(p_atm_pa=98_500.0, pressure_unit="bar(g)")
    proj = create_empty_project_si(
        name="Chłodnia M4",
        author="Jan Kowalski",
        description="Szkic roboczy",
        project_id="proj-001",
        preferences=prefs,
        now_utc="2026-11-29T08:00:00+00:00",
    )
    assert proj.zones == ()
    assert proj.preferences.p_atm_pa == 98_500.0
    with pytest.raises(KeyError):
        proj.get_zone("brak")

    # [FIX] Zawinieto konstruktor testowy ProjectNodeSI przekraczajacy limit 100 znakow
    # na linie wymagany przez ruff E501 bez zmiany danych wejsciowych testu.
    n1 = ProjectNodeSI(
        "N1", NodeRole.SOURCE, label="Rozdzielacz", canvas_pos=CanvasPoint2D(10.0, 20.0)
    )
    n2 = ProjectNodeSI("N2", NodeRole.SINK, elevation_m=3.5, canvas_pos=CanvasPoint2D(80.0, 20.0))
    draft_zone = ProjectZoneSI(
        zone_id="Z1",
        name="Ssanie MT (w budowie)",
        zone_type=_sample_zone_type(),
        fluid_name=None,
        secondary_fluid=None,
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=(n1, n2),
        edges=(),
    )
    assert draft_zone.get_node("N1") == n1
    with pytest.raises(KeyError):
        draft_zone.get_node("MISSING")
    with pytest.raises(KeyError):
        draft_zone.get_edge("E_MISSING")

    edge = ProjectEdgeSI(
        edge_id="E1",
        source_node_id="N1",
        target_node_id="N2",
        pipe=_sample_pipe(),
        length_m=12.5,
        elevation_change_m=3.5,
        zeta_extra=1.2,
        ambient_heat_w=45.0,
        waypoints=(CanvasPoint2D(40.0, 20.0), CanvasPoint2D(40.0, 50.0)),
    )
    zone_with_edge = upsert_zone_edge(draft_zone, edge)
    assert zone_with_edge.get_edge("E1") == edge

    glycol_zone = replace(draft_zone, zone_id="Z2", secondary_fluid=_sample_secondary_fluid())
    proj_2 = add_project_zone(add_project_zone(proj, zone_with_edge), glycol_zone)
    assert len(proj_2.zones) == 2
    assert proj_2.get_zone("Z2") == glycol_zone


@pytest.mark.parametrize(
    "bad_num",
    [True, False, math.nan, math.inf, -math.inf],
)
def test_rejects_bool_nan_and_inf(bad_num: float) -> None:
    with pytest.raises(ProjectModelError) as exc_info:
        CanvasPoint2D(x=bad_num, y=0.0)
    assert len(exc_info.value.issues) >= 1

    with pytest.raises(ProjectModelError):
        DisplayPreferencesSI(p_atm_pa=bad_num)

    with pytest.raises(ProjectModelError):
        ProjectNodeSI(node_id="N1", role=NodeRole.SOURCE, elevation_m=bad_num)

    with pytest.raises(ProjectModelError):
        ProjectEdgeSI(
            edge_id="E1",
            source_node_id="N1",
            target_node_id="N2",
            pipe=_sample_pipe(),
            length_m=bad_num,
        )


def test_rejects_boundary_and_referential_violations() -> None:
    assert DisplayPreferencesSI(p_atm_pa=30_000.0).p_atm_pa == 30_000.0
    assert DisplayPreferencesSI(p_atm_pa=115_000.0).p_atm_pa == 115_000.0
    with pytest.raises(ProjectModelError):
        DisplayPreferencesSI(p_atm_pa=29_999.0)
    with pytest.raises(ProjectModelError):
        DisplayPreferencesSI(p_atm_pa=115_001.0)
    with pytest.raises(ProjectModelError):
        DisplayPreferencesSI(pressure_unit="   ")
    with pytest.raises(ProjectModelError):
        ZoneCalculationConfigSI(max_iterations=True)

    with pytest.raises(ProjectModelError):
        ProjectEdgeSI(
            edge_id="E_SELF",
            source_node_id="N1",
            target_node_id="N1",
            pipe=_sample_pipe(),
            length_m=5.0,
        )

    n1 = ProjectNodeSI("N1", NodeRole.SOURCE)
    n2 = ProjectNodeSI("N2", NodeRole.SINK)

    # Jednoczesne podanie fluid_name oraz secondary_fluid
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1",
            name="Konflikt",
            zone_type=_sample_zone_type(),
            fluid_name="R744",
            secondary_fluid=_sample_secondary_fluid(),
        )

    # Duplikaty ID węzłów, krawędzi oraz stref
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(zone_id="Z1", name="DupNode", zone_type=_sample_zone_type(), nodes=(n1, n1))

    e1 = ProjectEdgeSI("E1", "N1", "N2", _sample_pipe(), 4.0)
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1",
            name="DupEdge",
            zone_type=_sample_zone_type(),
            nodes=(n1, n2),
            edges=(e1, e1),
        )

    # Wiszący source_node_id oraz target_node_id
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1", name="BadSrc", zone_type=_sample_zone_type(), nodes=(n2,), edges=(e1,)
        )
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1", name="BadDst", zone_type=_sample_zone_type(), nodes=(n1,), edges=(e1,)
        )

    # Wiszące referencje w leaf_flows, leaf_thermal_specs oraz leaf_pressure_limits
    calc_bad_flow = ZoneCalculationConfigSI(
        leaf_flows=(LeafFlowBoundarySI(node_id="GHOST", nominal_mass_flow_kg_s=0.1),)
    )
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1",
            name="BadFlow",
            zone_type=_sample_zone_type(),
            nodes=(n1,),
            calculation=calc_bad_flow,
        )

    calc_bad_thermal = ZoneCalculationConfigSI(
        leaf_thermal_specs=(
            LeafThermalBoundarySI(node_id="GHOST", thermal=ThermalBoundarySpecSI(t_k=280.0)),
        )
    )
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1",
            name="BadThermal",
            zone_type=_sample_zone_type(),
            nodes=(n1,),
            calculation=calc_bad_thermal,
        )

    calc_bad_limit = ZoneCalculationConfigSI(
        leaf_pressure_limits=(LeafPressureLimitSI(node_id="GHOST", pressure_pa=300_000.0),)
    )
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="Z1",
            name="BadLimit",
            zone_type=_sample_zone_type(),
            nodes=(n1,),
            calculation=calc_bad_limit,
        )

    # [FIX] Zawinieto wywolanie ProjectMetadataSI przekraczajace 100 znakow w tescie
    # duplikatow stref zgodnie z konfiguracja ruff E501.
    z_ok = ProjectZoneSI(zone_id="Z1", name="OK", zone_type=_sample_zone_type())
    meta = ProjectMetadataSI(
        "p1", "Projekt", created_at_utc="2026-01-01", updated_at_utc="2026-01-01"
    )
    with pytest.raises(ProjectModelError):
        CoolNetProjectSI(metadata=meta, zones=(z_ok, z_ok))


def test_has_same_content_and_immutability() -> None:
    p1 = create_empty_project_si(project_id="P1", now_utc="2026-11-29T08:00:00+00:00")
    z1 = ProjectZoneSI(
        zone_id="Z1",
        name="Strefa 1",
        zone_type=_sample_zone_type(),
        nodes=(ProjectNodeSI("N1", NodeRole.SOURCE), ProjectNodeSI("N2", NodeRole.SINK)),
    )
    p2 = add_project_zone(p1, z1, now_utc="2026-11-29T08:05:00+00:00")
    p2_later = replace(
        p2, metadata=replace(p2.metadata, updated_at_utc="2026-11-29T09:30:00+00:00")
    )

    assert has_same_content(p2, p2_later) is True
    assert has_same_content(p1, p2) is False
    assert has_same_content(
        p2, replace(p2, preferences=DisplayPreferencesSI(p_atm_pa=95_000.0))
    ) is False

    z1_mod_node = upsert_zone_node(z1, ProjectNodeSI("N1", NodeRole.JUNCTION, label="Zmieniony"))
    p2_mod_node = replace_project_zone(p2, z1_mod_node, now_utc="2026-11-29T08:10:00+00:00")
    assert has_same_content(p2, p2_mod_node) is False

    z1_with_edge = upsert_zone_edge(z1, ProjectEdgeSI("E1", "N1", "N2", _sample_pipe(), 3.0))
    p2_mod_edge = replace_project_zone(p2, z1_with_edge)
    assert has_same_content(p2, p2_mod_edge) is False

    # Niemutowalność dataclass (frozen=True) oraz brak efektów ubocznych operacji
    with pytest.raises(FrozenInstanceError):
        p2.zones = ()  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        z1.name = "Inna"  # type: ignore[misc]

    assert len(p1.zones) == 0
    assert z1.get_node("N1").role == NodeRole.SOURCE
    assert len(z1.edges) == 0

    z1_after_remove = remove_zone_node(z1_with_edge, "N1")
    assert len(z1_with_edge.nodes) == 2
    assert len(z1_with_edge.edges) == 1
    assert [n.node_id for n in z1_after_remove.nodes] == ["N2"]
    assert z1_after_remove.edges == ()

    z1_no_edge = remove_zone_edge(z1_with_edge, "E1")
    assert z1_no_edge.edges == ()

    with pytest.raises(ProjectModelError):
        remove_zone_node(z1, "BRAK")
    with pytest.raises(ProjectModelError):
        remove_zone_edge(z1, "BRAK")
    with pytest.raises(ProjectModelError):
        add_project_zone(p2, z1)
    with pytest.raises(ProjectModelError):
        replace_project_zone(p1, z1)
    with pytest.raises(ProjectModelError):
        remove_project_zone(p1, "Z1")


@st.composite
def _valid_zone_with_target_strategy(
    draw: st.DrawFn,
) -> tuple[ProjectZoneSI, str]:
    n_count = draw(st.integers(min_value=1, max_value=7))
    roles = list(NodeRole)
    nodes = tuple(
        ProjectNodeSI(
            node_id=f"N{i}",
            role=draw(st.sampled_from(roles)),
            # [FIX] Zawinieto strategie st.floats dla elevation_m ponizej 100 znakow
            # przy zachowaniu jawnych flag allow_nan=False i allow_infinity=False.
            elevation_m=draw(
                st.one_of(
                    st.none(),
                    st.floats(
                        min_value=-20.0,
                        max_value=50.0,
                        allow_nan=False,
                        allow_infinity=False,
                    ),
                )
            ),
        )
        for i in range(n_count)
    )
    node_ids = [n.node_id for n in nodes]

    edges: list[ProjectEdgeSI] = []
    if n_count >= 2:
        pair_pool = [(u, v) for u in node_ids for v in node_ids if u != v]
        chosen_pairs = draw(st.lists(st.sampled_from(pair_pool), max_size=8))
        pipe = _sample_pipe()
        for idx, (u, v) in enumerate(chosen_pairs):
            length = draw(
                st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False)
            )
            edges.append(ProjectEdgeSI(f"E{idx}", u, v, pipe, length_m=length))

    flow_ids = draw(st.lists(st.sampled_from(node_ids), unique=True))
    thermal_ids = draw(st.lists(st.sampled_from(node_ids), unique=True))
    limit_ids = draw(st.lists(st.sampled_from(node_ids), unique=True))

    calc = ZoneCalculationConfigSI(
        leaf_flows=tuple(
            LeafFlowBoundarySI(
                node_id=nid,
                nominal_mass_flow_kg_s=draw(
                    st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False)
                ),
            )
            for nid in flow_ids
        ),
        leaf_thermal_specs=tuple(
            LeafThermalBoundarySI(
                node_id=nid,
                thermal=ThermalBoundarySpecSI(
                    t_k=draw(
                        st.floats(
                            min_value=220.0, max_value=380.0, allow_nan=False, allow_infinity=False
                        )
                    )
                ),
            )
            for nid in thermal_ids
        ),
        leaf_pressure_limits=tuple(
            LeafPressureLimitSI(
                node_id=nid,
                pressure_pa=draw(
                    st.floats(
                        min_value=50_000.0,
                        max_value=4_000_000.0,
                        allow_nan=False,
                        allow_infinity=False,
                    )
                ),
            )
            for nid in limit_ids
        ),
    )

    zone = ProjectZoneSI(
        zone_id="Z_PROP",
        name="Strefa losowa",
        zone_type=draw(st.sampled_from(list(PipelineZone))),
        nodes=nodes,
        edges=tuple(edges),
        calculation=calc,
    )
    target_id = draw(st.sampled_from(node_ids))
    return zone, target_id


@settings(max_examples=60, deadline=None)
@given(data=_valid_zone_with_target_strategy())
def test_prop_remove_zone_node_cascades_cleanly(data: tuple[ProjectZoneSI, str]) -> None:
    zone, target_id = data
    orig_nodes = zone.nodes
    orig_edges = zone.edges

    updated = remove_zone_node(zone, target_id)
    validate_zone_document_si(updated)

    assert all(n.node_id != target_id for n in updated.nodes)
    assert all(
        e.source_node_id != target_id and e.target_node_id != target_id for e in updated.edges
    )
    assert all(lf.node_id != target_id for lf in updated.calculation.leaf_flows)
    assert all(lt.node_id != target_id for lt in updated.calculation.leaf_thermal_specs)
    assert all(lp.node_id != target_id for lp in updated.calculation.leaf_pressure_limits)

    assert zone.nodes == orig_nodes
    assert zone.edges == orig_edges
    assert any(n.node_id == target_id for n in zone.nodes)


@settings(max_examples=60, deadline=None)
@given(
    existing_count=st.integers(min_value=0, max_value=4),
    p_atm=st.floats(min_value=30_000.0, max_value=115_000.0, allow_nan=False, allow_infinity=False),
    extra_zone_data=_valid_zone_with_target_strategy(),
)
def test_prop_add_then_remove_zone_restores_content(
    existing_count: int,
    p_atm: float,
    extra_zone_data: tuple[ProjectZoneSI, str],
) -> None:
    base_zones = tuple(
        ProjectZoneSI(zone_id=f"Z_{i}", name=f"Strefa {i}", zone_type=_sample_zone_type())
        for i in range(existing_count)
    )
    proj_0 = replace(
        create_empty_project_si(
            project_id="P_PROP",
            preferences=DisplayPreferencesSI(p_atm_pa=p_atm),
            now_utc="2026-11-29T08:00:00+00:00",
        ),
        zones=base_zones,
    )
    new_zone = replace(extra_zone_data[0], zone_id="Z_UNIQUE_NEW")

    proj_1 = add_project_zone(proj_0, new_zone, now_utc="2026-11-29T08:10:00+00:00")
    proj_2 = remove_project_zone(proj_1, "Z_UNIQUE_NEW", now_utc="2026-11-29T08:20:00+00:00")

    validate_project_si(proj_1)
    validate_project_si(proj_2)
    assert has_same_content(proj_0, proj_2) is True


@settings(max_examples=60, deadline=None)
@given(
    bad_p_atm=st.one_of(
        st.floats(min_value=-1e8, max_value=29_999.99, allow_nan=False, allow_infinity=False),
        st.floats(min_value=115_000.01, max_value=1e8, allow_nan=False, allow_infinity=False),
    ),
    bad_length=st.floats(min_value=-1e6, max_value=0.0, allow_nan=False, allow_infinity=False),
    bad_zeta=st.floats(min_value=-1e6, max_value=-1e-9, allow_nan=False, allow_infinity=False),
)
def test_prop_out_of_domain_bounds_raise_error(
    bad_p_atm: float, bad_length: float, bad_zeta: float
) -> None:
    pipe = _sample_pipe()
    with pytest.raises(ProjectModelError):
        DisplayPreferencesSI(p_atm_pa=bad_p_atm)
    with pytest.raises(ProjectModelError):
        ProjectEdgeSI("E1", "N1", "N2", pipe, length_m=bad_length)
    with pytest.raises(ProjectModelError):
        ProjectEdgeSI("E1", "N1", "N2", pipe, length_m=1.0, zeta_extra=bad_zeta)