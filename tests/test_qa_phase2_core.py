import copy
import math
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.cycle_balance import CycleMode
from coolnet.core.network_sizing import EdgeSizingStatus
from coolnet.core.pipe_sizing import (
    NeighborComparisonSI,
    NeighborRejectionCode,
    PipeSizingInputSI,
    SizingStatus,
    select_pipe_from_series_si,
)
from coolnet.core.pipe_solver import BoundaryStateInputSI
from coolnet.core.valve_sizing import (
    DEFAULT_MIN_EXPANSION_DP_PA,
    ExpansionBoundaryLeafInputSI,
    ValveSizingError,
    compute_kv_si,
    evaluate_liquid_expansion_boundaries_si,
    evaluate_secondary_balancing_si,
)
from coolnet.project.circuit_runner import (
    CircuitRunStatus,
    evaluate_coupled_circuit_si,
)
from coolnet.project.element_params import (
    CondenserParamsSI,
    EdgeEngineeringParamsSI,
    ElementParamsError,
    EvaporatorParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    resolve_condenser_outlet_state_si,
)
from coolnet.project.models import (
    PHASE2_DISABLED_FLUIDS,
    PROJECT_SCHEMA_VERSION,
    CanvasPoint2D,
    CoupledCircuitSI,
    ProjectModelError,
    ProjectUnderlaySI,
    remove_project_zone,
    replace_project_zone,
    validate_coupled_circuit_si,
    validate_project_si,
    validate_zone_document_si,
)
from coolnet.project.persistence import (
    UnsupportedSchemaVersionError,
    migrate_project_payload,
    project_from_dict,
    project_to_dict,
)
from coolnet.project.runner import (
    CoupledCircuitSizingResultSI,
    ZoneRunStatus,
    auto_size_coupled_circuit_si,
    auto_size_project_zone_si,
    evaluate_project_zone_si,
)
from coolnet.project.templates import (
    ProjectTemplateId,
    create_project_from_template_si,
)
from coolnet.ui.quick_pipe_calc import POPULAR_REFRIGERANTS


def _collect_dx_pipe_series():
    by_id = {}
    for tid in (
        ProjectTemplateId.DX_LIQUID_BRANCHED,
        ProjectTemplateId.DX_SUCTION_BRANCHED,
        ProjectTemplateId.DX_THREE_ZONE_SYSTEM,
    ):
        proj = create_project_from_template_si(tid)
        for zone in proj.zones:
            for edge in zone.edges:
                by_id[edge.pipe.pipe_id] = edge.pipe
    return tuple(sorted(by_id.values(), key=lambda p: p.inner_diameter_m))


def _with_liquid_ambient_heat(project, circuit, ambient_heat_w: float):
    liq_zone = project.get_zone(circuit.liquid_zone_id)
    updated_edges = tuple(
        replace(edge, ambient_heat_w=ambient_heat_w) for edge in liq_zone.edges
    )
    return replace_project_zone(project, replace(liq_zone, edges=updated_edges))


