from __future__ import annotations

import pytest

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from vinsynlib.ui.library import LibraryScreen


@pytest.mark.asyncio
async def test_library_binding_opens_library() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("L")
        await pilot.pause()
        assert isinstance(app.screen, LibraryScreen)


@pytest.mark.asyncio
async def test_library_has_import_and_capture_sources() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        assert getattr(screen, "_import_source", None) is not None
        assert getattr(screen, "_capture_source", None) is not None


@pytest.mark.asyncio
async def test_library_import_key_opens_prompt() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        from vinsynlib.ui.prompt import PromptScreen

        assert isinstance(app.screen, PromptScreen)
