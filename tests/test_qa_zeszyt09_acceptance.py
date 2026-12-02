from __future__ import annotations

import base64
import tkinter as tk
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.repository import CatalogRepository
from coolnet.core.compliance import (
    AccessCategory,
    FGasRegulationGroup,
    LocationClass,
    PedCategory,
    PedFluidGroup,
    PedPhaseState,
    SafetyGroup,
    classify_ped_piping,
    evaluate_system_compliance,
)
from coolnet.core.cycle_balance import CycleMode
from coolnet.core.network_sizing import EdgeSizingStatus, NetworkSizingStatus
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.secondary_fluids import SecondaryFluidType, secondary_fluid_state_si
from coolnet.core.thermal_insulation import (
    STANDARD_INSULATION_THICKNESSES_M,
    PipeInsulationInputSI,
    ThermalInsulationError,
    evaluate_pipe_insulation_si,
    select_min_anti_sweat_thickness_si,
)
from coolnet.core.thermo import (
    SaturationReference,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
)
from coolnet.project.element_params import (
    CompressorDischargeMode,
    CompressorParamsSI,
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    resolve_compressor_discharge_state_si,
    resolve_evaporator_flow_si,
)
from coolnet.project.models import (
    PROJECT_SCHEMA_VERSION,
    CanvasPoint2D,
    replace_project_zone,
    upsert_zone_edge,
)
from coolnet.project.persistence import (
    load_project_file,
    migrate_project_payload,
    project_from_dict,
    project_to_dict,
    save_project_file,
)
from coolnet.project.runner import (
    ZoneRunStatus,
    auto_size_project_zone_si,
    evaluate_project_zone_si,
)
from coolnet.project.templates import ProjectTemplateId, create_project_from_template_si
from coolnet.ui.canvas_geometry import Camera2D, world_to_screen
from coolnet.ui.main_window import CoolNetMainWindow
from coolnet.ui.schematic_canvas_v2 import EditorToolMode
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.underlay_geometry import (
    MAX_RENDER_BUFFER_DIM_PX,
    UnderlayGeometryError,
    UnderlaySpec2D,
    calibrate_underlay_from_two_points,
    compute_underlay_viewport_crop,
    measure_polyline_length,
)

_MINIMAL_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


def _write_test_png(path: Path, width: int = 200, height: int = 100) -> Path:
    try:
        from PIL import Image

        img = Image.new("RGB", (width, height), color=(220, 230, 240))
        img.save(path, format="PNG")
    except ImportError:
        path.write_bytes(_MINIMAL_PNG_1X1)
    return path


def _make_tk_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tkinter niedostepny w srodowisku testowym: {exc}")
    root.withdraw()
    return root


@settings(max_examples=60, deadline=None)
@given(
    t_fluid_k=st.floats(min_value=235.0, max_value=325.0, allow_nan=False, allow_infinity=False),
    t_amb_k=st.floats(min_value=240.0, max_value=325.0, allow_nan=False, allow_infinity=False),
    rh=st.floats(min_value=0.10, max_value=0.95, allow_nan=False, allow_infinity=False),
    thickness_m=st.floats(min_value=0.0, max_value=0.06, allow_nan=False, allow_infinity=False),
    air_vel=st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False),
)
def test_mod_a_insulation_surface_temp_bounds_and_heat_sign(
    t_fluid_k: float,
    t_amb_k: float,
    rh: float,
    thickness_m: float,
    air_vel: float,
) -> None:
    spec = PipeInsulationInputSI(
        outer_diameter_m=0.028,
        length_m=12.5,
        fluid_temp_k=t_fluid_k,
        ambient_temp_k=t_amb_k,
        relative_humidity=rh,
        thickness_m=thickness_m,
        air_velocity_m_s=air_vel,
    )
    res = evaluate_pipe_insulation_si(spec)
    lo = min(t_fluid_k, t_amb_k) - 1e-9
    hi = max(t_fluid_k, t_amb_k) + 1e-9
    assert lo <= res.surface_temp_k <= hi

    if t_amb_k > t_fluid_k + 1e-6:
        assert res.ambient_heat_w > 0.0
        assert res.linear_heat_flux_w_m > 0.0
    elif t_amb_k < t_fluid_k - 1e-6:
        assert res.ambient_heat_w < 0.0
        assert res.linear_heat_flux_w_m < 0.0
    else:
        assert abs(res.ambient_heat_w) < 1e-6


