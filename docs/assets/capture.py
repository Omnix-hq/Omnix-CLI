#!/usr/bin/env python3
"""Capture real Omnix PTY output as PNGs; no model requests or saved user state.

Run from a source checkout with the native release binary already built:
uv run --no-project --with pillow --with pyte python docs/assets/capture.py
"""

from __future__ import annotations

import codecs
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import tempfile
import termios
import time
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "docs/assets"
COLUMNS, ROWS = 116, 34
BACKGROUND, FOREGROUND = "#202020", "#e7e5e4"
ANSI = {
    "black": "#171717",
    "red": "#e89a9a",
    "green": "#a3cdb5",
    "brown": "#d6bf96",
    "blue": "#9bbce6",
    "magenta": "#c4a7d7",
    "cyan": "#a4cad0",
    "white": "#e7e5e4",
    "brightblack": "#a0a09a",
    "brightred": "#ffaaaa",
    "brightgreen": "#b9e2c6",
    "brightbrown": "#eed6a8",
    "brightblue": "#b4cfff",
    "brightmagenta": "#dec1ed",
    "brightcyan": "#bde5e8",
    "brightwhite": "#ffffff",
}


def color(value: str, default: str) -> str:
    if value == "default":
        return default
    return ANSI.get(value, f"#{value}")


def render(screen: pyte.Screen, name: str) -> None:
    candidates = [
        os.environ.get("OMNIX_SCREENSHOT_FONT", ""),
        "/System/Library/Fonts/Menlo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ]
    font_path = next((p for p in candidates if p and Path(p).is_file()), None)
    if not font_path:
        raise SystemExit("Set OMNIX_SCREENSHOT_FONT to a monospace TTF/TTC font.")
    font = ImageFont.truetype(font_path, 22)
    cell_width = round(font.getlength("M"))
    cell_height, margin = 31, 24
    canvas = Image.new(
        "RGB",
        (COLUMNS * cell_width + margin * 2, ROWS * cell_height + margin * 2),
        BACKGROUND,
    )
    draw = ImageDraw.Draw(canvas)
    for y in range(ROWS):
        for x in range(COLUMNS):
            char = screen.buffer[y][x]
            fg, bg = color(char.fg, FOREGROUND), color(char.bg, BACKGROUND)
            if char.reverse:
                fg, bg = bg, fg
            left, top = margin + x * cell_width, margin + y * cell_height
            draw.rectangle(
                (left, top, left + cell_width - 1, top + cell_height - 1), fill=bg
            )
            if char.data.strip():
                draw.text((left, top + 2), char.data, font=font, fill=fg)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    canvas.save(OUTPUT / name, optimize=True)
    print(f"Captured {name} ({canvas.width}×{canvas.height})")


def main() -> None:
    binary = ROOT / "cli/terminal/target/release/omnix"
    engine = ROOT / "cli/engine/.venv/bin/python"
    if not binary.is_file() or not engine.is_file():
        raise SystemExit(
            "Run uv sync --project cli/engine and cargo build --release --locked --manifest-path cli/terminal/Cargo.toml first."
        )
    screen = pyte.Screen(COLUMNS, ROWS)
    stream = pyte.Stream(screen)
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))
    with tempfile.TemporaryDirectory(prefix="omnix-readme-", dir="/tmp") as temporary:
        workspace = Path(temporary) / "calculator"
        workspace.mkdir()
        (workspace / "index.html").write_text("<h1>Calculator</h1>")
        env = {
            "PATH": os.defpath,
            "HOME": temporary,
            "XDG_DATA_HOME": temporary,
            "TERM": "xterm-256color",
            "COLORFGBG": "15;0",
            "OMNIX_PYTHON": str(engine),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        process = subprocess.Popen(
            [str(binary), "--workspace", str(workspace)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=workspace,
            env=env,
            start_new_session=True,
        )

        def wait_for(text: str, count: int = 1) -> None:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    stream.feed(decoder.decode(os.read(master, 65536)))
                if "\n".join(screen.display).count(text) >= count:
                    # Consume the complete frame before rasterizing the terminal cells.
                    while select.select([master], [], [], 0.1)[0]:
                        stream.feed(decoder.decode(os.read(master, 65536)))
                    return
                if process.poll() is not None:
                    break
            raise RuntimeError(
                f"Expected {text!r} in terminal:\n" + "\n".join(screen.display)
            )

        try:
            wait_for("Omnix account not connected")
            render(screen, "omnix-welcome.png")
            os.write(master, b"/")
            wait_for("Commands")
            render(screen, "omnix-commands.png")
            os.write(master, b"\x1b")
            wait_for("Ask Omnix anything")
            os.write(master, b"/init --project-name Calculator\r\r")
            wait_for("Finished successfully.")
            render(screen, "omnix-init.png")
            os.write(master, b"/chat --start-preview\r\r")
            wait_for("Static preview running")
            os.write(master, b"/chat --preview-status\r\r")
            wait_for("Static preview running", count=2)
            render(screen, "omnix-preview.png")
            os.write(master, b"/chat --stop-preview\r\r")
            wait_for("Stopped workspace previews")
            os.write(master, b"/context\r\r")
            wait_for(" Context ")
            render(screen, "omnix-context.png")
            os.write(master, b"\x1b")
            wait_for("Ready")
            os.write(master, b"/exit\r\r")
            deadline = time.monotonic() + 10
            while process.poll() is None and time.monotonic() < deadline:
                # Terminal restoration can fill a PTY buffer before the process exits.
                if select.select([master], [], [], 0.1)[0]:
                    os.read(master, 65536)
            if process.poll() is None:
                raise RuntimeError("Omnix did not exit after /exit")
            if process.returncode:
                raise RuntimeError(f"Omnix exited with status {process.returncode}")
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
            os.close(master)
            os.close(slave)
            if list((workspace / ".project").glob("preview-*")):
                subprocess.run(
                    [str(binary), "chat", "--stop-preview"], cwd=workspace, env=env, check=True
                )


if __name__ == "__main__":
    main()
