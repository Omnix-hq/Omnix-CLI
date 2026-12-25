"""Regression tests for execution DAG task identity."""

import pytest

from omnix_cli.agents.coordinator.dag import build_execution_batches
from omnix_cli.core.exceptions import CyclicDependencyError, ExecutionPlanError
from omnix_cli.schemas.tasks import TaskAssignedAgent, TaskDefinition


def _task(task_id: str, *dependencies: str) -> TaskDefinition:
    return TaskDefinition(
        id=task_id,
        title="Same task title",
        assigned_agent=TaskAssignedAgent.BACKEND,
        blueprint_reference="ref",
        dependencies=list(dependencies),
    )


def test_duplicate_task_id_is_not_a_cycle() -> None:
    tasks = [_task("t1"), _task("t2"), _task("t1")]
    with pytest.raises(ExecutionPlanError, match="Duplicate task ID 't1'") as exc:
        build_execution_batches(tasks)
    assert not isinstance(exc.value, CyclicDependencyError)


def test_distinct_tasks_with_same_title_share_a_batch() -> None:
    batches = build_execution_batches([_task("t1"), _task("t2")])
    assert len(batches) == 1
    assert batches[0].task_ids == ["t1", "t2"]


def test_missing_dependency_diagnostic_is_unchanged() -> None:
    with pytest.raises(ExecutionPlanError) as exc:
        build_execution_batches([_task("t1", "missing")])
    assert str(exc.value) == (
        "Task 't1' declares dependency 'missing' which does not exist in the task plan."
    )


def test_cycle_distinguishes_downstream_blocked_task() -> None:
    # a <-> b is the cycle; c depends on a and is only blocked by it.
    tasks = [_task("a", "b"), _task("b", "a"), _task("c", "a")]
    with pytest.raises(CyclicDependencyError) as exc:
        build_execution_batches(tasks)
    assert str(exc.value) == (
        "Cyclic dependency detected among tasks: ['a', 'b']. "
        "Cannot build a valid execution plan. "
        "Tasks blocked by the cycle (not part of it): ['c']."
    )


def test_self_dependency_is_a_cycle() -> None:
    with pytest.raises(CyclicDependencyError) as exc:
        build_execution_batches([_task("a", "a")])
    assert str(exc.value) == (
        "Cyclic dependency detected among tasks: ['a']. "
        "Cannot build a valid execution plan."
    )


def test_two_independent_cycles() -> None:
    tasks = [
        _task("a", "b"),
        _task("b", "a"),
        _task("x", "y"),
        _task("y", "x"),
        _task("c", "a"),
    ]
    with pytest.raises(CyclicDependencyError) as exc:
        build_execution_batches(tasks)
    assert str(exc.value) == (
        "Cyclic dependency detected among tasks: ['a', 'b', 'x', 'y']. "
        "Cannot build a valid execution plan. "
        "Tasks blocked by the cycle (not part of it): ['c']."
    )


def test_removing_cycle_edge_unblocks_downstream_tasks() -> None:
    # Without a -> b, a is ready first; b and c then run together.
    tasks = [_task("a"), _task("b", "a"), _task("c", "a")]
    batches = build_execution_batches(tasks)
    assert [batch.task_ids for batch in batches] == [["a"], ["b", "c"]]
