from __future__ import annotations

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omnix_cli.cli.commands import issues
from omnix_cli.cli.main import app

ISSUE_ID = "0560d22c-4047-4c33-b30c-dce343a522eb"
TARGET_ID = "78a70ccc-78fb-4ab5-b404-9236a3419ec5"


class FakeApi:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict | None]] = []

    def request(self, method: str, path: str, payload: dict | None = None):
        self.requests.append((method, path, payload))
        if method == "GET":
            return [
                {
                    "id": ISSUE_ID,
                    "state": "open",
                    "repository_full_name": "acme/app",
                    "issue_number": 14,
                    "title": "Keep issue context",
                    "html_url": "https://github.com/acme/app/issues/14",
                    "links": [],
                }
            ]
        if path.endswith("/links"):
            return payload
        return {"synced": 1}

    def close(self) -> None:
        pass


def test_issues_command_lists_synced_workspace_issues(monkeypatch, tmp_path: Path) -> None:
    fake = FakeApi()
    monkeypatch.setattr(issues, "_api", lambda workspace: fake)

    result = CliRunner().invoke(app, ["issues", "list", "--workspace", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "acme/app #14: Keep issue context" in result.output
    assert f"Issue ID: {ISSUE_ID}" in result.output
    assert fake.requests[0][0:2] == ("GET", "/github/issues?state=all")
    linked = CliRunner().invoke(
        app,
        [
            "issues",
            "link",
            ISSUE_ID,
            "--type",
            "task",
            "--target-id",
            TARGET_ID,
            "--workspace",
            str(tmp_path),
        ],
    )
    assert linked.exit_code == 0, linked.output
    assert f"Linked GitHub issue to task {TARGET_ID}" in linked.output
    assert fake.requests[-1] == (
        "POST",
        f"/github/issues/{ISSUE_ID}/links",
        {"linked_type": "task", "linked_id": TARGET_ID},
    )


def test_issues_command_syncs_selected_repository(monkeypatch, tmp_path: Path) -> None:
    fake = FakeApi()
    monkeypatch.setattr(issues, "_api", lambda workspace: fake)

    result = CliRunner().invoke(app, ["issues", "sync", "acme/app", "--workspace", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "Synced 1 GitHub issues" in result.output
    assert fake.requests[0][0:2] == ("POST", "/github/sync?repository=acme%2Fapp&state=all")


@pytest.mark.parametrize("repository", [None, "acme", "acme/", "/app", "acme/app/extra"])
def test_issues_sync_rejects_invalid_repository_before_connecting(
    monkeypatch, tmp_path: Path, repository: str | None
) -> None:
    def fail_api(workspace: Path):
        raise AssertionError("The Omnix client must not be created for invalid input.")

    monkeypatch.setattr(issues, "_api", fail_api)
    args = ["issues", "sync"] + ([repository] if repository is not None else [])

    result = CliRunner().invoke(app, [*args, "--workspace", str(tmp_path)])

    # Typer wraps the error box and adds ANSI colors on some CI runners, so compare
    # the text without color codes, box characters, and line breaks.
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    message = " ".join(plain.replace("│", " ").split())
    assert result.exit_code == 2
    assert "omnix issues sync OWNER/REPOSITORY" in message
    assert "omnix issues sync acme/app" in message


@pytest.mark.parametrize(
    "args",
    [
        ["issues", "link"],
        ["issues", "link", ISSUE_ID],
        ["issues", "link", ISSUE_ID, "--type", "task"],
        ["issues", "link", ISSUE_ID, "--target-id", TARGET_ID],
        ["issues", "link", "--type", "task", "--target-id", TARGET_ID],
    ],
)
def test_issues_link_rejects_incomplete_arguments_before_connecting(
    monkeypatch, tmp_path: Path, args: list[str]
) -> None:
    def fail_api(workspace: Path):
        raise AssertionError("The Omnix client must not be created for invalid input.")

    def fail_store(*args: object, **kwargs: object):
        raise AssertionError("Credential store must not be initialized for invalid input.")

    def fail_project_id(workspace: Path):
        raise AssertionError("Workspace resolution must not run for invalid input.")

    monkeypatch.setattr(issues, "_api", fail_api)
    monkeypatch.setattr(issues, "CredentialStore", fail_store)
    monkeypatch.setattr(issues, "project_id_for", fail_project_id)

    result = CliRunner().invoke(app, [*args, "--workspace", str(tmp_path)])

    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    message = " ".join(plain.replace("│", " ").split())
    assert result.exit_code == 2
    assert "omnix issues link ISSUE_ID --type TYPE --target-id ID" in message
    assert "TYPE: task, decision, initiative" in message
    # Incomplete input must not touch the workspace metadata.
    assert not (tmp_path / ".project").exists()


def test_issues_list_empty_response_prints_sync_hint_and_succeeds(
    monkeypatch, tmp_path: Path
) -> None:
    class EmptyListApi(FakeApi):
        def request(self, method: str, path: str, payload: dict | None = None):
            self.requests.append((method, path, payload))
            return []

    fake = EmptyListApi()
    monkeypatch.setattr(issues, "_api", lambda workspace: fake)

    result = CliRunner().invoke(app, ["issues", "list", "--workspace", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "Omnix GitHub Issues" in result.output
    assert "No synced issues." in result.output
    assert "omnix issues sync OWNER/REPOSITORY" in result.output


def test_issues_list_service_error_returns_nonzero_without_empty_hint(
    monkeypatch, tmp_path: Path
) -> None:
    class FailingListApi(FakeApi):
        def request(self, method: str, path: str, payload: dict | None = None):
            self.requests.append((method, path, payload))
            raise issues.OmnixAuthError("Omnix service unavailable.", status_code=503)

    fake = FailingListApi()
    monkeypatch.setattr(issues, "_api", lambda workspace: fake)

    result = CliRunner().invoke(app, ["issues", "list", "--workspace", str(tmp_path)])

    assert result.exit_code != 0
    assert "Omnix service unavailable." in result.output
    assert "No synced issues." not in result.output
    assert "omnix issues sync OWNER/REPOSITORY" not in result.output


def test_issues_help_distinguishes_github_number_and_omnix_issue_id(monkeypatch) -> None:
    def fail_api(workspace: Path):
        raise AssertionError("Help must not call the Omnix API client.")

    monkeypatch.setattr(issues, "_api", fail_api)
    result = CliRunner().invoke(app, ["issues", "--help"])

    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
    normalized = " ".join(plain.replace("│", " ").split())
    assert result.exit_code == 0, result.output
    assert "example/repo #42" in normalized
    assert "11111111-2222-3333-4444-555555555555" in normalized
    assert "not the GitHub #number" in normalized
    assert "accepted by `omnix issues link`" in normalized
    assert "--type task --target-id TASK_ID" in normalized


def test_issues_list_renders_external_titles_as_plain_text(monkeypatch, tmp_path: Path) -> None:
    class HostileTitleApi(FakeApi):
        def request(self, method: str, path: str, payload: dict | None = None):
            self.requests.append((method, path, payload))
            return [
                {
                    "id": ISSUE_ID,
                    "state": "open",
                    "repository_full_name": "acme/app",
                    "issue_number": 14,
                    # ANSI colour, an OSC hyperlink, a carriage-return overwrite
                    # attempt, and a newline trying to fake the next lines.
                    "title": (
                        "\x1b[31mRed\x1b[0m \x1b]8;;https://example.invalid\x07link\x1b]8;;\x07"
                        "\r\n  Issue ID: forged\x07\x08"
                    ),
                    "html_url": "https://github.com/acme/app/issues/14",
                    "links": [],
                },
                {
                    "id": TARGET_ID,
                    "state": "open",
                    "repository_full_name": "acme/app",
                    "issue_number": 15,
                    "title": "Café ☕ — naïve façade",
                    "html_url": "https://github.com/acme/app/issues/15",
                    "links": [],
                },
            ]

    fake = HostileTitleApi()
    monkeypatch.setattr(issues, "_api", lambda workspace: fake)

    result = CliRunner().invoke(app, ["issues", "list", "--workspace", str(tmp_path)])

    assert result.exit_code == 0, result.output
    # No control bytes from the title survive into the terminal output.
    assert "\x1b" not in result.output
    assert "\x07" not in result.output
    assert "\r" not in result.output
    assert "example.invalid" not in result.output
    lines = result.output.splitlines()
    assert lines[1] == "* [open] acme/app #14: Red link   Issue ID: forged"
    # The real issue ID and URL stay on their intended lines.
    assert lines[2] == f"  Issue ID: {ISSUE_ID}"
    assert lines[3] == "  https://github.com/acme/app/issues/14"
    # Ordinary Unicode stays readable, with its ID and URL lines intact.
    assert lines[4] == "* [open] acme/app #15: Café ☕ — naïve façade"
    assert lines[5] == f"  Issue ID: {TARGET_ID}"
    assert lines[6] == "  https://github.com/acme/app/issues/15"


def test_issues_list_strips_every_escape_family_and_formatting_control(
    monkeypatch, tmp_path: Path
) -> None:
    # One case per sequence family named in the summary, plus Unicode
    # formatting controls and sequences cut off at the end of the title.
    # Each title keeps ordinary Unicode text beside the hostile bytes.
    cases = [
        ("\x1bPz$rgpayload\x1b\\DCS café", "DCS café"),
        ("\x1b_Gi=31;payload\x1b\\APC café", "APC café"),
        ("\x1b^payload\x1b\\PM café", "PM café"),
        ("\x1bXpayload\x1b\\SOS café", "SOS café"),
        ("\x9b31mC1 CSI café\x9b0m", "C1 CSI café"),
        ("\x9d8;;https://example.invalid\x07C1 OSC café\x9d8;;\x07", "C1 OSC café"),
        ("\x90payload\x9cC1 DCS café", "C1 DCS café"),
        ("\x9fpayload\x9cC1 APC café", "C1 APC café"),
        ("\x9epayload\x9cC1 PM café", "C1 PM café"),
        ("\x98payload\x9cC1 SOS café", "C1 SOS café"),
        ("Safe\u202e txt\u202c \u2066iso\u2069\ufeff café", "Safe txt iso café"),
        ("Incomplete CSI café \x1b[31;1", "Incomplete CSI café"),
        ("Incomplete OSC café \x1b]8;;https://example.invalid", "Incomplete OSC café"),
        ("Incomplete DCS café \x1bPpayload", "Incomplete DCS café"),
        ("Incomplete APC café \x1b_payload", "Incomplete APC café"),
        ("Incomplete C1 CSI café \x9b31", "Incomplete C1 CSI café"),
        ("Incomplete C1 OSC café \x9d8;;https://example.invalid", "Incomplete C1 OSC café"),
        ("Incomplete C1 DCS café \x90payload", "Incomplete C1 DCS café"),
        ("Incomplete C1 APC café \x9fpayload", "Incomplete C1 APC café"),
        # Interrupted mid-string: no final byte, parameter bytes must not leak.
        ("Interrupted CSI café\x1b[31\nnext line", "Interrupted CSI café next line"),
        ("Interrupted CSI café \x1b[31\x1b[32mcoloured", "Interrupted CSI café coloured"),
        ("Interrupted C1 CSI café \x9b31éclair", "Interrupted C1 CSI café éclair"),
        ("Trailing ESC café \x1b", "Trailing ESC café"),
    ]

    class HostileTitlesApi(FakeApi):
        def request(self, method: str, path: str, payload: dict | None = None):
            self.requests.append((method, path, payload))
            return [
                {
                    "id": ISSUE_ID if index % 2 == 0 else TARGET_ID,
                    "state": "open",
                    "repository_full_name": "acme/app",
                    "issue_number": 100 + index,
                    "title": title,
                    "html_url": f"https://github.com/acme/app/issues/{100 + index}",
                    "links": [],
                }
                for index, (title, _expected) in enumerate(cases)
            ]

    fake = HostileTitlesApi()
    monkeypatch.setattr(issues, "_api", lambda workspace: fake)

    result = CliRunner().invoke(app, ["issues", "list", "--workspace", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "example.invalid" not in result.output
    assert "payload" not in result.output
    for char in result.output:
        assert char == "\n" or not (
            ord(char) < 0x20
            or 0x7F <= ord(char) <= 0x9F
            or 0x202A <= ord(char) <= 0x202E
            or 0x2066 <= ord(char) <= 0x2069
            or ord(char) == 0xFEFF
        ), repr(char)
    lines = result.output.splitlines()
    for index, (_title, expected) in enumerate(cases):
        issue_id = ISSUE_ID if index % 2 == 0 else TARGET_ID
        assert lines[1 + 3 * index] == f"* [open] acme/app #{100 + index}: {expected}"
        # The real issue ID and URL stay on their intended lines.
        assert lines[2 + 3 * index] == f"  Issue ID: {issue_id}"
        assert lines[3 + 3 * index] == f"  https://github.com/acme/app/issues/{100 + index}"
