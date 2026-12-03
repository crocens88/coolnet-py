from __future__ import annotations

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
    NetworkSizingInputSI,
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
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.pipe_sizing import (
    NeighborRejectionCode,
    PipeSizingInputSI,
    SizingStatus,
    select_pipe_from_series_si,
)
from coolnet.core.pipe_solver import BoundaryStateInputSI
from coolnet.core.refrigeration_diag import PipelineZone


@lru_cache(maxsize=1)
def _cu_series() -> tuple[PipeSnapshotSI, ...]:
    repo = CatalogRepository()
    pipes = [repo.snapshot_pipe(p.pipe_id) for p in repo.list_pipes(material_id=MAT_CU_DHP)]
    pipes.sort(key=lambda p: (p.inner_diameter_m, p.max_pressure_pa, p.pipe_id))
    return tuple(pipes)


def test_single_pipe_neighbors_suction_velocity_or_dp_and_oversized() -> None:
    series = _cu_series()
    req = PipeSizingInputSI(
        candidates=series,
        zone=PipelineZone.SUCTION,
        length_m=15.0,
        mass_flow_nominal_kg_s=0.05,
        boundary=BoundaryStateInputSI(p_abs_pa=3.5e5, superheat_k=8.0),
        fluid_name="R134a",
        min_load_fraction=1.0,
    )
    res = select_pipe_from_series_si(req)
    assert res.status is SizingStatus.SINGLE_PIPE_SELECTED
    assert res.selected_pipe is not None
    cmp = res.neighbor_comparison
    assert cmp is not None
    assert cmp.reference_pipe.pipe_id == res.selected_pipe.pipe_id
    assert cmp.reference_internal_volume_m3 == pytest.approx(
        res.selected_pipe.unit_volume_m3_per_m * req.length_m
    )

    assert cmp.smaller.step_direction == -1
    assert cmp.smaller.is_series_boundary is False
    assert cmp.smaller.pipe is not None
    assert cmp.smaller.pipe.inner_diameter_m < cmp.reference_pipe.inner_diameter_m
    assert cmp.smaller.internal_volume_m3 is not None
    assert cmp.smaller.internal_volume_m3 < cmp.reference_internal_volume_m3
    assert any(
        code in cmp.smaller.rejection_codes
        for code in (
            NeighborRejectionCode.MAX_VELOCITY_EXCEEDED,
            NeighborRejectionCode.PRESSURE_DROP_BUDGET_EXCEEDED,
        )
    )

    assert cmp.larger.step_direction == 1
    assert cmp.larger.is_series_boundary is False
    assert cmp.larger.pipe is not None
    assert cmp.larger.pipe.inner_diameter_m > cmp.reference_pipe.inner_diameter_m
    assert cmp.larger.internal_volume_m3 is not None
    assert cmp.larger.internal_volume_m3 > cmp.reference_internal_volume_m3
    assert any(
        code in cmp.larger.rejection_codes
        for code in (
            NeighborRejectionCode.OVERSIZED_VOLUME_PENALTY,
            NeighborRejectionCode.OIL_RETURN_FAILED,
        )
    )


def test_single_pipe_neighbors_liquid_flash_gas_or_subcooling() -> None:
    series = _cu_series()
    req = PipeSizingInputSI(
        candidates=series,
        zone=PipelineZone.LIQUID,
        length_m=30.0,
        mass_flow_nominal_kg_s=0.18,
        boundary=BoundaryStateInputSI(p_abs_pa=1.1e6, subcooling_k=2.5),
        fluid_name="R134a",
        elevation_change_m=0.0,
    )
    res = select_pipe_from_series_si(req)
    assert res.status is SizingStatus.SINGLE_PIPE_SELECTED
    cmp = res.neighbor_comparison
    assert cmp is not None
    assert cmp.smaller.pipe is not None
    assert any(
        code in cmp.smaller.rejection_codes
        for code in (
            NeighborRejectionCode.FLASH_GAS_OR_LOW_SUBCOOLING,
            NeighborRejectionCode.MAX_VELOCITY_EXCEEDED,
            NeighborRejectionCode.PRESSURE_DROP_BUDGET_EXCEEDED,
        )
    )
    assert cmp.larger.pipe is not None
    assert NeighborRejectionCode.OVERSIZED_VOLUME_PENALTY in cmp.larger.rejection_codes


