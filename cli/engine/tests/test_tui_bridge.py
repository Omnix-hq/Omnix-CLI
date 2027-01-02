"""Conversation controls delegated from the Rust terminal frontend."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import omnix_cli.bridge as bridge_module
from omnix_cli.bridge import Bridge
from omnix_cli.core.state_manager import StateManager
from omnix_cli.schemas.memory import ConversationEntry, ConversationRole


def test_bridge_new_and_resume_preserve_account_identity_and_model_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = StateManager(tmp_path)
    state.init_project(project_name="Atlas")
    state.ensure_project_id()
    memory = state.load_memory()
    memory.conversations = [
        ConversationEntry(role=ConversationRole.USER, content="First conversation"),
        ConversationEntry(role=ConversationRole.ASSISTANT, content="First answer"),
    ]
    state.save_memory(memory)
    identity_before = state.omnix_project_path.read_bytes()
    models_before = state.models_path.read_bytes()

    bridge = Bridge(tmp_path)
    def unexpected_credential_access() -> None:
        raise AssertionError("conversation controls must not read or revoke account credentials")

    monkeypatch.setattr(bridge_module, "CredentialStore", unexpected_credential_access)
    events: list[dict[str, object]] = []
    monkeypatch.setattr(bridge, "emit", events.append)
    bridge._handle_session({"id": "new-request", "type": "session_new"})

    assert events[-1]["event"] == "session"
    assert state.load_memory().conversations == []
    assert state.omnix_project_path.read_bytes() == identity_before
    assert state.models_path.read_bytes() == models_before

    memory = state.load_memory()
    memory.conversations = [
        ConversationEntry(role=ConversationRole.USER, content="Second conversation"),
    ]
    state.save_memory(memory)
    bridge._handle_session({"id": "resume-request", "type": "session_resume"})

    assert events[-1]["action"] == "resume"
    assert [item.content for item in state.load_memory().conversations] == [
        "First conversation",
        "First answer",
    ]
    assert state.omnix_project_path.read_bytes() == identity_before
    assert state.models_path.read_bytes() == models_before


def test_diff_rows_preserves_lines_starting_with_double_plus_or_minus() -> None:
    rows, added, removed = bridge_module._diff_rows("--old\nkeep", "++new\nkeep")

    assert (added, removed) == (1, 1)
    assert rows[0]["kind"] == "hunk"
    assert rows[1:] == [
        {"kind": "removed", "old_line": 1, "text": "--old"},
        {"kind": "added", "new_line": 1, "text": "++new"},
        {"kind": "context", "old_line": 2, "new_line": 2, "text": "keep"},
    ]


def test_diff_rows_skips_file_headers_across_multiple_hunks() -> None:
    before_lines = ["--first", *(f"line {i}" for i in range(2, 11)), "---end"]
    after_lines = ["++first", *(f"line {i}" for i in range(2, 11)), "+++end"]

    rows, added, removed = bridge_module._diff_rows(
        "\n".join(before_lines),
        "\n".join(after_lines),
    )

    hunks = [row for row in rows if row["kind"] == "hunk"]
    assert len(hunks) == 2
    assert (added, removed) == (2, 2)
    assert all(not row["text"].startswith("--- ") for row in rows if row["kind"] != "hunk")
    assert all(not row["text"].startswith("+++ ") for row in rows if row["kind"] != "hunk")
    assert {"kind": "removed", "old_line": 1, "text": "--first"} in rows
    assert {"kind": "added", "new_line": 1, "text": "++first"} in rows
    assert {"kind": "removed", "old_line": 11, "text": "---end"} in rows
    assert {"kind": "added", "new_line": 11, "text": "+++end"} in rows


def test_diff_rows_keeps_distinct_line_numbers_after_an_insertion() -> None:
    lines = [f"line {i}" for i in range(1, 21)]
    before = "\n".join(lines)
    after = "\n".join([*lines[:1], "insert A", "insert B", *lines[1:14], "replaced", *lines[15:]])

    rows, added, removed = bridge_module._diff_rows(before, after)

    _, second_hunk = [i for i, row in enumerate(rows) if row["kind"] == "hunk"]
    second = rows[second_hunk + 1:]
    assert second[0] == {"kind": "context", "old_line": 12, "new_line": 14, "text": "line 12"}
    assert {"kind": "removed", "old_line": 15, "text": "line 15"} in second
    assert {"kind": "added", "new_line": 17, "text": "replaced"} in second
    assert (added, removed) == (3, 1)
    assert bridge_module._diff_rows(before, before) == ([], 0, 0)


def test_diff_rows_line_numbers_when_adding_to_an_empty_file() -> None:
    rows, added, removed = bridge_module._diff_rows("", "first\nsecond\n")

    assert rows[0]["kind"] == "hunk"
    assert rows[1:] == [
        {"kind": "added", "new_line": 1, "text": "first"},
        {"kind": "added", "new_line": 2, "text": "second"},
    ]
    assert (added, removed) == (2, 0)
    assert bridge_module._diff_rows("", "") == ([], 0, 0)


@pytest.mark.parametrize("message", ["--help", "--workspace", "--stop-preview", "-why?"])
def test_chat_text_is_never_a_cli_option(tmp_path: Path, message: str) -> None:
    bridge = Bridge(tmp_path)
    assert bridge._command_args(message) == ["chat", "--", message]
    assert bridge._command_args("//help") == ["chat", "--", "/help"]
    assert bridge._command_args("/chat --help") == ["chat", "--help"]


def test_native_bridge_starts_without_python_terminal_ui(tmp_path: Path) -> None:
    """Native clients need project data and command metadata without the Python UI."""
    StateManager(tmp_path).init_project(project_name="Plain sessions")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy, sys; sys.modules['prompt_toolkit'] = None; "
            "runpy.run_module('omnix_cli.bridge', run_name='__main__')",
            "--workspace",
            str(tmp_path),
        ],
        input='{"version":1,"type":"shutdown"}\n',
        text=True,
        capture_output=True,
        timeout=10,
        check=True,
    )
    ready = json.loads(result.stdout)
    assert ready["event"] == "ready"
    assert ready["project"] == "Plain sessions"
    assert any(command["name"] == "init" for command in ready["commands"])
