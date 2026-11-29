import math
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.network_balance import (
    LeafFlowBoundarySI,
    NetworkBalanceError,
    NetworkBalanceInputSI,
    PartLoadMode,
    solve_network_balance_si,
)
from coolnet.core.network_topology import (
    NetworkEdgeInputSI,
    NetworkNodeInputSI,
    NodeRole,
    TreeArchetype,
    ValidatedZoneNetworkSI,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.refrigeration_diag import PipelineZone


def _pipe(pipe_id: str = "DN25", inner_d: float = 0.0285) -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="carbon_steel",
        material_name="Carbon Steel",
        label=pipe_id,
        outer_diameter_m=inner_d + 0.005,
        wall_thickness_m=0.0025,
        inner_diameter_m=inner_d,
        roughness_m=4.5e-5,
        material_density_kg_m3=7850.0,
        max_pressure_pa=4.0e6,
        incompatible_fluids=(),
    )


def _diverging_three_sinks_net() -> ValidatedZoneNetworkSI:
    p = _pipe()
    return validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R717",
            nodes=(
                NetworkNodeInputSI("S1", NodeRole.SOURCE),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION),
                NetworkNodeInputSI("C1", NodeRole.SINK),
                NetworkNodeInputSI("C2", NodeRole.SINK),
                NetworkNodeInputSI("C3", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("E_MAIN", "S1", "J1", p, length_m=10.0, ambient_heat_w=600.0),
                NetworkEdgeInputSI("E1", "J1", "C1", p, length_m=5.0, ambient_heat_w=200.0),
                NetworkEdgeInputSI("E2", "J1", "C2", p, length_m=5.0, ambient_heat_w=400.0),
                NetworkEdgeInputSI("E3", "J1", "C3", p, length_m=5.0, ambient_heat_w=150.0),
            ),
        )
    )


def test_diverging_network_modes_enthalpy_and_inactive_heat_warning() -> None:
    net = _diverging_three_sinks_net()
    leaves = (
        LeafFlowBoundarySI("C1", nominal_mass_flow_kg_s=0.2, min_load_fraction=0.5),
        LeafFlowBoundarySI("C2", nominal_mass_flow_kg_s=0.4, min_load_fraction=0.3),
        LeafFlowBoundarySI("C3", nominal_mass_flow_kg_s=0.0, min_load_fraction=0.4),
    )

    prop = solve_network_balance_si(
        NetworkBalanceInputSI(
            network=net,
            leaf_boundaries=leaves,
            root_enthalpy_j_kg=300_000.0,
            part_load_mode=PartLoadMode.PROPORTIONAL,
            zone_min_load_fraction=0.25,
        )
    )
    assert not prop.is_idle
    assert math.isclose(prop.total_nominal_mass_flow_kg_s, 0.6)
    assert math.isclose(prop.total_min_mass_flow_kg_s, 0.15)
    assert math.isclose(prop.get_edge("E_MAIN").min_mass_flow_kg_s, 0.15)
    assert math.isclose(prop.get_edge("E_MAIN").effective_min_load_fraction, 0.25)
    assert not prop.get_edge("E3").is_active
    assert prop.get_edge("E3").min_mass_flow_kg_s == 0.0
    assert prop.get_edge("E3").effective_min_load_fraction == 1.0
    assert math.isclose(prop.get_node("J1").enthalpy_j_kg, 301_000.0)
    assert math.isclose(prop.get_node("C1").enthalpy_j_kg, 302_000.0)
    assert math.isclose(prop.get_node("C2").enthalpy_j_kg, 302_000.0)
    assert math.isclose(prop.get_node("C3").enthalpy_j_kg, 301_000.0)
    assert any(w.code == "inactive_edge_heat_ignored" and w.field == "E3" for w in prop.warnings)

    ssd = solve_network_balance_si(
        NetworkBalanceInputSI(
            network=net,
            leaf_boundaries=leaves,
            root_enthalpy_j_kg=300_000.0,
            part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
        )
    )
    # C1 min = 0.2 * 0.5 = 0.10 kg/s; C2 min = 0.4 * 0.3 = 0.12 kg/s -> smallest = 0.10 kg/s.
    assert math.isclose(ssd.total_min_mass_flow_kg_s, 0.10)
    assert math.isclose(ssd.get_edge("E_MAIN").min_mass_flow_kg_s, 0.10)
    assert math.isclose(ssd.get_edge("E_MAIN").effective_min_load_fraction, 0.10 / 0.6)
    assert math.isclose(ssd.get_edge("E2").min_mass_flow_kg_s, 0.12)

    with pytest.raises(KeyError):
        ssd.get_node("MISSING")
    with pytest.raises(KeyError):
        ssd.get_edge("MISSING")


