"""Factory project templates and reference SI network layouts for CoolNet."""

# Patch note: aligned ProjectEdgeSI and ProjectZoneSI field names with models.py
# (source_node_id/target_node_id, zone_type, fluid_name, archetype_hint, calculation).

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from enum import StrEnum

from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_PPR
from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import FittingSnapshotSI, PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_balance import LeafFlowBoundarySI, PartLoadMode
from coolnet.core.network_solver import (
    LeafThermalBoundarySI,
    NetworkPressureMode,
    ThermalBoundarySpecSI,
)
from coolnet.core.network_topology import NodeRole, TreeArchetype
from coolnet.core.pipe_solver import SecondaryFluidSpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.secondary_fluids import SecondaryFluidType
from coolnet.project.element_params import (
    CompressorParamsSI,
    CondenserParamsSI,
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    JunctionParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    ZoneEngineeringParamsSI,
)
from coolnet.project.models import (
    CanvasPoint2D,
    CircuitEvaporatorLinkSI,
    CoolNetProjectSI,
    CoupledCircuitSI,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    ZoneCalculationConfigSI,
    create_empty_project_si,
    utc_now_iso,
)


class ProjectTemplateId(StrEnum):
    """Identifiers for built-in factory project templates."""

    EMPTY = "empty"
    DX_SUCTION_BRANCHED = "dx_suction_branched"
    DX_LIQUID_BRANCHED = "dx_liquid_branched"
    DX_THREE_ZONE_SYSTEM = "dx_three_zone_system"
    GLYCOL_SECONDARY_BRANCHED = "glycol_secondary_branched"


@dataclass(frozen=True, slots=True)
class ProjectTemplateInfo:
    """Metadata descriptor for a factory project template."""

    template_id: ProjectTemplateId
    title: str
    description: str
    zone_count: int


_FACTORY_TEMPLATES: tuple[ProjectTemplateInfo, ...] = (
    ProjectTemplateInfo(
        template_id=ProjectTemplateId.EMPTY,
        title="Empty Project",
        description="Blank CoolNet SI project with no preconfigured zones.",
        zone_count=0,
    ),
    ProjectTemplateInfo(
        template_id=ProjectTemplateId.DX_SUCTION_BRANCHED,
        title="DX Suction Branched (R134a)",
        description="Converging R134a suction line serving two evaporators.",
        zone_count=1,
    ),
    ProjectTemplateInfo(
        template_id=ProjectTemplateId.DX_LIQUID_BRANCHED,
        title="DX Liquid Branched (R134a)",
        description="Diverging R134a liquid line feeding two expansion valves.",
        zone_count=1,
    ),
    ProjectTemplateInfo(
        template_id=ProjectTemplateId.DX_THREE_ZONE_SYSTEM,
        title="DX Three-Zone System (R448A)",
        description="Coupled R448A suction, discharge, and liquid reference system.",
        zone_count=3,
    ),
    ProjectTemplateInfo(
        template_id=ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED,
        title="Glycol Secondary Branched (PG 30%)",
        description="Diverging 30% propylene glycol loop feeding two air coolers.",
        zone_count=1,
    ),
)

_TEMPLATE_INFO_BY_ID: dict[ProjectTemplateId, ProjectTemplateInfo] = {
    info.template_id: info for info in _FACTORY_TEMPLATES
}


def _resolve_template_id(template_id: ProjectTemplateId | str) -> ProjectTemplateId:
    """Validate and convert a template identifier to ProjectTemplateId."""
    if isinstance(template_id, ProjectTemplateId):
        return template_id
    if isinstance(template_id, str):
        try:
            return ProjectTemplateId(template_id)
        except ValueError as exc:
            raise ValueError(f"Unknown project template_id: {template_id!r}.") from exc
    raise ValueError(f"Unsupported project template_id type: {type(template_id).__name__}.")


