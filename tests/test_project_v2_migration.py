from __future__ import annotations

import copy
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.compliance import AccessCategory, LocationClass
from coolnet.core.cycle_balance import CycleMode
from coolnet.core.network_balance import LeafFlowBoundarySI
from coolnet.core.network_solver import (
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.thermo import (
    SaturationReference,
    clear_thermo_cache,
    resolve_fluid,
    saturation_from_pressure_si,
    saturation_from_temperature_si,
)
from coolnet.project.element_params import (
    CompressorDischargeMode,
    CompressorParamsSI,
    CondenserParamsSI,
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    JunctionFittingKind,
    JunctionParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    RiserConfigurationMode,
    ValveFunctionKind,
    ValveNodeLossMode,
    ValveNodeParamsSI,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    resolve_compressor_discharge_state_si,
    resolve_condenser_outlet_state_si,
    resolve_edge_insulation_heat_si,
    resolve_evaporator_flow_si,
    resolve_valve_node_zeta_si,
)
from coolnet.project.models import (
    PROJECT_SCHEMA_VERSION,
    CoolNetProjectSI,
    ProjectEdgeSI,
    ProjectMetadataSI,
    ProjectModelError,
    ProjectNodeSI,
    ProjectZoneSI,
    ZoneCalculationConfigSI,
    validate_zone_document_si,
)
from coolnet.project.persistence import (
    ProjectPersistenceError,
    migrate_project_payload,
    project_from_dict,
    project_from_json,
    project_to_dict,
    project_to_json,
)
from coolnet.project.runner import (
    ZoneRunStatus,
    build_zone_network_input_si,
    check_zone_readiness_si,
    evaluate_project_zone_si,
)
from coolnet.ui.bom_opex import compute_project_bom_and_cost


def _cu_pipe(
    pipe_id: str = "cu_28x1.5",
    outer_m: float = 0.028,
    wall_m: float = 0.0015,
) -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id="cu_dhp",
        material_name="Copper EN 12735",
        label=f"{outer_m * 1000:.0f}x{wall_m * 1000:.1f} mm",
        outer_diameter_m=outer_m,
        wall_thickness_m=wall_m,
        inner_diameter_m=outer_m - 2.0 * wall_m,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=4_500_000.0,
    )


@pytest.mark.parametrize("fluid", ["R448A", "R449A"])
@pytest.mark.parametrize("sat_ref", list(SaturationReference))
def test_zeotropic_saturation_from_temperature_across_working_range(
    fluid: str,
    sat_ref: SaturationReference,
) -> None:
    clear_thermo_cache()
    meta = resolve_fluid(fluid)
    assert meta.is_zeotropic is True

    test_temps_k = [228.15, 248.15, 263.15, 283.15, 313.15, 328.15, meta.t_crit_k - 3.0]
    prev_p = 0.0
    for t_k in test_temps_k:
        sat = saturation_from_temperature_si(fluid, t_k, sat_ref)
        assert sat.is_supercritical is False
        assert sat.p_sat_pa > prev_p
        prev_p = sat.p_sat_pa

        check_sat = saturation_from_pressure_si(fluid, sat.p_sat_pa)
        if sat_ref == SaturationReference.BUBBLE:
            t_check = check_sat.t_bubble_k
        elif sat_ref == SaturationReference.DEW:
            t_check = check_sat.t_dew_k
        else:
            t_check = 0.5 * (check_sat.t_bubble_k + check_sat.t_dew_k)

        if t_k <= meta.t_crit_k - 6.0:
            assert abs(t_check - t_k) <= 5e-3


@settings(max_examples=30, deadline=None)
@given(
    fluid=st.sampled_from(["R448A", "R449A"]),
    t_sat_k=st.floats(
        min_value=225.0,
        max_value=335.0,
        allow_nan=False,
        allow_infinity=False,
    ),
    sat_ref=st.sampled_from(list(SaturationReference)),
)
def test_hypothesis_zeotropic_sat_temp_inversion(
    fluid: str,
    t_sat_k: float,
    sat_ref: SaturationReference,
) -> None:
    sat = saturation_from_temperature_si(fluid, t_sat_k, sat_ref)
    if sat_ref == SaturationReference.BUBBLE:
        t_rec = sat.t_bubble_k
    elif sat_ref == SaturationReference.DEW:
        t_rec = sat.t_dew_k
    else:
        t_rec = 0.5 * (sat.t_bubble_k + sat.t_dew_k)
    assert abs(t_rec - t_sat_k) <= 5e-3