def test_series_boundaries_smallest_and_largest_pipe() -> None:
    series = _cu_series()
    smallest_req = PipeSizingInputSI(
        candidates=series,
        zone=PipelineZone.LIQUID,
        length_m=2.0,
        mass_flow_nominal_kg_s=0.002,
        boundary=BoundaryStateInputSI(p_abs_pa=1.2e6, subcooling_k=5.0),
        fluid_name="R134a",
    )
    res_small = select_pipe_from_series_si(smallest_req)
    assert res_small.status is SizingStatus.SINGLE_PIPE_SELECTED
    assert res_small.selected_pipe is not None
    assert res_small.selected_pipe.pipe_id == series[0].pipe_id
    assert res_small.neighbor_comparison is not None
    assert res_small.neighbor_comparison.smaller.is_series_boundary is True
    assert res_small.neighbor_comparison.smaller.pipe is None
    assert res_small.neighbor_comparison.smaller.rejection_codes == (
        NeighborRejectionCode.SERIES_BOUNDARY,
    )
    assert res_small.neighbor_comparison.larger.is_series_boundary is False
    assert res_small.neighbor_comparison.larger.pipe is not None

    probe_res = select_pipe_from_series_si(
        PipeSizingInputSI(
            candidates=series,
            zone=PipelineZone.LIQUID,
            length_m=5.0,
            mass_flow_nominal_kg_s=0.06,
            boundary=BoundaryStateInputSI(p_abs_pa=1.2e6, subcooling_k=5.0),
            fluid_name="R134a",
        )
    )
    assert probe_res.status is SizingStatus.SINGLE_PIPE_SELECTED
    assert probe_res.selected_pipe is not None
    selected_idx = next(
        i for i, p in enumerate(series) if p.pipe_id == probe_res.selected_pipe.pipe_id
    )
    assert selected_idx > 0
    largest_subseries = series[: selected_idx + 1]
    largest_req = PipeSizingInputSI(
        candidates=largest_subseries,
        zone=PipelineZone.LIQUID,
        length_m=5.0,
        mass_flow_nominal_kg_s=0.06,
        boundary=BoundaryStateInputSI(p_abs_pa=1.2e6, subcooling_k=5.0),
        fluid_name="R134a",
    )
    res_large = select_pipe_from_series_si(largest_req)
    assert res_large.status is SizingStatus.SINGLE_PIPE_SELECTED
    assert res_large.selected_pipe is not None
    assert res_large.selected_pipe.pipe_id == largest_subseries[-1].pipe_id
    assert res_large.neighbor_comparison is not None
    assert res_large.neighbor_comparison.larger.is_series_boundary is True
    assert res_large.neighbor_comparison.larger.pipe is None
    assert res_large.neighbor_comparison.larger.rejection_codes == (
        NeighborRejectionCode.SERIES_BOUNDARY,
    )
    assert res_large.neighbor_comparison.smaller.is_series_boundary is False
    assert res_large.neighbor_comparison.smaller.pipe is not None


def test_network_sizing_neighbors_including_locked_edge() -> None:
    series = _cu_series()
    initial_pipe = series[4]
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
    solver_input = ZoneNetworkSolverInputSI(
        network=net,
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=4.4e5,
        leaf_flows=(
            LeafFlowBoundarySI("EV1", nominal_mass_flow_kg_s=0.04),
            LeafFlowBoundarySI("EV2", nominal_mass_flow_kg_s=0.05),
        ),
        leaf_thermal_specs=(
            LeafThermalBoundarySI("EV1", ThermalBoundarySpecSI(superheat_k=8.0)),
            LeafThermalBoundarySI("EV2", ThermalBoundarySpecSI(superheat_k=8.0)),
        ),
    )
    res = size_zone_network_si(
        NetworkSizingInputSI(
            solver_input=solver_input,
            candidates=series,
            locked_edge_ids=("E1",),
        )
    )

    by_id = {s.edge_id: s for s in res.edge_summaries}
    e1 = by_id["E1"]
    assert e1.status is EdgeSizingStatus.LOCKED
    assert e1.was_modified is False
    assert e1.selected_pipe.pipe_id == initial_pipe.pipe_id
    assert e1.neighbor_comparison is not None
    assert e1.neighbor_comparison.reference_pipe.pipe_id == initial_pipe.pipe_id
    assert e1.neighbor_comparison.smaller.pipe is not None
    assert e1.neighbor_comparison.smaller.pipe.inner_diameter_m < initial_pipe.inner_diameter_m
    assert e1.neighbor_comparison.larger.pipe is not None
    assert e1.neighbor_comparison.larger.pipe.inner_diameter_m > initial_pipe.inner_diameter_m

    for eid in ("E2", "EMAIN"):
        summary = by_id[eid]
        assert summary.neighbor_comparison is not None
        assert summary.neighbor_comparison.reference_pipe.pipe_id == summary.selected_pipe.pipe_id


@settings(max_examples=8, deadline=None)
@given(
    mass_flow=st.floats(min_value=0.01, max_value=0.12, allow_nan=False, allow_infinity=False),
    length_m=st.floats(min_value=3.0, max_value=25.0, allow_nan=False, allow_infinity=False),
)
def test_neighbor_comparison_diameter_and_volume_monotonicity(
    mass_flow: float, length_m: float
) -> None:
    series = _cu_series()
    req = PipeSizingInputSI(
        candidates=series,
        zone=PipelineZone.LIQUID,
        length_m=length_m,
        mass_flow_nominal_kg_s=mass_flow,
        boundary=BoundaryStateInputSI(p_abs_pa=1.2e6, subcooling_k=5.0),
        fluid_name="R134a",
    )
    res = select_pipe_from_series_si(req)
    if res.status is not SizingStatus.SINGLE_PIPE_SELECTED:
        return
    cmp = res.neighbor_comparison
    assert cmp is not None
    if cmp.smaller.pipe is not None:
        assert cmp.smaller.pipe.inner_diameter_m < cmp.reference_pipe.inner_diameter_m
        assert cmp.smaller.internal_volume_m3 is not None
        assert cmp.smaller.internal_volume_m3 < cmp.reference_internal_volume_m3
    if cmp.larger.pipe is not None:
        assert cmp.larger.pipe.inner_diameter_m > cmp.reference_pipe.inner_diameter_m
        assert cmp.larger.internal_volume_m3 is not None
        assert cmp.larger.internal_volume_m3 > cmp.reference_internal_volume_m3