def test_mod_a_anti_sweat_selection_impossible_humidity_and_invalid_rh() -> None:
    normal_spec = PipeInsulationInputSI(
        outer_diameter_m=0.022,
        length_m=10.0,
        fluid_temp_k=263.15,
        ambient_temp_k=298.15,
        relative_humidity=0.65,
        dew_point_margin_k=0.5,
    )
    chosen_m, eval_res = select_min_anti_sweat_thickness_si(normal_spec)
    assert chosen_m is not None
    assert chosen_m in STANDARD_INSULATION_THICKNESSES_M
    assert not eval_res.is_condensing
    assert eval_res.is_dew_margin_ok

    idx = STANDARD_INSULATION_THICKNESSES_M.index(chosen_m)
    if idx > 0:
        thinner = replace(normal_spec, thickness_m=STANDARD_INSULATION_THICKNESSES_M[idx - 1])
        assert not evaluate_pipe_insulation_si(thinner).is_dew_margin_ok

    impossible_spec = PipeInsulationInputSI(
        outer_diameter_m=0.035,
        length_m=10.0,
        fluid_temp_k=233.15,
        ambient_temp_k=308.15,
        relative_humidity=0.999,
        dew_point_margin_k=1.0,
    )
    none_thickness, impossible_res = select_min_anti_sweat_thickness_si(impossible_spec)
    assert none_thickness is None
    assert not impossible_res.is_dew_margin_ok
    assert len(impossible_res.warnings) >= 1

    with pytest.raises((ThermalInsulationError, ValueError)):
        evaluate_pipe_insulation_si(
            PipeInsulationInputSI(
                outer_diameter_m=0.022,
                length_m=5.0,
                fluid_temp_k=268.15,
                ambient_temp_k=298.15,
                relative_humidity=1.05,
            )
        )


def test_mod_b_evaporator_dx_and_glycol_and_compressor_isentropic() -> None:
    zone_params = ZoneEngineeringParamsSI(
        liquid_supply_t_cond_sat_k=313.15,
        liquid_supply_subcooling_k=4.0,
    )
    evap_dx = EvaporatorParamsSI(
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=10000.0,
        cycle_mode=CycleMode.SUBCRITICAL_DX,
        t_evap_sat_k=263.15,
        useful_superheat_k=6.0,
    )
    dx_res = resolve_evaporator_flow_si(evap_dx, zone_params, fluid_name="R134a")
    assert dx_res.outlet_enthalpy_j_kg is not None
    sat_cond = saturation_from_temperature_si("R134a", 313.15, SaturationReference.BUBBLE)
    st_liq = state_from_p_subcooling_si("R134a", sat_cond.p_sat_pa, 4.0)
    expected_dx_mdot = 10000.0 / (dx_res.outlet_enthalpy_j_kg - st_liq.h_j_kg)
    assert dx_res.mass_flow_kg_s == pytest.approx(expected_dx_mdot, rel=1e-2)

    sec_spec = SecondaryFluidSpecSI(carrier=SecondaryFluidType.PROPYLENE_GLYCOL, mass_fraction=0.35)
    evap_gly = EvaporatorParamsSI(
        capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
        cooling_capacity_w=12000.0,
        secondary_delta_t_k=5.0,
        secondary_supply_temp_k=265.15,
    )
    gly_res = resolve_evaporator_flow_si(
        evap_gly, zone_params, secondary_fluid=sec_spec, fallback_p_pa=300000.0
    )
    gly_state = secondary_fluid_state_si(
        SecondaryFluidType.PROPYLENE_GLYCOL, 300000.0, 265.15, mass_fraction=0.35
    )
    expected_gly_mdot = 12000.0 / (gly_state.cp_j_kg_k * 5.0)
    assert gly_res.mass_flow_kg_s == pytest.approx(expected_gly_mdot, rel=2e-2)

    comp_eff_70 = CompressorParamsSI(
        suction_t_sat_k=263.15,
        suction_superheat_k=8.0,
        discharge_t_sat_k=313.15,
        discharge_mode=CompressorDischargeMode.ISENTROPIC_EFFICIENCY,
        isentropic_efficiency=0.70,
    )
    comp_eff_90 = replace(comp_eff_70, isentropic_efficiency=0.90)
    dis_70 = resolve_compressor_discharge_state_si(comp_eff_70, "R448A")
    dis_90 = resolve_compressor_discharge_state_si(comp_eff_90, "R448A")
    assert dis_70.p_discharge_pa > dis_70.p_suction_pa
    assert dis_70.t_discharge_k > dis_90.t_discharge_k
    assert dis_70.h_discharge_j_kg > dis_90.h_discharge_j_kg


