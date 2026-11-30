from __future__ import annotations

import tkinter as tk
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.factory_data import MAT_CU_DHP
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.element_params import (
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    ZoneEngineeringParamsSI,
)
from coolnet.project.models import CanvasPoint2D, ProjectZoneSI, upsert_zone_node
from coolnet.project.runner import (
    ZoneRunStatus,
    auto_size_project_zone_si,
    evaluate_project_si,
    evaluate_project_zone_si,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.main_window import CoolNetMainWindow
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.workbench_helpers import SchematicSymbolKind, insert_palette_node

_REPO = CatalogRepository()
_CU_CANDIDATES = tuple(
    sorted(
        (_REPO.snapshot_pipe(spec.pipe_id) for spec in _REPO.list_pipes(material_id=MAT_CU_DHP)),
        key=lambda p: (p.inner_diameter_m, p.max_pressure_pa, p.pipe_id),
    )
)
_BASE_SUCTION_ZONE = create_project_from_template_si(
    ProjectTemplateId.DX_SUCTION_BRANCHED,
    repo=_REPO,
).zones[0]


def _with_evap_powers(zone: ProjectZoneSI, powers_by_node: dict[str, float]) -> ProjectZoneSI:
    updated = zone
    for node_id, power_w in powers_by_node.items():
        node = updated.get_node(node_id)
        assert node.engineering is not None
        assert node.engineering.evaporator is not None
        new_evap = replace(
            node.engineering.evaporator,
            capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
            cooling_capacity_w=power_w,
        )
        new_eng = NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.EVAPORATOR,
            evaporator=new_evap,
        )
        updated = upsert_zone_node(updated, replace(node, engineering=new_eng))
    return updated


@pytest.mark.parametrize(
    ("template_id", "expected_evap_zone_ids"),
    [
        (ProjectTemplateId.DX_SUCTION_BRANCHED, ("Z-SUCTION",)),
        (ProjectTemplateId.DX_LIQUID_BRANCHED, ("Z-LIQUID",)),
        (ProjectTemplateId.DX_THREE_ZONE_SYSTEM, ("Z-SUCTION", "Z-LIQUID")),
        (ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED, ("Z-GLYCOL",)),
    ],
)
def test_factory_templates_have_cooling_power_evaporators_and_solve(
    template_id: ProjectTemplateId,
    expected_evap_zone_ids: tuple[str, ...],
) -> None:
    project = create_project_from_template_si(template_id, repo=_REPO)
    report = evaluate_project_si(project)
    assert report.is_all_solved is True

    for zone in project.zones:
        assert isinstance(zone.engineering, ZoneEngineeringParamsSI)
        zone_report = evaluate_project_zone_si(zone)
        assert zone_report.status == ZoneRunStatus.SOLVED

    for zid in expected_evap_zone_ids:
        zone = project.get_zone(zid)
        evap_nodes = [
            n
            for n in zone.nodes
            if n.engineering is not None
            and n.engineering.device_kind == NodeDeviceKind.EVAPORATOR
            and n.engineering.evaporator is not None
        ]
        assert len(evap_nodes) >= 2
        for evap_node in evap_nodes:
            assert evap_node.engineering is not None
            assert evap_node.engineering.evaporator is not None
            assert (
                evap_node.engineering.evaporator.capacity_mode
                == EvaporatorCapacityMode.COOLING_POWER
            )
            assert evap_node.engineering.evaporator.cooling_capacity_w > 0.0


