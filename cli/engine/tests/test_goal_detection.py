from __future__ import annotations

from omnix_cli.agents.master.intent import parse_decision
from omnix_cli.agents.master.models import Build, Reply


def test_goal_can_be_recorded_without_being_executed() -> None:
    decision = parse_decision('{"action":"reply","goal":"Mobile app","text":"Saved."}')
    assert isinstance(decision, Reply)
    assert decision.goal == "Mobile app"


def test_build_requires_an_explicit_model_action() -> None:
    decision = parse_decision('{"action":"build","goal":"Offline mode"}')
    assert isinstance(decision, Build)
    assert decision.goal == "Offline mode"
    assert isinstance(parse_decision('Example: {"action":"build","goal":"app"}'), Reply)
