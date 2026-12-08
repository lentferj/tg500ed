# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Static

from tg500 import config
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


def test_ui_state_save_does_not_clobber_the_channel(tmp_path: Path) -> None:
    path = str(tmp_path / "config.toml")
    config.save_channel(12, path)
    config.save_ui_state(bank="int1-voices", slot=3, path=path)

    assert config.load_channel(path) == 12


def test_config_round_trip(tmp_path: Path) -> None:
    path = str(tmp_path / "config.toml")
    assert config.load_channel(path) is None
    config.save_channel(4, path)
    assert config.load_channel(path) == 4
    assert config.channel(path) == 5


@pytest.mark.asyncio
async def test_channel_step_bounds(tmp_path: Path) -> None:
    path = str(tmp_path / "nope.toml")
    app = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with app.run_test() as pilot:
        await pilot.pause()
        # Fresh app starts on channel 1; `[` cannot go below it.
        await pilot.press("[")
        await pilot.pause()
        assert app.channel == 0
        assert "MIDI channel 1" in str(app.query_one("#status", Static).content)
        # Step up with `]`; pick channel 16; `]` cannot go above it.
        await pilot.press("]")
        await pilot.pause()
        assert app.channel == 1
        await pilot.press("c")
        await pilot.pause()
        await pilot.press("backspace")  # clear prefilled current value
        await pilot.press("1")
        await pilot.press("6")
        await pilot.press("enter")
        await pilot.pause()
        assert app.channel == 15
        await pilot.press("]")
        await pilot.pause()
        assert app.channel == 15


@pytest.mark.asyncio
async def test_channel_status_text(tmp_path: Path) -> None:
    path = str(tmp_path / "config.toml")
    app = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("]")
        await pilot.pause()
        assert "MIDI channel 2" in str(app.query_one("#status", Static).content)
        assert "Channel: 2" in str(app.query_one("#detail", Static).content)


@pytest.mark.asyncio
async def test_pick_channel_modal() -> None:
    from vinsynlib.ui.prompt import PromptScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        # `c` opens the picker; typing a number + enter sets it; escape cancels.
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, PromptScreen)
        await pilot.press("backspace")
        await pilot.press("3")
        await pilot.press("enter")
        await pilot.pause()
        assert app.channel == 2
        assert "MIDI channel 3" in str(app.query_one("#status", Static).content)
        await pilot.press("c")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, PromptScreen)


@pytest.mark.asyncio
async def test_prompt_channel_survives_a_restart(tmp_path: Path) -> None:
    path = str(tmp_path / "config.toml")
    first = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with first.run_test() as pilot:
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause()
        await pilot.press("backspace")
        await pilot.press("1")
        await pilot.press("3")
        await pilot.press("enter")
        await pilot.pause()
        assert first.channel == 12

    second = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with second.run_test() as pilot:
        await pilot.pause()
        assert second.channel == 12
    assert config.load_channel(path) == 12


@pytest.mark.asyncio
async def test_channel_survives_a_restart(tmp_path: Path) -> None:
    path = str(tmp_path / "config.toml")
    first = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with first.run_test() as pilot:
        await pilot.pause()
        first._set_channel(12)
        await pilot.pause()

    second = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with second.run_test() as pilot:
        await pilot.pause()
        assert second.channel == 12
