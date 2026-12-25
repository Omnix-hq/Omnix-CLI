"""DAG builder and topological-sort batcher for task dependency analysis."""

from __future__ import annotations

from collections import deque

from omnix_cli.core.exceptions import CyclicDependencyError, ExecutionPlanError
from omnix_cli.schemas.execution import ExecutionBatch
from omnix_cli.schemas.tasks import TaskDefinition


def build_execution_batches(tasks: list[TaskDefinition]) -> list[ExecutionBatch]:
    """Analyse task dependencies, validate the DAG, and return ordered batches.

    Tasks with no unresolved dependencies are placed in the same batch and can
    run concurrently.  Batches themselves are ordered sequentially so that a
    task's dependencies are always satisfied before it starts.

    Raises:
        ExecutionPlanError: if task IDs are duplicated or a dependency references
            a task ID that does not exist in ``tasks``.
        CyclicDependencyError: if the dependency graph contains a cycle.
    """
    task_ids: set[str] = set()
    for task in tasks:
        if task.id in task_ids:
            raise ExecutionPlanError(f"Duplicate task ID '{task.id}' in the task plan.")
        task_ids.add(task.id)

    # Validate that all declared dependency IDs exist
    for task in tasks:
        for dep_id in task.dependencies:
            if dep_id not in task_ids:
                msg = (
                    f"Task '{task.id}' declares dependency '{dep_id}' "
                    "which does not exist in the task plan."
                )
                raise ExecutionPlanError(msg)

    # Build adjacency structures for Kahn's algorithm (BFS topological sort)
    # in_degree[task_id] = number of unresolved prerequisites
    in_degree: dict[str, int] = {t.id: 0 for t in tasks}
    # dependents[dep_id] = list of task IDs that depend on dep_id
    dependents: dict[str, list[str]] = {t.id: [] for t in tasks}
    # deps_of[task_id] = list of dependency task IDs
    deps_of: dict[str, list[str]] = {t.id: [] for t in tasks}

    for task in tasks:
        in_degree[task.id] = len(task.dependencies)
        deps_of[task.id] = list(task.dependencies)
        for dep_id in task.dependencies:
            dependents[dep_id].append(task.id)

    # Kahn's BFS — produces level-by-level batches
    batches: list[ExecutionBatch] = []
    queue: deque[str] = deque(
        tid for tid, deg in in_degree.items() if deg == 0
    )
    processed = 0

    while queue:
        # Everything currently in the queue is independent → one batch
        batch_task_ids = list(queue)
        queue.clear()

        batches.append(
            ExecutionBatch(batch_index=len(batches), task_ids=batch_task_ids)
        )
        processed += len(batch_task_ids)

        # Decrement in-degree for tasks that depended on just-processed ones
        next_ready: list[str] = []
        for tid in batch_task_ids:
            for dependent_id in dependents[tid]:
                in_degree[dependent_id] -= 1
                if in_degree[dependent_id] == 0:
                    next_ready.append(dependent_id)

        for tid in next_ready:
            queue.append(tid)

    if processed != len(tasks):
        # Not all tasks were processed → a cycle exists.  Distinguish true
        # cycle members (SCCs of size > 1, or self-loops) from tasks that
        # merely depend on a cycle and are blocked by it (issue #200).
        remaining = [tid for tid, deg in in_degree.items() if deg > 0]
        remaining_set = set(remaining)

        cycle_members = _find_cycle_members(
            {tid: [dep for dep in deps_of[tid] if dep in remaining_set] for tid in remaining}
        )
        blocked_by_cycle = sorted(remaining_set - cycle_members)

        msg = (
            f"Cyclic dependency detected among tasks: {sorted(cycle_members)}. "
            "Cannot build a valid execution plan."
        )
        if blocked_by_cycle:
            msg += (
                f" Tasks blocked by the cycle (not part of it): "
                f"{blocked_by_cycle}."
            )
        raise CyclicDependencyError(msg)

    return batches


def _find_cycle_members(graph: dict[str, list[str]]) -> set[str]:
    """Return task IDs that are members of a cycle in ``graph``.

    Uses Tarjan's SCC algorithm: an SCC forms a cycle when it has more than
    one member, or a single member that depends on itself.
    """
    index_counter = 0
    index: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []

    cycle_members: set[str] = set()

    for root in graph:
        if root in index:
            continue
        # Iterative Tarjan to avoid recursion limits on deep graphs.
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, child_pos = work[-1]
            if child_pos == 0:
                index[node] = lowlink[node] = index_counter
                index_counter += 1
                stack.append(node)
                on_stack.add(node)

            children = graph[node]
            advanced = False
            while child_pos < len(children):
                child = children[child_pos]
                child_pos += 1
                if child not in index:
                    work[-1] = (node, child_pos)
                    work.append((child, 0))
                    advanced = True
                    break
                if child in on_stack:
                    lowlink[node] = min(lowlink[node], index[child])
            if advanced:
                continue

            work[-1] = (node, child_pos)
            if child_pos >= len(children):
                work.pop()
                if lowlink[node] == index[node]:
                    scc: list[str] = []
                    while True:
                        member = stack.pop()
                        on_stack.discard(member)
                        scc.append(member)
                        if member == node:
                            break
                    if len(scc) > 1 or node in graph[node]:
                        cycle_members.update(scc)
                if work:
                    parent = work[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[node])

    return cycle_members


def build_dependency_map(tasks: list[TaskDefinition]) -> dict[str, list[str]]:
    """Return a mapping of task_id → list of dependency task IDs."""
    return {t.id: list(t.dependencies) for t in tasks}


def build_agent_map(tasks: list[TaskDefinition]) -> dict[str, str]:
    """Return a mapping of task_id → assigned agent name."""
    return {t.id: t.assigned_agent.value for t in tasks}
