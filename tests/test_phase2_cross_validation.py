from __future__ import annotations

import dataclasses
import math

import pytest

from coolnet.catalog.losses import InstalledFittingSI, evaluate_local_losses_si
from coolnet.catalog.models import FittingSnapshotSI, LossModelType, PipeSnapshotSI
from coolnet.core.network_balance import NetworkBalanceResultSI, TreeArchetype
from coolnet.core.pipe_solver import (
    BoundaryStateInputSI,
    CalculationDirection,
    PipeSegmentRunInputSI,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import (
    PipelineZone,
    PipeOrientation,
    default_zone_criteria_si,
    evaluate_velocity_and_oil_return_si,
)
from coolnet.core.secondary_fluids import SecondaryFluidType, secondary_fluid_state_si
from coolnet.core.thermo import (
    PhaseRegion,
    SaturationReference,
    saturation_from_temperature_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
)
from coolnet.core.two_phase import (
    TwoPhaseEvolutionMode,
    TwoPhasePipeInputSI,
    solve_two_phase_pipe_si,
)
from coolnet.core.valve_sizing import (
    ExpansionBoundaryLeafInputSI,
    compute_kv_si,
    evaluate_liquid_expansion_boundaries_si,
    evaluate_secondary_balancing_si,
)
from coolnet.project import (
    CircuitRunStatus,
    CoolNetProjectSI,
    ProjectTemplateId,
    ZoneRunStatus,
    create_project_from_template_si,
    evaluate_project_si,
)

TOL_HALF_PCT = 0.005
TOL_TWO_PCT = 0.020
TOL_CONSERVATION = 1e-9
GRAVITY_M_S2 = 9.80665


def _rel_err(actual: float, reference: float) -> float:
    return abs(actual - reference) / abs(reference)


def _assert_rel_err(actual: float, reference: float, tol: float, label: str = "") -> None:
    err = _rel_err(actual, reference)
    assert err <= tol, (
        f"{label}: rel_err={err:.6e} > tol={tol:.6e} (actual={actual}, ref={reference})"
    )


def _colebrook_darcy_f(reynolds: float, rel_roughness: float) -> float:
    f = 0.02
    for _ in range(60):
        rhs = -2.0 * math.log10(rel_roughness / 3.7 + 2.51 / (reynolds * math.sqrt(f)))
        f_next = 1.0 / (rhs * rhs)
        if abs(f_next - f) <= 1e-13:
            return f_next
        f = f_next
    return f


def _make_cu_22x1_pipe() -> PipeSnapshotSI:
    return PipeSnapshotSI(
        pipe_id="cu_22x1",
        material_id="copper",
        material_name="Copper",
        label="Cu 22x1",
        outer_diameter_m=0.022,
        wall_thickness_m=0.001,
        inner_diameter_m=0.020,
        roughness_m=1.5e-6,
        material_density_kg_m3=8960.0,
        max_pressure_pa=4.5e6,
        incompatible_fluids=(),
    )


def _build_dx_project_for_fluid(fluid_name: str) -> CoolNetProjectSI:
    base = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    if fluid_name == "R448A":
        return base
    sat_evap = saturation_from_temperature_si(fluid_name, 263.15, SaturationReference.DEW)
    sat_cond = saturation_from_temperature_si(fluid_name, 313.15, SaturationReference.BUBBLE)
    zones = []
    for zone in base.zones:
        root_p = (
            sat_evap.p_sat_pa
            if zone.zone_type == PipelineZone.SUCTION
            else sat_cond.p_sat_pa
        )
        calc = dataclasses.replace(zone.calculation, root_pressure_pa=root_p)
        zones.append(dataclasses.replace(zone, fluid_name=fluid_name, calculation=calc))
    circuits = tuple(dataclasses.replace(c, fluid_name=fluid_name) for c in base.circuits)
    return dataclasses.replace(base, zones=tuple(zones), circuits=circuits)


THERMO_REF_CASES = [
    (
        "R134a",
        200603.30747267744,
        1327.126163441009,
        10.041153520203983,
        186696.59112921043,
        392664.91356786405,
        205968.32243865362,
        1016593.02212064,
        1168.4720763479902,
        0.00017250101054258054,
        248993.42894670911,
        1166.6049069320168,
        9.571646954032202,
        1.0776017197942889e-05,
        401180.78189382324,
        1765.1127084590198,
        False,
    ),
    (
        "R448A",
        357975.65515967854,
        1253.5379429374498,
        15.58728514331756,
        180836.256902187,
        399889.02232605545,
        219052.76542386846,
        1883071.006413682,
        1053.6839582918124,
        0.0001399995740826889,
        256086.81362928113,
        1320.13957600943,
        14.7887753348656,
        1.114430397889295e-05,
        408956.5038670475,
        1935.5251469687396,
        True,
    ),
    (
        "R410A",
        572676.1337146144,
        1208.960133723023,
        21.942452865743334,
        184899.9888131117,
        418040.5422426974,
        233140.55342958568,
        2425644.0064164484,
        1009.375161186204,
        0.00010491268334580929,
        256927.85700621633,
        1190.6750547887111,
        20.62770465685178,
        1.1908145056781326e-05,
        428120.88927953655,
        1868.0296270808842,
        False,
    ),
    (
        "R290",
        345279.9414498152,
        541.7982972256972,
        7.632063170005909,
        175348.35083233594,
        563653.1618904326,
        388304.81105809665,
        1369420.3848039038,
        476.6943393081932,
        8.776887514289388e-05,
        292787.4522702945,
        1313.1278931411093,
        7.26594276828383,
        7.4440033767963115e-06,
        580294.723732289,
        2446.633143692892,
        False,
    ),
]


@pytest.mark.parametrize(
    (
        "fluid",
        "p_evap_ref",
        "rho_l_ref",
        "rho_v_ref",
        "h_l_ref",
        "h_v_ref",
        "h_lat_ref",
        "p_cond_ref",
        "sub_rho_ref",
        "sub_mu_ref",
        "sub_h_ref",
        "sub_s_ref",
        "sup_rho_ref",
        "sup_mu_ref",
        "sup_h_ref",
        "sup_s_ref",
        "expect_high_glide",
    ),
    THERMO_REF_CASES,
)
def test_thermo_saturation_and_single_phase_within_0_5_pct(
    fluid: str,
    p_evap_ref: float,
    rho_l_ref: float,
    rho_v_ref: float,
    h_l_ref: float,
    h_v_ref: float,
    h_lat_ref: float,
    p_cond_ref: float,
    sub_rho_ref: float,
    sub_mu_ref: float,
    sub_h_ref: float,
    sub_s_ref: float,
    sup_rho_ref: float,
    sup_mu_ref: float,
    sup_h_ref: float,
    sup_s_ref: float,
    expect_high_glide: bool,
) -> None:
    s_evap = saturation_from_temperature_si(fluid, 263.15, SaturationReference.DEW)
    s_cond = saturation_from_temperature_si(fluid, 313.15, SaturationReference.BUBBLE)

    _assert_rel_err(s_evap.p_sat_pa, p_evap_ref, TOL_HALF_PCT, f"{fluid}.p_evap")
    _assert_rel_err(s_evap.t_dew_k, 263.15, TOL_HALF_PCT, f"{fluid}.t_dew")
    _assert_rel_err(s_evap.rho_liq_kg_m3, rho_l_ref, TOL_HALF_PCT, f"{fluid}.rho_l")
    _assert_rel_err(s_evap.rho_vap_kg_m3, rho_v_ref, TOL_HALF_PCT, f"{fluid}.rho_v")
    _assert_rel_err(s_evap.h_liq_j_kg, h_l_ref, TOL_HALF_PCT, f"{fluid}.h_l")
    _assert_rel_err(s_evap.h_vap_j_kg, h_v_ref, TOL_HALF_PCT, f"{fluid}.h_v")
    _assert_rel_err(s_evap.h_vap_latent_j_kg, h_lat_ref, TOL_HALF_PCT, f"{fluid}.h_lat")
    _assert_rel_err(
        s_evap.h_vap_j_kg - s_evap.h_liq_j_kg,
        s_evap.h_vap_latent_j_kg,
        TOL_CONSERVATION,
        f"{fluid}.latent_identity",
    )
    _assert_rel_err(s_cond.p_sat_pa, p_cond_ref, TOL_HALF_PCT, f"{fluid}.p_cond")
    _assert_rel_err(s_cond.t_bubble_k, 313.15, TOL_HALF_PCT, f"{fluid}.t_bubble")

    if expect_high_glide:
        assert s_evap.glide_k > 4.0
        assert s_cond.glide_k > 4.0
        _assert_rel_err(s_evap.glide_k, 6.219607429736811, TOL_HALF_PCT, f"{fluid}.glide_evap")
        _assert_rel_err(s_cond.glide_k, 4.982751784614891, TOL_HALF_PCT, f"{fluid}.glide_cond")

    st_sub = state_from_p_subcooling_si(fluid, s_cond.p_sat_pa, 5.0)
    assert st_sub.phase == PhaseRegion.SUBCOOLED_LIQUID
    assert st_sub.mu_pa_s is not None
    _assert_rel_err(st_sub.t_k, s_cond.t_bubble_k - 5.0, TOL_HALF_PCT, f"{fluid}.sub.t")
    _assert_rel_err(st_sub.rho_kg_m3, sub_rho_ref, TOL_HALF_PCT, f"{fluid}.sub.rho")
    _assert_rel_err(st_sub.mu_pa_s, sub_mu_ref, TOL_HALF_PCT, f"{fluid}.sub.mu")
    _assert_rel_err(st_sub.h_j_kg, sub_h_ref, TOL_HALF_PCT, f"{fluid}.sub.h")
    _assert_rel_err(st_sub.s_j_kg_k, sub_s_ref, TOL_HALF_PCT, f"{fluid}.sub.s")

    st_sup = state_from_p_superheat_si(fluid, s_evap.p_sat_pa, 10.0)
    assert st_sup.phase == PhaseRegion.SUPERHEATED_VAPOR
    assert st_sup.mu_pa_s is not None
    _assert_rel_err(st_sup.t_k, s_evap.t_dew_k + 10.0, TOL_HALF_PCT, f"{fluid}.sup.t")
    _assert_rel_err(st_sup.rho_kg_m3, sup_rho_ref, TOL_HALF_PCT, f"{fluid}.sup.rho")
    _assert_rel_err(st_sup.mu_pa_s, sup_mu_ref, TOL_HALF_PCT, f"{fluid}.sup.mu")
    _assert_rel_err(st_sup.h_j_kg, sup_h_ref, TOL_HALF_PCT, f"{fluid}.sup.h")
    _assert_rel_err(st_sup.s_j_kg_k, sup_s_ref, TOL_HALF_PCT, f"{fluid}.sup.s")


SECONDARY_REF_CASES = [
    (
        SecondaryFluidType.WATER,
        283.15,
        0.0,
        999.7974045464211,
        0.0013057201252274846,
        4194.405071232521,
        273.15,
    ),
    (
        SecondaryFluidType.ETHYLENE_GLYCOL,
        268.15,
        0.30,
        1046.3145170466898,
        0.005254120619267046,
        3642.649582778268,
        258.57422213921586,
    ),
    (
        SecondaryFluidType.PROPYLENE_GLYCOL,
        268.15,
        0.35,
        1038.9396209980312,
        0.012233184763767372,
        3710.7975033608764,
        256.8294836938652,
    ),
]


@pytest.mark.parametrize(
    ("carrier", "t_k", "mass_fraction", "rho_ref", "mu_ref", "cp_ref", "t_freeze_ref"),
    SECONDARY_REF_CASES,
)
def test_secondary_fluids_properties_within_0_5_pct(
    carrier: SecondaryFluidType,
    t_k: float,
    mass_fraction: float,
    rho_ref: float,
    mu_ref: float,
    cp_ref: float,
    t_freeze_ref: float,
) -> None:
    st = secondary_fluid_state_si(carrier, 300_000.0, t_k, mass_fraction)
    _assert_rel_err(st.rho_kg_m3, rho_ref, TOL_HALF_PCT, f"{carrier.name}.rho")
    _assert_rel_err(st.mu_pa_s, mu_ref, TOL_HALF_PCT, f"{carrier.name}.mu")
    _assert_rel_err(st.cp_j_kg_k, cp_ref, TOL_HALF_PCT, f"{carrier.name}.cp")
    _assert_rel_err(st.t_freeze_k, t_freeze_ref, TOL_HALF_PCT, f"{carrier.name}.t_freeze")
    _assert_rel_err(
        st.freeze_margin_k,
        t_k - st.t_freeze_k,
        TOL_CONSERVATION,
        f"{carrier.name}.freeze_margin",
    )


def test_single_phase_darcy_weisbach_incompressible_and_compressible_within_0_5_pct() -> None:
    pipe = _make_cu_22x1_pipe()

    res_w_fwd = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=25.0,
            mass_flow_kg_s=0.35,
            boundary=BoundaryStateInputSI(
                p_abs_pa=300_000.0,
                t_k=283.15,
                enthalpy_j_kg=None,
                superheat_k=None,
                subcooling_k=None,
            ),
            direction=CalculationDirection.FORWARD,
            fluid_name=None,
            secondary_fluid=SecondaryFluidSpecSI(
                carrier=SecondaryFluidType.WATER,
                mass_fraction=0.0,
            ),
            elevation_change_m=3.0,
            fittings=(),
            area_changes=(),
            zeta_extra=1.5,
        )
    )
    res_w_bwd = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=25.0,
            mass_flow_kg_s=0.35,
            boundary=BoundaryStateInputSI(
                p_abs_pa=res_w_fwd.outlet.p_abs_pa,
                t_k=res_w_fwd.outlet.t_k,
                enthalpy_j_kg=None,
                superheat_k=None,
                subcooling_k=None,
            ),
            direction=CalculationDirection.BACKWARD,
            fluid_name=None,
            secondary_fluid=SecondaryFluidSpecSI(
                carrier=SecondaryFluidType.WATER,
                mass_fraction=0.0,
            ),
            elevation_change_m=3.0,
            fittings=(),
            area_changes=(),
            zeta_extra=1.5,
        )
    )

    area = 0.25 * math.pi * pipe.inner_diameter_m**2
    rho_w = res_w_fwd.inlet.rho_kg_m3
    mu_w = res_w_fwd.inlet.mu_pa_s
    vel_w = 0.35 / (rho_w * area)
    re_w = rho_w * vel_w * pipe.inner_diameter_m / mu_w
    f_analytic = _colebrook_darcy_f(re_w, pipe.roughness_m / pipe.inner_diameter_m)
    dyn_p = 0.5 * rho_w * vel_w**2
    dp_lin_analytic = f_analytic * (25.0 / pipe.inner_diameter_m) * dyn_p
    dp_loc_analytic = 1.5 * dyn_p
    dp_stat_analytic = rho_w * GRAVITY_M_S2 * 3.0
    dp_tot_analytic = dp_lin_analytic + dp_loc_analytic + dp_stat_analytic

    _assert_rel_err(res_w_fwd.delta_p_lin_pa, dp_lin_analytic, TOL_HALF_PCT, "water.dp_lin")
    _assert_rel_err(res_w_fwd.delta_p_loc_pa, dp_loc_analytic, TOL_HALF_PCT, "water.dp_loc")
    _assert_rel_err(res_w_fwd.delta_p_stat_pa, dp_stat_analytic, TOL_HALF_PCT, "water.dp_stat")
    _assert_rel_err(res_w_fwd.delta_p_tot_pa, dp_tot_analytic, TOL_HALF_PCT, "water.dp_tot")
    _assert_rel_err(res_w_fwd.delta_p_tot_pa, 51349.06656940687, TOL_HALF_PCT, "water.ref")
    _assert_rel_err(res_w_bwd.inlet.p_abs_pa, 300_000.0, TOL_HALF_PCT, "water.bwd_p")
    _assert_rel_err(
        res_w_bwd.delta_p_tot_pa,
        res_w_fwd.delta_p_tot_pa,
        TOL_HALF_PCT,
        "water.bwd_dp",
    )

    sat_r134a = saturation_from_temperature_si("R134a", 263.15, SaturationReference.DEW)
    res_v_fwd = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=20.0,
            mass_flow_kg_s=0.035,
            boundary=BoundaryStateInputSI(
                p_abs_pa=sat_r134a.p_sat_pa,
                t_k=None,
                enthalpy_j_kg=None,
                superheat_k=10.0,
                subcooling_k=None,
            ),
            direction=CalculationDirection.FORWARD,
            fluid_name="R134a",
            secondary_fluid=None,
            elevation_change_m=2.0,
            fittings=(),
            area_changes=(),
            zeta_extra=1.0,
        )
    )
    res_v_bwd = solve_pipe_segment_si(
        PipeSegmentRunInputSI(
            pipe=pipe,
            length_m=20.0,
            mass_flow_kg_s=0.035,
            boundary=BoundaryStateInputSI(
                p_abs_pa=res_v_fwd.outlet.p_abs_pa,
                t_k=None,
                enthalpy_j_kg=res_v_fwd.outlet.h_j_kg,
                superheat_k=None,
                subcooling_k=None,
            ),
            direction=CalculationDirection.BACKWARD,
            fluid_name="R134a",
            secondary_fluid=None,
            elevation_change_m=2.0,
            fittings=(),
            area_changes=(),
            zeta_extra=1.0,
        )
    )

    _assert_rel_err(res_v_fwd.delta_p_lin_pa, 10787.16651763616, TOL_HALF_PCT, "vapor.dp_lin")
    _assert_rel_err(res_v_fwd.delta_p_loc_pa, 668.5648476700064, TOL_HALF_PCT, "vapor.dp_loc")
    _assert_rel_err(res_v_fwd.delta_p_acc_pa, 83.48748058874803, TOL_HALF_PCT, "vapor.dp_acc")
    _assert_rel_err(res_v_fwd.delta_p_stat_pa, 182.11692781328009, TOL_HALF_PCT, "vapor.dp_stat")
    _assert_rel_err(res_v_fwd.delta_p_tot_pa, 11721.335773708195, TOL_HALF_PCT, "vapor.dp_tot")
    _assert_rel_err(res_v_bwd.inlet.p_abs_pa, sat_r134a.p_sat_pa, TOL_HALF_PCT, "vapor.bwd_p")
    _assert_rel_err(
        res_v_bwd.delta_p_tot_pa,
        res_v_fwd.delta_p_tot_pa,
        TOL_HALF_PCT,
        "vapor.bwd_dp",
    )