@pytest.mark.parametrize("fluid", ["R448A", "R449A"])
def test_element_params_resolvers_with_zeotropic_mixtures(fluid: str) -> None:
    zone_eng = ZoneEngineeringParamsSI(
        liquid_supply_t_cond_sat_k=318.15,
        liquid_supply_subcooling_k=4.0,
    )
    evap = EvaporatorParamsSI(
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=8000.0,
        cycle_mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=265.15,
        useful_superheat_k=6.0,
    )
    evap_res = resolve_evaporator_flow_si(evap, zone_eng, fluid_name=fluid)
    assert evap_res.mass_flow_kg_s > 0.0
    assert evap_res.p_evap_pa is not None and evap_res.p_evap_pa > 100_000.0

    comp = CompressorParamsSI(
        suction_t_sat_k=265.15,
        suction_superheat_k=8.0,
        discharge_t_sat_k=318.15,
        discharge_mode=CompressorDischargeMode.ISENTROPIC_EFFICIENCY,
        isentropic_efficiency=0.72,
    )
    comp_res = resolve_compressor_discharge_state_si(comp, fluid)
    assert comp_res.p_discharge_pa > comp_res.p_suction_pa
    assert comp_res.t_discharge_k > 318.15

    cond = CondenserParamsSI(t_cond_sat_k=318.15, subcooling_k=4.0)
    cond_state = resolve_condenser_outlet_state_si(cond, fluid)
    assert cond_state.p_abs_pa > 1_000_000.0


