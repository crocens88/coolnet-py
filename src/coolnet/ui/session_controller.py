"""Headless document session controller for CoolNet UI."""

# Patch note: replaced constant getattr(item, "id") with direct item.id access
# to satisfy ruff B009 without changing fallback ID extraction behavior.

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Final

from coolnet.project.history import (
    DEFAULT_HISTORY_MAX_DEPTH,
    HistoryEntry,
    ProjectHistoryManager,
)
from coolnet.project.models import (
    CoolNetProjectSI,
    DisplayPreferencesSI,
    ProjectZoneSI,
    create_empty_project_si,
    replace_project_zone,
    validate_project_si,
)
from coolnet.project.persistence import (
    discard_autosave_file,
    get_autosave_path,
    has_autosave_file,
    load_autosave_file,
    load_project_file,
    save_autosave_file,
    save_project_file,
)
from coolnet.project.runner import ZoneCalculationReportSI, evaluate_project_zone_si
from coolnet.ui.calc_coordinator import (
    DEFAULT_DEBOUNCE_S,
    CalculationCoordinator,
    CoordinatorSnapshot,
    DiagnosticCenterEntry,
    DiagnosticTargetKind,
)
from coolnet.ui.unit_presenter import ZonePresentationView, build_zone_presentation

DEFAULT_AUTOSAVE_INTERVAL_S: Final[float] = 60.0


class SessionControllerError(ValueError):
    """Raised when a session operation is invalid or cannot be completed."""


class RecoveryChoice(StrEnum):
    """Strategy selected when opening a project file with an autosave sibling."""

    OPEN_MAIN = "open_main"
    RESTORE_AUTOSAVE = "restore_autosave"
    DISCARD_AUTOSAVE_AND_OPEN_MAIN = "discard_autosave_and_open_main"


@dataclass(frozen=True, slots=True)
class OpenRecoveryInfo:
    """Metadata describing the main project file and its autosave counterpart."""

    project_path: Path
    autosave_path: Path
    has_autosave: bool
    autosave_is_newer: bool


@dataclass(frozen=True, slots=True)
class SessionSelectionState:
    """Current active zone, selected graph elements, and focused inspector field."""

    active_zone_id: str | None = None
    selected_node_ids: tuple[str, ...] = ()
    selected_edge_ids: tuple[str, ...] = ()
    focused_field: str | None = None


@dataclass(frozen=True, slots=True)
class DiagnosticNavigationTarget:
    """Resolved navigation target produced from a Diagnostic Center entry."""

    zone_id: str
    target_kind: DiagnosticTargetKind
    target_id: str | None
    field_name: str
    selection: SessionSelectionState


def inspect_project_recovery(path: Path | str) -> OpenRecoveryInfo:
    """Inspect a project path for the presence and freshness of an autosave file."""
    project_path = Path(path)
    if not project_path.is_file():
        raise SessionControllerError(f"Project file does not exist: {project_path}")

    autosave_path = get_autosave_path(project_path)
    has_autosave = has_autosave_file(project_path)
    autosave_is_newer = bool(
        has_autosave and autosave_path.stat().st_mtime > project_path.stat().st_mtime
    )
    return OpenRecoveryInfo(
        project_path=project_path,
        autosave_path=autosave_path,
        has_autosave=has_autosave,
        autosave_is_newer=autosave_is_newer,
    )


def _extract_collection_ids(collection: object, primary_attr: str) -> set[str] | None:
    """Extract element IDs from a mapping or iterable of graph elements."""
    if isinstance(collection, Mapping):
        return {str(key) for key in collection}
    if isinstance(collection, Sequence) and not isinstance(collection, (str, bytes)):
        ids: set[str] = set()
        for item in collection:
            if hasattr(item, primary_attr):
                ids.add(str(getattr(item, primary_attr)))
            elif hasattr(item, "id"):
                ids.add(str(item.id))
            else:
                return None
        return ids
    return None


def _extract_zone_element_ids(zone: ProjectZoneSI) -> tuple[set[str] | None, set[str] | None]:
    """Extract known node and edge IDs from a project zone if exposed."""
    container: object = getattr(zone, "network", zone)
    if container is None:
        return (set(), set())
    nodes = getattr(container, "nodes", None)
    edges = getattr(container, "edges", None)
    node_ids = _extract_collection_ids(nodes, "node_id") if nodes is not None else None
    edge_ids = _extract_collection_ids(edges, "edge_id") if edges is not None else None
    return (node_ids, edge_ids)


