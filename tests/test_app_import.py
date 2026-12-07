from __future__ import annotations

import pytest
from textual.widgets import DataTable, Static

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.file_picker import FilePickerScreen
from tg500ed.screens.import_single import ImportSingleScreen
from vinsynlib.ui.modals import ChoiceScreen


@pytest.mark.asyncio
async def test_import_binding_opens_file_picker(tmp_path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
        assert app.screen._choices == ["File", "Sysex library"]
        await pilot.press("enter")  # File
        await pilot.pause()
        # A file browser is pushed.
        assert isinstance(app.screen, FilePickerScreen)


@pytest.mark.asyncio
async def test_import_picker_choice_opens_the_mode_chooser(tmp_path) -> None:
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
        await pilot.press("enter")  # File
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)
        await pilot.press("down")  # `..` -> `rec.bin`
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import"
        assert app._import_folder == str(tmp_path)


@pytest.mark.asyncio
async def test_import_single_mapping_assigns_a_target(tmp_path) -> None:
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
        assert isinstance(app.screen, ChoiceScreen)
        # Import mode: Whole bank, Append, Single / multiple voices.
        await pilot.press("down", "down")
        await pilot.pause()
        assert app.screen._choices[2] == "Single / multiple voices"
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)  # target bank
        assert app.screen._title == "Target bank"
        assert "00-62" in app.screen._choices[0]
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        assert app.screen._title == "Import single / multiple voices"
        table = app.screen.query_one("#single-import-table", DataTable)
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "Gamma"
        assert table.get_row_at(0)[2] == "--"
        # The reference column shows the target bank at the same lot.
        assert table.get_row_at(0)[4] == "Demo Voice 1"
        await pilot.press("space")
        await pilot.pause()
        target = str(table.get_row_at(0)[2])
        assert target.isdigit() and len(target) == 2


@pytest.mark.asyncio
async def test_import_escape_steps_back_one_screen(tmp_path) -> None:
    from tg500 import dumps
    from tg500ed.screens.file_picker import FilePickerScreen

    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    path = tmp_path / "rec.bin"
    path.write_bytes(bytes(data))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("down", "down", "enter")  # single
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        # Esc goes back to the target bank, with the same bank selected.
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Target bank"
        assert app.screen._current == 0
        # Again: back to the mode chooser, with single still selected.
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import"
        assert app.screen._current == 2
        # Again: back to the file picker.
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)


@pytest.mark.asyncio
async def test_cancelling_the_plan_reopens_the_same_map(tmp_path) -> None:
    from tg500 import dumps
    from tg500.importer import read_import

    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    path = tmp_path / "rec.bin"
    path.write_bytes(bytes(data))
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        source = read_import(str(path))
        app._import_source = source
        app._import_source_bank = ""
        app._import_target_bank = "int1-voices"
        app._import_mode = "single"
        app._single_mapping_result = [(source.records[0], 3)]
        app._import_plan_selected(None)
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        assert app.screen._assignments == {0: 3}


@pytest.mark.asyncio
async def test_refused_status_has_the_alarm_class() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._set_status("connecting to ESI ...", attention=True)
        status = app.query_one("#status", Static)
        assert status.has_class("attention")
        assert not status.has_class("refused")
        app._set_status("import refused: write gate is not armed", refused=True)
        assert status.has_class("refused")
        assert not status.has_class("attention")
        # The wording alone also classifies a refusal.
        app._set_status("import refused: BulkPr is on")
        assert status.has_class("refused")
        app._set_status("ready")
        assert not status.has_class("refused")
        assert not status.has_class("attention")


@pytest.mark.asyncio
async def test_import_picker_cancel_leaves_the_app_alone(tmp_path) -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_folder = str(tmp_path)
        await pilot.press("I")
        await pilot.pause()
        await pilot.press("enter")  # File
        await pilot.pause()
        assert isinstance(app.screen, FilePickerScreen)
        await pilot.press("q")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import source"
        assert app.screen._choices == ["File", "Sysex library"]
        assert app._import_folder == str(tmp_path)
        await pilot.press("q")
        await pilot.pause()
        assert app.screen is app.screen_stack[0]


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


@pytest.mark.asyncio
async def test_import_from_the_sysex_library_uses_the_same_mapping(
    tmp_path,
) -> None:
    from tg500 import dumps, syxdb

    lib_path = tmp_path / "library.db"
    lib = syxdb.SyxLibrary(str(lib_path))
    voice = bytearray(206)
    voice[dumps.NAME_SLICE] = dumps.encode_name("LibVoice")
    lib.insert_record(
        bytes(voice),
        kind="voice",
        name="LibVoice",
        source_kind="raw",
        source_path="voice.syx",
        favourite=True,
    )
    other = bytearray(206)
    other[dumps.NAME_SLICE] = dumps.encode_name("LibOther")
    lib.insert_record(
        bytes(other),
        kind="voice",
        name="LibOther",
        source_kind="raw",
        source_path="voice.syx",
    )
    perf = bytearray(256)
    perf[dumps.NAME_SLICE] = dumps.encode_name("LibPerf")
    lib.insert_record(
        bytes(perf),
        kind="performance",
        name="LibPerf",
        source_kind="raw",
        source_path="perf.syx",
    )
    lib.close()
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(lib_path),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("I")
        await pilot.pause()
        await pilot.press("down")  # Sysex library
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Library source"
        assert app.screen._choices == ["Voices (2)", "Performances (1)"]
        await pilot.press("enter")  # Voices
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import"
        assert "Single / multiple voices" in app.screen._choices
        await pilot.press("down", "down", "enter")  # single / multiple
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        assert app._import_from_library is True
        table = app.screen.query_one("#single-import-table", DataTable)
        assert table.row_count == 2
        assert table.get_row_at(0)[1] == "LibVoice"
        # F uses the library row's favourite flag, like the main browser.
        await pilot.press("F")
        await pilot.pause()
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "LibVoice"
        await pilot.press("F")
        await pilot.pause()
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "LibOther"
        await pilot.press("F")
        await pilot.pause()
        assert table.row_count == 2