def test_converging_network_mass_and_enthalpy_mixing() -> None:
    p = _pipe()
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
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
                NetworkEdgeInputSI("E1", "A1", "M1", p, length_m=5.0, ambient_heat_w=100.0),
                NetworkEdgeInputSI("E2", "A2", "M1", p, length_m=5.0, ambient_heat_w=300.0),
                NetworkEdgeInputSI("E3", "A3", "M1", p, length_m=5.0, ambient_heat_w=0.0),
                NetworkEdgeInputSI("E4", "M1", "COMP", p, length_m=8.0, ambient_heat_w=400.0),
            ),
        )
    )
    res = solve_network_balance_si(
        NetworkBalanceInputSI(
            network=net,
            leaf_boundaries=(
                LeafFlowBoundarySI("A1", 0.1, min_load_fraction=0.5, inlet_enthalpy_j_kg=1_400_000),
                LeafFlowBoundarySI("A2", 0.3, min_load_fraction=0.4, inlet_enthalpy_j_kg=1_500_000),
                LeafFlowBoundarySI("A3", 0.0, min_load_fraction=1.0, inlet_enthalpy_j_kg=None),
            ),
            part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
        )
    )
    assert math.isclose(res.total_nominal_mass_flow_kg_s, 0.4)
    assert math.isclose(res.total_min_mass_flow_kg_s, 0.05)
    # h_out(E1)=1401e3, h_out(E2)=1501e3 -> mixed = (0.1*1401e3 + 0.3*1501e3) / 0.4 = 1476e3
    assert math.isclose(res.get_node("M1").enthalpy_j_kg, 1_476_000.0)
    assert math.isclose(res.get_node("COMP").enthalpy_j_kg, 1_477_000.0)
    assert math.isclose(res.get_node("A3").enthalpy_j_kg, 1_450_000.0)


def test_idle_network_root_check_and_through_area_change_dedup() -> None:
    p_in = _pipe("DN40", inner_d=0.040)
    p_out = _pipe("DN25", inner_d=0.025)
    explicit_ac = AreaChangeSpecSI(
        inlet_diameter_m=0.040, outlet_diameter_m=0.025, cone_angle_deg=30.0
    )

    net_auto = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R717",
            nodes=(
                NetworkNodeInputSI("N1", NodeRole.SOURCE),
                NetworkNodeInputSI("N2", NodeRole.THROUGH),
                NetworkNodeInputSI("N3", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("E1", "N1", "N2", p_in, length_m=4.0),
                NetworkEdgeInputSI("E2", "N2", "N3", p_out, length_m=4.0),
            ),
        )
    )
    idle_res = solve_network_balance_si(
        NetworkBalanceInputSI(
            network=net_auto,
            leaf_boundaries=(LeafFlowBoundarySI("N3", nominal_mass_flow_kg_s=0.0),),
            root_enthalpy_j_kg=250_000.0,
            root_check_mass_flow_kg_s=0.0,
            auto_node_area_changes=True,
        )
    )
    assert idle_res.is_idle
    assert idle_res.total_nominal_mass_flow_kg_s == 0.0
    assert idle_res.total_min_mass_flow_kg_s == 0.0
    assert idle_res.get_edge("E2").effective_area_changes == (
        AreaChangeSpecSI(inlet_diameter_m=0.040, outlet_diameter_m=0.025, cone_angle_deg=180.0),
    )

    net_explicit = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R717",
            nodes=(
                NetworkNodeInputSI("N1", NodeRole.SOURCE),
                NetworkNodeInputSI("N2", NodeRole.THROUGH),
                NetworkNodeInputSI("N3", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("E1", "N1", "N2", p_in, length_m=4.0),
                NetworkEdgeInputSI(
                    "E2", "N2", "N3", p_out, length_m=4.0, area_changes=(explicit_ac,)
                ),
            ),
        )
    )
    dedup_res = solve_network_balance_si(
        NetworkBalanceInputSI(
            network=net_explicit,
            leaf_boundaries=(LeafFlowBoundarySI("N3", nominal_mass_flow_kg_s=0.5),),
            root_enthalpy_j_kg=250_000.0,
            root_check_mass_flow_kg_s=0.5,
            auto_node_area_changes=True,
        )
    )
    assert dedup_res.get_edge("E2").effective_area_changes == (explicit_ac,)

    with pytest.raises(NetworkBalanceError) as mismatch_err:
        solve_network_balance_si(
            NetworkBalanceInputSI(
                network=net_explicit,
                leaf_boundaries=(LeafFlowBoundarySI("N3", nominal_mass_flow_kg_s=0.5),),
                root_enthalpy_j_kg=250_000.0,
                root_check_mass_flow_kg_s=0.55,
            )
        )
    assert any(i.code == "root_flow_mismatch" for i in mismatch_err.value.issues)


