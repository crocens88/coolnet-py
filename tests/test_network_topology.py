import math
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.network_topology import (
    ELEVATION_CONSISTENCY_TOL_M,
    NetworkEdgeInputSI,
    NetworkNodeInputSI,
    NetworkTopologyError,
    NodeRole,
    TreeArchetype,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone


def _steel_pipe(pipe_id: str = "DN25_STEEL") -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="carbon_steel",
        material_name="Carbon Steel",
        label="DN25 Steel",
        outer_diameter_m=0.0337,
        wall_thickness_m=0.0026,
        inner_diameter_m=0.0285,
        roughness_m=4.5e-5,
        material_density_kg_m3=7850.0,
        max_pressure_pa=4.0e6,
        incompatible_fluids=(),
    )


def _copper_pipe(pipe_id: str = "CU22") -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="copper",
        material_name="Copper",
        label="22x1 Copper",
        outer_diameter_m=0.022,
        wall_thickness_m=0.001,
        inner_diameter_m=0.020,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=4.5e6,
        incompatible_fluids=("R717", "Ammonia"),
    )


def test_diverging_tree_one_source_to_three_sinks() -> None:
    pipe = _steel_pipe()
    net = ZoneNetworkInputSI(
        zone=PipelineZone.LIQUID,
        fluid_name="R717",
        nodes=(
            NetworkNodeInputSI("S1", NodeRole.SOURCE, "Receiver", elevation_m=0.0),
            NetworkNodeInputSI("J1", NodeRole.JUNCTION, "Header"),
            NetworkNodeInputSI("C1", NodeRole.SINK, "Evap 1"),
            NetworkNodeInputSI("C2", NodeRole.SINK, "Evap 2"),
            NetworkNodeInputSI("C3", NodeRole.SINK, "Evap 3"),
        ),
        edges=(
            NetworkEdgeInputSI("E1", "S1", "J1", pipe, length_m=10.0, elevation_change_m=2.0),
            NetworkEdgeInputSI("E2", "J1", "C1", pipe, length_m=5.0, elevation_change_m=1.0),
            NetworkEdgeInputSI("E3", "J1", "C2", pipe, length_m=6.0, elevation_change_m=-1.5),
            NetworkEdgeInputSI("E4", "J1", "C3", pipe, length_m=8.0, elevation_change_m=0.0),
        ),
    )

    res = validate_zone_network_si(net)

    assert res.archetype == TreeArchetype.DIVERGING
    assert res.root_node_id == "S1"
    assert res.leaf_node_ids == ("C1", "C2", "C3")
    assert res.topological_node_order == ("S1", "J1", "C1", "C2", "C3")
    assert res.topological_edge_order == ("E1", "E2", "E3", "E4")
    assert len(res.paths) == 3
    assert res.paths[0].node_ids == ("S1", "J1", "C1")
    assert res.paths[0].edge_ids == ("E1", "E2")
    assert math.isclose(res.paths[0].total_length_m, 15.0)
    assert math.isclose(res.paths[0].total_elevation_change_m, 3.0)
    assert math.isclose(res.get_node("C2").elevation_m, 0.5)
    assert len(res.outgoing_edges("J1")) == 3
    assert len(res.incoming_edges("J1")) == 1

    with pytest.raises(KeyError):
        res.get_node("UNKNOWN")
    with pytest.raises(KeyError):
        res.get_edge("UNKNOWN")
    with pytest.raises(KeyError):
        res.incoming_edges("UNKNOWN")
    with pytest.raises(KeyError):
        res.outgoing_edges("UNKNOWN")


