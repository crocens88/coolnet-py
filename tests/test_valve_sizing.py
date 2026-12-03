from __future__ import annotations

from dataclasses import replace

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.catalog.losses import (
    InstalledFittingSI,
    evaluate_local_losses_si,
)
from coolnet.catalog.models import FittingSnapshotSI, LossModelType, PipeSnapshotSI
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_diagnostics import evaluate_zone_network_diagnostics_si
from coolnet.core.network_solver import (
    NetworkPressureMode,
    ThermalBoundarySpecSI,
    ZoneNetworkSolverInputSI,
    solve_zone_network_si,
)
from coolnet.core.network_topology import (
    NetworkEdgeInputSI,
    NetworkNodeInputSI,
    NodeRole,
    TreeArchetype,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.validation import MASS_FLOW_ZERO_THRESHOLD_KG_S, ValidationSeverity
from coolnet.core.valve_sizing import (
    DEFAULT_MIN_BALANCING_VALVE_DP_PA,
    DEFAULT_MIN_EXPANSION_DP_PA,
    DEFAULT_MIN_VALVE_AUTHORITY,
    KV_FLOW_FACTOR_SI,
    ExpansionBoundaryLeafInputSI,
    ValveSizingError,
    compute_kv_si,
    evaluate_liquid_expansion_boundaries_si,
    evaluate_secondary_balancing_si,
)


def _make_pipe(
    pipe_id: str,
    inner_d_m: float,
    wall_m: float = 0.0015,
    max_pressure_pa: float = 4_500_000.0,
) -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="cu",
        material_name="Copper",
        label=f"Cu-{pipe_id}",
        outer_diameter_m=inner_d_m + 2.0 * wall_m,
        wall_thickness_m=wall_m,
        inner_diameter_m=inner_d_m,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=max_pressure_pa,
    )


def _build_secondary_network_and_results(
    flows: tuple[LeafFlowBoundarySI, ...],
):
    nodes = (
        NetworkNodeInputSI("ROOT", NodeRole.SOURCE, elevation_m=0.0),
        NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
        NetworkNodeInputSI("L_CRIT", NodeRole.SINK, elevation_m=0.0),
        NetworkNodeInputSI("L_SHORT", NodeRole.SINK, elevation_m=0.0),
        NetworkNodeInputSI("L_IDLE", NodeRole.SINK, elevation_m=0.0),
    )
    edges = (
        NetworkEdgeInputSI(
            "E_MAIN", "ROOT", "J1", _make_pipe("PM", 0.032), length_m=5.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E_CRIT", "J1", "L_CRIT", _make_pipe("PC", 0.020), length_m=40.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E_SHORT",
            "J1",
            "L_SHORT",
            _make_pipe("PS", 0.025),
            length_m=4.0,
            elevation_change_m=0.0,
        ),
        NetworkEdgeInputSI(
            "E_IDLE", "J1", "L_IDLE", _make_pipe("PI", 0.025), length_m=6.0, elevation_change_m=0.0
        ),
    )
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SECONDARY_FLUID,
            nodes=nodes,
            edges=edges,
            secondary_fluid=SecondaryFluidSpecSI(carrier="water", mass_fraction=0.0),
            archetype_hint=TreeArchetype.DIVERGING,
        )
    )
    sol = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=350_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=280.15),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=net, solution=sol)
    return net, sol, diag


