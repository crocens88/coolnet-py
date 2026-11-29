"""Testy jednostkowe i wlasnosciowe modulu coolnet.core.network_diagnostics."""

from __future__ import annotations

import math
from dataclasses import replace

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_diagnostics import (
    PATH_DP_TIE_TOL_PA,
    NetworkDiagnosticsError,
    evaluate_zone_network_diagnostics_si,
)
from coolnet.core.network_solver import (
    LeafPressureLimitSI,
    LeafThermalBoundarySI,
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
from coolnet.core.validation import ValidationIssue, ValidationSeverity


def _pick_role(*candidates: str) -> NodeRole:
    for name in candidates:
        if name in NodeRole.__members__:
            return NodeRole[name]
    raise KeyError(f"Brak oczekiwanej roli wezla w {tuple(NodeRole.__members__)}")


ROLE_ROOT = _pick_role("ROOT", "SOURCE", "HEADER", "COLLECTOR")
ROLE_JUNCTION = _pick_role("JUNCTION", "BRANCH", "INTERNAL", "TEE", "NODE")
ROLE_LEAF = _pick_role("LEAF", "TERMINAL", "SINK", "DEVICE", "UNIT")


def _make_pipe(
    pipe_id: str,
    inner_d_m: float,
    wall_m: float = 0.0015,
    max_pressure_pa: float = 4_500_000.0,
) -> PipeSnapshotSI:
    outer_d_m = inner_d_m + 2.0 * wall_m
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="cu",
        material_name="Copper",
        label=f"Cu-{pipe_id}",
        outer_diameter_m=outer_d_m,
        wall_thickness_m=wall_m,
        inner_diameter_m=inner_d_m,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=max_pressure_pa,
    )


def test_suction_converging_critical_path_dt_sat_and_oil_return() -> None:
    """Siec ssawna CONVERGING (R134a, Z-1): sciezka krytyczna, dT_sat i powrot oleju na pionie."""
    nodes = (
        NetworkNodeInputSI("L1", NodeRole.SOURCE, elevation_m=0.0),
        NetworkNodeInputSI("L2", NodeRole.SOURCE, elevation_m=0.0),
        NetworkNodeInputSI("J1", ROLE_JUNCTION, elevation_m=0.0),
        NetworkNodeInputSI("ROOT", NodeRole.SINK, elevation_m=5.0),
    )
    edges = (
        NetworkEdgeInputSI(
            "E_SHORT", "L1", "J1", _make_pipe("P22", 0.020), length_m=3.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E_LONG", "L2", "J1", _make_pipe("P16", 0.016), length_m=24.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E_RISER", "J1", "ROOT", _make_pipe("P36", 0.035), length_m=5.0, elevation_change_m=5.0
        ),
    )
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SUCTION,
            nodes=nodes,
            edges=edges,
            fluid_name="R134a",
            archetype_hint=TreeArchetype.CONVERGING,
        )
    )

    leaf_flows = (
        LeafFlowBoundarySI("L1", nominal_mass_flow_kg_s=0.02, min_load_fraction=0.25),
        LeafFlowBoundarySI("L2", nominal_mass_flow_kg_s=0.06, min_load_fraction=0.60),
    )
    leaf_thermals = (
        LeafThermalBoundarySI("L1", ThermalBoundarySpecSI(superheat_k=8.0)),
        LeafThermalBoundarySI("L2", ThermalBoundarySpecSI(superheat_k=8.0)),
    )

    sol_full = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=290_000.0,
            leaf_thermal_specs=leaf_thermals,
            part_load_mode=PartLoadMode.PROPORTIONAL,
            zone_min_load_fraction=1.0,
        )
    )
    sol_ssd = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=290_000.0,
            leaf_thermal_specs=leaf_thermals,
            part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
        )
    )

    diag_full = evaluate_zone_network_diagnostics_si(network=net, solution=sol_full)
    assert diag_full.critical_path.leaf_node_id == "L2"
    assert diag_full.critical_path.delta_p_tot_pa > diag_full.get_path("L1").delta_p_tot_pa
    assert diag_full.critical_path.delta_t_sat_tot_k is not None
    assert diag_full.critical_path.delta_t_sat_friction_k is not None
    assert diag_full.critical_path.delta_t_sat_tot_k > 0.0
    assert diag_full.critical_path.delta_t_sat_friction_k > 0.0
    assert diag_full.min_subcooling_leaf_id is None
    assert diag_full.min_subcooling_out_k is None

    riser_full = diag_full.get_edge_summary("E_RISER")
    assert riser_full.segment_diagnostics is not None
    assert riser_full.segment_diagnostics.is_all_ok is True
    assert riser_full.is_edge_ok is True

    diag_ssd = evaluate_zone_network_diagnostics_si(
        network=net,
        solution=sol_ssd,
        zone_max_delta_t_sat_k=0.05,
    )
    assert (
        sol_ssd.get_edge("E_RISER").effective_min_load_fraction
        < sol_full.get_edge("E_RISER").effective_min_load_fraction
    )
    riser_ssd = diag_ssd.get_edge_summary("E_RISER")
    assert riser_ssd.segment_diagnostics is not None
    assert riser_ssd.segment_diagnostics.saturation_diag.is_delta_t_sat_ok is True
    assert riser_ssd.segment_diagnostics.is_all_ok is False
    assert len(riser_ssd.segment_diagnostics.issues) > 0
    assert riser_ssd.is_edge_ok is False
    assert any(iss.field.startswith("E_RISER") for iss in riser_ssd.issues)

    assert diag_ssd.is_zone_delta_t_sat_ok is False
    assert diag_ssd.is_all_ok is False
    assert any(
        iss.code == "zone_delta_t_sat_exceeded" and iss.field == "L2" for iss in diag_ssd.issues
    )


