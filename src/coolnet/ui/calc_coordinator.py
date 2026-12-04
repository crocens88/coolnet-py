from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from coolnet.core.validation import ValidationIssue, ValidationSeverity
from coolnet.project.models import CoolNetProjectSI, CoupledCircuitSI, ProjectZoneSI
from coolnet.project.runner import (
    CircuitRunStatus,
    CoupledCircuitReportSI,
    ProjectCalculationReportSI,
    ZoneCalculationReportSI,
    ZoneRunStatus,
    _map_circuit_bundle_to_zone_report,
    evaluate_coupled_circuit_si,
    evaluate_project_si,
    evaluate_project_zone_si,
)

type _CircuitCacheKey = tuple[CoupledCircuitSI, tuple[ProjectZoneSI, ...]]
type _CircuitCacheValue = tuple[CoupledCircuitReportSI, dict[str, ZoneCalculationReportSI]]

DEFAULT_DEBOUNCE_S: Final[float] = 0.15

_EDGE_BRACKET_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:[\w.]+\.)?edges\[([^\]]+)\](?:\.(.*))?$"
)
_NODE_BRACKET_RE: Final[re.Pattern[str]] = re.compile(
    r"^(?:[\w.]+\.)?nodes\[([^\]]+)\](?:\.(.*))?$"
)


class CoordinatorError(ValueError):
    """Raised when calculation coordinator parameters or revision numbers are invalid."""


class CoordinatorState(StrEnum):
    IDLE = "idle"
    CALCULATING = "calculating"
    UP_TO_DATE = "up_to_date"


class DiagnosticTargetKind(StrEnum):
    ZONE = "zone"
    NODE = "node"
    EDGE = "edge"


@dataclass(frozen=True, slots=True)
class DiagnosticCenterEntry:
    zone_id: str
    zone_name: str
    target_kind: DiagnosticTargetKind
    target_id: str | None
    field_name: str
    code: str
    severity: ValidationSeverity
    message: str


@dataclass(frozen=True, slots=True)
class CoordinatorSnapshot:
    state: CoordinatorState
    latest_revision_id: int
    result_revision_id: int | None
    report: ProjectCalculationReportSI | None
    diagnostic_entries: tuple[DiagnosticCenterEntry, ...] = ()


def zone_physics_signature(zone: ProjectZoneSI) -> ProjectZoneSI:
    """Return a normalized zone copy stripped of 2D canvas geometry for cache keying."""
    normalized_nodes = tuple(
        replace(node, canvas_pos=None, symbol_kind=None) for node in zone.nodes
    )
    normalized_edges = tuple(
        replace(edge, waypoints=(), label_offset=None) for edge in zone.edges
    )
    return replace(
        zone,
        nodes=normalized_nodes,
        edges=normalized_edges,
        underlay=None,
    )


def _circuit_physics_signature(
    project: CoolNetProjectSI,
    circuit: CoupledCircuitSI,
) -> _CircuitCacheKey:
    zone_by_id = {zone.zone_id: zone for zone in project.zones}
    zone_sigs = tuple(
        zone_physics_signature(zone_by_id[zid])
        for zid in circuit.zone_ids
        if zid in zone_by_id
    )
    return (circuit, zone_sigs)


def _evaluate_coupled_circuit_entry(
    project: CoolNetProjectSI,
    circuit: CoupledCircuitSI,
) -> _CircuitCacheValue:
    zone_by_id = {zone.zone_id: zone for zone in project.zones}
    cr = evaluate_coupled_circuit_si(project, circuit)
    coupled_zones: dict[str, ZoneCalculationReportSI] = {}
    slot_pairs = (
        (circuit.liquid_zone_id, cr.liquid_bundle),
        (circuit.suction_zone_id, cr.suction_bundle),
        (circuit.discharge_zone_id, cr.discharge_bundle),
    )
    for zid, bundle in slot_pairs:
        if zid is not None and zid in zone_by_id:
            coupled_zones[zid] = _map_circuit_bundle_to_zone_report(
                zone_by_id[zid], cr, bundle
            )
    return cr, coupled_zones


