"""Unit and property-based tests for coolnet.core.network_solver."""

from __future__ import annotations

from dataclasses import MISSING, fields

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_solver import (
    DEFAULT_NETWORK_PRESSURE_TOL_PA,
    LeafPressureLimitSI,
    LeafThermalBoundarySI,
    NetworkInfeasibleBoundaryError,
    NetworkPressureMode,
    NetworkSolverError,
    ThermalBoundarySpecSI,
    ZoneNetworkSolverInputSI,
    solve_zone_network_si,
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
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.validation import ValidationSeverity


def _make_pipe(pipe_id: str, inner_d_m: float, roughness_m: float = 1.5e-6) -> PipeSnapshotSI:
    wall_m = 0.0015
    known: dict[str, object] = {
        "pipe_id": pipe_id,
        "material_id": "cu",
        "material_name": "Copper",
        "label": pipe_id,
        "outer_diameter_m": inner_d_m + 2.0 * wall_m,
        "wall_thickness_m": wall_m,
        "inner_diameter_m": inner_d_m,
        "roughness_m": roughness_m,
        "material_density_kg_m3": 8960.0,
        "max_pressure_pa": 4.5e6,
    }
    kwargs: dict[str, object] = {}
    for f in fields(PipeSnapshotSI):
        if f.name in known:
            kwargs[f.name] = known[f.name]
        elif f.default is not MISSING or f.default_factory is not MISSING:
            continue
        elif "temp" in f.name and "min" in f.name:
            kwargs[f.name] = 200.0
        elif "temp" in f.name:
            kwargs[f.name] = 450.0
        elif f.type in (float, "float"):
            kwargs[f.name] = 1.0
        elif f.type in (int, "int"):
            kwargs[f.name] = 1
        elif f.type in (bool, "bool"):
            kwargs[f.name] = True
        else:
            kwargs[f.name] = "std"
    return PipeSnapshotSI(**kwargs)  # type: ignore[arg-type]


def _build_diverging_tree(
    zone: PipelineZone = PipelineZone.LIQUID,
    fluid_name: str | None = "R134a",
    secondary_fluid: SecondaryFluidSpecSI | None = None,
    len_main: float = 8.0,
    len_a: float = 14.0,
    len_b: float = 5.0,
    elev_a: float = 3.0,
    elev_b: float = -1.5,
    d_main: float = 0.020,
    d_branch: float = 0.014,
    q_a_w: float = 0.0,
    q_b_w: float = 0.0,
) -> ValidatedZoneNetworkSI:
    p_main = _make_pipe("p_main", d_main)
    p_br = _make_pipe("p_br", d_branch)
    return validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=zone,
            fluid_name=fluid_name,
            secondary_fluid=secondary_fluid,
            archetype_hint=TreeArchetype.DIVERGING,
            nodes=(
                NetworkNodeInputSI("SRC", NodeRole.SOURCE, elevation_m=0.0),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION),
                NetworkNodeInputSI("LEAF_A", NodeRole.SINK),
                NetworkNodeInputSI("LEAF_B", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("E_MAIN", "SRC", "J1", p_main, len_main, 0.0),
                NetworkEdgeInputSI(
                    "E_A", "J1", "LEAF_A", p_br, len_a, elev_a, ambient_heat_w=q_a_w
                ),
                NetworkEdgeInputSI(
                    "E_B", "J1", "LEAF_B", p_br, len_b, elev_b, ambient_heat_w=q_b_w
                ),
            ),
        )
    )


