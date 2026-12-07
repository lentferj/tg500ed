# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A26 review fixes: live device, editor data/pages, library wiring.

These tests exercise the paths the earlier task tests injected around: the
real bridge is retained after the startup read, editor pages load the focused
record, ``[``/``]`` page navigation works, the bank table keeps its selection,
the library gets the app's favourites store, and the A26 safety/UX review
fixes (import refusal/re-arm, modal guards, select-before-editor, help and
detail) stay green.  No MIDI port is opened: the Bridge/transport are fakes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import pytest
from textual.widgets import DataTable

from tg500 import banks, dumps, messages
from tg500ed import app as app_module
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.editor import EditorScreen


class FakeTransport:
    def __init__(self) -> None:
        self.closed = False
        self.name = "fake"

    def send(self, frame: bytes) -> None:
        del frame

    def receive(self, timeout: float) -> bytes | None:
        del timeout
        return None

    def close(self) -> None:
        self.closed = True

    def reopen(self, *, settle: float = 0.0) -> None:
        del settle
        self.closed = False


def _record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    width = dumps.FORMATS[fmt][1] or 206
    data = bytearray(width)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeBridge:
    instances: ClassVar[list[FakeBridge]] = []
    fail_reads = False

    def __init__(
        self, profile: banks.Profile, transport: Any, *, device_number: int = 15
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.channel = 0
        self.sent: list[bytes] = []
        self.gate: Any = None
        self.records: dict[tuple[str, int, int], bytes] = {}
        FakeBridge.instances.append(self)

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        if FakeBridge.fail_reads:
            raise RuntimeError("offline")
        record = _record(fmt, mt, mn, f"Fake {mn:03d}")
        self.records[(fmt, mt, mn)] = record.data
        return record

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        return self.read_record(fmt, mt, mn)

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))

    def write_record(self, record: dumps.Record) -> None:
        self.records[(record.fmt, record.mt, record.mn)] = record.data

    def read_back(self, record: dumps.Record) -> dumps.Record:
        return record


