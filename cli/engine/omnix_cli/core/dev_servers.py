"""Launch installed web frameworks and identify this workspace's dev servers."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import psutil

# Installed entry points and their loopback options. Never pass package scripts to a shell.
_FRAMEWORKS = {
    "vite": ("vite/bin/vite.js", ["--host", "127.0.0.1", "--strictPort"]),
    "next dev": ("next/dist/bin/next", ["dev", "--hostname", "127.0.0.1"]),
    "astro dev": ("astro/bin/astro.mjs", ["dev", "--host", "127.0.0.1"]),
}


def framework_command(workspace: Path) -> list[str] | None:
    package = workspace / "package.json"
    if not package.is_file() or package.is_symlink():
        return None
    data = json.loads(package.read_text(encoding="utf-8"))
    scripts = data.get("scripts") if isinstance(data, dict) else None
    if not isinstance(scripts, dict):
        return None
    script = scripts.get("dev") or scripts.get("start")
    if not isinstance(script, str):
        return None
    command = script.strip()
    extra = []
    if command in {"next dev --turbo", "next dev --turbopack", "next dev --webpack"}:
        extra = [command.split()[-1]]
        command = "next dev"
    if command not in _FRAMEWORKS:
        return None
    path, args = _FRAMEWORKS[command]
    entry = workspace / "node_modules" / path
    if command == "astro dev" and not entry.is_file():
        entry = workspace / "node_modules/astro/astro.js"
    node = shutil.which("node")
    if not node or not entry.is_file():
        raise ValueError("Install Node.js and this project's dependencies before previewing it.")
    return [node, str(entry), *args, *extra]


@dataclass(frozen=True)
class Server:
    process: psutil.Process
    host: str
    port: int

    @property
    def url(self) -> str:
        host = "[::1]" if self.host == "::1" else self.host
        return f"http://{host}:{self.port}/"


def _dev_command(proc: psutil.Process, workspace: Path) -> bool:
    args = proc.cmdline()
    if not args:
        return False
    name = Path(args[0]).stem.lower()
    if name.startswith("python"):
        return args[1:3] == ["-m", "http.server"] or args[1:4] == ["-u", "-m", "http.server"]
    if name == "next-server" or args[0].startswith("next-server ("):
        parent = proc.parent()
        return parent is not None and _next_dev(parent.cmdline(), workspace)
    if name != "node" or len(args) < 2:
        return False
    entry = (workspace / args[1]).resolve()
    return (
        entry.parts[-3:] == ("vite", "bin", "vite.js")
        or (
            args[2:3] == ["dev"]
            and (
                entry.parts[-2:] == ("astro", "astro.js")
                or entry.parts[-3:] == ("astro", "bin", "astro.mjs")
            )
        )
        or _next_dev(args, workspace)
    )


def _next_dev(args: list[str], workspace: Path) -> bool:
    return (
        len(args) >= 3
        and Path(args[0]).stem.lower() == "node"
        and (workspace / args[1]).resolve().parts[-4:] == ("next", "dist", "bin", "next")
        and args[2] == "dev"
    )


def _inspect(proc: psutil.Process, workspace: Path) -> Server | None:
    if (
        proc.pid == os.getpid()
        or proc.username() != psutil.Process().username()
        or Path(proc.cwd()).resolve() != workspace
        or not _dev_command(proc, workspace)
    ):
        return None
    listeners = [c.laddr for c in proc.net_connections(kind="tcp") if c.status == "LISTEN"]
    if len(listeners) != 1 or listeners[0].ip not in {"127.0.0.1", "::1"}:
        return None
    return Server(proc, listeners[0].ip, listeners[0].port)


def existing_servers(workspace: Path, port: int | None) -> list[Server]:
    servers = []
    for proc in psutil.process_iter():
        with suppress(psutil.Error, OSError, ValueError):
            if not proc.name().lower().startswith(("node", "python", "next-server")):
                continue
            server = _inspect(proc, workspace)
            if server and (port is None or server.port == port):
                servers.append(server)
    return servers


def stop_server(workspace: Path, server: Server) -> None:
    proc = server.process
    try:
        if not proc.is_running() or _inspect(proc, workspace) != server:
            raise ValueError(f"Server changed on port {server.port}. Check preview status.")
        proc.terminate()
        proc.wait(timeout=5)
    except psutil.NoSuchProcess:
        return
    except psutil.Error as exc:
        raise ValueError(f"Could not confirm shutdown on port {server.port}.") from exc


def launch_framework(workspace: Path, command: list[str], port: int | None) -> str:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port or 0))
        chosen = probe.getsockname()[1]
    child = subprocess.Popen(
        [*command, "--port", str(chosen)],
        cwd=workspace,
        start_new_session=os.name != "nt",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        root = psutil.Process(child.pid)
        deadline = time.monotonic() + 20
        while child.poll() is None and time.monotonic() < deadline:
            for proc in [root, *root.children(recursive=True)]:
                with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                    server = _inspect(proc, workspace)
                    if server and server.port == chosen:
                        return server.url
            time.sleep(0.1)
        raise ValueError(f"Dev server did not start on port {chosen}. Check its configuration.")
    except BaseException as exc:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if isinstance(exc, psutil.Error):
            raise ValueError(f"Could not verify dev server on port {chosen}.") from exc
        raise