def test_converging_tree_three_sources_to_one_sink() -> None:
    pipe = _steel_pipe()
    net = ZoneNetworkInputSI(
        zone=PipelineZone.SUCTION,
        fluid_name="R717",
        nodes=(
            NetworkNodeInputSI("A1", NodeRole.SOURCE),
            NetworkNodeInputSI("A2", NodeRole.SOURCE),
            NetworkNodeInputSI("A3", NodeRole.SOURCE),
            NetworkNodeInputSI("M1", NodeRole.JUNCTION),
            NetworkNodeInputSI("COMP", NodeRole.SINK),
        ),
        edges=(
            NetworkEdgeInputSI("E1", "A1", "M1", pipe, length_m=4.0, elevation_change_m=1.0),
            NetworkEdgeInputSI("E2", "A2", "M1", pipe, length_m=5.0, elevation_change_m=2.0),
            NetworkEdgeInputSI("E3", "A3", "M1", pipe, length_m=6.0, elevation_change_m=-1.0),
            NetworkEdgeInputSI("E4", "M1", "COMP", pipe, length_m=10.0, elevation_change_m=-3.0),
        ),
    )

    res = validate_zone_network_si(net)

    assert res.archetype == TreeArchetype.CONVERGING
    assert res.root_node_id == "COMP"
    assert res.leaf_node_ids == ("A1", "A2", "A3")
    assert res.paths[0].node_ids == ("A1", "M1", "COMP")
    assert res.paths[0].edge_ids == ("E1", "E4")
    assert math.isclose(res.paths[0].total_length_m, 14.0)
    assert math.isclose(res.paths[0].total_elevation_change_m, -2.0)
    assert math.isclose(res.get_node("COMP").elevation_m, 0.0)
    assert math.isclose(res.get_node("M1").elevation_m, 3.0)
    assert math.isclose(res.get_node("A1").elevation_m, 2.0)


def test_series_chain_archetype_hint_and_secondary_fluid() -> None:
    pipe = _copper_pipe()
    base_nodes = (
        NetworkNodeInputSI("N1", NodeRole.SOURCE),
        NetworkNodeInputSI("N2", NodeRole.THROUGH),
        NetworkNodeInputSI("N3", NodeRole.SINK),
    )
    base_edges = (
        NetworkEdgeInputSI("E1", "N1", "N2", pipe, length_m=5.0),
        NetworkEdgeInputSI("E2", "N2", "N3", pipe, length_m=7.0),
    )

    default_res = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SECONDARY_FLUID,
            nodes=base_nodes,
            edges=base_edges,
            secondary_fluid=SecondaryFluidSpecSI(carrier="propylene_glycol", mass_fraction=0.3),
        )
    )
    assert default_res.archetype == TreeArchetype.DIVERGING
    assert default_res.root_node_id == "N1"
    assert default_res.leaf_node_ids == ("N3",)

    conv_res = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SECONDARY_FLUID,
            nodes=base_nodes,
            edges=base_edges,
            secondary_fluid=SecondaryFluidSpecSI(carrier="water", mass_fraction=0.0),
            archetype_hint=TreeArchetype.CONVERGING,
        )
    )
    assert conv_res.archetype == TreeArchetype.CONVERGING
    assert conv_res.root_node_id == "N3"
    assert conv_res.leaf_node_ids == ("N1",)


