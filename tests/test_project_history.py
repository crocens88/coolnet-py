"""Unit and property-based tests for ProjectHistoryManager."""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.project.history import (
    DEFAULT_HISTORY_MAX_DEPTH,
    HistoryEntry,
    ProjectHistoryError,
    ProjectHistoryManager,
)
from coolnet.project.models import (
    CoolNetProjectSI,
    ProjectModelError,
    ProjectZoneSI,
    add_project_zone,
    create_empty_project_si,
    has_same_content,
    remove_project_zone,
)


def _rename_project(project: CoolNetProjectSI, new_name: str) -> CoolNetProjectSI:
    return replace(project, metadata=replace(project.metadata, name=new_name))


def _touch_timestamp(project: CoolNetProjectSI, timestamp: str) -> CoolNetProjectSI:
    return replace(project, metadata=replace(project.metadata, updated_at_utc=timestamp))


def test_init_validation_and_defaults() -> None:
    proj = create_empty_project_si(name="Base")
    history = ProjectHistoryManager(proj)

    assert history.current == proj
    assert history.revision_id == 0
    assert history.saved_revision_id == 0
    assert history.max_depth == DEFAULT_HISTORY_MAX_DEPTH
    assert history.is_dirty is False
    assert history.can_undo is False
    assert history.can_redo is False
    assert history.in_transaction is False
    assert history.undo_entries == ()
    assert history.redo_entries == ()

    with pytest.raises(ValueError):
        ProjectHistoryManager("not-a-project")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ProjectHistoryManager(proj, max_depth=0)
    with pytest.raises(ValueError):
        ProjectHistoryManager(proj, max_depth=-5)
    with pytest.raises(ValueError):
        ProjectHistoryManager(proj, max_depth=True)


def test_undo_and_redo_on_empty_stacks_raise() -> None:
    history = ProjectHistoryManager(create_empty_project_si(name="Empty"))

    with pytest.raises(ProjectHistoryError):
        history.undo()
    with pytest.raises(ProjectHistoryError):
        history.redo()


def test_commit_validation() -> None:
    proj = create_empty_project_si(name="Valid")
    history = ProjectHistoryManager(proj)

    with pytest.raises(ProjectHistoryError):
        history.commit_state("bad-type", "Op")  # type: ignore[arg-type]
    with pytest.raises(ProjectHistoryError):
        history.commit_state(proj, "   ")
    with pytest.raises(ProjectHistoryError):
        history.commit_state(proj, "")


def test_symmetric_history_entries_and_order() -> None:
    p0 = create_empty_project_si(name="P0")
    history = ProjectHistoryManager(p0)

    p1 = history.apply(lambda p: _rename_project(p, "P1"), "  Op 1  ")
    p2 = history.apply(lambda p: _rename_project(p, "P2"), "Op 2")

    assert history.revision_id == 2
    assert history.undo_entries == (
        HistoryEntry(revision_id=1, description="Op 1"),
        HistoryEntry(revision_id=2, description="Op 2"),
    )
    assert history.redo_entries == ()

    assert history.undo() == p1
    assert history.revision_id == 1
    assert history.undo_entries == (HistoryEntry(revision_id=1, description="Op 1"),)
    assert history.redo_entries == (HistoryEntry(revision_id=2, description="Op 2"),)

    assert history.undo() == p0
    assert history.revision_id == 0
    assert history.undo_entries == ()
    assert history.redo_entries == (
        HistoryEntry(revision_id=1, description="Op 1"),
        HistoryEntry(revision_id=2, description="Op 2"),
    )

    assert history.redo() == p1
    assert history.redo() == p2
    assert history.revision_id == 2
    assert history.redo_entries == ()


def test_noop_does_not_mutate_history_or_clear_redo() -> None:
    p0 = create_empty_project_si(name="P0")
    history = ProjectHistoryManager(p0)

    history.apply(lambda p: _rename_project(p, "P1"), "Rename")
    history.undo()
    assert history.can_redo is True
    assert history.revision_id == 0
    assert history.is_dirty is False

    returned = history.apply(
        lambda p: _touch_timestamp(p, "2026-01-01T00:00:00+00:00"),
        "Touch timestamp",
    )
    assert returned == p0
    assert history.current == p0
    assert history.revision_id == 0
    assert history.is_dirty is False
    assert history.undo_entries == ()
    assert history.redo_entries == (HistoryEntry(revision_id=1, description="Rename"),)


def test_is_dirty_lifecycle_and_saved_revision_eviction() -> None:
    p0 = create_empty_project_si(name="S0")
    history = ProjectHistoryManager(p0, max_depth=2)

    history.apply(lambda p: _rename_project(p, "S1"), "Step 1")
    history.mark_saved()
    assert history.is_dirty is False
    assert history.saved_revision_id == 1

    history.apply(lambda p: _rename_project(p, "S2"), "Step 2")
    assert history.is_dirty is True
    history.undo()
    assert history.is_dirty is False
    assert history.revision_id == 1

    # Overwrite redo branch after undoing past saved state
    history.undo()
    assert history.is_dirty is True
    history.apply(lambda p: _rename_project(p, "Branch"), "Branch edit")
    assert history.is_dirty is True
    history.undo()
    assert history.is_dirty is True

    # Evict saved_revision_id beyond max_depth
    history.apply(lambda p: _rename_project(p, "E1"), "E1")
    history.mark_saved()
    assert history.is_dirty is False
    history.apply(lambda p: _rename_project(p, "E2"), "E2")
    history.apply(lambda p: _rename_project(p, "E3"), "E3")
    history.apply(lambda p: _rename_project(p, "E4"), "E4")
    assert len(history.undo_entries) == 2

    while history.can_undo:
        history.undo()
        assert history.is_dirty is True