def test_mod_b_diversified_flow_insulation_integration_and_schema_v1_migration() -> None:
    single_flow = compute_diversified_edge_flow_si(
        sum_leaf_flows_kg_s=0.08,
        max_single_leaf_flow_kg_s=0.08,
        active_leaf_count=1,
        simultaneity_factor=0.6,
    )
    assert single_flow == pytest.approx(0.08, rel=1e-9)

    header_flow = compute_diversified_edge_flow_si(
        sum_leaf_flows_kg_s=0.30,
        max_single_leaf_flow_kg_s=0.10,
        active_leaf_count=3,
        simultaneity_factor=0.7,
    )
    assert 0.10 <= header_flow < 0.30
    assert header_flow == pytest.approx(0.21, rel=0.15)

    floor_flow = compute_diversified_edge_flow_si(
        sum_leaf_flows_kg_s=0.12,
        max_single_leaf_flow_kg_s=0.10,
        active_leaf_count=2,
        simultaneity_factor=0.5,
    )
    assert floor_flow >= 0.10

    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    zone = proj.zones[0]
    rep_base = evaluate_project_zone_si(zone)
    assert rep_base.status == ZoneRunStatus.SOLVED
    assert rep_base.solution is not None

    hot_zone_eng = replace(
        zone.engineering or ZoneEngineeringParamsSI(),
        ambient_temp_k=315.15,
        ambient_rh=0.50,
    )
    updated_edges = tuple(
        replace(
            e,
            ambient_heat_w=0.0,
            engineering=EdgeEngineeringParamsSI(
                heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
                insulation_thickness_m=0.009,
            ),
        )
        for e in zone.edges
    )
    zone_ins = replace(zone, engineering=hot_zone_eng, edges=updated_edges)
    rep_ins = evaluate_project_zone_si(zone_ins)
    assert rep_ins.status == ZoneRunStatus.SOLVED
    assert rep_ins.solution is not None
    root_id = rep_base.validated_network.root_node_id  # type: ignore[union-attr]
    t_root_base = rep_base.solution.get_node(root_id).t_k
    t_root_ins = rep_ins.solution.get_node(root_id).t_k
    assert t_root_ins > t_root_base

    v2_dict = project_to_dict(proj)
    assert v2_dict["schema_version"] == PROJECT_SCHEMA_VERSION
    v1_dict = dict(v2_dict)
    v1_dict["schema_version"] = 1
    v1_zones = []
    for z_raw in v2_dict["zones"]:
        z_copy = dict(z_raw)
        z_copy.pop("engineering", None)
        z_copy.pop("underlay", None)
        z_copy["nodes"] = [
            {k: v for k, v in n.items() if k != "engineering"} for n in z_raw["nodes"]
        ]
        z_copy["edges"] = [
            {k: v for k, v in e.items() if k != "engineering"} for e in z_raw["edges"]
        ]
        v1_zones.append(z_copy)
    v1_dict["zones"] = v1_zones

    migrated = migrate_project_payload(v1_dict)
    assert migrated["schema_version"] == PROJECT_SCHEMA_VERSION
    restored = project_from_dict(v1_dict)
    assert restored.metadata.name == proj.metadata.name
    assert len(restored.zones) == len(proj.zones)
    assert len(restored.zones[0].nodes) == len(zone.nodes)
    assert len(restored.zones[0].edges) == len(zone.edges)
    assert [e.length_m for e in restored.zones[0].edges] == [e.length_m for e in zone.edges]