def test_kv_identity_and_secondary_balancing_within_0_5_pct() -> None:
    mass_flow = 0.45
    rho = 1033.0
    delta_p = 15_000.0
    kv_analytic = 36_000.0 * mass_flow / math.sqrt(rho * delta_p)
    kv_calc = compute_kv_si(mass_flow, rho, delta_p)
    _assert_rel_err(kv_calc, kv_analytic, TOL_CONSERVATION, "kv.analytic")

    kv_fitting = InstalledFittingSI(
        fitting=FittingSnapshotSI(
            fitting_id="val_kv_ref",
            name="Balancing Valve KV",
            category="valve",
            model_type=LossModelType.KV,
            parameter_value=kv_calc,
        ),
        count=1,
    )
    local_res = evaluate_local_losses_si(
        fittings=(kv_fitting,),
        inner_diameter_m=0.025,
        rho_kg_m3=rho,
        mass_flow_kg_s=mass_flow,
        roughness_m=1.5e-6,
    )
    _assert_rel_err(local_res.delta_p_miejsc_pa, delta_p, TOL_CONSERVATION, "kv.loss_identity")

    project = create_project_from_template_si(ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED)
    report = evaluate_project_si(project)
    assert report.is_all_solved
    zrep = report.zone_reports[0]
    assert zrep.status == ZoneRunStatus.SOLVED
    assert zrep.validated_network is not None
    assert zrep.solution is not None
    assert zrep.diagnostics is not None
    assert zrep.secondary_balancing is not None

    bal = evaluate_secondary_balancing_si(
        network=zrep.validated_network,
        solution=zrep.solution,
        diagnostics=zrep.diagnostics,
        min_valve_dp_pa=3000.0,
    )
    assert bal.critical_leaf_node_id == "COOL-1"
    _assert_rel_err(bal.critical_path_dp_pa, 26781.696413652448, TOL_HALF_PCT, "bal.crit_dp")
    _assert_rel_err(bal.required_source_dp_pa, 29781.696413652448, TOL_HALF_PCT, "bal.req_dp")

    expected_kv = {
        "COOL-1": (3000.0, 9.17519124665312),
        "COOL-2": (3186.700836489734, 6.912419866295087),
    }
    for branch in bal.branches:
        dp_ref, kv_ref = expected_kv[branch.leaf_node_id]
        assert branch.throttle_delta_p_pa is not None
        assert branch.required_kv_m3_h is not None
        _assert_rel_err(branch.throttle_delta_p_pa, dp_ref, TOL_HALF_PCT, f"{branch.leaf_node_id}")
        _assert_rel_err(branch.required_kv_m3_h, kv_ref, TOL_HALF_PCT, f"{branch.leaf_node_id}.kv")
        kv_from_formula = compute_kv_si(
            branch.mass_flow_kg_s,
            branch.rho_kg_m3,
            branch.throttle_delta_p_pa,
        )
        _assert_rel_err(
            branch.required_kv_m3_h,
            kv_from_formula,
            TOL_CONSERVATION,
            f"{branch.leaf_node_id}.kv_formula",
        )


