from __future__ import annotations

import tkinter as tk
from dataclasses import replace

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_sizing import (
    EdgeSizingStatus,
    NetworkSizingError,
    NetworkSizingStatus,
)
from coolnet.core.network_solver import (
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.refrigeration_diag import PipelineZone, default_zone_criteria_si
from coolnet.project.element_params import (
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    RiserConfigurationMode,
)
from coolnet.project.models import (
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    ZoneCalculationConfigSI,
    replace_project_zone,
)
from coolnet.project.runner import auto_size_project_zone_si
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.main_window import CoolNetMainWindow
from coolnet.ui.session_controller import ProjectSessionController


def _copper_candidates(repo: CatalogRepository):
    specs = repo.list_pipes(material_id="cu_dhp")
    return tuple(
        sorted(
            (repo.snapshot_pipe(spec.pipe_id) for spec in specs),
            key=lambda p: (p.inner_diameter_m, p.max_pressure_pa, p.pipe_id),
        )
    )


def _find_button_by_text(widget: tk.Misc, text: str) -> tk.Misc | None:
    for child in widget.winfo_children():
        try:
            if child.cget("text") == text:
                return child
        except tk.TclError:
            pass
        found = _find_button_by_text(child, text)
        if found is not None:
            return found
    return None


def _build_double_riser_suction_zone(repo: CatalogRepository) -> ProjectZoneSI:
    candidates = _copper_candidates(repo)
    initial_pipe = candidates[0]

    nodes = (
        ProjectNodeSI(node_id="EV1", role=NodeRole.SOURCE, label="Parownik", elevation_m=0.0),
        ProjectNodeSI(node_id="J1", role=NodeRole.THROUGH, label="Kolano", elevation_m=0.0),
        ProjectNodeSI(node_id="COMP", role=NodeRole.SINK, label="Kompresor", elevation_m=15.0),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="EHORIZ",
            source_node_id="EV1",
            target_node_id="J1",
            pipe=initial_pipe,
            length_m=5.0,
        ),
        ProjectEdgeSI(
            edge_id="ERISER",
            source_node_id="J1",
            target_node_id="COMP",
            pipe=initial_pipe,
            length_m=15.0,
            elevation_change_m=15.0,
        ),
    )
    calc = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=2.93e5,
        leaf_flows=(LeafFlowBoundarySI(node_id="EV1", nominal_mass_flow_kg_s=0.18),),
        leaf_thermal_specs=(
            LeafThermalBoundarySI(
                node_id="EV1",
                thermal=ThermalBoundarySpecSI(superheat_k=8.0),
            ),
        ),
        zone_min_load_fraction=0.2,
    )
    return ProjectZoneSI(
        zone_id="Z_RISER",
        name="Ssanie pion",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R134a",
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc,
    )


def test_auto_size_project_zone_si_updates_unlocked_and_preserves_locked_1_to_1() -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    tiny_pipe = candidates[0]

    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = proj.zones[0]
    locked_edge_id = zone.edges[0].edge_id
    base_d_in = zone.edges[0].pipe.inner_diameter_m
    oversized_locked_pipe = next(
        p for p in candidates if p.inner_diameter_m > base_d_in * 1.3
    )

    modified_edges = []
    for idx, edge in enumerate(zone.edges):
        if idx == 0:
            eng = EdgeEngineeringParamsSI(lock_diameter=True)
            modified_edges.append(
                replace(edge, pipe=oversized_locked_pipe, engineering=eng)
            )
        else:
            modified_edges.append(replace(edge, pipe=tiny_pipe))
    test_zone = replace(zone, edges=tuple(modified_edges))

    updated_zone, result = auto_size_project_zone_si(test_zone, candidates)

    assert isinstance(result.status, NetworkSizingStatus)
    assert updated_zone.get_edge(locked_edge_id) == test_zone.get_edge(locked_edge_id)
    assert result.get_edge_summary(locked_edge_id).status == EdgeSizingStatus.LOCKED

    pipe_by_id = result.pipe_by_edge_id()
    changed_unlocked = 0
    for edge in updated_zone.edges:
        if edge.edge_id == locked_edge_id:
            continue
        assert edge.pipe == pipe_by_id[edge.edge_id]
        if edge.pipe != tiny_pipe:
            changed_unlocked += 1
    assert changed_unlocked == len(zone.edges) - 1


