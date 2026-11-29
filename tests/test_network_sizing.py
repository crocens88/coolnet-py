from __future__ import annotations

import math
from functools import lru_cache

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.factory_data import MAT_CU_DHP
from coolnet.catalog.models import PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_sizing import (
    EdgeSizingStatus,
    NetworkSizingError,
    NetworkSizingInputSI,
    NetworkSizingStatus,
    compute_pressure_drop_budget_from_delta_t_sat_si,
    size_zone_network_si,
)
from coolnet.core.network_solver import (
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
    ZoneNetworkSolverInputSI,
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
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.thermo import SaturationReference


@lru_cache(maxsize=1)
def _copper_series() -> tuple[PipeSnapshotSI, ...]:
    repo = CatalogRepository()
    pipes = [repo.snapshot_pipe(p.pipe_id) for p in repo.list_pipes(material_id=MAT_CU_DHP)]
    pipes.sort(key=lambda p: (p.inner_diameter_m, p.outer_diameter_m, p.pipe_id))
    return tuple(pipes)


def _build_r448a_suction_solver_input(
    initial_pipe: PipeSnapshotSI,
    flow_1: float = 0.04,
    flow_2: float = 0.05,
    zone_min_load_fraction: float = 1.0,
) -> ZoneNetworkSolverInputSI:
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SUCTION,
            fluid_name="R448A",
            nodes=(
                NetworkNodeInputSI("EV1", NodeRole.SOURCE),
                NetworkNodeInputSI("EV2", NodeRole.SOURCE),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION),
                NetworkNodeInputSI("COMP", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("E1", "EV1", "J1", initial_pipe, length_m=10.0),
                NetworkEdgeInputSI("E2", "EV2", "J1", initial_pipe, length_m=12.0),
                NetworkEdgeInputSI("EMAIN", "J1", "COMP", initial_pipe, length_m=8.0),
            ),
        )
    )
    return ZoneNetworkSolverInputSI(
        network=net,
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=4.4e5,
        leaf_flows=(
            LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=flow_1),
            LeafFlowBoundarySI("EV2", nominal_mass_flow_kg_s=flow_2),
        ),
        leaf_thermal_specs=(
            LeafThermalBoundarySI("EV1", ThermalBoundarySpecSI(superheat_k=8.0)),
            LeafThermalBoundarySI("EV2", ThermalBoundarySpecSI(superheat_k=8.0)),
        ),
        zone_min_load_fraction=zone_min_load_fraction,
    )


def _build_mpg_solver_input(
    initial_pipe: PipeSnapshotSI,
    flow_1: float = 0.25,
    flow_2: float = 0.30,
    root_pressure_pa: float = 3.0e5,
) -> ZoneNetworkSolverInputSI:
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SECONDARY_FLUID,
            secondary_fluid=SecondaryFluidSpecSI(
                carrier=SecondaryFluidType.PROPYLENE_GLYCOL,
                mass_fraction=0.35,
            ),
            nodes=(
                NetworkNodeInputSI("PUMP", NodeRole.SOURCE),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION),
                NetworkNodeInputSI("C1", NodeRole.SINK),
                NetworkNodeInputSI("C2", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("EMAIN", "PUMP", "J1", initial_pipe, length_m=10.0),
                NetworkEdgeInputSI("E1", "J1", "C1", initial_pipe, length_m=12.0),
                NetworkEdgeInputSI("E2", "J1", "C2", initial_pipe, length_m=15.0),
            ),
        )
    )
    return ZoneNetworkSolverInputSI(
        network=net,
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=root_pressure_pa,
        root_thermal=ThermalBoundarySpecSI(t_k=268.15),
        leaf_flows=(
            LeafFlowBoundarySI("C1", nominal_mass_flow_kg_s=flow_1),
            LeafFlowBoundarySI("C2", nominal_mass_flow_kg_s=flow_2),
        ),
    )


