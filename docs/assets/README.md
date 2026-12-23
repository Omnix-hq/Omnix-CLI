# README assets

This folder holds the official Omnix logo and README screenshots.
The screenshots show live ANSI output from Omnix running in a 116 × 34
pseudo-terminal. The script renders terminal cells as PNGs with a fixed palette
and a monospace font. It captures the welcome screen, slash menu, project
initialization, preview status and context panel. The script starts and stops
a static loopback preview in a disposable workspace and makes no provider calls.

From the repository root, [build the native binary](../../README.md#build-from-source)
and run:

```sh
uv run --no-project --with pillow --with pyte python docs/assets/capture.py
```

Set `OMNIX_SCREENSHOT_FONT` to a monospace TTF or TTC if the default Menlo or
DejaVu Sans Mono fonts are unavailable.
