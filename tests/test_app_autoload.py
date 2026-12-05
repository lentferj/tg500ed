"""Opt-in auto-load: the cursor selects on the unit after a short debounce."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import DataTable

from tg500 import banks, dumps, messages
from tg500ed import app as app_module


def _record(fmt: str, mt: int, mn: int) -> dumps.Record:
    size = int(dumps.FORMATS[fmt][1] or 0) or 288
    data = bytearray(size)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"Slot{mn:03d}")
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeDevice:
    def __init__(
        self, profile: banks.Profile, transport: Any = None, *, device_number: int = 15
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.channel = 0
        self.gate: Any = None
        self.sent: list[bytes] = []

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        return _record(fmt, mt, mn)

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        return self.read_record(fmt, mt, mn)

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> app_module.Tg500edApp:
    monkeypatch.setattr(app_module, "Bridge", FakeDevice)
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda _port: object())
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    return app_module.Tg500edApp(
        port="fakeport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


async def _device(app: app_module.Tg500edApp, pilot: Any) -> FakeDevice:
    for _ in range(100):
        if isinstance(app.device, FakeDevice):
            return app.device
        await pilot.pause()
    raise AssertionError("app never connected")


@pytest.mark.asyncio
async def test_auto_load_sends_a_selection_after_the_cursor_stops(
    live: app_module.Tg500edApp,
) -> None:
    async with live.run_test() as pilot:
        await pilot.pause()
        device = await _device(live, pilot)
        assert live.auto_load is False
        await pilot.press("a")
        await pilot.pause()
        assert live.auto_load is True
        assert "auto-load on" in str(live.query_one("#status").render())

        live.query_one("#slot-table", DataTable).move_cursor(row=2)
        await asyncio.sleep(0.3)
        await pilot.pause()
        assert device.sent, "auto-load sent nothing"
        status = str(live.query_one("#status").render())
        assert "selected" in status
        assert isinstance(live.screen, type(live.screen_stack[0]))


@pytest.mark.asyncio
async def test_auto_load_off_sends_nothing(live: app_module.Tg500edApp) -> None:
    async with live.run_test() as pilot:
        await pilot.pause()
        device = await _device(live, pilot)
        live.query_one("#slot-table", DataTable).move_cursor(row=2)
        await asyncio.sleep(0.3)
        await pilot.pause()
        assert device.sent == []


@pytest.mark.asyncio
async def test_auto_load_setting_persists(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    app = app_module.Tg500edApp(demo=True, config_path=str(path))
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("a")
        await pilot.pause()
        assert app.auto_load is True

    restored = app_module.Tg500edApp(demo=True, config_path=str(path))
    async with restored.run_test() as pilot:
        await pilot.pause()
        assert restored.auto_load is True
