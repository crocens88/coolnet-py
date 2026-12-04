"""Unit and property-based tests for CoolNet project calculation bridge (Level B)."""

# Patched metadata timestamps to satisfy ProjectMetadataSI.__post_init__ and test
# ambiguous_medium via check_zone_readiness_si after ProjectZoneSI construction.

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_PPR
from coolnet.catalog.models import PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_solver import (
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.project.models import (
    CanvasPoint2D,
    CoolNetProjectSI,
    ProjectEdgeSI,
    ProjectMetadataSI,
    ProjectNodeSI,
    ProjectZoneSI,
    ZoneCalculationConfigSI,
)
from coolnet.project.runner import (
    ZoneRunStatus,
    build_zone_network_input_si,
    check_zone_readiness_si,
    evaluate_project_si,
    evaluate_project_zone_si,
)


def _get_factory_pipe_snapshot(material_id: str) -> PipeSnapshotSI:
    """Pick a mid-sized pipe snapshot from the factory catalog for deterministic tests."""
    repo = CatalogRepository()
    pipes = repo.list_pipes(material_id=material_id)
    assert pipes, f"Expected factory pipes for material {material_id}."
    selected = pipes[len(pipes) // 2]
    return repo.snapshot_pipe(selected.pipe_id)


_CU_PIPE = _get_factory_pipe_snapshot(MAT_CU_DHP)
_PPR_PIPE = _get_factory_pipe_snapshot(MAT_PPR)
_MPG_30 = SecondaryFluidSpecSI(
    carrier=SecondaryFluidType.PROPYLENE_GLYCOL,
    mass_fraction=0.30,
)


def _make_metadata(project_id: str, name: str) -> ProjectMetadataSI:
    """Create valid ProjectMetadataSI with required UTC timestamps."""
    return ProjectMetadataSI(
        project_id=project_id,
        name=name,
        created_at_utc="2026-01-01T00:00:00Z",
        updated_at_utc="2026-01-01T00:00:00Z",
    )


def _make_r134a_suction_zone(
    *,
    zone_id: str = "Z_SUCTION_R134A",
    name: str = "R134a Suction Branch",
    fluid_name: str = "R134a",
    pipe: PipeSnapshotSI = _CU_PIPE,
) -> ProjectZoneSI:
    """Create a valid converging 2-evaporator suction zone using factory copper pipes."""
    nodes = (
        ProjectNodeSI(node_id="EVAP_1", role=NodeRole.SOURCE, label="Evaporator 1"),
        ProjectNodeSI(node_id="EVAP_2", role=NodeRole.SOURCE, label="Evaporator 2"),
        ProjectNodeSI(node_id="TEE_1", role=NodeRole.JUNCTION, label="Header Tee"),
        ProjectNodeSI(node_id="COMP", role=NodeRole.SINK, label="Compressor Suction"),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E_BR1",
            source_node_id="EVAP_1",
            target_node_id="TEE_1",
            pipe=pipe,
            length_m=5.0,
        ),
        ProjectEdgeSI(
            edge_id="E_BR2",
            source_node_id="EVAP_2",
            target_node_id="TEE_1",
            pipe=pipe,
            length_m=6.0,
        ),
        ProjectEdgeSI(
            edge_id="E_MAIN",
            source_node_id="TEE_1",
            target_node_id="COMP",
            pipe=pipe,
            length_m=8.0,
        ),
    )
    calc = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=290_000.0,
        leaf_flows=(
            LeafFlowBoundarySI(
                node_id="EVAP_1",
                nominal_mass_flow_kg_s=0.015,
                min_load_fraction=0.5,
            ),
            LeafFlowBoundarySI(
                node_id="EVAP_2",
                nominal_mass_flow_kg_s=0.015,
                min_load_fraction=0.5,
            ),
        ),
        leaf_thermal_specs=(
            LeafThermalBoundarySI(
                node_id="EVAP_1",
                thermal=ThermalBoundarySpecSI(superheat_k=8.0),
            ),
            LeafThermalBoundarySI(
                node_id="EVAP_2",
                thermal=ThermalBoundarySpecSI(superheat_k=8.0),
            ),
        ),
        part_load_mode=PartLoadMode.PROPORTIONAL,
        zone_min_load_fraction=0.5,
    )
    return ProjectZoneSI(
        zone_id=zone_id,
        name=name,
        zone_type=PipelineZone.SUCTION,
        fluid_name=fluid_name,
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc,
    )


