from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.cycle_balance import CycleMode
from coolnet.core.network_topology import NodeRole
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.core.valve_sizing import (
    DEFAULT_MIN_BALANCING_VALVE_DP_PA,
    DEFAULT_MIN_EXPANSION_DP_PA,
)
from coolnet.project import (
    PHASE2_DISABLED_FLUIDS,
    CircuitEvaporatorLinkSI,
    CoolNetProjectSI,
    CoupledCircuitSI,
    ProjectMetadataSI,
    ProjectModelError,
    ProjectNodeSI,
    ProjectZoneSI,
    has_same_content,
    remove_project_circuit,
    remove_project_zone,
    replace_project_zone,
    upsert_project_circuit,
)
from coolnet.project.element_params import (
    CompressorParamsSI,
    CondenserParamsSI,
    ElementParamsError,
    EvaporatorParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    ZoneEngineeringParamsSI,
    compute_diversified_edge_flow_si,
    node_engineering_params_from_dict,
    node_engineering_params_to_dict,
    validate_node_engineering_params_si,
    validate_zone_engineering_params_si,
    zone_engineering_params_from_dict,
    zone_engineering_params_to_dict,
)


def _meta() -> ProjectMetadataSI:
    return ProjectMetadataSI(
        project_id="proj-c1",
        name="Coupled Test Project",
        created_at_utc="2026-01-01T00:00:00Z",
        updated_at_utc="2026-01-01T00:00:00Z",
    )


def _zone(
    zone_id: str,
    zone_type: PipelineZone,
    fluid_name: str | None = "R448A",
    node_ids: tuple[str, ...] = ("N1", "N2"),
    secondary_fluid: SecondaryFluidSpecSI | None = None,
) -> ProjectZoneSI:
    nodes = tuple(
        ProjectNodeSI(
            node_id=nid,
            role=NodeRole.SOURCE if idx == 0 else NodeRole.SINK,
            label=nid,
        )
        for idx, nid in enumerate(node_ids)
    )
    return ProjectZoneSI(
        zone_id=zone_id,
        name=zone_id,
        zone_type=zone_type,
        fluid_name=fluid_name,
        secondary_fluid=secondary_fluid,
        nodes=nodes,
        edges=(),
    )


def _codes(exc_info: pytest.ExceptionInfo[ProjectModelError]) -> set[str]:
    return {issue.code for issue in exc_info.value.issues}


def test_element_params_new_fields_validation_and_backward_compat() -> None:
    z_def = ZoneEngineeringParamsSI()
    assert z_def.source_available_dp_pa is None
    assert z_def.min_balancing_valve_dp_pa == DEFAULT_MIN_BALANCING_VALVE_DP_PA
    assert z_def.min_expansion_dp_pa == DEFAULT_MIN_EXPANSION_DP_PA

    z_custom = ZoneEngineeringParamsSI(
        source_available_dp_pa=180_000.0,
        min_balancing_valve_dp_pa=0.0,
        min_expansion_dp_pa=120_000.0,
    )
    z_dict = zone_engineering_params_to_dict(z_custom)
    assert z_dict["source_available_dp_pa"] == 180_000.0
    assert z_dict["min_balancing_valve_dp_pa"] == 0.0
    assert z_dict["min_expansion_dp_pa"] == 120_000.0
    assert zone_engineering_params_from_dict(z_dict) == z_custom

    legacy_zone = {"simultaneity_factor": 0.8}
    assert zone_engineering_params_from_dict(legacy_zone).min_expansion_dp_pa == 100_000.0

    for bad in (
        ZoneEngineeringParamsSI(source_available_dp_pa=0.0),
        ZoneEngineeringParamsSI(source_available_dp_pa=-10.0),
        ZoneEngineeringParamsSI(min_balancing_valve_dp_pa=-1.0),
        ZoneEngineeringParamsSI(min_expansion_dp_pa=0.0),
    ):
        with pytest.raises(ElementParamsError):
            validate_zone_engineering_params_si(bad)

    evap_node = NodeEngineeringParamsSI(
        device_kind=NodeDeviceKind.EVAPORATOR,
        evaporator=EvaporatorParamsSI(evaporator_key="  EV_01  ", distributor_dp_pa=45_000.0),
    )
    v_node = validate_node_engineering_params_si(evap_node)
    assert v_node.evaporator is not None
    assert v_node.evaporator.evaporator_key == "EV_01"
    assert v_node.evaporator.distributor_dp_pa == 45_000.0

    e_dict = node_engineering_params_to_dict(v_node)
    assert e_dict["evaporator"]["evaporator_key"] == "EV_01"
    assert e_dict["evaporator"]["distributor_dp_pa"] == 45_000.0
    assert node_engineering_params_from_dict(e_dict) == v_node

    legacy_evap = {"device_kind": "evaporator", "evaporator": {"cooling_capacity_w": 3000.0}}
    parsed_legacy = node_engineering_params_from_dict(legacy_evap)
    assert parsed_legacy.evaporator is not None
    assert parsed_legacy.evaporator.evaporator_key is None
    assert parsed_legacy.evaporator.distributor_dp_pa == 0.0

    for bad_evap in (
        EvaporatorParamsSI(evaporator_key="   "),
        EvaporatorParamsSI(evaporator_key=123),  # type: ignore[arg-type]
        EvaporatorParamsSI(distributor_dp_pa=-5.0),
    ):
        with pytest.raises(ElementParamsError):
            validate_node_engineering_params_si(
                NodeEngineeringParamsSI(device_kind=NodeDeviceKind.EVAPORATOR, evaporator=bad_evap)
            )


