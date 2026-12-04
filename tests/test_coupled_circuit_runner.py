from dataclasses import replace

from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.thermo import resolve_fluid
from coolnet.project.circuit_runner import (
    CIRCUIT_ENTHALPY_TOL_J_KG,
    CIRCUIT_MASS_FLOW_TOL_KG_S,
    CIRCUIT_MAX_ITER,
    CircuitRunStatus,
    evaluate_coupled_circuit_si,
)
from coolnet.project.element_params import (
    EvaporatorCapacityMode,
    NodeDeviceKind,
    ZoneEngineeringParamsSI,
)
from coolnet.project.models import CircuitEvaporatorLinkSI
from coolnet.project.templates import (
    ProjectTemplateId,
    create_project_from_template_si,
)


def _find_zone_by_type(project, zone_type: PipelineZone):
    for z in project.zones:
        if z.zone_type == zone_type:
            return z
    raise KeyError(zone_type)


def test_dx_three_zone_system_r448a_solves_end_to_end() -> None:
    assert CIRCUIT_MASS_FLOW_TOL_KG_S == 1e-6
    assert CIRCUIT_ENTHALPY_TOL_J_KG == 1.0
    assert CIRCUIT_MAX_ITER == 20

    project = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    circuit = project.circuits[0]
    report = evaluate_coupled_circuit_si(project, circuit)

    assert report.status == CircuitRunStatus.SOLVED
    assert report.fluid_name == "R448A"
    assert 1 <= report.iterations <= CIRCUIT_MAX_ITER
    assert len(report.evaporators) == 2
    assert all(ev.is_active and ev.mass_flow_kg_s > 0.0 for ev in report.evaporators)
    assert all(ev.h_vapor_out_j_kg > ev.h_liquid_in_j_kg for ev in report.evaporators)
    assert report.compressor is not None
    assert report.compressor.power_w > 0.0
    assert report.compressor.h_discharge_j_kg > report.compressor.h_suction_j_kg
    assert report.condenser_heat_rejection_w is not None
    assert report.condenser_heat_rejection_w > 0.0
    assert report.h_condenser_out_j_kg is not None
    assert report.liquid_bundle is not None and report.liquid_bundle.solution is not None
    assert report.liquid_bundle.liquid_expansion is not None
    assert report.suction_bundle is not None and report.suction_bundle.solution is not None
    assert report.discharge_bundle is not None and report.discharge_bundle.solution is not None


def _set_evaporators_cooling_power(zone, cooling_w: float):
    updated_nodes = []
    for node in zone.nodes:
        if (
            node.engineering is not None
            and node.engineering.device_kind == NodeDeviceKind.EVAPORATOR
            and node.engineering.evaporator is not None
        ):
            ev_q = replace(
                node.engineering.evaporator,
                capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
                cooling_capacity_w=cooling_w,
            )
            updated_nodes.append(
                replace(node, engineering=replace(node.engineering, evaporator=ev_q))
            )
        else:
            updated_nodes.append(node)
    return replace(zone, nodes=tuple(updated_nodes))


def test_liquid_ambient_heat_increases_evaporator_mass_flow() -> None:
    base_proj = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    liq_zone = _set_evaporators_cooling_power(
        _find_zone_by_type(base_proj, PipelineZone.LIQUID), 12_000.0
    )
    suc_zone = _set_evaporators_cooling_power(
        _find_zone_by_type(base_proj, PipelineZone.SUCTION), 12_000.0
    )

    liq_zero_q = replace(
        liq_zone,
        edges=tuple(replace(e, ambient_heat_w=0.0) for e in liq_zone.edges),
    )
    proj_zero = replace(
        base_proj,
        zones=tuple(
            liq_zero_q
            if z.zone_id == liq_zone.zone_id
            else (suc_zone if z.zone_id == suc_zone.zone_id else z)
            for z in base_proj.zones
        ),
    )
    rep_zero = evaluate_coupled_circuit_si(proj_zero, proj_zero.circuits[0])
    assert rep_zero.status == CircuitRunStatus.SOLVED

    liq_warm = replace(
        liq_zero_q,
        edges=tuple(replace(e, ambient_heat_w=80.0) for e in liq_zero_q.edges),
    )
    proj_warm = replace(
        proj_zero,
        zones=tuple(liq_warm if z.zone_id == liq_zone.zone_id else z for z in proj_zero.zones),
    )
    rep_warm = evaluate_coupled_circuit_si(proj_warm, proj_warm.circuits[0])
    assert rep_warm.status == CircuitRunStatus.SOLVED

    for ev_zero, ev_warm in zip(rep_zero.evaporators, rep_warm.evaporators, strict=True):
        assert ev_warm.mass_flow_kg_s > ev_zero.mass_flow_kg_s
        assert ev_warm.h_liquid_in_j_kg > ev_zero.h_liquid_in_j_kg


