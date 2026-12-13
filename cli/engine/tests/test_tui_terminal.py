"""Exercise the Python and native terminal entry points in a POSIX pseudo-terminal."""

from __future__ import annotations

import codecs
import errno
import os
import select
import struct
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import Mock

import pyte
import pytest

from omnix_cli.core.state_manager import StateManager
from omnix_cli.schemas.memory import ConversationEntry, ConversationRole
from omnix_cli.tui.runner import command_environment

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX PTY integration coverage")


class Terminal:
    def __init__(
        self,
        workspace: Path,
        columns: int,
        rows: int,
        argv: list[str],
        env: dict[str, str],
    ) -> None:
        import fcntl
        import pty
        import termios

        self.master, self.slave = pty.openpty()
        self.original_mode = termios.tcgetattr(self.slave)
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        self.screen = pyte.Screen(columns, rows)
        self.stream = pyte.Stream(self.screen)
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.snapshots: deque[tuple[str, str]] = deque(maxlen=8)
        try:
            self.process = subprocess.Popen(
                argv,
                stdin=self.slave,
                stdout=self.slave,
                stderr=self.slave,
                cwd=workspace,
                env={**env, "TERM": "xterm-256color"},
                start_new_session=True,
            )
        except OSError:
            os.close(self.master)
            os.close(self.slave)
            raise

    @property
    def text(self) -> str:
        return "\n".join(self.screen.display)

    def send(self, value: bytes) -> None:
        os.write(self.master, value)

    def wait(
        self,
        predicate: Callable[[], bool],
        timeout: float = 8,
        *,
        description: str = "Terminal condition",
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.05)[0]:
                data = os.read(self.master, 65536)
                self.stream.feed(self.decoder.decode(data))
            # The predicate may itself check whether the process has exited.
            exited = self.process.poll() is not None
            if predicate():
                self.drain()
                self.snapshots.append((description, self.text))
                return
            if exited:
                break
        raise AssertionError(
            f"{description} not reached (process status: {self.process.poll()}):\n{self.text}"
        )

    def drain(self) -> None:
        # A real terminal consumes the complete frame continuously, including SGR.
        # Do not resize our emulator halfway through an unread escape sequence.
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline and select.select([self.master], [], [], 0.06)[0]:
            self.stream.feed(self.decoder.decode(os.read(self.master, 65536)))

    def resize(self, columns: int, rows: int) -> None:
        import fcntl
        import signal
        import termios

        self.drain()
        self.screen.resize(rows, columns)
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        self.process.send_signal(signal.SIGWINCH)

    def wait_for_exit(self) -> int:
        # Keep consuming the final redraw/terminal restoration; PTY buffers are small.
        self.wait(lambda: self.process.poll() is not None, timeout=5)
        return self.process.wait(1)

    def assert_mode_restored(self) -> None:
        import termios

        restored = termios.tcgetattr(self.slave)
        # Darwin's volatile PENDIN bit can change when canonical input resumes.
        restored[3] &= ~getattr(termios, "PENDIN", 0)
        self.original_mode[3] &= ~getattr(termios, "PENDIN", 0)
        assert restored == self.original_mode

    def print_transcript(self) -> None:
        for description, screen in [*self.snapshots, ("Last terminal screen", self.text)]:
            lines = "\n".join(line.rstrip() for line in screen.splitlines()).strip("\n")
            print(f"--- {description} ---\n{lines}")

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(3)
        os.close(self.master)
        os.close(self.slave)


@contextmanager
def launch_terminal(
    workspace: Path, columns: int, rows: int, argv: list[str], env: dict[str, str]
) -> Iterator[Terminal]:
    ui = Terminal(workspace, columns, rows, argv, env)
    try:
        yield ui
    finally:
        # Pytest displays captured teardown output for failed tests.
        ui.print_transcript()
        ui.close()