def _make_mpg_secondary_zone(
    *,
    zone_id: str = "Z_MPG_SUPPLY",
    name: str = "MPG 30 Supply Loop",
    flow_scale: float = 1.0,
    node_positions: tuple[CanvasPoint2D | None, ...] = (None, None, None, None),
    edge_waypoints: tuple[tuple[CanvasPoint2D, ...], ...] = ((), (), ()),
) -> ProjectZoneSI:
    """Create a valid diverging secondary fluid (MPG 30%) zone with optional 2D geometry."""
    nodes = (
        ProjectNodeSI(
            node_id="PUMP",
            role=NodeRole.SOURCE,
            label="Glycol Pump",
            canvas_pos=node_positions[0],
        ),
        ProjectNodeSI(
            node_id="TEE_1",
            role=NodeRole.JUNCTION,
            label="Supply Tee",
            canvas_pos=node_positions[1],
        ),
        ProjectNodeSI(
            node_id="COIL_1",
            role=NodeRole.SINK,
            label="Air Cooler 1",
            canvas_pos=node_positions[2],
        ),
        ProjectNodeSI(
            node_id="COIL_2",
            role=NodeRole.SINK,
            label="Air Cooler 2",
            canvas_pos=node_positions[3],
        ),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E_MAIN",
            source_node_id="PUMP",
            target_node_id="TEE_1",
            pipe=_PPR_PIPE,
            length_m=10.0,
            waypoints=edge_waypoints[0],
        ),
        ProjectEdgeSI(
            edge_id="E_BR1",
            source_node_id="TEE_1",
            target_node_id="COIL_1",
            pipe=_PPR_PIPE,
            length_m=5.0,
            waypoints=edge_waypoints[1],
        ),
        ProjectEdgeSI(
            edge_id="E_BR2",
            source_node_id="TEE_1",
            target_node_id="COIL_2",
            pipe=_PPR_PIPE,
            length_m=6.0,
            waypoints=edge_waypoints[2],
        ),
    )
    calc = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=350_000.0,
        root_thermal=ThermalBoundarySpecSI(t_k=268.15),
        leaf_flows=(
            LeafFlowBoundarySI(
                node_id="COIL_1",
                nominal_mass_flow_kg_s=0.12 * flow_scale,
            ),
            LeafFlowBoundarySI(
                node_id="COIL_2",
                nominal_mass_flow_kg_s=0.12 * flow_scale,
            ),
        ),
    )
    return ProjectZoneSI(
        zone_id=zone_id,
        name=name,
        zone_type=PipelineZone.SECONDARY_FLUID,
        secondary_fluid=_MPG_30,
        archetype_hint=TreeArchetype.DIVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc,
    )


def _make_sketch_zone(zone_id: str = "Z_SKETCH", name: str = "Incomplete Sketch") -> ProjectZoneSI:
    """Create a Level-A sketch zone missing edges, medium, and boundaries."""
    return ProjectZoneSI(
        zone_id=zone_id,
        name=name,
        zone_type=PipelineZone.LIQUID,
        nodes=(ProjectNodeSI(node_id="N1", role=NodeRole.SOURCE),),
    )


def test_empty_project_report() -> None:
    """An empty project with zero zones reports all-zero counters and is_all_solved=True."""
    project = CoolNetProjectSI(
        metadata=_make_metadata("P_EMPTY", "Empty Project"),
        zones=(),
    )
    report = evaluate_project_si(project)

    assert report.project_id == "P_EMPTY"
    assert report.project_name == "Empty Project"
    assert report.zone_reports == ()
    assert report.solved_count == 0
    assert report.not_ready_count == 0
    assert report.failed_count == 0
    assert report.is_all_solved is True
    assert report.is_all_diagnostics_ok is True
    with pytest.raises(KeyError):
        report.get_zone_report("MISSING")


def test_sketch_zone_readiness_missing_fields() -> None:
    """Incomplete sketch zone returns NOT_READY with expected Level-B issue codes."""
    zone = _make_sketch_zone()
    issues = check_zone_readiness_si(zone)
    codes = {issue.code for issue in issues}

    assert {
        "missing_medium",
        "missing_nodes",
        "missing_edges",
        "missing_leaf_flows",
        "missing_root_pressure",
    }.issubset(codes)

    report = evaluate_project_zone_si(zone)
    assert report.status == ZoneRunStatus.NOT_READY
    assert report.validated_network is None
    assert report.solution is None
    assert report.diagnostics is None
    assert report.error_message is not None


