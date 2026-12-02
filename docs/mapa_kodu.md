# Mapa kodu repozytorium CoolNet

<!-- Plik generowany automatycznie przez tools/sync_map.py. Nie edytuj ręcznie. -->

## 1. Struktura fizyczna repozytorium

- pyproject.toml
- .gitignore
- docs/llm_metrics.md
- docs/mapa_kodu.md
- docs/plan_ramowy.md
- docs/skills_snapshot.md
- docs/status.md
- docs/zeszyt_*.md: 10 plikow
- scripts/check.ps1
- scripts/llm_log.ps1
- scripts/skills_snap.ps1
- tools/sync_map.py
- src/coolnet/__init__.py
- src/coolnet/catalog/__init__.py
- src/coolnet/catalog/factory_data.py
- src/coolnet/catalog/losses.py
- src/coolnet/catalog/models.py
- src/coolnet/catalog/repository.py
- src/coolnet/cli/__init__.py
- src/coolnet/cli/__main__.py
- src/coolnet/cli/main.py
- src/coolnet/core/__init__.py
- src/coolnet/core/compliance.py
- src/coolnet/core/cycle_balance.py
- src/coolnet/core/hydraulics.py
- src/coolnet/core/network_balance.py
- src/coolnet/core/network_diagnostics.py
- src/coolnet/core/network_sizing.py
- src/coolnet/core/network_solver.py
- src/coolnet/core/network_topology.py
- src/coolnet/core/offline_tables.py
- src/coolnet/core/pipe_sizing.py
- src/coolnet/core/pipe_solver.py
- src/coolnet/core/refrigeration_diag.py
- src/coolnet/core/secondary_fluids.py
- src/coolnet/core/thermal_insulation.py
- src/coolnet/core/thermo.py
- src/coolnet/core/two_phase.py
- src/coolnet/core/units.py
- src/coolnet/core/validation.py
- src/coolnet/project/__init__.py
- src/coolnet/project/element_params.py
- src/coolnet/project/history.py
- src/coolnet/project/models.py
- src/coolnet/project/persistence.py
- src/coolnet/project/runner.py
- src/coolnet/project/templates.py
- src/coolnet/ui/__init__.py
- src/coolnet/ui/bom_opex.py
- src/coolnet/ui/calc_coordinator.py
- src/coolnet/ui/canvas_geometry.py
- src/coolnet/ui/canvas_widget.py
- src/coolnet/ui/compliance_panel.py
- src/coolnet/ui/engineering_cards.py
- src/coolnet/ui/graph_editing.py
- src/coolnet/ui/main_window.py
- src/coolnet/ui/module_panels.py
- src/coolnet/ui/quick_pipe_calc.py
- src/coolnet/ui/schematic_canvas_v2.py
- src/coolnet/ui/schematic_panels_v2.py
- src/coolnet/ui/session_controller.py
- src/coolnet/ui/underlay_geometry.py
- src/coolnet/ui/underlay_renderer.py
- src/coolnet/ui/unit_presenter.py
- src/coolnet/ui/workbench_helpers.py
- tests/: 61 plikow

## 2. Zrealizowane moduły i kontrakty techniczne

### src/coolnet/core/compliance.py
int: coolnet.catalog.models, coolnet.core.validation
class ComplianceError(ValueError)
class SafetyGroup(StrEnum): A1='A1', A2L='A2L', A2='A2', A3='A3', B1='B1', B2L='B2L', B2='B2', B3='B3'
class PedFluidGroup(StrEnum): GROUP_1='group_1', GROUP_2='group_2'
class PedPhaseState(StrEnum): GAS_OR_VAPOR_HIGH_VP='gas', LIQUID_LOW_VP='liquid'
class PedCategory(StrEnum): OUT_OF_SCOPE='out_of_scope', SEP_ART_4_3='sep_art_4_3', CAT_I='cat_I', CAT_II='cat_II', CAT_III='cat_III'
class FGasRegulationGroup(StrEnum): ANNEX_I_HFC='annex_I_hfc', ANNEX_II_HFO='annex_II_hfo', NATURAL_OR_EXEMPT='natural_or_exempt'
class AccessCategory(StrEnum): GENERAL_A='a', SUPERVISED_B='b', AUTHORIZED_C='c'
class LocationClass(StrEnum): CLASS_I='I', CLASS_II='II', CLASS_III='III', CLASS_IV='IV'
dataclass FluidComplianceSpec: canonical_token: str, display_name: str, safety_group: SafetyGroup, ped_fluid_group: PedFluidGroup, ped_phase_state: PedPhaseState, fgas_group: FGasRegulationGroup, gwp_100: float, practical_limit_kg_m3: float | None, lfl_kg_m3: float | None = None
dataclass En378ChargeCheckResult: total_charge_kg: float, room_volume_m3: float, access_category: AccessCategory, location_class: LocationClass, safety_group: SafetyGroup, max_allowed_charge_kg: float | None, utilization_ratio: float | None, is_compliant: bool, note_ascii_pl: str
dataclass FGasCheckResult: fgas_group: FGasRegulationGroup, total_charge_kg: float, gwp_100: float, co2e_tonnes: float, is_hermetic: bool, has_leak_detection: bool, requires_cro_registry: bool, leak_detection_mandatory: bool, leak_check_interval_months: int | None, note_ascii_pl: str
dataclass PedPipeCheckItem: item_id: str, pipe_label: str, dn_mm: float, ps_bar: float, ps_times_dn: float, ped_fluid_group: PedFluidGroup, ped_phase_state: PedPhaseState, category: PedCategory
dataclass SystemComplianceReport: fluid_spec: FluidComplianceSpec, en378: En378ChargeCheckResult, fgas: FGasCheckResult, ped_items: tuple[PedPipeCheckItem, ...], highest_ped_category: PedCategory, issues: tuple[ValidationIssue, ...] = ()
def get_fluid_compliance_spec(fluid_name: str) -> FluidComplianceSpec
def estimate_nominal_dn_mm(pipe: PipeSnapshotSI) -> float
def classify_ped_piping(*, ps_pa: float, dn_mm: float, ped_fluid_group: PedFluidGroup, ped_phase_state: PedPhaseState=PedPhaseState.GAS_OR_VAPOR_HIGH_VP) -> PedCategory
def evaluate_en378_charge_limit(*, fluid_spec: FluidComplianceSpec, total_charge_kg: float, room_volume_m3: float, access_category: AccessCategory=AccessCategory.GENERAL_A, location_class: LocationClass=LocationClass.CLASS_II, has_additional_safety_measures: bool=False) -> En378ChargeCheckResult
def evaluate_fgas_compliance(*, fluid_spec: FluidComplianceSpec, total_charge_kg: float, is_hermetic: bool=False, has_leak_detection: bool=False) -> FGasCheckResult
def evaluate_system_compliance(*, fluid_name: str, piping_charge_kg: float, equipment_extra_charge_kg: float=0.0, room_volume_m3: float=100.0, access_category: AccessCategory=AccessCategory.GENERAL_A, location_class: LocationClass=LocationClass.CLASS_II, is_hermetic: bool=False, has_leak_detection: bool=False, has_additional_safety_measures: bool=False, pipes: Sequence[tuple[str, PipeSnapshotSI, float | None]]=()) -> SystemComplianceReport

### src/coolnet/core/cycle_balance.py
int: coolnet.core.thermo, coolnet.core.validation
class CycleBalanceError(ValueError)
class CycleMode(StrEnum): SUBCRITICAL_DX='subcritical_dx', TRANSCRITICAL_DX='transcritical_dx', PUMPED_RECIRCULATION='pumped_recirculation'
dataclass CycleBalanceInputSI: fluid_name: str, cooling_capacity_w: float, mode: CycleMode = CycleMode.SUBCRITICAL_DX, p_evap_pa: float | None = None, t_evap_sat_k: float | None = None, evap_sat_ref: SaturationReference = SaturationReference.DEW, p_high_pa: float | None = None, t_cond_sat_k: float | None = None, cond_sat_ref: SaturationReference = SaturationReference.DEW, subcooling_k: float | None = None, t_liquid_k: float | None = None, useful_superheat_k: float = 0.0, line_superheat_k: float = 0.0, recirculation_ratio: float = 1.0
dataclass CycleBalanceResultSI: fluid: str, mode: CycleMode, cooling_capacity_w: float, p_evap_pa: float, evap_saturation: SaturationStateSI, p_high_pa: float | None, high_side_state: FluidStateSI | None, evap_inlet_state: FluidStateSI, evap_outlet_state: FluidStateSI, suction_line_end_state: FluidStateSI | None, h_evap_in_j_kg: float, h_evap_out_j_kg: float, specific_refrigeration_effect_j_kg: float, evap_inlet_quality: float, evap_outlet_quality: float | None, mass_flow_kg_s: float, evaporated_mass_flow_kg_s: float, warnings: tuple[ValidationIssue, ...] = ()
def solve_cycle_balance_si(request: CycleBalanceInputSI) -> CycleBalanceResultSI

### src/coolnet/core/hydraulics.py
int: coolnet.catalog.losses, coolnet.core.validation
RE_LAMINAR_MAX: Final[float] = 2300.0
RE_TURBULENT_MIN: Final[float] = 4000.0
COLEBROOK_TOLERANCE: Final[float] = 1e-12
COLEBROOK_MAX_ITER: Final[int] = 50
CONE_ANGLE_TRANSITION_DEG: Final[float] = 45.0
class HydraulicsError(ValueError)
class PressureChokingError(HydraulicsError)
class FlowRegime(StrEnum): REST='rest', LAMINAR='laminar', TRANSITIONAL='transitional', TURBULENT='turbulent'
dataclass KinematicsResultSI: mass_flow_kg_s: float, area_m2: float, mass_flux_kg_m2_s: float, volume_flow_m3_s: float, velocity_m_s: float, dynamic_pressure_pa: float, reynolds: float, regime: FlowRegime
dataclass AreaChangeSpecSI: inlet_diameter_m: float, outlet_diameter_m: float, cone_angle_deg: float = 180.0
dataclass ElementarySegmentResultSI: kinematics: KinematicsResultSI, friction_factor: float, zeta_fittings: float, zeta_area_changes: float, zeta_extra: float, zeta_total: float, delta_p_lin_pa: float, delta_p_loc_pa: float, delta_p_friction_pa: float, delta_p_stat_pa: float, delta_p_tot_pa: float, unit_friction_drop_pa_m: float, outlet_pressure_pa: float | None, local_losses_detail: LocalLossesResultSI, warnings: tuple[ValidationIssue, ...] = ()
def compute_kinematics_si(mass_flow_kg_s: float, inner_diameter_m: float, rho_kg_m3: float, mu_pa_s: float, area_m2: float | None=None) -> KinematicsResultSI
def friction_factor_si(reynolds: float, relative_roughness: float=0.0) -> float
def area_change_zeta_si(inlet_diameter_m: float, outlet_diameter_m: float, reference_diameter_m: float, cone_angle_deg: float=180.0) -> float
def evaluate_elementary_segment_si(*, length_m: float, inner_diameter_m: float, mass_flow_kg_s: float, rho_kg_m3: float, mu_pa_s: float, roughness_m: float=0.0, elevation_change_m: float=0.0, fittings: Sequence[InstalledFittingSI]=(), area_changes: Sequence[AreaChangeSpecSI]=(), zeta_extra: float=0.0, inlet_pressure_pa: float | None=None, min_valid_pressure_pa: float=0.0, is_compressible: bool=False) -> ElementarySegmentResultSI

### src/coolnet/core/network_balance.py
int: coolnet.core.hydraulics, coolnet.core.network_topology, coolnet.core.validation
class NetworkBalanceError(ValueError)
  def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None
class PartLoadMode(StrEnum): PROPORTIONAL='proportional', SMALLEST_SINGLE_DEVICE='smallest_single_device'
dataclass LeafFlowBoundarySI: node_id: str, nominal_mass_flow_kg_s: float, min_load_fraction: float = 1.0, inlet_enthalpy_j_kg: float | None = None
dataclass NetworkBalanceInputSI: network: ValidatedZoneNetworkSI, leaf_boundaries: tuple[LeafFlowBoundarySI, ...], root_enthalpy_j_kg: float | None = None, root_check_mass_flow_kg_s: float | None = None, part_load_mode: PartLoadMode = PartLoadMode.PROPORTIONAL, zone_min_load_fraction: float = 1.0, auto_node_area_changes: bool = True
dataclass BalancedNodeSI: node_id: str, role: NodeRole, nominal_mass_flow_kg_s: float, min_mass_flow_kg_s: float, enthalpy_j_kg: float, is_active: bool
dataclass BalancedEdgeSI: edge_id: str, source_node_id: str, target_node_id: str, nominal_mass_flow_kg_s: float, min_mass_flow_kg_s: float, effective_min_load_fraction: float, is_active: bool, inlet_enthalpy_j_kg: float, outlet_enthalpy_j_kg: float, effective_area_changes: tuple[AreaChangeSpecSI, ...]
dataclass NetworkBalanceResultSI: archetype: TreeArchetype, part_load_mode: PartLoadMode, total_nominal_mass_flow_kg_s: float, total_min_mass_flow_kg_s: float, is_idle: bool, nodes: tuple[BalancedNodeSI, ...], edges: tuple[BalancedEdgeSI, ...], warnings: tuple[ValidationIssue, ...] = ()
  def get_node(self, node_id: str) -> BalancedNodeSI
  def get_edge(self, edge_id: str) -> BalancedEdgeSI
def solve_network_balance_si(request: NetworkBalanceInputSI) -> NetworkBalanceResultSI

### src/coolnet/core/network_diagnostics.py
int: coolnet.catalog.models, coolnet.core.network_solver, coolnet.core.network_topology, coolnet.core.refrigeration_diag, coolnet.core.thermo, coolnet.core.validation
PATH_DP_TIE_TOL_PA: Final[float] = 0.1
class NetworkDiagnosticsError(ValueError)
dataclass PathSummarySI: leaf_node_id: str, is_active: bool, node_ids: tuple[str, ...], edge_ids: tuple[str, ...], total_length_m: float, total_elevation_change_m: float, p_start_pa: float, p_end_pa: float, delta_p_friction_pa: float, delta_p_tot_pa: float, pressure_reserve_pa: float | None, delta_t_sat_tot_k: float | None, delta_t_sat_friction_k: float | None, outlet_subcooling_k: float | None
dataclass EdgeDiagnosticsSummarySI: edge_id: str, is_active: bool, internal_volume_m3: float, mean_density_kg_m3: float, fluid_charge_kg: float, max_operating_pressure_pa: float, is_pressure_rating_ok: bool, segment_diagnostics: SegmentDiagnosticsResultSI | None, is_edge_ok: bool, issues: tuple[ValidationIssue, ...]
dataclass ZoneNetworkDiagnosticsResultSI: zone: PipelineZone, archetype: TreeArchetype, pressure_mode: NetworkPressureMode, criteria: ZoneDesignCriteriaSI, zone_max_delta_t_sat_k: float | None, paths: tuple[PathSummarySI, ...], critical_path: PathSummarySI, min_subcooling_leaf_id: str | None, min_subcooling_out_k: float | None, edge_summaries: tuple[EdgeDiagnosticsSummarySI, ...], total_internal_volume_m3: float, total_fluid_charge_kg: float, is_zone_delta_t_sat_ok: bool, is_all_ok: bool, issues: tuple[ValidationIssue, ...]
  def get_path(self, leaf_node_id: str) -> PathSummarySI
  def get_edge_summary(self, edge_id: str) -> EdgeDiagnosticsSummarySI
def evaluate_zone_network_diagnostics_si(*, network: ValidatedZoneNetworkSI, solution: ZoneNetworkSolverResultSI, criteria: ZoneDesignCriteriaSI | None=None, zone_max_delta_t_sat_k: float | None=None) -> ZoneNetworkDiagnosticsResultSI

### src/coolnet/core/network_sizing.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.network_balance, coolnet.core.network_diagnostics, coolnet.core.network_solver, coolnet.core.network_topology, coolnet.core.pipe_sizing, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.core.validation
DEFAULT_SIZING_MAX_ITER: Final[int] = 60
DEFAULT_SECONDARY_DP_BUDGET_PA: Final[float] = 50000.0
class NetworkSizingError(ValueError)
class EdgeSizingStatus(StrEnum): SINGLE_SELECTED='single_selected', DOUBLE_RISER='double_riser', LOCKED='locked', SKIPPED_INACTIVE='skipped_inactive', NO_SUITABLE_PIPE='no_suitable_pipe'
class NetworkSizingStatus(StrEnum): OPTIMAL='optimal', PARTIAL_LOCKED_LIMIT='partial_locked_limit', BUDGET_UNACHIEVABLE='budget_unachievable', IDLE_NETWORK='idle_network'
dataclass DoubleRiserEdgePlanSI: edge_id: str, recommendation: DoubleRiserRecommendationSI
dataclass EdgeSizingSummarySI: edge_id: str, status: EdgeSizingStatus, initial_pipe: PipeSnapshotSI, selected_pipe: PipeSnapshotSI, was_modified: bool, allocated_unit_dp_pa_m: float | None, final_delta_p_friction_pa: float, final_velocity_max_m_s: float | None, double_riser: DoubleRiserRecommendationSI | None = None, issues: tuple[ValidationIssue, ...] = ()
dataclass NetworkSizingInputSI: solver_input: ZoneNetworkSolverInputSI, candidates: tuple[PipeSnapshotSI, ...], locked_edge_ids: tuple[str, ...] = (), criteria: ZoneDesignCriteriaSI | None = None, max_delta_t_sat_budget_k: float | None = None, max_delta_p_budget_pa: float | None = None, design_pressure_pa: float | None = None, allow_double_riser: bool = True, max_global_iterations: int = DEFAULT_SIZING_MAX_ITER
dataclass NetworkSizingResultSI: status: NetworkSizingStatus, sized_solver_input: ZoneNetworkSolverInputSI, solution: ZoneNetworkSolverResultSI, diagnostics: ZoneNetworkDiagnosticsResultSI, criteria: ZoneDesignCriteriaSI, target_delta_t_sat_k: float | None, target_delta_p_pa: float, achieved_critical_delta_t_sat_k: float | None, achieved_critical_delta_p_pa: float, is_budget_met: bool, global_iterations: int, edge_summaries: tuple[EdgeSizingSummarySI, ...], double_risers: tuple[DoubleRiserEdgePlanSI, ...], unfeasible_edge_ids: tuple[str, ...], issues: tuple[ValidationIssue, ...] = ()
  def get_edge_summary(self, edge_id: str) -> EdgeSizingSummarySI
  def pipe_by_edge_id(self) -> dict[str, PipeSnapshotSI]
