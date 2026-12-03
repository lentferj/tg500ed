# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""CLI ``init`` command: documented initial records."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages
from tg500ed import cli


class FakeTransport:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


def record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeDevice:
    def __init__(self) -> None:
        self.profile = __import__("tg500.banks", fromlist=["TG500"]).TG500
        self.device_number = 9
        self.transport = FakeTransport()
        self.gate: Any = None
        self.writes: list[dumps.Record] = []

    @property
    def closed(self) -> bool:
        return self.transport.closed

    def detect(self) -> Any:
        return self.profile

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        return record(fmt, mt, mn, f"Slot{mn:03d}")

    def write_record(self, sent: dumps.Record) -> None:
        assert self.gate is not None
        assert getattr(self.gate, "armed", False)
        self.writes.append(sent)

    def read_back(self, sent: dumps.Record) -> dumps.Record:
        return sent


def fake_connect(monkeypatch: pytest.MonkeyPatch, device: FakeDevice) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: device)


def test_init_refuses_setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    code = cli.main(["--port", "Fake", "--allow-write", "--yes", "init", "setup", "0"])
    assert code == 2
    assert "no documented initial" in capsys.readouterr().err


def test_init_voice_writes_initial_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    safety = tmp_path / "safety"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "init",
            "int1-voices",
            "0",
            "--safety",
            str(safety),
        ]
    )
    assert code == 0
    assert len(device.writes) == 1
    assert device.writes[0].name == "Init Vce"
    assert device.closed