def _build_converging_tree(
    zone: PipelineZone = PipelineZone.SUCTION,
    fluid_name: str | None = "R134a",
    len_a: float = 12.0,
    len_b: float = 6.0,
    len_main: float = 10.0,
    elev_a: float = 1.5,
    elev_b: float = 0.0,
    d_branch: float = 0.026,
    d_main: float = 0.034,
) -> ValidatedZoneNetworkSI:
    p_br = _make_pipe("p_br", d_branch)
    p_main = _make_pipe("p_main", d_main)
    return validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=zone,
            fluid_name=fluid_name,
            archetype_hint=TreeArchetype.CONVERGING,
            nodes=(
                NetworkNodeInputSI("EVAP_A", NodeRole.SOURCE),
                NetworkNodeInputSI("EVAP_B", NodeRole.SOURCE),
                NetworkNodeInputSI("COLL", NodeRole.JUNCTION),
                NetworkNodeInputSI("COMP", NodeRole.SINK, elevation_m=0.0),
            ),
            edges=(
                NetworkEdgeInputSI("E_A", "EVAP_A", "COLL", p_br, len_a, elev_a),
                NetworkEdgeInputSI("E_B", "EVAP_B", "COLL", p_br, len_b, elev_b),
                NetworkEdgeInputSI("E_MAIN", "COLL", "COMP", p_main, len_main, 0.0),
            ),
        )
    )


def test_r1_liquid_r134a_and_chilled_water_secondary_fluid() -> None:
    net_liq = _build_diverging_tree()
    res_liq = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_liq,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("LEAF_A", 0.045),
                LeafFlowBoundarySI("LEAF_B", 0.030),
            ),
            root_pressure_pa=950_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=8.0),
        )
    )
    assert res_liq.iterations == 1
    assert res_liq.max_pressure_residual_pa < 1e-4
    assert res_liq.get_node("LEAF_A").p_abs_pa < res_liq.get_node("J1").p_abs_pa
    # LEAF_B goes downward (-1.5 m) with smaller flow so it has higher pressure than LEAF_A
    assert res_liq.get_node("LEAF_B").p_abs_pa > res_liq.get_node("LEAF_A").p_abs_pa
    assert res_liq.get_edge("E_MAIN").single_phase_result is not None
    with pytest.raises(KeyError):
        res_liq.get_node("MISSING")
    with pytest.raises(KeyError):
        res_liq.get_edge("MISSING")

    net_water = _build_diverging_tree(
        zone=PipelineZone.SECONDARY_FLUID,
        fluid_name=None,
        secondary_fluid=SecondaryFluidSpecSI(carrier="water", mass_fraction=0.0),
        d_main=0.032,
        d_branch=0.025,
        q_a_w=3_500.0,
        q_b_w=0.0,
    )
    res_w = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_water,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("LEAF_A", 0.25),
                LeafFlowBoundarySI("LEAF_B", 0.20),
            ),
            root_pressure_pa=300_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=280.15),
        )
    )
    assert res_w.iterations == 1
    assert res_w.get_node("SRC").phase is None
    # Ambient heat gain on branch A warms water by ~ 3500 / (0.25 * 4195) ~ 3.34 K
    dt_a = res_w.get_node("LEAF_A").t_k - res_w.get_node("SRC").t_k
    assert 3.1 <= dt_a <= 3.6
    assert abs(res_w.get_node("LEAF_B").t_k - 280.15) < 0.05


def test_r2_diverging_min_leaf_pressures_and_roundtrip() -> None:
    net = _build_diverging_tree()
    flows = (LeafFlowBoundarySI("LEAF_A", 0.05), LeafFlowBoundarySI("LEAF_B", 0.03))
    r1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=920_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=7.0),
        )
    )
    r2_rt = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=flows,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=7.0),
            leaf_pressure_limits=(
                LeafPressureLimitSI("LEAF_A", r1.get_node("LEAF_A").p_abs_pa),
                LeafPressureLimitSI("LEAF_B", r1.get_node("LEAF_B").p_abs_pa),
            ),
        )
    )
    assert abs(r2_rt.root_pressure_pa - r1.root_pressure_pa) <= 2.0

    r2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=flows,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=8.0),
            leaf_pressure_limits=(
                LeafPressureLimitSI("LEAF_A", 880_000.0),
                LeafPressureLimitSI("LEAF_B", 850_000.0),
            ),
        )
    )
    res_a = r2.get_node("LEAF_A").pressure_reserve_pa
    res_b = r2.get_node("LEAF_B").pressure_reserve_pa
    assert res_a is not None and res_b is not None
    assert abs(res_a) <= DEFAULT_NETWORK_PRESSURE_TOL_PA
    assert res_b > 20_000.0