def compute_pressure_drop_budget_from_delta_t_sat_si(fluid_name: str, p_ref_pa: float, delta_t_sat_k: float, *, sat_reference: SaturationReference=SaturationReference.DEW) -> float
def size_zone_network_si(request: NetworkSizingInputSI) -> NetworkSizingResultSI

### src/coolnet/core/network_solver.py
int: coolnet.core.hydraulics, coolnet.core.network_balance, coolnet.core.network_topology, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.core.two_phase, coolnet.core.validation
DEFAULT_NETWORK_PRESSURE_TOL_PA: Final[float] = 1.0
DEFAULT_NETWORK_ENTHALPY_TOL_J_KG: Final[float] = 1.0
DEFAULT_NETWORK_MAX_ITER: Final[int] = 50
TWO_PHASE_BACKWARD_TOL_PA: Final[float] = 0.1
TWO_PHASE_BACKWARD_MAX_ITER: Final[int] = 40
class NetworkSolverError(ValueError)
class NetworkConvergenceError(NetworkSolverError)
class NetworkInfeasibleBoundaryError(NetworkSolverError)
class NetworkPressureMode(StrEnum): DIVERGING_KNOWN_ROOT='diverging_known_root', DIVERGING_MIN_LEAF_PRESSURES='diverging_min_leaf_pressures', CONVERGING_KNOWN_ROOT='converging_known_root', CONVERGING_MAX_LEAF_PRESSURES='converging_max_leaf_pressures'
dataclass ThermalBoundarySpecSI: t_k: float | None = None, enthalpy_j_kg: float | None = None, superheat_k: float | None = None, subcooling_k: float | None = None, quality: float | None = None
dataclass LeafThermalBoundarySI: node_id: str, thermal: ThermalBoundarySpecSI
dataclass LeafPressureLimitSI: node_id: str, pressure_pa: float
dataclass ZoneNetworkSolverInputSI: network: ValidatedZoneNetworkSI, pressure_mode: NetworkPressureMode, leaf_flows: tuple[LeafFlowBoundarySI, ...], root_pressure_pa: float | None = None, root_thermal: ThermalBoundarySpecSI | None = None, leaf_thermal_specs: tuple[LeafThermalBoundarySI, ...] = (), leaf_pressure_limits: tuple[LeafPressureLimitSI, ...] = (), root_check_mass_flow_kg_s: float | None = None, part_load_mode: PartLoadMode = PartLoadMode.PROPORTIONAL, zone_min_load_fraction: float = 1.0, auto_node_area_changes: bool = True, pressure_tol_pa: float = DEFAULT_NETWORK_PRESSURE_TOL_PA, enthalpy_tol_j_kg: float = DEFAULT_NETWORK_ENTHALPY_TOL_J_KG, max_iterations: int = DEFAULT_NETWORK_MAX_ITER
dataclass SolvedNetworkNodeSI: node_id: str, role: NodeRole, elevation_m: float, p_abs_pa: float, t_k: float, rho_kg_m3: float, h_j_kg: float, phase: PhaseRegion | None, nominal_mass_flow_kg_s: float, is_active: bool, pressure_reserve_pa: float | None = None
dataclass SolvedNetworkEdgeSI: edge_id: str, source_node_id: str, target_node_id: str, nominal_mass_flow_kg_s: float, min_mass_flow_kg_s: float, effective_min_load_fraction: float, is_active: bool, delta_p_lin_pa: float, delta_p_loc_pa: float, delta_p_friction_pa: float, delta_p_stat_pa: float, delta_p_acc_pa: float, delta_p_tot_pa: float, single_phase_result: PipeSegmentRunResultSI | None = None, two_phase_result: TwoPhasePipeResultSI | None = None, warnings: tuple[ValidationIssue, ...] = ()
dataclass ZoneNetworkSolverResultSI: zone: PipelineZone, archetype: TreeArchetype, pressure_mode: NetworkPressureMode, root_node_id: str, root_pressure_pa: float, iterations: int, max_pressure_residual_pa: float, balance: NetworkBalanceResultSI, nodes: tuple[SolvedNetworkNodeSI, ...], edges: tuple[SolvedNetworkEdgeSI, ...], warnings: tuple[ValidationIssue, ...] = ()
  def get_node(self, node_id: str) -> SolvedNetworkNodeSI
  def get_edge(self, edge_id: str) -> SolvedNetworkEdgeSI
def solve_zone_network_si(request: ZoneNetworkSolverInputSI) -> ZoneNetworkSolverResultSI

### src/coolnet/core/network_topology.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.validation
ext: networkx
ELEVATION_CONSISTENCY_TOL_M: Final[float] = 0.0001
class NetworkTopologyError(ValueError)
  def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None
class TreeArchetype(StrEnum): DIVERGING='diverging', CONVERGING='converging'
class NodeRole(StrEnum): SOURCE='source', SINK='sink', THROUGH='through', JUNCTION='junction'
dataclass NetworkNodeInputSI: node_id: str, role: NodeRole, label: str = '', elevation_m: float | None = None
dataclass NetworkEdgeInputSI: edge_id: str, source_node_id: str, target_node_id: str, pipe: PipeSnapshotSI, length_m: float, elevation_change_m: float | None = None, fittings: tuple[InstalledFittingSI, ...] = (), area_changes: tuple[AreaChangeSpecSI, ...] = (), zeta_extra: float = 0.0, ambient_heat_w: float = 0.0
dataclass ZoneNetworkInputSI: zone: PipelineZone, nodes: tuple[NetworkNodeInputSI, ...], edges: tuple[NetworkEdgeInputSI, ...], fluid_name: str | None = None, secondary_fluid: SecondaryFluidSpecSI | None = None, archetype_hint: TreeArchetype | None = None
dataclass ValidatedNetworkNodeSI: node_id: str, role: NodeRole, label: str, elevation_m: float, in_degree: int, out_degree: int, is_root: bool, is_leaf: bool
dataclass ValidatedNetworkEdgeSI: edge_id: str, source_node_id: str, target_node_id: str, pipe: PipeSnapshotSI, length_m: float, elevation_change_m: float, fittings: tuple[InstalledFittingSI, ...], area_changes: tuple[AreaChangeSpecSI, ...], zeta_extra: float, ambient_heat_w: float
dataclass RootToLeafPathSI: leaf_node_id: str, node_ids: tuple[str, ...], edge_ids: tuple[str, ...], total_length_m: float, total_elevation_change_m: float
dataclass ValidatedZoneNetworkSI: zone: PipelineZone, archetype: TreeArchetype, fluid_name: str | None, secondary_fluid: SecondaryFluidSpecSI | None, root_node_id: str, leaf_node_ids: tuple[str, ...], topological_node_order: tuple[str, ...], topological_edge_order: tuple[str, ...], nodes: tuple[ValidatedNetworkNodeSI, ...], edges: tuple[ValidatedNetworkEdgeSI, ...], paths: tuple[RootToLeafPathSI, ...], warnings: tuple[ValidationIssue, ...] = ()
  def get_node(self, node_id: str) -> ValidatedNetworkNodeSI
  def get_edge(self, edge_id: str) -> ValidatedNetworkEdgeSI
  def incoming_edges(self, node_id: str) -> tuple[ValidatedNetworkEdgeSI, ...]
  def outgoing_edges(self, node_id: str) -> tuple[ValidatedNetworkEdgeSI, ...]
def validate_zone_network_si(network: ZoneNetworkInputSI) -> ValidatedZoneNetworkSI

### src/coolnet/core/offline_tables.py
int: coolnet.core.thermo, coolnet.core.validation
SATURATION_GUARD_K: Final[float] = 0.02
ZEOTROPIC_GLIDE_THRESHOLD_K: Final[float] = 0.05
class OfflineTableError(ValueError)
dataclass SaturationTable1DSI: p_pa: tuple[float, ...], t_bubble_k: tuple[float, ...], t_dew_k: tuple[float, ...], rho_liq_kg_m3: tuple[float, ...], rho_vap_kg_m3: tuple[float, ...], mu_liq_pa_s: tuple[float, ...], mu_vap_pa_s: tuple[float, ...], h_liq_j_kg: tuple[float, ...], h_vap_j_kg: tuple[float, ...], surface_tension_n_m: tuple[float, ...] | None = None
dataclass SinglePhaseGrid2DSI: p_pa: tuple[float, ...], delta_t_k: tuple[float, ...], rho_kg_m3: tuple[tuple[float, ...], ...], mu_pa_s: tuple[tuple[float, ...], ...], h_j_kg: tuple[tuple[float, ...], ...], s_j_kg_k: tuple[tuple[float, ...], ...]
dataclass OfflineFluidTableSI: fluid: str, saturation: SaturationTable1DSI, subcooled_liquid: SinglePhaseGrid2DSI, superheated_vapor: SinglePhaseGrid2DSI
def validate_offline_table_si(table: OfflineFluidTableSI) -> None
def offline_saturation_from_pressure_si(table: OfflineFluidTableSI, p_abs_pa: float) -> SaturationStateSI
def offline_saturation_from_temperature_si(table: OfflineFluidTableSI, t_sat_k: float, reference: SaturationReference=SaturationReference.DEW) -> SaturationStateSI
def offline_state_from_p_subcooling_si(table: OfflineFluidTableSI, p_abs_pa: float, subcooling_k: float) -> FluidStateSI
def offline_state_from_p_superheat_si(table: OfflineFluidTableSI, p_abs_pa: float, superheat_k: float) -> FluidStateSI
def offline_state_from_pt_si(table: OfflineFluidTableSI, p_abs_pa: float, t_k: float, expected_phase: ExpectedPhase | None=None) -> FluidStateSI
def offline_table_to_dict(table: OfflineFluidTableSI) -> dict[str, Any]
def offline_table_from_dict(payload: Mapping[str, Any]) -> OfflineFluidTableSI

### src/coolnet/core/pipe_sizing.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.validation
DOUBLE_RISER_DP_TOL_PA: Final[float] = 5.0
DOUBLE_RISER_PHI_TOL: Final[float] = 1e-05
DOUBLE_RISER_MAX_ITER: Final[int] = 40
class PipeSizingError(ValueError)
class SizingStatus(StrEnum): SINGLE_PIPE_SELECTED='single_pipe_selected', DOUBLE_RISER_RECOMMENDED='double_riser_recommended', NO_SUITABLE_PIPE='no_suitable_pipe'
dataclass PipeSizingInputSI: candidates: tuple[PipeSnapshotSI, ...], zone: PipelineZone, length_m: float, mass_flow_nominal_kg_s: float, boundary: BoundaryStateInputSI, direction: CalculationDirection = CalculationDirection.FORWARD, fluid_name: str | None = None, secondary_fluid: SecondaryFluidSpecSI | None = None, elevation_change_m: float = 0.0, fittings: tuple[InstalledFittingSI, ...] = (), area_changes: tuple[AreaChangeSpecSI, ...] = (), zeta_extra: float = 0.0, min_load_fraction: float = 1.0, design_pressure_pa: float | None = None, criteria: ZoneDesignCriteriaSI | None = None, max_delta_p_friction_pa: float | None = None, max_unit_friction_drop_pa_m: float | None = None, allow_double_riser: bool = True
dataclass PipeCandidateEvaluationSI: pipe: PipeSnapshotSI, is_feasible: bool, is_feasible_at_nominal_only: bool, run_result: PipeSegmentRunResultSI | None, diagnostics: SegmentDiagnosticsResultSI | None, rejection_reasons: tuple[str, ...] = ()
dataclass DoubleRiserRecommendationSI: small_riser: PipeSnapshotSI, auxiliary_riser: PipeSnapshotSI, small_riser_part_load_result: PipeSegmentRunResultSI, small_riser_part_load_diagnostics: SegmentDiagnosticsResultSI, small_riser_nominal_result: PipeSegmentRunResultSI, small_riser_nominal_diagnostics: SegmentDiagnosticsResultSI, auxiliary_riser_nominal_result: PipeSegmentRunResultSI, auxiliary_riser_nominal_diagnostics: SegmentDiagnosticsResultSI, small_riser_mass_flow_nominal_kg_s: float, auxiliary_riser_mass_flow_nominal_kg_s: float, nominal_pressure_drop_pa: float
dataclass PipeSizingResultSI: status: SizingStatus, zone: PipelineZone, criteria: ZoneDesignCriteriaSI, selected_pipe: PipeSnapshotSI | None, selected_evaluation: PipeCandidateEvaluationSI | None, double_riser: DoubleRiserRecommendationSI | None, evaluations: tuple[PipeCandidateEvaluationSI, ...], issues: tuple[ValidationIssue, ...] = ()
def solve_parallel_riser_split_si(*, small_riser: PipeSnapshotSI, auxiliary_riser: PipeSnapshotSI, request: PipeSizingInputSI) -> tuple[PipeSegmentRunResultSI, PipeSegmentRunResultSI]
def select_pipe_from_series_si(request: PipeSizingInputSI) -> PipeSizingResultSI

### src/coolnet/core/pipe_solver.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.core.validation
ext: CoolProp
DISCRETIZATION_REL_DP_THRESHOLD: Final[float] = 0.02
DISCRETIZATION_STEP_REL_DP: Final[float] = 0.01
MIN_GAS_SEGMENTS: Final[int] = 5
MAX_GAS_SEGMENTS: Final[int] = 100
MACH_CHOKING_LIMIT: Final[float] = 0.8
SECANT_PRESSURE_TOL_PA: Final[float] = 0.1
SECANT_MAX_ITER: Final[int] = 40
FLASH_GAS_ENTHALPY_TOL_J_KG: Final[float] = 0.01
class PipeSolverError(HydraulicsError)
class FlashGasError(PipeSolverError)
class AcousticChokingError(PipeSolverError)
class CalculationDirection(StrEnum): FORWARD='forward', BACKWARD='backward'
dataclass SecondaryFluidSpecSI: carrier: SecondaryFluidType | str, mass_fraction: float = 0.0
dataclass BoundaryStateInputSI: p_abs_pa: float, t_k: float | None = None, enthalpy_j_kg: float | None = None, superheat_k: float | None = None, subcooling_k: float | None = None
dataclass EndpointStateSI: p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float, h_j_kg: float, phase: PhaseRegion | None, velocity_m_s: float, reynolds: float, regime: FlowRegime, mach_number: float | None
dataclass PipeSegmentRunInputSI: pipe: PipeSnapshotSI, length_m: float, mass_flow_kg_s: float, boundary: BoundaryStateInputSI, direction: CalculationDirection = CalculationDirection.FORWARD, fluid_name: str | None = None, secondary_fluid: SecondaryFluidSpecSI | None = None, elevation_change_m: float = 0.0, fittings: tuple[InstalledFittingSI, ...] = (), area_changes: tuple[AreaChangeSpecSI, ...] = (), zeta_extra: float = 0.0
dataclass PipeSegmentRunResultSI: fluid_label: str, is_compressible: bool, direction: CalculationDirection, num_segments: int, mass_flow_kg_s: float, inlet: EndpointStateSI, outlet: EndpointStateSI, v_max_m_s: float, mach_max: float | None, friction_factor_mean: float, zeta_total: float, delta_p_lin_pa: float, delta_p_loc_pa: float, delta_p_friction_pa: float, delta_p_stat_pa: float, delta_p_acc_pa: float, delta_p_tot_pa: float, unit_friction_drop_pa_m: float, warnings: tuple[ValidationIssue, ...] = ()
def compute_speed_of_sound_si(canonical_fluid: str, p_abs_pa: float, t_k: float, s_j_kg_k: float, rho_kg_m3: float, phase: PhaseRegion) -> float
def solve_pipe_segment_si(run: PipeSegmentRunInputSI) -> PipeSegmentRunResultSI