def test_coupled_circuit_ambient_heat_energy_and_power_balances():
    base_proj = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    circuit = base_proj.circuits[0]

    base_rep = evaluate_coupled_circuit_si(base_proj, circuit)
    assert base_rep.status == CircuitRunStatus.SOLVED
    assert base_rep.iterations >= 1
    assert base_rep.compressor is not None
    assert base_rep.condenser_heat_rejection_w is not None
    assert base_rep.h_condenser_out_j_kg is not None
    assert base_rep.liquid_bundle is not None
    assert base_rep.liquid_bundle.liquid_expansion is not None
    assert base_rep.suction_bundle is not None

    base_flows = {}
    for ev in base_rep.evaporators:
        if not ev.is_active:
            continue
        expected_m = ev.cooling_capacity_w / (ev.h_vapor_out_j_kg - ev.h_liquid_in_j_kg)
        assert ev.mass_flow_kg_s == pytest.approx(expected_m, rel=1e-4)
        liq_leaf = base_rep.liquid_bundle.liquid_expansion.get_leaf(ev.liquid_node_id)
        assert liq_leaf.mass_flow_kg_s == pytest.approx(ev.mass_flow_kg_s, rel=1e-5)
        base_flows[ev.evaporator_key] = ev.mass_flow_kg_s

    assert len(base_flows) >= 2
    comp = base_rep.compressor
    assert comp.power_w == pytest.approx(
        comp.mass_flow_kg_s * (comp.h_discharge_j_kg - comp.h_suction_j_kg),
        rel=1e-4,
    )
    assert base_rep.condenser_heat_rejection_w == pytest.approx(
        comp.mass_flow_kg_s * (comp.h_discharge_j_kg - base_rep.h_condenser_out_j_kg),
        rel=5e-3,
    )

    warm_proj = _with_liquid_ambient_heat(base_proj, circuit, 300.0)
    warm_rep = evaluate_coupled_circuit_si(warm_proj, warm_proj.circuits[0])
    assert warm_rep.status == CircuitRunStatus.SOLVED
    for ev in warm_rep.evaporators:
        if not ev.is_active:
            continue
        expected_m = ev.cooling_capacity_w / (ev.h_vapor_out_j_kg - ev.h_liquid_in_j_kg)
        assert ev.mass_flow_kg_s == pytest.approx(expected_m, rel=1e-4)
        assert ev.mass_flow_kg_s > base_flows[ev.evaporator_key]

    cool_proj = _with_liquid_ambient_heat(base_proj, circuit, -300.0)
    cool_rep = evaluate_coupled_circuit_si(cool_proj, cool_proj.circuits[0])
    assert cool_rep.status == CircuitRunStatus.SOLVED
    for ev in cool_rep.evaporators:
        if not ev.is_active:
            continue
        expected_m = ev.cooling_capacity_w / (ev.h_vapor_out_j_kg - ev.h_liquid_in_j_kg)
        assert ev.mass_flow_kg_s == pytest.approx(expected_m, rel=1e-4)
        assert ev.mass_flow_kg_s < base_flows[ev.evaporator_key]


def test_coupled_circuit_suction_simultaneity_and_auto_size():
    proj = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    circuit = proj.circuits[0]
    suc_zone = proj.get_zone(circuit.suction_zone_id)
    base_eng = suc_zone.engineering or ZoneEngineeringParamsSI()

    for f_sim in (0.7, 0.35):
        mod_zone = replace(suc_zone, engineering=replace(base_eng, simultaneity_factor=f_sim))
        mod_proj = replace_project_zone(proj, mod_zone)
        rep = evaluate_coupled_circuit_si(mod_proj, mod_proj.circuits[0])
        assert rep.status == CircuitRunStatus.SOLVED
        assert rep.compressor is not None
        active_flows = [ev.mass_flow_kg_s for ev in rep.evaporators if ev.is_active]
        assert len(active_flows) >= 2
        expected_m_comp = max(max(active_flows), f_sim * sum(active_flows))
        assert rep.compressor.mass_flow_kg_s == pytest.approx(expected_m_comp, rel=1e-5)

    assert compute_diversified_edge_flow_si(0.20, 0.20, 1, 0.6) == pytest.approx(0.20)
    assert compute_diversified_edge_flow_si(0.30, 0.15, 2, 0.7) == pytest.approx(0.21)
    assert compute_diversified_edge_flow_si(0.30, 0.20, 2, 0.5) == pytest.approx(0.20)

    candidates = _collect_dx_pipe_series()
    assert len(candidates) >= 3
    sized_proj, sizing_res = auto_size_coupled_circuit_si(proj, circuit.circuit_id, candidates)
    assert isinstance(sizing_res, CoupledCircuitSizingResultSI)
    assert sizing_res.circuit_id == circuit.circuit_id
    assert sizing_res.liquid_sizing is not None
    assert sizing_res.suction_sizing is not None
    assert sizing_res.discharge_sizing is not None
    assert sizing_res.circuit_report.status == CircuitRunStatus.SOLVED
    re_eval = evaluate_coupled_circuit_si(
        sized_proj,
        sized_proj.get_circuit(circuit.circuit_id),
    )
    assert re_eval.status == CircuitRunStatus.SOLVED