def test_suction_r448a_zeotrope_reaches_optimal() -> None:
    series = _copper_series()
    solver_input = _build_r448a_suction_solver_input(series[0])
    result = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
        )
    )
    assert result.status is NetworkSizingStatus.OPTIMAL
    assert result.is_budget_met is True
    assert result.target_delta_t_sat_k is not None
    assert result.achieved_critical_delta_t_sat_k is not None
    assert result.achieved_critical_delta_t_sat_k <= result.target_delta_t_sat_k + 1e-6
    assert result.unfeasible_edge_ids == ()
    assert result.get_edge_summary("EMAIN").was_modified is True
    assert set(result.pipe_by_edge_id().keys()) == {"E1", "E2", "EMAIN"}
    with pytest.raises(KeyError):
        result.get_edge_summary("NON_EXISTENT")


def test_liquid_r134a_diverging_no_flash_gas_and_budget_met() -> None:
    series = _copper_series()
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.LIQUID,
            fluid_name="R134a",
            nodes=(
                NetworkNodeInputSI("REC", NodeRole.SOURCE),
                NetworkNodeInputSI("J1", NodeRole.JUNCTION),
                NetworkNodeInputSI("TXV1", NodeRole.SINK),
                NetworkNodeInputSI("TXV2", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI(
                    "EMAIN", "REC", "J1", series[0], length_m=8.0, elevation_change_m=0.5
                ),
                NetworkEdgeInputSI("E1", "J1", "TXV1", series[0], length_m=10.0),
                NetworkEdgeInputSI("E2", "J1", "TXV2", series[0], length_m=9.0),
            ),
        )
    )
    solver_input = ZoneNetworkSolverInputSI(
        network=net,
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=10.5e5,
        root_thermal=ThermalBoundarySpecSI(subcooling_k=5.0),
        leaf_flows=(
            LeafFlowBoundarySI("TXV1", nominal_mass_flow_kg_s=0.06),
            LeafFlowBoundarySI("TXV2", nominal_mass_flow_kg_s=0.08),
        ),
    )
    result = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
        )
    )
    assert result.status is NetworkSizingStatus.OPTIMAL
    assert result.is_budget_met is True
    assert result.target_delta_t_sat_k is not None
    assert result.achieved_critical_delta_t_sat_k is not None
    assert result.achieved_critical_delta_t_sat_k <= result.target_delta_t_sat_k + 1e-6
    assert result.diagnostics.min_subcooling_out_k is not None
    assert result.diagnostics.min_subcooling_out_k > 0.0


def test_secondary_fluid_mpg35_dp_budget_optimal() -> None:
    series = _copper_series()
    solver_input = _build_mpg_solver_input(series[0])
    result = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            max_delta_p_budget_pa=25000.0,
        )
    )
    assert result.status is NetworkSizingStatus.OPTIMAL
    assert result.is_budget_met is True
    assert result.target_delta_t_sat_k is None
    assert result.target_delta_p_pa == pytest.approx(25000.0)
    assert result.achieved_critical_delta_p_pa <= 25000.0 + 1e-6


def test_locked_edge_preserved_and_partial_locked_limit() -> None:
    series = _copper_series()
    medium_pipe = series[min(6, len(series) - 1)]
    solver_input = _build_mpg_solver_input(medium_pipe, flow_1=0.2, flow_2=0.2)

    res_one_lock = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            locked_edge_ids=("E1",),
            max_delta_p_budget_pa=30000.0,
        )
    )
    s_e1 = res_one_lock.get_edge_summary("E1")
    assert s_e1.status is EdgeSizingStatus.LOCKED
    assert s_e1.was_modified is False
    assert s_e1.selected_pipe == medium_pipe

    locked_small_pipe = series[min(5, len(series) - 1)]
    tight_input = _build_mpg_solver_input(locked_small_pipe, flow_1=0.10, flow_2=0.10)
    res_all_locked = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=tight_input,
            candidates=series,
            locked_edge_ids=("EMAIN", "E1", "E2"),
            max_delta_p_budget_pa=5000.0,
        )
    )
    assert res_all_locked.status is NetworkSizingStatus.PARTIAL_LOCKED_LIMIT
    assert res_all_locked.is_budget_met is False
    for eid in ("EMAIN", "E1", "E2"):
        es = res_all_locked.get_edge_summary(eid)
        assert es.status is EdgeSizingStatus.LOCKED
        assert es.was_modified is False
        assert es.selected_pipe == locked_small_pipe