### src/coolnet/core/refrigeration_diag.py
int: coolnet.core.pipe_solver, coolnet.core.thermo, coolnet.core.validation
DEFAULT_OIL_DENSITY_KG_M3: Final[float] = 950.0
RISER_SLOPE_THRESHOLD: Final[float] = 0.02
WALLIS_JG_STAR_RISER: Final[float] = 0.8
WALLIS_JG_STAR_HORIZONTAL: Final[float] = 0.5
MIN_OIL_VELOCITY_FLOOR_M_S: Final[float] = 1.0
DEFAULT_MIN_SUBCOOLING_K: Final[float] = 2.0
FLASH_PRESSURE_TOL_PA: Final[float] = 0.1
FLASH_PRESSURE_MAX_ITER: Final[int] = 60
class RefrigerationDiagError(ValueError)
class PipelineZone(StrEnum): SUCTION='suction', DISCHARGE='discharge', LIQUID='liquid', CONDENSATE_DRAIN='condensate_drain', TWO_PHASE='two_phase', SECONDARY_FLUID='secondary_fluid'
class PipeOrientation(StrEnum): RISER='riser', HORIZONTAL_OR_DOWN='horizontal_or_down'
dataclass ZoneDesignCriteriaSI: zone: PipelineZone, max_delta_t_sat_k: float | None, min_subcooling_k: float | None, max_velocity_m_s: float, check_oil_return: bool, oil_density_kg_m3: float = DEFAULT_OIL_DENSITY_KG_M3, wallis_jg_riser: float = WALLIS_JG_STAR_RISER, wallis_jg_horizontal: float = WALLIS_JG_STAR_HORIZONTAL, min_oil_velocity_floor_m_s: float = MIN_OIL_VELOCITY_FLOOR_M_S, sat_reference: SaturationReference | None = None
dataclass SaturationDropResultSI: fluid: str | None, sat_reference: SaturationReference | None, t_sat_in_k: float | None, t_sat_out_k: float | None, delta_t_sat_tot_k: float | None, delta_t_sat_friction_k: float | None, subcooling_in_k: float | None, subcooling_out_k: float | None, p_flash_pa: float | None, flash_pressure_margin_pa: float | None, missing_subcooling_k: float | None, has_flash_gas: bool, is_delta_t_sat_ok: bool, is_subcooling_ok: bool, issues: tuple[ValidationIssue, ...] = ()
dataclass VelocityOilResultSI: orientation: PipeOrientation, v_min_nominal_m_s: float, v_max_nominal_m_s: float, v_min_part_load_m_s: float, v_max_limit_m_s: float, is_max_velocity_ok: bool, oil_return_checked: bool, v_min_oil_m_s: float | None, wallis_jg_star_nominal: float | None, wallis_jg_star_part_load: float | None, is_oil_return_nominal_ok: bool, is_oil_return_part_load_ok: bool, issues: tuple[ValidationIssue, ...] = ()
dataclass SegmentDiagnosticsResultSI: zone: PipelineZone, criteria: ZoneDesignCriteriaSI, saturation_diag: SaturationDropResultSI, velocity_oil_diag: VelocityOilResultSI, is_all_ok: bool, issues: tuple[ValidationIssue, ...] = ()
def default_zone_criteria_si(zone: PipelineZone, fluid_name: str | None=None) -> ZoneDesignCriteriaSI
def classify_pipe_orientation(length_m: float, elevation_change_m: float) -> PipeOrientation
def compute_flash_pressure_si(fluid_name: str, enthalpy_j_kg: float) -> float
def evaluate_saturation_and_subcooling_si(*, fluid_name: str | None, zone: PipelineZone, p_in_pa: float, p_out_pa: float, delta_p_friction_pa: float, enthalpy_j_kg: float | None=None, criteria: ZoneDesignCriteriaSI | None=None) -> SaturationDropResultSI
def evaluate_velocity_and_oil_return_si(*, zone: PipelineZone, inner_diameter_m: float, length_m: float, elevation_change_m: float, rho_kg_m3: float, v_min_nominal_m_s: float, v_max_nominal_m_s: float, fluid_name: str | None=None, min_load_fraction: float=1.0, mass_flow_kg_s: float | None=None, criteria: ZoneDesignCriteriaSI | None=None) -> VelocityOilResultSI
def evaluate_pipe_segment_diagnostics_si(*, result: PipeSegmentRunResultSI, zone: PipelineZone, inner_diameter_m: float, length_m: float, elevation_change_m: float=0.0, fluid_name: str | None=None, min_load_fraction: float=1.0, criteria: ZoneDesignCriteriaSI | None=None) -> SegmentDiagnosticsResultSI

### src/coolnet/core/secondary_fluids.py
int: coolnet.core.validation
ext: CoolProp
GLYCOL_MASS_FRACTION_MAX: Final[float] = 0.6
FREEZE_MARGIN_WARN_K: Final[float] = 5.0
WATER_FREEZE_TEMP_K: Final[float] = 273.15
WATER_CRIT_PRESSURE_PA: Final[float] = 22064000.0
MOLAR_MASS_WATER_KG_MOL: Final[float] = 0.01801528
MOLAR_MASS_MEG_KG_MOL: Final[float] = 0.062068
MOLAR_MASS_MPG_KG_MOL: Final[float] = 0.076095
RHO_WATER_20C_KG_M3: Final[float] = 998.21
RHO_MEG_20C_KG_M3: Final[float] = 1113.2
RHO_MPG_20C_KG_M3: Final[float] = 1036.2
class SecondaryFluidError(ValueError)
class SecondaryFluidType(StrEnum): WATER='water', ETHYLENE_GLYCOL='MEG', PROPYLENE_GLYCOL='MPG'
dataclass SecondaryFluidStateSI: carrier: SecondaryFluidType, mass_fraction: float, p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float, cp_j_kg_k: float, h_j_kg: float, t_freeze_k: float, freeze_margin_k: float, t_boil_k: float | None, warnings: tuple[str, ...] = ()
def resolve_secondary_fluid_type(carrier: SecondaryFluidType | str) -> SecondaryFluidType
def glycol_volume_to_mass_fraction(carrier: SecondaryFluidType | str, volume_fraction: float) -> float
def clear_secondary_fluid_cache() -> None
def secondary_fluid_state_si(carrier: SecondaryFluidType | str, p_abs_pa: float, t_k: float, mass_fraction: float=0.0) -> SecondaryFluidStateSI
def mass_flow_from_heat_power_si(heat_power_w: float, cp_j_kg_k: float, temp_delta_k: float) -> float

### src/coolnet/core/thermal_insulation.py
int: coolnet.core.validation
STANDARD_INSULATION_THICKNESSES_M: Final[tuple[float, ...]] = (0.009, 0.013, 0.019, 0.025, 0.032, 0.04, 0.05)
DEFAULT_ELASTOMERIC_LAMBDA_W_M_K: Final[float] = 0.036
DEFAULT_DEW_MARGIN_K: Final[float] = 0.5
AMBIENT_TEMP_MIN_K: Final[float] = 228.15
AMBIENT_TEMP_MAX_K: Final[float] = 333.15
MAGNUS_A: Final[float] = 17.625
MAGNUS_B_C: Final[float] = 243.04
class ThermalInsulationError(ValueError)
dataclass InsulationMaterialPresetSI: preset_id: str, name_ascii_pl: str, thermal_conductivity_w_m_k: float, min_temp_k: float, max_temp_k: float
dataclass PipeInsulationInputSI: outer_diameter_m: float, length_m: float, fluid_temp_k: float, ambient_temp_k: float = 298.15, relative_humidity: float = 0.6, thickness_m: float = 0.0, conductivity_w_m_k: float = DEFAULT_ELASTOMERIC_LAMBDA_W_M_K, air_velocity_m_s: float = 0.0, h_ext_override_w_m2_k: float | None = None, inner_diameter_m: float | None = None, pipe_wall_conductivity_w_m_k: float | None = None, dew_point_margin_k: float = DEFAULT_DEW_MARGIN_K
dataclass PipeInsulationResultSI: insulated_outer_diameter_m: float, h_ext_w_m2_k: float, r_wall_m_k_w: float, r_insulation_m_k_w: float, r_ext_m_k_w: float, r_total_m_k_w: float, linear_heat_flux_w_m: float, ambient_heat_w: float, surface_temp_k: float, dew_point_temp_k: float, dew_point_margin_actual_k: float, is_condensing: bool, is_dew_margin_ok: bool, warnings: tuple[ValidationIssue, ...] = ()
def get_insulation_presets_si() -> tuple[InsulationMaterialPresetSI, ...]
def compute_dew_point_temp_si(ambient_temp_k: float, relative_humidity: float) -> float
def compute_external_convection_h_si(air_velocity_m_s: float) -> float
def evaluate_pipe_insulation_si(spec: PipeInsulationInputSI) -> PipeInsulationResultSI
def select_min_anti_sweat_thickness_si(spec: PipeInsulationInputSI, candidates_m: Sequence[float]=STANDARD_INSULATION_THICKNESSES_M) -> tuple[float | None, PipeInsulationResultSI]

### src/coolnet/core/thermo.py
int: coolnet.core.validation
ext: CoolProp
class ThermoError(ValueError)
class SaturationReference(StrEnum): DEW='dew', BUBBLE='bubble', MIDPOINT='midpoint'
class PhaseRegion(StrEnum): SUBCOOLED_LIQUID='subcooled_liquid', SATURATED_LIQUID='saturated_liquid', TWO_PHASE='two_phase', SATURATED_VAPOR='saturated_vapor', SUPERHEATED_VAPOR='superheated_vapor', SUPERCRITICAL='supercritical'
class ExpectedPhase(StrEnum): LIQUID='liquid', VAPOR='vapor'
dataclass FluidMetadata: input_name: str, canonical_name: str, molar_mass_kg_mol: float, t_crit_k: float, p_crit_pa: float, t_min_k: float, t_max_k: float, p_max_pa: float, is_zeotropic: bool, glide_test_k: float, has_viscosity: bool
dataclass SaturationStateSI: fluid: str, p_sat_pa: float, t_bubble_k: float, t_dew_k: float, glide_k: float, rho_liq_kg_m3: float, rho_vap_kg_m3: float, mu_liq_pa_s: float | None, mu_vap_pa_s: float | None, h_liq_j_kg: float, h_vap_j_kg: float, h_vap_latent_j_kg: float, surface_tension_n_m: float | None, is_supercritical: bool = False
dataclass FluidStateSI: fluid: str, p_abs_pa: float, t_k: float, rho_kg_m3: float, mu_pa_s: float | None, h_j_kg: float, s_j_kg_k: float, quality: float | None, phase: PhaseRegion, warnings: tuple[str, ...] = ()
def clear_thermo_cache() -> None
def resolve_fluid(fluid_name: str) -> FluidMetadata
def saturation_from_pressure_si(fluid_name: str, p_abs_pa: float) -> SaturationStateSI
def saturation_from_temperature_si(fluid_name: str, t_sat_k: float, reference: SaturationReference=SaturationReference.DEW) -> SaturationStateSI
def state_from_pt_si(fluid_name: str, p_abs_pa: float, t_k: float, expected_phase: ExpectedPhase | None=None) -> FluidStateSI
def state_from_p_superheat_si(fluid_name: str, p_abs_pa: float, superheat_k: float) -> FluidStateSI
def state_from_p_subcooling_si(fluid_name: str, p_abs_pa: float, subcooling_k: float) -> FluidStateSI
def state_from_ph_si(fluid_name: str, p_abs_pa: float, enthalpy_j_kg: float) -> FluidStateSI

### src/coolnet/core/two_phase.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.thermo, coolnet.core.validation
TWO_PHASE_DISCRETIZATION_REL_DP: Final[float] = 0.02
TWO_PHASE_STEP_REL_DP: Final[float] = 0.01
TWO_PHASE_MIN_SEGMENTS: Final[int] = 5
TWO_PHASE_MAX_SEGMENTS: Final[int] = 100
TWO_PHASE_CHOKING_ACC_RATIO: Final[float] = 0.8
TWO_PHASE_SUBSTEP_TOL_PA: Final[float] = 0.1
TWO_PHASE_SUBSTEP_MAX_ITER: Final[int] = 12
class TwoPhaseError(HydraulicsError)
class TwoPhaseChokingError(TwoPhaseError)
class TwoPhaseEvolutionMode(StrEnum): ISENTHALPIC='isenthalpic', CONSTANT_QUALITY='constant_quality'
dataclass VoidFractionResultSI: quality: float, void_fraction: float, rho_slip_kg_m3: float, rho_hom_kg_m3: float, v_mom_m3_kg: float, used_homogeneous_fallback: bool
dataclass TwoPhaseEndpointStateSI: p_abs_pa: float, t_k: float, t_bubble_k: float, t_dew_k: float, quality: float, h_j_kg: float, void_fraction: float, rho_slip_kg_m3: float, rho_hom_kg_m3: float, v_mom_m3_kg: float, v_hom_m_s: float, v_liq_m_s: float, v_vap_m_s: float
dataclass TwoPhasePipeInputSI: fluid_name: str, pipe: PipeSnapshotSI, length_m: float, mass_flow_kg_s: float, p_in_pa: float, quality_in: float | None = None, enthalpy_in_j_kg: float | None = None, evolution_mode: TwoPhaseEvolutionMode = TwoPhaseEvolutionMode.ISENTHALPIC, elevation_change_m: float = 0.0, fittings: tuple[InstalledFittingSI, ...] = (), area_changes: tuple[AreaChangeSpecSI, ...] = (), zeta_extra: float = 0.0
dataclass TwoPhasePipeResultSI: fluid: str, evolution_mode: TwoPhaseEvolutionMode, num_segments: int, mass_flow_kg_s: float, mass_flux_kg_m2_s: float, inlet: TwoPhaseEndpointStateSI, outlet: TwoPhaseEndpointStateSI, delta_p_lin_pa: float, delta_p_loc_pa: float, delta_p_friction_pa: float, delta_p_stat_pa: float, delta_p_acc_pa: float, delta_p_tot_pa: float, unit_friction_drop_pa_m: float, delta_t_sat_dew_k: float, warnings: tuple[ValidationIssue, ...] = ()
def compute_void_fraction_si(*, quality: float, mass_flux_kg_m2_s: float, rho_liq_kg_m3: float, rho_vap_kg_m3: float, surface_tension_n_m: float | None) -> VoidFractionResultSI
def compute_msh_friction_gradient_si(*, quality: float, mass_flux_kg_m2_s: float, inner_diameter_m: float, roughness_m: float, rho_liq_kg_m3: float, rho_vap_kg_m3: float, mu_liq_pa_s: float, mu_vap_pa_s: float) -> float
def solve_two_phase_pipe_si(run: TwoPhasePipeInputSI) -> TwoPhasePipeResultSI

### src/coolnet/core/units.py
STANDARD_ATMOSPHERE_PA: Final[float] = 101325.0
KELVIN_OFFSET: Final[float] = 273.15
P_ATM_MIN_PA: Final[float] = 30000.0
P_ATM_MAX_PA: Final[float] = 115000.0
class UnitConversionError(ValueError)
class QuantityCategory(StrEnum): LENGTH='length', AREA='area', VOLUME='volume', MASS_FLOW='mass_flow', VOLUME_FLOW='volume_flow', VELOCITY='velocity', DENSITY='density', DYNAMIC_VISCOSITY='dynamic_viscosity', SPECIFIC_ENTHALPY='specific_enthalpy', POWER='power'
def to_si(value: float, unit: str, category: QuantityCategory) -> float
def from_si(value_si: float, target_unit: str, category: QuantityCategory) -> float
def convert_proportional(value: float, from_unit: str, to_unit: str, category: QuantityCategory) -> float
def temp_to_si(value: float, unit: str) -> float
def temp_from_si(temp_k: float, target_unit: str) -> float
def temp_delta_to_si(delta_value: float, unit: str) -> float
def temp_delta_from_si(delta_k: float, target_unit: str) -> float
def pressure_state_to_si(value: float, unit: str, p_atm_pa: float=STANDARD_ATMOSPHERE_PA) -> float
def pressure_state_from_si(p_abs_pa: float, target_unit: str, p_atm_pa: float=STANDARD_ATMOSPHERE_PA) -> float
def pressure_delta_to_si(delta_value: float, unit: str) -> float
def pressure_delta_from_si(delta_pa: float, target_unit: str) -> float

### src/coolnet/core/validation.py
STANDARD_GRAVITY_M_S2: Final[float] = 9.80665
REL_TOLERANCE: Final[float] = 1e-12
MASS_FLOW_ZERO_THRESHOLD_KG_S: Final[float] = 1e-09
LENGTH_TOLERANCE_M: Final[float] = 1e-06
P_ABS_MAX_PA: Final[float] = 50000000.0
TEMP_MIN_K: Final[float] = 50.0
TEMP_MAX_K: Final[float] = 600.0
INNER_DIAMETER_MIN_M: Final[float] = 0.0005
INNER_DIAMETER_MAX_M: Final[float] = 1.5
REL_ROUGHNESS_WARN_LIMIT: Final[float] = 0.05
PIPE_LENGTH_WARN_LIMIT_M: Final[float] = 500.0
class ValidationSeverity(StrEnum): ERROR='error', WARNING='warning'
dataclass ValidationIssue: field: str, code: str, message: str, severity: ValidationSeverity
class InputValidationError(ValueError)
  def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None
dataclass PipeSegmentSIInput: p_abs_pa: float, inner_diameter_m: float, length_m: float, elevation_change_m: float = 0.0, roughness_m: float = 0.0, mass_flow_kg_s: float = 0.0, temp_k: float | None = None, heat_power_w: float | None = None, zeta_values: tuple[float, ...] = (), kv_values: tuple[float, ...] = ()
dataclass ValidatedPipeSegmentSI: data: PipeSegmentSIInput, warnings: tuple[ValidationIssue, ...]
def normalize_mass_flow_si(mass_flow_kg_s: float) -> float
def validate_thermo_bounds_si(p_abs_pa: float, temp_k: float | None=None) -> None
def validate_pipe_segment_si(segment: PipeSegmentSIInput) -> ValidatedPipeSegmentSI