def test_mod_c_auto_sizing_locked_edge_double_riser_and_ui_undo() -> None:
    repo = CatalogRepository()
    proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED, repo=repo)
    zone = proj.zones[0]
    first_pipe = zone.edges[0].pipe
    cu_pipes = [
        repo.snapshot_pipe(p.pipe_id)
        for p in repo.list_pipes(material_id=first_pipe.material_id)
    ]
    assert len(cu_pipes) >= 4
    tiny_pipe = min(cu_pipes, key=lambda p: p.inner_diameter_m)
    huge_pipe = max(cu_pipes, key=lambda p: p.inner_diameter_m)

    locked_edge = zone.edges[0]
    mod_edges = []
    for idx, e in enumerate(zone.edges):
        if idx == 0:
            mod_edges.append(
                replace(
                    e,
                    pipe=locked_edge.pipe,
                    engineering=replace(
                        e.engineering or EdgeEngineeringParamsSI(),
                        lock_diameter=True,
                    ),
                )
            )
        else:
            mod_edges.append(
                replace(
                    e,
                    pipe=tiny_pipe,
                    engineering=replace(
                        e.engineering or EdgeEngineeringParamsSI(),
                        lock_diameter=False,
                    ),
                )
            )
    zone_for_sizing = replace(zone, edges=tuple(mod_edges))
    sized_zone, sizing_res = auto_size_project_zone_si(
        zone_for_sizing, cu_pipes, allow_double_riser=True
    )
    assert sizing_res.status in (
        NetworkSizingStatus.OPTIMAL,
        NetworkSizingStatus.PARTIAL_LOCKED_LIMIT,
    )
    assert sized_zone.get_edge(locked_edge.edge_id).pipe.pipe_id == locked_edge.pipe.pipe_id
    assert sizing_res.get_edge_summary(locked_edge.edge_id).status == EdgeSizingStatus.LOCKED
    unlocked_changed = any(
        sized_zone.edges[i].pipe.inner_diameter_m > tiny_pipe.inner_diameter_m
        for i in range(1, len(sized_zone.edges))
    )
    assert unlocked_changed

    riser_edges = list(zone.edges)
    target_riser_idx = len(riser_edges) - 1
    riser_target_node_id = riser_edges[target_riser_idx].target_node_id
    riser_nodes = tuple(
        replace(n, elevation_m=(n.elevation_m or 0.0) + 6.0)
        if n.node_id == riser_target_node_id
        else n
        for n in zone.nodes
    )
    riser_edges[target_riser_idx] = replace(
        riser_edges[target_riser_idx],
        pipe=huge_pipe,
        length_m=8.0,
        elevation_change_m=6.0,
        engineering=EdgeEngineeringParamsSI(lock_diameter=False),
    )
    riser_calc = replace(zone.calculation, zone_min_load_fraction=0.15)
    riser_zone = replace(
        zone, nodes=riser_nodes, edges=tuple(riser_edges), calculation=riser_calc
    )
    sized_riser_zone, riser_res = auto_size_project_zone_si(
        riser_zone, cu_pipes, allow_double_riser=True
    )
    riser_edge_id = riser_edges[target_riser_idx].edge_id
    riser_summary = riser_res.get_edge_summary(riser_edge_id)
    has_double = (
        riser_summary.status == EdgeSizingStatus.DOUBLE_RISER
        or len(riser_res.double_risers) >= 1
    )
    assert has_double
    assert sized_riser_zone.get_edge(riser_edge_id).engineering is not None

    root = _make_tk_root()
    try:
        ui_proj = replace_project_zone(proj, zone_for_sizing)
        session = ProjectSessionController(ui_proj, auto_calculate_on_init=False)
        win = CoolNetMainWindow(
            root, session=session, catalog_repo=repo, enable_background_timers=False
        )
        before_pipes = {e.edge_id: e.pipe.pipe_id for e in session.project.zones[0].edges}
        ui_res = win.auto_size_active_zone()
        assert ui_res is not None
        after_pipes = {e.edge_id: e.pipe.pipe_id for e in session.project.zones[0].edges}
        assert after_pipes[locked_edge.edge_id] == before_pipes[locked_edge.edge_id]
        assert after_pipes != before_pipes
        assert session.can_undo

        session.undo(immediate_calc=False)
        reverted_pipes = {e.edge_id: e.pipe.pipe_id for e in session.project.zones[0].edges}
        assert reverted_pipes == before_pipes
        win.destroy()
    finally:
        root.destroy()


