from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.factory_data import MAT_CU_DHP
from coolnet.catalog.models import PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_sizing import NetworkSizingError
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project import (
    CircuitRunStatus,
    CoupledCircuitSizingResultSI,
    ProjectTemplateId,
    ZoneRunStatus,
    add_project_zone,
    auto_size_coupled_circuit_si,
    create_project_from_template_si,
    evaluate_project_si,
    evaluate_project_zone_si,
    replace_project_zone,
)
from coolnet.project.element_params import (
    EdgeEngineeringParamsSI,
    ZoneEngineeringParamsSI,
)

_REPO = CatalogRepository()


def _cu_pipe_snapshots() -> tuple[PipeSnapshotSI, ...]:
    pipes = sorted(
        _REPO.list_pipes(material_id=MAT_CU_DHP),
        key=lambda pipe: (pipe.inner_diameter_m, pipe.pipe_id),
    )
    return tuple(_REPO.snapshot_pipe(pipe.pipe_id) for pipe in pipes)


_CU_CANDIDATES = _cu_pipe_snapshots()


def test_evaluate_project_dx_three_zone_coupled_circuit() -> None:
    project = create_project_from_template_si(
        ProjectTemplateId.DX_THREE_ZONE_SYSTEM, repo=_REPO
    )
    report = evaluate_project_si(project)

    assert report.is_all_solved is True
    assert len(report.circuit_reports) == 1
    assert [zr.zone_id for zr in report.zone_reports] == [z.zone_id for z in project.zones]

    cr = report.get_circuit_report("CIRC-DX-1")
    assert cr.status == CircuitRunStatus.SOLVED
    assert cr.compressor is not None

    with pytest.raises(KeyError):
        report.get_circuit_report("MISSING-CIRC")

    liq_rep = report.get_zone_report("Z-LIQUID")
    suc_rep = report.get_zone_report("Z-SUCTION")
    dis_rep = report.get_zone_report("Z-DISCHARGE")

    assert liq_rep.solution is not None
    assert suc_rep.solution is not None
    assert dis_rep.solution is not None

    m_liq = liq_rep.solution.balance.total_nominal_mass_flow_kg_s
    m_suc = suc_rep.solution.balance.total_nominal_mass_flow_kg_s
    m_dis = dis_rep.solution.balance.total_nominal_mass_flow_kg_s

    assert m_liq == pytest.approx(m_suc, rel=1e-6, abs=1e-7)
    assert m_suc == pytest.approx(m_dis, rel=1e-6, abs=1e-7)
    assert cr.compressor.mass_flow_kg_s == pytest.approx(m_suc, rel=1e-6, abs=1e-7)

    assert liq_rep.liquid_expansion is not None
    txv1 = liq_rep.liquid_expansion.get_leaf("TXV-1")
    txv2 = liq_rep.liquid_expansion.get_leaf("TXV-2")
    assert txv1.available_dp_pa is not None and txv1.available_dp_pa > 0.0
    assert txv2.available_dp_pa is not None and txv2.available_dp_pa > 0.0


def test_evaluate_project_glycol_secondary_balancing_and_independent_liquid() -> None:
    glycol_proj = create_project_from_template_si(
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, repo=_REPO
    )
    glycol_rep = evaluate_project_si(glycol_proj)
    assert glycol_rep.is_all_solved is True
    assert glycol_rep.circuit_reports == ()

    z_glycol = glycol_rep.zone_reports[0]
    assert z_glycol.secondary_balancing is not None
    assert z_glycol.secondary_balancing.critical_leaf_node_id is not None
    assert len(z_glycol.secondary_balancing.branches) == 2

    low_pump_zone = replace(
        glycol_proj.zones[0],
        engineering=ZoneEngineeringParamsSI(source_available_dp_pa=50.0),
    )
    low_pump_proj = replace_project_zone(glycol_proj, low_pump_zone)
    low_pump_rep = evaluate_project_si(low_pump_proj)
    assert low_pump_rep.is_all_solved is True
    assert low_pump_rep.zone_reports[0].secondary_balancing is not None
    assert low_pump_rep.zone_reports[0].secondary_balancing.is_all_ok is False
    assert low_pump_rep.is_all_diagnostics_ok is False

    liq_proj = create_project_from_template_si(
        ProjectTemplateId.DX_LIQUID_BRANCHED, repo=_REPO
    )
    liq_zone = liq_proj.zones[0]
    indep_liq_rep = evaluate_project_zone_si(liq_zone)
    assert indep_liq_rep.status == ZoneRunStatus.SOLVED
    assert indep_liq_rep.liquid_expansion is not None
    assert len(indep_liq_rep.liquid_expansion.leaves) == 2

    nodes_missing_card = tuple(
        replace(n, engineering=None) if n.node_id == "TXV-2" else n
        for n in liq_zone.nodes
    )
    indep_liq_no_cards = evaluate_project_zone_si(
        replace(liq_zone, nodes=nodes_missing_card)
    )
    assert indep_liq_no_cards.status == ZoneRunStatus.SOLVED
    assert indep_liq_no_cards.liquid_expansion is None


