"""Unit and Hypothesis property tests for coolnet.ui.workbench_helpers."""

# Patch 1-2: Organized import blocks (I001), filtered project-level runner functions in
# _solve_project, and selected acoustically subcritical / topology-preserving pipes in
# Quick-Fix +1/-1 tests.

from __future__ import annotations

import inspect
import math
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import coolnet.project.runner as runner_mod
import coolnet.project.templates as templates_mod
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import NodeRole
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.thermo import PhaseRegion, SaturationReference
from coolnet.project.models import (
    CanvasPoint2D,
    CoolNetProjectSI,
    ProjectNodeSI,
    ProjectZoneSI,
    upsert_zone_edge,
)
from coolnet.project.runner import (
    ProjectCalculationReportSI,
    ZoneCalculationReportSI,
    ZoneRunStatus,
)
from coolnet.ui.canvas_geometry import CanvasRect2D
from coolnet.ui.unit_presenter import EdgeCanvasLabelView, VisualDiagnosticLevel
from coolnet.ui.workbench_helpers import (
    SchematicSymbolKind,
    WorkbenchHelperError,
    apply_pipe_to_edge,
    build_saturation_table_si,
    compute_edge_cumulative_dp_pa,
    compute_edge_label_placement,
    connect_nodes_direct,
    convert_local_loss_metrics_si,
    default_role_for_symbol,
    duplicate_zone_node,
    evaluate_fluid_point_si,
    format_two_line_edge_label,
    infer_node_symbol_kind,
    insert_palette_node,
    reverse_zone_edge,
    role_to_ascii_pl,
    snap_angle_45,
    suggest_quick_fix_pipe,
    symbol_kind_to_ascii_pl,
    visual_level_to_ascii_pl,
    zone_type_to_ascii_pl,
)


def _solve_project(project: CoolNetProjectSI) -> ProjectCalculationReportSI:
    repo = CatalogRepository()
    for fn_name, fn in inspect.getmembers(runner_mod, inspect.isfunction):
        if fn_name.startswith("_"):
            continue
        sig = inspect.signature(fn)
        if "project" not in sig.parameters:
            continue
        kwargs: dict[str, object] = {}
        if "repo" in sig.parameters:
            kwargs["repo"] = repo
        if "catalog" in sig.parameters:
            kwargs["catalog"] = repo
        try:
            rep = fn(project, **kwargs)
        except (TypeError, ValueError, AttributeError, KeyError):
            continue
        if isinstance(rep, ProjectCalculationReportSI):
            return rep
    raise AssertionError("Runner function for CoolNetProjectSI not found.")


def _load_any_suction_project() -> CoolNetProjectSI:
    repo = CatalogRepository()
    for fn_name, fn in inspect.getmembers(templates_mod, inspect.isfunction):
        if fn_name.startswith("_"):
            continue
        sig = inspect.signature(fn)
        if not sig.parameters:
            continue
        kwargs: dict[str, object] = {}
        if "repo" in sig.parameters:
            kwargs["repo"] = repo
        if "catalog" in sig.parameters:
            kwargs["catalog"] = repo
        for token in ("dx_suction_branched", "dx_three_zone_system"):
            try:
                proj = fn(token, **kwargs)
            except (TypeError, ValueError, KeyError):
                continue
            if isinstance(proj, CoolNetProjectSI) and any(
                z.zone_type == PipelineZone.SUCTION for z in proj.zones
            ):
                return proj
    raise AssertionError("Could not instantiate suction template project.")