def test_mod_d_en378_fgas_ped_and_compliance_panel_ui() -> None:
    rep_r290_over = evaluate_system_compliance(
        fluid_name="R290",
        piping_charge_kg=0.9,
        equipment_extra_charge_kg=0.8,
        room_volume_m3=25.0,
        access_category=AccessCategory.GENERAL_A,
        location_class=LocationClass.CLASS_II,
    )
    assert rep_r290_over.fluid_spec.safety_group == SafetyGroup.A3
    assert rep_r290_over.en378.total_charge_kg == pytest.approx(1.7)
    assert rep_r290_over.en378.max_allowed_charge_kg == pytest.approx(25.0 * 0.20 * 0.038, rel=0.05)
    assert not rep_r290_over.en378.is_compliant

    rep_r448a = evaluate_system_compliance(
        fluid_name="R448A",
        piping_charge_kg=3.0,
        equipment_extra_charge_kg=2.0,
        room_volume_m3=50.0,
        access_category=AccessCategory.GENERAL_A,
        location_class=LocationClass.CLASS_II,
        has_leak_detection=False,
    )
    assert rep_r448a.fluid_spec.safety_group == SafetyGroup.A1
    assert rep_r448a.en378.total_charge_kg == pytest.approx(5.0)
    assert rep_r448a.en378.is_compliant
    assert rep_r448a.fgas.fgas_group == FGasRegulationGroup.ANNEX_I_HFC
    assert rep_r448a.fgas.co2e_tonnes > 5.0
    assert rep_r448a.fgas.requires_cro_registry
    assert rep_r448a.fgas.leak_check_interval_months == 12

    rep_r448a_det = evaluate_system_compliance(
        fluid_name="R448A",
        piping_charge_kg=3.0,
        equipment_extra_charge_kg=2.0,
        room_volume_m3=50.0,
        has_leak_detection=True,
    )
    assert rep_r448a_det.fgas.leak_check_interval_months == 24

    rep_r744 = evaluate_system_compliance(
        fluid_name="R744",
        piping_charge_kg=4.0,
        equipment_extra_charge_kg=6.0,
        room_volume_m3=200.0,
    )
    assert rep_r744.fluid_spec.safety_group == SafetyGroup.A1
    assert rep_r744.en378.total_charge_kg == pytest.approx(10.0)
    assert rep_r744.fgas.fgas_group == FGasRegulationGroup.NATURAL_OR_EXEMPT
    assert not rep_r744.fgas.requires_cro_registry

    hfo_sub_1kg = evaluate_system_compliance(
        fluid_name="R1234ze(E)", piping_charge_kg=0.8, has_leak_detection=False
    )
    hfo_5kg = evaluate_system_compliance(
        fluid_name="R1234ze(E)", piping_charge_kg=5.0, has_leak_detection=False
    )
    hfo_20kg = evaluate_system_compliance(
        fluid_name="R1234ze(E)", piping_charge_kg=20.0, has_leak_detection=False
    )
    hfo_120kg = evaluate_system_compliance(
        fluid_name="R1234ze(E)", piping_charge_kg=120.0, has_leak_detection=False
    )
    hfo_120kg_det = evaluate_system_compliance(
        fluid_name="R1234ze(E)", piping_charge_kg=120.0, has_leak_detection=True
    )
    assert hfo_5kg.fgas.fgas_group == FGasRegulationGroup.ANNEX_II_HFO
    assert not hfo_sub_1kg.fgas.requires_cro_registry
    assert hfo_sub_1kg.fgas.leak_check_interval_months is None
    assert hfo_5kg.fgas.requires_cro_registry
    assert hfo_5kg.fgas.leak_check_interval_months == 12
    assert hfo_20kg.fgas.leak_check_interval_months == 6
    assert hfo_120kg.fgas.leak_check_interval_months == 3
    assert hfo_120kg.fgas.leak_detection_mandatory
    assert hfo_120kg_det.fgas.leak_check_interval_months == 6

    assert (
        classify_ped_piping(
            ps_pa=40_000.0,
            dn_mm=150.0,
            ped_fluid_group=PedFluidGroup.GROUP_1,
            ped_phase_state=PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
        )
        == PedCategory.OUT_OF_SCOPE
    )
    assert (
        classify_ped_piping(
            ps_pa=2_500_000.0,
            dn_mm=20.0,
            ped_fluid_group=PedFluidGroup.GROUP_1,
            ped_phase_state=PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
        )
        == PedCategory.SEP_ART_4_3
    )
    assert (
        classify_ped_piping(
            ps_pa=2_500_000.0,
            dn_mm=50.0,
            ped_fluid_group=PedFluidGroup.GROUP_1,
            ped_phase_state=PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
        )
        == PedCategory.CAT_II
    )
    assert (
        classify_ped_piping(
            ps_pa=3_000_000.0,
            dn_mm=150.0,
            ped_fluid_group=PedFluidGroup.GROUP_1,
            ped_phase_state=PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
        )
        == PedCategory.CAT_III
    )
    assert (
        classify_ped_piping(
            ps_pa=2_000_000.0,
            dn_mm=80.0,
            ped_fluid_group=PedFluidGroup.GROUP_2,
            ped_phase_state=PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
        )
        == PedCategory.CAT_I
    )
    assert (
        classify_ped_piping(
            ps_pa=3_000_000.0,
            dn_mm=150.0,
            ped_fluid_group=PedFluidGroup.GROUP_2,
            ped_phase_state=PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
        )
        == PedCategory.CAT_II
    )
    assert (
        classify_ped_piping(
            ps_pa=1_600_000.0,
            dn_mm=250.0,
            ped_fluid_group=PedFluidGroup.GROUP_2,
            ped_phase_state=PedPhaseState.LIQUID_LOW_VP,
        )
        == PedCategory.SEP_ART_4_3
    )
    assert (
        classify_ped_piping(
            ps_pa=2_500_000.0,
            dn_mm=250.0,
            ped_fluid_group=PedFluidGroup.GROUP_2,
            ped_phase_state=PedPhaseState.LIQUID_LOW_VP,
        )
        == PedCategory.CAT_I
    )

    root = _make_tk_root()
    try:
        proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
        session = ProjectSessionController(proj, auto_calculate_on_init=False)
        win = CoolNetMainWindow(root, session=session, enable_background_timers=False)
        win.switch_module("compliance")
        comp_rep = win.compliance_panel.refresh_compliance()
        assert comp_rep is not None
        assert win.compliance_panel.last_report is not None
        assert comp_rep.en378.room_volume_m3 > 0.0
        win.destroy()
    finally:
        root.destroy()