@settings(max_examples=80, deadline=None)
@given(
    mass_flow=st.floats(min_value=1e-4, max_value=50.0, allow_nan=False, allow_infinity=False),
    rho=st.floats(min_value=500.0, max_value=1500.0, allow_nan=False, allow_infinity=False),
    dp=st.floats(min_value=100.0, max_value=5e6, allow_nan=False, allow_infinity=False),
)
def test_compute_kv_si_formula_property(mass_flow: float, rho: float, dp: float):
    expected = 36000.0 * mass_flow / math.sqrt(rho * dp)
    assert compute_kv_si(mass_flow, rho, dp) == pytest.approx(expected, rel=1e-9)


def test_compute_kv_si_rejects_non_positive_inputs():
    assert compute_kv_si(0.0, 1000.0, 10000.0) == 0.0
    with pytest.raises(ValveSizingError):
        compute_kv_si(-0.1, 1000.0, 10000.0)
    with pytest.raises(ValveSizingError):
        compute_kv_si(0.2, 0.0, 10000.0)
    with pytest.raises(ValveSizingError):
        compute_kv_si(0.2, 1000.0, 0.0)
    with pytest.raises(ValveSizingError):
        compute_kv_si(0.2, 1000.0, -5.0)


def test_secondary_balancing_critical_path_authority_and_source_deficit():
    proj = create_project_from_template_si(ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED)
    zone = proj.zones[0]
    rep = evaluate_project_zone_si(zone)
    assert rep.status == ZoneRunStatus.SOLVED
    assert rep.validated_network is not None
    assert rep.solution is not None
    assert rep.diagnostics is not None

    bal = evaluate_secondary_balancing_si(
        network=rep.validated_network,
        solution=rep.solution,
        diagnostics=rep.diagnostics,
        min_valve_dp_pa=3000.0,
        min_authority=0.25,
    )
    assert bal.critical_leaf_node_id is not None
    assert bal.required_source_dp_pa == pytest.approx(
        bal.critical_path_dp_pa + bal.min_valve_dp_pa,
        rel=1e-6,
    )
    for br in bal.branches:
        if not br.is_active:
            continue
        assert br.throttle_delta_p_pa is not None
        assert br.valve_authority == pytest.approx(
            br.throttle_delta_p_pa / bal.reference_dp_pa,
            rel=1e-6,
        )
        assert br.required_kv_m3_h == pytest.approx(
            compute_kv_si(br.mass_flow_kg_s, br.rho_kg_m3, br.throttle_delta_p_pa),
            rel=1e-6,
        )

    low_auth_dp = bal.critical_path_dp_pa + max(100.0, 0.05 * bal.critical_path_dp_pa)
    bal_low_auth = evaluate_secondary_balancing_si(
        network=rep.validated_network,
        solution=rep.solution,
        diagnostics=rep.diagnostics,
        source_available_dp_pa=low_auth_dp,
        min_valve_dp_pa=100.0,
        min_authority=0.25,
    )
    crit_br = bal_low_auth.get_branch(bal_low_auth.critical_leaf_node_id)
    assert crit_br.valve_authority is not None
    assert crit_br.valve_authority < 0.25
    assert crit_br.is_authority_ok is False
    assert any("warn" in str(i.severity).lower() for i in crit_br.issues)

    bal_deficit = evaluate_secondary_balancing_si(
        network=rep.validated_network,
        solution=rep.solution,
        diagnostics=rep.diagnostics,
        source_available_dp_pa=bal.critical_path_dp_pa * 0.5,
        min_valve_dp_pa=3000.0,
    )
    assert bal_deficit.is_source_dp_ok is False
    assert bal_deficit.is_all_ok is False
    assert bal_deficit.source_dp_deficit_pa > 0.0
    assert any("err" in str(i.severity).lower() for i in bal_deficit.issues)


