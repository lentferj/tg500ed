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

"""Voice and drum editing: bank select, stored parameters and gated writes.

Every record is synthetic and every backup is written to a temporary
directory.  The unit is a fake that records the messages it sent, the
addresses it read and the records it wrote, and refuses a write unless the
gate is armed.  No MIDI port is opened.

A synthetic record is not all zeros: several bindings use offset and
two's-complement schemes whose wire value zero decodes outside its own
range.  The fake fills every bound field with a valid middle value first, so
a full parameter listing is a real read of a well-formed record rather than
a stress test of the decoder.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from tg500 import backup, banks, dumps, messages, model, params
from tg500.bridge import DeviceError, DumpChecksumError, ReadBackMismatch
from tg500.undo import BackupRequired
from tg500ed import cli

# --- synthetic records and a fake unit ---------------------------------------


def _fill(buf: bytearray, table: model.BindingTable) -> None:
    """Give every bound field a valid middle value."""
    for binding in table:
        low, high = model.scheme_range(binding.encoding, binding.param.bits)
        binding.set(buf, (low + high) // 2)


def record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    """One real bulk record with valid fields and an invented name."""
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    if fmt == dumps.FMT_VOICE:
        _fill(data, model.VOICE_BINDINGS)
    elif fmt == dumps.FMT_DRUM:
        for table in model.DRUM_BINDINGS.values():
            _fill(data, table)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return dumps.parse_dump(messages.bulk_dump(0, fmt, mt, mn, bytes(data)))


class FakeTransport:
    """A transport whose only job is to record that it was closed."""

    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeDevice:
    """A Bridge stand-in for sends, reads, gated writes and read-back."""

    def __init__(
        self,
        *,
        profile: banks.Profile = banks.TG500,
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
        good = record(fmt, mt, mn, f"Slot{mn:03d}")
        if self.bad_checksum == (fmt, mt, mn):
            raise DumpChecksumError(
                "stored checksum does not match", replace(good, checksum_ok=False)
            )
        return good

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


#: The voice binding used by most write tests: a plain 0..127 raw field.
VOICE_KEY = "voice_total_level"
VOICE_VALUE = 100

#: The drum binding used by the drum write tests.
DRUM_KEY = 36
DRUM_PARAM = "volume"
DRUM_VALUE = 100


# --- select ------------------------------------------------------------------


def test_select_sends_bank_select_and_program_change(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--yes",
            "--channel",
            "3",
            "select",
            "int1-voices",
            "5",
        ]
    )

    assert code == 0
    assert device.sent == [
        bytes([0xB2, 0, 0]),
        bytes([0xB2, 32, 0]),
        bytes([0xC2, 5]),
    ]
    out = capsys.readouterr().out
    assert "selected int1-voices 005 on channel 3" in out
    assert "CC0 0, CC32 0, program 5" in out
    assert device.closed


def test_select_defaults_to_channel_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(["--port", "Fake", "--yes", "select", "int1-voices", "0"])

    assert code == 0
    assert device.sent == [
        bytes([0xB0, 0, 0]),
        bytes([0xB0, 32, 0]),
        bytes([0xC0, 0]),
    ]
    assert "on channel 1" in capsys.readouterr().out


def test_select_maps_a_drum_bank_to_program_63(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "select", "int1-drum", "0"]) == 0

    assert device.sent == [
        bytes([0xB0, 0, 0]),
        bytes([0xB0, 32, 0]),
        bytes([0xC0, 63]),
    ]
    assert "program 63" in capsys.readouterr().out
    assert device.closed


def test_select_refuses_without_yes_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["--port", "Fake", "select", "int1-voices", "0"]) == 2

    assert "pass --yes" in capsys.readouterr().err


def test_select_refuses_an_unknown_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "select", "bogus", "0"]) == 2

    assert "no bank 'bogus'" in capsys.readouterr().err
    assert device.sent == []
    assert device.closed


def test_select_refuses_an_absent_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "select", "card1-voices", "0"]) == 2

    assert "is not present" in capsys.readouterr().err
    assert device.sent == []


def test_select_refuses_a_bank_without_a_documented_selection(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "select", "setup", "0"]) == 2

    assert "no documented bank-select value" in capsys.readouterr().err
    assert device.sent == []


def test_select_refuses_a_slot_outside_the_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "--yes", "select", "int1-voices", "63"]) == 2

    assert "outside 0..62" in capsys.readouterr().err
    assert device.sent == []


# --- params ------------------------------------------------------------------


def test_params_lists_one_stored_voice(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "params", "int1-voices", "0"]) == 0

    out = capsys.readouterr().out
    assert "Int1 voices 000: Slot000" in out
    assert "voice_total_level" in out
    assert "fine_tune" in out
    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]
    assert device.closed


def test_params_filters_by_key(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        ["--port", "Fake", "params", "int1-voices", "0", "--param", VOICE_KEY]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert VOICE_KEY in out
    assert "fine_tune" not in out
    assert "63" in out


def test_params_filters_by_number(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(["--port", "Fake", "params", "int1-voices", "0", "--param", "85"])

    assert code == 0
    out = capsys.readouterr().out
    assert VOICE_KEY in out
    assert "fine_tune" not in out


def test_params_reads_the_read_only_sy85_profile(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(profile=banks.SY85)
    fake_connect(monkeypatch, device)

    code = cli.main(
        ["--profile", "sy85", "--port", "Fake", "params", "int1-voices", "0"]
    )

    assert code == 0
    assert "Int1 voices 000: Slot000" in capsys.readouterr().out
    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]
    assert device.closed


def test_params_refuses_a_rom_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "params", "pre1-voices", "0"]) == 2

    assert "read only" in capsys.readouterr().err
    assert device.reads == []


def test_params_refuses_an_absent_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "params", "card1-voices", "0"]) == 2

    assert "is not present" in capsys.readouterr().err
    assert device.reads == []


def test_params_refuses_a_wrong_kind_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "params", "multi", "0"]) == 2

    assert "holds multi, not voice" in capsys.readouterr().err
    assert device.reads == []


def test_params_refuses_a_slot_outside_the_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "params", "int1-voices", "63"]) == 2

    assert "outside 0..62" in capsys.readouterr().err
    assert device.reads == []


def test_params_refuses_an_unknown_parameter(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(["--port", "Fake", "params", "int1-voices", "0", "--param", "nope"])

    assert code == 2
    assert "unknown binding key" in capsys.readouterr().err
    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]


def test_params_reports_a_device_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(fail_read=(dumps.FMT_VOICE, 0, 0))
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "params", "int1-voices", "0"]) == 1

    assert "no reply" in capsys.readouterr().err
    assert device.closed


# --- set ---------------------------------------------------------------------


def test_set_needs_both_gate_flags_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert (
        cli.main(
            ["--port", "Fake", "set", "int1-voices", "0", VOICE_KEY, str(VOICE_VALUE)]
        )
        == 2
    )
    assert "pass --allow-write" in capsys.readouterr().err

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "--allow-write",
                "set",
                "int1-voices",
                "0",
                VOICE_KEY,
                str(VOICE_VALUE),
            ]
        )
        == 2
    )
    assert "pass --yes" in capsys.readouterr().err


def test_set_takes_a_safety_backup_and_writes(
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
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            str(VOICE_VALUE),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(backup.read_manifest(safety).records) == 213
    assert len(device.writes) == 1
    assert device.gate is not None
    assert getattr(device.gate, "armed", False)
    out = capsys.readouterr().out
    assert "about to set Int1 voices 000 voice_total_level" in out
    assert "from 63 to 100" in out
    assert (
        "set voice_total_level to 100 on Int1 voices 000; "
        f"safety backup at {safety}" in out
    )
    assert device.closed


def test_set_round_trips_the_new_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "--allow-write",
                "--yes",
                "set",
                "int1-voices",
                "0",
                VOICE_KEY,
                str(VOICE_VALUE),
                "--safety",
                str(tmp_path / "safety"),
            ]
        )
        == 0
    )

    written = device.writes[0]
    assert written.fmt == dumps.FMT_VOICE
    assert written.mt == 0
    assert written.mn == 0
    assert model.VOICE_BINDINGS.get(written.data, VOICE_KEY) == VOICE_VALUE


def test_set_refuses_an_invalid_value_without_a_backup_or_write(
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
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            "128",
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "raw value must be 0..127" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()
    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]


def test_set_refuses_a_value_outside_the_documented_range(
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
            "set",
            "int1-voices",
            "0",
            "effect_mode",
            "3",
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "effect mode: value must be 0..2, got 3" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()
    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]


def test_set_refuses_an_unknown_parameter_before_reading(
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
            "set",
            "int1-voices",
            "0",
            "nope",
            "1",
        ]
    )

    assert code == 2
    assert "unknown binding key" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_refuses_a_rom_bank_before_reading(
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
            "set",
            "pre1-voices",
            "0",
            VOICE_KEY,
            "1",
        ]
    )

    assert code == 2
    assert "read only" in capsys.readouterr().err
    assert device.reads == []


def test_set_refuses_on_the_read_only_sy85_profile(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(profile=banks.SY85)
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--profile",
            "sy85",
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            "1",
        ]
    )

    assert code == 2
    assert "writes are disabled for profile sy85" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_refuses_a_wrong_kind_bank(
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
            "set",
            "multi",
            "0",
            VOICE_KEY,
            "1",
        ]
    )

    assert code == 2
    assert "holds multi, not voice" in capsys.readouterr().err
    assert device.reads == []


def test_set_reports_a_backup_failure_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(bad_checksum=(dumps.FMT_SETUP, 0, 0))
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            "1",
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "failed their checksum" in capsys.readouterr().err
    assert device.writes == []
    assert device.gate is None
    assert device.closed


def test_set_reports_a_read_back_mismatch_after_the_backup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(mismatch=True)
    fake_connect(monkeypatch, device)
    safety = tmp_path / "safety"

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            str(VOICE_VALUE),
            "--safety",
            str(safety),
        ]
    )

    assert code == 1
    assert "read-back data differs" in capsys.readouterr().err
    assert len(device.writes) == 1
    assert len(backup.read_manifest(safety).records) == 213
    assert device.closed


def test_set_uses_the_default_safety_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    monkeypatch.chdir(tmp_path)

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "--allow-write",
                "--yes",
                "set",
                "int1-voices",
                "0",
                VOICE_KEY,
                str(VOICE_VALUE),
            ]
        )
        == 0
    )

    created = list((tmp_path / "backups").iterdir())
    assert len(created) == 1
    assert created[0].name.startswith("pre-edit-")
    assert len(backup.read_manifest(created[0]).records) == 213
    assert created[0].name in capsys.readouterr().out


def test_set_maps_a_gate_failure_to_exit_1(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    def refuse(*args: object) -> None:
        raise BackupRequired("refusing to arm without a backup record")

    monkeypatch.setattr(cli, "_safety_gate", refuse)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            str(VOICE_VALUE),
        ]
    )

    assert code == 1
    assert "refusing to arm" in capsys.readouterr().err
    assert device.writes == []
    assert device.closed


def test_set_reports_a_device_error_reading_the_slot(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(fail_read=(dumps.FMT_VOICE, 0, 0))
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            "1",
        ]
    )

    assert code == 1
    assert "no reply" in capsys.readouterr().err
    assert device.writes == []
    assert device.closed


# --- drum --------------------------------------------------------------------


def test_drum_shows_the_common_block_by_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "drum", "int1-drum"]) == 0

    out = capsys.readouterr().out
    assert "(common)" in out
    assert "effect_mode" in out
    assert device.reads == [(dumps.FMT_DRUM, 0, 63)]
    assert device.closed


def test_drum_shows_one_key_block(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "drum", "int1-drum", "--key", "36"]) == 0

    out = capsys.readouterr().out
    assert "(key 36)" in out
    assert "volume" in out
    assert "fine_tune" in out
    assert device.reads == [(dumps.FMT_DRUM, 0, 63)]


def test_drum_key_zero_is_explicit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "drum", "int1-drum", "--key", "0"]) == 0

    assert "(key 0)" in capsys.readouterr().out
    assert device.reads == [(dumps.FMT_DRUM, 0, 63)]


def test_drum_refuses_an_invalid_key_before_reading(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "drum", "int1-drum", "--key", "35"]) == 2

    assert "drum key must be one of" in capsys.readouterr().err
    assert device.reads == []


def test_drum_refuses_a_wrong_kind_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "drum", "multi"]) == 2

    assert "holds multi, not drum" in capsys.readouterr().err
    assert device.reads == []


# --- set-drum ----------------------------------------------------------------


def test_set_drum_takes_a_safety_backup_and_writes(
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
            "set-drum",
            "int1-drum",
            str(DRUM_KEY),
            DRUM_PARAM,
            str(DRUM_VALUE),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(backup.read_manifest(safety).records) == 213
    assert len(device.writes) == 1
    written = device.writes[0]
    assert written.fmt == dumps.FMT_DRUM
    assert written.mt == 0
    assert written.mn == 63
    assert model.DRUM_BINDINGS[DRUM_KEY].get(written.data, DRUM_PARAM) == DRUM_VALUE
    out = capsys.readouterr().out
    assert "about to set drum key 36 volume" in out
    assert f"safety backup at {safety}" in out
    assert device.closed


def test_set_drum_needs_both_gate_flags_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "set-drum",
                "int1-drum",
                "36",
                DRUM_PARAM,
                "1",
            ]
        )
        == 2
    )
    assert "pass --allow-write" in capsys.readouterr().err

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "--allow-write",
                "set-drum",
                "int1-drum",
                "36",
                DRUM_PARAM,
                "1",
            ]
        )
        == 2
    )
    assert "pass --yes" in capsys.readouterr().err


def test_set_drum_refuses_an_invalid_value_without_a_backup_or_write(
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
            "set-drum",
            "int1-drum",
            "36",
            DRUM_PARAM,
            "256",
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "raw value must be 0..255" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()
    assert device.reads == [(dumps.FMT_DRUM, 0, 63)]


def test_set_drum_refuses_an_invalid_key_before_reading(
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
            "set-drum",
            "int1-drum",
            "35",
            DRUM_PARAM,
            "1",
        ]
    )

    assert code == 2
    assert "drum key must be one of" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_drum_refuses_an_unknown_parameter_before_reading(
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
            "set-drum",
            "int1-drum",
            "36",
            "nope",
            "1",
        ]
    )

    assert code == 2
    assert "unknown binding key" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_drum_refuses_a_wrong_kind_bank(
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
            "set-drum",
            "multi",
            "36",
            DRUM_PARAM,
            "1",
        ]
    )

    assert code == 2
    assert "holds multi, not drum" in capsys.readouterr().err
    assert device.reads == []


def test_set_drum_reports_a_read_back_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(mismatch=True)
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-drum",
            "int1-drum",
            "36",
            DRUM_PARAM,
            str(DRUM_VALUE),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "read-back data differs" in capsys.readouterr().err
    assert len(device.writes) == 1
    assert device.closed


class ProtectOnDevice(FakeDevice):
    """A fake whose setup record reports bulk protect on."""

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        rec = super().read_record(fmt, mt, mn)
        if fmt != dumps.FMT_SETUP:
            return rec
        table = model.bind_table(params.SETUP)
        data = table.set(bytearray(rec.data), "bulk_protect_switch", 1)
        return replace(rec, data=bytes(data))


def _run_mismatch_set(
    device: FakeDevice, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_connect(monkeypatch, device)
    cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set",
            "int1-voices",
            "0",
            VOICE_KEY,
            str(VOICE_VALUE),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )


def test_read_back_mismatch_names_bulk_protect_when_it_is_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _run_mismatch_set(ProtectOnDevice(mismatch=True), tmp_path, monkeypatch)
    err = capsys.readouterr().err
    assert "read-back data differs" in err
    assert "bulk protect is on" in err
    assert "tg500cli protect off" in err


def test_read_back_mismatch_with_protect_off_has_no_hint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _run_mismatch_set(FakeDevice(mismatch=True), tmp_path, monkeypatch)
    err = capsys.readouterr().err
    assert "read-back data differs" in err
    assert "bulk protect" not in err
