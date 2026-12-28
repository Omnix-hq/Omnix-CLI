"""Workspace previews. The child uses only the isolated Python stdlib."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import unquote, urlsplit

_HOST = "127.0.0.1"
_TYPES = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".avif": "image/avif",
    ".wasm": "application/wasm",
    ".webmanifest": "application/manifest+json",
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}


class _PreviewServer(ThreadingHTTPServer):
    def server_bind(self) -> None:
        # HTTPServer resolves the hostname before returning. A slow reverse lookup
        # can exhaust the startup deadline even though the loopback port is bound.
        TCPServer.server_bind(self)
        self.server_name = _HOST
        self.server_port = self.server_address[1]


class _Handler(BaseHTTPRequestHandler):
    server: ThreadingHTTPServer

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if self.headers.get("Host") != f"{_HOST}:{self.server.server_port}":
            self.send_error(403)
            return
        path = unquote(urlsplit(self.path).path).removeprefix("/") or "index.html"
        if path.endswith("/"):
            path += "index.html"
        target = Path.cwd()
        for part in path.split("/"):
            if not part or part.startswith(".") or any(c in part for c in "\\:\x00"):
                self.send_error(404)
                return
            target /= part
            if target.is_symlink() or target.is_junction():
                self.send_error(404)
                return
        content_type = _TYPES.get(target.suffix.lower())
        if not content_type or not target.is_file():
            self.send_error(404)
            return
        with target.open("rb") as source:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(source, self.wfile)


def _serve(control: Path, port: int) -> None:
    # A lease belongs to one child only. Never signal a PID read from project files.
    ready = control / "port"
    try:
        with _PreviewServer((_HOST, port), _Handler) as server:
            server.timeout = 0.1
            temporary = control / "starting"
            temporary.write_text(str(server.server_port))
            temporary.replace(ready)
            while ready.exists() and not (control / "stop").exists():
                (control / "probe").unlink(missing_ok=True)
                server.handle_request()
    finally:
        ready.unlink(missing_ok=True)


def _wait_for(path: Path, *, present: bool, child: subprocess.Popen[bytes] | None = None) -> bool:
    deadline = time.monotonic() + (5 if child else 2)
    while time.monotonic() < deadline:
        if child is not None and child.poll() is not None:
            return False
        if path.exists() == present:
            return True
        time.sleep(0.025)
    return False


def _start(workspace: Path, port: int | None) -> str:
    root = next(
        (
            folder
            for folder in (workspace / "dist", workspace / "build", workspace)
            if not folder.is_symlink()
            and not folder.is_junction()
            and (folder / "index.html").is_file()
            and not (folder / "index.html").is_symlink()
        ),
        None,
    )
    if root is None:
        raise ValueError(
            "No static index.html in dist/, build/ or the workspace. "
            "No supported dev script found. Start the project manually or check package.json."
        )
    control = Path(tempfile.mkdtemp(prefix="preview-", dir=workspace / ".project"))
    try:
        child = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-S",
                str(Path(__file__).resolve()),
                str(control),
                str(port or 0),
            ],
            cwd=root,
            start_new_session=os.name != "nt",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not _wait_for(control / "port", present=True, child=child):
            if child.poll() is None:
                child.kill()
                child.wait()
            raise ValueError(
                f"Could not start preview on {_HOST}:{port or 'auto'}. Check port availability."
            )
        return (control / "port").read_text()
    except BaseException:
        shutil.rmtree(control, ignore_errors=True)
        raise


def manage_preview(workspace: Path, action: str, port: int | None = None) -> str:
    """Coordinate independent chat processes without trusting workspace PIDs or commands."""
    # Keep the isolated static child independent of installed Python packages.
    from omnix_cli.core.dev_servers import (
        existing_servers,
        framework_command,
        launch_framework,
        stop_server,
    )

    workspace = workspace.resolve()
    metadata = workspace / ".project"
    if metadata.is_symlink() or metadata.is_junction():
        raise ValueError("Preview metadata must be local to this workspace.")
    external = existing_servers(workspace, port)
    ports = []
    for control in metadata.glob("preview-*"):
        ready = control / "port"
        if (
            control.is_symlink()
            or control.is_junction()
            or ready.is_symlink()
            or not ready.is_file()
        ):
            continue
        if ready.stat().st_size > 5:
            continue
        number = ready.read_text()
        if not number.isdecimal() or (port is not None and number != str(port)):
            continue
        probe = control / "probe"
        if probe.is_symlink() or probe.exists():
            continue
        probe.touch(exist_ok=False)
        if not _wait_for(probe, present=False):
            probe.unlink(missing_ok=True)
            continue
        if action == "stop_preview":
            (control / "stop").touch(exist_ok=False)
            if not _wait_for(ready, present=False):
                raise ValueError(f"Could not confirm shutdown of port {number}.")
            (control / "stop").unlink()
            control.rmdir()
        ports.append(number)
    if action == "stop_preview":
        for server in external:
            stop_server(workspace, server)
    urls = [f"http://{_HOST}:{number}/" for number in ports]
    urls.extend(server.url for server in external)
    if not urls and action == "start_preview":
        command = framework_command(workspace)
        if command:
            return f"Development server running at {launch_framework(workspace, command, port)}"
        metadata.mkdir(exist_ok=True)
        urls.append(f"http://{_HOST}:{_start(workspace, port)}/")
    if not urls:
        return "No matching preview in this workspace. Other services were left running."
    locations = ", ".join(urls)
    if action == "stop_preview":
        return f"Stopped workspace previews at {locations}. Other services were left running."
    label = "Workspace" if external else "Static"
    return f"{label} preview running at {locations} (this workspace only)."


if __name__ == "__main__":
    _serve(Path(sys.argv[1]), int(sys.argv[2]))
