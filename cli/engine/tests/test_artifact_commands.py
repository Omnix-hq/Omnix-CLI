"""Tests for artifact CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omnix_cli.cli.main import app
from omnix_cli.core.state_manager import StateManager
from omnix_cli.schemas.artifacts import Artifact, ArtifactType

runner = CliRunner()


def test_artifacts_list_empty(tmp_path: Path) -> None:
    _initialized_project(tmp_path)
    result = runner.invoke(app, ["artifacts", "-w", str(tmp_path)])
    assert result.exit_code == 0
    assert "No artifacts found." in result.stdout
    assert result.stderr == ""


def test_artifacts_list_with_content(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    artifact = Artifact(
        id="art_001",
        task_id="task_001",
        agent="frontend",
        title="Test Artifact",
        artifact_type=ArtifactType.FRONTEND_COMPONENT,
        content="some content",
    )
    state_manager.save_artifact(artifact)

    result = runner.invoke(app, ["artifacts", "-w", str(tmp_path)])
    assert result.exit_code == 0
    assert "art_001" in result.stdout
    assert "Test Artifact" in result.stdout
    assert "frontend" in result.stdout


def test_artifacts_json_lists_every_artifact(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    state_manager.save_artifact(
        Artifact(
            id="art_001",
            task_id="task_001",
            agent="frontend",
            title="Login page – café ☕",
            artifact_type=ArtifactType.FRONTEND_PAGE,
            content="some content",
        )
    )
    state_manager.save_artifact(
        Artifact(
            id="art_002",
            task_id="task_002",
            agent="backend",
            title="API design",
            artifact_type=ArtifactType.API_DESIGN,
            content="other content",
        )
    )

    result = runner.invoke(app, ["artifacts", "--json", "-w", str(tmp_path)])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert isinstance(payload, list)
    by_id = {item["id"]: item for item in payload}
    assert by_id == {
        "art_001": {
            "id": "art_001",
            "title": "Login page – café ☕",
            "task_id": "task_001",
            "agent": "frontend",
            "artifact_type": "frontend_page",
        },
        "art_002": {
            "id": "art_002",
            "title": "API design",
            "task_id": "task_002",
            "agent": "backend",
            "artifact_type": "api_design",
        },
    }


def test_artifacts_json_stays_small_with_large_metadata(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    summary = {
        "id": "art_001",
        "task_id": "task_001",
        "agent": "frontend",
        "title": "Test Artifact",
        "artifact_type": ArtifactType.FRONTEND_COMPONENT,
    }
    state_manager.save_artifact(Artifact(**summary, content="small"))

    small = runner.invoke(app, ["artifacts", "--json", "-w", str(tmp_path)])

    content_marker = "CONTENT-MARKER-" + "x" * 100_000
    metadata_marker = "METADATA-MARKER-" + "y" * 100_000
    large_artifact = Artifact(
        **summary,
        content=content_marker,
        metadata={"payload": metadata_marker},
    )
    state_manager.save_artifact(large_artifact)

    large = runner.invoke(app, ["artifacts", "--json", "-w", str(tmp_path)])

    assert small.exit_code == 0
    assert large.exit_code == 0
    assert json.loads(large.stdout) == json.loads(small.stdout)
    assert len(large.stdout.encode()) == len(small.stdout.encode())
    assert content_marker not in large.stdout
    assert metadata_marker not in large.stdout
    payload = json.loads(large.stdout)
    assert len(payload) == 1
    assert set(payload[0]) == {"id", "title", "task_id", "agent", "artifact_type"}
    saved = state_manager.load_artifact("art_001")
    assert saved is not None
    assert saved.content == content_marker
    assert saved.metadata == {"payload": metadata_marker}


def test_artifacts_json_empty_workspace_prints_empty_array(tmp_path: Path) -> None:
    _initialized_project(tmp_path)
    result = runner.invoke(app, ["artifacts", "--json", "-w", str(tmp_path)])
    assert result.exit_code == 0
    assert json.loads(result.stdout) == []


@pytest.mark.parametrize("bad_content", ["{not valid json", '{"id": "broken"}'])
def test_artifacts_json_fails_on_a_malformed_artifact_file(
    tmp_path: Path, bad_content: str
) -> None:
    state_manager = _initialized_project(tmp_path)
    state_manager.save_artifact(_artifact("art_001"))
    (state_manager.artifacts_dir / "broken.json").write_text(bad_content, encoding="utf-8")

    result = runner.invoke(app, ["artifacts", "--json", "-w", str(tmp_path)])

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "broken.json" in result.stderr


def test_artifacts_table_warns_when_skipping_a_malformed_record(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    state_manager.save_artifact(_artifact("art_001"))
    (state_manager.artifacts_dir / "broken.json").write_text("{not valid json", encoding="utf-8")

    result = runner.invoke(app, ["artifacts", "-w", str(tmp_path)])

    assert result.exit_code == 0
    assert "art_001" in result.stdout
    assert "Skipped 1 unreadable artifact record." in result.stderr
    assert "not valid json" not in result.output


def test_artifacts_table_distinguishes_unreadable_records_from_empty(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    for name in ("broken.json", "incomplete.json"):
        (state_manager.artifacts_dir / name).write_text("{}", encoding="utf-8")

    result = runner.invoke(app, ["artifacts", "-w", str(tmp_path)])

    assert result.exit_code == 0
    assert result.stdout.strip() == "No readable artifacts found."
    assert "Skipped 2 unreadable artifact records." in result.stderr


def test_artifact_view(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    artifact = Artifact(
        id="art_001",
        task_id="task_001",
        agent="frontend",
        title="Test Artifact",
        description="Detailed description",
        artifact_type=ArtifactType.FRONTEND_COMPONENT,
        content="export const Test = () => <div>Test</div>;",
        metadata={"key": "value"}
    )
    state_manager.save_artifact(artifact)

    result = runner.invoke(app, ["artifact", "art_001", "-w", str(tmp_path)])
    assert result.exit_code == 0
    assert "Artifact: Test Artifact" in result.stdout
    assert "ID:           art_001" in result.stdout
    assert "Detailed description" in result.stdout
    assert ' "key": "value"' in result.stdout
    assert "export const Test" in result.stdout


def test_artifact_view_distinguishes_same_wall_clock_at_different_offsets(
    tmp_path: Path,
) -> None:
    state_manager = _initialized_project(tmp_path)
    # Same wall-clock time, stored with two different UTC offsets.
    plus_path = _write_artifact_record(state_manager, "art_plus", "2026-01-15T10:00:00+05:30")
    minus_path = _write_artifact_record(state_manager, "art_minus", "2026-01-15T10:00:00-05:00")
    saved_before = {path: path.read_bytes() for path in (plus_path, minus_path)}

    generated_lines = []
    for artifact_id in ("art_plus", "art_minus"):
        result = runner.invoke(app, ["artifact", artifact_id, "-w", str(tmp_path)])
        assert result.exit_code == 0
        generated_lines.append(
            next(line for line in result.stdout.splitlines() if line.startswith("Generated At:"))
        )

    assert generated_lines == [
        "Generated At: 2026-01-15 10:00:00 UTC+05:30",
        "Generated At: 2026-01-15 10:00:00 UTC-05:00",
    ]
    # Viewing must not rewrite the saved records.
    for path, content in saved_before.items():
        assert path.read_bytes() == content


def test_artifact_view_labels_legacy_timestamp_without_offset(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    # Older record saved before offsets were stored: no offset at all.
    legacy_path = _write_artifact_record(state_manager, "art_legacy", "2026-01-15T10:00:00")
    saved_before = legacy_path.read_bytes()

    result = runner.invoke(app, ["artifact", "art_legacy", "-w", str(tmp_path)])

    assert result.exit_code == 0
    assert "Generated At: 2026-01-15 10:00:00 (timezone unspecified)" in result.stdout
    # Viewing must not backfill an offset into the saved record.
    assert legacy_path.read_bytes() == saved_before


def test_artifact_view_not_found(tmp_path: Path) -> None:
    _initialized_project(tmp_path)
    result = runner.invoke(app, ["artifact", "missing", "-w", str(tmp_path)])
    assert result.exit_code == 1
    assert "Artifact 'missing' not found." in result.stderr
    assert "Run `omnix artifacts --workspace" in result.stderr
    assert str(tmp_path) in result.stderr
    assert "to list available IDs." in result.stderr


def test_artifact_view_not_found_hint_in_current_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _initialized_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["artifact", "missing"])
    assert result.exit_code == 1
    assert "Artifact 'missing' not found." in result.stderr
    assert "Run `omnix artifacts` in this workspace to list available IDs." in result.stderr
    assert "--workspace" not in result.stderr


def test_artifact_view_not_found_hint_quotes_workspace_path(tmp_path: Path) -> None:
    workspace = tmp_path / "my project"
    workspace.mkdir()
    _initialized_project(workspace)
    result = runner.invoke(app, ["artifact", "missing", "-w", str(workspace)])
    assert result.exit_code == 1
    assert f"omnix artifacts --workspace '{workspace}'" in result.stderr


def _initialized_project(tmp_path: Path) -> StateManager:
    state_manager = StateManager(tmp_path)
    state_manager.init_project(project_name="Test")
    return state_manager


def _write_artifact_record(
    state_manager: StateManager, artifact_id: str, generated_at: str
) -> Path:
    """Write a saved artifact record exactly as stored on disk.

    Writing the raw JSON (instead of ``save_artifact``) keeps the stored
    ``generated_at`` string verbatim, so tests can prove viewing neither
    normalises an offset nor backfills one into a legacy record.
    """

    record = {
        "id": artifact_id,
        "task_id": "task_001",
        "agent": "frontend",
        "title": "Test Artifact",
        "description": "",
        "artifact_type": ArtifactType.FRONTEND_COMPONENT.value,
        "generated_at": generated_at,
        "content": "some content",
        "metadata": {},
        "version": 1,
    }
    state_manager.artifacts_dir.mkdir(parents=True, exist_ok=True)
    path = state_manager.artifacts_dir / f"{artifact_id}.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def _artifact(artifact_id: str) -> Artifact:
    return Artifact(
        id=artifact_id,
        task_id="task_001",
        agent="frontend",
        title="Test Artifact",
        artifact_type=ArtifactType.FRONTEND_COMPONENT,
        content="some content",
    )


def test_artifact_view_metadata_only_omits_content(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    artifact = Artifact(
        id="art_001",
        task_id="task_001",
        agent="frontend",
        title="Test Artifact",
        description="Detailed description",
        artifact_type=ArtifactType.FRONTEND_COMPONENT,
        content="UNIQUE-CONTENT-MARKER-208",
        metadata={"key": "value"},
    )
    state_manager.save_artifact(artifact)
    saved_path = state_manager.artifacts_dir / "art_001.json"
    saved_before = saved_path.read_bytes()

    result = runner.invoke(
        app, ["artifact", "art_001", "--metadata-only", "-w", str(tmp_path)]
    )

    assert result.exit_code == 0
    assert "Artifact: Test Artifact" in result.stdout
    assert "ID:           art_001" in result.stdout
    assert "Task ID:      task_001" in result.stdout
    assert "Agent:        frontend" in result.stdout
    assert "Type:         frontend_component" in result.stdout
    assert "Generated At:" in result.stdout
    assert "UNIQUE-CONTENT-MARKER-208" not in result.stdout
    assert "Content:" not in result.stdout
    # The metadata-only lookup leaves the saved artifact unchanged.
    assert saved_path.read_bytes() == saved_before

    # The default view still displays the content.
    default = runner.invoke(app, ["artifact", "art_001", "-w", str(tmp_path)])
    assert default.exit_code == 0
    assert "Content:" in default.stdout
    assert "UNIQUE-CONTENT-MARKER-208" in default.stdout
    assert saved_path.read_bytes() == saved_before
def _save_task_artifacts(state_manager: StateManager) -> None:
    for artifact_id, task_id in (
        ("art_one", "task-1"),
        ("art_one_b", "task-1"),
        ("art_ten", "task-10"),
    ):
        state_manager.save_artifact(
            Artifact(
                id=artifact_id,
                task_id=task_id,
                agent="backend",
                title=f"Artifact {artifact_id}",
                artifact_type=ArtifactType.API_DESIGN,
                content="some content",
            )
        )


@pytest.mark.parametrize(
    ("task_id", "expected_ids", "excluded_id"),
    [
        ("task-1", ["art_one", "art_one_b"], "art_ten"),
        ("task-10", ["art_ten"], "art_one"),
    ],
)
def test_artifacts_task_id_filter_matches_exactly_in_table_and_json(
    tmp_path: Path, task_id: str, expected_ids: list[str], excluded_id: str
) -> None:
    state_manager = _initialized_project(tmp_path)
    _save_task_artifacts(state_manager)

    table = runner.invoke(app, ["artifacts", "--task-id", task_id, "-w", str(tmp_path)])
    assert table.exit_code == 0
    for artifact_id in expected_ids:
        assert artifact_id in table.stdout
    assert excluded_id not in table.stdout

    as_json = runner.invoke(
        app, ["artifacts", "--json", "--task-id", task_id, "-w", str(tmp_path)]
    )
    assert as_json.exit_code == 0
    payload = json.loads(as_json.stdout)
    assert sorted(item["id"] for item in payload) == sorted(expected_ids)
    assert {item["task_id"] for item in payload} == {task_id}
    # The JSON field names are unchanged by filtering.
    assert all(
        set(item) == {"id", "title", "task_id", "agent", "artifact_type"} for item in payload
    )


def test_artifacts_task_id_filter_unmatched(tmp_path: Path) -> None:
    state_manager = _initialized_project(tmp_path)
    _save_task_artifacts(state_manager)

    table = runner.invoke(app, ["artifacts", "--task-id", "task-99", "-w", str(tmp_path)])
    assert table.exit_code == 0
    assert table.stdout.strip() == "No artifacts found for task 'task-99'."

    as_json = runner.invoke(
        app, ["artifacts", "--json", "--task-id", "task-99", "-w", str(tmp_path)]
    )
    assert as_json.exit_code == 0
    assert json.loads(as_json.stdout) == []


def test_artifacts_task_id_filter_preserves_unreadable_record_handling(
    tmp_path: Path,
) -> None:
    state_manager = _initialized_project(tmp_path)
    _save_task_artifacts(state_manager)
    (state_manager.artifacts_dir / "broken.json").write_text("{not valid json", encoding="utf-8")

    table = runner.invoke(app, ["artifacts", "--task-id", "task-1", "-w", str(tmp_path)])
    assert table.exit_code == 0
    assert "art_one" in table.stdout
    assert "art_ten" not in table.stdout
    assert "Skipped 1 unreadable artifact record." in table.stderr

    as_json = runner.invoke(
        app, ["artifacts", "--json", "--task-id", "task-1", "-w", str(tmp_path)]
    )
    assert as_json.exit_code == 1
    assert as_json.stdout == ""
    assert "broken.json" in as_json.stderr
