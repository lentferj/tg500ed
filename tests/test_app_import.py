from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import DataTable, Static

sys.path.insert(0, str(Path(__file__).parent))
from test_app_import_write import (
    _make_app,
    _memory_bridge,
    _raw_file,
    _writes,
)

from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.file_picker import FilePickerScreen
from tg500ed.screens.import_single import ImportSingleScreen
from vinsynlib.ui.modals import ChoiceScreen


async def _wait_for_screen(app: Tg500edApp, screen_type: type) -> bool:
    """Poll until ``screen_type`` is on top (the destination read is async)."""
    for _ in range(500):
        if isinstance(app.screen, screen_type):
            return True
        await asyncio.sleep(0.01)
    return isinstance(app.screen, screen_type)


async def _drive_to_single_target(pilot: Any) -> None:
    await pilot.press("down", "down", "enter")  # Single / multiple
    await pilot.pause()
    await pilot.press("enter")  # first target bank starts the read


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
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Import"
        assert app._import_folder == str(tmp_path)


@pytest.mark.asyncio
async def test_import_single_mapping_assigns_a_target(tmp_path) -> None:
    data = bytearray(206)
    from tg500 import dumps, sampleplan

    data[dumps.NAME_SLICE] = dumps.encode_name("Gamma")
    # A user-RAM wave bank is what earns the name its " (s)" marker.
    data[sampleplan.VOICE_WAVE_BANK_OFFSET] = sampleplan.VOICE_WAVE_USER_BANK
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
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        assert app.screen._title == "Import single / multiple voices"
        table = app.screen.query_one("#source-table", DataTable)
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "Gamma (s)"
        assert table.get_row_at(0)[2] == "--"
        slots = app.screen.query_one("#slot-table", DataTable)
        # The destination pane shows the target bank at the same lot --
        # the cell the old ``target now`` column used to carry.
        assert slots.get_row_at(0)[1] == "Demo Voice 1"
        await pilot.press("/", "g", "a", "m")
        await pilot.pause()
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "Gamma (s)"
        await pilot.press("escape")
        await pilot.pause()
        assert table.row_count == 1
        await pilot.press("space")
        await pilot.pause()
        target = str(table.get_row_at(0)[2])
        assert target.startswith("I1-")
        slot_number = int(target.rsplit("-", 1)[1])
        # The slot ``space`` assigned is that row in the destination
        # pane (the target bank here starts at slot 00).
        assert slots.get_row_at(slot_number)[1] == "(empty)"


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
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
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
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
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
async def test_import_from_the_sysex_library_goes_straight_to_mapping(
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
        assert app.screen._title == "Target bank"
        assert app._import_mode == "single"
        await pilot.press("enter")  # first target bank
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        assert app._import_from_library is True
        table = app.screen.query_one("#source-table", DataTable)
        assert table.row_count == 2
        assert table.get_row_at(0)[1] == "LibVoice ♥"
        # F uses the library row's favourite flag, like the main browser.
        await pilot.press("F")
        await pilot.pause()
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "LibVoice ♥"
        await pilot.press("F")
        await pilot.pause()
        assert table.row_count == 1
        assert table.get_row_at(0)[1] == "LibOther"
        await pilot.press("F")
        await pilot.pause()
        assert table.row_count == 2


@pytest.mark.asyncio
async def test_mapping_opens_only_after_the_destination_read(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500 import importplan
    from tg500ed.screens.import_planning import ImportPlanningScreen

    real_snapshot = importplan.snapshot
    started = threading.Event()
    release = threading.Event()
    completed: list[bool] = []

    def blocking_snapshot(*args: Any, **kwargs: Any) -> Any:
        started.set()
        release.wait(10)
        result = real_snapshot(*args, **kwargs)
        completed.append(True)
        return result

    monkeypatch.setattr(importplan, "snapshot", blocking_snapshot)
    bridge, _mem = _memory_bridge("Snap")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("down", "down", "enter")  # Single / multiple
        await pilot.pause()
        # The browser cache disagrees with the unit; the snapshot must win.
        view = next(bank for bank in app.banks if bank.key == "int1-voices")
        assert len(view.slots) > 5
        view.slots[5].name = "BrowserOld"
        await pilot.press("enter")  # target bank: starts the read
        try:
            for _ in range(500):
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started.is_set()
            await pilot.pause()
            # Still reading: planning up, mapping not yet pushed.
            assert isinstance(app.screen, ImportPlanningScreen)
            assert completed == []
            release.set()
            assert await _wait_for_screen(app, ImportSingleScreen)
            await pilot.pause()
        finally:
            release.set()
        assert completed == [True]
        assert app.screen._slot_names[5] == "Snap005"
        slots = app.screen.query_one("#slot-table", DataTable)
        assert str(slots.get_row_at(5)[0]) == "I1-05"
        assert str(slots.get_row_at(5)[1]) == "Snap005"


@pytest.mark.asyncio
async def test_a_failed_destination_read_opens_no_mapping(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500 import importplan

    def raising_snapshot(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("boom read")

    monkeypatch.setattr(importplan, "snapshot", raising_snapshot)
    bridge, mem = _memory_bridge("Snap")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        mem.sent.clear()
        await _drive_to_single_target(pilot)
        for _ in range(500):
            if "import refused: boom read" in str(
                app.query_one("#status", Static).render()
            ):
                break
            await asyncio.sleep(0.01)
        await pilot.pause()
        status = app.query_one("#status", Static)
        assert "import refused: boom read" in str(status.render())
        assert status.has_class("refused")
        assert not app._import_running
        assert not any(
            isinstance(screen, ImportSingleScreen) for screen in app.screen_stack
        )
        # The target chooser is re-opened where the user was.
        assert isinstance(app.screen, ChoiceScreen)
        assert app.screen._title == "Target bank"
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_a_cancelled_destination_read_opens_no_mapping(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500 import importplan

    real_snapshot = importplan.snapshot
    started = threading.Event()
    release = threading.Event()

    def cancelling_snapshot(*args: Any, **kwargs: Any) -> Any:
        started.set()
        release.wait(10)
        cancel = kwargs.get("cancel")
        if cancel is not None and cancel():
            raise importplan.PlanError("snapshot cancelled")
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(importplan, "snapshot", cancelling_snapshot)
    bridge, mem = _memory_bridge("Snap")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        mem.sent.clear()
        await _drive_to_single_target(pilot)
        try:
            for _ in range(500):
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started.is_set()
            # Esc while the read runs cancels it (the planning popup would
            # otherwise only say "please wait").
            await pilot.press("escape")
            await pilot.pause()
            assert app._import_cancelled
            assert app._import_read_cancel is not None
            assert app._import_read_cancel.is_set()
            release.set()
            for _ in range(500):
                if "import refused: snapshot cancelled" in str(
                    app.query_one("#status", Static).render()
                ):
                    break
                await asyncio.sleep(0.01)
            await pilot.pause()
        finally:
            release.set()
        status = app.query_one("#status", Static)
        assert "import refused: snapshot cancelled" in str(status.render())
        assert status.has_class("refused")
        assert not app._import_running
        assert not any(
            isinstance(screen, ImportSingleScreen) for screen in app.screen_stack
        )
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_the_single_plan_reuses_the_pre_mapping_snapshot(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500 import importplan
    from tg500ed.screens.import_plan import ImportPlanScreen

    real_snapshot = importplan.snapshot
    calls: list[int] = []

    def counting_snapshot(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(importplan, "snapshot", counting_snapshot)
    bridge, _mem = _memory_bridge("Snap")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await _drive_to_single_target(pilot)
        assert await _wait_for_screen(app, ImportSingleScreen)
        await pilot.pause()
        assert len(calls) == 1
        await pilot.press("5", "enter")
        await pilot.pause()
        app.action_arm_write()
        await pilot.press("ctrl+s")
        assert await _wait_for_screen(app, ImportPlanScreen)
        await pilot.pause()
        # Building the plan consumed the stashed snapshot: no second read.
        assert len(calls) == 1