def test_mod_e_underlay_png_crop_calibration_ruler_undo_and_missing_file(tmp_path: Path) -> None:
    huge_spec = UnderlaySpec2D(
        image_path="dummy.png",
        image_width_px=20000,
        image_height_px=15000,
        world_units_per_image_px=1.0,
    )
    cam = Camera2D(scale=4.5, offset_x_px=0.0, offset_y_px=0.0)
    crop = compute_underlay_viewport_crop(cam, huge_spec, 3840.0, 2160.0)
    assert crop is not None
    assert 0 < crop.target_width_px <= MAX_RENDER_BUFFER_DIM_PX
    assert 0 < crop.target_height_px <= MAX_RENDER_BUFFER_DIM_PX

    with pytest.raises((UnderlayGeometryError, ValueError)):
        calibrate_underlay_from_two_points(
            huge_spec, CanvasPoint2D(10.0, 10.0), CanvasPoint2D(10.0, 10.0), 5.0
        )
    with pytest.raises((UnderlayGeometryError, ValueError)):
        calibrate_underlay_from_two_points(
            huge_spec, CanvasPoint2D(0.0, 0.0), CanvasPoint2D(100.0, 0.0), 0.0
        )
    with pytest.raises((UnderlayGeometryError, ValueError)):
        calibrate_underlay_from_two_points(
            huge_spec, CanvasPoint2D(0.0, 0.0), CanvasPoint2D(100.0, 0.0), -2.5
        )

    poly_meas = measure_polyline_length(
        (CanvasPoint2D(0.0, 0.0), CanvasPoint2D(100.0, 0.0), CanvasPoint2D(100.0, 50.0)),
        meters_per_world_unit=0.05,
    )
    assert poly_meas.is_calibrated
    assert poly_meas.total_world_length == pytest.approx(150.0)
    assert poly_meas.total_physical_length_m == pytest.approx(7.5)

    png_path = _write_test_png(tmp_path / "floorplan.png", width=320, height=240)
    proj_file = tmp_path / "underlay_test.coolnet.json"

    root = _make_tk_root()
    try:
        proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
        session = ProjectSessionController(proj, auto_calculate_on_init=False)
        win = CoolNetMainWindow(root, session=session, enable_background_timers=False)
        canvas = win.canvas_widget
        canvas.set_snap_to_grid(False)

        loaded_underlay = win.load_zone_underlay(png_path, opacity=0.6)
        assert loaded_underlay is not None

        with pytest.raises(ValueError):
            win.calibrate_zone_underlay_from_points(
                CanvasPoint2D(50.0, 50.0), CanvasPoint2D(50.0, 50.0), 4.0
            )
        with pytest.raises(ValueError):
            win.calibrate_zone_underlay_from_points(
                CanvasPoint2D(0.0, 0.0), CanvasPoint2D(100.0, 0.0), 0.0
            )

        calibrated = win.calibrate_zone_underlay_from_points(
            CanvasPoint2D(0.0, 0.0), CanvasPoint2D(200.0, 0.0), 10.0
        )
        assert calibrated.meters_per_world_unit == pytest.approx(0.05)

        assert win.start_measure_ruler_tool()
        assert canvas.tool_mode == EditorToolMode.MEASURE_RULER

        s1 = world_to_screen(canvas.camera, CanvasPoint2D(0.0, 0.0))
        s2 = world_to_screen(canvas.camera, CanvasPoint2D(100.0, 0.0))
        s3 = world_to_screen(canvas.camera, CanvasPoint2D(100.0, 60.0))
        canvas.handle_pointer_down(s1.x, s1.y)
        canvas.handle_pointer_up(s1.x, s1.y)
        canvas.handle_pointer_down(s2.x, s2.y)
        canvas.handle_pointer_up(s2.x, s2.y)
        canvas.handle_pointer_down(s3.x, s3.y)
        canvas.handle_pointer_up(s3.x, s3.y)

        meas = canvas.ruler_measurement
        assert meas is not None
        assert meas.is_calibrated
        assert meas.total_physical_length_m == pytest.approx(8.0, rel=1e-3)

        target_edge = session.project.zones[0].edges[0]
        orig_len = target_edge.length_m
        session.set_selection(edge_ids=(target_edge.edge_id,))
        applied_len = win.apply_ruler_length_to_selected_edge(target_edge.edge_id)
        assert applied_len is not None
        assert applied_len == pytest.approx(8.0, rel=1e-3)
        assert session.project.zones[0].get_edge(target_edge.edge_id).length_m == pytest.approx(
            8.0, rel=1e-3
        )

        session.undo(immediate_calc=False)
        assert session.project.zones[0].get_edge(target_edge.edge_id).length_m == pytest.approx(
            orig_len, rel=1e-6
        )
        session.redo(immediate_calc=False)
        assert session.project.zones[0].get_edge(target_edge.edge_id).length_m == pytest.approx(
            8.0, rel=1e-3
        )

        save_project_file(session.project, proj_file)
        png_path.unlink()
        assert not png_path.exists()

        reloaded_model = load_project_file(proj_file)
        assert reloaded_model.zones[0].underlay is not None
        assert reloaded_model.zones[0].underlay.meters_per_world_unit == pytest.approx(0.05)

        reopened_in_ui = win.open_project_path(proj_file)
        assert reopened_in_ui.zones[0].underlay is not None
        assert reopened_in_ui.zones[0].underlay.meters_per_world_unit == pytest.approx(0.05)
        win.destroy()
    finally:
        root.destroy()


