# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

from __future__ import annotations

import pytest
from textual.widgets import DataTable

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.voice_common import VoiceCommonScreen
from tg500ed.screens.voice_lfo import VoiceLfoScreen
from tg500ed.screens.voice_osc import VoiceOscScreen
from tg500ed.screens.voice_pitch import VoicePitchScreen


@pytest.mark.asyncio
async def test_voice_editor_common_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        # Int1 voices is the first bank in demo data.
        bank_table.move_cursor(row=0)
        await pilot.pause()
        bank_table.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        await pilot.pause()
        slots.move_cursor(row=0)
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, EditorScreen)
        assert isinstance(app.screen.screen_data, VoiceCommonScreen)
        sd = app.screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 2
        await pilot.press("escape")
        await pilot.pause()


@pytest.mark.asyncio
async def test_voice_editor_osc_page_no_port() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="osc")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceOscScreen)
        assert len(screen.screen_data.rows()) == 9
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_pitch_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="pitch")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoicePitchScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 14
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_lfo_page() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="lfo")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceLfoScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 10
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_amp_page() -> None:
    from tg500ed.screens.voice_amp import VoiceAmpScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="amp")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceAmpScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 19
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_amp_filter_page() -> None:
    from tg500ed.screens.voice_amp_filter import VoiceAmpScreen as VoiceAmpFilterScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="amp_filter")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceAmpFilterScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 30
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_filter_page() -> None:
    from tg500ed.screens.voice_filter import VoiceAmpScreen as VoiceFilterScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="filter")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceFilterScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 30
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_feg_page() -> None:
    from tg500ed.screens.voice_feg import VoiceFegScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="feg")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceFegScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 13
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_editor_ctrl_page() -> None:
    from tg500ed.screens.voice_ctrl import VoiceCtrlScreen

    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page="ctrl")
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, VoiceCtrlScreen)
        sd = screen.screen_data
        assert len(sd.rows()) == len(sd.values())
        assert len(sd.rows()) == 24
        assert screen.armed is False


@pytest.mark.asyncio
async def test_voice_pages_cycle_with_manual_scoped_rows() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0)
        app.push_screen(screen)
        await pilot.pause()
        assert screen.pages == (
            "common",
            "osc",
            "aeg",
            "filter",
            "peg",
            "lfo",
            "ctrl",
            "effect",
        )
        assert len(screen.screen_data.rows()) == 2
        await pilot.press("]")
        await pilot.pause()
        assert screen.page == "osc"
        assert len(screen.screen_data.rows()) == 9
        await pilot.press("]")
        await pilot.pause()
        assert screen.page == "aeg"
        assert len(screen.screen_data.rows()) == 19
        assert "Voice AEG" in screen.title_text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("page", "module_name", "class_name", "count"),
    [
        ("aeg", "voice_amp", "VoiceAmpScreen", 19),
        ("peg", "voice_pitch", "VoicePitchScreen", 14),
        ("effect", "voice_effect", "VoiceEffectScreen", 21),
    ],
)
async def test_manual_page_names_map_to_their_screens(
    page: str, module_name: str, class_name: str, count: int
) -> None:
    import importlib

    module = importlib.import_module(f"tg500ed.screens.{module_name}")
    cls = getattr(module, class_name)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0, page=page)
        assert isinstance(screen.screen_data, cls)
        assert len(screen.screen_data.rows()) == count