def test_liquid_diverging_r1_and_r2_riser_vs_downcomer() -> None:
    """Siec cieczowa DIVERGING (R134a, R-1 i R-2): dochłodzenie, pion opadajacy i rezerwa R-2."""
    nodes = (
        NetworkNodeInputSI("ROOT", ROLE_ROOT, elevation_m=0.0),
        NetworkNodeInputSI("J1", ROLE_JUNCTION, elevation_m=0.0),
        NetworkNodeInputSI("L_UP", ROLE_LEAF, elevation_m=6.0),
        NetworkNodeInputSI("L_DOWN", ROLE_LEAF, elevation_m=-6.0),
    )
    edges = (
        NetworkEdgeInputSI(
            "E_MAIN", "ROOT", "J1", _make_pipe("PM", 0.024), length_m=4.0, elevation_change_m=0.0
        ),
        NetworkEdgeInputSI(
            "E_UP", "J1", "L_UP", _make_pipe("PU", 0.016), length_m=7.0, elevation_change_m=6.0
        ),
        NetworkEdgeInputSI(
            "E_DOWN", "J1", "L_DOWN", _make_pipe("PD", 0.024), length_m=7.0, elevation_change_m=-6.0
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
    flows = (
        LeafFlowBoundarySI("L_UP", nominal_mass_flow_kg_s=0.04),
        LeafFlowBoundarySI("L_DOWN", nominal_mass_flow_kg_s=0.02),
    )

    sol_r1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=flows,
            root_pressure_pa=950_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=6.0),
        )
    )
    diag_r1 = evaluate_zone_network_diagnostics_si(network=net, solution=sol_r1)

    path_up = diag_r1.get_path("L_UP")
    path_down = diag_r1.get_path("L_DOWN")
    assert diag_r1.critical_path.leaf_node_id == "L_UP"
    assert diag_r1.min_subcooling_leaf_id == "L_UP"
    assert path_up.outlet_subcooling_k is not None
    assert path_down.outlet_subcooling_k is not None
    assert diag_r1.min_subcooling_out_k == pytest.approx(path_up.outlet_subcooling_k)
    assert path_up.outlet_subcooling_k < path_down.outlet_subcooling_k

    assert path_down.delta_t_sat_tot_k is not None and path_down.delta_t_sat_tot_k < 0.0
    assert path_down.delta_t_sat_friction_k is not None and path_down.delta_t_sat_friction_k >= 0.0

    sol_r2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=flows,
            root_thermal=ThermalBoundarySpecSI(t_k=303.15),
            leaf_pressure_limits=(
                LeafPressureLimitSI("L_UP", pressure_pa=850_000.0),
                LeafPressureLimitSI("L_DOWN", pressure_pa=1_060_000.0),
            ),
        )
    )
    diag_r2 = evaluate_zone_network_diagnostics_si(network=net, solution=sol_r2)
    r2_up = diag_r2.get_path("L_UP")
    r2_down = diag_r2.get_path("L_DOWN")
    assert r2_up.delta_p_tot_pa > r2_down.delta_p_tot_pa
    assert r2_down.pressure_reserve_pa is not None and r2_up.pressure_reserve_pa is not None
    assert r2_down.pressure_reserve_pa < r2_up.pressure_reserve_pa - PATH_DP_TIE_TOL_PA
    assert diag_r2.critical_path.leaf_node_id == "L_DOWN"