def _select_pipe_snapshot(
    repo: CatalogRepository,
    material_id: str,
    target_id_m: float,
) -> PipeSnapshotSI:
    """Select the catalog pipe with inner diameter closest to target_id_m."""
    pipes = repo.list_pipes(material_id=material_id)
    if not pipes:
        raise ValueError(f"No pipes found in catalog for material_id={material_id!r}.")
    best_pipe = min(
        pipes,
        key=lambda pipe: (abs(pipe.inner_diameter_m - target_id_m), pipe.pipe_id),
    )
    return repo.snapshot_pipe(best_pipe.pipe_id)


def _select_elbow_snapshot(repo: CatalogRepository) -> FittingSnapshotSI:
    """Select a 90-degree elbow fitting snapshot with deterministic fallback."""
    fittings = repo.list_fittings()
    if not fittings:
        raise ValueError("No fittings found in catalog repository.")
    keywords = ("90", "kolano", "elbow")
    for fitting in fittings:
        name_lower = fitting.name.lower()
        id_lower = fitting.fitting_id.lower()
        if any(token in name_lower or token in id_lower for token in keywords):
            return repo.snapshot_fitting(fitting.fitting_id)
    return repo.snapshot_fitting(fittings[0].fitting_id)


def _dx_evaporator_card_si(
    cooling_capacity_w: float,
    *,
    evaporator_key: str | None = None,
) -> NodeEngineeringParamsSI:
    return NodeEngineeringParamsSI(
        device_kind=NodeDeviceKind.EVAPORATOR,
        evaporator=EvaporatorParamsSI(
            capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
            cooling_capacity_w=cooling_capacity_w,
            t_evap_sat_k=268.15,
            useful_superheat_k=8.0,
            min_load_fraction=0.5,
            evaporator_key=evaporator_key,
        ),
    )


def _dx_zone_engineering_si() -> ZoneEngineeringParamsSI:
    return ZoneEngineeringParamsSI(
        liquid_supply_t_cond_sat_k=313.15,
        liquid_supply_subcooling_k=6.0,
    )


def _build_dx_suction_zone(
    repo: CatalogRepository,
    *,
    fluid_name: str = "R134a",
    root_pressure_pa: float = 250_000.0,
    evap1_flow_kg_s: float = 0.045,
    evap2_flow_kg_s: float = 0.035,
    set_evaporator_keys: bool = False,
) -> ProjectZoneSI:
    elbow = _select_elbow_snapshot(repo)
    pipe_s1 = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.020)
    pipe_s2 = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.018)
    pipe_sm = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.032)

    nodes = (
        ProjectNodeSI(
            node_id="EVAP-1",
            role=NodeRole.SOURCE,
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(80.0, 100.0),
            engineering=_dx_evaporator_card_si(
                7_000.0,
                evaporator_key="EVAP-1" if set_evaporator_keys else None,
            ),
        ),
        ProjectNodeSI(
            node_id="EVAP-2",
            role=NodeRole.SOURCE,
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(80.0, 260.0),
            engineering=_dx_evaporator_card_si(
                5_500.0,
                evaporator_key="EVAP-2" if set_evaporator_keys else None,
            ),
        ),
        ProjectNodeSI(
            node_id="TEE-1",
            role=NodeRole.JUNCTION,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(280.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.JUNCTION,
                junction=JunctionParamsSI(),
            ),
        ),
        ProjectNodeSI(
            node_id="COMP-1",
            role=NodeRole.SINK,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(500.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.COMPRESSOR,
                compressor=CompressorParamsSI(
                    suction_t_sat_k=268.15,
                    suction_superheat_k=8.0,
                    discharge_t_sat_k=313.15,
                    isentropic_efficiency=0.70,
                    min_capacity_fraction=0.5,
                ),
            ),
        ),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E-S1",
            source_node_id="EVAP-1",
            target_node_id="TEE-1",
            length_m=10.0,
            pipe=pipe_s1,
            fittings=(InstalledFittingSI(elbow, 2),),
            waypoints=(CanvasPoint2D(180.0, 100.0),),
        ),
        ProjectEdgeSI(
            edge_id="E-S2",
            source_node_id="EVAP-2",
            target_node_id="TEE-1",
            length_m=12.0,
            pipe=pipe_s2,
            fittings=(InstalledFittingSI(elbow, 2),),
            waypoints=(CanvasPoint2D(180.0, 260.0),),
        ),
        ProjectEdgeSI(
            edge_id="E-SM",
            source_node_id="TEE-1",
            target_node_id="COMP-1",
            length_m=15.0,
            pipe=pipe_sm,
            fittings=(InstalledFittingSI(elbow, 3),),
        ),
    )
    calc_config = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.CONVERGING_KNOWN_ROOT,
        root_pressure_pa=root_pressure_pa,
        leaf_flows=(
            LeafFlowBoundarySI("EVAP-1", evap1_flow_kg_s, 0.5),
            LeafFlowBoundarySI("EVAP-2", evap2_flow_kg_s, 0.5),
        ),
        leaf_thermal_specs=(
            LeafThermalBoundarySI("EVAP-1", ThermalBoundarySpecSI(superheat_k=8.0)),
            LeafThermalBoundarySI("EVAP-2", ThermalBoundarySpecSI(superheat_k=8.0)),
        ),
        part_load_mode=PartLoadMode.PROPORTIONAL,
        zone_min_load_fraction=0.5,
    )
    return ProjectZoneSI(
        zone_id="Z-SUCTION",
        name=f"DX Suction Line ({fluid_name})",
        zone_type=PipelineZone.SUCTION,
        fluid_name=fluid_name,
        archetype_hint=TreeArchetype.CONVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc_config,
        engineering=_dx_zone_engineering_si(),
    )


