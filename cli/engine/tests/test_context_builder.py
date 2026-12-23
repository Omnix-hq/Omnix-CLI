from __future__ import annotations

from pathlib import Path

from omnix_cli.agents.master.context_builder import MasterContextBuilder
from omnix_cli.core.state_manager import StateManager
from omnix_cli.memory.memory_manager import MemoryManager
from omnix_cli.schemas.memory import ConversationRole


def test_context_builder_includes_blueprint_and_memory(tmp_path: Path) -> None:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="CRM", description="SaaS CRM")
    memory_manager = MemoryManager(state_manager)
    memory_manager.add_goal("Build SaaS CRM")
    memory_manager.add_decision("Use FastAPI")
    memory_manager.add_conversation(ConversationRole.USER, "Build a CRM")

    context = MasterContextBuilder(state_manager, memory_manager).build_context()

    assert "Project Name:\nCRM" in context
    assert "Description:\nSaaS CRM" in context
    assert "- Build SaaS CRM (active)" in context
    assert "- Use FastAPI" in context
    assert "- user: Build a CRM" in context
    assert "Known Issues:\nNone" in context


def test_nonpositive_history_limits_exclude_private_context(tmp_path: Path) -> None:
    state = StateManager(tmp_path)
    state.init_project()
    memory = MemoryManager(state)
    for i in range(3):
        memory.add_decision(f"Private decision {i}")
        memory.add_conversation(ConversationRole.USER, f"Private message {i}")
    for limit in (0, -1):
        context = MasterContextBuilder(state, memory, limit, limit).build_context()
        assert "Private" not in context
    context = MasterContextBuilder(state, memory, 1, 1).build_context()
    assert "Private decision 2" in context and "Private message 2" in context
    assert "Private decision 1" not in context and "Private message 1" not in context