def _build_liquid_network_and_results():
    nodes = (
        NetworkNodeInputSI("ROOT", NodeRole.SOURCE, elevation_m=0.0),
        NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
        NetworkNodeInputSI("L1", NodeRole.SINK, elevation_m=0.0),
        NetworkNodeInputSI("L2", NodeRole.SINK, elevation_m=0.0),
        NetworkNodeInputSI("L_IDLE", NodeRole.SINK, elevation_m=0.0),
    )
    edges = (
        NetworkEdgeInputSI(
            "E_MAIN", "ROOT", "J1", _make_pipe("PM", 0.022), length_m=4.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E1", "J1", "L1", _make_pipe("P1", 0.016), length_m=10.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E2", "J1", "L2", _make_pipe("P2", 0.016), length_m=6.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E_IDLE", "J1", "L_IDLE", _make_pipe("PI", 0.016), length_m=5.0, elevation_change_m=0.0
        ),
    )
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            nodes=nodes,
            edges=edges,
            fluid_name="R134a",
            archetype_hint=TreeArchetype.DIVERGING,
        )
    )
    sol = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("L1", nominal_mass_flow_kg_s=0.05),
                LeafFlowBoundarySI("L2", nominal_mass_flow_kg_s=0.03),
                LeafFlowBoundarySI("L_IDLE", nominal_mass_flow_kg_s=0.0),
            ),
            root_pressure_pa=1_100_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=5.0),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=net, solution=sol)
    return net, sol, diag


@settings(max_examples=30, deadline=None)
@given(
    m_dot=st.floats(min_value=1e-4, max_value=5.0, allow_nan=False, allow_infinity=False),
    rho=st.floats(min_value=500.0, max_value=1500.0, allow_nan=False, allow_infinity=False),
    dp=st.floats(min_value=100.0, max_value=2_000_000.0, allow_nan=False, allow_infinity=False),
)
def test_compute_kv_si_algebraic_identity_with_local_losses(
    m_dot: float,
    rho: float,
    dp: float,
) -> None:
    kv = compute_kv_si(m_dot, rho, dp)
    assert kv > 0.0
    assert KV_FLOW_FACTOR_SI == pytest.approx(36_000.0, rel=1e-15)

    fitting = FittingSnapshotSI(
        fitting_id="V_TEST",
        name="Test Valve",
        category="valve",
        model_type=LossModelType.KV,
        parameter_value=kv,
    )
    loss_res = evaluate_local_losses_si(
        fittings=(InstalledFittingSI(fitting=fitting, count=1),),
        inner_diameter_m=0.025,
        rho_kg_m3=rho,
        mass_flow_kg_s=m_dot,
    )
    assert loss_res.delta_p_miejsc_pa == pytest.approx(dp, rel=1e-12)


def test_compute_kv_si_zero_flow_and_errors() -> None:
    assert compute_kv_si(0.0, 1000.0, 10_000.0) == 0.0
    assert compute_kv_si(MASS_FLOW_ZERO_THRESHOLD_KG_S, 1000.0, 10_000.0) == 0.0

    for bad_args in (
        (-0.1, 1000.0, 10_000.0),
        (0.1, 0.0, 10_000.0),
        (0.1, -500.0, 10_000.0),
        (0.1, 1000.0, 0.0),
        (0.1, 1000.0, -1.0),
        (float("nan"), 1000.0, 10_000.0),
        (0.1, float("inf"), 10_000.0),
        (True, 1000.0, 10_000.0),
    ):
        with pytest.raises(ValveSizingError):
            compute_kv_si(*bad_args)  # type: ignore[arg-type]


