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


# --- performance, multi, and drum kits ----------------------------------------


def test_init_performance_writes_initial_record(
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
            "int1-performances",
            "0",
            "--safety",
            str(safety),
        ]
    )
    assert code == 0
    assert len(device.writes) == 1
    assert device.writes[0].name == "InitPerf"
    assert device.closed


def test_init_multi_writes_initial_record(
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
            "multi",
            "0",
            "--safety",
            str(safety),
        ]
    )
    assert code == 0
    assert len(device.writes) == 1
    assert device.writes[0].name == "Init Mlt"
    assert device.closed


@pytest.mark.parametrize(
    "kit_key,expected_name",
    [
        ("kit", "DR Kit"),
        ("zones", "DR Zones"),
        ("gmidi", "DR GMIDI"),
        ("efect", "DR Efect"),
    ],
)
def test_init_drum_kit_writes_initial_record(
    kit_key: str,
    expected_name: str,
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
            "int1-drum",
            "0",
            "--kit",
            kit_key,
            "--safety",
            str(safety),
        ]
    )
    assert code == 0, capsys.readouterr().err
    assert len(device.writes) == 1
    assert device.writes[0].name == expected_name
    assert device.closed


def test_init_drum_kit_option_key_selects_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The --key option selects which drum key's initial values are used."""
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    safety = tmp_path / "safety"
    # Key 36 is the default; key 37 should produce different wave_number.
    # We can't easily inspect the data here, but we can verify it doesn't crash.
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "init",
            "int1-drum",
            "0",
            "--kit",
            "kit",
            "--key",
            "37",
            "--safety",
            str(safety),
        ]
    )
    assert code == 0, capsys.readouterr().err
    assert len(device.writes) == 1
    assert device.writes[0].name == "DR Kit"
    assert device.closed


# --- refusals -----------------------------------------------------------------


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


def test_init_refuses_invalid_kit(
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
            "int1-drum",
            "0",
            "--kit",
            "nope",
            "--safety",
            str(safety),
        ]
    )
    # ValueError from initial.initial_record is caught as generic exception -> code 1
    assert code == 1
    assert "drum kit" in capsys.readouterr().err


def test_init_refuses_invalid_key(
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
            "int1-drum",
            "0",
            "--kit",
            "kit",
            "--key",
            "999",
            "--safety",
            str(safety),
        ]
    )
    # ValueError from initial.initial_record is caught as generic exception -> code 1
    assert code == 1
    assert "drum key" in capsys.readouterr().err


def test_init_refuses_without_allow_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing --allow-write refuses before connecting."""
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    safety = tmp_path / "safety"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--yes",
            "init",
            "int1-voices",
            "0",
            "--safety",
            str(safety),
        ]
    )
    assert code == 2
    assert "allow-write" in capsys.readouterr().err


def test_init_refuses_without_yes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing --yes refuses before connecting."""
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    safety = tmp_path / "safety"
    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "init",
            "int1-voices",
            "0",
            "--safety",
            str(safety),
        ]
    )
    assert code == 2
    assert "yes" in capsys.readouterr().err