def test_suction_riser_low_part_load_recommends_double_riser() -> None:
    series = _copper_series()
    net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.SUCTION,
            fluid_name="R134a",
            archetype_hint=TreeArchetype.CONVERGING,
            nodes=(
                NetworkNodeInputSI("EV1", NodeRole.SOURCE),
                NetworkNodeInputSI("J1", NodeRole.THROUGH),
                NetworkNodeInputSI("COMP", NodeRole.SINK),
            ),
            edges=(
                NetworkEdgeInputSI("EHORIZ", "EV1", "J1", series[0], length_m=5.0),
                NetworkEdgeInputSI(
                    "ERISER", "J1", "COMP", series[0], length_m=15.0, elevation_change_m=15.0
                ),
            ),
        )
    )
    solver_input = ZoneNetworkSolverInputSI(
        network=net,
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=2.93e5,
        leaf_flows=(LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=0.18),),
        leaf_thermal_specs=(
            LeafThermalBoundarySI("EV1", ThermalBoundarySpecSI(superheat_k=8.0)),
        ),
        zone_min_load_fraction=0.2,
    )
    result = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            allow_double_riser=True,
        )
    )
    riser_summary = result.get_edge_summary("ERISER")
    assert riser_summary.status is EdgeSizingStatus.DOUBLE_RISER
    assert riser_summary.double_riser is not None
    assert len(result.double_risers) >= 1
    plan = next(p for p in result.double_risers if p.edge_id == "ERISER")
    assert (
        plan.recommendation.small_riser.inner_diameter_m
        < plan.recommendation.auxiliary_riser.inner_diameter_m
    )


def test_undersized_series_marks_unfeasible_without_crash() -> None:
    series = _copper_series()
    tiny_series = series[:2]
    solver_input = _build_mpg_solver_input(
        tiny_series[0],
        flow_1=0.002,
        flow_2=0.08,
        root_pressure_pa=35.0e5,
    )
    result = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=tiny_series,
            max_delta_p_budget_pa=20000.0,
        )
    )
    assert result.status is NetworkSizingStatus.BUDGET_UNACHIEVABLE
    assert len(result.unfeasible_edge_ids) >= 1
    assert "EMAIN" in result.unfeasible_edge_ids or "E2" in result.unfeasible_edge_ids
    assert result.get_edge_summary("E1").status is EdgeSizingStatus.SINGLE_SELECTED


