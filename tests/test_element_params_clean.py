from __future__ import annotations

import importlib.util
from dataclasses import fields, replace

import pytest

from coolnet.catalog.repository import CatalogRepository
from coolnet.project import element_params
from coolnet.project.element_params import (
    EdgeEngineeringParamsSI,
    ElementParamsError,
    RiserConfigurationMode,
    ZoneEngineeringParamsSI,
    edge_engineering_params_from_dict,
    edge_engineering_params_to_dict,
    validate_edge_engineering_params_si,
    validate_zone_engineering_params_si,
    zone_engineering_params_from_dict,
    zone_engineering_params_to_dict,
)
from coolnet.project.runner import (
    ZoneRunStatus,
    build_zone_network_input_si,
    evaluate_project_zone_si,
)
from coolnet.project.templates import (
    ProjectTemplateId,
    create_project_from_template_si,
)


def test_removed_core_modules_and_symbols_absent() -> None:
    assert importlib.util.find_spec("coolnet.core.compliance") is None
    assert importlib.util.find_spec("coolnet.core.thermal_insulation") is None
    assert not hasattr(element_params, "EdgeHeatGainMode")
    assert not hasattr(element_params, "resolve_edge_insulation_heat_si")


def test_zone_engineering_params_clean_fields_validation_and_dict_roundtrip() -> None:
    field_names = tuple(f.name for f in fields(ZoneEngineeringParamsSI))
    assert field_names == (
        "simultaneity_factor",
        "liquid_supply_p_high_pa",
        "liquid_supply_t_cond_sat_k",
        "liquid_supply_subcooling_k",
        "liquid_supply_t_k",
        "source_available_dp_pa",
        "min_balancing_valve_dp_pa",
        "min_expansion_dp_pa",
    )
    params = validate_zone_engineering_params_si(
        ZoneEngineeringParamsSI(
            simultaneity_factor=0.8,
            liquid_supply_t_cond_sat_k=310.15,
            liquid_supply_subcooling_k=5.0,
        )
    )
    dumped = zone_engineering_params_to_dict(params)
    assert set(dumped.keys()) == set(field_names)
    legacy_payload = {
        **dumped,
        "ambient_temp_k": 300.0,
        "ambient_rh": 0.7,
        "room_volume_m3": 150.0,
        "is_hermetic": True,
    }
    assert zone_engineering_params_from_dict(legacy_payload) == params
    with pytest.raises(ElementParamsError):
        validate_zone_engineering_params_si(
            ZoneEngineeringParamsSI(simultaneity_factor=0.0)
        )
    with pytest.raises(ElementParamsError):
        validate_zone_engineering_params_si(
            ZoneEngineeringParamsSI(simultaneity_factor=1.2)
        )


def test_edge_engineering_params_clean_fields_validation_and_dict_roundtrip() -> None:
    repo = CatalogRepository()
    pipes = repo.list_pipes(material_id="cu_dhp")
    aux_pipe = repo.snapshot_pipe(pipes[0].pipe_id)
    field_names = tuple(f.name for f in fields(EdgeEngineeringParamsSI))
    assert field_names == (
        "lock_diameter",
        "riser_mode",
        "auxiliary_riser_pipe",
    )
    params = validate_edge_engineering_params_si(
        EdgeEngineeringParamsSI(
            lock_diameter=True,
            riser_mode=RiserConfigurationMode.DOUBLE_RISER,
            auxiliary_riser_pipe=aux_pipe,
        )
    )
    dumped = edge_engineering_params_to_dict(params)
    assert set(dumped.keys()) == set(field_names)
    legacy_payload = {
        **dumped,
        "heat_gain_mode": "insulation_calc",
        "insulation_preset_id": "elastomeric_foam",
        "insulation_thickness_m": 0.019,
        "insulation_conductivity_w_m_k": 0.036,
    }
    assert edge_engineering_params_from_dict(legacy_payload) == params


def test_runner_passes_manual_ambient_heat_to_network_and_enthalpy_balance() -> None:
    project = create_project_from_template_si(ProjectTemplateId.DX_SUCTION_BRANCHED)
    base_zone = project.zones[0]
    base_report = evaluate_project_zone_si(base_zone)
    assert base_report.status == ZoneRunStatus.SOLVED, base_report.error_message
    assert base_report.solution is not None

    target_edge = base_zone.edges[0]
    q_amb_w = 120.0
    updated_edges = tuple(
        replace(e, ambient_heat_w=q_amb_w) if e.edge_id == target_edge.edge_id else e
        for e in base_zone.edges
    )
    heated_zone = replace(base_zone, edges=updated_edges)

    net_input = build_zone_network_input_si(heated_zone)
    net_edge = next(e for e in net_input.edges if e.edge_id == target_edge.edge_id)
    assert net_edge.ambient_heat_w == pytest.approx(q_amb_w)

    report = evaluate_project_zone_si(heated_zone)
    assert report.status == ZoneRunStatus.SOLVED, report.error_message
    assert report.validated_network is not None
    val_edge = report.validated_network.get_edge(target_edge.edge_id)
    assert val_edge.ambient_heat_w == pytest.approx(q_amb_w)
    assert report.solution is not None
    bal_edge = report.solution.balance.get_edge(target_edge.edge_id)
    assert bal_edge.is_active
    expected_dh = q_amb_w / bal_edge.nominal_mass_flow_kg_s
    dh_edge = bal_edge.outlet_enthalpy_j_kg - bal_edge.inlet_enthalpy_j_kg
    assert dh_edge == pytest.approx(expected_dh)
    root_id = report.solution.root_node_id
    h_root_base = base_report.solution.get_node(root_id).h_j_kg
    h_root_heated = report.solution.get_node(root_id).h_j_kg
    assert h_root_heated > h_root_base