def _build_dx_discharge_zone(
    repo: CatalogRepository,
    *,
    fluid_name: str = "R448A",
    root_pressure_pa: float = 1_920_000.0,
    root_superheat_k: float = 25.0,
    cond_flow_kg_s: float = 0.075,
    heat_rejection_w: float = 16_500.0,
) -> ProjectZoneSI:
    elbow = _select_elbow_snapshot(repo)
    pipe_d1 = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.020)

    nodes = (
        ProjectNodeSI(
            node_id="COMP-1",
            role=NodeRole.SOURCE,
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(80.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.COMPRESSOR,
                compressor=CompressorParamsSI(
                    suction_t_sat_k=268.15,
                    suction_superheat_k=8.0,
                    discharge_t_sat_k=313.15,
                    isentropic_efficiency=0.70,
                    min_capacity_fraction=0.5,
                ),
            ),
        ),
        ProjectNodeSI(
            node_id="COND-1",
            role=NodeRole.SINK,
            elevation_m=3.0,
            canvas_pos=CanvasPoint2D(420.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.CONDENSER,
                condenser=CondenserParamsSI(
                    t_cond_sat_k=313.15,
                    subcooling_k=6.0,
                    heat_rejection_w=heat_rejection_w,
                ),
            ),
        ),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E-D1",
            source_node_id="COMP-1",
            target_node_id="COND-1",
            length_m=10.0,
            pipe=pipe_d1,
            fittings=(InstalledFittingSI(elbow, 2),),
        ),
    )
    calc_config = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=root_pressure_pa,
        root_thermal=ThermalBoundarySpecSI(superheat_k=root_superheat_k),
        leaf_flows=(LeafFlowBoundarySI("COND-1", cond_flow_kg_s, 0.5),),
        part_load_mode=PartLoadMode.PROPORTIONAL,
        zone_min_load_fraction=0.5,
    )
    return ProjectZoneSI(
        zone_id="Z-DISCHARGE",
        name=f"DX Discharge Line ({fluid_name})",
        zone_type=PipelineZone.DISCHARGE,
        fluid_name=fluid_name,
        archetype_hint=TreeArchetype.DIVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc_config,
        engineering=_dx_zone_engineering_si(),
    )