def test_element_params_relaxed_bounds_eta_and_simultaneity() -> None:
    comp_low = NodeEngineeringParamsSI(
        device_kind=NodeDeviceKind.COMPRESSOR,
        compressor=CompressorParamsSI(isentropic_efficiency=0.20),
    )
    assert validate_node_engineering_params_si(comp_low).compressor is not None
    with pytest.raises(ElementParamsError):
        validate_node_engineering_params_si(
            NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.COMPRESSOR,
                compressor=CompressorParamsSI(isentropic_efficiency=0.0),
            )
        )

    assert compute_diversified_edge_flow_si(1.0, 0.2, 4, 0.05) == pytest.approx(0.2)
    with pytest.raises(ElementParamsError):
        compute_diversified_edge_flow_si(1.0, 0.2, 4, 0.0)


@pytest.mark.parametrize("fluid", ["R744", "CO2", "r-744", "R717", "NH3", "Ammonia", "r-717"])
def test_phase2_disabled_fluids_blocked_in_zone_and_circuit(fluid: str) -> None:
    assert PHASE2_DISABLED_FLUIDS == frozenset({"R744", "R717"})
    with pytest.raises(ProjectModelError) as z_exc:
        _zone("Z_BAD", PipelineZone.LIQUID, fluid_name=fluid)
    assert "UNSUPPORTED_PHASE2_FLUID" in _codes(z_exc)

    with pytest.raises(ProjectModelError) as c_exc:
        CoupledCircuitSI(
            circuit_id="C1",
            name="Bad Fluid",
            fluid_name=fluid,
            liquid_zone_id="ZL",
            suction_zone_id="ZS",
        )
    assert "UNSUPPORTED_PHASE2_FLUID" in _codes(c_exc)