def test_z1_converging_suction_coupling_and_enthalpy_mixing() -> None:
    net = _build_converging_tree()
    flows = (LeafFlowBoundarySI("EVAP_A", 0.030), LeafFlowBoundarySI("EVAP_B", 0.020))
    z1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=320_000.0,
            leaf_thermal_specs=(
                LeafThermalBoundarySI("EVAP_A", ThermalBoundarySpecSI(superheat_k=5.0)),
                LeafThermalBoundarySI("EVAP_B", ThermalBoundarySpecSI(superheat_k=15.0)),
            ),
        )
    )
    assert z1.iterations >= 2
    assert z1.max_pressure_residual_pa <= DEFAULT_NETWORK_PRESSURE_TOL_PA
    h_a = z1.get_node("EVAP_A").h_j_kg
    h_b = z1.get_node("EVAP_B").h_j_kg
    h_coll = z1.get_node("COLL").h_j_kg
    expected_mix = (0.030 * h_a + 0.020 * h_b) / 0.050
    assert h_coll == pytest.approx(expected_mix, abs=1e-4)

    # Explicit enthalpies -> exact in 1 iteration
    z1_fixed = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=320_000.0,
            leaf_thermal_specs=(
                LeafThermalBoundarySI("EVAP_A", ThermalBoundarySpecSI(enthalpy_j_kg=h_a)),
                LeafThermalBoundarySI("EVAP_B", ThermalBoundarySpecSI(enthalpy_j_kg=h_b)),
            ),
        )
    )
    assert z1_fixed.iterations == 1
    assert z1_fixed.get_node("EVAP_A").p_abs_pa == pytest.approx(
        z1.get_node("EVAP_A").p_abs_pa, abs=2.0
    )


def test_z2_max_leaf_pressures_and_infeasible_choking() -> None:
    net = _build_converging_tree()
    flows = (LeafFlowBoundarySI("EVAP_A", 0.030), LeafFlowBoundarySI("EVAP_B", 0.020))
    specs = (
        LeafThermalBoundarySI("EVAP_A", ThermalBoundarySpecSI(superheat_k=6.0)),
        LeafThermalBoundarySI("EVAP_B", ThermalBoundarySpecSI(superheat_k=10.0)),
    )
    z2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
            leaf_flows=flows,
            leaf_thermal_specs=specs,
            leaf_pressure_limits=(
                LeafPressureLimitSI("EVAP_A", 340_000.0),
                LeafPressureLimitSI("EVAP_B", 360_000.0),
            ),
        )
    )
    rev_a = z2.get_node("EVAP_A").pressure_reserve_pa
    rev_b = z2.get_node("EVAP_B").pressure_reserve_pa
    assert rev_a is not None and rev_b is not None
    assert abs(rev_a) <= DEFAULT_NETWORK_PRESSURE_TOL_PA
    assert rev_b > 15_000.0

    # Drastically undersized pipes (3 mm ID) -> physically unreachable leaf pressure limits
    tiny_net = _build_converging_tree(d_branch=0.003, d_main=0.003)
    with pytest.raises(NetworkInfeasibleBoundaryError):
        solve_zone_network_si(
            ZoneNetworkSolverInputSI(
                network=tiny_net,
                pressure_mode=NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
                leaf_flows=flows,
                leaf_thermal_specs=specs,
                leaf_pressure_limits=(
                    LeafPressureLimitSI("EVAP_A", 320_000.0),
                    LeafPressureLimitSI("EVAP_B", 320_000.0),
                ),
            )
        )


