from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from omnix_cli.agents.master.agent import MasterAgent
from omnix_cli.agents.master.prompts import BUILD_REVIEW, PREVIEW_REVIEW
from omnix_cli.core.state_manager import StateManager
from omnix_cli.memory.memory_manager import MemoryManager
from omnix_cli.providers.base import BaseProvider
from omnix_cli.providers.exceptions import ProviderRequestError
from omnix_cli.providers.registry import ProviderRegistry
from omnix_cli.schemas.build import BuildOutcome, BuildReport
from omnix_cli.schemas.tasks import AgentRole


def configured(tmp_path: Path, *responses: str) -> tuple[MasterAgent, list[dict[str, str]]]:
    requests = []

    class Model(BaseProvider):
        @property
        def provider_name(self) -> str:
            return "mock"

        async def generate(
            self, prompt: str, system_prompt: str | None = None, temperature: float = 0.2
        ) -> str:
            assert system_prompt
            if system_prompt == BUILD_REVIEW:
                assert "Proposed action:" in prompt
                requests.append({"review": prompt})
                return responses[len(requests) - 1]
            if system_prompt == PREVIEW_REVIEW:
                requests.append({"review": prompt})
                return responses[len(requests) - 1]
            assert "Master Agent" in system_prompt
            assert "stop_preview" in system_prompt and "start_preview" in system_prompt
            data, message = prompt.split("\n\nLatest user message:\n", 1)
            request = {"project_context": json.loads(data.partition(": ")[2]), "message": message}
            assert "Goals:" in request["project_context"]
            assert request["message"] not in system_prompt
            requests.append(request)
            return responses[len(requests) - 1]

    state = StateManager(tmp_path)
    state.init_project(project_name="CRM")
    state.save_models(
        state.load_models().with_assignment(AgentRole.MASTER, provider="mock", model="master-model")
    )
    registry = ProviderRegistry()
    registry.register("mock", Model)
    return MasterAgent(MemoryManager(state), provider_registry=registry), requests


def test_context_and_memory_follow_the_model_not_user_verbs(tmp_path: Path) -> None:
    agent, requests = configured(
        tmp_path,
        '{"action":"reply","text":"Which part failed?"}',
        '{"action":"reply","text":"Saved.","goal":"Offline CRM","decisions":["Use SQLite"]}',
        "The CRM should work offline.",
    )
    assert asyncio.run(agent.handle_message("Build is failing")) == "Which part failed?"
    assert agent.memory_manager.load_memory().goals == []
    asyncio.run(agent.handle_message("CRM sin conexión, con SQLite. Recuérdalo."))
    response = asyncio.run(agent.handle_message("What was our goal?"))
    assert response == "The CRM should work offline."
    assert "Build is failing" not in requests[0]["project_context"]
    assert "Which part failed?" in requests[1]["project_context"]
    assert "Offline CRM" in requests[2]["project_context"]
    memory = agent.memory_manager.load_memory()
    assert [item.title for item in memory.goals] == ["Offline CRM"]
    assert [item.title for item in memory.decisions] == ["Use SQLite"]
    assert len(memory.conversations) == 6
    assert memory.conversations[-1].content == response
    assert memory.agent_outputs[-1].content["provider"] == "mock"
    assert memory.agent_outputs[-1].content["model"] == "master-model"


def test_follow_up_passes_resolved_goal_to_orchestrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent, requests = configured(
        tmp_path,
        '{"action":"reply","text":"Use local storage."}',
        '{"action":"build","goal":"Add offline mode using local storage"}',
        "YES",
    )
    state = agent.state_manager
    models = state.load_models()
    for role in AgentRole:
        models = models.with_assignment(role, provider="mock", model="test")
    state.save_models(models)
    goals = []

    async def run(self: object, goal: str) -> BuildReport:
        goals.append(goal)
        return BuildReport(run_id="test-run", goal=goal, outcome=BuildOutcome.SUCCESS)

    monkeypatch.setattr("omnix_cli.agents.master.agent.AutonomousOrchestrator.build", run)
    asyncio.run(agent.handle_message("Create offline mode, but first explain the approach."))
    assert goals == []
    result = asyncio.run(agent.handle_message("Yes, go ahead with that."))
    assert goals == ["Add offline mode using local storage"]
    assert "test-run" in result and not agent.action_failed
    assert len(requests) == 3
    assert goals[0] in requests[-1]["review"]