def test_secondary_balancing_default_source_low_authority_and_deficit() -> None:
    net, sol, diag = _build_secondary_network_and_results(
        (
            LeafFlowBoundarySI("L_CRIT", nominal_mass_flow_kg_s=0.35),
            LeafFlowBoundarySI("L_SHORT", nominal_mass_flow_kg_s=0.20),
            LeafFlowBoundarySI("L_IDLE", nominal_mass_flow_kg_s=0.0),
        )
    )

    res_default = evaluate_secondary_balancing_si(
        network=net,
        solution=sol,
        diagnostics=diag,
    )
    assert res_default.critical_leaf_node_id == "L_CRIT"
    assert res_default.required_source_dp_pa == pytest.approx(
        res_default.critical_path_dp_pa + DEFAULT_MIN_BALANCING_VALVE_DP_PA
    )
    assert res_default.reference_dp_pa == pytest.approx(res_default.required_source_dp_pa)
    assert res_default.is_source_dp_ok is True
    assert res_default.is_all_ok is True
    assert res_default.source_dp_deficit_pa == 0.0

    crit_branch = res_default.get_branch("L_CRIT")
    short_branch = res_default.get_branch("L_SHORT")
    idle_branch = res_default.get_branch("L_IDLE")

    assert crit_branch.is_critical is True
    assert crit_branch.throttle_delta_p_pa == pytest.approx(DEFAULT_MIN_BALANCING_VALVE_DP_PA)
    assert crit_branch.required_kv_m3_h is not None and crit_branch.required_kv_m3_h > 0.0
    assert crit_branch.valve_authority is not None
    assert crit_branch.valve_authority < DEFAULT_MIN_VALVE_AUTHORITY
    assert crit_branch.is_authority_ok is False
    assert any(
        iss.code == "LOW_VALVE_AUTHORITY" and iss.severity == ValidationSeverity.WARNING
        for iss in crit_branch.issues
    )

    assert short_branch.is_critical is False
    assert short_branch.throttle_delta_p_pa is not None
    assert short_branch.throttle_delta_p_pa > DEFAULT_MIN_BALANCING_VALVE_DP_PA
    assert short_branch.required_kv_m3_h is not None and short_branch.required_kv_m3_h > 0.0

    assert idle_branch.is_active is False
    assert idle_branch.throttle_delta_p_pa is None
    assert idle_branch.required_kv_m3_h is None
    assert idle_branch.valve_authority is None
    assert idle_branch.is_authority_ok is True

    with pytest.raises(KeyError):
        res_default.get_branch("MISSING")

    high_source_dp = res_default.critical_path_dp_pa * 2.0
    res_high = evaluate_secondary_balancing_si(
        network=net,
        solution=sol,
        diagnostics=diag,
        source_available_dp_pa=high_source_dp,
    )
    assert res_high.reference_dp_pa == pytest.approx(high_source_dp)
    assert res_high.get_branch("L_CRIT").is_authority_ok is True
    assert res_high.get_branch("L_CRIT").valve_authority == pytest.approx(0.5)
    assert res_high.issues == ()

    low_source_dp = res_default.critical_path_dp_pa - 2500.0
    assert low_source_dp > 0.0
    res_deficit = evaluate_secondary_balancing_si(
        network=net,
        solution=sol,
        diagnostics=diag,
        source_available_dp_pa=low_source_dp,
    )
    assert res_deficit.is_source_dp_ok is False
    assert res_deficit.is_all_ok is False
    assert res_deficit.source_dp_deficit_pa == pytest.approx(2500.0, rel=1e-12)
    assert res_deficit.issues[0].code == "INSUFFICIENT_SOURCE_DP"
    assert res_deficit.issues[0].severity == ValidationSeverity.ERROR
    crit_def = res_deficit.get_branch("L_CRIT")
    assert crit_def.throttle_delta_p_pa == pytest.approx(-2500.0)
    assert crit_def.required_kv_m3_h is None
    assert crit_def.valve_authority is None
    assert crit_def.is_authority_ok is False


def test_secondary_balancing_all_inactive_leaves() -> None:
    net, sol, diag = _build_secondary_network_and_results(
        (
            LeafFlowBoundarySI("L_CRIT", nominal_mass_flow_kg_s=0.0),
            LeafFlowBoundarySI("L_SHORT", nominal_mass_flow_kg_s=0.0),
            LeafFlowBoundarySI("L_IDLE", nominal_mass_flow_kg_s=0.0),
        )
    )
    res = evaluate_secondary_balancing_si(network=net, solution=sol, diagnostics=diag)
    assert res.critical_leaf_node_id is None
    assert res.critical_path_dp_pa == 0.0
    assert res.required_source_dp_pa == DEFAULT_MIN_BALANCING_VALVE_DP_PA
    assert res.reference_dp_pa == DEFAULT_MIN_BALANCING_VALVE_DP_PA
    assert res.is_source_dp_ok is True
    assert res.is_all_ok is True
    assert all(
        (not b.is_active)
        and b.throttle_delta_p_pa is None
        and b.required_kv_m3_h is None
        and b.valve_authority is None
        and b.is_authority_ok
        for b in res.branches
    )