def _build_dx_liquid_zone(
    repo: CatalogRepository,
    *,
    fluid_name: str = "R134a",
    root_pressure_pa: float = 1_100_000.0,
    txv1_flow_kg_s: float = 0.045,
    txv2_flow_kg_s: float = 0.035,
    set_evaporator_keys: bool = False,
) -> ProjectZoneSI:
    elbow = _select_elbow_snapshot(repo)
    pipe_lm = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.014)
    pipe_l1 = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.010)
    pipe_l2 = _select_pipe_snapshot(repo, MAT_CU_DHP, 0.010)

    nodes = (
        ProjectNodeSI(
            node_id="REC-1",
            role=NodeRole.SOURCE,
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(80.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.CONDENSER,
                condenser=CondenserParamsSI(
                    t_cond_sat_k=313.15,
                    subcooling_k=6.0,
                ),
            ),
        ),
        ProjectNodeSI(
            node_id="TEE-1",
            role=NodeRole.JUNCTION,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(280.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.JUNCTION,
                junction=JunctionParamsSI(),
            ),
        ),
        ProjectNodeSI(
            node_id="TXV-1",
            role=NodeRole.SINK,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(500.0, 100.0),
            engineering=_dx_evaporator_card_si(
                7_000.0,
                evaporator_key="EVAP-1" if set_evaporator_keys else None,
            ),
        ),
        ProjectNodeSI(
            node_id="TXV-2",
            role=NodeRole.SINK,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(500.0, 260.0),
            engineering=_dx_evaporator_card_si(
                5_500.0,
                evaporator_key="EVAP-2" if set_evaporator_keys else None,
            ),
        ),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E-LM",
            source_node_id="REC-1",
            target_node_id="TEE-1",
            length_m=12.0,
            pipe=pipe_lm,
            fittings=(InstalledFittingSI(elbow, 2),),
        ),
        ProjectEdgeSI(
            edge_id="E-L1",
            source_node_id="TEE-1",
            target_node_id="TXV-1",
            length_m=10.0,
            pipe=pipe_l1,
            fittings=(InstalledFittingSI(elbow, 2),),
            waypoints=(CanvasPoint2D(390.0, 100.0),),
        ),
        ProjectEdgeSI(
            edge_id="E-L2",
            source_node_id="TEE-1",
            target_node_id="TXV-2",
            length_m=14.0,
            pipe=pipe_l2,
            fittings=(InstalledFittingSI(elbow, 2),),
            waypoints=(CanvasPoint2D(390.0, 260.0),),
        ),
    )
    calc_config = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=root_pressure_pa,
        root_thermal=ThermalBoundarySpecSI(subcooling_k=6.0),
        leaf_flows=(
            LeafFlowBoundarySI("TXV-1", txv1_flow_kg_s, 0.5),
            LeafFlowBoundarySI("TXV-2", txv2_flow_kg_s, 0.5),
        ),
        part_load_mode=PartLoadMode.PROPORTIONAL,
        zone_min_load_fraction=0.5,
    )
    return ProjectZoneSI(
        zone_id="Z-LIQUID",
        name=f"DX Liquid Line ({fluid_name})",
        zone_type=PipelineZone.LIQUID,
        fluid_name=fluid_name,
        archetype_hint=TreeArchetype.DIVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc_config,
        engineering=_dx_zone_engineering_si(),
    )