class ProjectSessionController:
    """Headless coordinator for project history, background calculation, and persistence."""

    def __init__(
        self,
        initial_project: CoolNetProjectSI | None = None,
        *,
        project_path: Path | str | None = None,
        max_history_depth: int = DEFAULT_HISTORY_MAX_DEPTH,
        debounce_s: float = DEFAULT_DEBOUNCE_S,
        zone_evaluator: Callable[[ProjectZoneSI], ZoneCalculationReportSI] = (
            evaluate_project_zone_si
        ),
        on_snapshot: Callable[[CoordinatorSnapshot], None] | None = None,
        auto_calculate_on_init: bool = True,
    ) -> None:
        project = initial_project if initial_project is not None else create_empty_project_si()
        validate_project_si(project)

        self._max_history_depth = max_history_depth
        self._history = ProjectHistoryManager(project, max_depth=max_history_depth)
        self._project_path: Path | None = Path(project_path) if project_path is not None else None
        self._last_autosave_revision_id: int | None = None
        self._calc_submission_rev: int = 0
        self._coordinator = CalculationCoordinator(
            debounce_s=debounce_s,
            zone_evaluator=zone_evaluator,
            on_snapshot=on_snapshot,
        )
        self._selection = SessionSelectionState(active_zone_id=self._default_zone_id(project))

        if auto_calculate_on_init:
            self._submit_current_project(immediate=True)

    @property
    def project(self) -> CoolNetProjectSI:
        """Current project snapshot."""
        return self._history.current

    @property
    def project_path(self) -> Path | None:
        """Current main project file path, or None for an unsaved document."""
        return self._project_path

    @property
    def revision_id(self) -> int:
        """Current history revision ID."""
        return self._history.revision_id

    @property
    def is_dirty(self) -> bool:
        """True when the project has unsaved modifications."""
        return self._history.is_dirty

    @property
    def can_undo(self) -> bool:
        """True when at least one undo step is available."""
        return self._history.can_undo

    @property
    def can_redo(self) -> bool:
        """True when at least one redo step is available."""
        return self._history.can_redo

    @property
    def undo_entries(self) -> tuple[HistoryEntry, ...]:
        """Available undo stack entries."""
        return self._history.undo_entries

    @property
    def redo_entries(self) -> tuple[HistoryEntry, ...]:
        """Available redo stack entries."""
        return self._history.redo_entries

    @property
    def selection(self) -> SessionSelectionState:
        """Current UI selection state."""
        return self._selection

    @property
    def active_zone_id(self) -> str | None:
        """Currently active zone ID, if any."""
        return self._selection.active_zone_id

    @property
    def coordinator(self) -> CalculationCoordinator:
        """Underlying background calculation coordinator."""
        return self._coordinator

    @property
    def last_autosave_revision_id(self) -> int | None:
        """History revision ID written by the most recent autosave, if any."""
        return self._last_autosave_revision_id

    def apply_project_edit(
        self,
        operation: Callable[[CoolNetProjectSI], CoolNetProjectSI],
        description: str,
        *,
        immediate_calc: bool = False,
    ) -> CoolNetProjectSI:
        """Apply a project transformation through history and trigger calculation."""
        updated = self._history.apply(operation, description)
        if not self._history.in_transaction:
            self._normalize_selection()
            self._submit_current_project(immediate=immediate_calc)
        return updated

    def apply_zone_edit(
        self,
        zone_id: str,
        operation: Callable[[ProjectZoneSI], ProjectZoneSI],
        description: str,
        *,
        immediate_calc: bool = False,
    ) -> CoolNetProjectSI:
        """Transform a single zone by ID and record the change in history."""
        self._require_zone(zone_id)

        def _edit_zone(project: CoolNetProjectSI) -> CoolNetProjectSI:
            try:
                zone = project.get_zone(zone_id)
            except (KeyError, ValueError) as exc:
                raise SessionControllerError(f"Zone not found: {zone_id!r}") from exc
            new_zone = operation(zone)
            return replace_project_zone(project, new_zone)

        return self.apply_project_edit(_edit_zone, description, immediate_calc=immediate_calc)

    def update_display_preferences(
        self,
        new_preferences: DisplayPreferencesSI,
        *,
        description: str = "Change display preferences",
    ) -> CoolNetProjectSI:
        """Update display preferences without forcing physics recalculation."""

        def _set_preferences(project: CoolNetProjectSI) -> CoolNetProjectSI:
            updated = replace(project, preferences=new_preferences)
            validate_project_si(updated)
            return updated

        return self.apply_project_edit(_set_preferences, description, immediate_calc=True)

    @contextmanager
    def transaction(self, description: str) -> Iterator[None]:
        """Group multiple edits into a single undo entry and one coordinator submission."""
        is_outermost = not self._history.in_transaction
        before_rev = self._history.revision_id
        with self._history.transaction(description):
            yield
        if is_outermost and self._history.revision_id != before_rev:
            self._normalize_selection()
            self._submit_current_project(immediate=False)

    def undo(self, *, immediate_calc: bool = False) -> CoolNetProjectSI:
        """Undo the most recent history entry and notify the coordinator."""
        project = self._history.undo()
        self._normalize_selection()
        self._submit_current_project(immediate=immediate_calc)
        return project

    def redo(self, *, immediate_calc: bool = False) -> CoolNetProjectSI:
        """Redo the most recently undone history entry and notify the coordinator."""
        project = self._history.redo()
        self._normalize_selection()
        self._submit_current_project(immediate=immediate_calc)
        return project

    def set_active_zone(self, zone_id: str | None) -> SessionSelectionState:
        """Switch the active zone and reset element selection if the zone changes."""
        if zone_id is None:
            self._selection = SessionSelectionState(active_zone_id=None)
            return self._selection

        self._require_zone(zone_id)
        if self._selection.active_zone_id != zone_id:
            self._selection = SessionSelectionState(active_zone_id=zone_id)
        return self._selection

    def set_selection(
        self,
        *,
        node_ids: Sequence[str] = (),
        edge_ids: Sequence[str] = (),
        focused_field: str | None = None,
    ) -> SessionSelectionState:
        """Update selected node/edge IDs and focused field within the active zone."""
        dedup_nodes = tuple(dict.fromkeys(node_ids))
        dedup_edges = tuple(dict.fromkeys(edge_ids))
        self._selection = SessionSelectionState(
            active_zone_id=self._selection.active_zone_id,
            selected_node_ids=dedup_nodes,
            selected_edge_ids=dedup_edges,
            focused_field=focused_field,
        )
        self._normalize_selection()
        return self._selection

    def navigate_to_diagnostic(
        self,
        entry: DiagnosticCenterEntry,
    ) -> DiagnosticNavigationTarget:
        """Navigate selection state to the zone, element, and field referenced by a diagnostic."""
        self._require_zone(entry.zone_id)

        if entry.target_kind == DiagnosticTargetKind.NODE:
            node_ids = (entry.target_id,) if entry.target_id is not None else ()
            edge_ids: tuple[str, ...] = ()
        elif entry.target_kind == DiagnosticTargetKind.EDGE:
            node_ids = ()
            edge_ids = (entry.target_id,) if entry.target_id is not None else ()
        else:
            node_ids = ()
            edge_ids = ()

        selection = SessionSelectionState(
            active_zone_id=entry.zone_id,
            selected_node_ids=node_ids,
            selected_edge_ids=edge_ids,
            focused_field=entry.field_name,
        )
        self._selection = selection
        return DiagnosticNavigationTarget(
            zone_id=entry.zone_id,
            target_kind=entry.target_kind,
            target_id=entry.target_id,
            field_name=entry.field_name,
            selection=selection,
        )

    def calc_snapshot(self) -> CoordinatorSnapshot:
        """Return the latest calculation coordinator snapshot."""
        return self._coordinator.snapshot()

    def wait_for_calculations(self, timeout: float | None = 5.0) -> CoordinatorSnapshot:
        """Wait until background calculations settle and return the resulting snapshot."""
        return self._coordinator.wait_until_idle(timeout=timeout)

    def build_zone_presentation_view(
        self,
        zone_id: str | None = None,
    ) -> ZonePresentationView:
        """Build a unit-converted presentation view for the target or active zone."""
        target_zone_id = zone_id if zone_id is not None else self._selection.active_zone_id
        if target_zone_id is None:
            raise SessionControllerError("No active zone selected.")

        zone = self._require_zone(target_zone_id)
        zone_report: ZoneCalculationReportSI | None = None
        report = self.calc_snapshot().report
        if report is not None:
            try:
                zone_report = report.get_zone_report(target_zone_id)
            except (KeyError, ValueError):
                zone_report = None

        return build_zone_presentation(zone, self._history.current.preferences, zone_report)

    def new_project(
        self,
        project: CoolNetProjectSI | None = None,
        *,
        immediate_calc: bool = True,
    ) -> CoolNetProjectSI:
        """Reset session state to a new unsaved project."""
        new_doc = project if project is not None else create_empty_project_si()
        validate_project_si(new_doc)

        self._history = ProjectHistoryManager(new_doc, max_depth=self._max_history_depth)
        self._project_path = None
        self._last_autosave_revision_id = None
        self._selection = SessionSelectionState(active_zone_id=self._default_zone_id(new_doc))
        self._submit_current_project(immediate=immediate_calc)
        return self._history.current

    def open_project(
        self,
        path: Path | str,
        *,
        recovery_choice: RecoveryChoice = RecoveryChoice.OPEN_MAIN,
        immediate_calc: bool = True,
    ) -> CoolNetProjectSI:
        """Open a project file from disk using the selected autosave recovery strategy."""
        target_path = Path(path)

        if recovery_choice == RecoveryChoice.OPEN_MAIN:
            project = load_project_file(target_path)
            self._history = ProjectHistoryManager(project, max_depth=self._max_history_depth)
            self._history.mark_saved()
        elif recovery_choice == RecoveryChoice.DISCARD_AUTOSAVE_AND_OPEN_MAIN:
            discard_autosave_file(target_path)
            project = load_project_file(target_path)
            self._history = ProjectHistoryManager(project, max_depth=self._max_history_depth)
            self._history.mark_saved()
        elif recovery_choice == RecoveryChoice.RESTORE_AUTOSAVE:
            if not has_autosave_file(target_path):
                raise SessionControllerError(
                    f"No autosave file available to restore for: {target_path}"
                )
            autosaved_project = load_autosave_file(target_path)
            base_project = (
                load_project_file(target_path)
                if target_path.is_file()
                else create_empty_project_si()
            )
            self._history = ProjectHistoryManager(
                base_project,
                max_depth=self._max_history_depth,
            )
            self._history.mark_saved()
            self._history.commit_state(autosaved_project, "Restore autosave")
        else:
            raise SessionControllerError(f"Unsupported recovery choice: {recovery_choice!r}")

        self._project_path = target_path
        self._last_autosave_revision_id = None
        self._selection = SessionSelectionState(
            active_zone_id=self._default_zone_id(self._history.current)
        )
        self._submit_current_project(immediate=immediate_calc)
        return self._history.current

    def save(self) -> Path:
        """Save the current project to its existing project_path."""
        if self._project_path is None:
            raise SessionControllerError("Project has no target path; call save_as() first.")
        return self.save_as(self._project_path)

    def save_as(self, path: Path | str) -> Path:
        """Save the current project to a new path, clearing autosave and dirty state."""
        target = Path(path)
        saved_path = save_project_file(self._history.current, target, clear_autosave=True)
        self._history.mark_saved()
        self._project_path = saved_path
        self._last_autosave_revision_id = None
        return saved_path

    def run_autosave_if_needed(self) -> Path | None:
        """Write an autosave sidecar when dirty and not already autosaved for this revision."""
        if self._project_path is None or not self.is_dirty:
            return None
        if self._last_autosave_revision_id == self.revision_id:
            return None

        autosave_path = save_autosave_file(self._history.current, self._project_path)
        self._last_autosave_revision_id = self.revision_id
        return autosave_path

    def close(self, *, discard_unsaved: bool = False) -> None:
        """Shut down the coordinator and optionally remove an unsaved autosave sidecar."""
        try:
            if discard_unsaved and self._project_path is not None:
                discard_autosave_file(self._project_path)
        finally:
            self._coordinator.shutdown()

    def _default_zone_id(self, project: CoolNetProjectSI) -> str | None:
        if not project.zones:
            return None
        return project.zones[0].zone_id

    def _require_zone(self, zone_id: str) -> ProjectZoneSI:
        try:
            return self._history.current.get_zone(zone_id)
        except (KeyError, ValueError) as exc:
            raise SessionControllerError(f"Zone not found: {zone_id!r}") from exc

    def _submit_current_project(
        self,
        *,
        immediate: bool = False,
        force_recalc: bool = False,
    ) -> CoordinatorSnapshot:
        self._calc_submission_rev += 1
        return self._coordinator.submit(
            self._calc_submission_rev,
            self._history.current,
            immediate=immediate,
            force_recalc=force_recalc,
        )

    def _normalize_selection(self) -> None:
        project = self._history.current
        zone_ids = {zone.zone_id for zone in project.zones}

        active_zone_id = self._selection.active_zone_id
        if active_zone_id is None or active_zone_id not in zone_ids:
            self._selection = SessionSelectionState(active_zone_id=self._default_zone_id(project))
            return

        zone = project.get_zone(active_zone_id)
        valid_nodes, valid_edges = _extract_zone_element_ids(zone)

        selected_nodes = self._selection.selected_node_ids
        if valid_nodes is not None:
            selected_nodes = tuple(nid for nid in selected_nodes if nid in valid_nodes)

        selected_edges = self._selection.selected_edge_ids
        if valid_edges is not None:
            selected_edges = tuple(eid for eid in selected_edges if eid in valid_edges)

        self._selection = SessionSelectionState(
            active_zone_id=active_zone_id,
            selected_node_ids=selected_nodes,
            selected_edge_ids=selected_edges,
            focused_field=self._selection.focused_field,
        )