def test_liquid_expansion_boundaries_ok_warnings_and_errors() -> None:
    net, sol, diag = _build_liquid_network_and_results()
    p_l1 = sol.get_node("L1").p_abs_pa
    p_l2 = sol.get_node("L2").p_abs_pa

    res_ok = evaluate_liquid_expansion_boundaries_si(
        network=net,
        solution=sol,
        diagnostics=diag,
        leaf_specs=(
            ExpansionBoundaryLeafInputSI(
                leaf_node_id="L1",
                p_evap_pa=350_000.0,
                cooling_capacity_w=7500.0,
                distributor_dp_pa=50_000.0,
            ),
            ExpansionBoundaryLeafInputSI(
                leaf_node_id="L2",
                p_evap_pa=p_l2 - 60_000.0,
                distributor_dp_pa=0.0,
            ),
        ),
    )
    assert res_ok.min_exp_dp_pa == DEFAULT_MIN_EXPANSION_DP_PA
    assert res_ok.is_all_ok is True

    leaf1 = res_ok.get_leaf("L1")
    assert leaf1.is_active is True
    assert leaf1.is_feed_valid is True
    assert leaf1.available_dp_pa == pytest.approx(p_l1 - 350_000.0 - 50_000.0)
    assert leaf1.equivalent_liquid_kv_m3_h is not None and leaf1.equivalent_liquid_kv_m3_h > 0.0
    assert leaf1.issues == ()

    leaf2 = res_ok.get_leaf("L2")
    assert leaf2.is_feed_valid is True
    assert leaf2.equivalent_liquid_kv_m3_h is not None and leaf2.equivalent_liquid_kv_m3_h > 0.0
    assert any(
        iss.code == "LOW_EXPANSION_DP" and iss.severity == ValidationSeverity.WARNING
        for iss in leaf2.issues
    )

    leaf_idle = res_ok.get_leaf("L_IDLE")
    assert leaf_idle.is_active is False
    assert leaf_idle.p_evap_pa is None
    assert leaf_idle.available_dp_pa is None
    assert leaf_idle.equivalent_liquid_kv_m3_h is None
    assert leaf_idle.is_feed_valid is True
    assert leaf_idle.issues == ()

    with pytest.raises(KeyError):
        res_ok.get_leaf("NO_SUCH_LEAF")

    res_non_pos = evaluate_liquid_expansion_boundaries_si(
        network=net,
        solution=sol,
        diagnostics=diag,
        leaf_specs=(
            ExpansionBoundaryLeafInputSI("L1", p_evap_pa=p_l1 + 10_000.0),
            ExpansionBoundaryLeafInputSI("L2", p_evap_pa=350_000.0),
        ),
    )
    assert res_non_pos.is_all_ok is False
    l1_bad = res_non_pos.get_leaf("L1")
    assert l1_bad.is_feed_valid is False
    assert l1_bad.equivalent_liquid_kv_m3_h is None
    assert any(
        iss.code == "NON_POSITIVE_EXPANSION_DP" and iss.severity == ValidationSeverity.ERROR
        for iss in l1_bad.issues
    )

    diag_flash = replace(
        diag,
        paths=tuple(
            replace(p, outlet_subcooling_k=0.0) if p.leaf_node_id == "L1" else p
            for p in diag.paths
        ),
    )
    res_flash = evaluate_liquid_expansion_boundaries_si(
        network=net,
        solution=sol,
        diagnostics=diag_flash,
        leaf_specs=(
            ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0),
            ExpansionBoundaryLeafInputSI("L2", p_evap_pa=350_000.0),
        ),
    )
    assert res_flash.is_all_ok is False
    l1_flash = res_flash.get_leaf("L1")
    assert l1_flash.is_feed_valid is False
    assert l1_flash.equivalent_liquid_kv_m3_h is None
    assert any(
        iss.code == "FLASH_GAS_BEFORE_EXPANSION" and iss.severity == ValidationSeverity.ERROR
        for iss in l1_flash.issues
    )