def test_idle_network_and_validation_errors() -> None:
    series = _copper_series()
    idle_input = _build_mpg_solver_input(series[2], flow_1=0.0, flow_2=0.0)
    idle_res = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=idle_input,
            candidates=series,
            locked_edge_ids=("E1",),
            max_delta_p_budget_pa=20000.0,
        )
    )
    assert idle_res.status is NetworkSizingStatus.IDLE_NETWORK
    assert idle_res.get_edge_summary("E1").status is EdgeSizingStatus.LOCKED
    assert idle_res.get_edge_summary("E2").status is EdgeSizingStatus.SKIPPED_INACTIVE
    assert idle_res.get_edge_summary("EMAIN").status is EdgeSizingStatus.SKIPPED_INACTIVE

    two_phase_net = validate_zone_network_si(
        ZoneNetworkInputSI(
            zone=PipelineZone.TWO_PHASE,
            fluid_name="R134a",
            nodes=(
                NetworkNodeInputSI("A", NodeRole.SOURCE),
                NetworkNodeInputSI("B", NodeRole.SINK),
            ),
            edges=(NetworkEdgeInputSI("E1", "A", "B", series[2], length_m=5.0),),
        )
    )
    tp_solver = ZoneNetworkSolverInputSI(
        network=two_phase_net,
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=4.0e5,
        root_thermal=ThermalBoundarySpecSI(quality=0.2),
        leaf_flows=(LeafFlowBoundarySI("B", nominal_mass_flow_kg_s=0.05),),
    )
    with pytest.raises(NetworkSizingError):
        size_zone_network_si(NetworkSizingInputSI(solver_input=tp_solver, candidates=series))

    valid_input = _build_mpg_solver_input(series[2])
    with pytest.raises(NetworkSizingError):
        size_zone_network_si(
            NetworkSizingInputSI(
                solver_input=valid_input,
                candidates=series,
                locked_edge_ids=("UNKNOWN_EDGE",),
            )
        )
    with pytest.raises(NetworkSizingError):
        size_zone_network_si(
            NetworkSizingInputSI(
                solver_input=valid_input,
                candidates=(),
            )
        )
    with pytest.raises(NetworkSizingError):
        size_zone_network_si(
            NetworkSizingInputSI(
                solver_input=valid_input,
                candidates=series,
                max_delta_p_budget_pa=math.nan,
            )
        )
    with pytest.raises(NetworkSizingError):
        size_zone_network_si(
            NetworkSizingInputSI(
                solver_input=valid_input,
                candidates=series,
                max_delta_p_budget_pa=True,
            )
        )
    with pytest.raises(NetworkSizingError):
        size_zone_network_si(
            NetworkSizingInputSI(
                solver_input=valid_input,
                candidates=series,
                max_global_iterations=0,
            )
        )


@settings(max_examples=25, deadline=None)
@given(
    fluid_name=st.sampled_from(("R134a", "R448A", "R290")),
    p_ref_pa=st.floats(min_value=2.5e5, max_value=8.0e5, allow_nan=False, allow_infinity=False),
    dt1=st.floats(min_value=0.1, max_value=3.0, allow_nan=False, allow_infinity=False),
    delta_dt=st.floats(min_value=0.05, max_value=2.0, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_dp_budget_strictly_monotonic_in_delta_t_sat(
    fluid_name: str,
    p_ref_pa: float,
    dt1: float,
    delta_dt: float,
) -> None:
    dt2 = dt1 + delta_dt
    dp1 = compute_pressure_drop_budget_from_delta_t_sat_si(
        fluid_name,
        p_ref_pa,
        dt1,
        sat_reference=SaturationReference.DEW,
    )
    dp2 = compute_pressure_drop_budget_from_delta_t_sat_si(
        fluid_name,
        p_ref_pa,
        dt2,
        sat_reference=SaturationReference.DEW,
    )
    assert dp2 > dp1


@settings(max_examples=25, deadline=None)
@given(
    flow_1=st.floats(min_value=0.05, max_value=0.30, allow_nan=False, allow_infinity=False),
    flow_2=st.floats(min_value=0.05, max_value=0.30, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_lock_invariant_and_budget_monotonicity(
    flow_1: float,
    flow_2: float,
) -> None:
    series = _copper_series()
    locked_pipe = series[min(7, len(series) - 1)]
    solver_input = _build_mpg_solver_input(locked_pipe, flow_1=flow_1, flow_2=flow_2)

    locked_res = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            locked_edge_ids=("E1",),
            max_delta_p_budget_pa=35000.0,
        )
    )
    e1_summary = locked_res.get_edge_summary("E1")
    assert e1_summary.selected_pipe == e1_summary.initial_pipe
    assert e1_summary.was_modified is False
    assert e1_summary.status is EdgeSizingStatus.LOCKED

    loose_res = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            max_delta_p_budget_pa=40000.0,
        )
    )
    tight_res = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            max_delta_p_budget_pa=15000.0,
        )
    )
    if (
        loose_res.status is NetworkSizingStatus.OPTIMAL
        and tight_res.status is NetworkSizingStatus.OPTIMAL
    ):
        assert (
            tight_res.achieved_critical_delta_p_pa
            <= loose_res.achieved_critical_delta_p_pa + 1e-6
        )