"""Level-B readiness validation and calculation bridge for CoolNet projects (SI units)."""

from dataclasses import dataclass
from enum import StrEnum

from coolnet.catalog.models import ChemicalIncompatibilityError, check_material_compatibility
from coolnet.core.hydraulics import HydraulicsError
from coolnet.core.network_balance import NetworkBalanceError
from coolnet.core.network_diagnostics import (
    NetworkDiagnosticsError,
    ZoneNetworkDiagnosticsResultSI,
    evaluate_zone_network_diagnostics_si,
)
from coolnet.core.network_solver import (
    NetworkPressureMode,
    NetworkSolverError,
    ZoneNetworkSolverInputSI,
    ZoneNetworkSolverResultSI,
    solve_zone_network_si,
)
from coolnet.core.network_topology import (
    NetworkEdgeInputSI,
    NetworkNodeInputSI,
    NetworkTopologyError,
    ValidatedZoneNetworkSI,
    ZoneNetworkInputSI,
    validate_zone_network_si,
)
from coolnet.core.refrigeration_diag import PipelineZone, RefrigerationDiagError
from coolnet.core.secondary_fluids import SecondaryFluidError
from coolnet.core.thermo import ThermoError
from coolnet.core.validation import InputValidationError, ValidationIssue, ValidationSeverity
from coolnet.project.models import CoolNetProjectSI, ProjectZoneSI

_KNOWN_ROOT_PRESSURE_MODES = (
    NetworkPressureMode.DIVERGING_KNOWN_ROOT,
    NetworkPressureMode.CONVERGING_KNOWN_ROOT,
)
_LEAF_LIMIT_PRESSURE_MODES = (
    NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
    NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
)


class ZoneRunStatus(StrEnum):
    """Execution status for a single project zone."""

    SOLVED = "solved"
    NOT_READY = "not_ready"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class ZoneCalculationReportSI:
    """Isolated calculation report for a single project zone."""

    zone_id: str
    zone_name: str
    zone_type: PipelineZone
    status: ZoneRunStatus
    validated_network: ValidatedZoneNetworkSI | None = None
    solution: ZoneNetworkSolverResultSI | None = None
    diagnostics: ZoneNetworkDiagnosticsResultSI | None = None
    issues: tuple[ValidationIssue, ...] = ()
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class ProjectCalculationReportSI:
    """Aggregated calculation report across all zones in a CoolNet project."""

    project_id: str
    project_name: str
    zone_reports: tuple[ZoneCalculationReportSI, ...]
    solved_count: int
    not_ready_count: int
    failed_count: int
    is_all_solved: bool
    is_all_diagnostics_ok: bool

    def get_zone_report(self, zone_id: str) -> ZoneCalculationReportSI:
        """Return calculation report for the specified zone_id or raise KeyError."""
        for report in self.zone_reports:
            if report.zone_id == zone_id:
                return report
        raise KeyError(f"Zone report not found for zone_id={zone_id!r}.")


def _deduplicate_issues(
    *issue_groups: tuple[ValidationIssue, ...],
) -> tuple[ValidationIssue, ...]:
    """Merge validation issue tuples while preserving order and removing exact duplicates."""
    seen: set[tuple[str, str, str, ValidationSeverity]] = set()
    unique: list[ValidationIssue] = []
    for group in issue_groups:
        for issue in group:
            key = (issue.field, issue.code, issue.message, issue.severity)
            if key not in seen:
                seen.add(key)
                unique.append(issue)
    return tuple(unique)