def test_auto_size_project_zone_si_propagates_criteria_budget_and_insulation() -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = proj.zones[0]

    base_criteria = default_zone_criteria_si(zone.zone_type)
    custom_criteria = replace(
        base_criteria,
        max_velocity_m_s=base_criteria.max_velocity_m_s * 0.9,
    )
    ins_eng = EdgeEngineeringParamsSI(
        heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
        insulation_thickness_m=0.019,
    )
    edges = tuple(
        replace(edge, engineering=ins_eng) if i == 0 else edge
        for i, edge in enumerate(zone.edges)
    )
    calc = replace(
        zone.calculation,
        criteria_override=custom_criteria,
        zone_max_delta_t_sat_k=1.5,
    )
    test_zone = replace(zone, edges=edges, calculation=calc)

    updated_zone, result = auto_size_project_zone_si(test_zone, candidates)

    assert result.criteria == custom_criteria
    assert result.target_delta_t_sat_k == pytest.approx(1.5)
    assert len(updated_zone.edges) == len(test_zone.edges)
    assert updated_zone.edges[0].engineering is not None
    assert updated_zone.edges[0].engineering.heat_gain_mode == EdgeHeatGainMode.INSULATION_CALC


def test_auto_size_project_zone_si_sets_and_resets_double_riser_fields() -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    riser_zone = _build_double_riser_suction_zone(repo)

    updated_zone, result = auto_size_project_zone_si(
        riser_zone,
        candidates,
        allow_double_riser=True,
    )
    assert len(result.double_risers) >= 1
    plan = next(p for p in result.double_risers if p.edge_id == "ERISER")
    riser_edge = updated_zone.get_edge("ERISER")
    assert riser_edge.engineering is not None
    assert riser_edge.engineering.riser_mode == RiserConfigurationMode.DOUBLE_RISER
    assert riser_edge.engineering.auxiliary_riser_pipe == plan.recommendation.auxiliary_riser

    single_zone, single_result = auto_size_project_zone_si(
        updated_zone,
        candidates,
        allow_double_riser=False,
    )
    assert len(single_result.double_risers) == 0
    reset_edge = single_zone.get_edge("ERISER")
    assert reset_edge.engineering is not None
    assert reset_edge.engineering.riser_mode == RiserConfigurationMode.SINGLE
    assert reset_edge.engineering.auxiliary_riser_pipe is None


def test_auto_size_project_zone_si_errors_on_not_ready_or_empty_candidates() -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = proj.zones[0]

    with pytest.raises(NetworkSizingError):
        auto_size_project_zone_si(zone, ())

    not_ready_zone = replace(zone, edges=())
    with pytest.raises(NetworkSizingError):
        auto_size_project_zone_si(not_ready_zone, candidates)