@pytest.mark.parametrize(
    ("fluid", "dp_fric_ref", "dp_acc_ref", "dp_tot_ref", "unit_ref", "dt_dew_ref"),
    [
        (
            "R134a",
            5934.726482944068,
            17.724010664234264,
            5952.450493608302,
            741.8408103680085,
            0.6533564920412118,
        ),
        (
            "R448A",
            3855.0722595073344,
            8.578288991936565,
            3863.650548499271,
            481.8840324384168,
            0.2544991555255933,
        ),
    ],
)
def test_two_phase_msh_within_2_pct(
    fluid: str,
    dp_fric_ref: float,
    dp_acc_ref: float,
    dp_tot_ref: float,
    unit_ref: float,
    dt_dew_ref: float,
) -> None:
    pipe = _make_cu_22x1_pipe()
    sat = saturation_from_temperature_si(fluid, 268.15, SaturationReference.DEW)
    res = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name=fluid,
            pipe=pipe,
            length_m=8.0,
            mass_flow_kg_s=0.06,
            p_in_pa=sat.p_sat_pa,
            quality_in=0.35,
            enthalpy_in_j_kg=None,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
            elevation_change_m=0.0,
            fittings=(),
            area_changes=(),
            zeta_extra=0.0,
        )
    )
    _assert_rel_err(res.delta_p_friction_pa, dp_fric_ref, TOL_TWO_PCT, f"{fluid}.msh.fric")
    _assert_rel_err(res.delta_p_acc_pa, dp_acc_ref, TOL_TWO_PCT, f"{fluid}.msh.acc")
    _assert_rel_err(res.delta_p_tot_pa, dp_tot_ref, TOL_TWO_PCT, f"{fluid}.msh.tot")
    _assert_rel_err(res.unit_friction_drop_pa_m, unit_ref, TOL_TWO_PCT, f"{fluid}.msh.unit")
    _assert_rel_err(res.delta_t_sat_dew_k, dt_dew_ref, TOL_TWO_PCT, f"{fluid}.msh.dt_dew")
    assert res.outlet.quality > res.inlet.quality


