"""Exercise model routing across turns with real loopback servers."""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from omnix_cli.cli.main import app
from omnix_cli.core.preview import manage_preview
from tests.test_master_agent import configured


def test_real_localhost_round_trip_and_workspace_isolation(tmp_path: Path) -> None:
    agent, requests = configured(
        tmp_path,
        '{"action":"start_preview"}',
        "START",
        '{"action":"preview_status"}',
        '{"action":"reply","text":"It stays up."}',
        '{"action":"stop_preview"}',
        "STOP",
    )
    (tmp_path / "index.html").write_text("hello")
    (tmp_path / "script.js").write_text("hello again")
    (tmp_path / ".hidden.js").write_text("private")
    other = tmp_path / "other"
    other.mkdir()
    (other / ".project").mkdir()
    (other / "index.html").write_text("other")
    with httpx.Client(trust_env=False, timeout=3) as client, socket.socket() as unrelated:
        unrelated.bind(("127.0.0.1", 0))
        unrelated.listen()
        try:
            result = asyncio.run(agent.handle_message("let's run a localhost"))
            url = next(part for part in result.split() if part.startswith("http://127.0.0.1:"))
            other_url = manage_preview(other, "start_preview").split()[4]
            assert client.get(url).text == "hello"
            assert client.get(url + "script.js?v=2").text == "hello again"
            for path in [".project/project.memory.json", ".hidden.js", "%2E%2E/script.js"]:
                assert client.get(url + path).status_code == 404
            assert client.get(url, headers={"Host": "example.com"}).status_code == 403
            assert url in asyncio.run(agent.handle_message("Where is it?"))
            assert url in requests[2]["project_context"]
            assert asyncio.run(agent.handle_message("Don't stop it.")) == "It stays up."
            assert client.get(url).status_code == 200
            stopped = asyncio.run(agent.handle_message("kill all the localhost"))
            assert url in stopped and other_url not in stopped
            assert url in requests[-1]["review"]
            assert "Blueprint Summary" not in requests[-1]["review"]
            with pytest.raises(httpx.ConnectError):
                client.get(url)
            assert client.get(other_url).text == "other"
            with socket.create_connection(unrelated.getsockname(), timeout=1):
                pass
        finally:
            manage_preview(tmp_path, "stop_preview")
            manage_preview(other, "stop_preview")
    assert agent.last_build_report is None
    assert not agent.memory_manager.load_memory().goals


def test_multiple_ports_and_offline_shutdown(tmp_path: Path) -> None:
    configured(tmp_path)
    (tmp_path / "index.html").write_text("home")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        with pytest.raises(ValueError, match="port availability"):
            manage_preview(tmp_path, "start_preview", port)
    try:
        first = manage_preview(tmp_path, "start_preview", port)
        assert f":{port}/" in first
        assert manage_preview(tmp_path, "start_preview") == first
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            another = sock.getsockname()[1]
        manage_preview(tmp_path, "start_preview", another)
        status = manage_preview(tmp_path, "preview_status")
        assert f":{port}/" in status and f":{another}/" in status
        manage_preview(tmp_path, "stop_preview", port)
        assert f":{port}/" not in manage_preview(tmp_path, "preview_status")
        result = CliRunner().invoke(app, ["chat", "-w", str(tmp_path), "--stop-preview"])
        assert result.exit_code == 0 and f":{another}/" in result.output
        assert not list((tmp_path / ".project").glob("preview-*"))
    finally:
        manage_preview(tmp_path, "stop_preview")


def test_missing_site_is_reported_without_launching_anything(tmp_path: Path) -> None:
    agent, _ = configured(tmp_path, '{"action":"start_preview"}', "START")
    assert "No static index.html" in asyncio.run(agent.handle_message("Preview it"))
    assert agent.action_failed
    assert "No matching" in manage_preview(tmp_path, "preview_status")


def test_preview_wont_serve_symlinks(tmp_path: Path) -> None:
    configured(tmp_path)
    (tmp_path / "index.html").write_text("home")
    try:
        (tmp_path / "alias.js").symlink_to(tmp_path / ".project" / "models.json")
    except OSError:
        pytest.skip("Symlinks unavailable")
    try:
        url = manage_preview(tmp_path, "start_preview").split()[4]
        assert httpx.get(url + "alias.js", trust_env=False).status_code == 404
    finally:
        manage_preview(tmp_path, "stop_preview")


@pytest.mark.parametrize("review", ["STOP", "NEITHER", ""])
def test_disagreement_never_launches_a_preview(tmp_path: Path, review: str) -> None:
    agent, requests = configured(tmp_path, '{"action":"start_preview"}', review)
    (tmp_path / "index.html").write_text("home")
    result = asyncio.run(agent.handle_message("Cierra el servidor local de este proyecto."))
    assert "?" in result
    assert "start_preview" not in requests[1]["review"]
    assert not list((tmp_path / ".project").glob("preview-*"))


def test_instructions_do_not_stop_live_server(tmp_path: Path) -> None:
    agent, _ = configured(tmp_path, '{"action":"stop_preview"}', "HELP")
    (tmp_path / "index.html").write_text("still running")
    try:
        url = manage_preview(tmp_path, "start_preview").split()[4]
        result = asyncio.run(agent.handle_message("Show me how to stop it without doing it."))
        assert "?" in result
        assert httpx.get(url, trust_env=False).text == "still running"
    finally:
        manage_preview(tmp_path, "stop_preview")