def test_mod_f_no_gui_sandbox_and_inplace_unit_update_preserves_widget_identities() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    assert not (repo_root / "gui_sandbox.py").exists()
    assert list(repo_root.rglob("*gui_sandbox*.py")) == []

    root = _make_tk_root()
    try:
        proj = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
        zone = proj.zones[0]
        edge = replace(
            zone.edges[0],
            length_m=12.5,
            engineering=EdgeEngineeringParamsSI(
                heat_gain_mode=EdgeHeatGainMode.INSULATION_CALC,
                insulation_thickness_m=0.019,
                ambient_temp_k_override=298.15,
            ),
        )
        zone = upsert_zone_edge(zone, edge)
        proj = replace_project_zone(proj, zone)

        session = ProjectSessionController(proj, auto_calculate_on_init=False)
        win = CoolNetMainWindow(root, session=session, enable_background_timers=False)
        session.set_selection(edge_ids=(edge.edge_id,))
        win.refresh_all_views()

        inspector = win.inspector_panel
        eng_cards = inspector.engineering_cards
        cards_widgets_before = {k: id(w) for k, w in eng_cards.field_widgets.items()}
        assert len(cards_widgets_before) > 0
        inspector_children_before = [id(w) for w in inspector.winfo_children()]

        buffers_before = dict(win.inspector_buffers)
        eng_buffers_before = dict(eng_cards.quantity_buffers)
        assert any(b.unit_symbol == "m" for b in buffers_before.values())

        new_prefs = replace(
            session.project.preferences,
            length_unit="mm",
            temperature_unit="K",
            pressure_drop_unit="bar",
            mass_flow_unit="kg/s",
        )
        win.set_display_preferences(new_prefs)

        cards_widgets_after = {k: id(w) for k, w in eng_cards.field_widgets.items()}
        assert cards_widgets_after == cards_widgets_before
        for w in eng_cards.field_widgets.values():
            assert int(w.winfo_exists()) == 1

        inspector_children_after = [id(w) for w in inspector.winfo_children()]
        assert inspector_children_after == inspector_children_before

        buffers_after = dict(win.inspector_buffers)
        assert any(b.unit_symbol == "mm" for b in buffers_after.values())
        converted_length_fields = 0
        for fname, buf_before in buffers_before.items():
            if buf_before.unit_symbol == "m":
                buf_after = buffers_after[fname]
                assert buf_after.unit_symbol == "mm"
                if buf_before.display_text.strip():
                    converted_length_fields += 1
                    assert float(buf_after.display_text) == pytest.approx(
                        float(buf_before.display_text) * 1000.0, rel=1e-4
                    )
        assert converted_length_fields >= 1

        eng_buffers_after = dict(eng_cards.quantity_buffers)
        for fname, ebuf_before in eng_buffers_before.items():
            if ebuf_before.unit_symbol == "°C":
                ebuf_after = eng_buffers_after[fname]
                assert ebuf_after.unit_symbol == "K"
                assert float(ebuf_after.display_text) == pytest.approx(
                    float(ebuf_before.display_text) + 273.15, rel=1e-4
                )

        win.destroy()
    finally:
        root.destroy()