@pytest.mark.parametrize(
    ("elevation_m", "expected_orientation", "v_min_oil_ref"),
    [
        (4.0, PipeOrientation.RISER, 2.817436082730758),
        (0.0, PipeOrientation.HORIZONTAL_OR_DOWN, 1.7608975517067238),
    ],
)
def test_wallis_oil_return_riser_and_horizontal_within_2_pct(
    elevation_m: float,
    expected_orientation: PipeOrientation,
    v_min_oil_ref: float,
) -> None:
    d_inner = 0.020
    rho_vap = 14.7887753348656
    v_nom = 10.0
    min_load = 0.5
    criteria = default_zone_criteria_si(PipelineZone.SUCTION, "R448A")

    res = evaluate_velocity_and_oil_return_si(
        zone=PipelineZone.SUCTION,
        inner_diameter_m=d_inner,
        length_m=6.0,
        elevation_change_m=elevation_m,
        rho_kg_m3=rho_vap,
        v_min_nominal_m_s=v_nom,
        v_max_nominal_m_s=10.5,
        fluid_name="R448A",
        min_load_fraction=min_load,
        criteria=criteria,
    )

    jg_nom_analytic = v_nom * math.sqrt(
        rho_vap / (GRAVITY_M_S2 * d_inner * (criteria.oil_density_kg_m3 - rho_vap))
    )
    jg_part_analytic = jg_nom_analytic * min_load
    jg_limit = (
        criteria.wallis_jg_riser
        if expected_orientation == PipeOrientation.RISER
        else criteria.wallis_jg_horizontal
    )
    v_min_analytic = jg_limit * math.sqrt(
        GRAVITY_M_S2 * d_inner * (criteria.oil_density_kg_m3 - rho_vap) / rho_vap
    )

    assert res.orientation == expected_orientation
    assert res.v_min_oil_m_s is not None
    assert res.wallis_jg_star_nominal is not None
    assert res.wallis_jg_star_part_load is not None
    assert res.is_oil_return_nominal_ok
    assert res.is_oil_return_part_load_ok

    _assert_rel_err(res.v_min_oil_m_s, v_min_oil_ref, TOL_TWO_PCT, "wallis.v_min_ref")
    _assert_rel_err(res.v_min_oil_m_s, v_min_analytic, TOL_TWO_PCT, "wallis.v_min_analytic")
    _assert_rel_err(res.wallis_jg_star_nominal, jg_nom_analytic, TOL_TWO_PCT, "wallis.jg_nom")
    _assert_rel_err(res.wallis_jg_star_part_load, jg_part_analytic, TOL_TWO_PCT, "wallis.jg_part")