def test_zone_level_a_allows_unknown_fluid_but_blocks_transcritical_and_dup_evap_key() -> None:
    z_unknown = _zone("Z_UNK", PipelineZone.LIQUID, fluid_name="CustomFluidXYZ")
    assert z_unknown.fluid_name == "CustomFluidXYZ"

    with pytest.raises(ProjectModelError) as exc_gc:
        ProjectZoneSI(
            zone_id="Z_GC",
            name="GC",
            zone_type=PipelineZone.DISCHARGE,
            fluid_name="R448A",
            nodes=(
                ProjectNodeSI(
                    node_id="N1",
                    role=NodeRole.SINK,
                    engineering=NodeEngineeringParamsSI(
                        device_kind=NodeDeviceKind.CONDENSER,
                        condenser=CondenserParamsSI(is_transcritical_gas_cooler=True),
                    ),
                ),
            ),
        )
    assert "TRANSCRITICAL_MODE_DISABLED" in _codes(exc_gc)

    with pytest.raises(ProjectModelError) as exc_dx:
        ProjectZoneSI(
            zone_id="Z_DX",
            name="DX",
            zone_type=PipelineZone.SUCTION,
            fluid_name="R448A",
            nodes=(
                ProjectNodeSI(
                    node_id="N1",
                    role=NodeRole.SOURCE,
                    engineering=NodeEngineeringParamsSI(
                        device_kind=NodeDeviceKind.EVAPORATOR,
                        evaporator=EvaporatorParamsSI(cycle_mode=CycleMode.TRANSCRITICAL_DX),
                    ),
                ),
            ),
        )
    assert "TRANSCRITICAL_MODE_DISABLED" in _codes(exc_dx)

    with pytest.raises(ProjectModelError) as exc_dup:
        ProjectZoneSI(
            zone_id="Z_DUP",
            name="Dup",
            zone_type=PipelineZone.SUCTION,
            fluid_name="R448A",
            nodes=(
                ProjectNodeSI(
                    node_id="N1",
                    role=NodeRole.SOURCE,
                    engineering=NodeEngineeringParamsSI(
                        device_kind=NodeDeviceKind.EVAPORATOR,
                        evaporator=EvaporatorParamsSI(evaporator_key="EV_1"),
                    ),
                ),
                ProjectNodeSI(
                    node_id="N2",
                    role=NodeRole.SOURCE,
                    engineering=NodeEngineeringParamsSI(
                        device_kind=NodeDeviceKind.EVAPORATOR,
                        evaporator=EvaporatorParamsSI(evaporator_key="  EV_1  "),
                    ),
                ),
            ),
        )
    assert "DUPLICATE_EVAPORATOR_KEY" in _codes(exc_dup)


def test_coupled_circuit_validation_rules() -> None:
    c_ok = CoupledCircuitSI(
        circuit_id="C1",
        name="Rack MT",
        fluid_name="R448A",
        liquid_zone_id="ZL",
        suction_zone_id="ZS",
        discharge_zone_id="ZD",
        evaporator_links=(
            CircuitEvaporatorLinkSI(
                evaporator_key="EV1", liquid_node_id="L1", suction_node_id="S1"
            ),
        ),
    )
    assert c_ok.zone_ids == ("ZL", "ZS", "ZD")

    with pytest.raises(ProjectModelError):
        CircuitEvaporatorLinkSI(evaporator_key=" ", liquid_node_id="L1", suction_node_id="S1")

    for bad_fluid in ("Water", "R718", "NoSuchFluid999"):
        with pytest.raises(ProjectModelError) as exc:
            CoupledCircuitSI(
                circuit_id="C1",
                name="Bad",
                fluid_name=bad_fluid,
                liquid_zone_id="ZL",
                suction_zone_id="ZS",
            )
        assert "INVALID_CIRCUIT_FLUID" in _codes(exc)

    with pytest.raises(ProjectModelError) as exc_insuff:
        CoupledCircuitSI(circuit_id="C1", name="One", fluid_name="R448A", liquid_zone_id="ZL")
    assert "INSUFFICIENT_CIRCUIT_ZONES" in _codes(exc_insuff)

    with pytest.raises(ProjectModelError) as exc_dup_z:
        CoupledCircuitSI(
            circuit_id="C1",
            name="DupZ",
            fluid_name="R448A",
            liquid_zone_id="Z1",
            suction_zone_id="Z1",
        )
    assert "DUPLICATE_CIRCUIT_ZONE" in _codes(exc_dup_z)

    with pytest.raises(ProjectModelError) as exc_no_liq:
        CoupledCircuitSI(
            circuit_id="C1",
            name="NoLiq",
            fluid_name="R448A",
            suction_zone_id="ZS",
            discharge_zone_id="ZD",
            evaporator_links=(
                CircuitEvaporatorLinkSI("EV1", "L1", "S1"),
            ),
        )
    assert "INVALID_EVAPORATOR_LINK" in _codes(exc_no_liq)

    with pytest.raises(ProjectModelError) as exc_dups:
        CoupledCircuitSI(
            circuit_id="C1",
            name="DupLinks",
            fluid_name="R448A",
            liquid_zone_id="ZL",
            suction_zone_id="ZS",
            evaporator_links=(
                CircuitEvaporatorLinkSI("EV1", "L1", "S1"),
                CircuitEvaporatorLinkSI("EV1", "L1", "S1"),
            ),
        )
    expected_dup_codes = {
        "DUPLICATE_EVAPORATOR_KEY",
        "DUPLICATE_LIQUID_NODE",
        "DUPLICATE_SUCTION_NODE",
    }
    assert expected_dup_codes <= _codes(exc_dups)