### src/coolnet/catalog/factory_data.py
int: coolnet.catalog.models
MAT_CU_DHP: Final[str] = 'cu_dhp'
MAT_CUFE2P_K65: Final[str] = 'cufe2p_k65'
MAT_STEEL_CARBON: Final[str] = 'steel_carbon'
MAT_STEEL_STAINLESS: Final[str] = 'steel_stainless'
MAT_PPR: Final[str] = 'ppr'
MAT_PE100: Final[str] = 'pe100'
def get_factory_materials() -> tuple[MaterialSpecSI, ...]
def get_factory_pipes() -> tuple[PipeSpecSI, ...]
def get_factory_fittings() -> tuple[FittingSpecSI, ...]
def get_factory_material(material_id: str) -> MaterialSpecSI
def get_factory_pipe(pipe_id: str) -> PipeSpecSI
def get_factory_fitting(fitting_id: str) -> FittingSpecSI
def get_factory_pipes_by_material(material_id: str) -> tuple[PipeSpecSI, ...]

### src/coolnet/catalog/losses.py
int: coolnet.catalog.models, coolnet.core.validation
CRANE_MIN_ROUGHNESS_M: Final[float] = 1e-07
KV_DELTA_P_FACTOR_SI: Final[float] = 1296000000.0
KV_ZETA_FACTOR_SI: Final[float] = 2592000000.0
KV_COMPRESSIBILITY_WARN_RATIO: Final[float] = 0.1
dataclass InstalledFittingSI: fitting: FittingSnapshotSI, count: int = 1
dataclass FittingLossItemResultSI: fitting_id: str, name: str, model_type: LossModelType, count: int, zeta_unit: float, zeta_total: float, delta_p_unit_pa: float, delta_p_total_pa: float
dataclass LocalLossesResultSI: items: tuple[FittingLossItemResultSI, ...], zeta_sum: float, delta_p_miejsc_pa: float, warnings: tuple[ValidationIssue, ...] = ()
def crane_turbulent_friction_factor(inner_diameter_m: float, roughness_m: float) -> float
def effective_zeta_si(fitting: FittingSnapshotSI | FittingSpecSI, inner_diameter_m: float, roughness_m: float=0.0, friction_factor: float | None=None) -> float
def evaluate_local_losses_si(fittings: Sequence[InstalledFittingSI], inner_diameter_m: float, rho_kg_m3: float, mass_flow_kg_s: float, roughness_m: float=0.0, friction_factor: float | None=None, inlet_pressure_pa: float | None=None, is_compressible: bool=False) -> LocalLossesResultSI
def installed_fitting_to_dict(item: InstalledFittingSI) -> dict[str, Any]
def installed_fitting_from_dict(payload: Mapping[str, Any]) -> InstalledFittingSI

### src/coolnet/catalog/models.py
int: coolnet.core.validation
class CatalogError(ValueError)
class ChemicalIncompatibilityError(CatalogError)
class CatalogSource(StrEnum): FACTORY='factory', USER='user'
class LossModelType(StrEnum): ZETA='zeta', LEQ_OVER_D='leq_over_d', LEQ_M='leq_m', K_FT='k_ft', KV='kv'
dataclass MaterialSpecSI: material_id: str, name: str, standard: str, roughness_m: float, density_kg_m3: float, incompatible_fluids: tuple[str, ...] = (), source: CatalogSource = CatalogSource.FACTORY
dataclass PipeSpecSI: pipe_id: str, material_id: str, label: str, outer_diameter_m: float, wall_thickness_m: float, max_pressure_pa: float, source: CatalogSource = CatalogSource.FACTORY
  @property def inner_diameter_m(self) -> float
  @property def cross_section_area_m2(self) -> float
  @property def unit_volume_m3_per_m(self) -> float
dataclass FittingSpecSI: fitting_id: str, name: str, category: str, model_type: LossModelType, parameter_value: float, source: CatalogSource = CatalogSource.FACTORY
dataclass PipeSnapshotSI: pipe_id: str, material_id: str, material_name: str, label: str, outer_diameter_m: float, wall_thickness_m: float, inner_diameter_m: float, roughness_m: float, material_density_kg_m3: float, max_pressure_pa: float, incompatible_fluids: tuple[str, ...] = ()
  @property def cross_section_area_m2(self) -> float
  @property def unit_volume_m3_per_m(self) -> float
  @property def relative_roughness(self) -> float
dataclass FittingSnapshotSI: fitting_id: str, name: str, category: str, model_type: LossModelType, parameter_value: float
def relative_roughness_si(pipe: PipeSpecSI, material: MaterialSpecSI) -> float
def normalize_fluid_token(fluid_name: str) -> str
def check_material_compatibility(incompatible_fluids: tuple[str, ...], fluid_name: str, material_name: str='') -> None
def check_pipe_pressure_limit(max_pressure_pa: float, operating_pressure_pa: float, pipe_label: str='') -> ValidationIssue | None
def create_pipe_snapshot(pipe: PipeSpecSI, material: MaterialSpecSI) -> PipeSnapshotSI
def create_fitting_snapshot(fitting: FittingSpecSI) -> FittingSnapshotSI
def pipe_snapshot_to_dict(snapshot: PipeSnapshotSI) -> dict[str, Any]
def pipe_snapshot_from_dict(payload: Mapping[str, Any]) -> PipeSnapshotSI
def fitting_snapshot_to_dict(snapshot: FittingSnapshotSI) -> dict[str, Any]
def fitting_snapshot_from_dict(payload: Mapping[str, Any]) -> FittingSnapshotSI

### src/coolnet/catalog/repository.py
int: coolnet.catalog.factory_data, coolnet.catalog.models
USER_CATALOG_SCHEMA_VERSION: Final[int] = 1
class FactoryRecordProtectedError(CatalogError)
class CatalogRepository
  def __init__(self, *, user_materials: Sequence[MaterialSpecSI]=(), user_pipes: Sequence[PipeSpecSI]=(), user_fittings: Sequence[FittingSpecSI]=()) -> None
  def list_materials(self, source: CatalogSource | None=None) -> tuple[MaterialSpecSI, ...]
  def list_pipes(self, *, material_id: str | None=None, source: CatalogSource | None=None) -> tuple[PipeSpecSI, ...]
  def list_fittings(self, *, category: str | None=None, source: CatalogSource | None=None) -> tuple[FittingSpecSI, ...]
  def get_material(self, material_id: str) -> MaterialSpecSI
  def get_pipe(self, pipe_id: str) -> PipeSpecSI
  def get_fitting(self, fitting_id: str) -> FittingSpecSI
  def upsert_user_material(self, material: MaterialSpecSI) -> None
  def delete_material(self, material_id: str) -> None
  def upsert_user_pipe(self, pipe: PipeSpecSI) -> None
  def delete_pipe(self, pipe_id: str) -> None
  def upsert_user_fitting(self, fitting: FittingSpecSI) -> None
  def delete_fitting(self, fitting_id: str) -> None
  def clone_pipe_to_user(self, source_pipe_id: str, new_pipe_id: str, *, label: str | None=None, outer_diameter_m: float | None=None, wall_thickness_m: float | None=None, max_pressure_pa: float | None=None) -> PipeSpecSI
  def clone_fitting_to_user(self, source_fitting_id: str, new_fitting_id: str, *, name: str | None=None, category: str | None=None, model_type: LossModelType | None=None, parameter_value: float | None=None) -> FittingSpecSI
  def snapshot_pipe(self, pipe_id: str) -> PipeSnapshotSI
  def snapshot_fitting(self, fitting_id: str) -> FittingSnapshotSI
  def user_layer_to_dict(self) -> dict[str, Any]
  @classmethod def from_user_layer_dict(cls, payload: Mapping[str, Any]) -> CatalogRepository
  def save_user_layer_json(self, path: Path | str) -> None
  @classmethod def load_user_layer_json(cls, path: Path | str, *, missing_ok: bool=True) -> CatalogRepository

### src/coolnet/cli/__init__.py
int: coolnet.cli.main

### src/coolnet/cli/__main__.py
int: coolnet.cli.main

### src/coolnet/cli/main.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.hydraulics, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.core.units, coolnet.core.validation, coolnet.project.models, coolnet.project.persistence, coolnet.project.runner, coolnet.project.templates, coolnet.ui.main_window
EXIT_OK: Final[int] = 0
EXIT_DOMAIN_ERROR: Final[int] = 2
def parse_fitting_token(token: str) -> tuple[str, int]
def build_cli_parser() -> argparse.ArgumentParser
def run_result_to_display_dict(result: PipeSegmentRunResultSI, *, pipe_id: str, pipe_label: str, inner_diameter_m: float, length_m: float, elevation_change_m: float, p_unit: str='bar(a)', dp_unit: str='kPa', t_unit: str='°C', flow_unit: str='kg/h', p_atm_pa: float=STANDARD_ATMOSPHERE_PA) -> dict[str, Any]
def format_run_report(payload: Mapping[str, Any]) -> str
def project_report_to_display_dict(project: CoolNetProjectSI, report: ProjectCalculationReportSI) -> dict[str, Any]
def format_project_report(payload: Mapping[str, Any]) -> str
def run_cli(argv: Sequence[str] | None=None, *, stdout: TextIO | None=None, stderr: TextIO | None=None) -> int

### src/coolnet/project/__init__.py
int: coolnet.project.history, coolnet.project.models, coolnet.project.persistence, coolnet.project.runner, coolnet.project.templates

### src/coolnet/project/element_params.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.compliance, coolnet.core.cycle_balance, coolnet.core.pipe_solver, coolnet.core.secondary_fluids, coolnet.core.thermal_insulation, coolnet.core.thermo, coolnet.core.validation
class ElementParamsError(ValueError)
class NodeDeviceKind(StrEnum): NONE='none', EVAPORATOR='evaporator', COMPRESSOR='compressor', CONDENSER='condenser', JUNCTION='junction', VALVE='valve'
class EvaporatorCapacityMode(StrEnum): COOLING_POWER='cooling_power', DIRECT_MASS_FLOW='direct_mass_flow', SECONDARY_VOLUME_FLOW='secondary_volume_flow'
class CompressorDischargeMode(StrEnum): DIRECT_TEMP='direct_temp', ISENTROPIC_EFFICIENCY='isentropic_efficiency'
class JunctionFittingKind(StrEnum): TEE_STRAIGHT='tee_straight', TEE_REDUCING='tee_reducing', MANIFOLD='manifold', INLINE_REDUCER='inline_reducer'
class ValveFunctionKind(StrEnum): SHUTOFF='shutoff', CHECK='check', SOLENOID='solenoid', FILTER_DRIER='filter_drier', SIGHT_GLASS='sight_glass', REGULATING='regulating', EXPANSION='expansion'
class ValveNodeLossMode(StrEnum): KV='kv', ZETA='zeta', LEQ_OVER_D='leq_over_d'
class EdgeHeatGainMode(StrEnum): MANUAL_WATTS='manual_watts', INSULATION_CALC='insulation_calc'
class RiserConfigurationMode(StrEnum): SINGLE='single', DOUBLE_RISER='double_riser'
dataclass ZoneEngineeringParamsSI: ambient_temp_k: float = 298.15, ambient_rh: float = 0.6, ambient_air_velocity_m_s: float = 0.0, dew_point_margin_k: float = DEFAULT_DEW_MARGIN_K, simultaneity_factor: float = 1.0, liquid_supply_p_high_pa: float | None = None, liquid_supply_t_cond_sat_k: float | None = 313.15, liquid_supply_subcooling_k: float | None = 4.0, liquid_supply_t_k: float | None = None, room_volume_m3: float = 100.0, access_category: AccessCategory = AccessCategory.GENERAL_A, location_class: LocationClass = LocationClass.CLASS_II, equipment_extra_charge_kg: float = 0.0, is_hermetic: bool = False, has_leak_detection: bool = False, has_additional_safety_measures: bool = False
dataclass EvaporatorParamsSI: is_enabled: bool = True, capacity_mode: EvaporatorCapacityMode = EvaporatorCapacityMode.COOLING_POWER, cooling_capacity_w: float = 5000.0, direct_mass_flow_kg_s: float = 0.03, secondary_volume_flow_m3_s: float = 0.0005, cycle_mode: CycleMode = CycleMode.SUBCRITICAL_DX, p_evap_pa: float | None = None, t_evap_sat_k: float | None = 263.15, useful_superheat_k: float = 6.0, recirculation_ratio: float = 1.0, secondary_delta_t_k: float = 5.0, secondary_supply_temp_k: float = 265.15, liquid_p_high_pa_override: float | None = None, liquid_t_cond_sat_k_override: float | None = None, liquid_subcooling_k_override: float | None = None, liquid_t_k_override: float | None = None, min_load_fraction: float = 1.0, internal_dp_pa: float = 0.0
dataclass CompressorParamsSI: suction_p_abs_pa: float | None = None, suction_t_sat_k: float | None = 263.15, suction_superheat_k: float = 8.0, discharge_p_abs_pa: float | None = None, discharge_t_sat_k: float | None = 313.15, discharge_mode: CompressorDischargeMode = CompressorDischargeMode.ISENTROPIC_EFFICIENCY, discharge_temp_k: float = 358.15, isentropic_efficiency: float = 0.7, nominal_mass_flow_kg_s: float | None = None, min_capacity_fraction: float = 0.35, oil_circulation_ratio: float = 0.015
dataclass CondenserParamsSI: is_transcritical_gas_cooler: bool = False, p_high_pa: float | None = None, t_cond_sat_k: float | None = 313.15, subcooling_k: float = 4.0, outlet_temp_k: float = 308.15, heat_rejection_w: float | None = None, internal_dp_pa: float = 0.0
dataclass JunctionParamsSI: junction_kind: JunctionFittingKind = JunctionFittingKind.TEE_STRAIGHT, reducer_cone_angle_deg: float = 30.0, auto_area_change_loss: bool = True, extra_zeta: float = 0.0
dataclass ValveNodeParamsSI: valve_function: ValveFunctionKind = ValveFunctionKind.SHUTOFF, loss_mode: ValveNodeLossMode = ValveNodeLossMode.KV, kv_m3_h: float = 10.0, zeta: float = 2.5, leq_over_d: float = 35.0, max_working_pressure_pa: float = 4500000.0, is_open: bool = True
dataclass NodeEngineeringParamsSI: device_kind: NodeDeviceKind = NodeDeviceKind.NONE, evaporator: EvaporatorParamsSI | None = None, compressor: CompressorParamsSI | None = None, condenser: CondenserParamsSI | None = None, junction: JunctionParamsSI | None = None, valve: ValveNodeParamsSI | None = None
dataclass EdgeEngineeringParamsSI: lock_diameter: bool = False, riser_mode: RiserConfigurationMode = RiserConfigurationMode.SINGLE, auxiliary_riser_pipe: PipeSnapshotSI | None = None, heat_gain_mode: EdgeHeatGainMode = EdgeHeatGainMode.MANUAL_WATTS, insulation_preset_id: str = 'elastomeric_foam', insulation_thickness_m: float = 0.019, insulation_conductivity_w_m_k: float = DEFAULT_ELASTOMERIC_LAMBDA_W_M_K, ambient_temp_k_override: float | None = None, ambient_rh_override: float | None = None, air_velocity_m_s_override: float | None = None
dataclass ResolvedEvaporatorFlowSI: mass_flow_kg_s: float, min_load_fraction: float, outlet_temp_k: float | None, outlet_enthalpy_j_kg: float | None, p_evap_pa: float | None, warnings: tuple[ValidationIssue, ...] = ()
dataclass ResolvedCompressorDischargeSI: p_discharge_pa: float, t_discharge_k: float, h_discharge_j_kg: float, p_suction_pa: float
def default_node_params_for_kind(kind: NodeDeviceKind) -> NodeEngineeringParamsSI
def validate_zone_engineering_params_si(params: ZoneEngineeringParamsSI) -> ZoneEngineeringParamsSI
def validate_node_engineering_params_si(params: NodeEngineeringParamsSI) -> NodeEngineeringParamsSI
def validate_edge_engineering_params_si(params: EdgeEngineeringParamsSI) -> EdgeEngineeringParamsSI
def zone_engineering_params_to_dict(params: ZoneEngineeringParamsSI) -> dict[str, Any]
def zone_engineering_params_from_dict(payload: Mapping[str, Any] | None) -> ZoneEngineeringParamsSI
def node_engineering_params_to_dict(params: NodeEngineeringParamsSI) -> dict[str, Any]
def node_engineering_params_from_dict(payload: Mapping[str, Any] | None) -> NodeEngineeringParamsSI
def edge_engineering_params_to_dict(params: EdgeEngineeringParamsSI) -> dict[str, Any]
def edge_engineering_params_from_dict(payload: Mapping[str, Any] | None) -> EdgeEngineeringParamsSI
def resolve_evaporator_flow_si(evap: EvaporatorParamsSI, zone_params: ZoneEngineeringParamsSI, *, fluid_name: str | None=None, secondary_fluid: SecondaryFluidSpecSI | None=None, sat_ref: SaturationReference=SaturationReference.DEW, fallback_p_pa: float=300000.0) -> ResolvedEvaporatorFlowSI
def resolve_compressor_discharge_state_si(comp: CompressorParamsSI, fluid_name: str, *, sat_ref: SaturationReference=SaturationReference.DEW) -> ResolvedCompressorDischargeSI
def resolve_condenser_outlet_state_si(cond: CondenserParamsSI, fluid_name: str, *, sat_ref: SaturationReference=SaturationReference.BUBBLE) -> FluidStateSI
def resolve_valve_node_zeta_si(valve: ValveNodeParamsSI, inner_diameter_m: float, roughness_m: float=1.5e-06) -> float
def resolve_edge_insulation_heat_si(edge_params: EdgeEngineeringParamsSI, zone_params: ZoneEngineeringParamsSI, *, pipe: PipeSnapshotSI, length_m: float, fluid_temp_k: float, manual_ambient_heat_w: float=0.0) -> tuple[float, PipeInsulationResultSI | None]
def compute_diversified_edge_flow_si(sum_leaf_flows_kg_s: float, max_single_leaf_flow_kg_s: float, active_leaf_count: int, simultaneity_factor: float=1.0) -> float