def test_transcritical_r744_and_secondary_fluid_water() -> None:
    """Siec transkrytyczna R744 (p > p_crit) oraz obieg SECONDARY_FLUID (water)."""
    nodes = (
        NetworkNodeInputSI("ROOT", ROLE_ROOT, elevation_m=0.0),
        NetworkNodeInputSI("L1", ROLE_LEAF, elevation_m=0.0),
    )
    hp_pipe = _make_pipe("P_CO2", 0.016, wall_m=0.0025, max_pressure_pa=13_000_000.0)
    net_co2 = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            nodes=nodes,
            edges=(
                NetworkEdgeInputSI(
                    "E1", "ROOT", "L1", hp_pipe, length_m=10.0, elevation_change_m=0.0
                ),
            ),
            fluid_name="R744",
        )
    )
    sol_co2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_co2,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(LeafFlowBoundarySI("L1", nominal_mass_flow_kg_s=0.08),),
            root_pressure_pa=9_000_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=308.15),
        )
    )
    diag_co2 = evaluate_zone_network_diagnostics_si(network=net_co2, solution=sol_co2)
    assert diag_co2.critical_path.delta_t_sat_tot_k is None
    assert diag_co2.critical_path.delta_t_sat_friction_k is None
    assert diag_co2.critical_path.outlet_subcooling_k is None
    assert diag_co2.min_subcooling_leaf_id is None
    assert diag_co2.min_subcooling_out_k is None
    assert diag_co2.total_internal_volume_m3 == pytest.approx((math.pi * 0.016**2 / 4.0) * 10.0)
    assert diag_co2.total_fluid_charge_kg > 0.0

    water_pipe = _make_pipe("P_W", 0.025, max_pressure_pa=1_600_000.0)
    net_sec = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SECONDARY_FLUID,
            nodes=nodes,
            edges=(
                NetworkEdgeInputSI(
                    "EW", "ROOT", "L1", water_pipe, length_m=12.0, elevation_change_m=0.0
                ),
            ),
            secondary_fluid=SecondaryFluidSpecSI(carrier="water", mass_fraction=0.0),
        )
    )
    sol_sec = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_sec,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(LeafFlowBoundarySI("L1", nominal_mass_flow_kg_s=0.35),),
            root_pressure_pa=300_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=280.15),
        )
    )
    diag_sec = evaluate_zone_network_diagnostics_si(network=net_sec, solution=sol_sec)
    assert diag_sec.critical_path.delta_t_sat_tot_k is None
    assert diag_sec.critical_path.delta_t_sat_friction_k is None
    assert diag_sec.min_subcooling_leaf_id is None
    expected_vol = (math.pi * 0.025**2 / 4.0) * 12.0
    assert diag_sec.total_internal_volume_m3 == pytest.approx(expected_vol, rel=1e-12)
    assert 5.5 < diag_sec.total_fluid_charge_kg < 6.2


def test_two_phase_slip_charge_pressure_limit_and_validation_errors() -> None:
    """Siec TWO_PHASE (rho_slip), przekroczenie max_pressure_pa, bledy walidacji i KeyError."""
    nodes = (
        NetworkNodeInputSI("ROOT", ROLE_ROOT, elevation_m=0.0),
        NetworkNodeInputSI("J1", ROLE_JUNCTION, elevation_m=0.0),
        NetworkNodeInputSI("L1", ROLE_LEAF, elevation_m=0.0),
        NetworkNodeInputSI("L2", ROLE_LEAF, elevation_m=0.0),
    )
    weak_pipe = _make_pipe("P_WEAK", 0.018, max_pressure_pa=200_000.0)
    ok_pipe = _make_pipe("P_OK", 0.018, max_pressure_pa=4_500_000.0)
    net_tp = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.TWO_PHASE,
            nodes=nodes,
            edges=(
                NetworkEdgeInputSI("EM", "ROOT", "J1", weak_pipe, 2.0, elevation_change_m=0.0),
                NetworkEdgeInputSI("E1", "J1", "L1", ok_pipe, 3.0, elevation_change_m=0.0),
                NetworkEdgeInputSI("E2", "J1", "L2", ok_pipe, 3.0, elevation_change_m=0.0),
            ),
            fluid_name="R134a",
            archetype_hint=TreeArchetype.DIVERGING,
        )
    )
    sol_tp = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_tp,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("L1", nominal_mass_flow_kg_s=0.025),
                LeafFlowBoundarySI("L2", nominal_mass_flow_kg_s=0.025),
            ),
            root_pressure_pa=400_000.0,
            root_thermal=ThermalBoundarySpecSI(quality=0.25),
            auto_node_area_changes=False,
        )
    )
    diag_tp = evaluate_zone_network_diagnostics_si(network=net_tp, solution=sol_tp)

    em_sol = sol_tp.get_edge("EM")
    assert em_sol.two_phase_result is not None
    expected_rho = 0.5 * (
        em_sol.two_phase_result.inlet.rho_slip_kg_m3
        + em_sol.two_phase_result.outlet.rho_slip_kg_m3
    )
    em_diag = diag_tp.get_edge_summary("EM")
    assert em_diag.mean_density_kg_m3 == pytest.approx(expected_rho, rel=1e-12)
    assert em_diag.fluid_charge_kg == pytest.approx(expected_rho * em_diag.internal_volume_m3)
    assert em_diag.is_pressure_rating_ok is False
    assert em_diag.is_edge_ok is False
    assert diag_tp.is_all_ok is False
    assert diag_tp.critical_path.leaf_node_id == "L1"

    with pytest.raises(KeyError):
        diag_tp.get_path("BRAK_LISCIA")
    with pytest.raises(KeyError):
        diag_tp.get_edge_summary("BRAK_KRAWEDZI")

    sol_with_err = replace(
        sol_tp,
        warnings=(
            ValidationIssue(
                field="ROOT",
                code="solver_error",
                message="Blad testowy",
                severity=ValidationSeverity.ERROR,
            ),
        ),
    )
    diag_err = evaluate_zone_network_diagnostics_si(network=net_tp, solution=sol_with_err)
    assert diag_err.is_all_ok is False

    sol_wrong_zone = replace(sol_tp, zone=PipelineZone.LIQUID)
    with pytest.raises(NetworkDiagnosticsError):
        evaluate_zone_network_diagnostics_si(network=net_tp, solution=sol_wrong_zone)

    sol_missing_edge = replace(sol_tp, edges=sol_tp.edges[:-1])
    with pytest.raises(NetworkDiagnosticsError):
        evaluate_zone_network_diagnostics_si(network=net_tp, solution=sol_missing_edge)

    for bad_dt in (0.0, -0.5, float("nan"), float("inf"), True):
        with pytest.raises(NetworkDiagnosticsError):
            evaluate_zone_network_diagnostics_si(
                network=net_tp,
                solution=sol_tp,
                zone_max_delta_t_sat_k=bad_dt,  # type: ignore[arg-type]
            )