def test_liquid_expansion_boundary_dp_and_subcooling_checks():
    proj = create_project_from_template_si(ProjectTemplateId.DX_LIQUID_BRANCHED)
    zone = proj.zones[0]
    rep = evaluate_project_zone_si(zone)
    assert rep.status == ZoneRunStatus.SOLVED
    assert rep.liquid_expansion is not None
    active_leaves = [lf for lf in rep.liquid_expansion.leaves if lf.is_active]
    assert len(active_leaves) >= 1
    leaf0 = active_leaves[0]

    def _specs_for(p_evap_drop_pa: float, dist_dp_pa: float):
        specs = []
        for lf in active_leaves:
            if lf.leaf_node_id == leaf0.leaf_node_id:
                specs.append(
                    ExpansionBoundaryLeafInputSI(
                        leaf_node_id=lf.leaf_node_id,
                        p_evap_pa=lf.p_inlet_pa - p_evap_drop_pa,
                        distributor_dp_pa=dist_dp_pa,
                    )
                )
            else:
                specs.append(
                    ExpansionBoundaryLeafInputSI(
                        leaf_node_id=lf.leaf_node_id,
                        p_evap_pa=lf.p_inlet_pa - 450_000.0,
                        distributor_dp_pa=50_000.0,
                    )
                )
        return tuple(specs)

    ok_res = evaluate_liquid_expansion_boundaries_si(
        network=rep.validated_network,
        solution=rep.solution,
        diagnostics=rep.diagnostics,
        leaf_specs=_specs_for(450_000.0, 50_000.0),
        min_exp_dp_pa=DEFAULT_MIN_EXPANSION_DP_PA,
    )
    lf_ok = ok_res.get_leaf(leaf0.leaf_node_id)
    assert lf_ok.available_dp_pa == pytest.approx(400_000.0, rel=1e-6)
    assert lf_ok.is_feed_valid is True

    warn_res = evaluate_liquid_expansion_boundaries_si(
        network=rep.validated_network,
        solution=rep.solution,
        diagnostics=rep.diagnostics,
        leaf_specs=_specs_for(80_000.0, 30_000.0),
        min_exp_dp_pa=DEFAULT_MIN_EXPANSION_DP_PA,
    )
    lf_warn = warn_res.get_leaf(leaf0.leaf_node_id)
    assert lf_warn.available_dp_pa == pytest.approx(50_000.0, rel=1e-6)
    assert any("warn" in str(i.severity).lower() for i in lf_warn.issues)

    err_res = evaluate_liquid_expansion_boundaries_si(
        network=rep.validated_network,
        solution=rep.solution,
        diagnostics=rep.diagnostics,
        leaf_specs=_specs_for(20_000.0, 40_000.0),
        min_exp_dp_pa=DEFAULT_MIN_EXPANSION_DP_PA,
    )
    lf_err = err_res.get_leaf(leaf0.leaf_node_id)
    assert lf_err.available_dp_pa is not None
    assert lf_err.available_dp_pa <= 0.0
    assert lf_err.is_feed_valid is False
    assert err_res.is_all_ok is False

    heated_edges = tuple(replace(e, ambient_heat_w=15_000.0) for e in zone.edges)
    heated_zone = replace(zone, edges=heated_edges)
    heated_rep = evaluate_project_zone_si(heated_zone)
    if heated_rep.status == ZoneRunStatus.SOLVED and heated_rep.liquid_expansion is not None:
        assert heated_rep.liquid_expansion.is_all_ok is False
        assert any(
            not lf.is_feed_valid
            for lf in heated_rep.liquid_expansion.leaves
            if lf.is_active
        )
    else:
        assert heated_rep.status == ZoneRunStatus.FAILED