def _build_glycol_secondary_zone(repo: CatalogRepository) -> ProjectZoneSI:
    """Build reference 30% propylene glycol diverging secondary loop zone."""
    elbow = _select_elbow_snapshot(repo)
    pipe_gm = _select_pipe_snapshot(repo, MAT_PPR, 0.040)
    pipe_g1 = _select_pipe_snapshot(repo, MAT_PPR, 0.026)
    pipe_g2 = _select_pipe_snapshot(repo, MAT_PPR, 0.026)

    nodes = (
        ProjectNodeSI(
            node_id="PUMP-1",
            role=NodeRole.SOURCE,
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(80.0, 180.0),
        ),
        ProjectNodeSI(
            node_id="TEE-1",
            role=NodeRole.JUNCTION,
            elevation_m=0.0,
            canvas_pos=CanvasPoint2D(280.0, 180.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.JUNCTION,
                junction=JunctionParamsSI(),
            ),
        ),
        ProjectNodeSI(
            node_id="COOL-1",
            role=NodeRole.SINK,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(500.0, 100.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.EVAPORATOR,
                evaporator=EvaporatorParamsSI(
                    capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
                    cooling_capacity_w=8_500.0,
                    secondary_supply_temp_k=268.15,
                    secondary_delta_t_k=5.0,
                    min_load_fraction=0.5,
                ),
            ),
        ),
        ProjectNodeSI(
            node_id="COOL-2",
            role=NodeRole.SINK,
            elevation_m=2.0,
            canvas_pos=CanvasPoint2D(500.0, 260.0),
            engineering=NodeEngineeringParamsSI(
                device_kind=NodeDeviceKind.EVAPORATOR,
                evaporator=EvaporatorParamsSI(
                    capacity_mode=EvaporatorCapacityMode.COOLING_POWER,
                    cooling_capacity_w=6_600.0,
                    secondary_supply_temp_k=268.15,
                    secondary_delta_t_k=5.0,
                    min_load_fraction=0.5,
                ),
            ),
        ),
    )
    edges = (
        ProjectEdgeSI(
            edge_id="E-GM",
            source_node_id="PUMP-1",
            target_node_id="TEE-1",
            length_m=18.0,
            pipe=pipe_gm,
            fittings=(InstalledFittingSI(elbow, 2),),
        ),
        ProjectEdgeSI(
            edge_id="E-G1",
            source_node_id="TEE-1",
            target_node_id="COOL-1",
            length_m=12.0,
            pipe=pipe_g1,
            fittings=(InstalledFittingSI(elbow, 2),),
            waypoints=(CanvasPoint2D(390.0, 100.0),),
        ),
        ProjectEdgeSI(
            edge_id="E-G2",
            source_node_id="TEE-1",
            target_node_id="COOL-2",
            length_m=15.0,
            pipe=pipe_g2,
            fittings=(InstalledFittingSI(elbow, 2),),
            waypoints=(CanvasPoint2D(390.0, 260.0),),
        ),
    )
    calc_config = ZoneCalculationConfigSI(
        pressure_mode=NetworkPressureMode.DIVERGING_KNOWN_ROOT,
        root_pressure_pa=350_000.0,
        root_thermal=ThermalBoundarySpecSI(t_k=268.15),
        leaf_flows=(
            LeafFlowBoundarySI("COOL-1", 0.45, 0.5),
            LeafFlowBoundarySI("COOL-2", 0.35, 0.5),
        ),
        part_load_mode=PartLoadMode.PROPORTIONAL,
        zone_min_load_fraction=0.5,
    )
    return ProjectZoneSI(
        zone_id="Z-GLYCOL",
        name="Glycol Secondary Loop (PG 30%)",
        zone_type=PipelineZone.SECONDARY_FLUID,
        secondary_fluid=SecondaryFluidSpecSI(
            carrier=SecondaryFluidType.PROPYLENE_GLYCOL,
            mass_fraction=0.30,
        ),
        archetype_hint=TreeArchetype.DIVERGING,
        nodes=nodes,
        edges=edges,
        calculation=calc_config,
        engineering=ZoneEngineeringParamsSI(),
    )


def list_factory_templates() -> tuple[ProjectTemplateInfo, ...]:
    """Return metadata for all built-in factory project templates."""
    return _FACTORY_TEMPLATES