### src/coolnet/project/history.py
int: coolnet.project.models
DEFAULT_HISTORY_MAX_DEPTH: Final[int] = 100
class ProjectHistoryError(RuntimeError)
dataclass HistoryEntry: revision_id: int, description: str
class ProjectHistoryManager
  def __init__(self, initial_project: CoolNetProjectSI, *, max_depth: int=DEFAULT_HISTORY_MAX_DEPTH) -> None
  @property def current(self) -> CoolNetProjectSI
  @property def revision_id(self) -> int
  @property def saved_revision_id(self) -> int
  @property def max_depth(self) -> int
  @property def is_dirty(self) -> bool
  @property def can_undo(self) -> bool
  @property def can_redo(self) -> bool
  @property def in_transaction(self) -> bool
  @property def undo_entries(self) -> tuple[HistoryEntry, ...]
  @property def redo_entries(self) -> tuple[HistoryEntry, ...]
  def commit_state(self, new_project: CoolNetProjectSI, description: str) -> CoolNetProjectSI
  def apply(self, operation: Callable[[CoolNetProjectSI], CoolNetProjectSI], description: str) -> CoolNetProjectSI
  def undo(self) -> CoolNetProjectSI
  def redo(self) -> CoolNetProjectSI
  def mark_saved(self) -> None
  @contextmanager def transaction(self, description: str) -> Iterator[None]

### src/coolnet/project/models.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.network_balance, coolnet.core.network_solver, coolnet.core.network_topology, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.units, coolnet.core.validation, coolnet.project.element_params
PROJECT_FORMAT_ID: Final[str] = 'coolnet-project'
PROJECT_SCHEMA_VERSION: Final[int] = 2
class ProjectModelError(ValueError)
  def __init__(self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> None
dataclass CanvasPoint2D: x: float, y: float
dataclass ProjectUnderlaySI: image_path: str, image_width_px: int, image_height_px: int, origin_world: CanvasPoint2D = CanvasPoint2D(0.0, 0.0), world_units_per_image_px: float = 1.0, meters_per_world_unit: float | None = None, opacity: float = 0.55, visible: bool = True, locked: bool = True, pdf_page_index: int = 0, pdf_render_dpi: float = 150.0
dataclass DisplayPreferencesSI: p_atm_pa: float = STANDARD_ATMOSPHERE_PA, pressure_unit: str = 'bar(a)', pressure_drop_unit: str = 'kPa', temperature_unit: str = '°C', temp_delta_unit: str = 'K', length_unit: str = 'm', diameter_unit: str = 'mm', mass_flow_unit: str = 'kg/h', power_unit: str = 'kW'
dataclass ProjectMetadataSI: project_id: str, name: str, author: str = '', description: str = '', created_at_utc: str = '', updated_at_utc: str = ''
dataclass ProjectNodeSI: node_id: str, role: NodeRole, label: str = '', elevation_m: float | None = None, canvas_pos: CanvasPoint2D | None = None, symbol_kind: str | None = None, engineering: NodeEngineeringParamsSI | None = None
dataclass ProjectEdgeSI: edge_id: str, source_node_id: str, target_node_id: str, pipe: PipeSnapshotSI, length_m: float, elevation_change_m: float | None = None, fittings: tuple[InstalledFittingSI, ...] = (), area_changes: tuple[AreaChangeSpecSI, ...] = (), zeta_extra: float = 0.0, ambient_heat_w: float = 0.0, waypoints: tuple[CanvasPoint2D, ...] = (), label_offset: CanvasPoint2D | None = None, engineering: EdgeEngineeringParamsSI | None = None
dataclass ZoneCalculationConfigSI: pressure_mode: NetworkPressureMode = NetworkPressureMode.CONVERGING_KNOWN_ROOT, root_pressure_pa: float | None = None, root_thermal: ThermalBoundarySpecSI | None = None, leaf_flows: tuple[LeafFlowBoundarySI, ...] = (), leaf_thermal_specs: tuple[LeafThermalBoundarySI, ...] = (), leaf_pressure_limits: tuple[LeafPressureLimitSI, ...] = (), root_check_mass_flow_kg_s: float | None = None, part_load_mode: PartLoadMode = PartLoadMode.PROPORTIONAL, zone_min_load_fraction: float = 1.0, auto_node_area_changes: bool = True, pressure_tol_pa: float = DEFAULT_NETWORK_PRESSURE_TOL_PA, enthalpy_tol_j_kg: float = DEFAULT_NETWORK_ENTHALPY_TOL_J_KG, max_iterations: int = DEFAULT_NETWORK_MAX_ITER, criteria_override: ZoneDesignCriteriaSI | None = None, zone_max_delta_t_sat_k: float | None = None
dataclass ProjectZoneSI: zone_id: str, name: str, zone_type: PipelineZone, fluid_name: str | None = None, secondary_fluid: SecondaryFluidSpecSI | None = None, archetype_hint: TreeArchetype | None = None, nodes: tuple[ProjectNodeSI, ...] = (), edges: tuple[ProjectEdgeSI, ...] = (), calculation: ZoneCalculationConfigSI = ZoneCalculationConfigSI(), engineering: ZoneEngineeringParamsSI | None = None, underlay: ProjectUnderlaySI | None = None
  def get_node(self, node_id: str) -> ProjectNodeSI
  def get_edge(self, edge_id: str) -> ProjectEdgeSI
dataclass CoolNetProjectSI: metadata: ProjectMetadataSI, preferences: DisplayPreferencesSI = DisplayPreferencesSI(), zones: tuple[ProjectZoneSI, ...] = ()
  def get_zone(self, zone_id: str) -> ProjectZoneSI
def validate_project_underlay_si(underlay: ProjectUnderlaySI) -> None
def utc_now_iso() -> str
def validate_zone_document_si(zone: ProjectZoneSI) -> None
def validate_project_si(project: CoolNetProjectSI) -> None
def create_empty_project_si(*, name: str='Nowy projekt CoolNet', author: str='', description: str='', project_id: str | None=None, preferences: DisplayPreferencesSI=DisplayPreferencesSI(), now_utc: str | None=None) -> CoolNetProjectSI
def has_same_content(first: CoolNetProjectSI, second: CoolNetProjectSI) -> bool
def upsert_zone_node(zone: ProjectZoneSI, node: ProjectNodeSI) -> ProjectZoneSI
def remove_zone_node(zone: ProjectZoneSI, node_id: str) -> ProjectZoneSI
def upsert_zone_edge(zone: ProjectZoneSI, edge: ProjectEdgeSI) -> ProjectZoneSI
def remove_zone_edge(zone: ProjectZoneSI, edge_id: str) -> ProjectZoneSI
def add_project_zone(project: CoolNetProjectSI, zone: ProjectZoneSI, *, now_utc: str | None=None) -> CoolNetProjectSI
def replace_project_zone(project: CoolNetProjectSI, zone: ProjectZoneSI, *, now_utc: str | None=None) -> CoolNetProjectSI
def remove_project_zone(project: CoolNetProjectSI, zone_id: str, *, now_utc: str | None=None) -> CoolNetProjectSI

### src/coolnet/project/persistence.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.network_balance, coolnet.core.network_solver, coolnet.core.network_topology, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.project.element_params, coolnet.project.models
MIN_MIGRATABLE_SCHEMA_VERSION: Final[int] = 0
AUTOSAVE_SUFFIX: Final[str] = '.coolnet.autosave.json'
class ProjectPersistenceError(ValueError)
  def __init__(self, message: str, *, field_path: str | None=None) -> None
class UnsupportedSchemaVersionError(ProjectPersistenceError)
def migrate_project_payload(payload: Mapping[str, Any]) -> dict[str, Any]
def project_to_dict(project: CoolNetProjectSI) -> dict[str, Any]
def project_from_dict(payload: Mapping[str, Any]) -> CoolNetProjectSI
def project_to_json(project: CoolNetProjectSI) -> str
def project_from_json(raw_json: str) -> CoolNetProjectSI
def get_autosave_path(project_path: Path | str) -> Path
def save_project_file(project: CoolNetProjectSI, path: Path | str, *, clear_autosave: bool=True) -> Path
def load_project_file(path: Path | str) -> CoolNetProjectSI
def save_autosave_file(project: CoolNetProjectSI, project_path: Path | str) -> Path
def has_autosave_file(project_path: Path | str) -> bool
def load_autosave_file(project_path: Path | str) -> CoolNetProjectSI
def discard_autosave_file(project_path: Path | str) -> bool

### src/coolnet/project/runner.py
int: coolnet.catalog.models, coolnet.core.hydraulics, coolnet.core.network_balance, coolnet.core.network_diagnostics, coolnet.core.network_sizing, coolnet.core.network_solver, coolnet.core.network_topology, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.core.two_phase, coolnet.core.validation, coolnet.project.element_params, coolnet.project.models
class ZoneRunStatus(StrEnum): SOLVED='solved', NOT_READY='not_ready', FAILED='failed'
dataclass ZoneCalculationReportSI: zone_id: str, zone_name: str, zone_type: PipelineZone, status: ZoneRunStatus, validated_network: ValidatedZoneNetworkSI | None = None, solution: ZoneNetworkSolverResultSI | None = None, diagnostics: ZoneNetworkDiagnosticsResultSI | None = None, issues: tuple[ValidationIssue, ...] = (), error_message: str | None = None
dataclass ProjectCalculationReportSI: project_id: str, project_name: str, zone_reports: tuple[ZoneCalculationReportSI, ...], solved_count: int, not_ready_count: int, failed_count: int, is_all_solved: bool, is_all_diagnostics_ok: bool
  def get_zone_report(self, zone_id: str) -> ZoneCalculationReportSI
def check_zone_readiness_si(zone: ProjectZoneSI) -> tuple[ValidationIssue, ...]
def build_zone_network_input_si(zone: ProjectZoneSI) -> ZoneNetworkInputSI
def evaluate_project_zone_si(zone: ProjectZoneSI) -> ZoneCalculationReportSI
def evaluate_project_si(project: CoolNetProjectSI) -> ProjectCalculationReportSI
def auto_size_project_zone_si(zone: ProjectZoneSI, candidates: Sequence[PipeSnapshotSI], *, design_pressure_pa: float | None=None, allow_double_riser: bool=True) -> tuple[ProjectZoneSI, NetworkSizingResultSI]

### src/coolnet/project/templates.py
int: coolnet.catalog.factory_data, coolnet.catalog.losses, coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.network_balance, coolnet.core.network_solver, coolnet.core.network_topology, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.secondary_fluids, coolnet.project.element_params, coolnet.project.models
class ProjectTemplateId(StrEnum): EMPTY='empty', DX_SUCTION_BRANCHED='dx_suction_branched', DX_LIQUID_BRANCHED='dx_liquid_branched', DX_THREE_ZONE_SYSTEM='dx_three_zone_system', GLYCOL_SECONDARY_BRANCHED='glycol_secondary_branched'
dataclass ProjectTemplateInfo: template_id: ProjectTemplateId, title: str, description: str, zone_count: int
def list_factory_templates() -> tuple[ProjectTemplateInfo, ...]
def create_project_from_template_si(template_id: ProjectTemplateId | str, *, name: str | None=None, author: str='', description: str | None=None, project_id: str | None=None, now_utc: str | None=None, repo: CatalogRepository | None=None) -> CoolNetProjectSI
def export_project_as_template_si(project: CoolNetProjectSI, *, name: str | None=None, author: str='', description: str | None=None, project_id: str | None=None, now_utc: str | None=None) -> CoolNetProjectSI

### src/coolnet/ui/__init__.py
int: coolnet.ui.bom_opex, coolnet.ui.calc_coordinator, coolnet.ui.main_window, coolnet.ui.module_panels, coolnet.ui.session_controller, coolnet.ui.unit_presenter

### src/coolnet/ui/bom_opex.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.project.element_params, coolnet.project.models, coolnet.project.runner
BOM_CEIL_EPS: Final[float] = 1e-12
DIAMETER_DIFF_TOL_M: Final[float] = 1e-06
DEFAULT_PRICE_CATALOG_REL_PATH: Final[str] = 'data/price_catalog.json'
DEFAULT_FLUID_GWP_100: Final[dict[str, float]] = _build_default_gwp_map()
class BomOpexError(ValueError)
dataclass PriceCatalog: currency: str = 'PLN', pipe_price_per_m: tuple[tuple[str, float], ...] = (), material_fallback_price_per_kg: tuple[tuple[str, float], ...] = (('cu_dhp', 62.0), ('cufe2p_k65', 78.0), ('steel_carbon', 14.0), ('steel_stainless', 34.0), ('ppr', 18.0), ('pe100', 16.0)), insulation_base_price_per_m: float = 12.0, insulation_slope_pln_per_m_per_m_od: float = 380.0, fitting_default_price_pcs: float = 35.0, fitting_price_pcs: tuple[tuple[str, float], ...] = (), fluid_price_per_kg: tuple[tuple[str, float], ...] = (), default_fluid_price_per_kg: float = 85.0, electricity_price_per_kwh: float = 0.85, operating_hours_per_year: float = 4000.0, cop_penalty_per_k: float = 0.03, pump_efficiency: float = 0.65
dataclass BomPipeRow: pipe_id: str, material_id: str, material_name: str, label: str, outer_diameter_m: float, wall_thickness_m: float, inner_diameter_m: float, max_pressure_pa: float, net_length_m: float, gross_length_m: float, net_dry_mass_kg: float, gross_dry_mass_kg: float, internal_volume_m3: float, insulation_length_m: float, fluid_charge_kg: float | None, unit_pipe_price: float, pipe_cost: float, insulation_cost: float
dataclass BomFittingRow: fitting_id: str, category: str, name: str, model_type: LossModelType, parent_pipe_id: str, parent_pipe_label: str, net_count: int, gross_count: int, unit_price: float, total_cost: float
dataclass BomTopologicalNodeItem: zone_id: str, node_id: str, kind: str, description_ascii_pl: str
dataclass BomZoneFluidSummary: zone_id: str, zone_name: str, fluid_label: str, is_solved: bool, internal_volume_m3: float, fluid_charge_kg: float | None, gwp_100: float, co2e_tonnes: float | None, fluid_cost: float | None
dataclass ProjectBomCostReport: pipe_spare_factor: float, fitting_spare_factor: float, pipe_rows: tuple[BomPipeRow, ...], fitting_rows: tuple[BomFittingRow, ...], node_items: tuple[BomTopologicalNodeItem, ...], zone_fluids: tuple[BomZoneFluidSummary, ...], total_net_length_m: float, total_gross_length_m: float, total_dry_mass_gross_kg: float, total_internal_volume_m3: float, total_fluid_charge_kg: float | None, total_co2e_tonnes: float | None, pipes_capex: float, insulation_capex: float, fittings_capex: float, fluid_capex: float | None, total_capex_known: float
dataclass PipeEconomicOptionResult: pipe: PipeSnapshotSI, run_result: PipeSegmentRunResultSI, diagnostics: SegmentDiagnosticsResultSI, capex_pipe_and_insulation: float, power_loss_w: float, annual_energy_kwh: float, annual_opex_cost: float, is_hydraulically_ok: bool, is_oil_return_ok: bool
dataclass OpexComparisonResult: smaller_option: PipeEconomicOptionResult, larger_option: PipeEconomicOptionResult, delta_capex: float, annual_opex_saving: float, spbt_years: float | None, recommended_pipe: PipeSnapshotSI, recommendation_reason_ascii_pl: str
def get_fluid_gwp(fluid_name: str | None) -> float
def default_price_catalog() -> PriceCatalog
def pipe_unit_price_per_m(catalog: PriceCatalog, pipe: PipeSnapshotSI) -> float
def insulation_unit_price_per_m(catalog: PriceCatalog, outer_diameter_m: float) -> float
def save_price_catalog_json(catalog: PriceCatalog, path: Path | str=DEFAULT_PRICE_CATALOG_REL_PATH) -> Path
def load_price_catalog_json(path: Path | str=DEFAULT_PRICE_CATALOG_REL_PATH, *, missing_ok: bool=True) -> PriceCatalog
def export_price_catalog_csv(catalog: PriceCatalog, path: Path | str) -> Path
def import_price_catalog_csv(path: Path | str, base_catalog: PriceCatalog | None=None) -> PriceCatalog
def compute_project_bom_and_cost(project: CoolNetProjectSI, *, report: ProjectCalculationReportSI | None=None, catalog: PriceCatalog | None=None, zone_ids: Collection[str] | None=None, pipe_spare_factor: float=0.0, fitting_spare_factor: float=0.0, include_inactive_branches: bool=True, insulate_discharge: bool=False) -> ProjectBomCostReport
def compare_pipe_opex_capex(*, pipe_a: PipeSnapshotSI, pipe_b: PipeSnapshotSI, zone: PipelineZone, length_m: float, mass_flow_kg_s: float, boundary: BoundaryStateInputSI, fluid_name: str | None=None, secondary_fluid: SecondaryFluidSpecSI | None=None, elevation_change_m: float=0.0, fittings: tuple[InstalledFittingSI, ...]=(), zeta_extra: float=0.0, min_load_fraction: float=1.0, cooling_capacity_w: float=20000.0, cop_base: float=3.0, pipe_spare_factor: float=0.0, max_acceptable_spbt_years: float=5.0, catalog: PriceCatalog | None=None) -> OpexComparisonResult

### src/coolnet/ui/calc_coordinator.py
int: coolnet.core.validation, coolnet.project.models, coolnet.project.runner
DEFAULT_DEBOUNCE_S: Final[float] = 0.15
class CoordinatorError(ValueError)
class CoordinatorState(StrEnum): IDLE='idle', CALCULATING='calculating', UP_TO_DATE='up_to_date'
class DiagnosticTargetKind(StrEnum): ZONE='zone', NODE='node', EDGE='edge'
dataclass DiagnosticCenterEntry: zone_id: str, zone_name: str, target_kind: DiagnosticTargetKind, target_id: str | None, field_name: str, code: str, severity: ValidationSeverity, message: str
dataclass CoordinatorSnapshot: state: CoordinatorState, latest_revision_id: int, result_revision_id: int | None, report: ProjectCalculationReportSI | None, diagnostic_entries: tuple[DiagnosticCenterEntry, ...] = ()
class CalculationCoordinator
  def __init__(self, *, debounce_s: float=DEFAULT_DEBOUNCE_S, zone_evaluator: Callable[[ProjectZoneSI], ZoneCalculationReportSI]=evaluate_project_zone_si, on_snapshot: Callable[[CoordinatorSnapshot], None] | None=None) -> None
  @property def debounce_s(self) -> float
  def snapshot(self) -> CoordinatorSnapshot
  def submit(self, revision_id: int, project: CoolNetProjectSI, *, immediate: bool=False, force_recalc: bool=False) -> CoordinatorSnapshot
  def wait_until_idle(self, timeout: float | None=5.0) -> CoordinatorSnapshot
  def clear_cache(self) -> None
  def shutdown(self) -> None
def zone_physics_signature(zone: ProjectZoneSI) -> ProjectZoneSI
def build_diagnostic_center_entries(project: CoolNetProjectSI, report: ProjectCalculationReportSI) -> tuple[DiagnosticCenterEntry, ...]

### src/coolnet/ui/canvas_geometry.py
int: coolnet.project.models
WORLD_COORD_LIMIT: Final[float] = 100000.0
DEFAULT_SCALE_MIN: Final[float] = 0.1
DEFAULT_SCALE_MAX: Final[float] = 5.0
DEFAULT_GRID_STEP: Final[float] = 20.0
DEFAULT_HIT_RADIUS_PX: Final[float] = 8.0
DEFAULT_NODE_RADIUS_WORLD: Final[float] = 12.0
DEFAULT_FIT_MARGIN_PX: Final[float] = 40.0
GEOM_POINT_EPS: Final[float] = 1e-06
COLLINEAR_CROSS_EPS: Final[float] = 1e-09
DEGENERATE_SEG_EPS: Final[float] = 1e-09
ORTHO_DOT_EPS: Final[float] = 1e-06
class CanvasGeometryError(ValueError)
class PortOrientation(StrEnum): HORIZONTAL='horizontal', VERTICAL='vertical'
class HitTargetKind(StrEnum): NONE='none', NODE='node', EDGE='edge'
dataclass CanvasRect2D: x_min: float, y_min: float, x_max: float, y_max: float
  @property def width(self) -> float
  @property def height(self) -> float
  @property def center(self) -> CanvasPoint2D
dataclass Camera2D: scale: float = 1.0, offset_x_px: float = 0.0, offset_y_px: float = 0.0, scale_min: float = DEFAULT_SCALE_MIN, scale_max: float = DEFAULT_SCALE_MAX
dataclass PolylineProjectionResult: segment_index: int, segment_u: float, alpha: float, closest_point: CanvasPoint2D, distance: float
dataclass HitTestResult: kind: HitTargetKind, target_id: str | None = None, alpha: float | None = None, projected_world: CanvasPoint2D | None = None, distance_world: float | None = None
def validate_world_point(point: CanvasPoint2D, *, check_bounds: bool=False) -> CanvasPoint2D
def world_to_screen(camera: Camera2D, point: CanvasPoint2D) -> CanvasPoint2D
def screen_to_world(camera: Camera2D, screen_point: CanvasPoint2D) -> CanvasPoint2D
def world_rect_to_screen(camera: Camera2D, rect: CanvasRect2D) -> CanvasRect2D
def screen_rect_to_world(camera: Camera2D, rect: CanvasRect2D) -> CanvasRect2D
def pan_camera(camera: Camera2D, dx_px: float, dy_px: float) -> Camera2D
def zoom_camera_at_screen_point(camera: Camera2D, zoom_factor: float, anchor_screen: CanvasPoint2D) -> Camera2D
def snap_scalar_to_grid(value: float, grid_step: float=DEFAULT_GRID_STEP, *, enabled: bool=True) -> float
def snap_point_to_grid(point: CanvasPoint2D, grid_step: float=DEFAULT_GRID_STEP, *, enabled: bool=True) -> CanvasPoint2D
def compute_zone_world_bounds(zone: ProjectZoneSI) -> CanvasRect2D | None
def fit_camera_to_bounds(bounds: CanvasRect2D | None, viewport_width_px: float, viewport_height_px: float, *, margin_px: float=DEFAULT_FIT_MARGIN_PX, grid_step: float=DEFAULT_GRID_STEP, scale_min: float=DEFAULT_SCALE_MIN, scale_max: float=DEFAULT_SCALE_MAX) -> Camera2D
def simplify_polyline(points: Sequence[CanvasPoint2D], *, point_eps: float=GEOM_POINT_EPS, collinear_eps: float=COLLINEAR_CROSS_EPS) -> tuple[CanvasPoint2D, ...]
def is_polyline_orthogonal(points: Sequence[CanvasPoint2D], *, tol: float=GEOM_POINT_EPS) -> bool
def route_orthogonal_polyline(start: CanvasPoint2D, end: CanvasPoint2D, *, start_orientation: PortOrientation=PortOrientation.HORIZONTAL, end_orientation: PortOrientation=PortOrientation.HORIZONTAL, grid_step: float | None=DEFAULT_GRID_STEP) -> tuple[CanvasPoint2D, ...]
def normalize_orthogonal_waypoints(start: CanvasPoint2D, end: CanvasPoint2D, waypoints: Sequence[CanvasPoint2D]=(), *, grid_step: float | None=DEFAULT_GRID_STEP) -> tuple[CanvasPoint2D, ...]
def resolve_edge_polyline(zone: ProjectZoneSI, edge: ProjectEdgeSI, *, grid_step: float | None=DEFAULT_GRID_STEP) -> tuple[CanvasPoint2D, ...]
def count_orthogonal_bends(points: Sequence[CanvasPoint2D]) -> int
def project_point_onto_polyline(query: CanvasPoint2D, polyline: Sequence[CanvasPoint2D]) -> PolylineProjectionResult
def split_polyline_at_alpha(polyline: Sequence[CanvasPoint2D], alpha: float) -> tuple[CanvasPoint2D, tuple[CanvasPoint2D, ...], tuple[CanvasPoint2D, ...]]
def hit_test_zone(camera: Camera2D, zone: ProjectZoneSI, screen_point: CanvasPoint2D, *, hit_radius_px: float=DEFAULT_HIT_RADIUS_PX, node_radius_world: float=DEFAULT_NODE_RADIUS_WORLD, grid_step: float | None=DEFAULT_GRID_STEP) -> HitTestResult

### src/coolnet/ui/canvas_widget.py
int: coolnet.core.network_topology, coolnet.project.models, coolnet.ui.canvas_geometry, coolnet.ui.graph_editing, coolnet.ui.session_controller, coolnet.ui.unit_presenter
MIN_GRID_PIXEL_SPACING: Final[float] = 10.0
DEFAULT_CANVAS_WIDTH_PX: Final[int] = 800
DEFAULT_CANVAS_HEIGHT_PX: Final[int] = 560
ZOOM_STEP_FACTOR: Final[float] = 1.15
CRITICAL_HALO_EXTRA_WIDTH_PX: Final[float] = 5.0
CRITICAL_HALO_COLOR_HEX: Final[str] = '#BAE6FD'
SELECTION_HIGHLIGHT_COLOR_HEX: Final[str] = '#2563EB'
RUBBERBAND_OUTLINE_HEX: Final[str] = '#2563EB'
CANVAS_BG_HEX: Final[str] = '#FAFAFA'
GRID_LINE_HEX: Final[str] = '#E5E7EB'
GRID_MAJOR_LINE_HEX: Final[str] = '#D1D5DB'
class CanvasWidgetError(ValueError)
class CanvasInteractionMode(StrEnum): SELECT='select', PAN='pan', SPLIT_EDGE='split_edge'
dataclass GridRenderPlan: effective_step_world: float, pixel_spacing: float, vertical_world_xs: tuple[float, ...], horizontal_world_ys: tuple[float, ...]
class SchematicCanvasWidget(ttk.Frame)
  def __init__(self, master: tk.Misc, session: ProjectSessionController, *, width: int=DEFAULT_CANVAS_WIDTH_PX, height: int=DEFAULT_CANVAS_HEIGHT_PX, grid_step: float=DEFAULT_GRID_STEP, snap_to_grid: bool=True, show_grid: bool=True, on_selection_changed: Callable[[SessionSelectionState], None] | None=None, on_zone_edited: Callable[[str], None] | None=None, on_error: Callable[[str], None] | None=None) -> None
  @property def canvas(self) -> tk.Canvas
  @property def session(self) -> ProjectSessionController
  @property def camera(self) -> Camera2D
  @property def mode(self) -> CanvasInteractionMode
  @property def grid_step(self) -> float
  @property def snap_to_grid(self) -> bool
  @property def show_grid(self) -> bool
  @property def is_dragging(self) -> bool
  @property def active_tooltip_text(self) -> str | None
  def set_mode(self, mode: CanvasInteractionMode) -> None
  def set_snap_to_grid(self, enabled: bool) -> None
  def set_show_grid(self, enabled: bool) -> None
  def set_grid_step(self, step: float) -> None
  def set_camera(self, camera: Camera2D) -> None
  def viewport_size_px(self) -> tuple[float, float]
  def ensure_active_zone_positions(self, *, record_history: bool=False) -> bool
  def fit_to_zone(self) -> Camera2D
  def center_on_target(self, target_kind: str, target_id: str | None) -> Camera2D
  def zoom_at_screen_point(self, zoom_factor: float, x_px: float, y_px: float) -> Camera2D
  def pan_by_pixels(self, dx_px: float, dy_px: float) -> Camera2D
  def split_edge_at(self, edge_id: str, *, alpha: float=0.5) -> EdgeSplitResult | None
  def handle_pointer_down(self, x_px: float, y_px: float, *, additive: bool=False) -> HitTestResult
  def handle_pointer_move(self, x_px: float, y_px: float) -> None
  def handle_pointer_up(self, x_px: float, y_px: float, *, additive: bool=False) -> None
  def delete_selected_elements(self) -> bool
  def redraw(self) -> None
  def destroy(self) -> None
def compute_grid_render_plan(camera: Camera2D, viewport_width_px: float, viewport_height_px: float, *, base_grid_step: float=DEFAULT_GRID_STEP, min_pixel_spacing: float=MIN_GRID_PIXEL_SPACING) -> GridRenderPlan

### src/coolnet/ui/compliance_panel.py
int: coolnet.core.compliance, coolnet.project.element_params, coolnet.project.models, coolnet.ui.module_panels, coolnet.ui.session_controller
class CompliancePanelError(ValueError)
class ComplianceModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None, session: ProjectSessionController, *, on_project_mutated: Callable[[], None] | None=None) -> None
  @property def last_report(self) -> SystemComplianceReport | None
  def on_session_updated(self) -> SystemComplianceReport | None
  def refresh_compliance(self) -> SystemComplianceReport | None
  def apply_room_params_to_active_zone(self) -> bool