def test_schema_v2_migration_from_v0_and_v1_and_full_roundtrip() -> None:
    assert PROJECT_SCHEMA_VERSION == 2

    z_eng = ZoneEngineeringParamsSI(
        ambient_temp_k=301.15,
        ambient_rh=0.65,
        ambient_air_velocity_m_s=0.4,
        simultaneity_factor=0.80,
        access_category=AccessCategory.SUPERVISED_B,
        location_class=LocationClass.CLASS_III,
        equipment_extra_charge_kg=12.5,
        has_leak_detection=True,
    )
    n_evap = ProjectNodeSI(
        node_id="n_evap",
        role=NodeRole.SOURCE,
        label="Evaporator",
        engineering=NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.EVAPORATOR,
            evaporator=EvaporatorParamsSI(cooling_capacity_w=6500.0, min_load_fraction=0.5),
        ),
    )
    n_valve = ProjectNodeSI(
        node_id="n_valve",
        role=NodeRole.THROUGH,
        label="Ball Valve",
        engineering=NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.VALVE,
            valve=ValveNodeParamsSI(
                valve_function=ValveFunctionKind.SHUTOFF,
                loss_mode=ValveNodeLossMode.KV,
                kv_m3_h=18.0,
            ),
        ),
    )
    n_junc = ProjectNodeSI(
        node_id="n_junc",
        role=NodeRole.JUNCTION,
        engineering=NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.JUNCTION,
            junction=JunctionParamsSI(
                junction_kind=JunctionFittingKind.TEE_REDUCING,
                reducer_cone_angle_deg=25.0,
                extra_zeta=0.15,
            ),
        ),
    )
    n_comp = ProjectNodeSI(
        node_id="n_comp",
        role=NodeRole.SINK,
        label="Compressor",
        engineering=NodeEngineeringParamsSI(
            device_kind=NodeDeviceKind.COMPRESSOR,
            compressor=CompressorParamsSI(isentropic_efficiency=0.75),
        ),
    )
    aux_pipe = _cu_pipe("cu_15x1.0", 0.015, 0.001)
    e1 = ProjectEdgeSI(
        edge_id="e1",
        source_node_id="n_evap",
        target_node_id="n_valve",
        pipe=_cu_pipe(),
        length_m=8.0,
        engineering=EdgeEngineeringParamsSI(
            lock_diameter=True,
            riser_mode=RiserConfigurationMode.DOUBLE_RISER,
            auxiliary_riser_pipe=aux_pipe,
            heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
            insulation_thickness_m=0.025,
            ambient_temp_k_override=303.15,
        ),
    )
    e2 = ProjectEdgeSI(
        edge_id="e2",
        source_node_id="n_valve",
        target_node_id="n_junc",
        pipe=_cu_pipe(),
        length_m=4.0,
    )
    e3 = ProjectEdgeSI(
        edge_id="e3",
        source_node_id="n_junc",
        target_node_id="n_comp",
        pipe=_cu_pipe("cu_35x1.5", 0.035, 0.0015),
        length_m=6.0,
    )
    zone = ProjectZoneSI(
        zone_id="z_suc",
        name="Suction v2",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R448A",
        nodes=(n_evap, n_valve, n_junc, n_comp),
        edges=(e1, e2, e3),
        engineering=z_eng,
    )
    project = CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="proj-v2",
            name="Schema v2 Project",
            created_at_utc="2026-11-29T12:00:00Z",
            updated_at_utc="2026-11-29T12:00:00Z",
        ),
        zones=(zone,),
    )

    raw_json = project_to_json(project)
    reloaded = project_from_json(raw_json)
    assert reloaded == project
    assert reloaded.zones[0].engineering == z_eng
    assert reloaded.zones[0].get_node("n_evap").engineering == n_evap.engineering
    assert reloaded.zones[0].get_edge("e1").engineering == e1.engineering
    assert reloaded.zones[0].get_edge("e2").engineering is None

    v1_payload = project_to_dict(project)
    v1_payload["schema_version"] = 1
    del v1_payload["zones"][0]["engineering"]
    for nd in v1_payload["zones"][0]["nodes"]:
        del nd["engineering"]
    for ed in v1_payload["zones"][0]["edges"]:
        del ed["engineering"]

    v1_snap = copy.deepcopy(v1_payload)
    migrated_v1 = migrate_project_payload(v1_payload)
    assert v1_payload == v1_snap
    assert migrated_v1["schema_version"] == 2
    assert migrated_v1["zones"][0]["engineering"] is None
    assert all(nd["engineering"] is None for nd in migrated_v1["zones"][0]["nodes"])
    assert all(ed["engineering"] is None for ed in migrated_v1["zones"][0]["edges"])
    loaded_v1 = project_from_dict(v1_payload)
    assert loaded_v1.zones[0].engineering is None

    v0_payload = copy.deepcopy(v1_payload)
    v0_payload["schema_version"] = 0
    del v0_payload["preferences"]
    for nd in v0_payload["zones"][0]["nodes"]:
        nd.pop("canvas_pos", None)
    for ed in v0_payload["zones"][0]["edges"]:
        ed.pop("waypoints", None)
    migrated_v0 = migrate_project_payload(v0_payload)
    assert migrated_v0["schema_version"] == 2
    assert migrated_v0["zones"][0]["engineering"] is None
    loaded_v0 = project_from_dict(v0_payload)
    assert loaded_v0.zones[0].engineering is None