def test_wait_for_exit_accepts_child_exit_between_polls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = Mock(spec=subprocess.Popen)
    process.poll.side_effect = [None, 0, 0, 0]
    process.wait.return_value = 0
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: process)
    monkeypatch.setattr(select, "select", lambda *args: ([], [], []))

    with launch_terminal(tmp_path, 80, 24, ["omnix"], {}) as ui:
        assert ui.wait_for_exit() == 0


@contextmanager
def terminal(workspace: Path, columns: int, rows: int, theme: str = "slate") -> Iterator[Terminal]:
    env = {**command_environment(), "PROMPT_TOOLKIT_NO_CPR": "1"}
    env.pop("NO_COLOR", None)
    argv = [
        sys.executable,
        "-m",
        "omnix_cli.cli.main",
        "--workspace",
        str(workspace),
        "--theme",
        theme,
    ]
    with launch_terminal(workspace, columns, rows, argv, env) as ui:
        yield ui


@pytest.fixture
def native_cli(tmp_path: Path) -> tuple[str, dict[str, str]]:
    binary = os.environ.get("OMNIX_NATIVE_BINARY")
    if not binary:
        pytest.skip("Set OMNIX_NATIVE_BINARY to the built Rust omnix executable")
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "HOME": str(home),
        "OMNIX_PYTHON": os.path.abspath(os.environ.get("OMNIX_PYTHON", sys.executable)),
        "PYTHONUTF8": "1",
    }
    return str(Path(binary).resolve()), env


@pytest.fixture
def native_terminal(tmp_path: Path, native_cli: tuple[str, dict[str, str]]) -> Iterator[Terminal]:
    binary, env = native_cli
    with launch_terminal(tmp_path, 120, 36, [binary], env) as ui:
        ui.wait(lambda: "Omnix CLI" in ui.text, description="Native terminal startup")
        yield ui


@pytest.fixture
def startup_bridge(
    tmp_path: Path, native_cli: tuple[str, dict[str, str]]
) -> tuple[str, dict[str, str], Path]:
    binary, env = native_cli
    script = tmp_path / "bridge.py"
    script.write_text(
        """import json
import os
import sys
import time
from pathlib import Path

Path(os.environ["BRIDGE_PID"]).write_text(str(os.getpid()))
mode = os.environ["BRIDGE_MODE"]
if mode == "early-exit":
    sys.exit(0)
if mode == "silent":
    sys.stdin.read()
    sys.exit(0)
if mode == "invalid":
    print("private fixture payload", flush=True)
    sys.stdin.read()
    sys.exit(0)

time.sleep(0.25)
print(json.dumps({"version": 1, "event": "ready"}), flush=True)
for line in sys.stdin:
    request = json.loads(line)
    if request["type"] == "shutdown":
        break
    print(json.dumps({
        "version": 1, "event": "output", "id": request["id"], "text": "Bridge ready for work",
    }), flush=True)
    print(json.dumps({
        "version": 1, "event": "complete", "id": request["id"], "exit_code": 0,
    }), flush=True)
""",
        encoding="utf-8",
    )
    launcher = tmp_path / "fake-python"
    launcher.write_text(
        '#!/bin/sh\nexec "$BRIDGE_PYTHON" "$BRIDGE_SCRIPT"\n', encoding="utf-8"
    )
    launcher.chmod(0o755)
    pid_path = tmp_path / "bridge.pid"
    return binary, {
        **env,
        "OMNIX_PYTHON": str(launcher),
        "BRIDGE_PYTHON": sys.executable,
        "BRIDGE_SCRIPT": str(script),
        "BRIDGE_PID": str(pid_path),
    }, pid_path


@pytest.mark.parametrize(
    ("mode", "diagnostic"),
    [
        ("silent", "Python engine startup timed out"),
        ("invalid", "Python engine returned an invalid startup handshake"),
        ("early-exit", "Python engine exited before startup completed"),
    ],
)
def test_native_plain_bridge_startup_failure(
    tmp_path: Path,
    startup_bridge: tuple[str, dict[str, str], Path],
    mode: str,
    diagnostic: str,
) -> None:
    binary, env, pid_path = startup_bridge
    result = subprocess.run(
        [binary, "tui", "--plain"],
        input="/exit\n",
        cwd=tmp_path,
        env={**env, "BRIDGE_MODE": mode},
        capture_output=True,
        text=True,
        timeout=8,
    )

    assert result.returncode != 0
    assert diagnostic in result.stderr
    assert "private fixture payload" not in result.stdout + result.stderr
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_path.read_text()), 0)