### src/coolnet/ui/engineering_cards.py
int: coolnet.core.thermal_insulation, coolnet.project.element_params, coolnet.project.models, coolnet.ui.unit_presenter
class EngineeringCardsError(ValueError)
class EngineeringCardsSection(ttk.Frame)
  def __init__(self, master: tk.Misc, *, on_structure_changed: Callable[[], None] | None=None) -> None
  @property def layout_key(self) -> tuple[str, str]
  @property def quantity_buffers(self) -> dict[str, InspectorFieldBuffer]
  @property def field_widgets(self) -> dict[str, tk.Widget]
  def destroy(self) -> None
  def set_field_value(self, field_name: str, value: str | bool) -> None
  def bind_zone(self, params: ZoneEngineeringParamsSI | None, prefs: DisplayPreferencesSI) -> None
  def bind_node(self, params: NodeEngineeringParamsSI | None, prefs: DisplayPreferencesSI) -> None
  def bind_edge(self, params: EdgeEngineeringParamsSI | None, prefs: DisplayPreferencesSI) -> None
  def on_preferences_changed(self, old_prefs: DisplayPreferencesSI, new_prefs: DisplayPreferencesSI) -> None
  def build_zone_params(self, base: ZoneEngineeringParamsSI | None, prefs: DisplayPreferencesSI) -> ZoneEngineeringParamsSI
  def build_node_params(self, base: NodeEngineeringParamsSI | None, prefs: DisplayPreferencesSI) -> NodeEngineeringParamsSI
  def build_edge_params(self, base: EdgeEngineeringParamsSI | None, prefs: DisplayPreferencesSI) -> EdgeEngineeringParamsSI

### src/coolnet/ui/graph_editing.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.core.network_topology, coolnet.core.validation, coolnet.project.models, coolnet.ui.canvas_geometry
DEFAULT_MIN_SEGMENT_LENGTH_M: Final[float] = 0.001
DEFAULT_SPLIT_ALPHA_MIN: Final[float] = 0.001
DEFAULT_LAYOUT_LAYER_SPACING: Final[float] = 180.0
DEFAULT_LAYOUT_BRANCH_SPACING: Final[float] = 120.0
class GraphEditingError(ValueError)
dataclass EdgeSplitResult: zone: ProjectZoneSI, removed_edge_id: str, new_node_id: str, first_edge_id: str, second_edge_id: str, clamped_alpha: float
dataclass EdgeBendComparison: edge_id: str, bends_2d: int, installed_elbows_90: int, discrepancy: int
def split_edge_with_node(zone: ProjectZoneSI, edge_id: str, *, alpha: float=0.5, new_node_id: str | None=None, first_edge_id: str | None=None, second_edge_id: str | None=None, new_node_role: NodeRole=NodeRole.JUNCTION, new_node_label: str='', min_segment_length_m: float=DEFAULT_MIN_SEGMENT_LENGTH_M, grid_step: float | None=DEFAULT_GRID_STEP) -> EdgeSplitResult
def move_nodes(zone: ProjectZoneSI, node_ids: Collection[str], dx: float, dy: float, *, snap_to_grid: bool=False, grid_step: float=DEFAULT_GRID_STEP) -> ProjectZoneSI
def delete_elements(zone: ProjectZoneSI, *, node_ids: Collection[str]=(), edge_ids: Collection[str]=()) -> ProjectZoneSI
def compare_edge_bends_to_elbows(zone: ProjectZoneSI, edge_id: str, *, elbow_fitting_ids: Collection[str] | None=None, grid_step: float | None=DEFAULT_GRID_STEP) -> EdgeBendComparison
def sync_edge_elbows_to_bends(zone: ProjectZoneSI, edge_id: str, elbow_snapshot: FittingSnapshotSI, *, grid_step: float | None=DEFAULT_GRID_STEP) -> ProjectZoneSI
def auto_layout_zone_tree(zone: ProjectZoneSI, *, layer_spacing: float=DEFAULT_LAYOUT_LAYER_SPACING, branch_spacing: float=DEFAULT_LAYOUT_BRANCH_SPACING, grid_step: float=DEFAULT_GRID_STEP, origin: CanvasPoint2D=_DEFAULT_LAYOUT_ORIGIN, only_missing_positions: bool=False) -> ProjectZoneSI