def test_simultaneity_factor_reduces_compressor_mass_flow() -> None:
    base_proj = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    rep_full = evaluate_coupled_circuit_si(base_proj, base_proj.circuits[0])
    assert rep_full.status == CircuitRunStatus.SOLVED
    assert rep_full.compressor is not None

    suc_zone = _find_zone_by_type(base_proj, PipelineZone.SUCTION)
    s_eng = suc_zone.engineering or ZoneEngineeringParamsSI()
    suc_reduced = replace(suc_zone, engineering=replace(s_eng, simultaneity_factor=0.75))
    proj_reduced = replace(
        base_proj,
        zones=tuple(suc_reduced if z.zone_id == suc_zone.zone_id else z for z in base_proj.zones),
    )
    rep_reduced = evaluate_coupled_circuit_si(proj_reduced, proj_reduced.circuits[0])
    assert rep_reduced.status == CircuitRunStatus.SOLVED
    assert rep_reduced.compressor is not None
    assert rep_reduced.compressor.mass_flow_kg_s < rep_full.compressor.mass_flow_kg_s
    assert rep_reduced.compressor.power_w < rep_full.compressor.power_w


def test_unpaired_evaporator_returns_failed_status() -> None:
    base_proj = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    circuit = base_proj.circuits[0]
    broken_links = (
        CircuitEvaporatorLinkSI(
            evaporator_key=circuit.evaporator_links[0].evaporator_key,
            liquid_node_id=circuit.evaporator_links[0].liquid_node_id,
            suction_node_id="non_existent_suction_leaf",
        ),
        circuit.evaporator_links[1],
    )
    broken_circuit = replace(circuit, evaporator_links=broken_links)
    report = evaluate_coupled_circuit_si(base_proj, broken_circuit)

    assert report.status == CircuitRunStatus.FAILED
    assert any(issue.code == "UNPAIRED_EVAPORATOR" for issue in report.issues)


def test_supercritical_pressure_returns_failed_status() -> None:
    base_proj = create_project_from_template_si(ProjectTemplateId.DX_THREE_ZONE_SYSTEM)
    meta = resolve_fluid("R448A")
    p_super = meta.p_crit_pa * 1.05

    dis_zone = _find_zone_by_type(base_proj, PipelineZone.DISCHARGE)
    new_dis_nodes = []
    for node in dis_zone.nodes:
        if (
            node.engineering is not None
            and node.engineering.device_kind == NodeDeviceKind.CONDENSER
            and node.engineering.condenser is not None
        ):
            cond_super = replace(node.engineering.condenser, p_high_pa=p_super)
            new_dis_nodes.append(
                replace(node, engineering=replace(node.engineering, condenser=cond_super))
            )
        else:
            new_dis_nodes.append(node)

    dis_super = replace(
        dis_zone,
        nodes=tuple(new_dis_nodes),
        calculation=replace(dis_zone.calculation, root_pressure_pa=p_super),
    )
    proj_super = replace(
        base_proj,
        zones=tuple(dis_super if z.zone_id == dis_zone.zone_id else z for z in base_proj.zones),
    )
    report = evaluate_coupled_circuit_si(proj_super, proj_super.circuits[0])

    assert report.status == CircuitRunStatus.FAILED
    assert any(issue.code == "SUPERCRITICAL_PRESSURE_NOT_SUPPORTED" for issue in report.issues)