DX_CIRCUIT_REF_CASES = [
    ("R448A", 0.07638935858845364, 4393.481979997688, 16893.481979997687),
    ("R134a", 0.08059226496001434, 4131.995308325981, 16631.995308325982),
    ("R410A", 0.07213639351705166, 4431.385520666558, 16931.385520666554),
    ("R290", 0.042668736023744686, 4186.507407393358, 16686.507407393354),
]


@pytest.mark.parametrize(
    ("fluid", "m_comp_ref", "p_comp_ref", "q_cond_ref"),
    DX_CIRCUIT_REF_CASES,
)
def test_dx_three_zone_coupled_circuit_energy_balance_and_refs_within_2_pct(
    fluid: str,
    m_comp_ref: float,
    p_comp_ref: float,
    q_cond_ref: float,
) -> None:
    project = _build_dx_project_for_fluid(fluid)
    for zone in project.zones:
        assert zone.engineering is not None
        assert zone.engineering.simultaneity_factor == pytest.approx(1.0)

    report = evaluate_project_si(project)
    assert report.is_all_solved
    assert len(report.circuit_reports) == 1
    cr = report.circuit_reports[0]
    assert cr.status == CircuitRunStatus.SOLVED
    assert cr.compressor is not None
    assert cr.condenser_heat_rejection_w is not None
    assert cr.liquid_bundle is not None
    assert cr.liquid_bundle.validated_network is not None
    assert cr.liquid_bundle.solution is not None
    assert cr.liquid_bundle.diagnostics is not None

    q0_sum = sum(ev.cooling_capacity_w for ev in cr.evaporators if ev.is_active)
    q_amb = sum(edge.ambient_heat_w for zone in project.zones for edge in zone.edges)
    p_comp = cr.compressor.power_w
    q_cond = cr.condenser_heat_rejection_w

    _assert_rel_err(q_cond, q0_sum + q_amb + p_comp, TOL_TWO_PCT, f"{fluid}.energy_balance")
    _assert_rel_err(cr.compressor.mass_flow_kg_s, m_comp_ref, TOL_TWO_PCT, f"{fluid}.m_comp")
    _assert_rel_err(p_comp, p_comp_ref, TOL_TWO_PCT, f"{fluid}.p_comp")
    _assert_rel_err(q_cond, q_cond_ref, TOL_TWO_PCT, f"{fluid}.q_cond")

    leaf_specs = tuple(
        ExpansionBoundaryLeafInputSI(
            leaf_node_id=ev.liquid_node_id,
            p_evap_pa=ev.p_evap_pa,
            cooling_capacity_w=ev.cooling_capacity_w,
            distributor_dp_pa=0.0,
        )
        for ev in cr.evaporators
        if ev.is_active and ev.liquid_node_id is not None
    )
    exp_res = evaluate_liquid_expansion_boundaries_si(
        network=cr.liquid_bundle.validated_network,
        solution=cr.liquid_bundle.solution,
        diagnostics=cr.liquid_bundle.diagnostics,
        leaf_specs=leaf_specs,
    )
    assert exp_res.is_all_ok


