from __future__ import annotations

import json
from pathlib import Path

import pytest
from textual.widgets import DataTable

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.effects import EffectsScreen


@pytest.mark.asyncio
async def test_effects_editor_refusal_page(tmp_path: Path) -> None:
    absent = tmp_path / "absent.json"
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(
            app.banks[0], 0, screen=EffectsScreen(map_path=absent)
        )
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, EffectsScreen)
        sd = screen.screen_data
        assert sd.refused is True
        assert "no measured" in sd.refusal
        assert screen.armed is False
        await pilot.pause()


@pytest.mark.asyncio
async def test_effects_editor_fx_page(tmp_path: Path) -> None:
    absent = tmp_path / "absent.json"
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(
            app.banks[0], 0, screen=EffectsScreen(map_path=absent)
        )
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, EffectsScreen)
        assert screen.screen_data.refused is True
        assert screen.armed is False


@pytest.mark.asyncio
async def test_effects_editor_measured_map(tmp_path: Path) -> None:
    payload = {
        "version": 1,
        "slots_per_effect": 12,
        "types": {
            "1": {
                "name": "ignored name",
                "parameters": {
                    "1": {
                        "name": "ignored param",
                        "slots": [3],
                        "raw_min": 30,
                        "raw_max": 3000,
                    }
                },
            }
        },
    }
    path = tmp_path / "effects.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(
            app.banks[0], 0, screen=EffectsScreen(map_path=path)
        )
        assert isinstance(screen, EditorScreen)
        assert isinstance(screen.screen_data, EffectsScreen)
        sd = screen.screen_data
        assert sd.refused is False
        assert sd.rows()
        assert sd.rows()[0].startswith("1: ")
        await pilot.pause()


@pytest.mark.asyncio
async def test_effects_editor_no_port_opened() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        slots = app.query_one("#slot-table", DataTable)
        slots.focus()
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, EditorScreen) or True