def test_model_and_persistence_engineering_validation_errors() -> None:
    bad_node_eng = NodeEngineeringParamsSI(device_kind=NodeDeviceKind.EVAPORATOR, evaporator=None)
    with pytest.raises(ProjectModelError):
        ProjectNodeSI(node_id="n1", role=NodeRole.SOURCE, engineering=bad_node_eng)

    bad_edge_eng = EdgeEngineeringParamsSI(insulation_thickness_m=-0.01)
    with pytest.raises(ProjectModelError):
        ProjectEdgeSI(
            edge_id="e1",
            source_node_id="n1",
            target_node_id="n2",
            pipe=_cu_pipe(),
            length_m=3.0,
            engineering=bad_edge_eng,
        )

    bad_zone_eng = ZoneEngineeringParamsSI(simultaneity_factor=1.5)
    with pytest.raises(ProjectModelError):
        ProjectZoneSI(
            zone_id="z1",
            name="Bad Zone",
            zone_type=PipelineZone.SUCTION,
            engineering=bad_zone_eng,
        )

    valid_zone = ProjectZoneSI(zone_id="z1", name="OK", zone_type=PipelineZone.SUCTION)
    tampered = copy.copy(valid_zone)
    object.__setattr__(tampered, "engineering", bad_zone_eng)
    with pytest.raises(ProjectModelError):
        validate_zone_document_si(tampered)

    proj = CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="p1",
            name="Test",
            created_at_utc="2026-11-29T12:00:00Z",
            updated_at_utc="2026-11-29T12:00:00Z",
        ),
        zones=(valid_zone,),
    )
    bad_dict = project_to_dict(proj)
    bad_dict["zones"][0]["engineering"] = {"simultaneity_factor": 2.0}
    with pytest.raises(ProjectPersistenceError) as exc_info:
        project_from_dict(bad_dict)
    assert exc_info.value.field_path == "zones[0].engineering"