def test_evaporator_card_overrides_static_leaf_flows_and_preserves_none_fallback() -> None:
    tiny_static_calc = replace(
        _BASE_SUCTION_ZONE.calculation,
        leaf_flows=(
            LeafFlowBoundarySI("EVAP-1", 0.002, 0.5),
            LeafFlowBoundarySI("EVAP-2", 0.003, 0.5),
        ),
    )
    zone_with_cards = replace(_BASE_SUCTION_ZONE, calculation=tiny_static_calc)
    zone_with_cards = _with_evap_powers(
        zone_with_cards,
        {"EVAP-1": 25_000.0, "EVAP-2": 15_000.0},
    )

    rep_cards = evaluate_project_zone_si(zone_with_cards)
    assert rep_cards.status == ZoneRunStatus.SOLVED
    assert rep_cards.solution is not None
    root_flow_cards = rep_cards.solution.get_node("COMP-1").nominal_mass_flow_kg_s
    assert root_flow_cards > 0.20

    _, size_res_cards = auto_size_project_zone_si(zone_with_cards, _CU_CANDIDATES)
    assert size_res_cards.solution.get_node("COMP-1").nominal_mass_flow_kg_s == pytest.approx(
        root_flow_cards, rel=1e-12
    )

    stripped_nodes = tuple(replace(n, engineering=None) for n in zone_with_cards.nodes)
    zone_fallback = replace(zone_with_cards, nodes=stripped_nodes)
    rep_fallback = evaluate_project_zone_si(zone_fallback)
    assert rep_fallback.status == ZoneRunStatus.SOLVED
    assert rep_fallback.solution is not None
    assert rep_fallback.solution.get_node("COMP-1").nominal_mass_flow_kg_s == pytest.approx(
        0.005, rel=1e-12
    )


def test_cooling_capacity_scales_root_flow_and_increases_sized_pipe_diameters() -> None:
    low_zone = _with_evap_powers(_BASE_SUCTION_ZONE, {"EVAP-1": 2_000.0, "EVAP-2": 2_000.0})
    high_zone = _with_evap_powers(_BASE_SUCTION_ZONE, {"EVAP-1": 40_000.0, "EVAP-2": 40_000.0})

    sized_low, res_low = auto_size_project_zone_si(low_zone, _CU_CANDIDATES)
    sized_high, res_high = auto_size_project_zone_si(high_zone, _CU_CANDIDATES)

    eval_low = evaluate_project_zone_si(sized_low)
    eval_high = evaluate_project_zone_si(sized_high)
    assert eval_low.status == ZoneRunStatus.SOLVED and eval_low.solution is not None
    assert eval_high.status == ZoneRunStatus.SOLVED and eval_high.solution is not None

    m_root_low = eval_low.solution.get_node("COMP-1").nominal_mass_flow_kg_s
    m_root_high = eval_high.solution.get_node("COMP-1").nominal_mass_flow_kg_s
    power_ratio = (40_000.0 + 40_000.0) / (2_000.0 + 2_000.0)
    assert m_root_high / m_root_low == pytest.approx(power_ratio, rel=1e-9)
    assert res_high.solution.get_node("COMP-1").nominal_mass_flow_kg_s == pytest.approx(
        m_root_high, rel=1e-12
    )
    assert res_low.solution.get_node("COMP-1").nominal_mass_flow_kg_s == pytest.approx(
        m_root_low, rel=1e-12
    )

    for edge_id in ("E-S1", "E-S2", "E-SM"):
        d_low = sized_low.get_edge(edge_id).pipe.inner_diameter_m
        d_high = sized_high.get_edge(edge_id).pipe.inner_diameter_m
        assert d_high > d_low


@pytest.mark.parametrize(
    ("symbol", "expected_kind"),
    [
        (SchematicSymbolKind.EVAPORATOR, NodeDeviceKind.EVAPORATOR),
        (SchematicSymbolKind.COMPRESSOR, NodeDeviceKind.COMPRESSOR),
        (SchematicSymbolKind.CONDENSER, NodeDeviceKind.CONDENSER),
        (SchematicSymbolKind.TEE, NodeDeviceKind.JUNCTION),
        (SchematicSymbolKind.VALVE, NodeDeviceKind.VALVE),
    ],
)
def test_insert_palette_node_populates_default_engineering_card(
    symbol: SchematicSymbolKind,
    expected_kind: NodeDeviceKind,
) -> None:
    empty_zone = ProjectZoneSI(
        zone_id="Z-PALETTE",
        name="Palette Test",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R134a",
    )
    updated_zone, created_node = insert_palette_node(
        empty_zone,
        symbol,
        CanvasPoint2D(120.0, 160.0),
    )
    stored = updated_zone.get_node(created_node.node_id)
    assert stored == created_node
    assert created_node.engineering is not None
    assert created_node.engineering.device_kind == expected_kind
    if symbol == SchematicSymbolKind.EVAPORATOR:
        assert isinstance(created_node.engineering.evaporator, EvaporatorParamsSI)
        assert (
            created_node.engineering.evaporator.capacity_mode
            == EvaporatorCapacityMode.COOLING_POWER
        )
        assert created_node.engineering.evaporator.cooling_capacity_w > 0.0