def test_error_isolation_broken_circuit_next_to_healthy_glycol_zone() -> None:
    dx_proj = create_project_from_template_si(
        ProjectTemplateId.DX_THREE_ZONE_SYSTEM, repo=_REPO
    )
    glycol_proj = create_project_from_template_si(
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, repo=_REPO
    )
    glycol_zone = replace(glycol_proj.zones[0], zone_id="Z-GLYCOL")
    combined = add_project_zone(dx_proj, glycol_zone)

    liq_zone = combined.get_zone("Z-LIQUID")
    incompatible_pipe = replace(liq_zone.edges[0].pipe, incompatible_fluids=("R448A",))
    broken_edges = (
        replace(liq_zone.edges[0], pipe=incompatible_pipe),
        *liq_zone.edges[1:],
    )
    broken_liq = replace(liq_zone, edges=broken_edges)
    broken_proj = replace_project_zone(combined, broken_liq)

    report = evaluate_project_si(broken_proj)
    assert report.is_all_solved is False
    assert report.is_all_diagnostics_ok is False
    assert report.get_circuit_report("CIRC-DX-1").status == CircuitRunStatus.FAILED

    assert report.get_zone_report("Z-LIQUID").status == ZoneRunStatus.FAILED
    assert report.get_zone_report("Z-SUCTION").status == ZoneRunStatus.FAILED
    assert report.get_zone_report("Z-DISCHARGE").status == ZoneRunStatus.FAILED

    healthy_rep = report.get_zone_report("Z-GLYCOL")
    assert healthy_rep.status == ZoneRunStatus.SOLVED
    assert healthy_rep.secondary_balancing is not None
    assert report.solved_count == 1
    assert report.failed_count == 3


def test_auto_size_coupled_circuit_with_locked_edge() -> None:
    base_proj = create_project_from_template_si(
        ProjectTemplateId.DX_THREE_ZONE_SYSTEM, repo=_REPO
    )
    suc_zone = base_proj.get_zone("Z-SUCTION")
    oversized_locked_pipe = _CU_CANDIDATES[-1]

    new_suc_edges = tuple(
        replace(
            edge,
            pipe=oversized_locked_pipe,
            engineering=EdgeEngineeringParamsSI(lock_diameter=True),
        )
        if edge.edge_id == "E-S1"
        else replace(edge, pipe=oversized_locked_pipe)
        for edge in suc_zone.edges
    )
    proj = replace_project_zone(base_proj, replace(suc_zone, edges=new_suc_edges))

    candidates_map = {
        PipelineZone.LIQUID: _CU_CANDIDATES,
        PipelineZone.SUCTION: _CU_CANDIDATES,
        PipelineZone.DISCHARGE: _CU_CANDIDATES,
    }
    sized_proj, sizing_res = auto_size_coupled_circuit_si(
        proj, "CIRC-DX-1", candidates_map
    )

    assert isinstance(sizing_res, CoupledCircuitSizingResultSI)
    assert sizing_res.circuit_id == "CIRC-DX-1"
    assert sizing_res.liquid_sizing is not None
    assert sizing_res.suction_sizing is not None
    assert sizing_res.discharge_sizing is not None
    assert sizing_res.circuit_report.status == CircuitRunStatus.SOLVED

    sized_suc = sized_proj.get_zone("Z-SUCTION")
    assert sized_suc.get_edge("E-S1").pipe == oversized_locked_pipe
    assert sized_suc.get_edge("E-S2").pipe.inner_diameter_m < oversized_locked_pipe.inner_diameter_m

    eval_after = evaluate_project_si(sized_proj)
    assert eval_after.is_all_solved is True

    with pytest.raises(NetworkSizingError):
        auto_size_coupled_circuit_si(proj, "NO-SUCH-CIRCUIT", _CU_CANDIDATES)


@settings(max_examples=8, deadline=None)
@given(
    avail_dp_pa=st.floats(
        min_value=100_000.0, max_value=400_000.0, allow_nan=False, allow_infinity=False
    )
)
def test_secondary_balancing_deficit_zero_when_pump_head_sufficient(
    avail_dp_pa: float,
) -> None:
    glycol_proj = create_project_from_template_si(
        ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, repo=_REPO
    )
    zone = replace(
        glycol_proj.zones[0],
        engineering=ZoneEngineeringParamsSI(source_available_dp_pa=avail_dp_pa),
    )
    rep = evaluate_project_zone_si(zone)
    assert rep.status == ZoneRunStatus.SOLVED
    assert rep.secondary_balancing is not None
    if avail_dp_pa >= rep.secondary_balancing.required_source_dp_pa:
        assert rep.secondary_balancing.is_source_dp_ok is True
        assert rep.secondary_balancing.source_dp_deficit_pa == 0.0