@pytest.fixture
def live_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Tg500edApp:
    FakeBridge.instances = []
    FakeBridge.fail_reads = False
    monkeypatch.setattr(app_module, "Bridge", FakeBridge)
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda _port: FakeTransport())
    # The startup read must not write the user's live-name sidecar.
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    return Tg500edApp(
        port="fakeport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


@pytest.mark.asyncio
async def test_live_bridge_is_retained_and_selects(live_app: Tg500edApp) -> None:
    async with live_app.run_test() as pilot:
        await pilot.pause()
        await live_app.workers.wait_for_complete()
        await pilot.pause()
        assert FakeBridge.instances
        bridge = FakeBridge.instances[-1]
        assert live_app.device is bridge
        assert bridge.transport.closed is False
        assert "online" in str(live_app.query_one("#status").render())

        bank_table = live_app.query_one("#bank-table", DataTable)
        bank_table.move_cursor(row=0)
        bank_table.focus()
        await pilot.press("enter")
        await pilot.pause()
        slots = live_app.query_one("#slot-table", DataTable)
        slots.focus()
        slots.move_cursor(row=0)
        await pilot.press("enter")
        await pilot.pause()
        assert bridge.sent == [
            bytes([0xB0, 0, 0]),
            bytes([0xB0, 32, 0]),
            bytes([0xC0, 0]),
        ]


@pytest.mark.asyncio
async def test_live_editor_loads_the_focused_record(live_app: Tg500edApp) -> None:
    async with live_app.run_test() as pilot:
        await pilot.pause()
        await live_app.workers.wait_for_complete()
        await pilot.pause()
        bridge = FakeBridge.instances[-1]
        screen = live_app._editor_screen_for(live_app.banks[0], 0, page="common")
        assert isinstance(screen, EditorScreen)
        assert screen.screen_data.data == bridge.records[(dumps.FMT_VOICE, 0, 0)]
        assert screen.screen_data.values()
        assert screen.pages[:2] == ("common", "osc")


@pytest.mark.asyncio
async def test_editor_pages_cycle_with_brackets() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = app._editor_screen_for(app.banks[0], 0)
        app.push_screen(screen)
        await pilot.pause()
        assert screen.page == "common"
        await pilot.press("]")
        await pilot.pause()
        assert screen.page == "osc"
        assert screen.screen_data.__class__.__name__ == "VoiceOscScreen"
        await pilot.press("[")
        await pilot.pause()
        assert screen.page == "common"


@pytest.mark.asyncio
async def test_bank_reload_keeps_the_selected_bank() -> None:
    app = Tg500edApp(device=DemoDevice(), demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.current_bank_index = 2
        app._populate_banks()
        await pilot.pause()
        assert app.current_bank_index == 2
        table = app.query_one("#bank-table", DataTable)
        assert table.cursor_row == 2


@pytest.mark.asyncio
async def test_library_screen_gets_the_favourites_store(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        from vinsynlib.ui.library import LibraryScreen

        assert isinstance(app.screen, LibraryScreen)
        assert app.screen._favorites is app.favourites  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_failed_connect_closes_the_transport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    FakeBridge.instances = []
    FakeBridge.fail_reads = True
    monkeypatch.setattr(app_module, "Bridge", FakeBridge)
    transports: list[FakeTransport] = []

    def make_transport(_port: str) -> FakeTransport:
        transport = FakeTransport()
        transports.append(transport)
        return transport

    monkeypatch.setattr(app_module, "RtMidiTransport", make_transport)
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    app = Tg500edApp(
        port="fakeport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.device is None
        assert transports and transports[0].closed is True
        assert "offline" in str(app.query_one("#status").render())


@pytest.mark.asyncio
async def test_browser_keys_are_ignored_inside_a_modal(tmp_path: Path) -> None:
    """Priority browser keys must not move the browser behind a modal."""
    from tg500ed.screens.editor import EditorScreen

    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        bank_table = app.query_one("#bank-table", DataTable)
        bank_table.focus()
        before = bank_table.cursor_row
        screen = EditorScreen()
        app.push_screen(screen)
        await pilot.pause()
        assert app.screen is screen
        await pilot.press("j")
        await pilot.pause()
        await pilot.press("k")
        await pilot.pause()
        await pilot.press("l")
        await pilot.pause()
        assert bank_table.cursor_row == before
        await pilot.press("escape")
        await pilot.pause()


@pytest.mark.asyncio
async def test_live_select_sends_selection_and_p_opens_the_editor(
    live_app: Tg500edApp,
) -> None:
    """Enter selects on the unit only; `p` opens the focused slot's editor."""
    from tg500ed.screens.editor import EditorScreen

    async with live_app.run_test() as pilot:
        await pilot.pause()
        await live_app.workers.wait_for_complete()
        await pilot.pause()
        slots = live_app.query_one("#slot-table", DataTable)
        slots.focus()
        slots.move_cursor(row=0)
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert not isinstance(live_app.screen, EditorScreen)
        bridge = FakeBridge.instances[-1]
        assert bridge.sent == [
            bytes([0xB0, 0, 0]),
            bytes([0xB0, 32, 0]),
            bytes([0xC0, 0]),
        ]
        assert "selected" in str(live_app.query_one("#status").render())

        await pilot.press("p")
        await pilot.pause()
        assert isinstance(live_app.screen, EditorScreen)


@pytest.mark.asyncio
async def test_help_does_not_stack(tmp_path: Path) -> None:
    """Repeated `?` pushes a single help modal."""
    from tg500ed.app import HelpModal

    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("question_mark")
        await pilot.pause()
        await pilot.pause()
        first = app.screen
        assert isinstance(first, HelpModal)
        await pilot.press("question_mark")
        await pilot.pause()
        # never stacks a second help modal (repeated `?` toggles/closes, not stacks)
        assert len(app.screen_stack) <= 2
        assert sum(isinstance(s, HelpModal) for s in app.screen_stack) <= 1


@pytest.mark.asyncio
async def test_detail_shows_the_true_slot_number(tmp_path: Path) -> None:
    """The detail line shows the stored slot, not the filtered row."""
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app.search_query = "zzz-no-such-slot"
        app._populate_slots()
        app.search_query = ""
        app._populate_slots()
        app._update_detail_for_cursor(0)
        await pilot.pause()
        from textual.widgets import Static

        text = str(app.query_one("#detail", Static).render())
        assert "Index: 0" in text
        assert "Channel:" in text


@pytest.mark.asyncio
async def test_import_out_of_range_slot_is_refused(tmp_path: Path) -> None:
    """An out-of-range start slot refuses instead of clamping to slot 0."""
    import sys

    from textual.widgets import Static

    sys.path.insert(0, "tests")
    from test_app_import_write import _make_app, _memory_bridge, _raw_file, _writes

    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        app.action_arm_write()
        armed_backup = app.backup
        mem.sent.clear()
        # Int1 voices hold slots 0..62; starting at 99 is outside: refuse,
        # send nothing, keep the earlier armed backup.
        assert (
            app._import_write(bank="int1-voices", slot=99, source=app._import_source)
            is False
        )
        assert _writes(mem) == []
        assert app.backup is armed_backup
        status = str(app.query_one("#status", Static).render())
        assert "outside" in status and "nothing sent" in status


@pytest.mark.asyncio
async def test_import_reuses_the_arm_backup_then_refreshes_after_writes(
    tmp_path: Path,
) -> None:
    """No second dump right after arming; a fresh one after earlier writes."""
    import sys

    sys.path.insert(0, "tests")
    from test_app_import_write import _make_app, _memory_bridge, _raw_file

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        app.action_arm_write()
        arm_backup = app.backup
        assert arm_backup is not None
        assert app._import_write(bank="int1-voices", slot=3) is True
        # Nothing was written between arming and this import, so the arm
        # backup is still the pre-write state and is reused as-is.
        assert app.backup is arm_backup
        assert app.gate is not None and getattr(app.gate, "armed", False)
        assert getattr(app.gate, "backup", None) is arm_backup
        # Now something has been written: the next import takes a fresh
        # safety backup so the fallback is current.
        assert app._import_write(bank="int1-voices", slot=5) is True
        assert app.backup is not arm_backup
        assert app.backup is not None
        assert app.backup.directory.name.startswith("pre-import-")
        assert getattr(app.gate, "backup", None) is app.backup