def test_two_phase_idle_network_and_junction_condensation_risk() -> None:
    tp_div = _build_diverging_tree(
        zone=PipelineZone.TWO_PHASE, d_main=0.028, d_branch=0.022, elev_a=0.5, elev_b=0.0
    )
    res_tp_r1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=tp_div,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("LEAF_A", 0.020),
                LeafFlowBoundarySI("LEAF_B", 0.015),
            ),
            root_pressure_pa=400_000.0,
            root_thermal=ThermalBoundarySpecSI(quality=0.25),
        )
    )
    assert res_tp_r1.get_edge("E_MAIN").two_phase_result is not None
    assert res_tp_r1.max_pressure_residual_pa < 1e-4

    tp_conv = _build_converging_tree(
        zone=PipelineZone.TWO_PHASE, d_branch=0.026, d_main=0.034, elev_a=0.5, elev_b=0.0
    )
    res_tp_z1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=tp_conv,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("EVAP_A", 0.018),
                LeafFlowBoundarySI("EVAP_B", 0.012),
            ),
            root_pressure_pa=350_000.0,
            leaf_thermal_specs=(
                LeafThermalBoundarySI("EVAP_A", ThermalBoundarySpecSI(quality=0.65)),
                LeafThermalBoundarySI("EVAP_B", ThermalBoundarySpecSI(quality=0.80)),
            ),
        )
    )
    assert res_tp_z1.max_pressure_residual_pa <= 1.0
    assert res_tp_z1.get_edge("E_MAIN").two_phase_result is not None

    # Full network idle -> pure hydrostatics (delta_p_tot == delta_p_stat)
    idle_res = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=_build_diverging_tree(elev_a=4.0, elev_b=-2.0),
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("LEAF_A", 0.0),
                LeafFlowBoundarySI("LEAF_B", 0.0),
            ),
            root_pressure_pa=900_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=6.0),
        )
    )
    assert idle_res.balance.is_idle is True
    for edge in idle_res.edges:
        assert edge.delta_p_lin_pa == 0.0
        assert edge.delta_p_loc_pa == 0.0
        assert edge.delta_p_acc_pa == 0.0
        assert edge.delta_p_tot_pa == pytest.approx(edge.delta_p_stat_pa, abs=1e-6)

    # Junction condensation risk in SUCTION zone when liquid slugging dominates collector
    suction_net = _build_converging_tree()
    cond_res = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=suction_net,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("EVAP_A", 0.080),
                LeafFlowBoundarySI("EVAP_B", 0.002),
            ),
            root_pressure_pa=400_000.0,
            leaf_thermal_specs=(
                LeafThermalBoundarySI("EVAP_A", ThermalBoundarySpecSI(enthalpy_j_kg=195_000.0)),
                LeafThermalBoundarySI("EVAP_B", ThermalBoundarySpecSI(superheat_k=8.0)),
            ),
        )
    )
    cond_issues = [w for w in cond_res.warnings if w.code == "junction_condensation_risk"]
    assert len(cond_issues) == 1
    assert cond_issues[0].field == "COLL"
    assert cond_issues[0].severity == ValidationSeverity.ERROR


def test_validation_rejects_invalid_inputs() -> None:
    with pytest.raises(NetworkSolverError):
        ThermalBoundarySpecSI()
    with pytest.raises(NetworkSolverError):
        ThermalBoundarySpecSI(t_k=290.0, superheat_k=5.0)
    with pytest.raises(NetworkSolverError):
        ThermalBoundarySpecSI(t_k=float("nan"))
    with pytest.raises(NetworkSolverError):
        ThermalBoundarySpecSI(t_k=True)  # type: ignore[arg-type]
    with pytest.raises(NetworkSolverError):
        ThermalBoundarySpecSI(quality=1.5)

    net = _build_diverging_tree()
    with pytest.raises(NetworkSolverError):
        solve_zone_network_si(
            ZoneNetworkSolverInputSI(
                network=net,
                pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
                leaf_flows=(
                    LeafFlowBoundarySI("LEAF_A", 0.02),
                    LeafFlowBoundarySI("LEAF_B", 0.02),
                ),
                root_pressure_pa=900_000.0,
            )
        )
    with pytest.raises(NetworkSolverError):
        solve_zone_network_si(
            ZoneNetworkSolverInputSI(
                network=net,
                pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
                leaf_flows=(
                    LeafFlowBoundarySI("LEAF_A", 0.02),
                    LeafFlowBoundarySI("LEAF_B", 0.02),
                ),
                root_pressure_pa=900_000.0,
                root_thermal=ThermalBoundarySpecSI(quality=0.4),
            )
        )