def test_ascii_pl_dictionaries_and_symbol_inference() -> None:
    for role in NodeRole:
        txt = role_to_ascii_pl(role)
        assert txt and all(ord(c) < 128 for c in txt)
    for zt in PipelineZone:
        txt = zone_type_to_ascii_pl(zt)
        assert txt and all(ord(c) < 128 for c in txt)
    for lvl in VisualDiagnosticLevel:
        txt = visual_level_to_ascii_pl(lvl)
        assert txt and not txt.isdigit() and all(ord(c) < 128 for c in txt)
    for sym in SchematicSymbolKind:
        txt = symbol_kind_to_ascii_pl(sym)
        assert txt and all(ord(c) < 128 for c in txt)

    assert (
        default_role_for_symbol(SchematicSymbolKind.EVAPORATOR, PipelineZone.SUCTION)
        == NodeRole.SOURCE
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.EVAPORATOR, PipelineZone.LIQUID)
        == NodeRole.SINK
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.COMPRESSOR, PipelineZone.SUCTION)
        == NodeRole.SINK
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.COMPRESSOR, PipelineZone.DISCHARGE)
        == NodeRole.SOURCE
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.CONDENSER, PipelineZone.DISCHARGE)
        == NodeRole.SINK
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.CONDENSER, PipelineZone.LIQUID)
        == NodeRole.SOURCE
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.TEE, PipelineZone.SUCTION)
        == NodeRole.JUNCTION
    )
    assert (
        default_role_for_symbol(SchematicSymbolKind.VALVE, PipelineZone.LIQUID)
        == NodeRole.THROUGH
    )


@settings(max_examples=60, deadline=None)
@given(
    ax=st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    ay=st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    dx=st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    dy=st.floats(min_value=-500.0, max_value=500.0, allow_nan=False, allow_infinity=False),
)
def test_prop_snap_angle_45_preserves_radius_and_octant(
    ax: float,
    ay: float,
    dx: float,
    dy: float,
) -> None:
    anchor = CanvasPoint2D(ax, ay)
    target = CanvasPoint2D(ax + dx, ay + dy)
    snapped = snap_angle_45(anchor, target)
    r_orig = math.hypot(dx, dy)
    if r_orig < 1e-9:
        assert snapped == anchor
    else:
        r_new = math.hypot(snapped.x - ax, snapped.y - ay)
        assert r_new == pytest.approx(r_orig, rel=1e-11, abs=1e-11)
        angle = math.atan2(snapped.y - ay, snapped.x - ax)
        ratio = angle / (math.pi / 4.0)
        assert ratio == pytest.approx(round(ratio), abs=1e-9)


@settings(max_examples=60, deadline=None)
@given(
    x0=st.floats(min_value=-300.0, max_value=1200.0, allow_nan=False, allow_infinity=False),
    y0=st.floats(min_value=-300.0, max_value=900.0, allow_nan=False, allow_infinity=False),
    x1=st.floats(min_value=-300.0, max_value=1200.0, allow_nan=False, allow_infinity=False),
    y1=st.floats(min_value=-300.0, max_value=900.0, allow_nan=False, allow_infinity=False),
    vp_w=st.floats(min_value=220.0, max_value=1920.0, allow_nan=False, allow_infinity=False),
    vp_h=st.floats(min_value=80.0, max_value=1080.0, allow_nan=False, allow_infinity=False),
    ox=st.floats(min_value=-80.0, max_value=80.0, allow_nan=False, allow_infinity=False),
    oy=st.floats(min_value=-80.0, max_value=80.0, allow_nan=False, allow_infinity=False),
)
def test_prop_label_placement_always_inside_viewport(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    vp_w: float,
    vp_h: float,
    ox: float,
    oy: float,
) -> None:
    placement = compute_edge_label_placement(
        [CanvasPoint2D(x0, y0), CanvasPoint2D(x1, y1)],
        vp_w,
        vp_h,
        user_offset_px=CanvasPoint2D(ox, oy),
        margin_px=6.0,
    )
    assert placement.bbox_px.x_min >= 6.0 - 1e-9
    assert placement.bbox_px.x_max <= vp_w - 6.0 + 1e-9
    assert placement.bbox_px.y_min >= 6.0 - 1e-9
    assert placement.bbox_px.y_max <= vp_h - 6.0 + 1e-9


