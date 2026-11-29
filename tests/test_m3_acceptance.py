"""Testy integracyjne i akceptacyjne pelnego potoku Etapu M3 (M3.1 -> M3.4)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import FittingSnapshotSI, LossModelType, PipeSnapshotSI
from coolnet.core.hydraulics import AreaChangeSpecSI
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_diagnostics import evaluate_zone_network_diagnostics_si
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
from coolnet.core.refrigeration_diag import PipelineZone, PipeOrientation
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.thermo import PhaseRegion, resolve_fluid


def _make_pipe(
    pipe_id: str,
    inner_diameter_m: float,
    *,
    wall_thickness_m: float = 0.001,
    roughness_m: float = 1.5e-6,
    max_pressure_pa: float = 4.5e6,
    material_id: str = "cu_dhp",
    material_name: str = "Miedz Cu-DHP",
) -> PipeSnapshotSI:
    outer_diameter_m = inner_diameter_m + 2.0 * wall_thickness_m
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id=material_id,
        material_name=material_name,
        label=f"{pipe_id} (di={inner_diameter_m * 1000.0:.1f} mm)",
        outer_diameter_m=outer_diameter_m,
        wall_thickness_m=wall_thickness_m,
        inner_diameter_m=inner_diameter_m,
        roughness_m=roughness_m,
        material_density_kg_m3=8960.0,
        max_pressure_pa=max_pressure_pa,
        incompatible_fluids=(),
    )


def _elbow_fitting(count: int = 1) -> InstalledFittingSI:
    return InstalledFittingSI(
        fitting=FittingSnapshotSI(
            fitting_id="elbow_90",
            name="Kolano 90 deg",
            category="elbow",
            model_type=LossModelType.ZETA,
            parameter_value=0.35,
        ),
        count=count,
    )


# ---------------------------------------------------------------------------
# Scenariusz A: Instalacja ssawna wieloparownikowa CONVERGING (Z-1 i Z-2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fluid_name", "p_root_pa", "m_e1", "m_e2"),
    [
        ("R449A", 350_000.0, 0.035, 0.055),
        ("R134a", 220_000.0, 0.025, 0.040),
    ],
)
def test_scenario_a_suction_converging_z1_z2_and_oil_return(
    fluid_name: str,
    p_root_pa: float,
    m_e1: float,
    m_e2: float,
) -> None:
    p_branch = _make_pipe("cu_16", 0.016)
    p_col = _make_pipe("cu_22", 0.022)
    p_riser = _make_pipe("cu_25", 0.025)

    net_in = ZoneNetworkInputSI(
        zone=PipelineZone.SUCTION,
        fluid_name=fluid_name,
        nodes=(
            NetworkNodeInputSI("E1", NodeRole.SOURCE, "Parownik 1", elevation_m=0.0),
            NetworkNodeInputSI("E2", NodeRole.SOURCE, "Parownik 2", elevation_m=-1.5),
            NetworkNodeInputSI("E3", NodeRole.SOURCE, "Parownik 3 (stop)", elevation_m=1.0),
            NetworkNodeInputSI("J1", NodeRole.JUNCTION, "Kolektor 1", elevation_m=0.0),
            NetworkNodeInputSI("J2", NodeRole.JUNCTION, "Kolektor 2", elevation_m=0.0),
            NetworkNodeInputSI("COMP", NodeRole.SINK, "Sprezarka", elevation_m=6.0),
        ),
        edges=(
            NetworkEdgeInputSI(
                "e_e1", "E1", "J1", p_branch, length_m=12.0, fittings=(_elbow_fitting(2),)
            ),
            NetworkEdgeInputSI(
                "e_e2", "E2", "J1", p_branch, length_m=18.0, fittings=(_elbow_fitting(3),)
            ),
            NetworkEdgeInputSI("e_col", "J1", "J2", p_col, length_m=6.0),
            NetworkEdgeInputSI("e_e3", "E3", "J2", p_branch, length_m=10.0),
            NetworkEdgeInputSI(
                "e_riser", "J2", "COMP", p_riser, length_m=8.0, fittings=(_elbow_fitting(2),)
            ),
        ),
    )
    validated = validate_zone_network_si(net_in)
    assert validated.archetype == TreeArchetype.CONVERGING
    assert validated.root_node_id == "COMP"

    leaf_flows = (
        LeafFlowBoundarySI("E1", nominal_mass_flow_kg_s=m_e1, min_load_fraction=0.5),
        LeafFlowBoundarySI("E2", nominal_mass_flow_kg_s=m_e2, min_load_fraction=0.4),
        LeafFlowBoundarySI("E3", nominal_mass_flow_kg_s=0.0, min_load_fraction=0.5),
    )
    leaf_thermals = (
        LeafThermalBoundarySI("E1", ThermalBoundarySpecSI(superheat_k=6.0)),
        LeafThermalBoundarySI("E2", ThermalBoundarySpecSI(superheat_k=12.0)),
        LeafThermalBoundarySI("E3", ThermalBoundarySpecSI(superheat_k=8.0)),
    )

    sol_z1 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=validated,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=p_root_pa,
            leaf_thermal_specs=leaf_thermals,
            part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
        )
    )
    diag_z1 = evaluate_zone_network_diagnostics_si(network=validated, solution=sol_z1)

    # 1. Weryfikacja mieszania entalpii na J1 i braku wplywu nieaktywnego E3 na J2
    n_e1 = sol_z1.get_node("E1")
    n_e2 = sol_z1.get_node("E2")
    n_e3 = sol_z1.get_node("E3")
    n_j1 = sol_z1.get_node("J1")
    n_j2 = sol_z1.get_node("J2")
    assert not n_e3.is_active
    h_mix_expected = (m_e1 * n_e1.h_j_kg + m_e2 * n_e2.h_j_kg) / (m_e1 + m_e2)
    assert math.isclose(n_j1.h_j_kg, h_mix_expected, rel_tol=1e-9, abs_tol=1e-6)
    assert min(n_e1.h_j_kg, n_e2.h_j_kg) < n_j1.h_j_kg < max(n_e1.h_j_kg, n_e2.h_j_kg)
    assert math.isclose(n_j2.h_j_kg, n_j1.h_j_kg, rel_tol=1e-9, abs_tol=1e-6)

    # 2. Sciezka krytyczna pochodzi z aktywnych lisci (E2 ma najwiekszy spadek cisnienia)
    assert diag_z1.critical_path.is_active
    assert diag_z1.critical_path.leaf_node_id == "E2"
    assert diag_z1.get_path("E3").is_active is False

    # 3. Diagnostyka powrotu oleju na pionie zbiorczym w trybie SMALLEST_SINGLE_DEVICE
    riser_edge = sol_z1.get_edge("e_riser")
    expected_m_min = min(0.5 * m_e1, 0.4 * m_e2)
    assert math.isclose(riser_edge.min_mass_flow_kg_s, expected_m_min, rel_tol=1e-12)
    assert math.isclose(
        riser_edge.effective_min_load_fraction,
        expected_m_min / (m_e1 + m_e2),
        rel_tol=1e-12,
    )
    riser_summary = diag_z1.get_edge_summary("e_riser")
    assert riser_summary.segment_diagnostics is not None
    vel_oil = riser_summary.segment_diagnostics.velocity_oil_diag
    assert vel_oil.orientation == PipeOrientation.RISER
    assert vel_oil.oil_return_checked is True
    assert vel_oil.v_min_oil_m_s is not None and vel_oil.v_min_oil_m_s > 0.0
    assert vel_oil.v_min_part_load_m_s < vel_oil.v_min_nominal_m_s

    # 4. Dodatni ladunek czynnika i objetosc (w tym dla nieaktywnej galezi e_e3)
    assert diag_z1.total_internal_volume_m3 > 0.0
    assert diag_z1.total_fluid_charge_kg > 0.0
    e3_summary = diag_z1.get_edge_summary("e_e3")
    assert e3_summary.is_active is False
    assert e3_summary.segment_diagnostics is None
    assert e3_summary.fluid_charge_kg > 0.0

    # 5. Zgodnosc Z-1 <-> Z-2 (odtworzenie root_pressure_pa z limitow lisci)
    limits_z2 = tuple(
        LeafPressureLimitSI(lid, sol_z1.get_node(lid).p_abs_pa)
        for lid in validated.leaf_node_ids
    )
    sol_z2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=validated,
            pressure_mode=NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
            leaf_flows=leaf_flows,
            leaf_thermal_specs=leaf_thermals,
            leaf_pressure_limits=limits_z2,
            part_load_mode=PartLoadMode.SMALLEST_SINGLE_DEVICE,
        )
    )
    diag_z2 = evaluate_zone_network_diagnostics_si(network=validated, solution=sol_z2)
    assert abs(sol_z2.root_pressure_pa - p_root_pa) <= 5.0
    assert diag_z2.critical_path.pressure_reserve_pa is not None
    assert abs(diag_z2.critical_path.pressure_reserve_pa) <= 5.0


# ---------------------------------------------------------------------------
# Scenariusz B: Rozdzielajaca linia cieczowa DIVERGING (R-1, R-2, THROUGH)
# ---------------------------------------------------------------------------


def _build_liquid_diverging_network(
    *,
    explicit_post_area_changes: tuple[AreaChangeSpecSI, ...] = (),
) -> ZoneNetworkInputSI:
    p_16 = _make_pipe("cu_16", 0.016)
    p_12 = _make_pipe("cu_12", 0.012)
    p_10 = _make_pipe("cu_10", 0.010)
    return ZoneNetworkInputSI(
        zone=PipelineZone.LIQUID,
        fluid_name="R134a",
        nodes=(
            NetworkNodeInputSI("REC", NodeRole.SOURCE, "Zbiornik cieczy", elevation_m=0.0),
            NetworkNodeInputSI("J1", NodeRole.JUNCTION, "Rozdzielacz", elevation_m=0.0),
            NetworkNodeInputSI("EV_HIGH", NodeRole.SINK, "Parownik gorny", elevation_m=8.0),
            NetworkNodeInputSI("EV_LOW", NodeRole.SINK, "Parownik dolny", elevation_m=-6.0),
            NetworkNodeInputSI("T_RED", NodeRole.THROUGH, "Redukcja", elevation_m=0.0),
            NetworkNodeInputSI("EV_RED", NodeRole.SINK, "Parownik z redukcja", elevation_m=0.0),
        ),
        edges=(
            NetworkEdgeInputSI("e_main", "REC", "J1", p_16, length_m=5.0),
            NetworkEdgeInputSI(
                "e_up", "J1", "EV_HIGH", p_10, length_m=12.0, fittings=(_elbow_fitting(2),)
            ),
            NetworkEdgeInputSI("e_down", "J1", "EV_LOW", p_12, length_m=10.0),
            NetworkEdgeInputSI("e_pre", "J1", "T_RED", p_16, length_m=6.0),
            NetworkEdgeInputSI(
                "e_post",
                "T_RED",
                "EV_RED",
                p_10,
                length_m=8.0,
                area_changes=explicit_post_area_changes,
            ),
        ),
    )


def test_scenario_b_liquid_diverging_r1_r2_and_through_area_changes() -> None:
    net_auto = validate_zone_network_si(_build_liquid_diverging_network())
    assert net_auto.archetype == TreeArchetype.DIVERGING

    leaf_flows = (
        LeafFlowBoundarySI("EV_HIGH", nominal_mass_flow_kg_s=0.040),
        LeafFlowBoundarySI("EV_LOW", nominal_mass_flow_kg_s=0.030),
        LeafFlowBoundarySI("EV_RED", nominal_mass_flow_kg_s=0.040),
    )
    root_thermal = ThermalBoundarySpecSI(subcooling_k=6.0)
    p_root_r1 = 1_000_000.0

    # R-1 z auto_node_area_changes=True
    sol_auto = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_auto,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=p_root_r1,
            root_thermal=root_thermal,
            auto_node_area_changes=True,
        )
    )
    diag_auto = evaluate_zone_network_diagnostics_si(network=net_auto, solution=sol_auto)

    # 1. Pion wznoszacy wyznacza minimalne dochłodzenie i sciezke krytyczna
    assert diag_auto.min_subcooling_leaf_id == "EV_HIGH"
    assert diag_auto.min_subcooling_out_k is not None
    assert 0.0 < diag_auto.min_subcooling_out_k < 6.0
    assert diag_auto.critical_path.leaf_node_id == "EV_HIGH"

    # 2. Galaz opadajaca: ujemne delta_p_tot_pa i delta_t_sat_tot_k przy dodatnim tarciu
    path_low = diag_auto.get_path("EV_LOW")
    assert path_low.delta_p_tot_pa < 0.0
    assert path_low.delta_p_friction_pa > 0.0
    assert path_low.delta_t_sat_tot_k is not None and path_low.delta_t_sat_tot_k < 0.0
    assert path_low.delta_t_sat_friction_k is not None and path_low.delta_t_sat_friction_k > 0.0

    # 3. Zgodnosc R-1 <-> R-2
    limits_r2 = tuple(
        LeafPressureLimitSI(lid, sol_auto.get_node(lid).p_abs_pa)
        for lid in net_auto.leaf_node_ids
    )
    sol_r2 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_auto,
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=leaf_flows,
            root_thermal=root_thermal,
            leaf_pressure_limits=limits_r2,
            auto_node_area_changes=True,
        )
    )
    diag_r2 = evaluate_zone_network_diagnostics_si(network=net_auto, solution=sol_r2)
    assert abs(sol_r2.root_pressure_pa - p_root_r1) <= 5.0
    for path in diag_r2.paths:
        assert path.pressure_reserve_pa is not None
        assert path.pressure_reserve_pa >= -5.0

    # 4. Automatyczna redukcja na wezle THROUGH vs wylaczona vs jawne area_changes
    sol_no_auto = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_auto,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=p_root_r1,
            root_thermal=root_thermal,
            auto_node_area_changes=False,
        )
    )
    dp_loc_auto = sol_auto.get_edge("e_post").delta_p_loc_pa
    dp_loc_no_auto = sol_no_auto.get_edge("e_post").delta_p_loc_pa
    assert dp_loc_auto > dp_loc_no_auto
    assert sol_auto.get_node("EV_RED").p_abs_pa < sol_no_auto.get_node("EV_RED").p_abs_pa

    net_explicit_180 = validate_zone_network_si(
        _build_liquid_diverging_network(
            explicit_post_area_changes=(AreaChangeSpecSI(0.016, 0.010, cone_angle_deg=180.0),)
        )
    )
    sol_explicit_180 = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_explicit_180,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=p_root_r1,
            root_thermal=root_thermal,
            auto_node_area_changes=True,
        )
    )
    assert math.isclose(
        sol_auto.get_edge("e_post").delta_p_loc_pa,
        sol_explicit_180.get_edge("e_post").delta_p_loc_pa,
        rel_tol=1e-12,
        abs_tol=1e-9,
    )

    net_explicit_cone = validate_zone_network_si(
        _build_liquid_diverging_network(
            explicit_post_area_changes=(AreaChangeSpecSI(0.016, 0.010, cone_angle_deg=20.0),)
        )
    )
    sol_explicit_cone = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_explicit_cone,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=leaf_flows,
            root_pressure_pa=p_root_r1,
            root_thermal=root_thermal,
            auto_node_area_changes=True,
        )
    )
    assert (
        0.0
        < sol_explicit_cone.get_edge("e_post").delta_p_loc_pa
        < sol_auto.get_edge("e_post").delta_p_loc_pa
    )


# ---------------------------------------------------------------------------
# Scenariusz C: Zroznicowane media (R744 transkrytyczny, MPG 30%, TWO_PHASE)
# ---------------------------------------------------------------------------


def test_scenario_c_transcritical_r744_end_to_end() -> None:
    p_k65_16 = _make_pipe(
        "k65_16",
        0.016,
        wall_thickness_m=0.0015,
        max_pressure_pa=1.3e7,
        material_id="cufe2p_k65",
        material_name="CuFe2P K65",
    )
    p_k65_12 = _make_pipe(
        "k65_12",
        0.012,
        wall_thickness_m=0.0012,
        max_pressure_pa=1.3e7,
        material_id="cufe2p_k65",
        material_name="CuFe2P K65",
    )
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.DISCHARGE,
            fluid_name="R744",
            nodes=(
                NetworkNodeInputSI("COMP", NodeRole.SOURCE, elevation_m=0.0),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=2.0),
                NetworkNodeInputSI("GC1", NodeRole.SINK, elevation_m=4.0),
                NetworkNodeInputSI("GC2", NodeRole.SINK, elevation_m=3.0),
            ),
            edges=(
                NetworkEdgeInputSI("e_m", "COMP", "J1", p_k65_16, length_m=6.0),
                NetworkEdgeInputSI("e_1", "J1", "GC1", p_k65_12, length_m=10.0),
                NetworkEdgeInputSI("e_2", "J1", "GC2", p_k65_12, length_m=8.0),
            ),
        )
    )
    sol = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("GC1", nominal_mass_flow_kg_s=0.12),
                LeafFlowBoundarySI("GC2", nominal_mass_flow_kg_s=0.10),
            ),
            root_pressure_pa=9_500_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=340.0),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=net, solution=sol)

    p_crit = resolve_fluid("R744").p_crit_pa
    for node in sol.nodes:
        assert node.p_abs_pa > p_crit
        assert node.phase == PhaseRegion.SUPERCRITICAL
    for path in diag.paths:
        assert path.delta_t_sat_tot_k is None
        assert path.delta_t_sat_friction_k is None
        assert path.outlet_subcooling_k is None
    assert diag.min_subcooling_leaf_id is None
    assert diag.min_subcooling_out_k is None
    assert diag.total_fluid_charge_kg > 0.0
    assert diag.is_zone_delta_t_sat_ok is True


def test_scenario_c_secondary_fluid_mpg30_with_ambient_heat() -> None:
    p_32 = _make_pipe(
        "ppr_32",
        0.026,
        wall_thickness_m=0.003,
        roughness_m=7.0e-6,
        max_pressure_pa=1.0e6,
        material_id="ppr",
        material_name="PP-R",
    )
    p_25 = _make_pipe(
        "ppr_25",
        0.020,
        wall_thickness_m=0.0025,
        roughness_m=7.0e-6,
        max_pressure_pa=1.0e6,
        material_id="ppr",
        material_name="PP-R",
    )
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SECONDARY_FLUID,
            secondary_fluid=SecondaryFluidSpecSI(
                carrier=SecondaryFluidType.PROPYLENE_GLYCOL,
                mass_fraction=0.30,
            ),
            nodes=(
                NetworkNodeInputSI("PUMP", NodeRole.SOURCE, elevation_m=0.0),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
                NetworkNodeInputSI("AC1", NodeRole.SINK, elevation_m=2.0),
                NetworkNodeInputSI("AC2", NodeRole.SINK, elevation_m=0.0),
            ),
            edges=(
                NetworkEdgeInputSI("e_m", "PUMP", "J1", p_32, length_m=10.0, ambient_heat_w=400.0),
                NetworkEdgeInputSI("e_1", "J1", "AC1", p_25, length_m=15.0, ambient_heat_w=1500.0),
                NetworkEdgeInputSI("e_2", "J1", "AC2", p_25, length_m=12.0, ambient_heat_w=800.0),
            ),
        )
    )
    m1, m2 = 0.25, 0.20
    sol = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("AC1", nominal_mass_flow_kg_s=m1),
                LeafFlowBoundarySI("AC2", nominal_mass_flow_kg_s=m2),
            ),
            root_pressure_pa=350_000.0,
            root_thermal=ThermalBoundarySpecSI(t_k=268.15),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=net, solution=sol)

    n_pump = sol.get_node("PUMP")
    n_j1 = sol.get_node("J1")
    n_ac1 = sol.get_node("AC1")
    n_ac2 = sol.get_node("AC2")
    assert n_j1.t_k > n_pump.t_k
    assert n_ac1.t_k > n_j1.t_k
    assert n_ac2.t_k > n_j1.t_k
    assert math.isclose(n_ac1.h_j_kg - n_j1.h_j_kg, 1500.0 / m1, rel_tol=1e-6, abs_tol=1.0)
    assert math.isclose(n_ac2.h_j_kg - n_j1.h_j_kg, 800.0 / m2, rel_tol=1e-6, abs_tol=1.0)

    for path in diag.paths:
        assert path.delta_t_sat_tot_k is None
        assert path.delta_t_sat_friction_k is None
        assert path.outlet_subcooling_k is None
    assert diag.min_subcooling_leaf_id is None
    assert diag.total_fluid_charge_kg > 0.0
    assert diag.is_all_ok is True


def test_scenario_c_two_phase_diverging_and_converging_slip_charge() -> None:
    p_main = _make_pipe("cu_22", 0.022)
    p_branch = _make_pipe("cu_16", 0.016)

    # 1. DIVERGING R-1
    net_div = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.TWO_PHASE,
            fluid_name="R134a",
            nodes=(
                NetworkNodeInputSI("DIST", NodeRole.SOURCE, elevation_m=0.0),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
                NetworkNodeInputSI("EV1", NodeRole.SINK, elevation_m=1.5),
                NetworkNodeInputSI("EV2", NodeRole.SINK, elevation_m=0.0),
            ),
            edges=(
                NetworkEdgeInputSI("e_m", "DIST", "J1", p_main, length_m=4.0),
                NetworkEdgeInputSI("e_1", "J1", "EV1", p_branch, length_m=8.0),
                NetworkEdgeInputSI("e_2", "J1", "EV2", p_branch, length_m=6.0),
            ),
        )
    )
    sol_div = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_div,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=0.035),
                LeafFlowBoundarySI("EV2", nominal_mass_flow_kg_s=0.030),
            ),
            root_pressure_pa=300_000.0,
            root_thermal=ThermalBoundarySpecSI(quality=0.25),
        )
    )
    diag_div = evaluate_zone_network_diagnostics_si(network=net_div, solution=sol_div)

    for edge_sum in diag_div.edge_summaries:
        s_edge = sol_div.get_edge(edge_sum.edge_id)
        assert s_edge.two_phase_result is not None
        assert s_edge.single_phase_result is None
        tp = s_edge.two_phase_result
        expected_rho = 0.5 * (tp.inlet.rho_slip_kg_m3 + tp.outlet.rho_slip_kg_m3)
        assert math.isclose(edge_sum.mean_density_kg_m3, expected_rho, rel_tol=1e-12)
        assert math.isclose(
            edge_sum.fluid_charge_kg,
            expected_rho * edge_sum.internal_volume_m3,
            rel_tol=1e-12,
        )
    assert diag_div.total_fluid_charge_kg > 0.0

    # 2. CONVERGING Z-1
    net_conv = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.TWO_PHASE,
            fluid_name="R134a",
            nodes=(
                NetworkNodeInputSI("EV1", NodeRole.SOURCE, elevation_m=0.0),
                NetworkNodeInputSI("EV2", NodeRole.SOURCE, elevation_m=-1.0),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
                NetworkNodeInputSI("SEP", NodeRole.SINK, elevation_m=2.0),
            ),
            edges=(
                NetworkEdgeInputSI("e_1", "EV1", "J1", p_branch, length_m=7.0),
                NetworkEdgeInputSI("e_2", "EV2", "J1", p_branch, length_m=9.0),
                NetworkEdgeInputSI("e_m", "J1", "SEP", p_main, length_m=5.0),
            ),
        )
    )
    sol_conv = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=net_conv,
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=0.030),
                LeafFlowBoundarySI("EV2", nominal_mass_flow_kg_s=0.025),
            ),
            root_pressure_pa=280_000.0,
            leaf_thermal_specs=(
                LeafThermalBoundarySI("EV1", ThermalBoundarySpecSI(quality=0.30)),
                LeafThermalBoundarySI("EV2", ThermalBoundarySpecSI(quality=0.45)),
            ),
        )
    )
    diag_conv = evaluate_zone_network_diagnostics_si(network=net_conv, solution=sol_conv)

    for edge_sum in diag_conv.edge_summaries:
        s_edge = sol_conv.get_edge(edge_sum.edge_id)
        assert s_edge.two_phase_result is not None
        tp = s_edge.two_phase_result
        expected_rho = 0.5 * (tp.inlet.rho_slip_kg_m3 + tp.outlet.rho_slip_kg_m3)
        assert math.isclose(edge_sum.mean_density_kg_m3, expected_rho, rel_tol=1e-12)
        assert math.isclose(
            edge_sum.fluid_charge_kg,
            expected_rho * edge_sum.internal_volume_m3,
            rel_tol=1e-12,
        )
    assert diag_conv.total_fluid_charge_kg > 0.0


# ---------------------------------------------------------------------------
# Scenariusz D: Niezmienniki integracyjne end-to-end w hypothesis
# ---------------------------------------------------------------------------

_PERM_NODES = [
    NetworkNodeInputSI("REC", NodeRole.SOURCE, elevation_m=0.0),
    NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
    NetworkNodeInputSI("EV1", NodeRole.SINK, elevation_m=3.5),
    NetworkNodeInputSI("EV2", NodeRole.SINK, elevation_m=-2.0),
    NetworkNodeInputSI("EV3", NodeRole.SINK, elevation_m=1.0),
]
_PERM_EDGES = [
    NetworkEdgeInputSI("e_m", "REC", "J1", _make_pipe("cu_16", 0.016), length_m=6.0),
    NetworkEdgeInputSI("e_1", "J1", "EV1", _make_pipe("cu_10", 0.010), length_m=11.0),
    NetworkEdgeInputSI("e_2", "J1", "EV2", _make_pipe("cu_12", 0.012), length_m=9.0),
    NetworkEdgeInputSI("e_3", "J1", "EV3", _make_pipe("cu_10", 0.010), length_m=8.0),
]


def _run_perm_pipeline(
    nodes: list[NetworkNodeInputSI],
    edges: list[NetworkEdgeInputSI],
) -> tuple[float, str, float, float, float, bool]:
    validated = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R134a",
            nodes=tuple(nodes),
            edges=tuple(edges),
        )
    )
    sol = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=validated,
            pressure_mode=NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
            leaf_flows=(
                LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=0.030),
                LeafFlowBoundarySI("EV2", nominal_mass_flow_kg_s=0.025),
                LeafFlowBoundarySI("EV3", nominal_mass_flow_kg_s=0.020),
            ),
            root_thermal=ThermalBoundarySpecSI(subcooling_k=7.0),
            leaf_pressure_limits=(
                LeafPressureLimitSI("EV1", 920_000.0),
                LeafPressureLimitSI("EV2", 900_000.0),
                LeafPressureLimitSI("EV3", 910_000.0),
            ),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=validated, solution=sol)
    return (
        sol.root_pressure_pa,
        diag.critical_path.leaf_node_id,
        diag.critical_path.delta_p_tot_pa,
        diag.total_internal_volume_m3,
        diag.total_fluid_charge_kg,
        diag.is_all_ok,
    )


_BASELINE_PERM = _run_perm_pipeline(_PERM_NODES, _PERM_EDGES)


@settings(max_examples=12, deadline=None)
@given(
    node_order=st.permutations(_PERM_NODES),
    edge_order=st.permutations(_PERM_EDGES),
)
def test_scenario_d_permutation_invariance_end_to_end(
    node_order: list[NetworkNodeInputSI],
    edge_order: list[NetworkEdgeInputSI],
) -> None:
    res = _run_perm_pipeline(node_order, edge_order)
    assert abs(res[0] - _BASELINE_PERM[0]) <= 1e-9
    assert res[1] == _BASELINE_PERM[1]
    assert abs(res[2] - _BASELINE_PERM[2]) <= 1e-9
    assert abs(res[3] - _BASELINE_PERM[3]) <= 1e-9
    assert abs(res[4] - _BASELINE_PERM[4]) <= 1e-9
    assert res[5] is _BASELINE_PERM[5]


@settings(max_examples=12, deadline=None)
@given(
    m1=st.floats(min_value=0.005, max_value=0.05, allow_nan=False, allow_infinity=False),
    m2=st.floats(min_value=0.005, max_value=0.05, allow_nan=False, allow_infinity=False),
    l_main=st.floats(min_value=2.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    l1=st.floats(min_value=2.0, max_value=25.0, allow_nan=False, allow_infinity=False),
    l2=st.floats(min_value=2.0, max_value=25.0, allow_nan=False, allow_infinity=False),
)
def test_scenario_d_balance_pressure_potential_and_charge_consistency(
    m1: float,
    m2: float,
    l_main: float,
    l1: float,
    l2: float,
) -> None:
    p_16 = _make_pipe("cu_16", 0.016)
    p_12 = _make_pipe("cu_12", 0.012)
    validated = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R134a",
            nodes=(
                NetworkNodeInputSI("REC", NodeRole.SOURCE, elevation_m=0.0),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION, elevation_m=0.0),
                NetworkNodeInputSI("EV1", NodeRole.SINK, elevation_m=1.5),
                NetworkNodeInputSI("EV2", NodeRole.SINK, elevation_m=-1.5),
            ),
            edges=(
                NetworkEdgeInputSI("e_m", "REC", "J1", p_16, length_m=l_main),
                NetworkEdgeInputSI("e_1", "J1", "EV1", p_12, length_m=l1),
                NetworkEdgeInputSI("e_2", "J1", "EV2", p_12, length_m=l2),
            ),
        )
    )
    sol = solve_zone_network_si(
        ZoneNetworkSolverInputSI(
            network=validated,
            pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
            leaf_flows=(
                LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=m1),
                LeafFlowBoundarySI("EV2", nominal_mass_flow_kg_s=m2),
            ),
            root_pressure_pa=1_100_000.0,
            root_thermal=ThermalBoundarySpecSI(subcooling_k=8.0),
        )
    )
    diag = evaluate_zone_network_diagnostics_si(network=validated, solution=sol)

    # Bilans masy
    assert math.isclose(sol.balance.total_nominal_mass_flow_kg_s, m1 + m2, rel_tol=1e-12)
    assert math.isclose(sol.get_edge("e_m").nominal_mass_flow_kg_s, m1 + m2, rel_tol=1e-12)

    # Spojnosc potencjalu cisnienia wzdluz kazdej sciezki
    for path in diag.paths:
        sum_dp = sum(sol.get_edge(eid).delta_p_tot_pa for eid in path.edge_ids)
        assert abs(sum_dp - (path.p_start_pa - path.p_end_pa)) <= 1.0
        assert abs(sum_dp - path.delta_p_tot_pa) <= 1.0

    # Scisla rownosc ladunku masy i objetosci sieci z suma krawedzi
    sum_charge = sum(e.fluid_charge_kg for e in diag.edge_summaries)
    sum_vol = sum(e.internal_volume_m3 for e in diag.edge_summaries)
    assert math.isclose(diag.total_fluid_charge_kg, sum_charge, rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(diag.total_internal_volume_m3, sum_vol, rel_tol=1e-12, abs_tol=1e-12)