@pytest.mark.parametrize(
    ("leaves", "root_h", "zone_frac", "expected_code"),
    [
        (
            (LeafFlowBoundarySI("C1", 0.2), LeafFlowBoundarySI("C2", 0.2)),
            300_000.0,
            1.0,
            "missing_leaf_boundary",
        ),
        (
            (
                LeafFlowBoundarySI("C1", 0.2),
                LeafFlowBoundarySI("C1", 0.2),
                LeafFlowBoundarySI("C2", 0.2),
                LeafFlowBoundarySI("C3", 0.2),
            ),
            300_000.0,
            1.0,
            "duplicate_leaf_boundary",
        ),
        (
            (
                LeafFlowBoundarySI("C1", 0.2),
                LeafFlowBoundarySI("C2", 0.2),
                LeafFlowBoundarySI("C3", 0.2),
            ),
            None,
            1.0,
            "missing_root_enthalpy",
        ),
        (
            (
                LeafFlowBoundarySI("C1", -0.1),
                LeafFlowBoundarySI("C2", 0.2),
                LeafFlowBoundarySI("C3", 0.2),
            ),
            300_000.0,
            1.0,
            "invalid_mass_flow",
        ),
        (
            (
                LeafFlowBoundarySI("C1", 0.2),
                LeafFlowBoundarySI("C2", 0.2),
                LeafFlowBoundarySI("C3", 0.2),
            ),
            300_000.0,
            0.0,
            "invalid_fraction",
        ),
    ],
)
def test_validation_error_cases(
    leaves: tuple[LeafFlowBoundarySI, ...],
    root_h: float | None,
    zone_frac: float,
    expected_code: str,
) -> None:
    net = _diverging_three_sinks_net()
    with pytest.raises(NetworkBalanceError) as exc_info:
        solve_network_balance_si(
            NetworkBalanceInputSI(
                network=net,
                leaf_boundaries=leaves,
                root_enthalpy_j_kg=root_h,
                zone_min_load_fraction=zone_frac,
            )
        )
    assert any(i.code == expected_code for i in exc_info.value.issues)


@pytest.mark.parametrize("bad_val", [math.nan, math.inf, -math.inf, True])
def test_rejects_nan_inf_and_bool_inputs(bad_val: Any) -> None:
    net = _diverging_three_sinks_net()
    with pytest.raises(NetworkBalanceError):
        solve_network_balance_si(
            NetworkBalanceInputSI(
                network=net,
                leaf_boundaries=(
                    LeafFlowBoundarySI("C1", bad_val),
                    LeafFlowBoundarySI("C2", 0.2),
                    LeafFlowBoundarySI("C3", 0.2),
                ),
                root_enthalpy_j_kg=300_000.0,
            )
        )


