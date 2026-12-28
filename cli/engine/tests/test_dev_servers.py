"""Check real localhost listeners, including servers started outside Omnix."""

from __future__ import annotations

import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from omnix_cli.cli.main import app
from omnix_cli.core.preview import _serve, manage_preview


@contextmanager
def external_server(path: Path):
    with subprocess.Popen(
        [sys.executable, "-u", "-m", "http.server", "0", "--bind", "127.0.0.1"],
        cwd=path,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    ) as proc:
        try:
            assert proc.stdout
            port = int(proc.stdout.readline().split(" port ")[1].split()[0])
            yield proc, port
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)


def test_local_servers_are_scoped_and_reused(tmp_path: Path) -> None:
    other = tmp_path / "different-project"
    other.mkdir()
    with (
        external_server(tmp_path) as (first, port),
        external_server(tmp_path) as (second, another),
        external_server(other) as (neighbor, excluded),
        socket.socket() as unrelated,
    ):
        unrelated.bind(("127.0.0.1", 0))
        unrelated.listen()
        status = manage_preview(tmp_path, "preview_status")
        assert f":{port}/" in status and f":{another}/" in status
        assert f":{excluded}/" not in status
        assert f":{unrelated.getsockname()[1]}/" not in status
        assert f":{port}/" in manage_preview(tmp_path, "start_preview", port)
        assert f":{port}/" in manage_preview(tmp_path, "stop_preview", port)
        # Windows venv launchers exit just after the listening interpreter does.
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=5)
        first.wait(timeout=5)
        assert second.poll() is None
        with socket.create_connection(("127.0.0.1", another), timeout=2):
            pass
        assert f":{another}/" in manage_preview(tmp_path, "stop_preview")
        with pytest.raises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", another), timeout=5)
        second.wait(timeout=5)
        assert neighbor.poll() is None
        with socket.create_connection(("127.0.0.1", excluded), timeout=2):
            pass
        with socket.create_connection(unrelated.getsockname(), timeout=2):
            pass


def test_static_preview_binds_without_hostname_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_lookup(host: str) -> str:
        pytest.fail(f"Static preview tried to resolve {host}")

    monkeypatch.setattr(socket, "getfqdn", unexpected_lookup)
    # Exercise the real bind in this process, then exit before the request loop.
    (tmp_path / "stop").touch()
    _serve(tmp_path, 0)
    assert not (tmp_path / "port").exists()


def test_model_free_preview_lifecycle(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("preview")
    runner = CliRunner()

    def run(*args: str):
        return runner.invoke(app, ["chat", "--workspace", str(tmp_path), *args])

    try:
        started = run("--start-preview")
        assert started.exit_code == 0, started.output
        url = started.output.split()[4]
        assert httpx.get(url, trust_env=False).text == "preview"
        assert url in run("--preview-status").output
        assert run("--stop-preview", "a message").exit_code != 0
        assert run("--start-preview", "--stop-preview").exit_code != 0
        assert run("--port", "1234").exit_code != 0
        assert run("--stop-preview", "--port", "70000").exit_code != 0
        assert url in run("--stop-preview", "--port", url.split(":")[-1].strip("/")).output
    finally:
        manage_preview(tmp_path, "stop_preview")


def test_arbitrary_package_scripts_are_never_launched(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text('{"scripts":{"dev":"vite && touch executed"}}')
    with pytest.raises(ValueError):
        manage_preview(tmp_path, "start_preview")
    assert not (tmp_path / "executed").exists()


@pytest.mark.parametrize(
    ("script", "relative", "args"),
    [
        ("next dev --turbo", "next/dist/bin/next", ["dev", "--hostname", "127.0.0.1", "--turbo"]),
        ("astro dev", "astro/bin/astro.mjs", ["dev", "--host", "127.0.0.1"]),
        ("astro dev", "astro/astro.js", ["dev", "--host", "127.0.0.1"]),
        ("vite", "vite/bin/vite.js", ["--host", "127.0.0.1", "--strictPort"]),
    ],
)
def test_framework_command(
    tmp_path: Path, script: str, relative: str, args: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from omnix_cli.core.dev_servers import framework_command

    (tmp_path / "package.json").write_text('{"scripts":{"dev":"' + script + '"}}')
    monkeypatch.setattr("shutil.which", lambda name: "node")
    with pytest.raises(ValueError, match="dependencies"):
        framework_command(tmp_path)
    entry = tmp_path / "node_modules" / relative
    entry.parent.mkdir(parents=True)
    entry.touch()
    assert framework_command(tmp_path) == ["node", str(entry), *args]