def test_native_terminal_can_exit_after_bridge_startup_timeout(
    tmp_path: Path, startup_bridge: tuple[str, dict[str, str], Path]
) -> None:
    binary, env, pid_path = startup_bridge
    with launch_terminal(tmp_path, 140, 36, [binary], {**env, "BRIDGE_MODE": "silent"}) as ui:
        ui.wait(lambda: "Python engine startup timed out" in ui.text)
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid_path.read_text()), 0)
        ui.send(b"\x04")
        assert ui.wait_for_exit() == 0
        ui.assert_mode_restored()


def test_native_plain_waits_for_slow_bridge_and_receives_output(
    tmp_path: Path, startup_bridge: tuple[str, dict[str, str], Path]
) -> None:
    binary, env, _ = startup_bridge
    result = subprocess.run(
        [binary, "tui", "--plain"],
        input="/blueprint\n/exit\n",
        cwd=tmp_path,
        env={**env, "BRIDGE_MODE": "slow"},
        capture_output=True,
        text=True,
        timeout=8,
    )
    assert result.returncode == 0, result.stderr
    assert "Bridge ready for work" in result.stdout
    assert "Command exited with status 0." in result.stdout


def test_native_plain_session_commands_return_to_prompt(
    tmp_path: Path, native_cli: tuple[str, dict[str, str]]
) -> None:
    state = StateManager(tmp_path)
    state.init_project(project_name="Plain sessions")

    binary, env = native_cli
    with launch_terminal(tmp_path, 120, 36, [binary, "tui", "--plain"], env) as ui:
        ui.wait(lambda: "Omnix CLI" in ui.text, description="Plain terminal startup")
        ui.send(b"/resume\r")
        ui.wait(lambda: "No previous conversation is available to resume." in ui.text)
        ui.send(b"/help\r")
        help_message = "Enter sends a message or runs a command."
        ui.wait(lambda: help_message in ui.text, description="Help after empty resume")

        memory = state.load_memory()
        memory.conversations = [
            ConversationEntry(role=ConversationRole.USER, content="Sample conversation")
        ]
        state.save_memory(memory)
        for index, (command, message) in enumerate(
            [
                (b"/new", "New conversation started. The previous conversation is saved."),
                (b"/resume", "Resumed conversation: Sample conversation"),
            ],
            start=2,
        ):
            ui.send(command + b"\r")
            ui.wait(lambda message=message: message in ui.text, description=message)
            ui.send(b"/help\r")
            ui.wait(
                lambda index=index: ui.text.count(help_message) == index,
                description=f"Help after {message}",
            )
        ui.send(b"/exit\r")
        assert ui.wait_for_exit() == 0
    assert state.load_memory().conversations == memory.conversations