def test_project_circuit_integrity_and_mutations() -> None:
    zl = _zone("ZL", PipelineZone.LIQUID, "R448A", ("L_SRC", "L_EV1", "L_EV2"))
    zs = _zone("ZS", PipelineZone.SUCTION, "R448A", ("S_EV1", "S_EV2", "S_COMP"))
    zd = _zone("ZD", PipelineZone.DISCHARGE, "R448A", ("D_COMP", "D_COND"))
    z_glycol = _zone(
        "ZG",
        PipelineZone.SECONDARY_FLUID,
        fluid_name=None,
        secondary_fluid=SecondaryFluidSpecSI(SecondaryFluidType.WATER, 0.0),
    )

    c1 = CoupledCircuitSI(
        circuit_id="C1",
        name="Main MT",
        fluid_name="R448A",
        liquid_zone_id="ZL",
        suction_zone_id="ZS",
        discharge_zone_id="ZD",
        evaporator_links=(
            CircuitEvaporatorLinkSI("EV1", "L_EV1", "S_EV1"),
            CircuitEvaporatorLinkSI("EV2", "L_EV2", "S_EV2"),
        ),
    )
    proj = CoolNetProjectSI(metadata=_meta(), zones=(zl, zs, zd, z_glycol), circuits=(c1,))
    assert proj.get_circuit("C1") == c1
    assert proj.find_circuit_for_zone("ZS") == c1
    assert proj.find_circuit_for_zone("ZG") is None
    with pytest.raises(KeyError):
        proj.get_circuit("MISSING")

    proj_no_c = remove_project_circuit(proj, "C1")
    assert proj_no_c.circuits == ()
    assert not has_same_content(proj, proj_no_c)
    with pytest.raises(ProjectModelError) as exc_nf:
        remove_project_circuit(proj_no_c, "C1")
    assert "CIRCUIT_NOT_FOUND" in _codes(exc_nf)

    proj_up = upsert_project_circuit(proj_no_c, c1)
    assert has_same_content(proj, proj_up)
    c1_renamed = replace(c1, name="Main MT Updated")
    proj_up2 = upsert_project_circuit(proj_up, c1_renamed)
    assert proj_up2.get_circuit("C1").name == "Main MT Updated"

    zs_trimmed = replace(zs, nodes=tuple(n for n in zs.nodes if n.node_id != "S_EV2"))
    proj_rep = replace_project_zone(proj, zs_trimmed)
    assert len(proj_rep.get_circuit("C1").evaporator_links) == 1
    assert proj_rep.get_circuit("C1").evaporator_links[0].evaporator_key == "EV1"

    proj_rm_liq = remove_project_zone(proj, "ZL")
    c_after_liq = proj_rm_liq.get_circuit("C1")
    assert c_after_liq.liquid_zone_id is None
    assert c_after_liq.zone_ids == ("ZS", "ZD")
    assert c_after_liq.evaporator_links == ()

    proj_rm_suc = remove_project_zone(proj_rm_liq, "ZS")
    assert proj_rm_suc.circuits == ()