def _resolve_issue_target(
    field: str,
    edge_ids: set[str],
    node_ids: set[str],
) -> tuple[DiagnosticTargetKind, str | None, str]:
    cleaned = field.strip()
    if not cleaned:
        return DiagnosticTargetKind.ZONE, None, "calculation"

    edge_match = _EDGE_BRACKET_RE.match(cleaned)
    if edge_match is not None:
        target_id = edge_match.group(1)
        sub_field = (edge_match.group(2) or "").strip() or "edge"
        return DiagnosticTargetKind.EDGE, target_id, sub_field

    node_match = _NODE_BRACKET_RE.match(cleaned)
    if node_match is not None:
        target_id = node_match.group(1)
        sub_field = (node_match.group(2) or "").strip() or "node"
        return DiagnosticTargetKind.NODE, target_id, sub_field

    if cleaned.startswith("leaf:"):
        leaf_node_id = cleaned.removeprefix("leaf:").strip()
        if leaf_node_id in node_ids:
            return DiagnosticTargetKind.NODE, leaf_node_id, "leaf"

    if cleaned in edge_ids:
        return DiagnosticTargetKind.EDGE, cleaned, "edge"
    if cleaned in node_ids:
        return DiagnosticTargetKind.NODE, cleaned, "node"

    if "." in cleaned:
        prefix, rest = cleaned.split(".", 1)
        sub_field = rest.strip()
        if prefix in edge_ids:
            return DiagnosticTargetKind.EDGE, prefix, sub_field or "edge"
        if prefix in node_ids:
            return DiagnosticTargetKind.NODE, prefix, sub_field or "node"

    return DiagnosticTargetKind.ZONE, None, cleaned