@pytest.mark.parametrize("mode", ["idle", "interrupted", "completed", "stdout-closed"])
def test_native_terminal_clears_busy_state_after_bridge_disconnect(
    tmp_path: Path, native_cli: tuple[str, dict[str, str]], mode: str
) -> None:
    binary, env = native_cli
    script = tmp_path / "bridge.py"
    script.write_text(
        """import json
import os
import sys
from pathlib import Path


def emit(event, **fields):
    print(json.dumps({"version": 1, "event": event, **fields}), flush=True)


Path("bridge.pid").write_text(str(os.getpid()))
mode = os.environ["BRIDGE_MODE"]
emit("ready", commands=[{"name": "blueprint", "description": "Read project blueprint"}])
if mode != "idle":
    request = json.loads(sys.stdin.readline())
    with Path("requests.jsonl").open("a") as log:
        print(json.dumps(request), file=log)
    emit("started", id=request["id"], command="fixture command")
    if mode == "completed":
        emit("complete", id=request["id"], exit_code=0)
    if mode == "stdout-closed":
        os.close(sys.stdout.fileno())
        sys.stdin.read()
""",
        encoding="utf-8",
    )
    launcher = tmp_path / "fake-python"
    launcher.write_text(
        '#!/bin/sh\nexec "$BRIDGE_PYTHON" "$BRIDGE_SCRIPT"\n', encoding="utf-8"
    )
    launcher.chmod(0o755)
    bridge_env = {
        **env,
        "OMNIX_PYTHON": str(launcher),
        "BRIDGE_PYTHON": sys.executable,
        "BRIDGE_SCRIPT": str(script),
        "BRIDGE_MODE": mode,
    }
    with launch_terminal(tmp_path, 140, 36, [binary], bridge_env) as ui:
        ui.wait(lambda: "Omnix CLI" in ui.text)
        if mode != "idle":
            ui.send(b"/blueprint --workspace .\r")
        ui.wait(
            lambda: "Python engine disconnected. Reopen Omnix to continue." in ui.text,
            timeout=4,
            description="Engine disconnect and recovery guidance",
        )
        assert ("Request interrupted." in ui.text) == (mode in {"interrupted", "stdout-closed"})
        assert ("Finished successfully." in ui.text) == (mode == "completed")
        with pytest.raises(ProcessLookupError):
            os.kill(int((tmp_path / "bridge.pid").read_text()), 0)

        # /exit passes through the same busy-state check as other local commands.
        ui.send(b"/exit\r\r")
        assert ui.wait_for_exit() == 0
        ui.assert_mode_restored()

    if mode != "idle":
        assert len((tmp_path / "requests.jsonl").read_text().splitlines()) == 1


