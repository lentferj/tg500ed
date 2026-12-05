"""ctrl+s probes ports off the UI thread and reconnects to the unit."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from tg500 import banks, dumps, messages
from tg500ed import app as app_module


def _record(fmt: str, mt: int, mn: int) -> dumps.Record:
    size = int(dumps.FORMATS[fmt][1] or 0) or 288
    data = bytearray(size)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"Slot{mn:03d}")
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class ScanDevice:
    instances: ClassVar[list[ScanDevice]] = []

    def __init__(
        self, profile: banks.Profile, transport: Any = None, *, device_number: int = 15
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.channel = 0
        self.gate: Any = None
        self.sent: list[bytes] = []
        ScanDevice.instances.append(self)

    def detect(self) -> Any:
        return SimpleNamespace(name="tg500")

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        return _record(fmt, mt, mn)

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        return self.read_record(fmt, mt, mn)

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))


def _app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> app_module.Tg500edApp:
    ScanDevice.instances = []
    monkeypatch.setattr(app_module, "Bridge", ScanDevice)
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda _port: object())
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    return app_module.Tg500edApp(
        port="oldport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


async def _wait_status(app: app_module.Tg500edApp, needle: str) -> str:
    for _ in range(60):
        status = str(app.query_one("#status").render())
        if needle in status:
            return status
        await asyncio.sleep(0.1)
    return str(app.query_one("#status").render())


@pytest.mark.asyncio
async def test_scan_finds_a_unit_and_remembers_the_stable_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app = _app(monkeypatch, tmp_path)
    monkeypatch.setattr(app_module, "bidirectional_ports", lambda: ["Fake port 0:1"])
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("ctrl+s")
        status = await _wait_status(app, "online (Fake port)")
        assert "online (Fake port)" in status
        assert app.port == "Fake port"
        for _ in range(50):
            if len(ScanDevice.instances) >= 2:
                break
            await asyncio.sleep(0.1)
        assert len(ScanDevice.instances) >= 2


@pytest.mark.asyncio
async def test_scan_reports_no_answer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    app = _app(monkeypatch, tmp_path)
    monkeypatch.setattr(app_module, "bidirectional_ports", lambda: [])
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("ctrl+s")
        status = await _wait_status(app, "no TG500 answered")
        assert "no TG500 answered" in status
        assert app.port == "oldport"


@pytest.mark.asyncio
async def test_scan_is_inert_in_demo() -> None:
    app = app_module.Tg500edApp(demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "demo mode: no ports to scan" in str(app.query_one("#status").render())