def build_diagnostic_center_entries(
    project: CoolNetProjectSI,
    report: ProjectCalculationReportSI,
) -> tuple[DiagnosticCenterEntry, ...]:
    """Build a deduplicated, severity-sorted navigation index for the Diagnostic Center."""
    reports_by_zone_id = {zr.zone_id: zr for zr in report.zone_reports}
    entries: list[DiagnosticCenterEntry] = []
    seen: set[DiagnosticCenterEntry] = set()

    def _append_unique(entry: DiagnosticCenterEntry) -> None:
        if entry not in seen:
            seen.add(entry)
            entries.append(entry)

    for zone in project.zones:
        zone_report = reports_by_zone_id.get(zone.zone_id)
        if zone_report is None:
            continue

        zone_name = zone_report.zone_name or zone.name
        edge_ids = {edge.edge_id for edge in zone.edges}
        node_ids = {node.node_id for node in zone.nodes}
        edge_signatures: set[tuple[str, ValidationSeverity, str]] = set()
        zone_has_error = False

        if zone_report.solution is not None:
            for edge_res in zone_report.solution.edges:
                for issue in edge_res.warnings:
                    edge_signatures.add((issue.code, issue.severity, issue.message))
                    if issue.severity == ValidationSeverity.ERROR:
                        zone_has_error = True
                    _append_unique(
                        DiagnosticCenterEntry(
                            zone_id=zone.zone_id,
                            zone_name=zone_name,
                            target_kind=DiagnosticTargetKind.EDGE,
                            target_id=edge_res.edge_id,
                            field_name=issue.field or "edge",
                            code=issue.code,
                            severity=issue.severity,
                            message=issue.message,
                        )
                    )

        if zone_report.diagnostics is not None:
            for edge_summary in zone_report.diagnostics.edge_summaries:
                for issue in edge_summary.issues:
                    edge_signatures.add((issue.code, issue.severity, issue.message))
                    if issue.severity == ValidationSeverity.ERROR:
                        zone_has_error = True
                    _append_unique(
                        DiagnosticCenterEntry(
                            zone_id=zone.zone_id,
                            zone_name=zone_name,
                            target_kind=DiagnosticTargetKind.EDGE,
                            target_id=edge_summary.edge_id,
                            field_name=issue.field or "edge",
                            code=issue.code,
                            severity=issue.severity,
                            message=issue.message,
                        )
                    )

        zone_level_issues: list[ValidationIssue] = list(zone_report.issues)
        if zone_report.validated_network is not None:
            zone_level_issues.extend(zone_report.validated_network.warnings)
        if zone_report.solution is not None:
            zone_level_issues.extend(zone_report.solution.warnings)
        if zone_report.diagnostics is not None:
            zone_level_issues.extend(zone_report.diagnostics.issues)

        for issue in zone_level_issues:
            sig = (issue.code, issue.severity, issue.message)
            if sig in edge_signatures:
                continue
            target_kind, target_id, field_name = _resolve_issue_target(
                issue.field,
                edge_ids,
                node_ids,
            )
            if issue.severity == ValidationSeverity.ERROR:
                zone_has_error = True
            _append_unique(
                DiagnosticCenterEntry(
                    zone_id=zone.zone_id,
                    zone_name=zone_name,
                    target_kind=target_kind,
                    target_id=target_id,
                    field_name=field_name,
                    code=issue.code,
                    severity=issue.severity,
                    message=issue.message,
                )
            )

        if zone_report.status == ZoneRunStatus.FAILED and not zone_has_error:
            _append_unique(
                DiagnosticCenterEntry(
                    zone_id=zone.zone_id,
                    zone_name=zone_name,
                    target_kind=DiagnosticTargetKind.ZONE,
                    target_id=None,
                    field_name="calculation",
                    code="ZONE_CALCULATION_FAILED",
                    severity=ValidationSeverity.ERROR,
                    message=zone_report.error_message or "Zone calculation failed.",
                )
            )

    zones_by_id = {zone.zone_id: zone for zone in project.zones}
    for cr in report.circuit_reports:
        if not cr.issues:
            continue
        target_zone: ProjectZoneSI | None = None
        for bundle in (cr.liquid_bundle, cr.suction_bundle, cr.discharge_bundle):
            if bundle is None:
                continue
            bundle_zid = getattr(bundle, "zone_id", None)
            if isinstance(bundle_zid, str) and bundle_zid in zones_by_id:
                target_zone = zones_by_id[bundle_zid]
                break
        if target_zone is None:
            try:
                circuit = project.get_circuit(cr.circuit_id)
            except KeyError:
                circuit = None
            if circuit is not None:
                for zid in circuit.zone_ids:
                    if zid in zones_by_id:
                        target_zone = zones_by_id[zid]
                        break
        if target_zone is None:
            continue
        zr = reports_by_zone_id.get(target_zone.zone_id)
        z_name = (zr.zone_name if zr is not None else "") or target_zone.name
        for issue in cr.issues:
            _append_unique(
                DiagnosticCenterEntry(
                    zone_id=target_zone.zone_id,
                    zone_name=z_name,
                    target_kind=DiagnosticTargetKind.ZONE,
                    target_id=None,
                    field_name=issue.field.strip() or "calculation",
                    code=issue.code,
                    severity=issue.severity,
                    message=issue.message,
                )
            )

    sorted_entries = sorted(
        entries,
        key=lambda item: 0 if item.severity == ValidationSeverity.ERROR else 1,
    )
    return tuple(sorted_entries)


def _is_zone_diagnostics_ok(zone_report: ZoneCalculationReportSI) -> bool:
    if zone_report.status != ZoneRunStatus.SOLVED or zone_report.diagnostics is None:
        return False
    if (
        zone_report.secondary_balancing is not None
        and not zone_report.secondary_balancing.is_all_ok
    ):
        return False
    if (
        zone_report.liquid_expansion is not None
        and not zone_report.liquid_expansion.is_all_ok
    ):
        return False
    is_all_ok_attr = getattr(zone_report.diagnostics, "is_all_ok", None)
    if isinstance(is_all_ok_attr, bool):
        return is_all_ok_attr
    is_ok_attr = getattr(zone_report.diagnostics, "is_ok", None)
    if isinstance(is_ok_attr, bool):
        return is_ok_attr
    if any(issue.severity == ValidationSeverity.ERROR for issue in zone_report.diagnostics.issues):
        return False
    for edge_summary in zone_report.diagnostics.edge_summaries:
        if any(issue.severity == ValidationSeverity.ERROR for issue in edge_summary.issues):
            return False
    return True