@pytest.mark.parametrize(
    ("nodes", "edges", "fluid_name", "expected_code"),
    [
        (
            (
                NetworkNodeInputSI("A", NodeRole.SOURCE),
                NetworkNodeInputSI("B", NodeRole.SINK),
                NetworkNodeInputSI("C", NodeRole.SINK),
            ),
            (NetworkEdgeInputSI("E1", "A", "B", _steel_pipe(), length_m=5.0),),
            "R717",
            "disconnected_graph",
        ),
        (
            (
                NetworkNodeInputSI("A", NodeRole.SOURCE),
                NetworkNodeInputSI("B", NodeRole.JUNCTION),
                NetworkNodeInputSI("C", NodeRole.SINK),
            ),
            (
                NetworkEdgeInputSI("E1", "A", "B", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E2", "B", "C", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E3", "C", "A", _steel_pipe(), length_m=5.0),
            ),
            "R717",
            "cycle_detected",
        ),
        (
            (NetworkNodeInputSI("A", NodeRole.SOURCE), NetworkNodeInputSI("B", NodeRole.SINK)),
            (
                NetworkEdgeInputSI("E1", "A", "B", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E2", "B", "A", _steel_pipe(), length_m=5.0),
            ),
            "R717",
            "parallel_edge",
        ),
        (
            (NetworkNodeInputSI("A", NodeRole.SOURCE), NetworkNodeInputSI("B", NodeRole.SINK)),
            (
                NetworkEdgeInputSI("E1", "A", "B", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E2", "A", "A", _steel_pipe(), length_m=2.0),
            ),
            "R717",
            "self_loop",
        ),
        (
            (
                NetworkNodeInputSI("S1", NodeRole.SOURCE),
                NetworkNodeInputSI("J", NodeRole.JUNCTION),
                NetworkNodeInputSI("C1", NodeRole.SINK),
                NetworkNodeInputSI("C2", NodeRole.SINK),
                NetworkNodeInputSI("C3", NodeRole.SINK),
            ),
            (
                NetworkEdgeInputSI("E1", "S1", "J", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E2", "J", "C1", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E3", "J", "C2", _steel_pipe(), length_m=5.0),
                NetworkEdgeInputSI("E4", "C3", "J", _steel_pipe(), length_m=5.0),
            ),
            "R717",
            "invalid_tree_orientation",
        ),
        (
            (NetworkNodeInputSI("A", NodeRole.JUNCTION), NetworkNodeInputSI("B", NodeRole.SINK)),
            (NetworkEdgeInputSI("E1", "A", "B", _steel_pipe(), length_m=5.0),),
            "R717",
            "role_degree_mismatch",
        ),
        (
            (NetworkNodeInputSI("A", NodeRole.SOURCE), NetworkNodeInputSI("B", NodeRole.SINK)),
            (NetworkEdgeInputSI("E1", "A", "B", _copper_pipe(), length_m=5.0),),
            "R717",
            "incompatible_material",
        ),
    ],
)
def test_topology_and_material_validation_errors(
    nodes: tuple[NetworkNodeInputSI, ...],
    edges: tuple[NetworkEdgeInputSI, ...],
    fluid_name: str,
    expected_code: str,
) -> None:
    net = ZoneNetworkInputSI(
        zone=PipelineZone.LIQUID,
        fluid_name=fluid_name,
        nodes=nodes,
        edges=edges,
    )
    with pytest.raises(NetworkTopologyError) as exc_info:
        validate_zone_network_si(net)
    assert any(issue.code == expected_code for issue in exc_info.value.issues)


@pytest.mark.parametrize(
    ("bad_length", "bad_elev", "bad_zeta", "bad_heat"),
    [
        (math.nan, None, 0.0, 0.0),
        (math.inf, None, 0.0, 0.0),
        (True, None, 0.0, 0.0),
        (5.0, True, 0.0, 0.0),
        (5.0, None, math.nan, 0.0),
        (5.0, None, 0.0, math.inf),
    ],
)
def test_rejects_nan_inf_and_bool_numeric_inputs(
    bad_length: Any,
    bad_elev: Any,
    bad_zeta: Any,
    bad_heat: Any,
) -> None:
    net = ZoneNetworkInputSI(
        zone=PipelineZone.DISCHARGE,
        fluid_name="R134a",
        nodes=(
            NetworkNodeInputSI("A", NodeRole.SOURCE, elevation_m=bad_elev),
            NetworkNodeInputSI("B", NodeRole.SINK),
        ),
        edges=(
            NetworkEdgeInputSI(
                "E1",
                "A",
                "B",
                _steel_pipe(),
                length_m=bad_length,
                zeta_extra=bad_zeta,
                ambient_heat_w=bad_heat,
            ),
        ),
    )
    with pytest.raises(NetworkTopologyError):
        validate_zone_network_si(net)


def test_elevation_derivation_propagation_and_conflicts() -> None:
    pipe = _steel_pipe()

    derived = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R134a",
            nodes=(
                NetworkNodeInputSI("A", NodeRole.SOURCE, elevation_m=2.0),
                NetworkNodeInputSI("B", NodeRole.SINK, elevation_m=5.5),
            ),
            edges=(NetworkEdgeInputSI("E1", "A", "B", pipe, length_m=10.0),),
        )
    )
    assert math.isclose(derived.get_edge("E1").elevation_change_m, 3.5)

    with pytest.raises(NetworkTopologyError) as direct_err:
        validate_zone_network_si(
            ZoneNetworkInputSI(
                zone=PipelineZone.LIQUID,
                fluid_name="R134a",
                nodes=(
                    NetworkNodeInputSI("A", NodeRole.SOURCE, elevation_m=0.0),
                    NetworkNodeInputSI("B", NodeRole.SINK, elevation_m=2.0),
                ),
                edges=(
                    NetworkEdgeInputSI(
                        "E1",
                        "A",
                        "B",
                        pipe,
                        length_m=10.0,
                        elevation_change_m=2.0 + 2.0 * ELEVATION_CONSISTENCY_TOL_M,
                    ),
                ),
            )
        )
    assert any(i.code == "elevation_inconsistency" for i in direct_err.value.issues)

    with pytest.raises(NetworkTopologyError) as indirect_err:
        validate_zone_network_si(
            ZoneNetworkInputSI(
                zone=PipelineZone.LIQUID,
                fluid_name="R134a",
                nodes=(
                    NetworkNodeInputSI("A", NodeRole.SOURCE, elevation_m=0.0),
                    NetworkNodeInputSI("B", NodeRole.THROUGH, elevation_m=None),
                    NetworkNodeInputSI("C", NodeRole.SINK, elevation_m=10.0),
                ),
                edges=(
                    NetworkEdgeInputSI("E1", "A", "B", pipe, length_m=10.0, elevation_change_m=2.0),
                    NetworkEdgeInputSI("E2", "B", "C", pipe, length_m=10.0, elevation_change_m=3.0),
                ),
            )
        )
    assert any(i.code == "elevation_inconsistency" for i in indirect_err.value.issues)

    with pytest.raises(NetworkTopologyError) as geom_err:
        validate_zone_network_si(
            ZoneNetworkInputSI(
                zone=PipelineZone.LIQUID,
                fluid_name="R134a",
                nodes=(
                    NetworkNodeInputSI("A", NodeRole.SOURCE, elevation_m=0.0),
                    NetworkNodeInputSI("B", NodeRole.SINK),
                ),
                edges=(
                    NetworkEdgeInputSI("E1", "A", "B", pipe, length_m=3.0, elevation_change_m=3.1),
                ),
            )
        )
    assert any(i.code == "elevation_exceeds_length" for i in geom_err.value.issues)