def test_valve_sizing_contract_validation_errors() -> None:
    net_sec, sol_sec, diag_sec = _build_secondary_network_and_results(
        (
            LeafFlowBoundarySI("L_CRIT", nominal_mass_flow_kg_s=0.35),
            LeafFlowBoundarySI("L_SHORT", nominal_mass_flow_kg_s=0.20),
            LeafFlowBoundarySI("L_IDLE", nominal_mass_flow_kg_s=0.0),
        )
    )
    net_liq, sol_liq, diag_liq = _build_liquid_network_and_results()

    with pytest.raises(ValveSizingError):
        evaluate_secondary_balancing_si(
            network=net_liq, solution=sol_liq, diagnostics=diag_liq
        )
    with pytest.raises(ValveSizingError):
        evaluate_liquid_expansion_boundaries_si(
            network=net_sec, solution=sol_sec, diagnostics=diag_sec, leaf_specs=()
        )
    with pytest.raises(ValveSizingError):
        evaluate_secondary_balancing_si(
            network=net_sec,
            solution=replace(sol_sec, zone=PipelineZone.LIQUID),
            diagnostics=diag_sec,
        )
    with pytest.raises(ValveSizingError):
        evaluate_secondary_balancing_si(
            network=net_sec,
            solution=sol_sec,
            diagnostics=replace(diag_sec, paths=diag_sec.paths[:-1]),
        )

    for bad_kwargs in (
        {"min_valve_dp_pa": -1.0},
        {"source_available_dp_pa": 0.0},
        {"source_available_dp_pa": -100.0},
        {"min_authority": 0.0},
        {"min_authority": 1.1},
        {"min_authority": True},
    ):
        with pytest.raises(ValveSizingError):
            evaluate_secondary_balancing_si(
                network=net_sec,
                solution=sol_sec,
                diagnostics=diag_sec,
                **bad_kwargs,  # type: ignore[arg-type]
            )

    with pytest.raises(ValveSizingError):
        ExpansionBoundaryLeafInputSI("L1", p_evap_pa=0.0)
    with pytest.raises(ValveSizingError):
        ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0, distributor_dp_pa=-1.0)
    with pytest.raises(ValveSizingError):
        ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0, cooling_capacity_w=-10.0)
    with pytest.raises(ValveSizingError):
        evaluate_liquid_expansion_boundaries_si(
            network=net_liq,
            solution=sol_liq,
            diagnostics=diag_liq,
            leaf_specs=(
                ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0),
                ExpansionBoundaryLeafInputSI("L2", p_evap_pa=350_000.0),
            ),
            min_exp_dp_pa=0.0,
        )
    with pytest.raises(ValveSizingError):
        evaluate_liquid_expansion_boundaries_si(
            network=net_liq,
            solution=sol_liq,
            diagnostics=diag_liq,
            leaf_specs=(
                ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0),
                ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0),
            ),
        )
    with pytest.raises(ValveSizingError):
        evaluate_liquid_expansion_boundaries_si(
            network=net_liq,
            solution=sol_liq,
            diagnostics=diag_liq,
            leaf_specs=(
                ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0),
                ExpansionBoundaryLeafInputSI("UNKNOWN", p_evap_pa=350_000.0),
            ),
        )
    with pytest.raises(ValveSizingError):
        evaluate_liquid_expansion_boundaries_si(
            network=net_liq,
            solution=sol_liq,
            diagnostics=diag_liq,
            leaf_specs=(ExpansionBoundaryLeafInputSI("L1", p_evap_pa=350_000.0),),
        )