def test_two_line_label_obstacle_repulsion_and_user_offset() -> None:
    view = EdgeCanvasLabelView(
        edge_id="E-1",
        pipe_label="Cu 35x1.5",
        velocity_text="8.38 m/s",
        delta_p_text="3.11 kPa",
        delta_t_sat_text="0.33 K",
        compact_text="Cu 35x1.5",
    )
    lbl_warn = format_two_line_edge_label(view, VisualDiagnosticLevel.CRITICAL_ALARM)
    assert lbl_warn.line1 == "Cu 35x1.5 | v=8.38 m/s [!]"
    assert lbl_warn.line2 == "dp=3.11 kPa | dTsat=0.33 K"

    lbl_ok = format_two_line_edge_label(
        replace(view, delta_t_sat_text=None),
        VisualDiagnosticLevel.OK,
    )
    assert "[!]" not in lbl_ok.line1
    assert lbl_ok.line2 == "dp=3.11 kPa"

    poly = [CanvasPoint2D(100.0, 200.0), CanvasPoint2D(500.0, 200.0)]
    free_place = compute_edge_label_placement(poly, 800.0, 600.0)
    assert not free_place.collided_before_clamp
    assert free_place.center_px.y < 200.0

    upper_obstacle = CanvasRect2D(x_min=200.0, y_min=150.0, x_max=400.0, y_max=198.0)
    pushed = compute_edge_label_placement(
        poly,
        800.0,
        600.0,
        obstacle_rects_px=[upper_obstacle],
    )
    assert pushed.collided_before_clamp
    assert pushed.center_px.y > 200.0

    shifted = compute_edge_label_placement(
        poly,
        800.0,
        600.0,
        user_offset_px=CanvasPoint2D(35.0, -15.0),
    )
    assert shifted.center_px.x == pytest.approx(free_place.center_px.x + 35.0)
    assert shifted.center_px.y == pytest.approx(free_place.center_px.y - 15.0)


@settings(max_examples=60, deadline=None)
@given(
    d_in=st.floats(min_value=0.006, max_value=0.150, allow_nan=False, allow_infinity=False),
    kv=st.floats(min_value=0.2, max_value=250.0, allow_nan=False, allow_infinity=False),
    leq_m=st.floats(min_value=0.05, max_value=50.0, allow_nan=False, allow_infinity=False),
)
def test_prop_local_loss_metrics_roundtrip(
    d_in: float,
    kv: float,
    leq_m: float,
) -> None:
    from_kv = convert_local_loss_metrics_si(d_in, kv_m3_h=kv)
    back_kv = convert_local_loss_metrics_si(
        d_in,
        friction_factor=from_kv.friction_factor,
        zeta=from_kv.zeta,
    )
    assert back_kv.kv_m3_h is not None
    assert back_kv.kv_m3_h == pytest.approx(kv, rel=1e-9)

    from_leq = convert_local_loss_metrics_si(d_in, leq_m=leq_m)
    back_leq = convert_local_loss_metrics_si(
        d_in,
        friction_factor=from_leq.friction_factor,
        zeta=from_leq.zeta,
    )
    assert back_leq.leq_m == pytest.approx(leq_m, rel=1e-9)

    zero_res = convert_local_loss_metrics_si(d_in, zeta=0.0)
    assert zero_res.kv_m3_h is None
    assert zero_res.leq_m == 0.0


def test_graph_editing_and_double_reverse_involution() -> None:
    repo = CatalogRepository()
    pipe = repo.snapshot_pipe(repo.list_pipes(material_id="cu_dhp")[4].pipe_id)
    zone = ProjectZoneSI(
        zone_id="Z-1",
        name="Test Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R134a",
    )
    zone, evap = insert_palette_node(
        zone,
        SchematicSymbolKind.EVAPORATOR,
        CanvasPoint2D(50.0, 100.0),
        elevation_m=0.0,
    )
    zone, comp = insert_palette_node(
        zone,
        SchematicSymbolKind.COMPRESSOR,
        CanvasPoint2D(350.0, 220.0),
        elevation_m=2.5,
    )
    assert evap.node_id == "EVAP-1"
    assert comp.node_id == "COMP-1"
    assert infer_node_symbol_kind(evap, zone.zone_type) == SchematicSymbolKind.EVAPORATOR
    assert infer_node_symbol_kind(comp, zone.zone_type) == SchematicSymbolKind.COMPRESSOR

    zone, dup_evap = duplicate_zone_node(zone, evap.node_id)
    assert dup_evap.node_id == "EVAP-2"
    assert dup_evap.canvas_pos == CanvasPoint2D(90.0, 140.0)

    with pytest.raises(WorkbenchHelperError):
        connect_nodes_direct(zone, evap.node_id, evap.node_id, pipe)

    zone, edge = connect_nodes_direct(
        zone,
        evap.node_id,
        comp.node_id,
        pipe,
        length_m=14.0,
        waypoints=(CanvasPoint2D(150.0, 140.0), CanvasPoint2D(250.0, 180.0)),
    )
    assert edge.elevation_change_m == pytest.approx(2.5)