def test_dx_three_zone_energy_balance_with_ambient_heat_gain() -> None:
    base = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    zones = []
    for zone in base.zones:
        if zone.zone_type == PipelineZone.SUCTION:
            edges = tuple(
                dataclasses.replace(e, ambient_heat_w=250.0) if e.edge_id == "E-S1" else e
                for e in zone.edges
            )
            zones.append(dataclasses.replace(zone, edges=edges))
        else:
            zones.append(zone)
    project = dataclasses.replace(base, zones=tuple(zones))

    report = evaluate_project_si(project)
    cr = report.circuit_reports[0]
    assert cr.status == CircuitRunStatus.SOLVED
    assert cr.compressor is not None
    assert cr.condenser_heat_rejection_w is not None

    q0_sum = sum(ev.cooling_capacity_w for ev in cr.evaporators if ev.is_active)
    q_amb = sum(edge.ambient_heat_w for zone in project.zones for edge in zone.edges)
    assert q_amb == pytest.approx(250.0)
    _assert_rel_err(
        cr.condenser_heat_rejection_w,
        q0_sum + q_amb + cr.compressor.power_w,
        TOL_TWO_PCT,
        "R448A.energy_balance_with_ambient",
    )


def _assert_tee_conservation(balance: NetworkBalanceResultSI, tee_node_id: str) -> None:
    in_edges = [e for e in balance.edges if e.target_node_id == tee_node_id and e.is_active]
    out_edges = [e for e in balance.edges if e.source_node_id == tee_node_id and e.is_active]
    assert in_edges
    assert out_edges

    m_in = sum(e.nominal_mass_flow_kg_s for e in in_edges)
    m_out = sum(e.nominal_mass_flow_kg_s for e in out_edges)
    mh_in = sum(e.nominal_mass_flow_kg_s * e.outlet_enthalpy_j_kg for e in in_edges)
    mh_out = sum(e.nominal_mass_flow_kg_s * e.inlet_enthalpy_j_kg for e in out_edges)

    _assert_rel_err(m_in, m_out, TOL_CONSERVATION, f"{balance.archetype.name}.{tee_node_id}.mass")
    _assert_rel_err(
        mh_in,
        mh_out,
        TOL_CONSERVATION,
        f"{balance.archetype.name}.{tee_node_id}.enthalpy",
    )