@settings(max_examples=15, deadline=None)
@given(
    l_main=st.floats(min_value=1.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    l_b1=st.floats(min_value=1.0, max_value=25.0, allow_nan=False, allow_infinity=False),
    l_b2=st.floats(min_value=1.0, max_value=25.0, allow_nan=False, allow_infinity=False),
    m_b1=st.floats(min_value=0.01, max_value=0.12, allow_nan=False, allow_infinity=False),
    m_b2=st.floats(min_value=0.01, max_value=0.12, allow_nan=False, allow_infinity=False),
)
def test_property_volume_charge_additivity_and_critical_path_dominance(
    l_main: float,
    l_b1: float,
    l_b2: float,
    m_b1: float,
    m_b2: float,
) -> None:
    """Niezmiennik addytywnosci objetosci/ladunku oraz dominacji sciezki krytycznej (R134a, R-1)."""
    nodes = (
        NetworkNodeInputSI("ROOT", ROLE_ROOT, elevation_m=0.0),
        NetworkNodeInputSI("J1", ROLE_JUNCTION, elevation_m=0.0),
        NetworkNodeInputSI("L1", ROLE_LEAF, elevation_m=0.0),
        NetworkNodeInputSI("L2", ROLE_LEAF, elevation_m=0.0),
    )
    p_main = _make_pipe("PM", 0.026)
    p_branch = _make_pipe("PB", 0.018)
    edges = (
        NetworkEdgeInputSI("EM", "ROOT", "J1", p_main, length_m=l_main, elevation_change_m=0.0),
        NetworkEdgeInputSI("E1", "J1", "L1", p_branch, length_m=l_b1, elevation_change_m=0.0),
        NetworkEdgeInputSI("E2", "J1", "L2", p_branch, length_m=l_b2, elevation_change_m=0.0),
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
                LeafFlowBoundarySI("L1", nominal_mass_flow_kg_s=m_b1),
                LeafFlowBoundarySI("L2", nominal_mass_flow_kg_s=m_b2),
            ),
            root_pressure_pa=1_000_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=12.0),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=net, solution=sol)

    expected_vol = sum(
        (math.pi * edge.pipe.inner_diameter_m**2 / 4.0) * edge.length_m for edge in net.edges
    )
    assert diag.total_internal_volume_m3 == pytest.approx(expected_vol, rel=1e-12, abs=0.0)
    assert diag.total_fluid_charge_kg > 0.0
    assert diag.total_fluid_charge_kg == pytest.approx(
        sum(e.fluid_charge_kg for e in diag.edge_summaries), rel=1e-12, abs=0.0
    )

    for path_v in diag.paths:
        if path_v.is_active:
            assert diag.critical_path.delta_p_tot_pa >= path_v.delta_p_tot_pa - 1e-9
            assert path_v.delta_t_sat_friction_k is not None
            assert path_v.delta_t_sat_friction_k >= 0.0