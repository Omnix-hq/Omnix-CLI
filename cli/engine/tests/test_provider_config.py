from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import omnix_cli.cli.commands.config as config_module
from omnix_cli.cli.main import app
from omnix_cli.core.settings import Settings
from omnix_cli.core.state_manager import StateManager
from omnix_cli.providers.base import BaseProvider
from omnix_cli.providers.registry import ProviderRegistry
from omnix_cli.schemas.models import ModelsConfig
from omnix_cli.schemas.tasks import AgentRole

runner = CliRunner()


def test_models_config_accepts_legacy_role_to_model_strings() -> None:
    models = ModelsConfig.model_validate({"master": "gpt-5"})

    assert models.model_for(AgentRole.MASTER) == "gpt-5"
    assert models.provider_for(AgentRole.MASTER) is None


def test_models_config_accepts_provider_model_assignments() -> None:
    models = ModelsConfig.model_validate(
        {"master": {"provider": "OpenAI", "model": "gpt-5"}}
    )

    assert models.provider_for(AgentRole.MASTER) == "openai"
    assert models.model_for(AgentRole.MASTER) == "gpt-5"


def test_config_preserves_legacy_json_output_while_persisting_provider(
    tmp_path: Path,
) -> None:
    runner.invoke(app, ["init", "--workspace", str(tmp_path)])

    result = runner.invoke(
        app,
        [
            "config",
            "--workspace",
            str(tmp_path),
            "--set",
            "master=openai:gpt-5",
            "--json",
        ],
    )

    assert result.exit_code == 0
    assert json.loads(result.stdout)["master"] == "gpt-5"

    models = ModelsConfig.model_validate_json(
        (tmp_path / ".project" / "models.json").read_text(encoding="utf-8")
    )
    assert models.provider_for(AgentRole.MASTER) == "openai"
    assert models.model_for(AgentRole.MASTER) == "gpt-5"


def test_models_command_prints_provider_assignments(tmp_path: Path) -> None:
    runner.invoke(app, ["init", "--workspace", str(tmp_path)])
    runner.invoke(
        app,
        [
            "config",
            "--workspace",
            str(tmp_path),
            "--set",
            "frontend=google:gemini-2.5-pro",
        ],
    )

    result = runner.invoke(app, ["models", "--workspace", str(tmp_path)])

    assert result.exit_code == 0
    assert "frontend" in result.stdout
    assert "provider: google" in result.stdout
    assert "model: gemini-2.5-pro" in result.stdout


def test_models_command_hints_at_config_when_no_roles_are_set(tmp_path: Path) -> None:
    runner.invoke(app, ["init", "--workspace", str(tmp_path)])

    result = runner.invoke(app, ["models", "--workspace", str(tmp_path)])

    assert result.exit_code == 0
    assert "<unset>" in result.stdout
    assert result.stdout.count("Run `omnix config --help`") == 1


def test_models_command_drops_the_hint_once_a_role_is_set(tmp_path: Path) -> None:
    runner.invoke(app, ["init", "--workspace", str(tmp_path)])
    runner.invoke(
        app,
        [
            "config",
            "--workspace",
            str(tmp_path),
            "--set",
            "frontend=google:gemini-2.5-pro",
        ],
    )

    result = runner.invoke(app, ["models", "--workspace", str(tmp_path)])

    assert result.exit_code == 0
    assert "Run `omnix config --help`" not in result.stdout


def test_models_command_json_output_has_no_hint(tmp_path: Path) -> None:
    runner.invoke(app, ["init", "--workspace", str(tmp_path)])

    result = runner.invoke(app, ["models", "--workspace", str(tmp_path), "--json"])

    assert result.exit_code == 0
    assert "Run `omnix config --help`" not in result.stdout
    payload = json.loads(result.stdout)
    assert payload == ModelsConfig.model_validate(payload).model_dump(mode="json")


def test_models_command_reports_invalid_utf8_without_traceback(tmp_path: Path) -> None:
    runner.invoke(app, ["init", "--workspace", str(tmp_path)])
    models_path = StateManager(tmp_path).models_path
    invalid = b'{"master": "\xff"}'
    models_path.write_bytes(invalid)

    result = runner.invoke(app, ["models", "--workspace", str(tmp_path), "--json"])

    assert result.exit_code != 0
    assert result.stdout == ""
    assert str(models_path) in result.stderr
    assert "Invalid UTF-8" in result.stderr
    assert "Traceback" not in result.stderr
    assert models_path.read_bytes() == invalid


def test_reject_unknown_provider_without_partial_write(tmp_path: Path) -> None:
    assert runner.invoke(app, ["init", "--workspace", str(tmp_path)]).exit_code == 0
    args = ["config", "--workspace", str(tmp_path)]
    assert runner.invoke(app, [*args, "--set", "master=OpenAI:original"]).exit_code == 0
    path = tmp_path / ".project" / "models.json"
    before = path.read_bytes()
    result = runner.invoke(
        app, [*args, "--set", "master=updated", "--set", "frontend=opneai:bad"]
    )
    assert result.exit_code == 1
    assert "Unknown provider 'opneai'" in result.stderr
    assert "openai" in result.stderr
    assert path.read_bytes() == before


class LocalProvider(BaseProvider):
    @property
    def provider_name(self) -> str:
        return "local-lab"

    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
    ) -> str:
        self._validate_prompt(prompt)
        return "local provider ready"


def test_config_accepts_registered_custom_provider_alias(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    # Windows resolves the home directory via USERPROFILE, POSIX via HOME;
    # set both so the fixture isolates the real home on every platform.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    assert Path.home() == home

    def build_registry(settings: Settings | None = None) -> ProviderRegistry:
        registry = ProviderRegistry(settings=settings)
        registry.register("local-lab", LocalProvider)
        return registry

    monkeypatch.setattr(config_module, "build_default_provider_registry", build_registry)

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    assert runner.invoke(app, ["init", "--workspace", str(workspace)]).exit_code == 0
    args = ["config", "--workspace", str(workspace)]

    result = runner.invoke(app, [*args, "--set", "master=Local-Lab:offline-model"])

    assert result.exit_code == 0
    path = workspace / ".project" / "models.json"
    models = ModelsConfig.model_validate_json(path.read_text(encoding="utf-8"))
    assert models.provider_for(AgentRole.MASTER) == "local-lab"
    assert models.model_for(AgentRole.MASTER) == "offline-model"

    before = path.read_bytes()
    unknown = runner.invoke(app, [*args, "--set", "frontend=unknown-lab:bad"])

    assert unknown.exit_code == 1
    assert "Unknown provider 'unknown-lab'" in unknown.stderr
    assert "local-lab" in unknown.stderr
    assert path.read_bytes() == before