@settings(max_examples=15, deadline=None)
@given(
    m_a=st.floats(min_value=0.01, max_value=0.07, allow_nan=False, allow_infinity=False),
    m_b=st.floats(min_value=0.01, max_value=0.07, allow_nan=False, allow_infinity=False),
    len_a=st.floats(min_value=2.0, max_value=22.0, allow_nan=False, allow_infinity=False),
    len_b=st.floats(min_value=2.0, max_value=22.0, allow_nan=False, allow_infinity=False),
)
def test_prop_r1_r2_reversibility_and_pressure_continuity(
    m_a: float, m_b: float, len_a: float, len_b: float
) -> None:
    net = _build_diverging_tree(
        len_a=len_a, len_b=len_b, elev_a=1.0, elev_b=-0.5, d_main=0.022, d_branch=0.016
    )
    flows = (LeafFlowBoundarySI("LEAF_A", m_a), LeafFlowBoundarySI("LEAF_B", m_b))
    r1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=980_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=10.0),
            pressure_tol_pa=0.5,
        )
    )
    for edge in r1.edges:
        p_u = r1.get_node(edge.source_node_id).p_abs_pa
        p_v = r1.get_node(edge.target_node_id).p_abs_pa
        assert abs(p_u - p_v - edge.delta_p_tot_pa) <= 1.0

    r2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=flows,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=10.0),
            leaf_pressure_limits=(
                LeafPressureLimitSI("LEAF_A", r1.get_node("LEAF_A").p_abs_pa),
                LeafPressureLimitSI("LEAF_B", r1.get_node("LEAF_B").p_abs_pa),
            ),
            pressure_tol_pa=0.5,
        )
    )
    assert abs(r2.root_pressure_pa - r1.root_pressure_pa) <= 2.0


@settings(max_examples=15, deadline=None)
@given(
    m_a=st.floats(min_value=0.008, max_value=0.04, allow_nan=False, allow_infinity=False),
    m_b=st.floats(min_value=0.008, max_value=0.04, allow_nan=False, allow_infinity=False),
    sh_a=st.floats(min_value=4.0, max_value=16.0, allow_nan=False, allow_infinity=False),
    sh_b=st.floats(min_value=4.0, max_value=16.0, allow_nan=False, allow_infinity=False),
)
def test_prop_z1_z2_reversibility_and_reserves(
    m_a: float, m_b: float, sh_a: float, sh_b: float
) -> None:
    net = _build_converging_tree(d_branch=0.028, d_main=0.036, elev_a=0.5, elev_b=0.0)
    flows = (LeafFlowBoundarySI("EVAP_A", m_a), LeafFlowBoundarySI("EVAP_B", m_b))
    specs = (
        LeafThermalBoundarySI("EVAP_A", ThermalBoundarySpecSI(superheat_k=sh_a)),
        LeafThermalBoundarySI("EVAP_B", ThermalBoundarySpecSI(superheat_k=sh_b)),
    )
    z1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=320_000.0,
            leaf_thermal_specs=specs,
            pressure_tol_pa=0.5,
        )
    )
    z2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
            leaf_flows=flows,
            leaf_thermal_specs=specs,
            leaf_pressure_limits=(
                LeafPressureLimitSI("EVAP_A", z1.get_node("EVAP_A").p_abs_pa),
                LeafPressureLimitSI("EVAP_B", z1.get_node("EVAP_B").p_abs_pa),
            ),
            pressure_tol_pa=0.5,
        )
    )
    assert abs(z2.root_pressure_pa - z1.root_pressure_pa) <= 2.0
    reserves = [
        z2.get_node(lid).pressure_reserve_pa
        for lid in net.leaf_node_ids
        if z2.get_node(lid).is_active
    ]
    clean_reserves = [r for r in reserves if r is not None]
    assert len(clean_reserves) == 2
    assert all(r >= -1.0 for r in clean_reserves)
    assert min(clean_reserves) <= 1.0