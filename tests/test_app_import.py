from __future__ import annotations

import pytest
from textual.widgets import Static

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.library_import import LibraryImportScreen


@pytest.mark.asyncio
async def test_import_binding_opens_prompt(tmp_path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        # A prompt modal is pushed.
        from vinsynlib.ui.prompt import PromptScreen

        assert isinstance(app.screen, PromptScreen)


@pytest.mark.asyncio
async def test_import_preview_records(tmp_path) -> None:
    data = bytearray(206)
    from tg500 import dumps

    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    path = tmp_path / "rec.bin"
    path.write_bytes(bytes(data))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        assert isinstance(app.screen, EditorScreen)
        sd = app.screen.screen_data
        assert isinstance(sd, LibraryImportScreen)
        assert sd.records
        status = str(app.query_one("#status", Static).content)
        assert "record" in status.lower() or "import" in status.lower()


@pytest.mark.asyncio
async def test_import_bad_file_sets_status(tmp_path) -> None:
    path = tmp_path / "nope.bin"
    path.write_bytes(b"\x00" * 10)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        status = str(app.query_one("#status", Static).content)
        assert "import" in status.lower()