@st.composite
def _random_tree_strategy(
    draw: st.DrawFn,
    forced_archetype: TreeArchetype | None = None,
) -> tuple[ZoneNetworkInputSI, tuple[int, ...], tuple[int, ...]]:
    n_nodes = draw(st.integers(min_value=2, max_value=12))
    archetype = (
        forced_archetype
        if forced_archetype is not None
        else draw(st.sampled_from((TreeArchetype.DIVERGING, TreeArchetype.CONVERGING)))
    )
    parents = [draw(st.integers(min_value=0, max_value=i - 1)) for i in range(1, n_nodes)]
    child_counts = [0] * n_nodes
    for p in parents:
        child_counts[p] += 1

    pipe = _steel_pipe()
    nodes: list[NetworkNodeInputSI] = []
    for idx in range(n_nodes):
        if archetype == TreeArchetype.DIVERGING:
            if idx == 0:
                role = NodeRole.SOURCE
            elif child_counts[idx] == 0:
                role = NodeRole.SINK
            elif child_counts[idx] == 1:
                role = NodeRole.THROUGH
            else:
                role = NodeRole.JUNCTION
        else:
            if idx == 0:
                role = NodeRole.SINK
            elif child_counts[idx] == 0:
                role = NodeRole.SOURCE
            elif child_counts[idx] == 1:
                role = NodeRole.THROUGH
            else:
                role = NodeRole.JUNCTION
        nodes.append(NetworkNodeInputSI(node_id=f"N{idx:02d}", role=role))

    edges: list[NetworkEdgeInputSI] = []
    for edge_idx, parent_idx in enumerate(parents, start=1):
        length = draw(
            st.floats(min_value=0.5, max_value=100.0, allow_nan=False, allow_infinity=False)
        )
        slope = draw(
            st.floats(min_value=-0.95, max_value=0.95, allow_nan=False, allow_infinity=False)
        )
        dz = length * slope
        src = f"N{parent_idx:02d}" if archetype == TreeArchetype.DIVERGING else f"N{edge_idx:02d}"
        dst = f"N{edge_idx:02d}" if archetype == TreeArchetype.DIVERGING else f"N{parent_idx:02d}"
        edges.append(
            NetworkEdgeInputSI(
                edge_id=f"E{edge_idx:02d}",
                source_node_id=src,
                target_node_id=dst,
                pipe=pipe,
                length_m=length,
                elevation_change_m=dz,
            )
        )

    hint = archetype if n_nodes == 2 or all(c <= 1 for c in child_counts) else None
    net = ZoneNetworkInputSI(
        zone=PipelineZone.LIQUID,
        fluid_name="R717",
        nodes=tuple(nodes),
        edges=tuple(edges),
        archetype_hint=hint,
    )
    node_perm = tuple(draw(st.permutations(range(n_nodes))))
    edge_perm = tuple(draw(st.permutations(range(len(edges)))))
    return net, node_perm, edge_perm