### src/coolnet/ui/main_window.py
int: coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.network_sizing, coolnet.core.validation, coolnet.project.models, coolnet.project.runner, coolnet.project.templates, coolnet.ui.calc_coordinator, coolnet.ui.compliance_panel, coolnet.ui.graph_editing, coolnet.ui.module_panels, coolnet.ui.quick_pipe_calc, coolnet.ui.schematic_canvas_v2, coolnet.ui.schematic_panels_v2, coolnet.ui.session_controller, coolnet.ui.underlay_geometry, coolnet.ui.underlay_renderer, coolnet.ui.unit_presenter
DEFAULT_WINDOW_TITLE: Final[str] = 'CoolNet-Py'
DEFAULT_WINDOW_GEOMETRY: Final[str] = '1280x800'
SNAPSHOT_POLL_INTERVAL_MS: Final[int] = 50
DEFAULT_AUTOSAVE_TIMER_MS: Final[int] = 60000
PRESSURE_UNIT_CHOICES: Final[tuple[str, ...]] = ('bar(a)', 'bar(g)', 'kPa(a)', 'kPa(g)', 'Pa')
PRESSURE_DROP_UNIT_CHOICES: Final[tuple[str, ...]] = ('kPa', 'bar', 'Pa')
TEMP_UNIT_CHOICES: Final[tuple[str, ...]] = ('°C', 'K')
TEMP_DELTA_UNIT_CHOICES: Final[tuple[str, ...]] = ('K', '°C')
LENGTH_UNIT_CHOICES: Final[tuple[str, ...]] = ('m', 'mm')
MASS_FLOW_UNIT_CHOICES: Final[tuple[str, ...]] = ('kg/h', 'kg/s', 'g/s')
UNDERLAY_OPACITY_CHOICES: Final[tuple[str, ...]] = ('10%', '20%', '30%', '40%', '50%', '55%', '60%', '70%', '80%', '90%', '100%')
class MainWindowError(ValueError)
class CoolNetMainWindow(ttk.Frame)
  def __init__(self, master: tk.Misc, *, session: ProjectSessionController | None=None, catalog_repo: CatalogRepository | None=None, autosave_interval_ms: int=DEFAULT_AUTOSAVE_TIMER_MS, enable_background_timers: bool=True) -> None
  @property def session(self) -> ProjectSessionController
  @property def catalog_repo(self) -> CatalogRepository
  @property def canvas_widget(self) -> SchematicCanvasV2
  @property def active_module_key(self) -> str
  @property def units_summary_text(self) -> str
  @property def start_panel(self) -> StartModulePanel
  @property def inspector_panel(self) -> SchematicInspectorPanel
  @property def bottom_tables_panel(self) -> SchematicBottomTablesPanel
  @property def quick_pipe_panel(self) -> QuickPipeModulePanel
  @property def fluid_panel(self) -> FluidModulePanel
  @property def fittings_panel(self) -> FittingsModulePanel
  @property def bom_panel(self) -> BomCostModulePanel
  @property def opex_panel(self) -> OpexModulePanel
  @property def compliance_panel(self) -> ComplianceModulePanel
  @property def bottom_notebook(self) -> ttk.Notebook
  @property def nodes_tree(self) -> ttk.Treeview
  @property def edges_tree(self) -> ttk.Treeview
  @property def diagnostics_tree(self) -> ttk.Treeview
  @property def inspector_buffers(self) -> dict[str, InspectorFieldBuffer]
  @property def status_text(self) -> str
  @property def diagnostic_entries(self) -> tuple[DiagnosticCenterEntry, ...]
  def notify_snapshot(self, snapshot: CoordinatorSnapshot) -> None
  def process_pending_snapshots(self) -> bool
  def destroy(self) -> None
  def switch_module(self, module_key: str) -> None
  def open_units_preferences_dialog(self) -> tk.Toplevel
  def refresh_all_views(self) -> None
  def load_zone_underlay(self, image_path: Path | str, *, opacity: float=0.55, pdf_page_index: int=0, pdf_render_dpi: float=150.0) -> ProjectUnderlaySI | None
  def toggle_zone_underlay_visibility(self, visible: bool | None=None) -> bool
  def set_zone_underlay_opacity(self, opacity: float) -> bool
  def remove_zone_underlay(self) -> bool
  def start_underlay_calibration_tool(self) -> bool
  def start_measure_ruler_tool(self) -> bool
  def calibrate_zone_underlay_from_points(self, p1_world: CanvasPoint2D, p2_world: CanvasPoint2D, real_distance_m: float) -> ProjectUnderlaySI
  def apply_ruler_length_to_selected_edge(self, edge_id: str | None=None) -> float | None
  def select_zone(self, zone_id: str) -> None
  def set_display_preferences(self, new_prefs: DisplayPreferencesSI) -> None
  def set_inspector_field_text(self, field_name: str, new_text: str) -> None
  def apply_inspector_changes(self) -> bool
  def sync_selected_edge_elbows_to_bends(self, elbow_fitting_id: str | None=None) -> bool
  def auto_size_active_zone(self, *, material_id: str | None=None) -> NetworkSizingResultSI | None
  def navigate_to_diagnostic_index(self, index: int) -> DiagnosticNavigationTarget
  def load_template(self, template_id: ProjectTemplateId | str) -> CoolNetProjectSI
  def open_project_path(self, path: Path | str, *, recovery_resolver: Callable[[OpenRecoveryInfo], RecoveryChoice] | None=None) -> CoolNetProjectSI
  def save_project_to_path(self, path: Path | str | None=None) -> Path
  def request_close(self, *, unsaved_resolver: Callable[[], str] | None=None) -> bool
  def run_quick_calculator(self) -> GuiCalculationOutput
def launch_main_window(*, project_path: Path | str | None=None, template_id: ProjectTemplateId | str | None=None) -> None

### src/coolnet/ui/module_panels.py
int: coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.network_solver, coolnet.core.pipe_solver, coolnet.core.refrigeration_diag, coolnet.core.thermo, coolnet.core.units, coolnet.project.models, coolnet.project.templates, coolnet.ui.bom_opex, coolnet.ui.quick_pipe_calc, coolnet.ui.session_controller, coolnet.ui.workbench_helpers
WORKBENCH_MODULE_KEYS: Final[tuple[str, ...]] = ('start', 'network', 'quick_pipe', 'fluid', 'fittings', 'bom', 'opex', 'compliance')
class ModulePanelError(ValueError)
class StartModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None=None, *, on_navigate_module: Callable[[str], None] | None=None, on_open_template: Callable[[ProjectTemplateId], None] | None=None, on_open_recent: Callable[[Path], None] | None=None, recent_files: Sequence[Path | str]=()) -> None
  @property def recent_files(self) -> tuple[Path, ...]
  def set_recent_files(self, paths: Sequence[Path | str]) -> None
  def trigger_module(self, key: str) -> None
  def trigger_template(self, template_id: ProjectTemplateId) -> None
  def trigger_recent(self, path: Path | str) -> None
class QuickPipeModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None, session: ProjectSessionController, catalog_repo: CatalogRepository, *, on_project_mutated: Callable[[], None] | None=None) -> None
  @property def last_output(self) -> GuiCalculationOutput | None
  def select_pipe(self, pipe_id: str) -> None
  def load_from_selected_edge(self, edge_id: str | None=None) -> bool
  def run_calculation(self) -> GuiCalculationOutput
  def apply_to_selected_edge(self, edge_id: str | None=None) -> bool
class FluidModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None, session: ProjectSessionController, *, on_project_mutated: Callable[[], None] | None=None) -> None
  def refresh_saturation_table(self) -> tuple[SaturationRowSI, ...]
  def calculate_state_point(self) -> FluidStateCalcResultSI | None
  def apply_to_active_zone(self) -> bool
class FittingsModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None, session: ProjectSessionController, catalog_repo: CatalogRepository, *, on_project_mutated: Callable[[], None] | None=None) -> None
  @property def basket_zeta_sum(self) -> float
  def convert_current_input(self) -> ValveLossConversionSI | None
  def add_converted_to_basket(self, label: str='Element') -> float
  def clear_basket(self) -> None
  def apply_sum_to_selected_edge(self, edge_id: str | None=None) -> bool
class BomCostModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None, session: ProjectSessionController, *, price_catalog: PriceCatalog | None=None) -> None
  @property def last_report(self) -> ProjectBomCostReport | None
  @property def price_catalog(self) -> PriceCatalog
  @property def live_sync(self) -> bool
  def set_live_sync(self, enabled: bool) -> None
  def refresh_bom(self) -> ProjectBomCostReport
  def on_session_updated(self) -> ProjectBomCostReport | None
  def load_catalog_from_path(self, path: Path | str) -> PriceCatalog
  def save_catalog_to_path(self, path: Path | str) -> Path
class OpexModulePanel(ttk.Frame)
  def __init__(self, master: tk.Misc | None, session: ProjectSessionController, catalog_repo: CatalogRepository, *, price_catalog: PriceCatalog | None=None, on_project_mutated: Callable[[], None] | None=None) -> None
  @property def last_comparison(self) -> OpexComparisonResult | None
  def load_from_selected_edge(self, edge_id: str | None=None) -> bool
  def run_comparison(self) -> OpexComparisonResult | None
  def apply_winner_to_selected_edge(self, edge_id: str | None=None) -> bool
def to_ascii_pl(text: str) -> str

### src/coolnet/ui/quick_pipe_calc.py
int: coolnet.catalog.factory_data, coolnet.catalog.losses, coolnet.catalog.models, coolnet.catalog.repository, coolnet.cli.main, coolnet.core.hydraulics, coolnet.core.pipe_solver, coolnet.core.secondary_fluids, coolnet.core.thermo, coolnet.core.units, coolnet.core.validation
POPULAR_REFRIGERANTS: Final[tuple[str, ...]] = ('R448A', 'R134a', 'R404A', 'R407C', 'R410A', 'R449A', 'R452A', 'R507A', 'R290', 'R600a', 'R717', 'R744', 'R1234yf', 'R1234ze(E)')
dataclass GuiCalculationInput: medium_kind: str, fluid_name: str = 'R448A', glycol_percent: float = 0.0, glycol_conc_basis: str = 'mass', pipe_id: str = '', p_in: float = 3.5, p_unit: str = 'bar(a)', p_atm_pa: float = STANDARD_ATMOSPHERE_PA, state_mode: str = 'superheat', state_value: float = 8.0, length_m: float = 25.0, elevation_change_m: float = 0.0, flow_mode: str = 'mass', flow_value: float = 160.0, flow_unit: str = 'kg/h', power_delta_t_k: float = 5.0, direction: str = 'forward', fittings: tuple[tuple[str, int], ...] = (), out_p_unit: str = 'bar(a)', out_dp_unit: str = 'kPa'
dataclass GuiCalculationOutput: ok: bool, status_level: str, headline: str, report_text: str, result: PipeSegmentRunResultSI | None = None, pipe_snapshot: PipeSnapshotSI | None = None, resolved_mass_flow_kg_s: float | None = None, resolved_glycol_mass_fraction: float | None = None, freeze_temp_c: float | None = None, freeze_margin_k: float | None = None, pipe_volume_l: float | None = None, fluid_charge_kg: float | None = None, extra_notes: tuple[str, ...] = ()
dataclass PipeComparisonRow: pipe_id: str, label: str, inner_diameter_mm: float, max_pressure_bar: float, ok: bool, status_text: str, v_max_m_s: float | None, delta_p_tot_display: float | None, unit_dp_pa_m: float | None, regime: str
def build_demo_presets(repo: CatalogRepository | None=None) -> dict[str, GuiCalculationInput]
def calculate_from_form(form: GuiCalculationInput, repo: CatalogRepository | None=None) -> GuiCalculationOutput
def verify_roundtrip_forward_backward(form: GuiCalculationInput, repo: CatalogRepository | None=None) -> tuple[bool, str]
def compare_material_pipes(form: GuiCalculationInput, material_id: str, repo: CatalogRepository | None=None) -> tuple[PipeComparisonRow, ...]

### src/coolnet/ui/schematic_canvas_v2.py
int: coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.refrigeration_diag, coolnet.project.models, coolnet.ui.canvas_geometry, coolnet.ui.canvas_widget, coolnet.ui.graph_editing, coolnet.ui.session_controller, coolnet.ui.underlay_geometry, coolnet.ui.underlay_renderer, coolnet.ui.unit_presenter, coolnet.ui.workbench_helpers
class SchematicCanvasV2Error(ValueError)
class ColorSchemeMode(StrEnum): DIAGNOSTIC='diagnostic', ZONE='zone'
class EditorToolMode(StrEnum): SELECT='select', PLACE_NODE='place_node', DRAW_EDGE='draw_edge', CALIBRATE_UNDERLAY='calibrate_underlay', MEASURE_RULER='measure_ruler'
class SchematicCanvasV2(ttk.Frame)
  def __init__(self, master: tk.Misc, session: ProjectSessionController, catalog_repo: CatalogRepository, *, width: int=800, height: int=560, grid_step: float=DEFAULT_GRID_STEP, snap_to_grid: bool=True, show_grid: bool=True, on_selection_changed: Callable[[SessionSelectionState], None] | None=None, on_project_mutated: Callable[[], None] | None=None, on_open_in_quick_pipe: Callable[[str], None] | None=None, on_open_in_fittings: Callable[[str], None] | None=None, on_status_message: Callable[[str], None] | None=None, on_calibration_points_selected: Callable[[CanvasPoint2D, CanvasPoint2D], None] | None=None, on_ruler_updated: Callable[[RulerMeasurement2D | None], None] | None=None) -> None
  @property def last_underlay_frame(self) -> RenderedUnderlayFrame | None
  def destroy(self) -> None
  @property def canvas(self) -> tk.Canvas
  @property def camera(self) -> Camera2D
  @property def tool_mode(self) -> EditorToolMode
  @property def active_palette_symbol(self) -> SchematicSymbolKind | None
  @property def color_scheme(self) -> ColorSchemeMode
  @property def show_grid(self) -> bool
  @property def snap_to_grid(self) -> bool
  @property def is_dragging(self) -> bool
  @property def active_tooltip_text(self) -> str | None
  @property def calibration_points_world(self) -> tuple[CanvasPoint2D, ...]
  @property def ruler_points_world(self) -> tuple[CanvasPoint2D, ...]
  @property def ruler_measurement(self) -> RulerMeasurement2D | None
  def set_tool_select(self) -> None
  def set_tool_calibrate_underlay(self) -> None
  def set_tool_measure_ruler(self) -> None
  def clear_calibration_points(self) -> None
  def clear_ruler(self) -> None
  def apply_underlay_calibration(self, real_distance_m: float, *, p1_world: CanvasPoint2D | None=None, p2_world: CanvasPoint2D | None=None) -> ProjectUnderlaySI
  def apply_ruler_length_to_selected_edge(self, edge_id: str | None=None) -> float
  def set_tool_place_node(self, symbol: SchematicSymbolKind) -> None
  def set_tool_draw_edge(self, source_node_id: str | None=None) -> None
  def set_color_scheme(self, mode: ColorSchemeMode) -> None
  def set_show_grid(self, enabled: bool) -> None
  def set_snap_to_grid(self, enabled: bool) -> None
  def ensure_active_zone_positions(self, *, record_history: bool=False) -> bool
  def fit_to_zone(self) -> Camera2D
  def center_on_target(self, target_kind: str, target_id: str | None) -> Camera2D
  def zoom_at_screen_point(self, zoom_factor: float, x_px: float, y_px: float) -> Camera2D
  def pan_by_pixels(self, dx_px: float, dy_px: float) -> Camera2D
  def get_label_offset(self, edge_id: str) -> CanvasPoint2D
  def set_label_offset(self, edge_id: str, offset_px: CanvasPoint2D) -> None
  def export_label_offsets(self) -> dict[str, CanvasPoint2D]
  def load_label_offsets(self, offsets: Mapping[str, CanvasPoint2D]) -> None
  def hit_test_direct(self, x_px: float, y_px: float) -> HitTestResult
  def handle_pointer_down(self, x_px: float, y_px: float, *, additive: bool=False, shift: bool=False) -> HitTestResult
  def handle_pointer_move(self, x_px: float, y_px: float, *, shift: bool=False) -> None
  def handle_pointer_up(self, x_px: float, y_px: float, *, shift: bool=False) -> None
  def build_context_menu_actions(self, x_px: float, y_px: float) -> tuple[str, ...]
  def apply_quick_fix(self, edge_id: str) -> QuickFixSuggestion | None
  def split_edge_at(self, edge_id: str, alpha: float=0.5) -> bool
  def reverse_edge(self, edge_id: str) -> bool
  def duplicate_node(self, node_id: str) -> str | None
  def delete_selected_elements(self) -> bool
  def apply_auto_layout(self) -> bool
  def redraw(self) -> None

### src/coolnet/ui/schematic_panels_v2.py
int: coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.network_topology, coolnet.core.validation, coolnet.project.models, coolnet.ui.calc_coordinator, coolnet.ui.engineering_cards, coolnet.ui.session_controller, coolnet.ui.unit_presenter, coolnet.ui.workbench_helpers
class SchematicPanelsV2Error(ValueError)
class SchematicInspectorPanel(ttk.Frame)
  def __init__(self, master: tk.Misc, session: ProjectSessionController, catalog_repo: CatalogRepository, *, on_project_mutated: Callable[[], None] | None=None, on_status_message: Callable[[str], None] | None=None) -> None
  @property def engineering_cards(self) -> EngineeringCardsSection
  @property def inspector_mode(self) -> str
  @property def inspector_buffers(self) -> dict[str, InspectorFieldBuffer]
  @property def current_quick_fix(self) -> QuickFixSuggestion | None
  def destroy(self) -> None
  def refresh(self) -> None
  def on_preferences_changed(self, old_prefs: DisplayPreferencesSI, new_prefs: DisplayPreferencesSI) -> None
  def set_field_text(self, field_name: str, new_text: str) -> None
  def apply_changes(self) -> bool
  def apply_quick_fix(self) -> QuickFixSuggestion | None
  def focus_field(self, field_name: str) -> bool
class SchematicBottomTablesPanel(ttk.Frame)
  def __init__(self, master: tk.Misc, session: ProjectSessionController, *, on_selection_changed: Callable[[SessionSelectionState], None] | None=None, on_center_target: Callable[[str, str | None], None] | None=None, on_diagnostic_navigated: Callable[[DiagnosticNavigationTarget], None] | None=None) -> None
  @property def notebook(self) -> ttk.Notebook
  @property def nodes_tree(self) -> ttk.Treeview
  @property def edges_tree(self) -> ttk.Treeview
  @property def diagnostics_tree(self) -> ttk.Treeview
  @property def diagnostic_entries(self) -> tuple[DiagnosticCenterEntry, ...]
  def refresh(self) -> None
  def sort_tree_by_column(self, tree: ttk.Treeview, column: str, *, descending: bool | None=None) -> bool
  def navigate_to_diagnostic_index(self, index: int) -> DiagnosticNavigationTarget

