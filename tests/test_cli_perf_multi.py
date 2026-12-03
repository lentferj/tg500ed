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

"""Performance, multi and setup editing: grouped stored records and writes.

Every record is synthetic and every backup is written to a temporary
directory.  The unit is a fake that records the addresses it read and the
records it wrote, and refuses a write unless the gate is armed.  No MIDI
port is opened.

The fake fills every bound field with a valid middle value first: several
performance, multi and setup fields use offset schemes whose wire value
zero decodes outside its own range.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from tg500 import backup, banks, dumps, messages, model, params
from tg500.bridge import DeviceError, DumpChecksumError, ReadBackMismatch
from tg500ed import cli

# --- synthetic records and a fake unit ---------------------------------------

SETUP_BINDINGS = model.bind_table(params.SETUP)


def _fill(buf: bytearray, table: model.BindingTable) -> None:
    """Give every bound field a valid middle value."""
    for binding in table:
        low, high = model.scheme_range(binding.encoding, binding.param.bits)
        binding.set(buf, (low + high) // 2)


def _groups(fmt: str) -> tuple[model.BindingTable, ...]:
    if fmt == dumps.FMT_PERF:
        return tuple(model.PERF_BINDINGS.values())
    if fmt == dumps.FMT_MULTI:
        return tuple(model.MULTI_BINDINGS.values())
    if fmt == dumps.FMT_SETUP:
        return (SETUP_BINDINGS,)
    return ()


def record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    """One real bulk record with valid fields and an invented name."""
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
    for table in _groups(fmt):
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
    """A Bridge stand-in for reads, gated writes and read-back."""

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
        self.mismatch = mismatch
        self.fail_read = fail_read
        self.bad_checksum = bad_checksum

    @property
    def closed(self) -> bool:
        return self.transport.closed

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


#: Multi part 1 carries a plain 0..127 volume field.
MULTI_PART = 1
MULTI_KEY = "inst_volume"
MULTI_VALUE = 100

#: Performance layer 1 carries the matching layer volume.
PERF_LAYER = 1
PERF_KEY = "layer_volume"
PERF_VALUE = 100

#: Setup has one record and one common group.
SETUP_KEY = "effect_switch"
SETUP_VALUE = 1


# --- multi -------------------------------------------------------------------


def test_multi_shows_the_common_block_by_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "multi", "multi", "0"]) == 0

    out = capsys.readouterr().out
    assert "Multi 000: Slot000 (common)" in out
    assert "effect_mode" in out
    assert device.reads == [(dumps.FMT_MULTI, 0, 0)]
    assert device.closed


def test_multi_shows_one_part(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "multi",
            "multi",
            "0",
            "--part",
            str(MULTI_PART),
            "--param",
            MULTI_KEY,
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "(part 1)" in out
    assert MULTI_KEY in out
    assert "effect_mode" not in out
    assert device.reads == [(dumps.FMT_MULTI, 0, 0)]


def test_multi_part_zero_is_explicit(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "multi", "multi", "0", "--part", "0"]) == 0

    assert "(part 0)" in capsys.readouterr().out


def test_multi_refuses_an_invalid_part_before_reading(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "multi", "multi", "0", "--part", "17"]) == 2

    assert "multi part must be one of" in capsys.readouterr().err
    assert device.reads == []


def test_multi_refuses_a_wrong_kind_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "multi", "int1-voices", "0"]) == 2

    assert "holds voice, not multi" in capsys.readouterr().err
    assert device.reads == []


def test_multi_refuses_a_slot_outside_the_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "multi", "multi", "16"]) == 2

    assert "outside 0..15" in capsys.readouterr().err
    assert device.reads == []


# --- set-multi ---------------------------------------------------------------


def test_set_multi_takes_a_safety_backup_and_writes(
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
            "set-multi",
            "multi",
            "0",
            "--part",
            str(MULTI_PART),
            MULTI_KEY,
            str(MULTI_VALUE),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(backup.read_manifest(safety).records) == 213
    assert len(device.writes) == 1
    written = device.writes[0]
    assert written.fmt == dumps.FMT_MULTI
    assert written.mt == 0
    assert written.mn == 0
    assert model.MULTI_BINDINGS[MULTI_PART].get(written.data, MULTI_KEY) == MULTI_VALUE
    out = capsys.readouterr().out
    assert "about to set Multi 000 part 1 inst_volume" in out
    assert "from 63 to 100" in out
    assert f"safety backup at {safety}" in out
    assert device.gate is not None
    assert getattr(device.gate, "armed", False)
    assert device.closed


def test_set_multi_writes_the_common_block_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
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
                "set-multi",
                "multi",
                "0",
                "effect1_type",
                "10",
                "--safety",
                str(tmp_path / "safety"),
            ]
        )
        == 0
    )

    assert "about to set Multi 000 common effect1_type" in capsys.readouterr().out
    assert model.MULTI_BINDINGS[0].get(device.writes[0].data, "effect1_type") == 10


def test_set_multi_needs_both_gate_flags_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["set-multi", "multi", "0", MULTI_KEY, str(MULTI_VALUE)]) == 2
    assert "pass --allow-write" in capsys.readouterr().err

    assert (
        cli.main(
            [
                "--allow-write",
                "set-multi",
                "multi",
                "0",
                MULTI_KEY,
                str(MULTI_VALUE),
            ]
        )
        == 2
    )
    assert "pass --yes" in capsys.readouterr().err


def test_set_multi_refuses_an_invalid_part_before_reading(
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
            "set-multi",
            "multi",
            "0",
            "--part",
            "17",
            MULTI_KEY,
            "1",
        ]
    )

    assert code == 2
    assert "multi part must be one of" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_multi_refuses_an_invalid_value_without_a_backup(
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
            "set-multi",
            "multi",
            "0",
            "--part",
            str(MULTI_PART),
            MULTI_KEY,
            "128",
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "raw value must be 0..127" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()
    assert device.reads == [(dumps.FMT_MULTI, 0, 0)]


def test_set_multi_refuses_an_unknown_parameter_before_reading(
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
            "set-multi",
            "multi",
            "0",
            "--part",
            str(MULTI_PART),
            "nope",
            "1",
        ]
    )

    assert code == 2
    assert "unknown binding key" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_multi_reports_a_read_back_mismatch(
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
            "set-multi",
            "multi",
            "0",
            "--part",
            str(MULTI_PART),
            MULTI_KEY,
            str(MULTI_VALUE),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "read-back data differs" in capsys.readouterr().err
    assert len(device.writes) == 1
    assert device.closed


# --- performance -------------------------------------------------------------


def test_perf_shows_the_common_block_by_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "perf", "int1-performances", "0"]) == 0

    out = capsys.readouterr().out
    assert "Int1 performances 000: Slot000 (common)" in out
    assert "effect_mode" in out
    assert device.reads == [(dumps.FMT_PERF, 0, 0)]
    assert device.closed


def test_perf_shows_one_layer(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "perf",
            "int1-performances",
            "0",
            "--layer",
            str(PERF_LAYER),
            "--param",
            PERF_KEY,
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "(layer 1)" in out
    assert PERF_KEY in out
    assert "effect_mode" not in out


def test_perf_refuses_an_invalid_layer_before_reading(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        ["--port", "Fake", "perf", "int1-performances", "0", "--layer", "5"]
    )

    assert code == 2
    assert "performance layer must be one of" in capsys.readouterr().err
    assert device.reads == []


def test_perf_refuses_a_wrong_kind_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "perf", "multi", "0"]) == 2

    assert "holds multi, not performance" in capsys.readouterr().err
    assert device.reads == []


def test_perf_refuses_a_slot_outside_the_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "perf", "int1-performances", "64"]) == 2

    assert "outside 0..63" in capsys.readouterr().err
    assert device.reads == []


# --- set-perf ----------------------------------------------------------------


def test_set_perf_takes_a_safety_backup_and_writes(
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
            "set-perf",
            "int1-performances",
            "0",
            "--layer",
            str(PERF_LAYER),
            PERF_KEY,
            str(PERF_VALUE),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(backup.read_manifest(safety).records) == 213
    assert len(device.writes) == 1
    written = device.writes[0]
    assert written.fmt == dumps.FMT_PERF
    assert written.mt == 0
    assert written.mn == 0
    assert model.PERF_BINDINGS[PERF_LAYER].get(written.data, PERF_KEY) == PERF_VALUE
    out = capsys.readouterr().out
    assert "about to set Int1 performances 000 layer 1 layer_volume" in out
    assert f"safety backup at {safety}" in out
    assert device.closed


def test_set_perf_writes_the_common_block_by_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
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
                "set-perf",
                "int1-performances",
                "0",
                "effect1_type",
                "10",
                "--safety",
                str(tmp_path / "safety"),
            ]
        )
        == 0
    )

    assert (
        "about to set Int1 performances 000 common effect1_type"
        in capsys.readouterr().out
    )
    assert model.PERF_BINDINGS[0].get(device.writes[0].data, "effect1_type") == 10


def test_set_perf_needs_both_gate_flags_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert (
        cli.main(["set-perf", "int1-performances", "0", PERF_KEY, str(PERF_VALUE)]) == 2
    )
    assert "pass --allow-write" in capsys.readouterr().err

    assert (
        cli.main(
            [
                "--allow-write",
                "set-perf",
                "int1-performances",
                "0",
                PERF_KEY,
                str(PERF_VALUE),
            ]
        )
        == 2
    )
    assert "pass --yes" in capsys.readouterr().err


def test_set_perf_refuses_an_invalid_layer_before_reading(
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
            "set-perf",
            "int1-performances",
            "0",
            "--layer",
            "5",
            PERF_KEY,
            "1",
        ]
    )

    assert code == 2
    assert "performance layer must be one of" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_perf_reports_a_device_error(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(fail_read=(dumps.FMT_PERF, 0, 0))
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "set-perf",
            "int1-performances",
            "0",
            "--layer",
            str(PERF_LAYER),
            PERF_KEY,
            str(PERF_VALUE),
        ]
    )

    assert code == 1
    assert "no reply" in capsys.readouterr().err
    assert device.writes == []
    assert device.closed


# --- setup -------------------------------------------------------------------


def test_setup_shows_the_stored_setup(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "setup", "setup"]) == 0

    out = capsys.readouterr().out
    assert "Setup: Slot000" in out
    assert "effect_switch" in out
    assert device.reads == [(dumps.FMT_SETUP, 0, 0)]
    assert device.closed


def test_setup_filters_by_key(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(["--port", "Fake", "setup", "setup", "--param", SETUP_KEY])

    assert code == 0
    out = capsys.readouterr().out
    assert SETUP_KEY in out
    assert "master_note_shift" not in out


def test_setup_refuses_a_wrong_kind_bank(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "setup", "multi"]) == 2

    assert "holds multi, not setup" in capsys.readouterr().err
    assert device.reads == []


def test_setup_refuses_the_untranscribed_sy85_profile(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(profile=banks.SY85)
    fake_connect(monkeypatch, device)

    code = cli.main(["--profile", "sy85", "--port", "Fake", "setup", "setup"])

    assert code == 2
    assert "not transcribed for the SY85 profile" in capsys.readouterr().err
    assert device.reads == []
    assert device.closed


def test_setup_refuses_an_unknown_parameter(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    assert cli.main(["--port", "Fake", "setup", "setup", "--param", "nope"]) == 2

    assert "unknown binding key" in capsys.readouterr().err
    assert device.reads == [(dumps.FMT_SETUP, 0, 0)]


# --- set-setup ---------------------------------------------------------------


def test_set_setup_takes_a_safety_backup_and_writes(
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
            "set-setup",
            "setup",
            SETUP_KEY,
            str(SETUP_VALUE),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(backup.read_manifest(safety).records) == 213
    assert len(device.writes) == 1
    written = device.writes[0]
    assert written.fmt == dumps.FMT_SETUP
    assert written.mt == 0
    assert written.mn == 0
    assert SETUP_BINDINGS.get(written.data, SETUP_KEY) == SETUP_VALUE
    out = capsys.readouterr().out
    assert "about to set Setup effect_switch" in out
    assert f"safety backup at {safety}" in out
    assert device.closed


def test_set_setup_needs_both_gate_flags_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["set-setup", "setup", SETUP_KEY, str(SETUP_VALUE)]) == 2
    assert "pass --allow-write" in capsys.readouterr().err

    assert (
        cli.main(["--allow-write", "set-setup", "setup", SETUP_KEY, str(SETUP_VALUE)])
        == 2
    )
    assert "pass --yes" in capsys.readouterr().err


def test_set_setup_refuses_an_invalid_value_without_a_backup(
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
            "set-setup",
            "setup",
            SETUP_KEY,
            "128",
            "--safety",
            str(safety),
        ]
    )

    assert code == 2
    assert "raw value must be 0..127" in capsys.readouterr().err
    assert device.writes == []
    assert not safety.exists()


def test_set_setup_refuses_an_unknown_parameter_before_reading(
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
            "set-setup",
            "setup",
            "nope",
            "1",
        ]
    )

    assert code == 2
    assert "unknown binding key" in capsys.readouterr().err
    assert device.reads == []
    assert device.writes == []


def test_set_setup_reports_a_read_back_mismatch(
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
            "set-setup",
            "setup",
            SETUP_KEY,
            str(SETUP_VALUE),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "read-back data differs" in capsys.readouterr().err
    assert len(device.writes) == 1
    assert device.closed
