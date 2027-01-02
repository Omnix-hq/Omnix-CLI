"""List, sync and link GitHub issues in the linked Omnix workspace."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

import typer

from omnix_cli.core.exceptions import OmnixError
from omnix_cli.integrations.omnix_auth import (
    CredentialStore,
    OmnixApi,
    OmnixAuthError,
    project_id_for,
)


def issues_command(
    action: Annotated[
        Literal["list", "sync", "link"], typer.Argument(help="List, sync or link issues.")
    ] = "list",
    value: Annotated[
        str | None,
        typer.Argument(
            help=(
                "OWNER/REPOSITORY for sync, or synced Omnix Issue ID "
                "(not the GitHub #number) for link."
            )
        ),
    ] = None,
    repository: Annotated[
        str | None, typer.Option("--repository", "-r", help="Filter issues by owner/repository.")
    ] = None,
    state: Annotated[
        Literal["open", "closed", "all"], typer.Option(help="GitHub issue state.")
    ] = "all",
    linked_type: Annotated[
        Literal["task", "decision", "initiative"] | None,
        typer.Option("--type", help="Workspace record type for linking."),
    ] = None,
    linked_id: Annotated[
        str | None, typer.Option("--target-id", help="Workspace task, decision or initiative ID.")
    ] = None,
    workspace: Annotated[Path, typer.Option("--workspace", "-w", file_okay=False)] = Path("."),
) -> None:
    """Fetch GitHub issues synced to Omnix and link them to workspace records.

    `omnix issues list` prints two identifiers per item:

    * GitHub issue number: `example/repo #42` (repository display number only)
    * Omnix Issue ID: `11111111-2222-3333-4444-555555555555` (accepted by `omnix issues link`)

    Example: `omnix issues link 11111111-2222-3333-4444-555555555555
    --type task --target-id TASK_ID`.
    """
    if action == "sync" and not _is_repository(value):
        raise typer.BadParameter(
            "Use `omnix issues sync OWNER/REPOSITORY`, for example `omnix issues sync acme/app`."
        )
    if action == "link" and (not value or not linked_type or not linked_id):
        raise typer.BadParameter(
            "Use `omnix issues link ISSUE_ID --type TYPE "
            "--target-id ID` (TYPE: task, decision, initiative)."
        )
    client: OmnixApi | None = None
    try:
        client = _api(workspace)
        if action == "sync":
            query = urlencode({"repository": value, "state": state})
            result = client.request("POST", f"/github/sync?{query}", {})
            typer.echo(f"Synced {result.get('synced', 0)} GitHub issues from {value}.")
            return
        if action == "link":
            result = client.request(
                "POST",
                f"/github/issues/{value}/links",
                {"linked_type": linked_type, "linked_id": linked_id},
            )
            typer.echo(
                f"Linked GitHub issue to {result.get('linked_type')} {result.get('linked_id')}."
            )
            return
        query_params: dict[str, str] = {"state": state}
        if repository:
            query_params["repository"] = repository
        rows = client.request("GET", f"/github/issues?{urlencode(query_params)}")
        typer.echo("Omnix GitHub Issues")
        if not rows:
            typer.echo(
                "No synced issues. Connect GitHub at /github in Omnix Web, "
                "then run `omnix issues sync OWNER/REPOSITORY`."
            )
            return
        for issue in rows:
            links = ", ".join(
                f"{link['linked_type']}:{link['linked_id']}" for link in issue.get("links", [])
            )
            suffix = f" · linked {links}" if links else ""
            summary = (
                f"* [{issue.get('state')}] {issue.get('repository_full_name')} "
                f"#{issue.get('issue_number')}: {_plain_text_title(issue.get('title'))}{suffix}"
            )
            typer.echo(summary)
            typer.echo(f"  Issue ID: {issue['id']}")
            typer.echo(f"  {issue.get('html_url')}")
    except (OmnixAuthError, OmnixError) as exc:
        typer.secho(_error_message(exc, client), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    finally:
        if client is not None:
            client.close()


# Issue titles come from an external repository, so a title must never be able
# to drive the terminal: strip complete escape sequences (OSC hyperlinks and
# titles, CSI colours/cursor moves, DCS/APC/PM/SOS strings, and their C1
# equivalents) before removing any control bytes left behind.
_ESCAPE_SEQUENCES = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|\Z)"  # OSC ... BEL / ST / end
    r"|\x1b[PX^_][^\x1b]*(?:\x1b\\|\Z)"  # DCS / SOS / PM / APC ... ST / end
    # CSI / remaining ESC / C1 CSI: complete, cut off at the end, or
    # interrupted mid-string by a non-printable byte (the parameter bytes
    # must not leak as text when no final byte ever arrives).
    r"|\x1b\[[0-?]*[ -/]*(?:[@-~]|(?![ -~]))"
    r"|\x1b[ -/]*(?:[@-~]|(?![ -~]))"  # e.g. charset selection
    r"|\x9d[^\x07\x9c]*(?:\x07|\x9c|\Z)"  # C1 OSC
    r"|[\x90\x98\x9e\x9f][^\x9c]*(?:\x9c|\Z)"  # C1 DCS / SOS / PM / APC
    r"|\x9b[0-?]*[ -/]*(?:[@-~]|(?![ -~]))"  # C1 CSI
)
_WHITESPACE_CONTROLS = re.compile(r"\r\n|[\t\n\r\v\f\x85\u2028\u2029]")
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ufeff]")


def _plain_text_title(title: object) -> str:
    """Render an external issue title as one line of plain text.

    Escape sequences and control characters are removed so they cannot
    recolour, move, or overwrite the lines that follow, and line breaks
    become spaces so the issue ID and URL stay on their own lines. Ordinary
    Unicode text is kept readable.
    """
    text = _ESCAPE_SEQUENCES.sub("", str(title or ""))
    text = _WHITESPACE_CONTROLS.sub(" ", text)
    return _CONTROL_CHARACTERS.sub("", text).strip()


def _is_repository(value: str | None) -> bool:
    """Return True when value looks like OWNER/REPOSITORY."""
    if not value:
        return False
    owner, separator, name = value.partition("/")
    return bool(separator and owner.strip() and name.strip() and "/" not in name)


def _error_message(error: OmnixAuthError | OmnixError, client: OmnixApi | None) -> str:
    if not isinstance(error, OmnixAuthError) or error.status_code is None:
        return str(error)
    if 500 <= error.status_code < 600:
        return f"{error} Try again when the Omnix service is available."
    if client is not None and error.status_code in {403, 404, 409}:
        # The same rejection can mean missing permissions or a missing issue.
        # Confirm the link state before suggesting that the user link the project.
        try:
            status = client.request("GET", "/status")
        except OmnixAuthError:
            return str(error)
        if isinstance(status, dict) and status.get("linked") is False:
            return (
                "This project is not linked to an Omnix workspace. "
                "Run `omnix link` from this project's directory and retry."
            )
    return str(error)


def _api(workspace: Path) -> OmnixApi:
    _, project_id = project_id_for(workspace)
    return OmnixApi(project_id, store=CredentialStore())