def test_project_circuit_validation_errors() -> None:
    zl = _zone("ZL", PipelineZone.LIQUID, "R448A", ("L1",))
    zs_r290 = _zone("ZS", PipelineZone.SUCTION, "R290", ("S1",))
    z_glycol = _zone(
        "ZG",
        PipelineZone.SECONDARY_FLUID,
        fluid_name=None,
        secondary_fluid=SecondaryFluidSpecSI(SecondaryFluidType.WATER, 0.0),
    )

    with pytest.raises(ProjectModelError) as exc_dangling:
        CoolNetProjectSI(
            metadata=_meta(),
            zones=(zl,),
            circuits=(
                CoupledCircuitSI(
                    circuit_id="C1",
                    name="C1",
                    fluid_name="R448A",
                    liquid_zone_id="ZL",
                    suction_zone_id="Z_MISSING",
                ),
            ),
        )
    assert "DANGLING_CIRCUIT_ZONE" in _codes(exc_dangling)

    with pytest.raises(ProjectModelError) as exc_type:
        CoolNetProjectSI(
            metadata=_meta(),
            zones=(zl, z_glycol),
            circuits=(
                CoupledCircuitSI(
                    circuit_id="C1",
                    name="C1",
                    fluid_name="R448A",
                    liquid_zone_id="ZL",
                    suction_zone_id="ZG",
                ),
            ),
        )
    assert "INVALID_CIRCUIT_ZONE_TYPE" in _codes(exc_type)

    with pytest.raises(ProjectModelError) as exc_mismatch:
        CoolNetProjectSI(
            metadata=_meta(),
            zones=(zl, zs_r290),
            circuits=(
                CoupledCircuitSI(
                    circuit_id="C1",
                    name="C1",
                    fluid_name="R448A",
                    liquid_zone_id="ZL",
                    suction_zone_id="ZS",
                ),
            ),
        )
    assert "CIRCUIT_FLUID_MISMATCH" in _codes(exc_mismatch)

    zs_ok = _zone("ZS", PipelineZone.SUCTION, "R448A", ("S1",))
    zd_ok = _zone("ZD", PipelineZone.DISCHARGE, "R448A", ("D1",))
    with pytest.raises(ProjectModelError) as exc_shared:
        CoolNetProjectSI(
            metadata=_meta(),
            zones=(zl, zs_ok, zd_ok),
            circuits=(
                CoupledCircuitSI("C1", "C1", "R448A", liquid_zone_id="ZL", suction_zone_id="ZS"),
                CoupledCircuitSI(
                    "C2", "C2", "R448A", suction_zone_id="ZS", discharge_zone_id="ZD"
                ),
            ),
        )
    assert "ZONE_ALREADY_IN_CIRCUIT" in _codes(exc_shared)

    with pytest.raises(ProjectModelError) as exc_dangling_link:
        CoolNetProjectSI(
            metadata=_meta(),
            zones=(zl, zs_ok),
            circuits=(
                CoupledCircuitSI(
                    "C1",
                    "C1",
                    "R448A",
                    liquid_zone_id="ZL",
                    suction_zone_id="ZS",
                    evaporator_links=(CircuitEvaporatorLinkSI("EV1", "L_BAD", "S_BAD"),),
                ),
            ),
        )
    assert "DANGLING_EVAPORATOR_LINK" in _codes(exc_dangling_link)


@given(
    src_dp=st.one_of(
        st.none(), st.floats(min_value=1.0, max_value=2e6, allow_nan=False, allow_infinity=False)
    ),
    bal_dp=st.floats(min_value=0.0, max_value=5e5, allow_nan=False, allow_infinity=False),
    exp_dp=st.floats(min_value=1.0, max_value=2e6, allow_nan=False, allow_infinity=False),
    sim=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=40, deadline=None)
def test_prop_zone_balancing_params_roundtrip_and_diversified_flow(
    src_dp: float | None, bal_dp: float, exp_dp: float, sim: float
) -> None:
    z = ZoneEngineeringParamsSI(
        simultaneity_factor=sim,
        source_available_dp_pa=src_dp,
        min_balancing_valve_dp_pa=bal_dp,
        min_expansion_dp_pa=exp_dp,
    )
    assert zone_engineering_params_from_dict(zone_engineering_params_to_dict(z)) == z
    flow = compute_diversified_edge_flow_si(1.0, 0.25, 4, sim)
    assert 0.25 - 1e-12 <= flow <= 1.0 + 1e-12