@pytest.mark.parametrize("review", ["NO", "maybe", "", "YES, but wait."])
def test_unconfirmed_build_does_not_change_project_memory(tmp_path: Path, review: str) -> None:
    agent, _ = configured(
        tmp_path, '{"action":"build","goal":"Calculator","decisions":["Use JS"]}', review
    )
    answer = asyncio.run(agent.handle_message("Explain the calculator first."))
    assert "?" in answer
    memory = agent.memory_manager.load_memory()
    assert not memory.goals and not memory.decisions
    assert not agent.state_manager.build_report_path.exists()


def test_missing_roles_do_not_start_a_partial_build(tmp_path: Path) -> None:
    agent, _ = configured(tmp_path, '{"action":"build","goal":"A clock"}', "YES")
    result = asyncio.run(agent.handle_message("A clock please."))
    assert "No build was started" in result and "architect" in result
    assert agent.action_failed and not agent.state_manager.build_report_path.exists()


def test_offline_turn_is_saved_without_guessing_intent(tmp_path: Path) -> None:
    state = StateManager(tmp_path)
    state.init_project()
    agent = MasterAgent(MemoryManager(state))
    for message in ["Build a CRM", "We will use FastAPI.", "kill all the localhost"]:
        assert "Master Agent recorded" in asyncio.run(agent.handle_message(message))
    memory = state.load_memory()
    assert not memory.goals and not memory.decisions
    assert len(memory.conversations) == 6 and not state.build_report_path.exists()


@pytest.mark.parametrize(
    "response",
    [
        "",
        '{"action":"shell","command":"anything"}',
        '{"action":"build","goal":" "}',
        '{"action":"reply","action":"start_preview"}',
        '{"action":"stop_preview","pid":34}',
        '{"action":"start_preview","port":true}',
        '{"action":"start_preview","port":65536}',
        '{"action":"build","goal":"invalid"} trailing',
        '{"action":"reply","text":" "}',
        '[{"action":"stop_preview"}]',
        '{"action":"stop_preview","port":"8000"}',
        '{"action":"reply","text":"ok","decisions":["Use SQL"," "]}',
    ],
)
def test_invalid_model_output_has_no_effects(tmp_path: Path, response: str) -> None:
    agent, _ = configured(tmp_path, response)
    with pytest.raises(ProviderRequestError):
        asyncio.run(agent.handle_message("Build a clock"))
    memory = agent.memory_manager.load_memory()
    assert not memory.goals and not memory.decisions
    assert not agent.state_manager.build_report_path.exists()
    assert not list(agent.state_manager.project_dir.glob("preview-*"))


def test_conversational_formatting_cannot_request_side_effects(tmp_path: Path) -> None:
    agent, _ = configured(
        tmp_path,
        '```json\n{"action":"reply","text":"Hello!"}\n```',
        '{"action":"reply","text":"First line\nSecond line"}',
        "```sh\nomnix chat --stop-preview\n```",
        '{"action":"build","goal":"first\nsecond"}',
    )
    assert asyncio.run(agent.handle_message("Hi")) == "Hello!"
    assert asyncio.run(agent.handle_message("Give me two lines.")) == "First line\nSecond line"
    assert asyncio.run(agent.handle_message("Example?")).startswith("```sh")
    with pytest.raises(ProviderRequestError):
        asyncio.run(agent.handle_message("Why?"))
    assert not agent.memory_manager.load_memory().goals