@settings(max_examples=60, deadline=None)
@given(
    elev=st.one_of(
        st.none(),
        st.floats(min_value=-20.0, max_value=20.0, allow_nan=False, allow_infinity=False),
    ),
    wx=st.floats(min_value=-200.0, max_value=200.0, allow_nan=False, allow_infinity=False),
    wy=st.floats(min_value=-200.0, max_value=200.0, allow_nan=False, allow_infinity=False),
)
def test_prop_reverse_zone_edge_twice_restores_zone(
    elev: float | None,
    wx: float,
    wy: float,
) -> None:
    repo = CatalogRepository()
    pipe = repo.snapshot_pipe(repo.list_pipes(material_id="cu_dhp")[3].pipe_id)
    zone = ProjectZoneSI(
        zone_id="Z-REV",
        name="Rev",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R134a",
    )
    zone, n1 = insert_palette_node(
        zone,
        SchematicSymbolKind.EVAPORATOR,
        CanvasPoint2D(0.0, 0.0),
    )
    zone, n2 = insert_palette_node(
        zone,
        SchematicSymbolKind.COMPRESSOR,
        CanvasPoint2D(100.0, 50.0),
    )
    zone, edge = connect_nodes_direct(
        zone,
        n1.node_id,
        n2.node_id,
        pipe,
        waypoints=(CanvasPoint2D(wx, wy), CanvasPoint2D(wx + 10.0, wy - 10.0)),
    )
    norm_elev = None if elev is None else (0.0 if elev == 0.0 else elev)
    zone = upsert_zone_edge(zone, replace(edge, elevation_change_m=norm_elev))
    rev_once = reverse_zone_edge(zone, edge.edge_id)
    rev_twice = reverse_zone_edge(rev_once, edge.edge_id)
    assert rev_twice == zone


def test_quick_fix_plus_one_minus_one_and_cumulative_dp() -> None:
    repo = CatalogRepository()
    cu_specs = sorted(
        repo.list_pipes(material_id="cu_dhp"),
        key=lambda s: s.inner_diameter_m,
    )
    base_proj = _load_any_suction_project()
    suc_idx = next(
        i for i, z in enumerate(base_proj.zones) if z.zone_type == PipelineZone.SUCTION
    )
    suc_zone = base_proj.zones[suc_idx]
    target_eid = suc_zone.edges[0].edge_id

    # Force +1 quick-fix with a tight (acoustically subcritical) copper pipe
    fix_up = None
    tiny_pipe = None
    zrep_small: ZoneCalculationReportSI | None = None
    for spec in cu_specs:
        if not (0.012 <= spec.inner_diameter_m <= 0.035):
            continue
        cand_pipe = repo.snapshot_pipe(spec.pipe_id)
        zone_small = apply_pipe_to_edge(suc_zone, target_eid, cand_pipe)
        zones_small = list(base_proj.zones)
        zones_small[suc_idx] = zone_small
        rep_cand = _solve_project(replace(base_proj, zones=tuple(zones_small)))
        zrep_cand = rep_cand.get_zone_report(zone_small.zone_id)
        if zrep_cand.status != ZoneRunStatus.SOLVED:
            continue
        cand_fix = suggest_quick_fix_pipe(zone_small, target_eid, zrep_cand, repo)
        if cand_fix is not None and cand_fix.step_direction == 1:
            fix_up = cand_fix
            tiny_pipe = cand_pipe
            zrep_small = zrep_cand
            break

    assert fix_up is not None and tiny_pipe is not None and zrep_small is not None
    cum_dp = compute_edge_cumulative_dp_pa(target_eid, zrep_small)
    assert cum_dp is not None and cum_dp > 0.0
    assert fix_up.step_direction == 1
    assert fix_up.suggested_pipe.inner_diameter_m > tiny_pipe.inner_diameter_m
    assert fix_up.button_text_ascii_pl.startswith("Napraw: zmien na ")

    # Force -1 oil-return quick-fix on an oversized upward suction segment
    fix_down = None
    huge_pipe = None
    for spec in reversed(cu_specs[-4:]):
        cand_huge = repo.snapshot_pipe(spec.pipe_id)
        zone_riser = apply_pipe_to_edge(suc_zone, target_eid, cand_huge)
        zones_riser = list(base_proj.zones)
        zones_riser[suc_idx] = zone_riser
        rep_riser = _solve_project(replace(base_proj, zones=tuple(zones_riser)))
        zrep_riser = rep_riser.get_zone_report(zone_riser.zone_id)
        if zrep_riser.status != ZoneRunStatus.SOLVED:
            continue
        cand_down = suggest_quick_fix_pipe(zone_riser, target_eid, zrep_riser, repo)
        if cand_down is not None and cand_down.step_direction == -1:
            fix_down = cand_down
            huge_pipe = cand_huge
            break

    assert fix_down is not None and huge_pipe is not None
    assert fix_down.step_direction == -1
    assert fix_down.suggested_pipe.inner_diameter_m < huge_pipe.inner_diameter_m


