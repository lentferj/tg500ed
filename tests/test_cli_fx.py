# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Effects, the PC table and the panel switches.

The effect slot map is synthetic and written to a temporary JSON file, so
these tests never read a measured map or a real unit.  Records are synthetic
and backups go to temporary directories.  The fake records the messages it
sent, the addresses it read and the records it wrote, and refuses a write
unless the gate is armed.  No MIDI port is opened.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from tg500 import backup, banks, dumps, messages, model, params
from tg500.bridge import DeviceError, DumpChecksumError, ReadBackMismatch
from tg500ed import cli

# --- synthetic records and a fake unit ---------------------------------------

SETUP_BINDINGS = model.bind_table(params.SETUP)


def _fill(buf: bytearray, table: model.BindingTable) -> None:
    for binding in table:
        low, high = model.scheme_range(binding.encoding, binding.param.bits)
        binding.set(buf, (low + high) // 2)


def _groups(fmt: str) -> tuple[model.BindingTable, ...]:
    if fmt == dumps.FMT_VOICE:
        return (model.VOICE_BINDINGS,)
    if fmt == dumps.FMT_DRUM:
        return tuple(model.DRUM_BINDINGS.values())
    if fmt == dumps.FMT_PERF:
        return tuple(model.PERF_BINDINGS.values())
    if fmt == dumps.FMT_MULTI:
        return tuple(model.MULTI_BINDINGS.values())
    if fmt == dumps.FMT_SETUP:
        return (SETUP_BINDINGS,)
    return ()


def record(
    fmt: str,
    mt: int,
    mn: int,
    name: str,
    *,
    effect_type: int = 1,
) -> dumps.Record:
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    for table in _groups(fmt):
        _fill(data, table)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    if fmt in (dumps.FMT_VOICE, dumps.FMT_DRUM, dumps.FMT_PERF, dumps.FMT_MULTI):
        data[2] = effect_type
    if fmt == dumps.FMT_SETUP:
        for program in range(128):
            offset = 32 + program * 2
            data[offset] = 0 if program < 64 else 3
            data[offset + 1] = program % 64
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeTransport:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDevice:
    def __init__(
        self,
        *,
        profile: banks.Profile = banks.TG500,
        effect_type: int = 1,
        mismatch: bool = False,
        fail_read: tuple[str, int, int] | None = None,
        bad_checksum: tuple[str, int, int] | None = None,
    ) -> None:
        self.profile = profile
        self.device_number = 9
        self.transport = FakeTransport()
        self.gate: object | None = None
        self.reads: list[tuple[str, int, int]] = []
        self.writes: list[dumps.Record] = []
        self.sent: list[bytes] = []
        self.effect_type = effect_type
        self.mismatch = mismatch
        self.fail_read = fail_read
        self.bad_checksum = bad_checksum

    @property
    def closed(self) -> bool:
        return self.transport.closed

    def send(self, frame: bytes) -> None:
        self.sent.append(frame)

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        self.reads.append((fmt, mt, mn))
        if self.fail_read == (fmt, mt, mn):
            raise DeviceError(f"no reply for {fmt} mt={mt} mn={mn}")
        good = record(fmt, mt, mn, f"Slot{mn:03d}", effect_type=self.effect_type)
        if self.bad_checksum == (fmt, mt, mn):
            raise DumpChecksumError(
                "stored checksum does not match", replace(good, checksum_ok=False)
            )
        return good

    def read_edit_buffer(self, fmt: str) -> dumps.Record:
        return self.read_record(fmt, 127, 0)

    def write_record(self, sent: dumps.Record) -> None:
        assert self.gate is not None
        assert getattr(self.gate, "armed", False)
        self.writes.append(sent)

    def read_back(self, sent: dumps.Record) -> dumps.Record:
        if self.mismatch:
            received = record(sent.fmt, sent.mt, sent.mn, "Broken")
            raise ReadBackMismatch("read-back data differs", sent, received)
        return sent


def fake_connect(monkeypatch: pytest.MonkeyPatch, device: FakeDevice) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: device)


def must_not_connect(args: object) -> None:
    raise AssertionError("the command opened a port before it was allowed to")


