"""Bezstanowa analiza i diagnostyka rozwiazanej strefy sieci rurociagowej w ukladzie SI."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from coolnet.catalog.models import check_pipe_pressure_limit
from coolnet.core.network_solver import (
    NetworkPressureMode,
    SolvedNetworkEdgeSI,
    ZoneNetworkSolverResultSI,
)
from coolnet.core.network_topology import (
    RootToLeafPathSI,
    TreeArchetype,
    ValidatedNetworkEdgeSI,
    ValidatedZoneNetworkSI,
)
from coolnet.core.refrigeration_diag import (
    PipelineZone,
    SegmentDiagnosticsResultSI,
    ZoneDesignCriteriaSI,
    default_zone_criteria_si,
    evaluate_pipe_segment_diagnostics_si,
)
from coolnet.core.thermo import (
    SaturationReference,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
)
from coolnet.core.validation import ValidationIssue, ValidationSeverity

PATH_DP_TIE_TOL_PA: Final[float] = 0.1


class NetworkDiagnosticsError(ValueError):
    """Blad niezgodnosci topologii z rozwiazaniem solvera lub blednych parametrow diagnostyki."""


@dataclass(frozen=True, slots=True)
class PathSummarySI:
    """Podsumowanie hydrauliczno-termodynamiczne pojedynczej sciezki korzen-lisc w ukladzie SI."""

    leaf_node_id: str
    is_active: bool
    node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    total_length_m: float
    total_elevation_change_m: float
    p_start_pa: float
    p_end_pa: float
    delta_p_friction_pa: float
    delta_p_tot_pa: float
    pressure_reserve_pa: float | None
    delta_t_sat_tot_k: float | None
    delta_t_sat_friction_k: float | None
    outlet_subcooling_k: float | None


@dataclass(frozen=True, slots=True)
class EdgeDiagnosticsSummarySI:
    """Podsumowanie objetosci, ladunku masy, wytrzymalosci i diagnostyki odcinka sieci w SI."""

    edge_id: str
    is_active: bool
    internal_volume_m3: float
    mean_density_kg_m3: float
    fluid_charge_kg: float
    max_operating_pressure_pa: float
    is_pressure_rating_ok: bool
    segment_diagnostics: SegmentDiagnosticsResultSI | None
    is_edge_ok: bool
    issues: tuple[ValidationIssue, ...]


@dataclass(frozen=True, slots=True)
class ZoneNetworkDiagnosticsResultSI:
    """Kompletny wynik diagnostyki strefy sieci rurociagowej w ukladzie SI."""

    zone: PipelineZone
    archetype: TreeArchetype
    pressure_mode: NetworkPressureMode
    criteria: ZoneDesignCriteriaSI
    zone_max_delta_t_sat_k: float | None
    paths: tuple[PathSummarySI, ...]
    critical_path: PathSummarySI
    min_subcooling_leaf_id: str | None
    min_subcooling_out_k: float | None
    edge_summaries: tuple[EdgeDiagnosticsSummarySI, ...]
    total_internal_volume_m3: float
    total_fluid_charge_kg: float
    is_zone_delta_t_sat_ok: bool
    is_all_ok: bool
    issues: tuple[ValidationIssue, ...]

    def get_path(self, leaf_node_id: str) -> PathSummarySI:
        """Zwraca podsumowanie sciezki dla podanego ID liscia lub rzuca KeyError."""
        for path in self.paths:
            if path.leaf_node_id == leaf_node_id:
                return path
        raise KeyError(f"Nieznany lisc sciezki: {leaf_node_id!r}")

    def get_edge_summary(self, edge_id: str) -> EdgeDiagnosticsSummarySI:
        """Zwraca podsumowanie diagnostyczne dla podanego ID krawedzi lub rzuca KeyError."""
        for summary in self.edge_summaries:
            if summary.edge_id == edge_id:
                return summary
        raise KeyError(f"Nieznana krawedz sieci: {edge_id!r}")


def _validate_inputs(
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    criteria: ZoneDesignCriteriaSI | None,
    zone_max_delta_t_sat_k: float | None,
) -> float | None:
    if network.zone != solution.zone:
        raise NetworkDiagnosticsError(
            f"Niezgodnosc strefy: network.zone={network.zone} vs solution.zone={solution.zone}."
        )
    if network.archetype != solution.archetype:
        raise NetworkDiagnosticsError(
            f"Niezgodnosc archetypu: {network.archetype} vs {solution.archetype}."
        )
    if network.root_node_id != solution.root_node_id:
        raise NetworkDiagnosticsError(
            f"Niezgodnosc korzenia: {network.root_node_id!r} vs {solution.root_node_id!r}."
        )

    net_nodes = {node.node_id for node in network.nodes}
    sol_nodes = {node.node_id for node in solution.nodes}
    if net_nodes != sol_nodes:
        raise NetworkDiagnosticsError("Zbiory node_id w network i solution sa niezgodne.")

    net_edges = {edge.edge_id for edge in network.edges}
    sol_edges = {edge.edge_id for edge in solution.edges}
    if net_edges != sol_edges:
        raise NetworkDiagnosticsError("Zbiory edge_id w network i solution sa niezgodne.")

    for topo_edge in network.edges:
        sol_edge = solution.get_edge(topo_edge.edge_id)
        if (
            topo_edge.source_node_id != sol_edge.source_node_id
            or topo_edge.target_node_id != sol_edge.target_node_id
        ):
            raise NetworkDiagnosticsError(
                f"Niezgodnosc koncow krawedzi {topo_edge.edge_id!r} miedzy topologia a solverem."
            )

    if not network.paths:
        raise NetworkDiagnosticsError("Topologia sieci nie zawiera zadnej sciezki korzen-lisc.")

    if criteria is not None and criteria.zone != network.zone:
        raise NetworkDiagnosticsError(
            f"Kryteria strefowe ({criteria.zone}) nie pasuja do strefy sieci ({network.zone})."
        )

    if zone_max_delta_t_sat_k is None:
        return None
    if (
        isinstance(zone_max_delta_t_sat_k, bool)
        or not isinstance(zone_max_delta_t_sat_k, (int, float))
        or not math.isfinite(zone_max_delta_t_sat_k)
        or zone_max_delta_t_sat_k <= 0.0
    ):
        raise NetworkDiagnosticsError(
            "Parametr zone_max_delta_t_sat_k musi byc dodatnia, skonczona liczba rzeczywista."
        )
    return float(zone_max_delta_t_sat_k)


def _resolve_sat_reference(
    zone: PipelineZone,
    criteria: ZoneDesignCriteriaSI,
) -> SaturationReference:
    if criteria.sat_reference is not None:
        return criteria.sat_reference
    if zone in (PipelineZone.LIQUID, PipelineZone.CONDENSATE_DRAIN):
        return SaturationReference.BUBBLE
    return SaturationReference.DEW


def _sat_temp_k(fluid_name: str, p_abs_pa: float, ref: SaturationReference) -> float:
    sat = saturation_from_pressure_si(fluid_name, p_abs_pa)
    if ref == SaturationReference.BUBBLE:
        return sat.t_bubble_k
    if ref == SaturationReference.DEW:
        return sat.t_dew_k
    return 0.5 * (sat.t_bubble_k + sat.t_dew_k)


def _prefix_edge_issue(edge_id: str, issue: ValidationIssue) -> ValidationIssue:
    if not issue.field:
        field_name = edge_id
    elif issue.field == edge_id or edge_id in issue.field:
        field_name = issue.field
    else:
        field_name = f"{edge_id}.{issue.field}"
    return ValidationIssue(
        field=field_name,
        code=issue.code,
        message=issue.message,
        severity=issue.severity,
    )


def _dedup_issues(issues: list[ValidationIssue]) -> tuple[ValidationIssue, ...]:
    seen: set[ValidationIssue] = set()
    unique: list[ValidationIssue] = []
    for issue in issues:
        if issue not in seen:
            seen.add(issue)
            unique.append(issue)
    return tuple(unique)


def _evaluate_edge(
    topo_edge: ValidatedNetworkEdgeSI,
    solved_edge: SolvedNetworkEdgeSI,
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    criteria: ZoneDesignCriteriaSI,
) -> EdgeDiagnosticsSummarySI:
    internal_volume_m3 = topo_edge.pipe.unit_volume_m3_per_m * topo_edge.length_m

    if solved_edge.single_phase_result is not None:
        sp_res = solved_edge.single_phase_result
        mean_density_kg_m3 = 0.5 * (sp_res.inlet.rho_kg_m3 + sp_res.outlet.rho_kg_m3)
        p_max_op = max(sp_res.inlet.p_abs_pa, sp_res.outlet.p_abs_pa)
    elif solved_edge.two_phase_result is not None:
        tp_res = solved_edge.two_phase_result
        mean_density_kg_m3 = 0.5 * (tp_res.inlet.rho_slip_kg_m3 + tp_res.outlet.rho_slip_kg_m3)
        p_max_op = max(tp_res.inlet.p_abs_pa, tp_res.outlet.p_abs_pa)
    else:
        src_node = solution.get_node(topo_edge.source_node_id)
        tgt_node = solution.get_node(topo_edge.target_node_id)
        mean_density_kg_m3 = 0.5 * (src_node.rho_kg_m3 + tgt_node.rho_kg_m3)
        p_max_op = max(src_node.p_abs_pa, tgt_node.p_abs_pa)

    fluid_charge_kg = mean_density_kg_m3 * internal_volume_m3
    raw_issues: list[ValidationIssue] = []

    pressure_issue = check_pipe_pressure_limit(
        topo_edge.pipe.max_pressure_pa,
        p_max_op,
        topo_edge.pipe.label,
    )
    is_pressure_rating_ok = pressure_issue is None
    if pressure_issue is not None:
        raw_issues.append(
            ValidationIssue(
                field=topo_edge.edge_id,
                code=pressure_issue.code,
                message=pressure_issue.message,
                severity=pressure_issue.severity,
            )
        )

    segment_diagnostics: SegmentDiagnosticsResultSI | None = None
    if solved_edge.is_active and solved_edge.single_phase_result is not None:
        segment_diagnostics = evaluate_pipe_segment_diagnostics_si(
            result=solved_edge.single_phase_result,
            zone=network.zone,
            inner_diameter_m=topo_edge.pipe.inner_diameter_m,
            length_m=topo_edge.length_m,
            elevation_change_m=topo_edge.elevation_change_m,
            fluid_name=network.fluid_name,
            min_load_fraction=solved_edge.effective_min_load_fraction,
            criteria=criteria,
        )
        for seg_issue in segment_diagnostics.issues:
            raw_issues.append(_prefix_edge_issue(topo_edge.edge_id, seg_issue))

    for warning in solved_edge.warnings:
        raw_issues.append(_prefix_edge_issue(topo_edge.edge_id, warning))

    edge_issues = _dedup_issues(raw_issues)
    seg_ok = segment_diagnostics.is_all_ok if segment_diagnostics is not None else True
    has_error = any(iss.severity == ValidationSeverity.ERROR for iss in edge_issues)
    is_edge_ok = is_pressure_rating_ok and seg_ok and not has_error

    return EdgeDiagnosticsSummarySI(
        edge_id=topo_edge.edge_id,
        is_active=solved_edge.is_active,
        internal_volume_m3=internal_volume_m3,
        mean_density_kg_m3=mean_density_kg_m3,
        fluid_charge_kg=fluid_charge_kg,
        max_operating_pressure_pa=p_max_op,
        is_pressure_rating_ok=is_pressure_rating_ok,
        segment_diagnostics=segment_diagnostics,
        is_edge_ok=is_edge_ok,
        issues=edge_issues,
    )


def _evaluate_path(
    path: RootToLeafPathSI,
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    criteria: ZoneDesignCriteriaSI,
    p_crit_pa: float | None,
) -> PathSummarySI:
    start_node = solution.get_node(path.node_ids[0])
    end_node = solution.get_node(path.node_ids[-1])
    leaf_node = solution.get_node(path.leaf_node_id)

    p_start_pa = start_node.p_abs_pa
    p_end_pa = end_node.p_abs_pa
    delta_p_friction_pa = sum(
        solution.get_edge(eid).delta_p_friction_pa for eid in path.edge_ids
    )
    delta_p_tot_pa = p_start_pa - p_end_pa

    delta_t_sat_tot_k: float | None = None
    delta_t_sat_friction_k: float | None = None
    outlet_subcooling_k: float | None = None

    if (
        network.zone != PipelineZone.SECONDARY_FLUID
        and network.fluid_name is not None
        and p_crit_pa is not None
    ):
        fluid = network.fluid_name
        if p_start_pa < p_crit_pa and p_end_pa < p_crit_pa:
            ref = _resolve_sat_reference(network.zone, criteria)
            t_sat_start = _sat_temp_k(fluid, p_start_pa, ref)
            t_sat_end = _sat_temp_k(fluid, p_end_pa, ref)
            delta_t_sat_tot_k = t_sat_start - t_sat_end

            if delta_p_friction_pa == 0.0:
                delta_t_sat_friction_k = 0.0
            else:
                p_after_fric = p_start_pa - delta_p_friction_pa
                if 0.0 < p_after_fric < p_crit_pa:
                    try:
                        t_sat_after_fric = _sat_temp_k(fluid, p_after_fric, ref)
                    except ThermoError:
                        t_sat_after_fric = t_sat_end
                else:
                    t_sat_after_fric = t_sat_end
                raw_dt_fric = t_sat_start - t_sat_after_fric
                delta_t_sat_friction_k = (
                    max(0.0, raw_dt_fric) if delta_p_friction_pa >= 0.0 else raw_dt_fric
                )

        if (
            network.zone in (PipelineZone.LIQUID, PipelineZone.CONDENSATE_DRAIN)
            and p_end_pa < p_crit_pa
        ):
            sat_end = saturation_from_pressure_si(fluid, p_end_pa)
            outlet_subcooling_k = sat_end.t_bubble_k - end_node.t_k

    return PathSummarySI(
        leaf_node_id=path.leaf_node_id,
        is_active=leaf_node.is_active,
        node_ids=path.node_ids,
        edge_ids=path.edge_ids,
        total_length_m=path.total_length_m,
        total_elevation_change_m=path.total_elevation_change_m,
        p_start_pa=p_start_pa,
        p_end_pa=p_end_pa,
        delta_p_friction_pa=delta_p_friction_pa,
        delta_p_tot_pa=delta_p_tot_pa,
        pressure_reserve_pa=leaf_node.pressure_reserve_pa,
        delta_t_sat_tot_k=delta_t_sat_tot_k,
        delta_t_sat_friction_k=delta_t_sat_friction_k,
        outlet_subcooling_k=outlet_subcooling_k,
    )


def _select_critical_path(
    candidates: list[PathSummarySI],
    pressure_mode: NetworkPressureMode,
) -> PathSummarySI:
    use_reserve = pressure_mode in (
        NetworkPressureMode.DIVERGING_MIN_LEAF_PRESSURES,
        NetworkPressureMode.CONVERGING_MAX_LEAF_PRESSURES,
    )
    if use_reserve:
        with_reserve = [
            (p.pressure_reserve_pa, p)
            for p in candidates
            if p.pressure_reserve_pa is not None
        ]
        if with_reserve:
            best_reserve = min(res for res, _ in with_reserve)
            tied = [
                p
                for res, p in with_reserve
                if abs(res - best_reserve) <= PATH_DP_TIE_TOL_PA
            ]
            return min(
                tied,
                key=lambda p: (-p.delta_p_friction_pa, -p.total_length_m, p.leaf_node_id),
            )

    best_dp = max(p.delta_p_tot_pa for p in candidates)
    tied_dp = [
        p for p in candidates if abs(p.delta_p_tot_pa - best_dp) <= PATH_DP_TIE_TOL_PA
    ]
    return min(
        tied_dp,
        key=lambda p: (-p.delta_p_friction_pa, -p.total_length_m, p.leaf_node_id),
    )


def evaluate_zone_network_diagnostics_si(
    *,
    network: ValidatedZoneNetworkSI,
    solution: ZoneNetworkSolverResultSI,
    criteria: ZoneDesignCriteriaSI | None = None,
    zone_max_delta_t_sat_k: float | None = None,
) -> ZoneNetworkDiagnosticsResultSI:
    """Wyznacza kompletna diagnostyke strefowa, sciezke krytyczna oraz ladunek czynnika w SI."""
    explicit_max_dt = _validate_inputs(network, solution, criteria, zone_max_delta_t_sat_k)
    eff_criteria = (
        criteria
        if criteria is not None
        else default_zone_criteria_si(network.zone, network.fluid_name)
    )
    eff_zone_max_dt = (
        explicit_max_dt if explicit_max_dt is not None else eff_criteria.max_delta_t_sat_k
    )

    edge_summaries_list: list[EdgeDiagnosticsSummarySI] = []
    for edge_id in network.topological_edge_order:
        topo_edge = network.get_edge(edge_id)
        solved_edge = solution.get_edge(edge_id)
        edge_summaries_list.append(
            _evaluate_edge(topo_edge, solved_edge, network, solution, eff_criteria)
        )
    edge_summaries = tuple(edge_summaries_list)

    total_internal_volume_m3 = sum(e.internal_volume_m3 for e in edge_summaries)
    total_fluid_charge_kg = sum(e.fluid_charge_kg for e in edge_summaries)

    p_crit_pa: float | None = None
    if network.zone != PipelineZone.SECONDARY_FLUID and network.fluid_name is not None:
        p_crit_pa = resolve_fluid(network.fluid_name).p_crit_pa

    paths = tuple(
        _evaluate_path(path, network, solution, eff_criteria, p_crit_pa)
        for path in network.paths
    )

    candidates = [p for p in paths if p.is_active]
    if not candidates or solution.balance.is_idle:
        candidates = list(paths)

    critical_path = _select_critical_path(candidates, solution.pressure_mode)

    subcooling_pairs = [
        (p.outlet_subcooling_k, p.leaf_node_id)
        for p in candidates
        if p.outlet_subcooling_k is not None
    ]
    if subcooling_pairs:
        min_subcooling_out_k, min_subcooling_leaf_id = min(subcooling_pairs)
    else:
        min_subcooling_leaf_id = None
        min_subcooling_out_k = None

    all_issues: list[ValidationIssue] = []
    for edge_summary in edge_summaries:
        all_issues.extend(edge_summary.issues)

    is_zone_delta_t_sat_ok = True
    if (
        eff_zone_max_dt is not None
        and critical_path.delta_t_sat_friction_k is not None
        and critical_path.delta_t_sat_friction_k > eff_zone_max_dt
    ):
        is_zone_delta_t_sat_ok = False
        dt_fric = critical_path.delta_t_sat_friction_k
        all_issues.append(
            ValidationIssue(
                field=critical_path.leaf_node_id,
                code="zone_delta_t_sat_exceeded",
                message=(
                    "Tarciowy spadek temperatury nasycenia na sciezce krytycznej "
                    f"{critical_path.leaf_node_id!r} ({dt_fric:.3f} K) "
                    f"przekracza limit strefowy ({eff_zone_max_dt:.3f} K)."
                ),
                severity=ValidationSeverity.WARNING,
            )
        )

    all_issues.extend(solution.warnings)
    deduped_issues = _dedup_issues(all_issues)

    has_solver_error = any(
        w.severity == ValidationSeverity.ERROR for w in solution.warnings
    )
    is_all_ok = (
        is_zone_delta_t_sat_ok
        and all(e.is_edge_ok for e in edge_summaries)
        and not has_solver_error
    )

    return ZoneNetworkDiagnosticsResultSI(
        zone=network.zone,
        archetype=network.archetype,
        pressure_mode=solution.pressure_mode,
        criteria=eff_criteria,
        zone_max_delta_t_sat_k=eff_zone_max_dt,
        paths=paths,
        critical_path=critical_path,
        min_subcooling_leaf_id=min_subcooling_leaf_id,
        min_subcooling_out_k=min_subcooling_out_k,
        edge_summaries=edge_summaries,
        total_internal_volume_m3=total_internal_volume_m3,
        total_fluid_charge_kg=total_fluid_charge_kg,
        is_zone_delta_t_sat_ok=is_zone_delta_t_sat_ok,
        is_all_ok=is_all_ok,
        issues=deduped_issues,
    )


__all__ = [
    "PATH_DP_TIE_TOL_PA",
    "EdgeDiagnosticsSummarySI",
    "NetworkDiagnosticsError",
    "PathSummarySI",
    "ZoneNetworkDiagnosticsResultSI",
    "evaluate_zone_network_diagnostics_si",
]