def test_main_window_auto_size_button_and_single_undo_redo_transaction(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    tiny_pipe = candidates[0]

    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = proj.zones[0]
    locked_id = zone.edges[0].edge_id
    base_d_in = zone.edges[0].pipe.inner_diameter_m
    oversized_locked_pipe = next(
        p for p in candidates if p.inner_diameter_m > base_d_in * 1.3
    )
    undersized_edges = tuple(
        replace(
            e,
            pipe=oversized_locked_pipe,
            engineering=EdgeEngineeringParamsSI(lock_diameter=True),
        )
        if i == 0
        else replace(e, pipe=tiny_pipe)
        for i, e in enumerate(zone.edges)
    )
    proj = replace_project_zone(proj, replace(zone, edges=undersized_edges))

    session = ProjectSessionController(proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        catalog_repo=repo,
        enable_background_timers=False,
    )
    try:
        btn = _find_button_by_text(window, "Auto-dobor sieci")
        assert btn is not None

        zone_before = session.project.get_zone(zone.zone_id)
        assert not session.can_undo

        result = window.auto_size_active_zone()
        assert result is not None
        assert result.status.value in window.status_text
        assert "zmieniono=" in window.status_text
        assert "piony_podwojne=" in window.status_text
        assert window.status_text.isascii()

        zone_after = session.project.get_zone(zone.zone_id)
        assert zone_after.get_edge(locked_id) == zone_before.get_edge(locked_id)
        assert zone_after != zone_before
        assert session.can_undo

        session.undo()
        assert session.project.get_zone(zone.zone_id) == zone_before
        assert not session.can_undo

        session.redo()
        assert session.project.get_zone(zone.zone_id) == zone_after
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


def test_main_window_auto_size_handles_errors_without_raising(tk_root: tk.Tk) -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    tiny_pipe = candidates[0]

    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    session = ProjectSessionController(proj, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        catalog_repo=repo,
        enable_background_timers=False,
    )
    try:
        res_unknown_mat = window.auto_size_active_zone(material_id="unknown_material_xyz")
        assert res_unknown_mat is None
        assert "Auto-dobor sieci" in window.status_text
        assert window.status_text.isascii()

        zid = session.active_zone_id
        assert zid is not None
        session.apply_zone_edit(
            zid,
            lambda z: replace(
                z,
                edges=tuple(
                    replace(
                        e,
                        pipe=tiny_pipe,
                        engineering=EdgeEngineeringParamsSI(lock_diameter=True),
                    )
                    if i == 0
                    else e
                    for i, e in enumerate(z.edges)
                ),
            ),
            "Lock choked pipe for error test",
            immediate_calc=False,
        )
        res_choked = window.auto_size_active_zone()
        assert res_choked is None
        assert "Auto-dobor sieci: blad" in window.status_text
        assert window.status_text.isascii()

        session.apply_zone_edit(
            zid,
            lambda z: replace(z, edges=()),
            "Clear edges for error test",
            immediate_calc=False,
        )
        res_no_edges = window.auto_size_active_zone()
        assert res_no_edges is None
        assert "Auto-dobor sieci" in window.status_text
        assert window.status_text.isascii()
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


@settings(max_examples=8, deadline=None)
@given(
    budget_k=st.floats(min_value=0.5, max_value=3.0, allow_nan=False, allow_infinity=False),
    lock_first=st.booleans(),
)
def test_auto_size_project_zone_si_invariants_hypothesis(
    budget_k: float,
    lock_first: bool,
) -> None:
    repo = CatalogRepository()
    candidates = _copper_candidates(repo)
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = proj.zones[0]

    edges = tuple(
        replace(
            edge,
            engineering=EdgeEngineeringParamsSI(lock_diameter=lock_first),
        )
        if i == 0
        else edge
        for i, edge in enumerate(zone.edges)
    )
    calc = replace(zone.calculation, zone_max_delta_t_sat_k=budget_k)
    test_zone = replace(zone, edges=edges, calculation=calc)

    updated_zone, result = auto_size_project_zone_si(test_zone, candidates)

    assert len(updated_zone.edges) == len(test_zone.edges)
    assert len(updated_zone.nodes) == len(test_zone.nodes)
    assert result.target_delta_t_sat_k == pytest.approx(budget_k)

    pipe_by_id = result.pipe_by_edge_id()
    for orig, upd in zip(test_zone.edges, updated_zone.edges, strict=True):
        assert orig.edge_id == upd.edge_id
        if lock_first and orig.edge_id == test_zone.edges[0].edge_id:
            assert upd == orig
        else:
            assert upd.pipe == pipe_by_id[upd.edge_id]