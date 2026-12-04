# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Demo device and screenshot helpers."""

from __future__ import annotations

from tg500ed.demo import (
    DRUM_BYTES,
    MULTI_BYTES,
    PERFORMANCE_BYTES,
    SETUP_BYTES,
    VOICE_BYTES,
    DemoDevice,
)
from tg500ed.screens.help import HelpScreen, _literal


def test_demo_is_silent() -> None:
    dev = DemoDevice()
    assert dev.port is None
    assert dev.recv_port is None
    assert "no MIDI" in dev.description or "demo" in dev.description.lower()


def test_demo_records_have_real_sizes() -> None:
    dev = DemoDevice()
    assert len(dev.voice) == VOICE_BYTES == 206
    assert len(dev.performance) == PERFORMANCE_BYTES
    assert len(dev.multi) == MULTI_BYTES
    assert len(dev.drum) == DRUM_BYTES
    assert len(dev.setup) == SETUP_BYTES


def test_demo_close() -> None:
    dev = DemoDevice()
    dev.close()
    assert dev._closed is True


def test_help_literal_and_bindings() -> None:
    screen = HelpScreen()
    assert _literal("abc") == "abc"
    assert screen.rows()
    assert screen.values()
    assert screen.BINDINGS


def test_capture_screenshots_helpers() -> None:
    from tools.capture_screenshots import png_filename, screen_names, svg_filename

    names = screen_names()
    assert "browser" in names
    assert svg_filename("browser") == "browser.svg"
    assert png_filename("browser") == "browser.png"


class TestDemoApp:
    async def test_demo_app_renders_browser_shell(self) -> None:
        from tg500ed.app import Tg500edApp

        app = Tg500edApp(device=DemoDevice(), demo=True)
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one("#bank-table") is not None
            assert app.query_one("#slot-table") is not None
            assert len(app.banks) == 6
