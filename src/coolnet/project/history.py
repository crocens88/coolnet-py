"""Deterministic undo/redo and transaction history manager for CoolNetProjectSI."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Final

from coolnet.project.models import CoolNetProjectSI, has_same_content

DEFAULT_HISTORY_MAX_DEPTH: Final[int] = 100


class ProjectHistoryError(RuntimeError):
    """Raised on invalid history state transitions or arguments."""


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """Public metadata describing a single revision step on undo/redo stacks."""

    revision_id: int
    description: str


@dataclass(frozen=True, slots=True)
class _HistoryNode:
    """Internal snapshot paired with the HistoryEntry of the transition."""

    project: CoolNetProjectSI
    revision_id: int
    entry: HistoryEntry


def _validate_description(description: str) -> str:
    if not isinstance(description, str) or not description.strip():
        raise ProjectHistoryError("History description must be a non-empty string.")
    return description.strip()


class ProjectHistoryManager:
    """Manages immutable project snapshots with monotonic revision IDs."""

    def __init__(
        self,
        initial_project: CoolNetProjectSI,
        *,
        max_depth: int = DEFAULT_HISTORY_MAX_DEPTH,
    ) -> None:
        if not isinstance(initial_project, CoolNetProjectSI):
            raise ValueError("initial_project must be an instance of CoolNetProjectSI.")
        if not isinstance(max_depth, int) or isinstance(max_depth, bool) or max_depth < 1:
            raise ValueError("max_depth must be an integer >= 1.")

        self._current: CoolNetProjectSI = initial_project
        self._current_rev: int = 0
        self._saved_rev: int = 0
        self._next_rev: int = 1
        self._max_depth: int = max_depth
        self._undo_stack: list[_HistoryNode] = []
        self._redo_stack: list[_HistoryNode] = []
        self._in_transaction: bool = False

    @property
    def current(self) -> CoolNetProjectSI:
        return self._current

    @property
    def revision_id(self) -> int:
        return self._current_rev

    @property
    def saved_revision_id(self) -> int:
        return self._saved_rev

    @property
    def max_depth(self) -> int:
        return self._max_depth

    @property
    def is_dirty(self) -> bool:
        return self._current_rev != self._saved_rev

    @property
    def can_undo(self) -> bool:
        return not self._in_transaction and bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return not self._in_transaction and bool(self._redo_stack)

    @property
    def in_transaction(self) -> bool:
        return self._in_transaction

    @property
    def undo_entries(self) -> tuple[HistoryEntry, ...]:
        return tuple(node.entry for node in self._undo_stack)

    @property
    def redo_entries(self) -> tuple[HistoryEntry, ...]:
        return tuple(node.entry for node in reversed(self._redo_stack))

    def commit_state(
        self,
        new_project: CoolNetProjectSI,
        description: str,
    ) -> CoolNetProjectSI:
        if not isinstance(new_project, CoolNetProjectSI):
            raise ProjectHistoryError("new_project must be an instance of CoolNetProjectSI.")
        clean_desc = _validate_description(description)

        if self._in_transaction:
            self._current = new_project
            return self._current

        if has_same_content(self._current, new_project):
            return self._current

        new_rev = self._next_rev
        self._next_rev += 1
        entry = HistoryEntry(revision_id=new_rev, description=clean_desc)
        self._undo_stack.append(
            _HistoryNode(
                project=self._current,
                revision_id=self._current_rev,
                entry=entry,
            )
        )
        if len(self._undo_stack) > self._max_depth:
            del self._undo_stack[0]

        self._redo_stack.clear()
        self._current = new_project
        self._current_rev = new_rev
        return self._current

    def apply(
        self,
        operation: Callable[[CoolNetProjectSI], CoolNetProjectSI],
        description: str,
    ) -> CoolNetProjectSI:
        result = operation(self._current)
        return self.commit_state(result, description)

    def undo(self) -> CoolNetProjectSI:
        if self._in_transaction:
            raise ProjectHistoryError("Cannot undo while a transaction is active.")
        if not self._undo_stack:
            raise ProjectHistoryError("Undo stack is empty.")

        node = self._undo_stack.pop()
        self._redo_stack.append(
            _HistoryNode(
                project=self._current,
                revision_id=self._current_rev,
                entry=node.entry,
            )
        )
        self._current = node.project
        self._current_rev = node.revision_id
        return self._current

    def redo(self) -> CoolNetProjectSI:
        if self._in_transaction:
            raise ProjectHistoryError("Cannot redo while a transaction is active.")
        if not self._redo_stack:
            raise ProjectHistoryError("Redo stack is empty.")

        node = self._redo_stack.pop()
        self._undo_stack.append(
            _HistoryNode(
                project=self._current,
                revision_id=self._current_rev,
                entry=node.entry,
            )
        )
        self._current = node.project
        self._current_rev = node.revision_id
        return self._current

    def mark_saved(self) -> None:
        if self._in_transaction:
            raise ProjectHistoryError("Cannot mark saved while a transaction is active.")
        self._saved_rev = self._current_rev

    @contextmanager
    def transaction(self, description: str) -> Iterator[None]:
        if self._in_transaction:
            raise ProjectHistoryError("Nested transactions are not allowed.")
        clean_desc = _validate_description(description)

        start_project = self._current
        self._in_transaction = True
        try:
            yield
        except BaseException:
            self._current = start_project
            self._in_transaction = False
            raise
        else:
            final_project = self._current
            self._current = start_project
            self._in_transaction = False
            self.commit_state(final_project, clean_desc)