@settings(max_examples=50, deadline=None)
@given(_random_tree_strategy())
def test_property_tree_invariants_and_permutation_invariance(
    data: tuple[ZoneNetworkInputSI, tuple[int, ...], tuple[int, ...]],
) -> None:
    net, node_perm, edge_perm = data
    res = validate_zone_network_si(net)

    assert len(res.edges) == len(res.nodes) - 1
    assert len(res.paths) == len(res.leaf_node_ids)

    pos = {nid: idx for idx, nid in enumerate(res.topological_node_order)}
    for eid in res.topological_edge_order:
        edge = res.get_edge(eid)
        assert pos[edge.source_node_id] < pos[edge.target_node_id]

    for path in res.paths:
        dz_sum = sum(res.get_edge(eid).elevation_change_m for eid in path.edge_ids)
        end_z = res.get_node(path.node_ids[-1]).elevation_m
        start_z = res.get_node(path.node_ids[0]).elevation_m
        z_diff = end_z - start_z
        assert abs(dz_sum - z_diff) <= 1e-11
        assert abs(path.total_elevation_change_m - z_diff) <= 1e-11

    permuted = ZoneNetworkInputSI(
        zone=net.zone,
        fluid_name=net.fluid_name,
        nodes=tuple(net.nodes[i] for i in node_perm),
        edges=tuple(net.edges[i] for i in edge_perm),
        archetype_hint=net.archetype_hint,
    )
    assert validate_zone_network_si(permuted) == res


@settings(max_examples=50, deadline=None)
@given(_random_tree_strategy(forced_archetype=TreeArchetype.DIVERGING))
def test_property_reversal_maps_diverging_to_converging(
    data: tuple[ZoneNetworkInputSI, tuple[int, ...], tuple[int, ...]],
) -> None:
    div_net, _, _ = data
    div_res = validate_zone_network_si(div_net)

    role_swap = {
        NodeRole.SOURCE: NodeRole.SINK,
        NodeRole.SINK: NodeRole.SOURCE,
        NodeRole.THROUGH: NodeRole.THROUGH,
        NodeRole.JUNCTION: NodeRole.JUNCTION,
    }
    rev_net = ZoneNetworkInputSI(
        zone=div_net.zone,
        fluid_name=div_net.fluid_name,
        nodes=tuple(
            NetworkNodeInputSI(
                node_id=n.node_id,
                role=role_swap[n.role],
                label=n.label,
                elevation_m=n.elevation_m,
            )
            for n in div_net.nodes
        ),
        edges=tuple(
            NetworkEdgeInputSI(
                edge_id=e.edge_id,
                source_node_id=e.target_node_id,
                target_node_id=e.source_node_id,
                pipe=e.pipe,
                length_m=e.length_m,
                elevation_change_m=(
                    None if e.elevation_change_m is None else -e.elevation_change_m
                ),
                fittings=e.fittings,
                area_changes=e.area_changes,
                zeta_extra=e.zeta_extra,
                ambient_heat_w=e.ambient_heat_w,
            )
            for e in div_net.edges
        ),
        archetype_hint=TreeArchetype.CONVERGING,
    )
    conv_res = validate_zone_network_si(rev_net)

    assert conv_res.archetype == TreeArchetype.CONVERGING
    assert conv_res.root_node_id == div_res.root_node_id
    assert conv_res.leaf_node_ids == div_res.leaf_node_ids
    for edge in div_res.edges:
        rev_edge = conv_res.get_edge(edge.edge_id)
        assert math.isclose(rev_edge.elevation_change_m, -edge.elevation_change_m, abs_tol=1e-12)