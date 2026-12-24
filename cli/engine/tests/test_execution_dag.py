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
