"""Apply only memory updates explicitly returned in a validated model turn."""

from omnix_cli.agents.master.models import Decision, Preview
from omnix_cli.memory.memory_manager import MemoryManager


def record_updates(memory: MemoryManager, decision: Decision) -> tuple[str | None, list[str]]:
    if isinstance(decision, Preview):
        return None, []
    goal = memory.add_goal(decision.goal).title if decision.goal else None
    titles = [memory.add_decision(title).title for title in decision.decisions]
    return goal, list(dict.fromkeys(titles))