@pytest.mark.parametrize(
    ("options", "first_request", "status", "diagnostic"),
    [
        pytest.param(["--fail-on-error"], "", 0, "", id="success"),
        pytest.param(
            ["--fail-on-error"], "/blueprint\n", 1, "Command exited with status 1", id="command"
        ),
        pytest.param(
            ["--fail-on-error"], "/unknown-command\n", 1, "Unknown command", id="bridge-error"
        ),
        pytest.param([], "/blueprint\n", 0, "Command exited with status 1", id="default-continues"),
    ],
)
def test_native_plain_piped_requests(
    tmp_path: Path,
    native_cli: tuple[str, dict[str, str]],
    options: list[str],
    first_request: str,
    status: int,
    diagnostic: str,
) -> None:
    binary, env = native_cli
    result = subprocess.run(
        [binary, "tui", "--plain", *options],
        input=f'{first_request}/init --project-name "Piped project"\n/exit\n',
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == status, result.stdout + result.stderr
    assert diagnostic in result.stdout
    assert ("Initialized Omnix CLI project" in result.stdout) == (status == 0)
    assert StateManager(tmp_path).blueprint_path.exists() == (status == 0)


def test_native_plain_stops_after_failed_handoff(
    tmp_path: Path, native_cli: tuple[str, dict[str, str]]
) -> None:
    binary, env = native_cli
    fixture = tmp_path / "handoff.py"
    fixture.write_text(
        """import json
import sys

print(json.dumps({"version": 1, "event": "ready"}), flush=True)
for line in sys.stdin:
    request = json.loads(line)
    if request["type"] == "shutdown":
        break
    print(json.dumps({
        "version": 1, "event": "handoff", "id": request["id"],
        "argv": [sys.executable, "-c", "raise SystemExit(7)"],
    }), flush=True)
""",
        encoding="utf-8",
    )
    python = tmp_path / "engine"
    python.write_text(
        '#!/bin/sh\nexec "$FIXTURE_PYTHON" "$FIXTURE_SCRIPT"\n', encoding="utf-8"
    )
    python.chmod(0o755)
    result = subprocess.run(
        [binary, "tui", "--plain", "--fail-on-error"],
        input="/handoff\n/help\n",
        cwd=tmp_path,
        env={
            **env,
            "OMNIX_PYTHON": str(python),
            "FIXTURE_PYTHON": sys.executable,
            "FIXTURE_SCRIPT": str(fixture),
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Interactive command exited with status 7." in result.stdout
    assert "Enter sends a message" not in result.stdout


@pytest.mark.parametrize("columns,rows", [(120, 36), (80, 24), (60, 20), (40, 16)])
def test_real_terminal_welcome_catalog_resize_and_clean_exit(
    tmp_path: Path,
    columns: int,
    rows: int,
) -> None:
    with terminal(tmp_path, columns, rows) as ui:
        ui.wait(lambda: "source preview" in ui.text)
        assert "Window too small" not in ui.text
        assert "One conversation. Your project." in ui.text
        assert "Type a goal or / to begin." in ui.text
        assert "Describe what you want to work on" in ui.text
        assert "Master / Unconfigured / Local" in ui.text
        assert ui.screen.display[0].startswith("  Omnix CLI")
        assert ui.screen.buffer[0][0].bg == "182333"
        assert any(
            cell.bg == "223246"
            for row in ui.screen.buffer.values()
            for cell in row.values()
        )
        if rows >= 24:
            ui.wait(lambda: "█" in ui.text)
        ui.send(b"/")
        ui.wait(lambda: "Commands  ·  type to filter" in ui.text)
        if columns - 4 >= 60:
            assert "Catalog / 41 matching actions" in ui.text
        else:
            assert "Catalog / 41 actions" in ui.text
        assert "█" not in ui.text
        ui.send(b"\x1b[B" * 33)
        ui.wait(lambda: "/sessions history" in ui.text)
        assert "/exit" not in ui.text
        ui.send(b"\x1b")
        ui.wait(lambda: "Commands  ·  type to filter" not in ui.text and "/exit" not in ui.text)
        ui.send(b"/exit")
        ui.wait(lambda: "/exit" in ui.text)
        ui.send(b"\x1b")
        ui.wait(lambda: "Commands  ·  type to filter" not in ui.text)
        ui.resize(60, 20)
        ui.wait(lambda: len(ui.screen.display) == 20 and "source preview" in ui.text)
        ui.send(b"\x03")
        ui.wait(lambda: "again to exit" in ui.text)
        ui.send(b"\x03")
        assert ui.wait_for_exit() == 0
        ui.assert_mode_restored()


def test_real_terminal_runs_commands_and_recovers_from_error(tmp_path: Path) -> None:
    with terminal(tmp_path, 120, 36) as ui:
        ui.wait(lambda: "█" in ui.text)
        ui.send(b'/init --project-name "Atlas"\r')
        ui.wait(
            lambda: "Initialized Omnix CLI" in ui.text
            and "Master / Local / Atlas / Local" in ui.text
        )
        assert StateManager(tmp_path).load_blueprint().project_name == "Atlas"
        ui.send(b"/artifact missing\r")
        ui.wait(
            lambda: "not found" in ui.text and "Master / Local / Atlas / Local" in ui.text
        )
        ui.send(b"Remember this project decision: use SQLite.\r")
        ui.wait(
            lambda: "Master Agent recorded" in ui.text
            and "Master / Local / Atlas / Local" in ui.text
        )
        memory = StateManager(tmp_path).load_memory()
        assert memory.conversations[-2].content == "Remember this project decision: use SQLite."
        assert "█" not in ui.text
        ui.send(b"\x04")
        assert ui.wait_for_exit() == 0


@pytest.mark.parametrize("theme", ["light", "terminal", "mono"])
def test_real_terminal_themes_render_without_traceback(tmp_path: Path, theme: str) -> None:
    with terminal(tmp_path, 80, 24, theme) as ui:
        ui.wait(lambda: "█" in ui.text)
        assert "Traceback" not in ui.text
        if theme == "light":
            assert ui.screen.buffer[0][0].bg == "eef2f7"
        ui.send(b"\x04")
        assert ui.wait_for_exit() == 0


@pytest.mark.parametrize("insert_key", [b"\t", b"\r"], ids=["tab", "enter"])
def test_native_terminal_inserts_and_runs_local_command(
    native_terminal: Terminal, tmp_path: Path, insert_key: bytes
) -> None:
    ui = native_terminal
    state = StateManager(tmp_path)
    ui.send(b"/ini")
    ui.wait(lambda: "Commands ·" in ui.text and "/init" in ui.text, description="Init in catalog")
    ui.send(insert_key)
    ui.wait(
        lambda: "/init" in ui.text and "Commands ·" not in ui.text,
        description="Init inserted into composer",
    )
    assert "Running /init" not in ui.text
    assert not state.blueprint_path.exists()

    ui.send(b'--project-name "Native PTY"\r')
    ui.wait(
        lambda: "Initialized Omnix CLI project" in ui.text and "Finished successfully." in ui.text,
        description="Successful init output",
    )
    assert state.load_blueprint().project_name == "Native PTY"
    ui.send(b"\x04")
    assert ui.wait_for_exit() == 0
    ui.assert_mode_restored()


def test_native_catalog_keeps_the_selection_visible_after_resize(
    native_terminal: Terminal, tmp_path: Path
) -> None:
    ui = native_terminal
    StateManager(tmp_path).init_project(project_name="Calculator")

    ui.send(b"/")
    ui.wait(lambda: "› /init" in ui.text, description="First catalog selection")
    ui.send(b"\x1b")
    ui.wait(lambda: "Ask Omnix anything" in ui.text, description="Draft restored after Escape")

    ui.send(b"/" + b"\x1b[B" * 8)
    ui.wait(lambda: "› /goals" in ui.text, description="Selection beyond the first eight rows")
    ui.resize(60, 16)
    ui.wait(
        lambda: "Commands · 5–9 of" in ui.text and "› /goals" in ui.text,
        description="Same selection in the shorter catalog",
    )
    ui.send(b"\r")
    ui.wait(
        lambda: "> /goals" in ui.text and "Commands ·" not in ui.text,
        description="Selected command inserted into the composer",
    )
    assert "Running /goals" not in ui.text
    ui.send(b"\r")
    ui.wait(lambda: "No active goals yet." in ui.text, description="Selected command output")
    ui.send(b"\x04")
    assert ui.wait_for_exit() == 0
    ui.assert_mode_restored()


def test_native_terminal_interrupts_and_recovers(native_terminal: Terminal, tmp_path: Path) -> None:
    ui = native_terminal
    # Use a separate workspace so the command blocks on a real read while
    # the bridge can still refresh context after the command is interrupted.
    blueprint = StateManager(tmp_path / "blocked").blueprint_path
    blueprint.parent.mkdir(parents=True)
    os.mkfifo(blueprint)

    with ExitStack() as stack:

        def command_is_reading() -> bool:
            try:
                writer = os.open(blueprint, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as exc:
                if exc.errno == errno.ENXIO:
                    return False
                raise
            # With no bytes sent and the writer held open, the read stays blocked.
            stack.callback(os.close, writer)
            return True

        ui.send(b"/blueprint --workspace blocked\r")
        ui.wait(command_is_reading, description="Blueprint command waiting on local input")
        ui.send(b"\x03")
        ui.wait(
            lambda: "Command exited with status" in ui.text,
            description="Interrupted command completion",
        )

    ui.send(b'/init --project-name "Recovered"\r')
    ui.wait(
        lambda: "Initialized Omnix CLI project" in ui.text and "Finished successfully." in ui.text,
        description="Successful command after Ctrl+C",
    )
    assert StateManager(tmp_path).load_blueprint().project_name == "Recovered"
    ui.send(b"\x04")
    assert ui.wait_for_exit() == 0
    ui.assert_mode_restored()