def _assemble_project_report(
    project: CoolNetProjectSI,
    zone_reports: tuple[ZoneCalculationReportSI, ...],
    circuit_reports: tuple[CoupledCircuitReportSI, ...] = (),
) -> ProjectCalculationReportSI:
    if not project.zones:
        return evaluate_project_si(project)
    solved_count = sum(1 for item in zone_reports if item.status == ZoneRunStatus.SOLVED)
    not_ready_count = sum(1 for item in zone_reports if item.status == ZoneRunStatus.NOT_READY)
    failed_count = sum(1 for item in zone_reports if item.status == ZoneRunStatus.FAILED)
    is_all_solved = not_ready_count == 0 and failed_count == 0
    has_circuit_errors = any(
        cr.status != CircuitRunStatus.SOLVED
        or any(issue.severity == ValidationSeverity.ERROR for issue in cr.issues)
        for cr in circuit_reports
    )
    is_all_diagnostics_ok = (
        is_all_solved
        and not has_circuit_errors
        and all(_is_zone_diagnostics_ok(item) for item in zone_reports)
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
        circuit_reports=circuit_reports,
    )


def _validate_non_negative_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CoordinatorError(f"{name} must be a finite non-negative float.")
    float_val = float(value)
    if not math.isfinite(float_val) or float_val < 0.0:
        raise CoordinatorError(f"{name} must be a finite non-negative float.")
    return float_val