def write_map(tmp_path: Path) -> Path:
    path = tmp_path / "effects.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "slots_per_effect": 12,
                "types": {
                    "1": {
                        "name": "Rev. Hall1",
                        "parameters": {
                            "1": {
                                "name": "Rev.Time [s]",
                                "slots": [3],
                                "raw_min": 0,
                                "raw_max": 100,
                            },
                            "2": {
                                "name": "High",
                                "slots": [4],
                                "raw_min": 10,
                                "raw_max": 15,
                            },
                            "3": {"name": "Dffusion", "slots": [5]},
                        },
                    },
                    "2": {
                        "name": "Rev. Hall2",
                        "parameters": {"1": {"slots": [1, 2]}},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return path


#: Effect 1, logical parameter 1, measured physical slot 3, raw value 42.
FX_OFFSET = 10 + (3 - 1) * 2
FX_RAW = 42


# --- fx: offline metadata ----------------------------------------------------


def test_fx_lists_effect_types(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["fx"]) == 0

    out = capsys.readouterr().out
    assert "Rev. Hall1" in out
    assert "Through" in out


def test_fx_shows_one_effect_type(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["fx", "type", "1"]) == 0

    out = capsys.readouterr().out
    assert "effect 1: Rev. Hall1" in out
    assert "Rev.Time [s]" in out
    assert "0.3 ~ 30.0s" in out


def test_fx_refuses_an_unknown_effect_type(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["fx", "type", "99"]) == 2

    assert "unknown effect type" in capsys.readouterr().err


# --- fx: stored records and the edit buffer ---------------------------------


def test_fx_shows_a_stored_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "fx",
            "stored",
            "int1-voices",
            "0",
            "--effect",
            "1",
            "--map",
            str(path),
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "Int1 voices 000 effect 1: 1 Rev. Hall1" in out
    assert "Rev.Time [s]" in out
    assert "High" in out
    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]
    assert device.closed


def test_fx_filters_one_logical_parameter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "fx",
            "stored",
            "int1-voices",
            "0",
            "--map",
            str(path),
            "--param",
            "2",
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "High" in out
    assert "Rev.Time [s]" not in out


def test_fx_refuses_an_unmeasured_logical_parameter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "fx",
            "stored",
            "int1-voices",
            "0",
            "--map",
            str(path),
            "--param",
            "8",
        ]
    )

    assert code == 2
    assert "has no logical parameter 8" in capsys.readouterr().err


def test_fx_refuses_a_bank_without_an_effect_block(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        ["--port", "Fake", "fx", "stored", "setup", "0", "--map", str(path)]
    )

    assert code == 2
    assert "has no effect block" in capsys.readouterr().err
    assert device.reads == []


def test_fx_shows_a_parameter_with_no_measured_slot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unmeasured row is displayed, not refused: only writes refuse."""
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = tmp_path / "effects.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "slots_per_effect": 12,
                "types": {
                    "1": {
                        "name": "Rev. Hall1",
                        "parameters": {"1": {"name": "Rev.Time [s]", "slots": []}},
                    }
                },
            }
        )
    )

    code = cli.main(
        ["--port", "Fake", "fx", "stored", "int1-voices", "0", "--map", str(path)]
    )

    assert code == 0
    captured = capsys.readouterr()
    assert "Rev.Time [s]" in captured.out
    assert "cannot decode" not in captured.err


def test_fx_shows_the_voice_edit_buffer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    assert cli.main(["--port", "Fake", "fx", "edit", "--map", str(path)]) == 0

    assert "edit buffer (voice) effect 1" in capsys.readouterr().out
    assert device.reads == [(dumps.FMT_VOICE, 127, 0)]


def test_fx_edit_accepts_a_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    assert cli.main(["--port", "Fake", "fx", "edit", "perf", "--map", str(path)]) == 0

    assert device.reads == [(dumps.FMT_PERF, 127, 0)]


def test_fx_refuses_a_missing_map(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "fx",
            "stored",
            "int1-voices",
            "0",
            "--map",
            str(tmp_path / "absent.json"),
        ]
    )

    assert code == 2
    assert "no measured effect map" in capsys.readouterr().err
    assert device.reads == []


# --- set-fx ----------------------------------------------------------------


def test_set_fx_writes_the_measured_slot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)
    safety = tmp_path / "safety"

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            str(FX_RAW),
            "--map",
            str(path),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(device.writes) == 1
    written = device.writes[0]
    assert written.fmt == dumps.FMT_VOICE
    assert (
        messages.decode_14bit(written.data[FX_OFFSET], written.data[FX_OFFSET + 1])
        == FX_RAW
    )
    assert len(backup.read_manifest(safety).records) == 213
    out = capsys.readouterr().out
    assert "effect1 parameter1 from 0 to 42" in out
    assert f"safety backup at {safety}" in out
    assert device.closed


def test_set_fx_refuses_out_of_measured_range(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)
    safety = tmp_path / "safety"

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            "101",
            "--map",
            str(path),
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "measured raw range is 0..100" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()


def test_set_fx_refuses_a_value_that_does_not_fit_two_slots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Type 2 parameter 1 has no measured range, so the slot shape bounds it."""
    device = FakeDevice(effect_type=2)
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            "70000",
            "--map",
            str(path),
        ]
    )

    assert code == 2
    assert "does not fit two slots (0..65535)" in capsys.readouterr().err
    assert device.writes == []