def test_runner_backward_compatibility_and_engineering_cards_integration() -> None:
    pipe_branch = _cu_pipe("cu_22x1.0", 0.022, 0.001)
    pipe_header = _cu_pipe("cu_35x1.5", 0.035, 0.0015)

    n_e1 = ProjectNodeSI("evap_1", NodeRole.SOURCE)
    n_e2 = ProjectNodeSI("evap_2", NodeRole.SOURCE)
    n_j = ProjectNodeSI("junc", NodeRole.JUNCTION)
    n_v = ProjectNodeSI("valve_mid", NodeRole.THROUGH)
    n_c = ProjectNodeSI("comp", NodeRole.SINK)

    e_b1 = ProjectEdgeSI("e_b1", "evap_1", "junc", pipe_branch, 6.0)
    e_b2 = ProjectEdgeSI("e_b2", "evap_2", "junc", pipe_branch, 8.0)
    e_h1 = ProjectEdgeSI("e_h1", "junc", "valve_mid", pipe_header, 5.0)
    e_h2 = ProjectEdgeSI("e_h2", "valve_mid", "comp", pipe_header, 10.0)

    z_eng = ZoneEngineeringParamsSI(
        ambient_temp_k=303.15,
        ambient_rh=0.60,
        liquid_supply_t_cond_sat_k=313.15,
        liquid_supply_subcooling_k=4.0,
        simultaneity_factor=1.0,
    )
    evap_card = EvaporatorParamsSI(
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=6000.0,
        cycle_mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=263.15,
        useful_superheat_k=6.0,
        min_load_fraction=0.5,
    )
    exp_evap = resolve_evaporator_flow_si(evap_card, z_eng, fluid_name="R448A")
    assert exp_evap.outlet_enthalpy_j_kg is not None

    legacy_zone = ProjectZoneSI(
        zone_id="z_legacy",
        name="Legacy Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R448A",
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=(n_e1, n_e2, n_j, n_v, n_c),
        edges=(e_b1, e_b2, e_h1, e_h2),
        calculation=ZoneCalculationConfigSI(
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            root_pressure_pa=320_000.0,
            leaf_flows=(
                LeafFlowBoundarySI(
                    "evap_1", exp_evap.mass_flow_kg_s, 0.5, exp_evap.outlet_enthalpy_j_kg
                ),
                LeafFlowBoundarySI(
                    "evap_2", exp_evap.mass_flow_kg_s, 0.5, exp_evap.outlet_enthalpy_j_kg
                ),
            ),
            leaf_thermal_specs=(
                LeafThermalBoundarySI(
                    "evap_1", ThermalBoundarySpecSI(enthalpy_j_kg=exp_evap.outlet_enthalpy_j_kg)
                ),
                LeafThermalBoundarySI(
                    "evap_2", ThermalBoundarySpecSI(enthalpy_j_kg=exp_evap.outlet_enthalpy_j_kg)
                ),
            ),
        ),
    )
    rep_legacy = evaluate_project_zone_si(legacy_zone)
    assert rep_legacy.status == ZoneRunStatus.SOLVED
    assert rep_legacy.solution is not None

    card_nodes = (
        replace(
            n_e1,
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.EVAPORATOR, evaporator=evap_card
            ),
        ),
        replace(
            n_e2,
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.EVAPORATOR, evaporator=evap_card
            ),
        ),
        n_j,
        n_v,
        n_c,
    )
    evap_zone = ProjectZoneSI(
        zone_id="z_cards",
        name="Cards Suction",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R448A",
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=card_nodes,
        edges=(e_b1, e_b2, e_h1, e_h2),
        calculation=ZoneCalculationConfigSI(
            pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
            root_pressure_pa=320_000.0,
        ),
        engineering=z_eng,
    )
    assert check_zone_readiness_si(evap_zone) == ()
    rep_evap = evaluate_project_zone_si(evap_zone)
    assert rep_evap.status == ZoneRunStatus.SOLVED
    assert rep_evap.solution is not None
    assert rep_evap.solution.root_pressure_pa == pytest.approx(rep_legacy.solution.root_pressure_pa)
    assert rep_evap.solution.get_edge("e_h2").nominal_mass_flow_kg_s == pytest.approx(
        2.0 * exp_evap.mass_flow_kg_s
    )

    valve_params = ValveNodeParamsSI(
        valve_function=ValveFunctionKind.SHUTOFF,
        loss_mode=ValveNodeLossMode.KV,
        kv_m3_h=12.0,
    )
    exp_zeta = resolve_valve_node_zeta_si(
        valve_params, pipe_header.inner_diameter_m, pipe_header.roughness_m
    )
    ins_params = EdgeEngineeringParamsSI(
        heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
        insulation_thickness_m=0.019,
    )
    exp_heat_w, _ = resolve_edge_insulation_heat_si(
        ins_params,
        z_eng,
        pipe=pipe_header,
        length_m=e_h2.length_m,
        fluid_temp_k=263.15 + 6.0,
    )
    assert exp_heat_w > 0.0

    valve_ins_zone = replace(
        evap_zone,
        nodes=(
            card_nodes[0],
            card_nodes[1],
            n_j,
            replace(
                n_v,
                engineering=NodeEngineeringParamsSI(
                    device_kind=NodeDeviceKind.VALVE, valve=valve_params
                ),
            ),
            n_c,
        ),
        edges=(e_b1, e_b2, e_h1, replace(e_h2, engineering=ins_params)),
    )
    net_in = build_zone_network_input_si(valve_ins_zone)
    h2_in = next(ed for ed in net_in.edges if ed.edge_id == "e_h2")
    assert h2_in.zeta_extra == pytest.approx(exp_zeta)
    assert h2_in.ambient_heat_w == pytest.approx(exp_heat_w)

    rep_valve_ins = evaluate_project_zone_si(valve_ins_zone)
    assert rep_valve_ins.status == ZoneRunStatus.SOLVED
    assert rep_valve_ins.solution is not None
    assert (
        rep_valve_ins.solution.get_edge("e_h2").delta_p_loc_pa
        > rep_evap.solution.get_edge("e_h2").delta_p_loc_pa
    )
    assert (
        rep_valve_ins.solution.get_node("comp").t_k
        > rep_evap.solution.get_node("comp").t_k
    )

    sim_zone = replace(
        valve_ins_zone,
        engineering=replace(z_eng, simultaneity_factor=0.70),
    )
    rep_sim = evaluate_project_zone_si(sim_zone)
    assert rep_sim.status == ZoneRunStatus.SOLVED
    assert rep_sim.solution is not None
    exp_div_flow = compute_diversified_edge_flow_si(
        2.0 * exp_evap.mass_flow_kg_s, exp_evap.mass_flow_kg_s, 2, 0.70
    )
    assert rep_sim.solution.get_edge("e_b1").nominal_mass_flow_kg_s == pytest.approx(
        exp_evap.mass_flow_kg_s
    )
    assert rep_sim.solution.get_edge("e_h1").nominal_mass_flow_kg_s == pytest.approx(exp_div_flow)
    assert rep_sim.solution.get_edge("e_h2").nominal_mass_flow_kg_s == pytest.approx(exp_div_flow)
    assert (
        rep_sim.solution.get_edge("e_h2").delta_p_tot_pa
        < rep_valve_ins.solution.get_edge("e_h2").delta_p_tot_pa
    )

    closed_valve = replace(valve_params, is_open=False)
    closed_zone = replace(
        valve_ins_zone,
        nodes=(
            card_nodes[0],
            card_nodes[1],
            n_j,
            replace(
                n_v,
                engineering=NodeEngineeringParamsSI(
                    device_kind=NodeDeviceKind.VALVE, valve=closed_valve
                ),
            ),
            n_c,
        ),
    )
    rep_closed = evaluate_project_zone_si(closed_zone)
    assert rep_closed.status == ZoneRunStatus.FAILED