class CalculationCoordinator:
    """Thread-safe background calculation coordinator with revision monotonicity and zone cache."""

    def __init__(
        self,
        *,
        debounce_s: float = DEFAULT_DEBOUNCE_S,
        zone_evaluator: Callable[[ProjectZoneSI], ZoneCalculationReportSI] = (
            evaluate_project_zone_si
        ),
        on_snapshot: Callable[[CoordinatorSnapshot], None] | None = None,
    ) -> None:
        self._debounce_s = _validate_non_negative_finite(debounce_s, "debounce_s")
        self._zone_evaluator = zone_evaluator
        self._on_snapshot = on_snapshot

        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._notify_lock = threading.RLock()

        self._state: CoordinatorState = CoordinatorState.IDLE
        self._has_submitted: bool = False
        self._latest_revision_id: int = 0
        self._result_revision_id: int | None = None
        self._latest_project: CoolNetProjectSI | None = None
        self._latest_force_recalc: bool = False
        self._report: ProjectCalculationReportSI | None = None
        self._diagnostic_entries: tuple[DiagnosticCenterEntry, ...] = ()

        self._zone_cache: dict[ProjectZoneSI, ZoneCalculationReportSI] = {}
        self._circuit_cache: dict[_CircuitCacheKey, _CircuitCacheValue] = {}
        self._cache_epoch: int = 0

        self._pending_work: bool = False
        self._debounce_pending: bool = False
        self._debounce_timer: threading.Timer | None = None
        self._worker_notifying: bool = False
        self._last_notified_up_to_date_rev: int | None = None
        self._shutdown: bool = False

        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            name="coolnet-calc-coordinator",
            daemon=True,
        )
        self._worker_thread.start()

    @property
    def debounce_s(self) -> float:
        return self._debounce_s

    def _build_snapshot_locked(self) -> CoordinatorSnapshot:
        if (
            self._state == CoordinatorState.UP_TO_DATE
            and self._result_revision_id == self._latest_revision_id
            and self._report is not None
        ):
            return CoordinatorSnapshot(
                state=CoordinatorState.UP_TO_DATE,
                latest_revision_id=self._latest_revision_id,
                result_revision_id=self._result_revision_id,
                report=self._report,
                diagnostic_entries=self._diagnostic_entries,
            )
        return CoordinatorSnapshot(
            state=self._state,
            latest_revision_id=self._latest_revision_id,
            result_revision_id=None,
            report=None,
            diagnostic_entries=(),
        )

    def _cancel_timer_locked(self) -> None:
        if self._debounce_timer is not None:
            self._debounce_timer.cancel()
            self._debounce_timer = None

    def _notify(self, snap: CoordinatorSnapshot) -> None:
        callback = self._on_snapshot
        if callback is None:
            return
        with self._notify_lock:
            if (
                snap.state == CoordinatorState.UP_TO_DATE
                and snap.result_revision_id is not None
            ):
                if (
                    self._last_notified_up_to_date_rev is not None
                    and snap.result_revision_id < self._last_notified_up_to_date_rev
                ):
                    return
                with self._cond:
                    if snap.result_revision_id < self._latest_revision_id:
                        return
                self._last_notified_up_to_date_rev = snap.result_revision_id
            callback(snap)

    def snapshot(self) -> CoordinatorSnapshot:
        with self._cond:
            return self._build_snapshot_locked()

    def submit(
        self,
        revision_id: int,
        project: CoolNetProjectSI,
        *,
        immediate: bool = False,
        force_recalc: bool = False,
    ) -> CoordinatorSnapshot:
        if isinstance(revision_id, bool) or not isinstance(revision_id, int) or revision_id < 0:
            raise CoordinatorError("revision_id must be a non-negative integer.")

        with self._cond:
            if self._shutdown:
                raise CoordinatorError("Cannot submit work to a shut down coordinator.")
            if self._has_submitted and revision_id < self._latest_revision_id:
                raise CoordinatorError(
                    f"revision_id must be non-decreasing "
                    f"(got {revision_id}, latest {self._latest_revision_id})."
                )

            self._has_submitted = True
            self._latest_revision_id = revision_id
            self._latest_project = project
            self._latest_force_recalc = force_recalc

            use_coupled = (
                self._zone_evaluator is evaluate_project_zone_si
                and bool(project.circuits)
            )
            if not force_recalc:
                if not project.zones:
                    report = evaluate_project_si(project)
                    entries = build_diagnostic_center_entries(project, report)
                    self._cancel_timer_locked()
                    self._debounce_pending = False
                    self._pending_work = False
                    self._state = CoordinatorState.UP_TO_DATE
                    self._result_revision_id = revision_id
                    self._report = report
                    self._diagnostic_entries = entries
                    self._cond.notify_all()
                    snap = self._build_snapshot_locked()
                elif use_coupled:
                    circuit_sigs = tuple(
                        _circuit_physics_signature(project, c) for c in project.circuits
                    )
                    if all(csig in self._circuit_cache for csig in circuit_sigs):
                        circuit_reports_list: list[CoupledCircuitReportSI] = []
                        coupled_zone_reports: dict[str, ZoneCalculationReportSI] = {}
                        for csig in circuit_sigs:
                            cr, c_zones = self._circuit_cache[csig]
                            circuit_reports_list.append(cr)
                            coupled_zone_reports.update(c_zones)
                        standalone_sigs = {
                            z.zone_id: zone_physics_signature(z)
                            for z in project.zones
                            if z.zone_id not in coupled_zone_reports
                        }
                        if all(sig in self._zone_cache for sig in standalone_sigs.values()):
                            zone_reports = tuple(
                                coupled_zone_reports[z.zone_id]
                                if z.zone_id in coupled_zone_reports
                                else self._zone_cache[standalone_sigs[z.zone_id]]
                                for z in project.zones
                            )
                            report = _assemble_project_report(
                                project,
                                zone_reports,
                                circuit_reports=tuple(circuit_reports_list),
                            )
                            entries = build_diagnostic_center_entries(project, report)
                            self._cancel_timer_locked()
                            self._debounce_pending = False
                            self._pending_work = False
                            self._state = CoordinatorState.UP_TO_DATE
                            self._result_revision_id = revision_id
                            self._report = report
                            self._diagnostic_entries = entries
                            self._cond.notify_all()
                            snap = self._build_snapshot_locked()
                        else:
                            snap = self._schedule_background_locked(
                                revision_id, immediate=immediate
                            )
                    else:
                        snap = self._schedule_background_locked(revision_id, immediate=immediate)
                else:
                    signatures = tuple(zone_physics_signature(z) for z in project.zones)
                    if all(sig in self._zone_cache for sig in signatures):
                        zone_reports = tuple(self._zone_cache[sig] for sig in signatures)
                        report = _assemble_project_report(project, zone_reports)
                        entries = build_diagnostic_center_entries(project, report)
                        self._cancel_timer_locked()
                        self._debounce_pending = False
                        self._pending_work = False
                        self._state = CoordinatorState.UP_TO_DATE
                        self._result_revision_id = revision_id
                        self._report = report
                        self._diagnostic_entries = entries
                        self._cond.notify_all()
                        snap = self._build_snapshot_locked()
                    else:
                        snap = self._schedule_background_locked(revision_id, immediate=immediate)
            else:
                snap = self._schedule_background_locked(revision_id, immediate=immediate)

        self._notify(snap)
        return snap

    def _schedule_background_locked(
        self,
        revision_id: int,
        *,
        immediate: bool,
    ) -> CoordinatorSnapshot:
        self._state = CoordinatorState.CALCULATING
        self._result_revision_id = None
        self._report = None
        self._diagnostic_entries = ()
        self._cancel_timer_locked()

        if immediate or self._debounce_s == 0.0:
            self._debounce_pending = False
            self._pending_work = True
            self._cond.notify_all()
        else:
            self._debounce_pending = True
            self._pending_work = False
            timer = threading.Timer(
                self._debounce_s,
                self._on_debounce_fired,
                args=(revision_id,),
            )
            timer.daemon = True
            self._debounce_timer = timer
            timer.start()

        return self._build_snapshot_locked()

    def _on_debounce_fired(self, target_revision_id: int) -> None:
        with self._cond:
            if self._shutdown:
                return
            if not self._debounce_pending or self._latest_revision_id != target_revision_id:
                return
            self._debounce_pending = False
            self._debounce_timer = None
            self._pending_work = True
            self._cond.notify_all()

    def _evaluate_zone_isolated(self, zone: ProjectZoneSI) -> ZoneCalculationReportSI:
        try:
            return self._zone_evaluator(zone)
        except Exception as exc:  # noqa: BLE001 - isolate pluggable zone evaluator failures
            message = str(exc) or type(exc).__name__
            return ZoneCalculationReportSI(
                zone_id=zone.zone_id,
                zone_name=zone.name,
                zone_type=zone.zone_type,
                status=ZoneRunStatus.FAILED,
                issues=(
                    ValidationIssue(
                        field="calculation",
                        code="ZONE_CALCULATION_FAILED",
                        message=message,
                        severity=ValidationSeverity.ERROR,
                    ),
                ),
                error_message=message,
            )

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._shutdown and not self._pending_work:
                    self._cond.wait()
                if self._shutdown:
                    return
                work_rev = self._latest_revision_id
                work_project = self._latest_project
                work_force = self._latest_force_recalc
                work_cache_epoch = self._cache_epoch
                cache_snapshot = {} if work_force else dict(self._zone_cache)
                circuit_cache_snapshot = {} if work_force else dict(self._circuit_cache)
                self._pending_work = False

            if work_project is None:
                continue

            computed_by_sig: dict[ProjectZoneSI, ZoneCalculationReportSI] = {}
            computed_circuits_by_sig: dict[_CircuitCacheKey, _CircuitCacheValue] = {}
            zone_reports_list: list[ZoneCalculationReportSI] = []
            circuit_reports_list: list[CoupledCircuitReportSI] = []
            aborted_stale = False
            use_coupled = (
                self._zone_evaluator is evaluate_project_zone_si
                and bool(work_project.circuits)
            )

            if not work_project.zones:
                report = evaluate_project_si(work_project)
            elif use_coupled:
                coupled_zone_reports: dict[str, ZoneCalculationReportSI] = {}
                for circuit in work_project.circuits:
                    with self._cond:
                        if self._shutdown or work_rev < self._latest_revision_id:
                            aborted_stale = True
                            break

                    csig = _circuit_physics_signature(work_project, circuit)
                    if not work_force and csig in circuit_cache_snapshot:
                        cr, c_zones = circuit_cache_snapshot[csig]
                    else:
                        cr, c_zones = _evaluate_coupled_circuit_entry(work_project, circuit)
                        computed_circuits_by_sig[csig] = (cr, c_zones)
                        circuit_cache_snapshot[csig] = (cr, c_zones)
                    circuit_reports_list.append(cr)
                    coupled_zone_reports.update(c_zones)

                if not aborted_stale:
                    for zone in work_project.zones:
                        if zone.zone_id in coupled_zone_reports:
                            zone_reports_list.append(coupled_zone_reports[zone.zone_id])
                            continue
                        with self._cond:
                            if self._shutdown or work_rev < self._latest_revision_id:
                                aborted_stale = True
                                break

                        sig = zone_physics_signature(zone)
                        if not work_force and sig in cache_snapshot:
                            zone_report = cache_snapshot[sig]
                        else:
                            zone_report = self._evaluate_zone_isolated(zone)
                            computed_by_sig[sig] = zone_report
                            cache_snapshot[sig] = zone_report
                        zone_reports_list.append(zone_report)

                if aborted_stale:
                    with self._cond:
                        if self._cache_epoch == work_cache_epoch:
                            if computed_by_sig:
                                self._zone_cache.update(computed_by_sig)
                            if computed_circuits_by_sig:
                                self._circuit_cache.update(computed_circuits_by_sig)
                    continue

                report = _assemble_project_report(
                    work_project,
                    tuple(zone_reports_list),
                    circuit_reports=tuple(circuit_reports_list),
                )
            else:
                for zone in work_project.zones:
                    with self._cond:
                        if self._shutdown or work_rev < self._latest_revision_id:
                            aborted_stale = True
                            break

                    sig = zone_physics_signature(zone)
                    if not work_force and sig in cache_snapshot:
                        zone_report = cache_snapshot[sig]
                    else:
                        zone_report = self._evaluate_zone_isolated(zone)
                        computed_by_sig[sig] = zone_report
                        cache_snapshot[sig] = zone_report
                    zone_reports_list.append(zone_report)

                if aborted_stale:
                    with self._cond:
                        if self._cache_epoch == work_cache_epoch and computed_by_sig:
                            self._zone_cache.update(computed_by_sig)
                    continue

                report = _assemble_project_report(work_project, tuple(zone_reports_list))

            entries = build_diagnostic_center_entries(work_project, report)

            snap_to_notify: CoordinatorSnapshot | None = None
            with self._cond:
                if self._cache_epoch == work_cache_epoch:
                    if computed_by_sig:
                        self._zone_cache.update(computed_by_sig)
                    if computed_circuits_by_sig:
                        self._circuit_cache.update(computed_circuits_by_sig)
                if self._shutdown:
                    return
                if work_rev < self._latest_revision_id:
                    continue

                self._state = CoordinatorState.UP_TO_DATE
                self._result_revision_id = work_rev
                self._report = report
                self._diagnostic_entries = entries
                snap_to_notify = self._build_snapshot_locked()
                if self._on_snapshot is not None:
                    self._worker_notifying = True
                self._cond.notify_all()

            if snap_to_notify is not None and self._on_snapshot is not None:
                try:
                    self._notify(snap_to_notify)
                finally:
                    with self._cond:
                        self._worker_notifying = False
                        self._cond.notify_all()

    def wait_until_idle(self, timeout: float | None = 5.0) -> CoordinatorSnapshot:
        if timeout is not None:
            timeout = _validate_non_negative_finite(timeout, "timeout")
        deadline = None if timeout is None else time.monotonic() + timeout

        with self._cond:
            while not self._shutdown:
                if self._debounce_pending:
                    self._cancel_timer_locked()
                    self._debounce_pending = False
                    self._pending_work = True
                    self._cond.notify_all()

                if (
                    self._state != CoordinatorState.CALCULATING
                    and not self._worker_notifying
                ):
                    break

                if deadline is None:
                    self._cond.wait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0.0:
                        break
                    self._cond.wait(timeout=remaining)

            return self._build_snapshot_locked()

    def clear_cache(self) -> None:
        with self._cond:
            self._zone_cache.clear()
            self._circuit_cache.clear()
            self._cache_epoch += 1

    def shutdown(self) -> None:
        with self._cond:
            if self._shutdown:
                return
            self._shutdown = True
            self._cancel_timer_locked()
            self._debounce_pending = False
            self._pending_work = False
            self._cond.notify_all()

        if (
            self._worker_thread.is_alive()
            and threading.current_thread() is not self._worker_thread
        ):
            self._worker_thread.join(timeout=2.0)