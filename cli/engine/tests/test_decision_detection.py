from pathlib import Path

from omnix_cli.agents.master.intent import parse_decision
from omnix_cli.agents.master.memory_manager import record_updates
from omnix_cli.core.state_manager import StateManager
from omnix_cli.memory.memory_manager import MemoryManager


def test_model_decisions_deduplicate_across_turns(tmp_path: Path) -> None:
    state = StateManager(tmp_path)
    state.init_project()
    memory = MemoryManager(state)
    decision = parse_decision(
        '{"action":"reply","text":"Saved.","decisions":["Use React","use  react"]}'
    )
    assert record_updates(memory, decision) == (None, ["Use React"])
    record_updates(memory, decision)
    assert [item.title for item in memory.load_memory().decisions] == ["Use React"]