def test_readiness_ambiguous_medium_and_leaf_pressure_limits() -> None:
    """Both media set simultaneously and missing leaf pressure limits are reported as NOT_READY."""
    base = _make_mpg_secondary_zone()
    missing_limits_zone = ProjectZoneSI(
        zone_id="Z_LIMITS",
        name="Missing Limits Zone",
        zone_type=PipelineZone.SECONDARY_FLUID,
        secondary_fluid=_MPG_30,
        nodes=base.nodes,
        edges=base.edges,
        calculation=ZoneCalculationConfigSI(
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=base.calculation.leaf_flows,
            leaf_pressure_limits=(),
        ),
    )
    limits_report = evaluate_project_zone_si(missing_limits_zone)
    assert limits_report.status == ZoneRunStatus.NOT_READY
    assert "missing_leaf_pressure_limits" in {issue.code for issue in limits_report.issues}

    ambiguous_zone = ProjectZoneSI(
        zone_id="Z_AMBIG",
        name="Ambiguous Zone",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R134a",
        nodes=base.nodes,
        edges=base.edges,
        calculation=base.calculation,
    )
    object.__setattr__(ambiguous_zone, "secondary_fluid", _MPG_30)
    ambiguous_issues = check_zone_readiness_si(ambiguous_zone)
    assert "ambiguous_medium" in {issue.code for issue in ambiguous_issues}


def test_disconnected_graph_returns_not_ready() -> None:
    """A disconnected graph passes Level-B field checks but returns NOT_READY from topology."""
    disconnected = ProjectZoneSI(
        zone_id="Z_DISCONNECTED",
        name="Disconnected Sketch",
        zone_type=PipelineZone.SECONDARY_FLUID,
        secondary_fluid=_MPG_30,
        nodes=(
            ProjectNodeSI(node_id="A", role=NodeRole.SOURCE),
            ProjectNodeSI(node_id="B", role=NodeRole.SINK),
            ProjectNodeSI(node_id="C", role=NodeRole.SOURCE),
            ProjectNodeSI(node_id="D", role=NodeRole.SINK),
        ),
        edges=(
            ProjectEdgeSI(
                edge_id="E1",
                source_node_id="A",
                target_node_id="B",
                pipe=_PPR_PIPE,
                length_m=5.0,
            ),
            ProjectEdgeSI(
                edge_id="E2",
                source_node_id="C",
                target_node_id="D",
                pipe=_PPR_PIPE,
                length_m=5.0,
            ),
        ),
        calculation=ZoneCalculationConfigSI(
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            root_pressure_pa=300_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=273.15),
            leaf_flows=(
                LeafFlowBoundarySI(node_id="B", nominal_mass_flow_kg_s=0.1),
                LeafFlowBoundarySI(node_id="D", nominal_mass_flow_kg_s=0.1),
            ),
        ),
    )
    report = evaluate_project_zone_si(disconnected)

    assert report.status == ZoneRunStatus.NOT_READY
    assert report.validated_network is None
    assert report.solution is None
    assert len(report.issues) >= 1
    assert report.error_message is not None


def test_chemical_incompatibility_r717_copper_fails_before_solver() -> None:
    """Incompatible refrigerant in pipe snapshot fails pre-solver compatibility check."""
    r290_incompat_pipe = replace(_CU_PIPE, incompatible_fluids=("R290",))
    ammonia_zone = _make_r134a_suction_zone(
        zone_id="Z_R290_INCOMPAT",
        name="Illegal R290 Pipe Zone",
        fluid_name="R290",
        pipe=r290_incompat_pipe,
    )
    report = evaluate_project_zone_si(ammonia_zone)

    assert report.status == ZoneRunStatus.FAILED
    assert report.validated_network is None
    assert report.solution is None
    assert report.diagnostics is None
    assert len(report.issues) == len(ammonia_zone.edges)
    assert all(issue.code == "chemical_incompatibility" for issue in report.issues)
    assert {issue.field for issue in report.issues} == {
        "edges.E_BR1",
        "edges.E_BR2",
        "edges.E_MAIN",
    }