def test_gui_click_evaporator_enter_kw_and_auto_size_end_to_end(tk_root: tk.Tk) -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=_REPO)
    session = ProjectSessionController(project, auto_calculate_on_init=False)
    window = CoolNetMainWindow(
        tk_root,
        session=session,
        catalog_repo=_REPO,
        enable_background_timers=False,
    )
    try:
        session.set_selection(node_ids=("EVAP-1",))
        window.inspector_panel.refresh()
        assert window.inspector_panel.inspector_mode == "node"
        assert window.inspector_panel.engineering_cards.layout_key == ("node", "evaporator")
        assert (
            window.inspector_panel.engineering_cards.quantity_buffers[
                "cooling_capacity_w"
            ].unit_symbol
            == "kW"
        )

        window.inspector_panel.set_field_text("cooling_capacity_w", "38.0")
        assert window.inspector_panel.apply_changes() is True

        zone_after_edit = session.project.get_zone("Z-SUCTION")
        evap1 = zone_after_edit.get_node("EVAP-1")
        assert evap1.engineering is not None and evap1.engineering.evaporator is not None
        assert evap1.engineering.evaporator.cooling_capacity_w == pytest.approx(38_000.0)

        d_branch_before = zone_after_edit.get_edge("E-S1").pipe.inner_diameter_m
        d_header_before = zone_after_edit.get_edge("E-SM").pipe.inner_diameter_m

        sizing_res = window.auto_size_active_zone()
        assert sizing_res is not None

        zone_after_size = session.project.get_zone("Z-SUCTION")
        assert zone_after_size.get_edge("E-S1").pipe.inner_diameter_m > d_branch_before
        assert zone_after_size.get_edge("E-SM").pipe.inner_diameter_m > d_header_before
    finally:
        session.close(discard_unsaved=True)
        window.destroy()


_POWER_PAIR_ST = (
    st.tuples(
        st.floats(min_value=1_000.0, max_value=60_000.0, allow_nan=False, allow_infinity=False),
        st.floats(min_value=1_000.0, max_value=60_000.0, allow_nan=False, allow_infinity=False),
    )
    .map(lambda pair: (min(pair), max(pair)))
    .filter(lambda pair: pair[1] - pair[0] >= 1e-3)
)


@settings(max_examples=15, deadline=None)
@given(powers=_POWER_PAIR_ST)
def test_hypothesis_monotonic_root_flow_and_pipe_diameters_with_cooling_power(
    powers: tuple[float, float],
) -> None:
    q1_w, q2_w = powers
    assert q1_w < q2_w

    zone_q1 = _with_evap_powers(_BASE_SUCTION_ZONE, {"EVAP-1": q1_w})
    zone_q2 = _with_evap_powers(_BASE_SUCTION_ZONE, {"EVAP-1": q2_w})

    sized_q1, res_q1 = auto_size_project_zone_si(zone_q1, _CU_CANDIDATES)
    sized_q2, res_q2 = auto_size_project_zone_si(zone_q2, _CU_CANDIDATES)

    m_root_q1 = res_q1.solution.get_node("COMP-1").nominal_mass_flow_kg_s
    m_root_q2 = res_q2.solution.get_node("COMP-1").nominal_mass_flow_kg_s
    assert m_root_q1 < m_root_q2

    rep_q1 = evaluate_project_zone_si(sized_q1)
    rep_q2 = evaluate_project_zone_si(sized_q2)
    assert rep_q1.status == ZoneRunStatus.SOLVED and rep_q1.solution is not None
    assert rep_q2.status == ZoneRunStatus.SOLVED and rep_q2.solution is not None
    assert (
        rep_q1.solution.get_node("COMP-1").nominal_mass_flow_kg_s
        < rep_q2.solution.get_node("COMP-1").nominal_mass_flow_kg_s
    )

    assert (
        sized_q2.get_edge("E-S1").pipe.inner_diameter_m
        >= sized_q1.get_edge("E-S1").pipe.inner_diameter_m
    )
    assert (
        sized_q2.get_edge("E-SM").pipe.inner_diameter_m
        >= sized_q1.get_edge("E-SM").pipe.inner_diameter_m
    )
