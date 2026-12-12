#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Capture ``docs/screenshots`` from the browser in demo mode.

Captures the browser, the help/key-map screen and the read-only Wave RAM
window.  Drives the Textual app headlessly through ``App.run_test`` and
exports each screen with ``App.export_screenshot``.  No MIDI port is opened:
the device is the demo.
"""

from __future__ import annotations

import argparse
import asyncio
import html
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from cairosvg import svg2png  # type: ignore[import-not-found,import-untyped]
except ImportError:  # pragma: no cover - environment check
    svg2png = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tg500ed.app import Tg500edApp  # noqa: E402

DEFAULT_OUT = REPO_ROOT / "docs" / "screenshots"
SCREEN_W = 820
SCREEN_NAMES = ["browser", "help", "wave-ram"]


def screen_names() -> list[str]:
    """The screens this tool captures, in order."""
    return list(SCREEN_NAMES)


def cairosvg_available() -> bool:
    """Whether the optional PNG converter is importable."""
    return svg2png is not None


def svg_filename(name: str) -> str:
    """Filename for a screen's SVG export."""
    return f"{name}.svg"


def png_filename(name: str) -> str:
    """Filename for a screen's PNG export."""
    return f"{name}.png"


def screenshot_path(directory: Any, name: str) -> Path:
    """Path to a screen's SVG export inside ``directory``."""
    return Path(directory) / svg_filename(name)


@dataclass(frozen=True)
class Output:
    """Where a shot goes and how wide its PNG is."""

    directory: Path
    width: int
    svg_only: bool


def fix_svg(svg: str) -> str:
    """Terminal font, no remote fonts, no window chrome."""
    svg = svg.replace(
        "font-family: Fira Code, monospace",
        'font-family: "DejaVu Sans Mono", monospace',
    )
    svg = re.sub(r"@font-face\s*\{[^}]+\}", "", svg)
    svg = re.sub(r"<circle[^>]*/>", "", svg)
    svg = re.sub(r"<circle[^>]*>.*?</circle>", "", svg)
    return svg


def screen_text(svg: str) -> str:
    """The visible text of a shot."""
    text = re.sub(r"<style.*?</style>", "", svg, flags=re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    lines = [line.rstrip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line.strip())


def make_app() -> Tg500edApp:
    """One fresh browser over the demo, with no MIDI port."""
    return Tg500edApp(demo=True)


async def capture(app: Tg500edApp, pilot: Any, name: str, output: Output) -> str:
    """Export, fix, write the SVG and (if possible) the PNG."""
    await pilot.pause()
    svg = fix_svg(app.export_screenshot())
    out_svg = output.directory / svg_filename(name)
    out_svg.write_text(svg, encoding="utf-8")
    if output.svg_only or svg2png is None:
        print(f"  {svg_filename(name)} ({out_svg.stat().st_size // 1024} KB)")
    else:
        out_png = output.directory / png_filename(name)
        svg2png(
            bytestring=svg.encode(),
            write_to=str(out_png),
            output_width=output.width,
        )
        print(f"  {png_filename(name)} ({out_png.stat().st_size // 1024} KB)")
    return svg


def check(name: str, svg: str, markers: list[str]) -> None:
    """Every marker must be present in the shot."""
    text = screen_text(svg).lower()
    missing = [marker for marker in markers if marker.lower() not in text]
    if missing:
        raise AssertionError(
            f"{name}: marker(s) {missing} not in shot text:\n{text[:900]}"
        )
    print(f"  markers ok: {markers}")


async def shot_browser(app: Tg500edApp, pilot: Any) -> None:
    await pilot.pause()


async def shot_help(app: Tg500edApp, pilot: Any) -> None:
    app.action_help()
    await pilot.pause()


async def shot_wave_ram(app: Tg500edApp, pilot: Any) -> None:
    app.action_wave_ram()
    await pilot.pause(0.3)


MARKERS: dict[str, list[str]] = {
    "browser": ["Demo"],
    "help": ["tg500ed keys"],
    "wave-ram": ["Wave RAM"],
}

SHOT_FUNCTIONS: dict[str, Callable[[Tg500edApp, Any], Awaitable[None]]] = {
    "browser": shot_browser,
    "help": shot_help,
    "wave-ram": shot_wave_ram,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="capture screenshots")
    parser.add_argument(
        "--out",
        "--output-dir",
        dest="out",
        default=str(DEFAULT_OUT),
        metavar="DIR",
        help=f"where the shots go (default: {DEFAULT_OUT})",
    )
    png_group = parser.add_mutually_exclusive_group()
    png_group.add_argument(
        "--png",
        dest="png",
        action="store_true",
        default=None,
        help="write PNGs (default when cairosvg is available)",
    )
    png_group.add_argument(
        "--no-png",
        dest="png",
        action="store_false",
        default=None,
        help="skip PNG conversion",
    )
    parser.add_argument(
        "--list",
        dest="list_screens",
        action="store_true",
        help="print the screen names and exit",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=SCREEN_W,
        metavar="PX",
        help=f"PNG width in pixels (default: {SCREEN_W})",
    )
    return parser


async def run(args: argparse.Namespace) -> int:
    if args.list_screens:
        for name in screen_names():
            print(name)
        return 0

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    png = args.png
    if png is None:
        png = cairosvg_available()
    output = Output(out_dir, args.width, not (png and cairosvg_available()))

    for name in screen_names():
        app = make_app()
        print(f"--- {name} ---")
        async with app.run_test(size=(120, 40)) as pilot:
            await SHOT_FUNCTIONS[name](app, pilot)
            svg = await capture(app, pilot, name, output)
        check(name, svg, MARKERS[name])
        print(screen_text(svg)[:900])
        print()

    print(f"Done. Screenshots in {out_dir}")
    if svg2png is None:
        print("PNG needs the optional cairosvg converter; SVGs written.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.width < 1:
        raise SystemExit("error: --width must be at least 1")
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