@st.composite
def _random_balanced_case(draw: st.DrawFn) -> NetworkBalanceInputSI:
    n_nodes = draw(st.integers(min_value=2, max_value=12))
    archetype = draw(st.sampled_from((TreeArchetype.DIVERGING, TreeArchetype.CONVERGING)))
    parents = [draw(st.integers(min_value=0, max_value=i - 1)) for i in range(1, n_nodes)]
    child_counts = [0] * n_nodes
    for p in parents:
        child_counts[p] += 1

    pipe = _pipe()
    nodes: list[NetworkNodeInputSI] = []
    for idx in range(n_nodes):
        if archetype == TreeArchetype.DIVERGING:
            role = (
                NodeRole.SOURCE
                if idx == 0
                else NodeRole.SINK
                if child_counts[idx] == 0
                else NodeRole.THROUGH
                if child_counts[idx] == 1
                else NodeRole.JUNCTION
            )
        else:
            role = (
                NodeRole.SINK
                if idx == 0
                else NodeRole.SOURCE
                if child_counts[idx] == 0
                else NodeRole.THROUGH
                if child_counts[idx] == 1
                else NodeRole.JUNCTION
            )
        nodes.append(NetworkNodeInputSI(node_id=f"N{idx:02d}", role=role))

    edges: list[NetworkEdgeInputSI] = []
    for edge_idx, parent_idx in enumerate(parents, start=1):
        heat = draw(
            st.floats(min_value=-2000.0, max_value=2000.0, allow_nan=False, allow_infinity=False)
        )
        src = f"N{parent_idx:02d}" if archetype == TreeArchetype.DIVERGING else f"N{edge_idx:02d}"
        dst = f"N{edge_idx:02d}" if archetype == TreeArchetype.DIVERGING else f"N{parent_idx:02d}"
        edges.append(
            NetworkEdgeInputSI(
                edge_id=f"E{edge_idx:02d}",
                source_node_id=src,
                target_node_id=dst,
                pipe=pipe,
                length_m=5.0,
                ambient_heat_w=heat,
            )
        )

    hint = archetype if n_nodes == 2 or all(c <= 1 for c in child_counts) else None
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R717",
            nodes=tuple(nodes),
            edges=tuple(edges),
            archetype_hint=hint,
        )
    )

    boundaries: list[LeafFlowBoundarySI] = []
    for leaf_id in net.leaf_node_ids:
        m_flow = draw(
            st.one_of(
                st.just(0.0),
                st.floats(min_value=0.01, max_value=5.0, allow_nan=False, allow_infinity=False),
            )
        )
        frac = draw(
            st.floats(min_value=0.05, max_value=1.0, allow_nan=False, allow_infinity=False)
        )
        h_leaf = draw(
            st.floats(
                min_value=200_000.0, max_value=1_600_000.0, allow_nan=False, allow_infinity=False
            )
        )
        boundaries.append(
            LeafFlowBoundarySI(
                node_id=leaf_id,
                nominal_mass_flow_kg_s=m_flow,
                min_load_fraction=frac,
                inlet_enthalpy_j_kg=h_leaf if archetype == TreeArchetype.CONVERGING else None,
            )
        )

    root_h = (
        draw(
            st.floats(
                min_value=200_000.0, max_value=1_600_000.0, allow_nan=False, allow_infinity=False
            )
        )
        if archetype == TreeArchetype.DIVERGING
        else None
    )
    return NetworkBalanceInputSI(
        network=net,
        leaf_boundaries=tuple(boundaries),
        root_enthalpy_j_kg=root_h,
        part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
    )


@settings(max_examples=50, deadline=None)
@given(_random_balanced_case())
def test_property_mass_energy_and_smallest_device_invariants(
    req: NetworkBalanceInputSI,
) -> None:
    res = solve_network_balance_si(req)
    net = req.network

    # 1. Nodal mass conservation on every internal node.
    for t_node in net.nodes:
        if t_node.in_degree > 0 and t_node.out_degree > 0:
            in_edges = net.incoming_edges(t_node.node_id)
            out_edges = net.outgoing_edges(t_node.node_id)
            m_in = sum(res.get_edge(e.edge_id).nominal_mass_flow_kg_s for e in in_edges)
            m_out = sum(res.get_edge(e.edge_id).nominal_mass_flow_kg_s for e in out_edges)
            assert abs(m_in - m_out) <= 1e-11

    # 2. Global energy conservation across sources, active edge heats, and sinks.
    e_in = sum(
        n.nominal_mass_flow_kg_s * n.enthalpy_j_kg
        for n in res.nodes
        if net.get_node(n.node_id).in_degree == 0
    )
    q_act = sum(
        net.get_edge(e.edge_id).ambient_heat_w for e in res.edges if e.is_active
    )
    e_out = sum(
        n.nominal_mass_flow_kg_s * n.enthalpy_j_kg
        for n in res.nodes
        if net.get_node(n.node_id).out_degree == 0
    )
    scale = max(1.0, abs(e_in), abs(e_out), abs(q_act))
    assert abs((e_in + q_act) - e_out) <= 1e-11 * scale

    # 3. Part-load bounds in SMALLEST_SINGLE_DEVICE mode.
    for edge in res.edges:
        if edge.is_active:
            assert 0.0 < edge.min_mass_flow_kg_s <= edge.nominal_mass_flow_kg_s + 1e-15
            assert 0.0 < edge.effective_min_load_fraction <= 1.0 + 1e-15
        else:
            assert edge.min_mass_flow_kg_s == 0.0
            assert edge.effective_min_load_fraction == 1.0