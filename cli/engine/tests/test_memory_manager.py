from __future__ import annotations

from pathlib import Path

from omnix_cli.core.state_manager import StateManager
from omnix_cli.memory.memory_manager import MemoryManager
from omnix_cli.schemas.memory import ConversationRole, GoalStatus


def test_memory_manager_persists_conversations_goals_and_decisions(tmp_path: Path) -> None:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="CRM")
    memory_manager = MemoryManager(state_manager)

    memory_manager.add_conversation(ConversationRole.USER, "Build a CRM")
    goal = memory_manager.add_goal("Build a CRM")
    decision = memory_manager.add_decision("Use FastAPI")

    reloaded = MemoryManager(StateManager(tmp_path)).load_memory()

    assert reloaded.conversations[0].content == "Build a CRM"
    assert reloaded.goals[0].id == goal.id
    assert reloaded.goals[0].status == GoalStatus.ACTIVE
    assert reloaded.decisions[0].id == decision.id


def test_memory_manager_deduplicates_goals_and_decisions(tmp_path: Path) -> None:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="CRM")
    memory_manager = MemoryManager(state_manager)

    first_goal = memory_manager.add_goal("Build a CRM")
    second_goal = memory_manager.add_goal(" build   a crm ")
    first_decision = memory_manager.add_decision("Use FastAPI")
    second_decision = memory_manager.add_decision("use fastapi")

    memory = memory_manager.load_memory()
    assert first_goal.id == second_goal.id
    assert first_decision.id == second_decision.id
    assert len(memory.goals) == 1
    assert len(memory.decisions) == 1


def test_memory_manager_zero_limit_returns_empty_and_preserves_store(tmp_path: Path) -> None:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="CRM")
    memory_manager = MemoryManager(state_manager)

    # Empty store
    assert memory_manager.get_recent_conversations(limit=0) == []
    assert memory_manager.get_decisions(limit=0) == []

    # Populated store
    memory_manager.add_conversation(ConversationRole.USER, "First message")
    memory_manager.add_conversation(ConversationRole.ASSISTANT, "Second message")
    memory_manager.add_decision("Use FastAPI")
    memory_manager.add_decision("Use SQLite")

    assert memory_manager.get_recent_conversations(limit=0) == []
    assert memory_manager.get_decisions(limit=0) == []
    assert memory_manager.get_recent_conversations(limit=-1) == []
    assert memory_manager.get_decisions(limit=-1) == []

    # Stored records remain intact after zero-limit reads
    reloaded = memory_manager.load_memory()
    assert [entry.content for entry in reloaded.conversations] == [
        "First message",
        "Second message",
    ]
    assert [decision.title for decision in reloaded.decisions] == [
        "Use FastAPI",
        "Use SQLite",
    ]


def test_memory_manager_limit_two_returns_newest_chronologically(tmp_path: Path) -> None:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="CRM")
    memory_manager = MemoryManager(state_manager)

    for index in range(1, 4):
        memory_manager.add_conversation(ConversationRole.USER, f"Message {index}")
        memory_manager.add_decision(f"Decision {index}")

    recent_conversations = memory_manager.get_recent_conversations(limit=2)
    recent_decisions = memory_manager.get_decisions(limit=2)

    assert [entry.content for entry in recent_conversations] == ["Message 2", "Message 3"]
    assert [decision.title for decision in recent_decisions] == ["Decision 2", "Decision 3"]


def test_memory_manager_default_limits_preserve_conversation_and_decision_defaults(
    tmp_path: Path,
) -> None:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="CRM")
    memory_manager = MemoryManager(state_manager)

    for index in range(1, 13):
        memory_manager.add_conversation(ConversationRole.USER, f"Message {index}")
        memory_manager.add_decision(f"Decision {index}")

    recent_conversations = memory_manager.get_recent_conversations()
    all_decisions = memory_manager.get_decisions()

    assert [entry.content for entry in recent_conversations] == [
        f"Message {index}" for index in range(3, 13)
    ]
    assert [decision.title for decision in all_decisions] == [
        f"Decision {index}" for index in range(1, 13)
    ]
