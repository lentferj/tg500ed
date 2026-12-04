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