def check_zone_readiness_si(zone: ProjectZoneSI) -> tuple[ValidationIssue, ...]:
    """Perform Level-B readiness checks for a project zone without invoking thermo backends."""
    issues: list[ValidationIssue] = []

    has_fluid = zone.fluid_name is not None and bool(zone.fluid_name.strip())
    has_secondary = zone.secondary_fluid is not None
    if not has_fluid and not has_secondary:
        issues.append(
            ValidationIssue(
                field="medium",
                code="missing_medium",
                message="Zone must specify either fluid_name or secondary_fluid.",
                severity=ValidationSeverity.ERROR,
            )
        )
    elif zone.fluid_name is not None and has_secondary:
        issues.append(
            ValidationIssue(
                field="medium",
                code="ambiguous_medium",
                message="Zone cannot specify both fluid_name and secondary_fluid.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if len(zone.nodes) < 2:
        issues.append(
            ValidationIssue(
                field="nodes",
                code="missing_nodes",
                message="Zone requires at least 2 nodes before network calculation.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if len(zone.edges) < 1:
        issues.append(
            ValidationIssue(
                field="edges",
                code="missing_edges",
                message="Zone requires at least 1 edge before network calculation.",
                severity=ValidationSeverity.ERROR,
            )
        )

    calc = zone.calculation
    if not calc.leaf_flows:
        issues.append(
            ValidationIssue(
                field="calculation.leaf_flows",
                code="missing_leaf_flows",
                message="Zone calculation requires at least one leaf mass flow boundary.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if calc.pressure_mode in _KNOWN_ROOT_PRESSURE_MODES and calc.root_pressure_pa is None:
        issues.append(
            ValidationIssue(
                field="calculation.root_pressure_pa",
                code="missing_root_pressure",
                message="Selected pressure mode requires root_pressure_pa.",
                severity=ValidationSeverity.ERROR,
            )
        )

    if calc.pressure_mode in _LEAF_LIMIT_PRESSURE_MODES and not calc.leaf_pressure_limits:
        issues.append(
            ValidationIssue(
                field="calculation.leaf_pressure_limits",
                code="missing_leaf_pressure_limits",
                message="Selected pressure mode requires at least one leaf pressure limit.",
                severity=ValidationSeverity.ERROR,
            )
        )

    return tuple(issues)


def build_zone_network_input_si(zone: ProjectZoneSI) -> ZoneNetworkInputSI:
    """Map a ProjectZoneSI into a stateless ZoneNetworkInputSI, stripping 2D canvas geometry."""
    nodes = tuple(
        NetworkNodeInputSI(
            node_id=node.node_id,
            role=node.role,
            label=node.label,
            elevation_m=node.elevation_m,
        )
        for node in zone.nodes
    )
    edges = tuple(
        NetworkEdgeInputSI(
            edge_id=edge.edge_id,
            source_node_id=edge.source_node_id,
            target_node_id=edge.target_node_id,
            pipe=edge.pipe,
            length_m=edge.length_m,
            elevation_change_m=edge.elevation_change_m,
            fittings=edge.fittings,
            area_changes=edge.area_changes,
            zeta_extra=edge.zeta_extra,
            ambient_heat_w=edge.ambient_heat_w,
        )
        for edge in zone.edges
    )
    return ZoneNetworkInputSI(
        zone=zone.zone_type,
        nodes=nodes,
        edges=edges,
        fluid_name=zone.fluid_name,
        secondary_fluid=zone.secondary_fluid,
        archetype_hint=zone.archetype_hint,
    )


def evaluate_project_zone_si(zone: ProjectZoneSI) -> ZoneCalculationReportSI:
    """Validate, solve, and diagnose a single project zone with full error isolation."""
    readiness_issues = check_zone_readiness_si(zone)
    if readiness_issues:
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.NOT_READY,
            issues=readiness_issues,
            error_message="; ".join(issue.message for issue in readiness_issues),
        )

    if zone.fluid_name is not None:
        chem_issues: list[ValidationIssue] = []
        for edge in zone.edges:
            try:
                check_material_compatibility(
                    edge.pipe.incompatible_fluids,
                    zone.fluid_name,
                    material_name=edge.pipe.material_name,
                )
            except ChemicalIncompatibilityError as exc:
                chem_issues.append(
                    ValidationIssue(
                        field=f"edges.{edge.edge_id}",
                        code="chemical_incompatibility",
                        message=str(exc),
                        severity=ValidationSeverity.ERROR,
                    )
                )
        if chem_issues:
            chem_tuple = tuple(chem_issues)
            return ZoneCalculationReportSI(
                zone_id=zone.zone_id,
                zone_name=zone.name,
                zone_type=zone.zone_type,
                status=ZoneRunStatus.FAILED,
                issues=chem_tuple,
                error_message="; ".join(issue.message for issue in chem_tuple),
            )

    network_input = build_zone_network_input_si(zone)
    try:
        validated = validate_zone_network_si(network_input)
    except NetworkTopologyError as exc:
        topo_issues = (
            tuple(exc.issues)
            if exc.issues
            else (
                ValidationIssue(
                    field="topology",
                    code="invalid_topology",
                    message=str(exc),
                    severity=ValidationSeverity.ERROR,
                ),
            )
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.NOT_READY,
            issues=topo_issues,
            error_message=str(exc),
        )

    calc = zone.calculation
    solver_input = ZoneNetworkSolverInputSI(
        network=validated,
        pressure_mode=calc.pressure_mode,
        leaf_flows=calc.leaf_flows,
        root_pressure_pa=calc.root_pressure_pa,
        root_thermal=calc.root_thermal,
        leaf_thermal_specs=calc.leaf_thermal_specs,
        leaf_pressure_limits=calc.leaf_pressure_limits,
        root_check_mass_flow_kg_s=calc.root_check_mass_flow_kg_s,
        part_load_mode=calc.part_load_mode,
        zone_min_load_fraction=calc.zone_min_load_fraction,
        auto_node_area_changes=calc.auto_node_area_changes,
        pressure_tol_pa=calc.pressure_tol_pa,
        enthalpy_tol_j_kg=calc.enthalpy_tol_j_kg,
        max_iterations=calc.max_iterations,
    )

    solution: ZoneNetworkSolverResultSI | None = None
    try:
        solution = solve_zone_network_si(solver_input)
        diagnostics = evaluate_zone_network_diagnostics_si(
            network=validated,
            solution=solution,
            criteria=calc.criteria_override,
            zone_max_delta_t_sat_k=calc.zone_max_delta_t_sat_k,
        )
    except (NetworkBalanceError, InputValidationError) as exc:
        exc_issues = (
            tuple(exc.issues)
            if exc.issues
            else (
                ValidationIssue(
                    field="zone",
                    code="calculation_failed",
                    message=str(exc),
                    severity=ValidationSeverity.ERROR,
                ),
            )
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.FAILED,
            validated_network=validated,
            solution=solution,
            issues=exc_issues,
            error_message=str(exc),
        )
    except (
        NetworkSolverError,
        NetworkDiagnosticsError,
        ThermoError,
        SecondaryFluidError,
        HydraulicsError,
        RefrigerationDiagError,
    ) as exc:
        failure_issue = ValidationIssue(
            field="zone",
            code="calculation_failed",
            message=str(exc),
            severity=ValidationSeverity.ERROR,
        )
        return ZoneCalculationReportSI(
            zone_id=zone.zone_id,
            zone_name=zone.name,
            zone_type=zone.zone_type,
            status=ZoneRunStatus.FAILED,
            validated_network=validated,
            solution=solution,
            issues=(failure_issue,),
            error_message=str(exc),
        )

    merged_issues = _deduplicate_issues(
        validated.warnings,
        solution.warnings,
        diagnostics.issues,
    )
    return ZoneCalculationReportSI(
        zone_id=zone.zone_id,
        zone_name=zone.name,
        zone_type=zone.zone_type,
        status=ZoneRunStatus.SOLVED,
        validated_network=validated,
        solution=solution,
        diagnostics=diagnostics,
        issues=merged_issues,
        error_message=None,
    )


def evaluate_project_si(project: CoolNetProjectSI) -> ProjectCalculationReportSI:
    """Evaluate all zones in a project independently and aggregate summary counters."""
    zone_reports = tuple(evaluate_project_zone_si(zone) for zone in project.zones)
    solved_count = sum(1 for report in zone_reports if report.status == ZoneRunStatus.SOLVED)
    not_ready_count = sum(1 for report in zone_reports if report.status == ZoneRunStatus.NOT_READY)
    failed_count = sum(1 for report in zone_reports if report.status == ZoneRunStatus.FAILED)
    is_all_solved = not_ready_count == 0 and failed_count == 0
    is_all_diagnostics_ok = is_all_solved and all(
        report.diagnostics is not None and report.diagnostics.is_all_ok
        for report in zone_reports
    )
    return ProjectCalculationReportSI(
        project_id=project.metadata.project_id,
        project_name=project.metadata.name,
        zone_reports=zone_reports,
        solved_count=solved_count,
        not_ready_count=not_ready_count,
        failed_count=failed_count,
        is_all_solved=is_all_solved,
        is_all_diagnostics_ok=is_all_diagnostics_ok,
    )