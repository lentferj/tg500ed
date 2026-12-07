from __future__ import annotations

import pytest
from textual.widgets import DataTable, Static

from tg500ed.app import EditorScreen, Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.editor import ImportPreviewScreen
from tg500ed.screens.file_picker import FilePickerScreen
from tg500ed.screens.library_import import LibraryImportScreen


@pytest.mark.asyncio
async def test_import_binding_opens_file_picker(tmp_path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        # A file browser is pushed.
        assert isinstance(app.screen, FilePickerScreen)


@pytest.mark.asyncio
async def test_import_picker_choice_shows_the_preview(tmp_path) -> None:
    data = bytearray(206)
    from tg500 import dumps

    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    path = tmp_path / "rec.bin"
    path.write_bytes(bytes(data))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)
        await pilot.press("down")  # `..` -> `rec.bin`
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ImportPreviewScreen)
        assert app._import_folder == str(tmp_path)


@pytest.mark.asyncio
async def test_import_picker_cancel_leaves_the_app_alone(tmp_path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, FilePickerScreen)
        assert app._import_folder == str(tmp_path)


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
        # The preview is a source-record table, not the generic editor's
        # "Parameter / Value" page.
        table = app.screen.query_one("#import-preview-table", DataTable)
        assert table.row_count == 1
        assert table.get_row_at(0)[2] == "Gamma"
        assert table.get_row_at(0)[3] == "voice"
        assert table.get_row_at(0)[4] == "choose with i"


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