def test_tee_node_mass_and_enthalpy_conservation_within_1e_9() -> None:
    base = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    zones = []
    for zone in base.zones:
        if zone.zone_type == PipelineZone.SUCTION:
            edges = tuple(
                dataclasses.replace(e, ambient_heat_w=250.0) if e.edge_id == "E-S1" else e
                for e in zone.edges
            )
            zones.append(dataclasses.replace(zone, edges=edges))
        else:
            zones.append(zone)
    project = dataclasses.replace(base, zones=tuple(zones))

    report = evaluate_project_si(project)
    cr = report.circuit_reports[0]
    assert cr.status == CircuitRunStatus.SOLVED
    assert cr.liquid_bundle is not None and cr.liquid_bundle.solution is not None
    assert cr.suction_bundle is not None and cr.suction_bundle.solution is not None

    liq_bal = cr.liquid_bundle.solution.balance
    suc_bal = cr.suction_bundle.solution.balance
    assert liq_bal.archetype == TreeArchetype.DIVERGING
    assert suc_bal.archetype == TreeArchetype.CONVERGING

    _assert_tee_conservation(liq_bal, "TEE-1")
    _assert_tee_conservation(suc_bal, "TEE-1")

    s1_edge = next(e for e in suc_bal.edges if e.edge_id == "E-S1")
    s2_edge = next(e for e in suc_bal.edges if e.edge_id == "E-S2")
    assert s1_edge.outlet_enthalpy_j_kg != s2_edge.outlet_enthalpy_j_kg