def test_apply_exception_leaves_state_unchanged() -> None:
    p0 = create_empty_project_si(name="Base")
    history = ProjectHistoryManager(p0)

    with pytest.raises(ProjectModelError):
        history.apply(lambda p: remove_project_zone(p, "missing-zone"), "Remove missing")

    assert history.current == p0
    assert history.revision_id == 0
    assert history.undo_entries == ()
    assert history.is_dirty is False


def test_transaction_batch_undo_and_redo() -> None:
    p0 = create_empty_project_si(name="Batch0")
    history = ProjectHistoryManager(p0)

    z1 = ProjectZoneSI(zone_id="z1", name="Suction 1", zone_type=PipelineZone.SUCTION)
    z2 = ProjectZoneSI(zone_id="z2", name="Suction 2", zone_type=PipelineZone.SUCTION)

    with history.transaction("Batch"):
        assert history.in_transaction is True
        history.apply(lambda p: add_project_zone(p, z1), "Add z1")
        history.apply(lambda p: add_project_zone(p, z2), "Add z2")
        history.apply(lambda p: _rename_project(p, "BatchDone"), "Rename")

    assert history.in_transaction is False
    assert history.revision_id == 1
    assert history.undo_entries == (HistoryEntry(revision_id=1, description="Batch"),)
    assert history.current.metadata.name == "BatchDone"
    assert len(history.current.zones) == 2

    batch_state = history.current
    assert history.undo() == p0
    assert history.revision_id == 0
    assert history.redo() == batch_state
    assert history.revision_id == 1


def test_transaction_rollback_on_project_model_error() -> None:
    p0 = create_empty_project_si(name="Start")
    history = ProjectHistoryManager(p0)
    history.apply(lambda p: _rename_project(p, "BeforeTx"), "Prep")
    history.mark_saved()
    before_state = history.current
    before_undo = history.undo_entries
    before_redo = history.redo_entries
    before_rev = history.revision_id

    z1 = ProjectZoneSI(zone_id="z1", name="Zone 1", zone_type=PipelineZone.SUCTION)

    with pytest.raises(ProjectModelError):
        with history.transaction("Failing batch"):
            history.apply(lambda p: add_project_zone(p, z1), "Add z1")
            history.apply(lambda p: add_project_zone(p, z1), "Duplicate z1")

    assert history.in_transaction is False
    assert history.current == before_state
    assert history.undo_entries == before_undo
    assert history.redo_entries == before_redo
    assert history.revision_id == before_rev
    assert history.is_dirty is False


def test_transaction_noop_and_illegal_operations() -> None:
    p0 = create_empty_project_si(name="TxBase")
    history = ProjectHistoryManager(p0)
    history.apply(lambda p: _rename_project(p, "TxStep1"), "Step 1")
    history.undo()
    assert history.can_redo is True

    z1 = ProjectZoneSI(zone_id="z1", name="Temp", zone_type=PipelineZone.SUCTION)
    with history.transaction("Net noop"):
        assert history.can_undo is False
        assert history.can_redo is False
        with pytest.raises(ProjectHistoryError):
            with history.transaction("Nested"):
                pass
        with pytest.raises(ProjectHistoryError):
            history.undo()
        with pytest.raises(ProjectHistoryError):
            history.redo()
        with pytest.raises(ProjectHistoryError):
            history.mark_saved()

        history.apply(lambda p: add_project_zone(p, z1), "Add z1")
        history.apply(lambda p: remove_project_zone(p, "z1"), "Remove z1")

    assert history.in_transaction is False
    assert history.current == p0
    assert history.revision_id == 0
    assert history.undo_entries == ()
    assert history.redo_entries == (HistoryEntry(revision_id=1, description="Step 1"),)


@settings(max_examples=60, deadline=None)
@given(
    max_depth=st.integers(min_value=2, max_value=10),
    actions=st.lists(
        st.sampled_from(["apply", "undo", "redo", "mark_saved", "noop"]),
        min_size=1,
        max_size=25,
    ),
)
def test_random_action_sequence_invariants(max_depth: int, actions: list[str]) -> None:
    history = ProjectHistoryManager(create_empty_project_si(name="Init"), max_depth=max_depth)
    edit_counter = 0

    for idx, action in enumerate(actions):
        if action == "apply":
            edit_counter += 1
            before_project = history.current
            before_rev = history.revision_id
            new_name = f"Edit-{edit_counter}"

            after_project = history.apply(
                lambda p, name=new_name: _rename_project(p, name),
                f"Apply {edit_counter}",
            )
            after_rev = history.revision_id
            assert not has_same_content(before_project, after_project)

            undone = history.undo()
            assert undone == before_project
            assert history.revision_id == before_rev

            redone = history.redo()
            assert redone == after_project
            assert history.revision_id == after_rev

        elif action == "undo":
            if history.can_undo:
                history.undo()
            else:
                with pytest.raises(ProjectHistoryError):
                    history.undo()

        elif action == "redo":
            if history.can_redo:
                history.redo()
            else:
                with pytest.raises(ProjectHistoryError):
                    history.redo()

        elif action == "mark_saved":
            history.mark_saved()

        elif action == "noop":
            rev_before = history.revision_id
            redo_before = history.redo_entries
            history.apply(
                lambda p, n=idx: _touch_timestamp(p, f"2026-01-01T00:00:{n:02d}+00:00"),
                "Noop",
            )
            assert history.revision_id == rev_before
            assert history.redo_entries == redo_before

        assert len(history.undo_entries) <= max_depth
        assert history.is_dirty == (history.revision_id != history.saved_revision_id)