### src/coolnet/ui/session_controller.py
int: coolnet.project.history, coolnet.project.models, coolnet.project.persistence, coolnet.project.runner, coolnet.ui.calc_coordinator, coolnet.ui.unit_presenter
DEFAULT_AUTOSAVE_INTERVAL_S: Final[float] = 60.0
class SessionControllerError(ValueError)
class RecoveryChoice(StrEnum): OPEN_MAIN='open_main', RESTORE_AUTOSAVE='restore_autosave', DISCARD_AUTOSAVE_AND_OPEN_MAIN='discard_autosave_and_open_main'
dataclass OpenRecoveryInfo: project_path: Path, autosave_path: Path, has_autosave: bool, autosave_is_newer: bool
dataclass SessionSelectionState: active_zone_id: str | None = None, selected_node_ids: tuple[str, ...] = (), selected_edge_ids: tuple[str, ...] = (), focused_field: str | None = None
dataclass DiagnosticNavigationTarget: zone_id: str, target_kind: DiagnosticTargetKind, target_id: str | None, field_name: str, selection: SessionSelectionState
class ProjectSessionController
  def __init__(self, initial_project: CoolNetProjectSI | None=None, *, project_path: Path | str | None=None, max_history_depth: int=DEFAULT_HISTORY_MAX_DEPTH, debounce_s: float=DEFAULT_DEBOUNCE_S, zone_evaluator: Callable[[ProjectZoneSI], ZoneCalculationReportSI]=evaluate_project_zone_si, on_snapshot: Callable[[CoordinatorSnapshot], None] | None=None, auto_calculate_on_init: bool=True) -> None
  @property def project(self) -> CoolNetProjectSI
  @property def project_path(self) -> Path | None
  @property def revision_id(self) -> int
  @property def is_dirty(self) -> bool
  @property def can_undo(self) -> bool
  @property def can_redo(self) -> bool
  @property def undo_entries(self) -> tuple[HistoryEntry, ...]
  @property def redo_entries(self) -> tuple[HistoryEntry, ...]
  @property def selection(self) -> SessionSelectionState
  @property def active_zone_id(self) -> str | None
  @property def coordinator(self) -> CalculationCoordinator
  @property def last_autosave_revision_id(self) -> int | None
  def apply_project_edit(self, operation: Callable[[CoolNetProjectSI], CoolNetProjectSI], description: str, *, immediate_calc: bool=False) -> CoolNetProjectSI
  def apply_zone_edit(self, zone_id: str, operation: Callable[[ProjectZoneSI], ProjectZoneSI], description: str, *, immediate_calc: bool=False) -> CoolNetProjectSI
  def update_display_preferences(self, new_preferences: DisplayPreferencesSI, *, description: str='Change display preferences') -> CoolNetProjectSI
  @contextmanager def transaction(self, description: str) -> Iterator[None]
  def undo(self, *, immediate_calc: bool=False) -> CoolNetProjectSI
  def redo(self, *, immediate_calc: bool=False) -> CoolNetProjectSI
  def set_active_zone(self, zone_id: str | None) -> SessionSelectionState
  def set_selection(self, *, node_ids: Sequence[str]=(), edge_ids: Sequence[str]=(), focused_field: str | None=None) -> SessionSelectionState
  def navigate_to_diagnostic(self, entry: DiagnosticCenterEntry) -> DiagnosticNavigationTarget
  def calc_snapshot(self) -> CoordinatorSnapshot
  def wait_for_calculations(self, timeout: float | None=5.0) -> CoordinatorSnapshot
  def build_zone_presentation_view(self, zone_id: str | None=None) -> ZonePresentationView
  def new_project(self, project: CoolNetProjectSI | None=None, *, immediate_calc: bool=True) -> CoolNetProjectSI
  def open_project(self, path: Path | str, *, recovery_choice: RecoveryChoice=RecoveryChoice.OPEN_MAIN, immediate_calc: bool=True) -> CoolNetProjectSI
  def save(self) -> Path
  def save_as(self, path: Path | str) -> Path
  def run_autosave_if_needed(self) -> Path | None
  def close(self, *, discard_unsaved: bool=False) -> None
def inspect_project_recovery(path: Path | str) -> OpenRecoveryInfo

### src/coolnet/ui/underlay_geometry.py
int: coolnet.project.models, coolnet.ui.canvas_geometry
MIN_CALIBRATION_WORLD_DIST: Final[float] = 1e-06
MAX_RENDER_BUFFER_DIM_PX: Final[int] = 4096
class UnderlayGeometryError(ValueError)
dataclass UnderlaySpec2D: image_path: str, image_width_px: int, image_height_px: int, origin_world: CanvasPoint2D = CanvasPoint2D(0.0, 0.0), world_units_per_image_px: float = 1.0, meters_per_world_unit: float | None = None, opacity: float = 0.55, visible: bool = True, locked: bool = True, pdf_page_index: int = 0, pdf_render_dpi: float = 150.0
dataclass UnderlayViewportCrop: crop_left_px: int, crop_top_px: int, crop_right_px: int, crop_bottom_px: int, screen_x_px: float, screen_y_px: float, target_width_px: int, target_height_px: int
dataclass RulerMeasurement2D: points_world: tuple[CanvasPoint2D, ...], segment_lengths_world: tuple[float, ...], total_world_length: float, total_physical_length_m: float | None, is_calibrated: bool
def validate_underlay_spec(spec: UnderlaySpec2D) -> UnderlaySpec2D
def underlay_world_bounds(spec: UnderlaySpec2D) -> CanvasRect2D
def image_px_to_world(spec: UnderlaySpec2D, u_px: float, v_px: float) -> CanvasPoint2D
def world_to_image_px(spec: UnderlaySpec2D, point_world: CanvasPoint2D) -> CanvasPoint2D
def calibrate_underlay_from_two_points(spec: UnderlaySpec2D, p1_world: CanvasPoint2D, p2_world: CanvasPoint2D, real_distance_m: float) -> UnderlaySpec2D
def compute_underlay_viewport_crop(camera: Camera2D, spec: UnderlaySpec2D, viewport_width_px: float, viewport_height_px: float, *, max_buffer_dim_px: int=MAX_RENDER_BUFFER_DIM_PX) -> UnderlayViewportCrop | None
def measure_polyline_length(points_world: Sequence[CanvasPoint2D], *, meters_per_world_unit: float | None=None) -> RulerMeasurement2D
def underlay_spec_to_dict(spec: UnderlaySpec2D) -> dict[str, Any]
def underlay_spec_from_dict(payload: Mapping[str, Any]) -> UnderlaySpec2D

### src/coolnet/ui/underlay_renderer.py
int: coolnet.ui.canvas_geometry, coolnet.ui.underlay_geometry
ext: PIL, pypdfium2
MAX_PDF_RENDER_DIM_PX: Final[int] = 6000
class UnderlayRenderStatus(StrEnum): RENDERED='rendered', HIDDEN_OR_OUT_OF_VIEW='hidden_or_out_of_view', MISSING_FILE='missing_file', LOAD_ERROR='load_error'
dataclass UnderlayImageInfo: path: str, width_px: int, height_px: int, page_count: int = 1
dataclass RenderedUnderlayFrame: status: UnderlayRenderStatus, crop: UnderlayViewportCrop | None = None, rgba_image: Image.Image | None = None, message_ascii_pl: str = ''
class UnderlayCanvasRenderer
  def __init__(self) -> None
  @property def last_photo_image(self) -> ImageTk.PhotoImage | None
  def invalidate(self) -> None
  def render_frame(self, camera: Camera2D, spec: UnderlaySpec2D, viewport_width_px: float, viewport_height_px: float, *, base_dir: Path | str | None=None, max_buffer_dim_px: int=MAX_RENDER_BUFFER_DIM_PX) -> RenderedUnderlayFrame
  def render_to_canvas(self, canvas: tk.Canvas, camera: Camera2D, spec: UnderlaySpec2D, viewport_width_px: float, viewport_height_px: float, *, base_dir: Path | str | None=None, tag: str='underlay') -> RenderedUnderlayFrame
def get_pdf_page_count(pdf_path: Path | str) -> int
def probe_underlay_image_size(image_path: Path | str, *, pdf_page_index: int=0, pdf_render_dpi: float=150.0) -> UnderlayImageInfo

### src/coolnet/ui/unit_presenter.py
int: coolnet.core.network_diagnostics, coolnet.core.network_solver, coolnet.core.refrigeration_diag, coolnet.core.units, coolnet.core.validation, coolnet.project.models, coolnet.project.runner
class UnitPresenterError(ValueError)
class DisplayQuantityKind(StrEnum): PRESSURE_STATE='pressure_state', PRESSURE_DROP='pressure_drop', TEMPERATURE='temperature', TEMP_DELTA='temp_delta', LENGTH='length', DIAMETER='diameter', MASS_FLOW='mass_flow', POWER='power', VELOCITY='velocity', ENTHALPY='enthalpy', DENSITY='density'
class VisualDiagnosticLevel(IntEnum): INACTIVE_OR_DRAFT=0, OK=1, CRITICAL_PATH=2, WARNING=3, CRITICAL_ALARM=4
dataclass InspectorFieldBuffer: field_name: str, kind: DisplayQuantityKind, original_si: float, display_text: str, unit_symbol: str, is_edited: bool = False
dataclass ElementVisualStyle: level: VisualDiagnosticLevel, color_hex: str, line_width_px: float, dashed: bool, has_error_badge: bool
dataclass EdgeCanvasLabelView: edge_id: str, pipe_label: str, velocity_text: str | None, delta_p_text: str | None, delta_t_sat_text: str | None, compact_text: str
dataclass NodeTableRowView: node_id: str, label: str, role: str, elevation_display: str, pressure_display: str, temperature_display: str, mass_flow_display: str, visual_level: VisualDiagnosticLevel
dataclass EdgeTableRowView: edge_id: str, source_node_id: str, target_node_id: str, pipe_label: str, inner_diameter_display: str, length_display: str, mass_flow_display: str, velocity_display: str, delta_p_tot_display: str, delta_t_sat_display: str, visual_level: VisualDiagnosticLevel
dataclass ZonePresentationView: zone_id: str, node_styles: tuple[tuple[str, ElementVisualStyle], ...], edge_styles: tuple[tuple[str, ElementVisualStyle], ...], edge_labels: tuple[EdgeCanvasLabelView, ...], node_rows: tuple[NodeTableRowView, ...], edge_rows: tuple[EdgeTableRowView, ...], node_tooltips: tuple[tuple[str, str], ...], edge_tooltips: tuple[tuple[str, str], ...]
  def get_node_style(self, node_id: str) -> ElementVisualStyle
  def get_edge_style(self, edge_id: str) -> ElementVisualStyle
  def get_edge_label(self, edge_id: str) -> EdgeCanvasLabelView
  def get_node_tooltip(self, node_id: str) -> str
  def get_edge_tooltip(self, edge_id: str) -> str
def unit_for_kind(kind: DisplayQuantityKind, prefs: DisplayPreferencesSI) -> str
def validate_p_atm_pa(p_atm_pa: float) -> float
def parse_localized_float(raw_text: str) -> float
def si_to_display_value(value_si: float, kind: DisplayQuantityKind, prefs: DisplayPreferencesSI) -> float
def display_value_to_si(display_value: float, kind: DisplayQuantityKind, prefs: DisplayPreferencesSI) -> float
def display_text_to_si(raw_text: str, kind: DisplayQuantityKind, prefs: DisplayPreferencesSI) -> float
def format_number_for_input(value: float, *, precision: int=6) -> str
def format_quantity_display(value_si: float | None, kind: DisplayQuantityKind, prefs: DisplayPreferencesSI, *, decimals: int=3, empty_placeholder: str='-') -> str
def create_inspector_field(field_name: str, original_si: float, kind: DisplayQuantityKind, prefs: DisplayPreferencesSI, *, precision: int=6) -> InspectorFieldBuffer
def edit_inspector_field_text(field: InspectorFieldBuffer, new_text: str) -> InspectorFieldBuffer
def refresh_inspector_field_units(field: InspectorFieldBuffer, old_prefs: DisplayPreferencesSI, new_prefs: DisplayPreferencesSI, *, precision: int=6) -> InspectorFieldBuffer
def resolve_inspector_field_si(field: InspectorFieldBuffer, prefs: DisplayPreferencesSI) -> float
def style_for_visual_level(level: VisualDiagnosticLevel) -> ElementVisualStyle
def classify_edge_visual_level(edge_id: str, zone_report: ZoneCalculationReportSI | None) -> VisualDiagnosticLevel
def classify_node_visual_level(node_id: str, zone: ProjectZoneSI, zone_report: ZoneCalculationReportSI | None) -> VisualDiagnosticLevel
def build_zone_presentation(zone: ProjectZoneSI, prefs: DisplayPreferencesSI, zone_report: ZoneCalculationReportSI | None=None) -> ZonePresentationView

### src/coolnet/ui/workbench_helpers.py
int: coolnet.catalog.losses, coolnet.catalog.models, coolnet.catalog.repository, coolnet.core.network_topology, coolnet.core.refrigeration_diag, coolnet.core.thermo, coolnet.project.element_params, coolnet.project.models, coolnet.project.runner, coolnet.ui.canvas_geometry, coolnet.ui.unit_presenter
class WorkbenchHelperError(ValueError)
class SchematicSymbolKind(StrEnum): EVAPORATOR='evaporator', COMPRESSOR='compressor', CONDENSER='condenser', TEE='tee', VALVE='valve'
dataclass TwoLineEdgeLabel: line1: str, line2: str, full_text: str
dataclass LabelPlacement2D: center_px: CanvasPoint2D, bbox_px: CanvasRect2D, collided_before_clamp: bool
dataclass QuickFixSuggestion: edge_id: str, step_direction: int, current_pipe: PipeSnapshotSI, suggested_pipe: PipeSnapshotSI, button_text_ascii_pl: str, reason_ascii_pl: str
dataclass SaturationRowSI: p_sat_pa: float, t_bubble_k: float, t_dew_k: float, glide_k: float, rho_liq_kg_m3: float, rho_vap_kg_m3: float, h_latent_j_kg: float
dataclass FluidStateCalcResultSI: fluid: str, p_abs_pa: float, t_k: float, rho_kg_m3: float, h_j_kg: float, s_j_kg_k: float, quality: float | None, phase: PhaseRegion, t_bubble_k: float | None, t_dew_k: float | None, superheat_k: float | None, subcooling_k: float | None
dataclass ValveLossConversionSI: inner_diameter_m: float, friction_factor: float, zeta: float, kv_m3_h: float | None, leq_m: float, leq_over_d: float
def role_to_ascii_pl(role: NodeRole) -> str
def zone_type_to_ascii_pl(zone_type: PipelineZone) -> str
def visual_level_to_ascii_pl(level: VisualDiagnosticLevel) -> str
def symbol_kind_to_ascii_pl(symbol: SchematicSymbolKind) -> str
def default_role_for_symbol(symbol: SchematicSymbolKind, zone_type: PipelineZone) -> NodeRole
def infer_node_symbol_kind(node: ProjectNodeSI, zone_type: PipelineZone) -> SchematicSymbolKind
def snap_angle_45(anchor: CanvasPoint2D, target: CanvasPoint2D) -> CanvasPoint2D
def format_two_line_edge_label(label_view: EdgeCanvasLabelView, level: VisualDiagnosticLevel) -> TwoLineEdgeLabel
def compute_edge_label_placement(polyline_px: Sequence[CanvasPoint2D], viewport_width_px: float, viewport_height_px: float, *, obstacle_rects_px: Sequence[CanvasRect2D]=(), user_offset_px: CanvasPoint2D=_DEFAULT_USER_OFFSET_PX, label_width_px: float=168.0, label_height_px: float=34.0, perp_offset_px: float=20.0, margin_px: float=6.0) -> LabelPlacement2D
def compute_edge_cumulative_dp_pa(edge_id: str, zone_report: ZoneCalculationReportSI | None) -> float | None
def suggest_quick_fix_pipe(zone: ProjectZoneSI, edge_id: str, zone_report: ZoneCalculationReportSI | None, repo: CatalogRepository) -> QuickFixSuggestion | None
def apply_pipe_to_edge(zone: ProjectZoneSI, edge_id: str, new_pipe: PipeSnapshotSI) -> ProjectZoneSI
def insert_palette_node(zone: ProjectZoneSI, symbol: SchematicSymbolKind, position: CanvasPoint2D, *, node_id: str | None=None, label: str | None=None, elevation_m: float | None=0.0) -> tuple[ProjectZoneSI, ProjectNodeSI]
def connect_nodes_direct(zone: ProjectZoneSI, source_node_id: str, target_node_id: str, pipe: PipeSnapshotSI, *, length_m: float=10.0, waypoints: Sequence[CanvasPoint2D]=(), edge_id: str | None=None) -> tuple[ProjectZoneSI, ProjectEdgeSI]
def reverse_zone_edge(zone: ProjectZoneSI, edge_id: str) -> ProjectZoneSI
def duplicate_zone_node(zone: ProjectZoneSI, node_id: str, *, offset: CanvasPoint2D=_DEFAULT_DUPLICATE_OFFSET_PX) -> tuple[ProjectZoneSI, ProjectNodeSI]
def build_saturation_table_si(fluid_name: str, *, t_min_k: float=243.15, t_max_k: float=323.15, step_k: float=5.0, reference: SaturationReference=SaturationReference.DEW) -> tuple[SaturationRowSI, ...]
def evaluate_fluid_point_si(fluid_name: str, p_abs_pa: float, *, t_k: float | None=None, superheat_k: float | None=None, subcooling_k: float | None=None) -> FluidStateCalcResultSI
def convert_local_loss_metrics_si(inner_diameter_m: float, *, roughness_m: float=1.5e-06, friction_factor: float | None=None, zeta: float | None=None, kv_m3_h: float | None=None, leq_m: float | None=None, leq_over_d: float | None=None) -> ValveLossConversionSI