def test_valid_r134a_suction_and_mpg_zones_solve() -> None:
    """Both a branched R134a suction zone and an MPG glycol zone evaluate to SOLVED."""
    r134a_report = evaluate_project_zone_si(_make_r134a_suction_zone())
    assert r134a_report.status == ZoneRunStatus.SOLVED
    assert r134a_report.validated_network is not None
    assert r134a_report.solution is not None
    assert r134a_report.diagnostics is not None
    assert r134a_report.error_message is None
    assert len(r134a_report.solution.nodes) == 4
    assert len(r134a_report.solution.edges) == 3

    mpg_report = evaluate_project_zone_si(_make_mpg_secondary_zone())
    assert mpg_report.status == ZoneRunStatus.SOLVED
    assert mpg_report.validated_network is not None
    assert mpg_report.solution is not None
    assert mpg_report.diagnostics is not None
    assert mpg_report.error_message is None
    assert mpg_report.diagnostics.total_fluid_charge_kg > 0.0


def test_project_error_isolation_across_three_zones() -> None:
    """Failure or sketch status in sibling zones never blocks solving valid zones."""
    zone_ok = _make_r134a_suction_zone(zone_id="Z_OK", name="Valid Suction")
    zone_sketch = _make_sketch_zone(zone_id="Z_SKETCH", name="Draft Zone")
    zone_chem = _make_r134a_suction_zone(
        zone_id="Z_CHEM_FAIL",
        name="R290 Incompat Fault",
        fluid_name="R290",
        pipe=replace(_CU_PIPE, incompatible_fluids=("R290",)),
    )
    project = CoolNetProjectSI(
        metadata=_make_metadata("P_MIX", "Mixed Project"),
        zones=(zone_ok, zone_sketch, zone_chem),
    )

    report = evaluate_project_si(project)

    assert report.solved_count == 1
    assert report.not_ready_count == 1
    assert report.failed_count == 1
    assert report.is_all_solved is False
    assert report.is_all_diagnostics_ok is False

    ok_report = report.get_zone_report("Z_OK")
    assert ok_report.status == ZoneRunStatus.SOLVED
    assert ok_report.solution is not None
    assert ok_report.diagnostics is not None

    assert report.get_zone_report("Z_SKETCH").status == ZoneRunStatus.NOT_READY
    assert report.get_zone_report("Z_CHEM_FAIL").status == ZoneRunStatus.FAILED

    with pytest.raises(KeyError):
        report.get_zone_report("Z_UNKNOWN")


def test_build_zone_network_input_strips_2d_geometry() -> None:
    """Network input mapping preserves topology/physics fields and ignores 2D layout."""
    zone = _make_mpg_secondary_zone(
        node_positions=(
            CanvasPoint2D(0.0, 0.0),
            CanvasPoint2D(10.0, 20.0),
            CanvasPoint2D(30.0, 40.0),
            CanvasPoint2D(50.0, 60.0),
        ),
        edge_waypoints=((CanvasPoint2D(5.0, 10.0),), (), (CanvasPoint2D(25.0, 35.0),)),
    )
    net_input = build_zone_network_input_si(zone)

    assert net_input.zone == zone.zone_type
    assert net_input.secondary_fluid == zone.secondary_fluid
    assert len(net_input.nodes) == len(zone.nodes)
    assert len(net_input.edges) == len(zone.edges)


_COORD_ST = st.floats(
    min_value=-10_000.0,
    max_value=10_000.0,
    allow_nan=False,
    allow_infinity=False,
)
_POINT_ST = st.builds(CanvasPoint2D, x=_COORD_ST, y=_COORD_ST)


