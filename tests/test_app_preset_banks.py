"""Preset (ROM) banks list their slots and read names on demand."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, ClassVar

import pytest
from textual.coordinate import Coordinate
from textual.widgets import DataTable

from tg500 import banks, dumps, messages
from tg500ed import app as app_module


def _record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    size = int(dumps.FORMATS[fmt][1] or 0) or 288
    data = bytearray(size)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeBridge:
    instances: ClassVar[list[FakeBridge]] = []

    def __init__(
        self, profile: banks.Profile, transport: Any = None, *, device_number: int = 15
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.channel = 0
        self.gate: Any = None
        self.sent: list[bytes] = []
        self.last_program = 0
        FakeBridge.instances.append(self)

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        if frame and (frame[0] & 0xF0) == 0xC0:
            self.last_program = frame[1]

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        if mt == 127:
            return _record(fmt, mt, mn, f"P{self.last_program:03d}")
        return _record(fmt, mt, mn, f"S{mn:03d}")

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        return self.read_record(fmt, mt, mn)


def _make_live(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> app_module.Tg500edApp:
    FakeBridge.instances = []
    monkeypatch.setattr(app_module, "Bridge", FakeBridge)
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda _port: object())
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    return app_module.Tg500edApp(
        port="fakeport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> app_module.Tg500edApp:
    from tg500 import catalog as catalog_module

    # The user's generated catalog must not decide these expectations.
    monkeypatch.setattr(
        app_module.catalog, "load", lambda *_a, **_k: catalog_module.empty()
    )
    return _make_live(monkeypatch, tmp_path)


def _preset(app: app_module.Tg500edApp) -> app_module._Bank:
    return next(bank for bank in app.banks if bank.key == "pre1-voices")


async def _focus_preset(app: app_module.Tg500edApp, pilot: Any) -> None:
    table = app.query_one("#bank-table", DataTable)
    visible = app._visible_banks()
    for row, bank in enumerate(visible):
        if bank.key == "pre1-voices":
            table.move_cursor(row=row)
            break
    await pilot.pause()


async def _wait_loaded(app: app_module.Tg500edApp) -> None:
    for _ in range(200):
        if _preset(app).loaded:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("preset bank never finished loading")


@pytest.mark.asyncio
async def test_preset_banks_start_with_placeholder_slots(
    live: app_module.Tg500edApp,
) -> None:
    async with live.run_test() as pilot:
        await pilot.pause()
        for _ in range(100):
            if live.device is not None:
                break
            await pilot.pause()
        bank = _preset(live)
        assert len(bank.slots) == 63
        assert [slot.name for slot in bank.slots[:3]] == ["000", "001", "002"]
        assert bank.loaded is False


@pytest.mark.asyncio
async def test_focusing_a_preset_bank_reads_its_names(
    live: app_module.Tg500edApp,
) -> None:
    async with live.run_test() as pilot:
        await pilot.pause()
        await _focus_preset(live, pilot)
        await _wait_loaded(live)
        bank = _preset(live)
        assert bank.slots[0].name == "P000"
        assert bank.slots[5].name == "P005"
        status = str(live.query_one("#status").render())
        assert "read 63/63 names" in status
        assert "current program moved" in status
        device = FakeBridge.instances[-1]
        programs = [
            frame[1] for frame in device.sent if frame and (frame[0] & 0xF0) == 0xC0
        ]
        assert programs[:3] == [0, 1, 2]
        assert 62 in programs


@pytest.mark.asyncio
async def test_rom_editor_reads_the_edit_buffer_read_only(
    live: app_module.Tg500edApp,
) -> None:
    async with live.run_test() as pilot:
        await pilot.pause()
        await _focus_preset(live, pilot)
        await _wait_loaded(live)
        bank = _preset(live)
        screen = live._editor_screen_for(bank, 0)
        assert screen.target is None
        assert screen.screen_data.data is not None
        assert screen.screen_data.values()
        assert screen.editable is False


@pytest.mark.asyncio
async def test_demo_preset_banks_do_not_scan() -> None:
    app = app_module.Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        bank = next(bank for bank in app.banks if bank.key == "int1-voices")
        assert bank.loaded is False
        assert app._bank_loads == set()


@pytest.mark.asyncio
async def test_printed_catalog_names_fill_preset_slots_until_live_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from tg500 import catalog as catalog_module

    fake = catalog_module.Catalog(
        [
            catalog_module.Entry("pre1-voices", 0, "AP Grand"),
            catalog_module.Entry("pre1-voices", 1, "AP Chors"),
        ],
        source="manual sample",
    )
    monkeypatch.setattr(app_module.catalog, "load", lambda *_a, **_k: fake)
    app = _make_live(monkeypatch, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        for _ in range(100):
            if app.device is not None:
                break
            await pilot.pause()
        bank = _preset(app)
        assert bank.slots[0].name == "AP Grand"
        assert bank.slots[1].name == "AP Chors"
        assert bank.slots[0].printed == "AP Grand"
        assert bank.loaded is False

        await _focus_preset(app, pilot)
        await _wait_loaded(app)
        assert bank.slots[0].name == "P000"
        assert bank.slots[0].printed == "AP Grand"
        table = app.query_one("#slot-table", DataTable)
        assert table.get_cell_at(Coordinate(0, 1)) == "≠"
