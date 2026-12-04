# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Static

from tg500 import config
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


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
        app.channel = 0
        app.action_channel_down()
        await pilot.pause()
        assert app.channel == 0
        app.channel = 15
        app.action_channel_up()
        await pilot.pause()
        assert app.channel == 15


@pytest.mark.asyncio
async def test_channel_status_text(tmp_path: Path) -> None:
    path = str(tmp_path / "config.toml")
    app = Tg500edApp(device=DemoDevice(), demo=True, config_path=path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_channel_up()
        await pilot.pause()
        assert "MIDI channel 2" in str(app.query_one("#status", Static).content)
        assert "Channel: 2" in str(app.query_one("#detail", Static).content)


@pytest.mark.asyncio
async def test_pick_channel_modal() -> None:
    from vinsynlib.ui.prompt import PromptScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_pick_channel()
        await pilot.pause()
        assert isinstance(app.screen, PromptScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, PromptScreen)