def test_thermo_calculators_r134a_and_r448a() -> None:
    rows_r134a = build_saturation_table_si(
        "R134a",
        t_min_k=253.15,
        t_max_k=303.15,
        step_k=10.0,
    )
    assert len(rows_r134a) == 6
    assert rows_r134a[0].glide_k == pytest.approx(0.0, abs=1e-3)
    assert rows_r134a[0].p_sat_pa < rows_r134a[-1].p_sat_pa
    assert rows_r134a[0].h_latent_j_kg > 100_000.0

    rows_r448a = build_saturation_table_si(
        "R448A",
        t_min_k=253.15,
        t_max_k=293.15,
        step_k=20.0,
        reference=SaturationReference.DEW,
    )
    assert len(rows_r448a) == 3
    assert rows_r448a[0].glide_k > 1.0

    st_sh = evaluate_fluid_point_si("R134a", 350_000.0, superheat_k=10.0)
    assert st_sh.phase == PhaseRegion.SUPERHEATED_VAPOR
    assert st_sh.superheat_k == pytest.approx(10.0, abs=0.05)

    st_sc = evaluate_fluid_point_si("R448A", 1_200_000.0, subcooling_k=5.0)
    assert st_sc.phase == PhaseRegion.SUBCOOLED_LIQUID
    assert st_sc.subcooling_k == pytest.approx(5.0, abs=0.05)

    st_pt = evaluate_fluid_point_si("R134a", 350_000.0, t_k=300.0)
    assert st_pt.rho_kg_m3 > 0.0

    with pytest.raises(WorkbenchHelperError):
        evaluate_fluid_point_si("R134a", 350_000.0, t_k=300.0, superheat_k=5.0)


def test_insert_infer_and_duplicate_node_preserve_symbol_kind() -> None:
    empty_zone = ProjectZoneSI(
        zone_id="z_sym",
        name="Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R449A",
    )
    zone1, valve_node = insert_palette_node(
        empty_zone,
        SchematicSymbolKind.VALVE,
        CanvasPoint2D(100.0, 150.0),
        node_id="N-CUSTOM",
        label="Element X",
    )
    assert valve_node.symbol_kind == "valve"
    assert infer_node_symbol_kind(valve_node, PipelineZone.SUCTION) == SchematicSymbolKind.VALVE

    overridden_role_node = replace(valve_node, role=NodeRole.SOURCE)
    assert (
        infer_node_symbol_kind(overridden_role_node, PipelineZone.SUCTION)
        == SchematicSymbolKind.VALVE
    )

    unknown_sym_node = ProjectNodeSI(
        node_id="EVAP-9",
        role=NodeRole.SOURCE,
        label="Chamber",
        symbol_kind="unknown_custom_symbol",
    )
    assert (
        infer_node_symbol_kind(unknown_sym_node, PipelineZone.SUCTION)
        == SchematicSymbolKind.EVAPORATOR
    )

    zone2, dup_node = duplicate_zone_node(zone1, "N-CUSTOM")
    assert dup_node.symbol_kind == "valve"
    assert dup_node.node_id.startswith("VALV-")
    assert infer_node_symbol_kind(dup_node, zone2.zone_type) == SchematicSymbolKind.VALVE