def test_phase2_scope_locks_fluids_transcritical_and_supercritical():
    assert PHASE2_DISABLED_FLUIDS == frozenset({"R744", "R717"})
    for forbidden in ("R744", "R717", "CO2", "NH3"):
        assert forbidden not in POPULAR_REFRIGERANTS

    proj = create_project_from_template_si(ProjectTemplateId.DX_LIQUID_BRANCHED)
    base_zone = proj.zones[0]
    for bad_fluid in ("R744", "CO2", "R717", "NH3", "Ammonia"):
        with pytest.raises(ProjectModelError):
            validate_zone_document_si(replace(base_zone, fluid_name=bad_fluid))
        with pytest.raises(ProjectModelError):
            validate_coupled_circuit_si(
                CoupledCircuitSI(circuit_id="c_bad", name="Bad", fluid_name=bad_fluid)
            )

    gc_node = replace(
        base_zone.nodes[0],
        engineering=NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.CONDENSER,
            condenser=CondenserParamsSI(is_transcritical_gas_cooler=True),
        ),
    )
    with pytest.raises(ProjectModelError):
        validate_zone_document_si(replace(base_zone, nodes=(gc_node,) + base_zone.nodes[1:]))

    tc_evap_node = replace(
        base_zone.nodes[0],
        engineering=NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.EVAPORATOR,
            evaporator=EvaporatorParamsSI(cycle_mode=CycleMode.TRANSCRITICAL_DX),
        ),
    )
    with pytest.raises(ProjectModelError):
        validate_zone_document_si(
            replace(base_zone, nodes=(tc_evap_node,) + base_zone.nodes[1:])
        )

    proj3 = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    c3 = proj3.circuits[0]
    dis3 = proj3.get_zone(c3.discharge_zone_id)
    sc_nodes = []
    for nd in dis3.nodes:
        if (
            nd.engineering is not None
            and nd.engineering.device_kind == NodeDeviceKind.CONDENSER
            and nd.engineering.condenser is not None
        ):
            sc_cond = replace(
                nd.engineering.condenser,
                p_high_pa=6_000_000.0,
                t_cond_sat_k=None,
            )
            sc_nodes.append(
                replace(nd, engineering=replace(nd.engineering, condenser=sc_cond))
            )
        else:
            sc_nodes.append(nd)
    supercrit_proj3 = replace_project_zone(proj3, replace(dis3, nodes=tuple(sc_nodes)))
    sc_rep = evaluate_coupled_circuit_si(supercrit_proj3, supercrit_proj3.circuits[0])
    assert sc_rep.status != CircuitRunStatus.SOLVED
    assert any(i.code == "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED" for i in sc_rep.issues)

    with pytest.raises((ElementParamsError, ValueError)):
        resolve_condenser_outlet_state_si(
            CondenserParamsSI(p_high_pa=5_000_000.0, t_cond_sat_k=None, outlet_temp_k=390.0),
            "R134a",
        )


def test_schema_v4_silent_migration_v0_to_v3_v5_rejection_and_zone_removal():
    assert PROJECT_SCHEMA_VERSION == 4

    proj = create_project_from_template_si(ProjectTemplateId.DX_LIQUID_BRANCHED)
    zone = proj.zones[0]
    underlay = ProjectUnderlaySI(
        image_path="plan_hala.png",
        image_width_px=2000,
        image_height_px=1200,
        origin_world=CanvasPoint2D(10.0, 20.0),
        world_units_per_image_px=0.5,
        meters_per_world_unit=0.01,
    )
    node0 = replace(zone.nodes[0], canvas_pos=CanvasPoint2D(12.5, -4.5))
    edge0 = replace(
        zone.edges[0],
        ambient_heat_w=125.0,
        waypoints=(CanvasPoint2D(1.0, 2.0), CanvasPoint2D(3.0, 4.0)),
        label_offset=CanvasPoint2D(0.5, -0.5),
    )
    rich_zone = replace(
        zone,
        underlay=underlay,
        nodes=(node0,) + zone.nodes[1:],
        edges=(edge0,) + zone.edges[1:],
    )
    rich_proj = replace_project_zone(proj, rich_zone)
    v4_dict = project_to_dict(rich_proj)
    assert v4_dict["schema_version"] == 4

    for legacy_ver in (0, 1, 2, 3):
        legacy_payload = copy.deepcopy(v4_dict)
        legacy_payload["schema_version"] = legacy_ver
        legacy_payload.pop("circuits", None)
        migrated = migrate_project_payload(legacy_payload)
        assert migrated["schema_version"] == 4
        loaded = project_from_dict(legacy_payload)
        assert loaded.circuits == ()
        lz = loaded.zones[0]
        assert lz.underlay == underlay
        assert lz.nodes[0].canvas_pos == CanvasPoint2D(12.5, -4.5)
        assert lz.edges[0].ambient_heat_w == pytest.approx(125.0)
        assert lz.edges[0].waypoints == (CanvasPoint2D(1.0, 2.0), CanvasPoint2D(3.0, 4.0))
        assert lz.edges[0].label_offset == CanvasPoint2D(0.5, -0.5)

    future_payload = copy.deepcopy(v4_dict)
    future_payload["schema_version"] = 5
    with pytest.raises(UnsupportedSchemaVersionError):
        project_from_dict(future_payload)

    proj3 = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    c0 = proj3.circuits[0]
    after_rm_liq = remove_project_zone(proj3, c0.liquid_zone_id)
    validate_project_si(after_rm_liq)
    c1 = after_rm_liq.get_circuit(c0.circuit_id)
    assert c1.liquid_zone_id is None
    assert c1.evaporator_links == ()
    assert c1.suction_zone_id == c0.suction_zone_id
    assert c1.discharge_zone_id == c0.discharge_zone_id