def create_project_from_template_si(
    template_id: ProjectTemplateId | str,
    *,
    name: str | None = None,
    author: str = "",
    description: str | None = None,
    project_id: str | None = None,
    now_utc: str | None = None,
    repo: CatalogRepository | None = None,
) -> CoolNetProjectSI:
    """Create a fresh CoolNetProjectSI instance from a built-in factory template."""
    resolved_id = _resolve_template_id(template_id)
    info = _TEMPLATE_INFO_BY_ID[resolved_id]
    resolved_name = name if name is not None else info.title
    resolved_description = description if description is not None else info.description
    resolved_project_id = project_id if project_id is not None else uuid.uuid4().hex
    resolved_now_utc = now_utc if now_utc is not None else utc_now_iso()

    base_project = create_empty_project_si(
        name=resolved_name,
        author=author,
        description=resolved_description,
        project_id=resolved_project_id,
        now_utc=resolved_now_utc,
    )
    if resolved_id is ProjectTemplateId.EMPTY:
        return base_project

    active_repo = repo if repo is not None else CatalogRepository()
    circuits: tuple[CoupledCircuitSI, ...] = ()
    if resolved_id is ProjectTemplateId.DX_SUCTION_BRANCHED:
        zones = (_build_dx_suction_zone(active_repo),)
    elif resolved_id is ProjectTemplateId.DX_LIQUID_BRANCHED:
        zones = (_build_dx_liquid_zone(active_repo),)
    elif resolved_id is ProjectTemplateId.DX_THREE_ZONE_SYSTEM:
        zones = (
            _build_dx_suction_zone(
                active_repo,
                fluid_name="R448A",
                root_pressure_pa=395_000.0,
                evap1_flow_kg_s=0.042,
                evap2_flow_kg_s=0.033,
                set_evaporator_keys=True,
            ),
            _build_dx_discharge_zone(
                active_repo,
                fluid_name="R448A",
                root_pressure_pa=1_920_000.0,
                root_superheat_k=25.0,
                cond_flow_kg_s=0.075,
                heat_rejection_w=16_500.0,
            ),
            _build_dx_liquid_zone(
                active_repo,
                fluid_name="R448A",
                root_pressure_pa=1_880_000.0,
                txv1_flow_kg_s=0.042,
                txv2_flow_kg_s=0.033,
                set_evaporator_keys=True,
            ),
        )
        circuits = (
            CoupledCircuitSI(
                circuit_id="CIRC-DX-1",
                name="DX Coupled Circuit (R448A)",
                fluid_name="R448A",
                liquid_zone_id="Z-LIQUID",
                suction_zone_id="Z-SUCTION",
                discharge_zone_id="Z-DISCHARGE",
                evaporator_links=(
                    CircuitEvaporatorLinkSI("EVAP-1", "TXV-1", "EVAP-1"),
                    CircuitEvaporatorLinkSI("EVAP-2", "TXV-2", "EVAP-2"),
                ),
            ),
        )
    elif resolved_id is ProjectTemplateId.GLYCOL_SECONDARY_BRANCHED:
        zones = (_build_glycol_secondary_zone(active_repo),)
    else:
        raise ValueError(f"Unhandled project template_id: {resolved_id!r}.")

    return replace(base_project, zones=zones, circuits=circuits)


def export_project_as_template_si(
    project: CoolNetProjectSI,
    *,
    name: str | None = None,
    author: str = "",
    description: str | None = None,
    project_id: str | None = None,
    now_utc: str | None = None,
) -> CoolNetProjectSI:
    """Export an existing project as a clean template with fresh ID and UTC timestamps."""
    if not isinstance(project, CoolNetProjectSI):
        raise TypeError("project must be an instance of CoolNetProjectSI.")

    resolved_name = name if name is not None else project.metadata.name
    resolved_description = (
        description if description is not None else project.metadata.description
    )
    resolved_project_id = project_id if project_id is not None else uuid.uuid4().hex
    resolved_now_utc = now_utc if now_utc is not None else utc_now_iso()

    fresh_project = create_empty_project_si(
        name=resolved_name,
        author=author,
        description=resolved_description,
        project_id=resolved_project_id,
        now_utc=resolved_now_utc,
    )
    return replace(project, metadata=fresh_project.metadata)