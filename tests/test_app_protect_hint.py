"""Bulk-protect hint: a real unit with protect on ignores dumps."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import banks, dumps, messages, model, params
from tg500.bridge import ReadBackMismatch
from tg500.undo import SessionGate, WriteSession
from tg500ed import app as app_module


def _record(
    fmt: str = dumps.FMT_VOICE,
    mt: int = 0,
    mn: int = 0,
    name: str = "Invented",
) -> dumps.Record:
    size = int(dumps.FORMATS[fmt][1] or 0) or 288
    data = bytearray(size)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(0, fmt, mt, mn, bytes(data))
    return dumps.parse_dump(frame)


def _setup_data(protect: bool) -> bytes:
    size = int(dumps.FORMATS[dumps.FMT_SETUP][1] or 0) or 288
    data = bytearray(size)
    table = model.bind_table(params.SETUP)
    return bytes(table.set(data, "bulk_protect_switch", 1 if protect else 0))


class FakeBridge:
    def __init__(
        self,
        profile: banks.Profile,
        transport: Any,
        *,
        device_number: int = 15,
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.channel = 0
        self.gate: Any = None
        self.protect = True

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        if fmt == dumps.FMT_SETUP:
            data = _setup_data(self.protect)
            return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, data))
        return _record(fmt, mt, mn)

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        return self.read_record(fmt, mt, mn)

    def send(self, frame: bytes) -> None:
        pass


class ExplodingSession(WriteSession):
    """A shared session whose write fails the way protect-on hardware does."""

    def write(self, record: dumps.Record, *, action: str = "") -> dumps.Record:
        raise ReadBackMismatch("read-back data differs", record, record)


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> app_module.Tg500edApp:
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


def _mismatch() -> ReadBackMismatch:
    record = _record()
    return ReadBackMismatch("read-back data differs", record, record)


@pytest.mark.asyncio
async def test_hint_appended_when_bulk_protect_is_on(
    app: app_module.Tg500edApp,
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.device, FakeBridge)
        app.device.protect = True
        text = app._write_failure(_mismatch())
    assert "read-back data differs" in text
    assert "bulk protect is on" in text
    assert "tg500cli protect off" in text


@pytest.mark.asyncio
async def test_no_hint_when_bulk_protect_is_off(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.device, FakeBridge)
        app.device.protect = False
        text = app._write_failure(_mismatch())
    assert text == "read-back data differs"


@pytest.mark.asyncio
async def test_other_errors_are_unchanged(app: app_module.Tg500edApp) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        assert isinstance(app.device, FakeBridge)
        app.device.protect = True
        text = app._write_failure(RuntimeError("offline"))
    assert text == "offline"


@pytest.mark.asyncio
async def test_store_failure_status_names_bulk_protect(
    app: app_module.Tg500edApp, tmp_path: Path
) -> None:
    async with app.run_test() as pilot:
        await pilot.pause()
        device = app.device
        assert isinstance(device, FakeBridge)
        device.protect = True
        from tg500 import backup

        wired: Any = device
        safety = backup.backup_all(wired, tmp_path / "arm")
        gate = SessionGate()
        gate.arm(safety)
        app.gate = gate
        device.gate = gate
        app.session = ExplodingSession(wired)

        ok = app._do_store(bank_key="int1-voices", slot=0)
        assert ok is False
        status = str(app.query_one("#status").render())

    assert "store failed" in status
    assert "bulk protect is on" in status