def test_neighbor_comparison_boundaries_oversized_penalty_and_locked_edge():
    candidates = _collect_dx_pipe_series()
    assert len(candidates) >= 3
    liq_proj = create_project_from_template_si(ProjectTemplateId.DX_LIQUID_BRANCHED)
    liq_zone = liq_proj.zones[0]
    boundary = BoundaryStateInputSI(
        p_abs_pa=liq_zone.calculation.root_pressure_pa,
        subcooling_k=4.0,
    )

    small_req = PipeSizingInputSI(
        candidates=candidates,
        zone=liq_zone.zone_type,
        length_m=5.0,
        mass_flow_nominal_kg_s=0.015,
        boundary=boundary,
        fluid_name=liq_zone.fluid_name,
    )
    small_res = select_pipe_from_series_si(small_req)
    assert small_res.status == SizingStatus.SINGLE_PIPE_SELECTED
    assert isinstance(small_res.neighbor_comparison, NeighborComparisonSI)
    assert small_res.selected_pipe == candidates[0]
    assert small_res.neighbor_comparison.smaller.is_series_boundary is True
    assert small_res.neighbor_comparison.smaller.pipe is None
    assert NeighborRejectionCode.SERIES_BOUNDARY in (
        small_res.neighbor_comparison.smaller.rejection_codes
    )
    assert small_res.neighbor_comparison.larger.is_series_boundary is False
    assert small_res.neighbor_comparison.larger.pipe == candidates[1]
    assert NeighborRejectionCode.OVERSIZED_VOLUME_PENALTY in (
        small_res.neighbor_comparison.larger.rejection_codes
    )

    two_small = candidates[:2]
    upper_req = PipeSizingInputSI(
        candidates=two_small,
        zone=liq_zone.zone_type,
        length_m=15.0,
        mass_flow_nominal_kg_s=0.12,
        boundary=boundary,
        fluid_name=liq_zone.fluid_name,
    )
    upper_res = select_pipe_from_series_si(upper_req)
    if (
        upper_res.status == SizingStatus.SINGLE_PIPE_SELECTED
        and upper_res.selected_pipe == two_small[-1]
    ):
        assert upper_res.neighbor_comparison is not None
        assert upper_res.neighbor_comparison.larger.is_series_boundary is True
        assert NeighborRejectionCode.SERIES_BOUNDARY in (
            upper_res.neighbor_comparison.larger.rejection_codes
        )

    locked_edge = liq_zone.edges[0]
    locked_edges = (
        replace(locked_edge, engineering=EdgeEngineeringParamsSI(lock_diameter=True)),
    ) + liq_zone.edges[1:]
    locked_zone = replace(liq_zone, edges=locked_edges)
    _, net_res = auto_size_project_zone_si(locked_zone, candidates)
    locked_summary = net_res.get_edge_summary(locked_edge.edge_id)
    assert locked_summary.status == EdgeSizingStatus.LOCKED
    assert locked_summary.was_modified is False
    assert locked_summary.neighbor_comparison is not None
    assert locked_summary.neighbor_comparison.reference_pipe == locked_edge.pipe