@settings(max_examples=25, deadline=None)
@given(
    node_positions=st.tuples(_POINT_ST, _POINT_ST, _POINT_ST, _POINT_ST),
    edge_waypoints=st.tuples(
        st.lists(_POINT_ST, min_size=0, max_size=3).map(tuple),
        st.lists(_POINT_ST, min_size=0, max_size=3).map(tuple),
        st.lists(_POINT_ST, min_size=0, max_size=3).map(tuple),
    ),
    flow_scale=st.floats(
        min_value=0.5,
        max_value=2.0,
        allow_nan=False,
        allow_infinity=False,
    ),
)
def test_property_physics_invariance_to_2d_geometry_and_flow_scaling(
    node_positions: tuple[CanvasPoint2D, CanvasPoint2D, CanvasPoint2D, CanvasPoint2D],
    edge_waypoints: tuple[
        tuple[CanvasPoint2D, ...],
        tuple[CanvasPoint2D, ...],
        tuple[CanvasPoint2D, ...],
    ],
    flow_scale: float,
) -> None:
    """2D canvas coordinates and waypoints never alter solved pressures, drops, or diagnostics."""
    base_zone = _make_mpg_secondary_zone(flow_scale=flow_scale)
    drawn_zone = _make_mpg_secondary_zone(
        flow_scale=flow_scale,
        node_positions=node_positions,
        edge_waypoints=edge_waypoints,
    )

    base_report = evaluate_project_zone_si(base_zone)
    drawn_report = evaluate_project_zone_si(drawn_zone)

    assert base_report.status == ZoneRunStatus.SOLVED
    assert drawn_report.status == ZoneRunStatus.SOLVED
    assert base_report.solution is not None
    assert drawn_report.solution is not None
    assert base_report.diagnostics is not None
    assert drawn_report.diagnostics is not None

    for base_node, drawn_node in zip(
        base_report.solution.nodes,
        drawn_report.solution.nodes,
        strict=True,
    ):
        assert base_node.node_id == drawn_node.node_id
        assert base_node.p_abs_pa == pytest.approx(drawn_node.p_abs_pa, rel=0.0, abs=0.0)
        assert base_node.t_k == pytest.approx(drawn_node.t_k, rel=0.0, abs=0.0)

    for base_edge, drawn_edge in zip(
        base_report.solution.edges,
        drawn_report.solution.edges,
        strict=True,
    ):
        assert base_edge.edge_id == drawn_edge.edge_id
        assert base_edge.delta_p_tot_pa == pytest.approx(
            drawn_edge.delta_p_tot_pa, rel=0.0, abs=0.0
        )
        assert base_edge.delta_p_friction_pa == pytest.approx(
            drawn_edge.delta_p_friction_pa, rel=0.0, abs=0.0
        )

    assert base_report.diagnostics.is_all_ok == drawn_report.diagnostics.is_all_ok
    assert base_report.diagnostics.total_fluid_charge_kg == pytest.approx(
        drawn_report.diagnostics.total_fluid_charge_kg, rel=0.0, abs=0.0
    )
    assert base_report.diagnostics.issues == drawn_report.diagnostics.issues

    nominal_report = evaluate_project_zone_si(_make_mpg_secondary_zone(flow_scale=1.0))
    assert nominal_report.solution is not None
    dp_scaled = base_report.solution.get_edge("E_MAIN").delta_p_friction_pa
    dp_nominal = nominal_report.solution.get_edge("E_MAIN").delta_p_friction_pa
    if flow_scale > 1.0:
        assert dp_scaled >= dp_nominal
    elif flow_scale < 1.0:
        assert dp_scaled <= dp_nominal


@settings(max_examples=25, deadline=None)
@given(
    zone_kinds=st.lists(
        st.sampled_from(("solved", "not_ready", "failed")),
        min_size=0,
        max_size=6,
    )
)
def test_property_project_counter_aggregation(zone_kinds: list[str]) -> None:
    """Sum of solved, not_ready, and failed counts always equals total zone count."""
    zones: list[ProjectZoneSI] = []
    for idx, kind in enumerate(zone_kinds):
        zid = f"Z_{idx}_{kind}"
        if kind == "solved":
            zones.append(_make_mpg_secondary_zone(zone_id=zid, name=f"Solved {idx}"))
        elif kind == "not_ready":
            zones.append(_make_sketch_zone(zone_id=zid, name=f"Sketch {idx}"))
        else:
            zones.append(
                _make_r134a_suction_zone(
                    zone_id=zid,
                    name=f"Failed {idx}",
                    fluid_name="R290",
                    pipe=replace(_CU_PIPE, incompatible_fluids=("R290",)),
                )
            )

    project = CoolNetProjectSI(
        metadata=_make_metadata("P_PROP", "Property Aggregation"),
        zones=tuple(zones),
    )
    report = evaluate_project_si(project)

    expected_solved = zone_kinds.count("solved")
    expected_not_ready = zone_kinds.count("not_ready")
    expected_failed = zone_kinds.count("failed")

    assert report.solved_count == expected_solved
    assert report.not_ready_count == expected_not_ready
    assert report.failed_count == expected_failed
    assert (
        report.solved_count + report.not_ready_count + report.failed_count
        == len(project.zones)
    )
    assert report.is_all_solved == (expected_not_ready == 0 and expected_failed == 0)
    assert [r.zone_id for r in report.zone_reports] == [z.zone_id for z in project.zones]