def test_set_fx_refuses_a_value_that_does_not_fit_one_slot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Type 1 parameter 3 has no measured range, so the slot shape bounds it."""
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "3",
            "70000",
            "--map",
            str(path),
        ]
    )

    assert code == 2
    assert "does not fit one slot (0..16383)" in capsys.readouterr().err
    assert device.writes == []


def test_set_fx_refuses_a_missing_map_before_reading(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            "1",
            "--map",
            str(tmp_path / "absent.json"),
        ]
    )

    assert code == 2
    assert "no measured effect map" in capsys.readouterr().err
    assert device.reads == []


def test_set_fx_refuses_an_unmeasured_type(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(effect_type=3)
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            "1",
            "--map",
            str(path),
        ]
    )

    assert code == 2
    assert "effect type 3" in capsys.readouterr().err


def test_set_fx_refuses_an_unmeasured_parameter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "8",
            "1",
            "--map",
            str(path),
        ]
    )

    assert code == 2
    assert "has no logical parameter 8" in capsys.readouterr().err


def test_set_fx_writes_a_two_slot_parameter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(effect_type=2)
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            "1",
            "--map",
            str(path),
        ]
    )

    assert code == 0
    written = device.writes[0]
    assert messages.decode_14bit(written.data[10], written.data[11]) == 0
    assert messages.decode_14bit(written.data[12], written.data[13]) == 1
    assert "effect1 parameter1" in capsys.readouterr().out


def test_set_fx_writes_the_edit_buffer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "edit",
            "1",
            "1",
            str(FX_RAW),
            "--map",
            str(path),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 0
    written = device.writes[0]
    assert written.fmt == dumps.FMT_VOICE
    assert (written.mt, written.mn) == (127, 0)
    assert (
        messages.decode_14bit(written.data[FX_OFFSET], written.data[FX_OFFSET + 1])
        == FX_RAW
    )


def test_set_fx_needs_both_gate_flags_before_connecting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)
    path = write_map(tmp_path)

    assert (
        cli.main(
            [
                "set-fx",
                "stored",
                "int1-voices",
                "0",
                "1",
                "1",
                "1",
                "--map",
                str(path),
            ]
        )
        == 2
    )
    assert "pass --allow-write" in capsys.readouterr().err

    assert (
        cli.main(
            [
                "--allow-write",
                "set-fx",
                "stored",
                "int1-voices",
                "0",
                "1",
                "1",
                "1",
                "--map",
                str(path),
            ]
        )
        == 2
    )
    assert "pass --yes" in capsys.readouterr().err


def test_set_fx_reports_a_read_back_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(mismatch=True)
    fake_connect(monkeypatch, device)
    path = write_map(tmp_path)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-fx",
            "stored",
            "int1-voices",
            "0",
            "1",
            "1",
            str(FX_RAW),
            "--map",
            str(path),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "read-back data differs" in capsys.readouterr().err
    assert len(device.writes) == 1
    assert device.closed


# --- PC table ---------------------------------------------------------------


def test_pctable_shows_all_entries(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "pctable"]) == 0

    out = capsys.readouterr().out
    assert "Setup: 128 PC entries" in out
    assert "000" in out
    assert device.reads == [(dumps.FMT_SETUP, 0, 0)]
    assert device.closed


def test_pctable_shows_one_program(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "pctable", "--program", "64"]) == 0

    out = capsys.readouterr().out
    assert "064" in out
    assert "3" in out


def test_pctable_refuses_a_program_outside_the_table(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "pctable", "--program", "128"]) == 2

    assert "program must be 0..127" in capsys.readouterr().err


def test_pctable_refuses_the_sy85_profile(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(profile=banks.SY85)
    fake_connect(monkeypatch, device)

    assert cli.main(["--profile", "sy85", "--port", "Fake", "pctable"]) == 2

    assert "not transcribed for the SY85 profile" in capsys.readouterr().err
    assert device.reads == []


def test_set_pctable_writes_the_setup_tail(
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
            "set-pctable",
            "5",
            "7",
            "9",
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    written = device.writes[0]
    assert written.fmt == dumps.FMT_SETUP
    assert (written.mt, written.mn) == (0, 0)
    offset = 32 + 5 * 2
    assert (written.data[offset], written.data[offset + 1]) == (7, 9)
    assert len(backup.read_manifest(safety).records) == 213
    out = capsys.readouterr().out
    assert "PC 005" in out
    assert "from bank 0, program 5 to bank 7, program 9" in out


def test_set_pctable_refuses_a_bad_bank(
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
            "set-pctable",
            "0",
            "128",
            "0",
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "bank(20) must be 0..127" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()


def test_set_pctable_refuses_a_bad_source_program(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-pctable",
            "0",
            "0",
            "64",
        ]
    )

    assert code == 2
    assert "program must be 0..63" in capsys.readouterr().err


def test_set_pctable_refuses_a_program_outside_the_table(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-pctable",
            "128",
            "0",
            "0",
        ]
    )

    assert code == 2
    assert "program must be 0..127" in capsys.readouterr().err


def test_set_pctable_needs_both_gate_flags_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["set-pctable", "0", "0", "0"]) == 2
    assert "pass --allow-write" in capsys.readouterr().err

    assert cli.main(["--allow-write", "set-pctable", "0", "0", "0"]) == 2
    assert "pass --yes" in capsys.readouterr().err


# --- switch remote ----------------------------------------------------------


def test_switch_presses_a_switch(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "switch", "SW2"]) == 0

    assert device.sent == [messages.switch_remote(1, True)]
    assert "pressed SW2 (EDIT COMPARE)" in capsys.readouterr().out
    assert device.closed


def test_switch_releases_a_switch(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "switch", "0", "--off"]) == 0

    assert device.sent == [messages.switch_remote(0, False)]
    assert "released SW1 (PLAY MODE)" in capsys.readouterr().out


def test_switch_accepts_a_panel_label(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "switch", "ENTER"]) == 0

    assert device.sent == [messages.switch_remote(10, True)]


def test_switch_refuses_without_yes_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["--port", "Fake", "switch", "SW1"]) == 2

    assert "pass --yes" in capsys.readouterr().err


def test_switch_lists_the_panel_switches(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def must_not_connect(args: object) -> None:
        raise AssertionError("switch --list opened a port")

    assert cli.main(["switch", "--list"]) == 0

    out = capsys.readouterr().out
    assert "SW1" in out
    assert "PLAY MODE" in out


def test_switch_refuses_an_unknown_name(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "switch", "NOPE"]) == 2

    assert "switch must be one of" in capsys.readouterr().err
    assert device.sent == []


def test_switch_refuses_a_digit_outside_the_panel(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "switch", "12"]) == 2

    assert "switch must be one of" in capsys.readouterr().err
    assert device.sent == []


def test_switch_without_a_name_is_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "switch"]) == 2

    assert "name a switch or pass --list" in capsys.readouterr().err