def test_bom_insulation_calc_respects_thickness_regardless_of_insulate_discharge() -> None:
    p_dis_ins = _cu_pipe("cu_22_ins", 0.022, 0.001)
    p_dis_bare = _cu_pipe("cu_18_bare", 0.018, 0.001)
    p_suc_zero = _cu_pipe("cu_28_zero", 0.028, 0.0015)

    z_dis = ProjectZoneSI(
        zone_id="z_dis",
        name="Discharge",
        zone_type=PipelineZone.DISCHARGE,
        fluid_name="R448A",
        nodes=(
            ProjectNodeSI("n1", NodeRole.SOURCE),
            ProjectNodeSI("n2", NodeRole.THROUGH),
            ProjectNodeSI("n3", NodeRole.SINK),
        ),
        edges=(
            ProjectEdgeSI(
                edge_id="e_ins",
                source_node_id="n1",
                target_node_id="n2",
                pipe=p_dis_ins,
                length_m=10.0,
                engineering=EdgeEngineeringParamsSI(
                    heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
                    insulation_thickness_m=0.013,
                ),
            ),
            ProjectEdgeSI(
                edge_id="e_manual",
                source_node_id="n2",
                target_node_id="n3",
                pipe=p_dis_bare,
                length_m=7.0,
            ),
        ),
    )
    z_suc = ProjectZoneSI(
        zone_id="z_suc",
        name="Suction uninsulated edge",
        zone_type=PipelineZone.SUCTION,
        fluid_name="R448A",
        nodes=(
            ProjectNodeSI("s1", NodeRole.SOURCE),
            ProjectNodeSI("s2", NodeRole.SINK),
        ),
        edges=(
            ProjectEdgeSI(
                edge_id="e_suc_zero",
                source_node_id="s1",
                target_node_id="s2",
                pipe=p_suc_zero,
                length_m=12.0,
                engineering=EdgeEngineeringParamsSI(
                    heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
                    insulation_thickness_m=0.0,
                ),
            ),
        ),
    )
    project = CoolNetProjectSI(
        metadata=ProjectMetadataSI(
            project_id="proj-bom-v2",
            name="BOM Insulation Test",
            created_at_utc="2026-11-29T12:00:00Z",
            updated_at_utc="2026-11-29T12:00:00Z",
        ),
        zones=(z_dis, z_suc),
    )

    bom = compute_project_bom_and_cost(project, insulate_discharge=False, pipe_spare_factor=0.1)
    by_id = {row.pipe_id: row for row in bom.pipe_rows}

    assert by_id["cu_22_ins"].insulation_length_m == pytest.approx(11.0)
    assert by_id["cu_22_ins"].insulation_cost > 0.0
    assert by_id["cu_18_bare"].insulation_length_m == pytest.approx(0.0)
    assert by_id["cu_18_bare"].insulation_cost == pytest.approx(0.0)
    assert by_id["cu_28_zero"].insulation_length_m == pytest.approx(0.0)
    assert by_id["cu_28_zero"].insulation_cost == pytest.approx(0.0)
