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

"""Reading, dumping, backup and restore: the files, and what protects them.

Every record is synthetic and every backup is written to a temporary
directory. The unit is a fake that records which addresses were read and
which records were written, and refuses a write unless the gate is armed.
No MIDI port is opened.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from tg500 import backup, banks, dumps, g01, importplan, messages
from tg500.bridge import Bridge, DeviceError, DumpChecksumError, ReadBackMismatch
from tg500ed import cli

# --- synthetic records and a fake unit ---------------------------------------


def record(fmt: str, mt: int, mn: int, name: str) -> dumps.Record:
    """One real bulk record carrying an invented name at its real width."""
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray(width)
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
        bad = record(fmt, mt, mn, f"Slot{mn:03d}")
        if self.bad_checksum == (fmt, mt, mn):
            raise DumpChecksumError(
                "stored checksum does not match", replace(bad, checksum_ok=False)
            )
        return bad

    def write_record(self, sent: dumps.Record) -> None:
        assert self.gate is not None
        assert getattr(self.gate, "armed", False)
        self.writes.append(sent)

    def read_back(self, sent: dumps.Record) -> dumps.Record:
        if self.mismatch:
            received = record(sent.fmt, sent.mt, sent.mn, "Broken")
            raise ReadBackMismatch("sent and received differ", sent, received)
        return sent


def fake_connect(monkeypatch: pytest.MonkeyPatch, device: FakeDevice) -> None:
    monkeypatch.setattr(cli, "_connect", lambda args: device)


def g01_image(path: Path) -> Path:
    """A synthetic SY85ALL container with every bank named."""
    data = bytearray(0x11000)
    data[: len(g01.ALL_SIGNATURE)] = g01.ALL_SIGNATURE
    for key, start in g01.BANK_STARTS.items():
        for index in range(g01.COUNT):
            base = start + index * g01.record_size(key)
            name = f"{key[:2].upper()}{index:02d}Test".encode()[:8]
            data[base + g01.NAME_OFFSET : base + g01.NAME_OFFSET + 8] = name.ljust(8)
    path.write_bytes(bytes(data))
    return path


def expected_calls() -> list[tuple[str, int, int]]:
    """The addresses the default backup set reads."""
    return [
        (target.fmt, target.mt, target.mn)
        for target in backup.default_targets(banks.TG500)
    ]


# --- read and dump -----------------------------------------------------------


def test_read_one_voice_writes_one_frame(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "voice.syx"

    assert (
        cli.main(["--port", "Fake", "read", "voice", "--slot", "0", "-o", str(output)])
        == 0
    )

    assert device.reads == [(dumps.FMT_VOICE, 0, 0)]
    parsed = dumps.records_from_bytes(output.read_bytes())
    assert [record.name for record in parsed] == ["Slot000"]
    assert "wrote 1 record(s)" in capsys.readouterr().out
    assert device.closed


def test_read_a_whole_bank(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "voices.syx"

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "read",
                "voice",
                "--bank",
                "int1-voices",
                "-o",
                str(output),
            ]
        )
        == 0
    )

    assert len(device.reads) == 63
    assert len(dumps.records_from_bytes(output.read_bytes())) == 63


def test_dump_is_the_same_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "multi.syx"

    assert (
        cli.main(["--port", "Fake", "dump", "multi", "--slot", "15", "-o", str(output)])
        == 0
    )

    assert device.reads == [(dumps.FMT_MULTI, 0, 15)]
    assert len(dumps.records_from_bytes(output.read_bytes())) == 1


def test_read_all_is_the_backup_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "all.syx"

    assert cli.main(["--port", "Fake", "read", "all", "-o", str(output)]) == 0

    assert device.reads == expected_calls()
    assert len(device.reads) == 213
    assert len(dumps.records_from_bytes(output.read_bytes())) == 213


def test_read_setup_reads_its_one_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "setup.syx"

    assert cli.main(["--port", "Fake", "read", "setup", "-o", str(output)]) == 0

    assert device.reads == [(dumps.FMT_SETUP, 0, 0)]


def test_read_follows_the_sy85_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    device = FakeDevice(profile=banks.SY85)
    fake_connect(monkeypatch, device)
    output = tmp_path / "sy85.syx"

    assert (
        cli.main(
            [
                "--profile",
                "sy85",
                "--port",
                "Fake",
                "read",
                "voice",
                "--bank",
                "int3-voices",
                "--slot",
                "0",
                "-o",
                str(output),
            ]
        )
        == 0
    )

    assert device.reads == [(dumps.FMT_VOICE, 6, 0)]


def test_read_refuses_a_rom_bank(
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
            "read",
            "voice",
            "--bank",
            "pre1-voices",
            "-o",
            str(tmp_path / "rom.syx"),
        ]
    )

    assert code == 2
    assert "after a bank select" in capsys.readouterr().err
    assert device.reads == []
    assert device.closed


def test_read_refuses_a_bank_of_another_kind(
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
            "read",
            "voice",
            "--bank",
            "multi",
            "-o",
            str(tmp_path / "wrong.syx"),
        ]
    )

    assert code == 2
    assert "holds multi, not voice" in capsys.readouterr().err
    assert device.reads == []


def test_read_refuses_a_slot_outside_the_bank(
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
            "read",
            "voice",
            "--slot",
            "63",
            "-o",
            str(tmp_path / "slot.syx"),
        ]
    )

    assert code == 2
    assert "outside 0..62" in capsys.readouterr().err
    assert device.reads == []


def test_read_refuses_an_existing_file_before_reading(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "exists.syx"
    output.write_bytes(b"old")

    code = cli.main(
        ["--port", "Fake", "read", "voice", "--slot", "0", "-o", str(output)]
    )

    assert code == 2
    assert "already exists; pass --force" in capsys.readouterr().err
    assert device.reads == []


def test_read_force_overwrites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    output = tmp_path / "exists.syx"
    output.write_bytes(b"old")

    assert (
        cli.main(
            [
                "--port",
                "Fake",
                "read",
                "voice",
                "--slot",
                "0",
                "-o",
                str(output),
                "--force",
            ]
        )
        == 0
    )

    assert len(dumps.records_from_bytes(output.read_bytes())) == 1


def test_read_reports_a_device_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice(fail_read=(dumps.FMT_VOICE, 0, 0))
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "read",
            "voice",
            "--slot",
            "0",
            "-o",
            str(tmp_path / "fail.syx"),
        ]
    )

    assert code == 1
    assert "no reply" in capsys.readouterr().err
    assert device.closed


def test_read_all_is_refused_for_the_sy85(
    tmp_path: Path,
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
            "read",
            "all",
            "-o",
            str(tmp_path / "all.syx"),
        ]
    )

    assert code == 2
    assert "TG500 profile only" in capsys.readouterr().err
    assert device.reads == []


def test_read_refuses_an_absent_bank(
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
            "read",
            "voice",
            "--bank",
            "card1-voices",
            "-o",
            str(tmp_path / "card.syx"),
        ]
    )

    assert code == 2
    assert "is not present" in capsys.readouterr().err
    assert device.reads == []


# --- syx, the offline file reader -------------------------------------------


def test_syx_reads_a_stream(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "two.syx"
    frames = [
        record(dumps.FMT_VOICE, 0, 0, "First").raw,
        record(dumps.FMT_MULTI, 0, 2, "Second").raw,
    ]
    path.write_bytes(b"".join(frames))

    assert cli.main(["syx", str(path)]) == 0

    out = capsys.readouterr().out
    assert "syx, 2 record(s)" in out
    assert "First" in out
    assert "Second" in out
    assert "0065MU" in out


def test_syx_reads_a_bare_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "bare.bin"
    path.write_bytes(record(dumps.FMT_PERF, 0, 0, "Bare").data)

    assert cli.main(["syx", str(path)]) == 0

    out = capsys.readouterr().out
    assert "raw, 1 record(s)" in out
    assert "Bare" in out
    assert "0065PF" in out


def test_syx_reports_an_unreadable_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "empty.syx"
    path.write_bytes(b"")

    def must_not_connect(args: object) -> None:
        raise AssertionError("syx opened a port")

    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["syx", str(path)]) == 1

    assert "is empty" in capsys.readouterr().err


# --- backup ------------------------------------------------------------------


def test_backup_all_writes_a_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    directory = tmp_path / "backup"

    assert cli.main(["--port", "Fake", "backup", "all", str(directory)]) == 0

    manifest = backup.read_manifest(directory)
    assert len(manifest.records) == 213
    assert manifest.profile == "tg500"
    assert device.reads == expected_calls()
    assert "backed up 213 record(s)" in capsys.readouterr().out
    assert device.closed


def test_backup_all_defaults_to_a_stamped_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    monkeypatch.chdir(tmp_path)

    assert cli.main(["--port", "Fake", "backup", "all"]) == 0

    created = list((tmp_path / "backups").iterdir())
    assert len(created) == 1
    manifest = backup.read_manifest(created[0])
    assert len(manifest.records) == 213
    assert created[0].name in capsys.readouterr().out
    assert device.closed


def test_backup_all_reports_a_bad_checksum_but_keeps_the_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad = (dumps.FMT_VOICE, 0, 0)
    device = FakeDevice(bad_checksum=bad)
    fake_connect(monkeypatch, device)
    directory = tmp_path / "backup"

    assert cli.main(["--port", "Fake", "backup", "all", str(directory)]) == 1

    manifest = backup.read_manifest(directory)
    assert len(manifest.records) == 213
    assert [entry.label for entry in manifest.records if not entry.checksum_ok]
    assert "failed their checksum" in capsys.readouterr().err
    assert device.closed


def test_backup_all_refuses_a_non_empty_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    directory = tmp_path / "backup"
    directory.mkdir()
    (directory / "keep.txt").write_text("not mine", encoding="utf-8")

    assert cli.main(["--port", "Fake", "backup", "all", str(directory)]) == 1

    assert "not empty" in capsys.readouterr().err
    assert device.reads == []
    assert device.closed


def test_backup_list_needs_no_unit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    directory = tmp_path / "backup"
    backup.backup_all(cast(Bridge, FakeDevice()), directory)

    def must_not_connect(args: object) -> None:
        raise AssertionError("backup list opened a port")

    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["backup", "list", str(directory)]) == 0

    out = capsys.readouterr().out
    assert "213 record(s)" in out
    assert "profile tg500" in out
    assert "int1-performances" in out


def test_backup_list_reports_a_missing_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["backup", "list", str(tmp_path / "absent")]) == 1

    assert "no backup manifest" in capsys.readouterr().err


# --- restore -----------------------------------------------------------------


def _make_backup(directory: Path) -> FakeDevice:
    device = FakeDevice()
    backup.backup_all(cast(Bridge, device), directory)
    device.reads.clear()
    return device


def test_restore_needs_both_gate_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    directory = tmp_path / "backup"
    _make_backup(directory)

    def must_not_connect(args: object) -> None:
        raise AssertionError("restore opened a port without its flags")

    monkeypatch.setattr(cli, "_connect", must_not_connect)

    assert cli.main(["restore", str(directory)]) == 2
    assert "pass --allow-write" in capsys.readouterr().err

    assert cli.main(["--allow-write", "restore", str(directory)]) == 2
    assert "pass --yes" in capsys.readouterr().err


def test_restore_writes_and_keeps_a_safety_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    directory = tmp_path / "backup"
    _make_backup(directory)
    safety = tmp_path / "safety"
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "restore",
            str(directory),
            "--safety",
            str(safety),
        ]
    )

    assert code == 0
    assert len(device.writes) == 213
    assert len(backup.read_manifest(safety).records) == 213
    out = capsys.readouterr().out
    assert "about to restore 213 record(s)" in out
    assert "restored 213 record(s)" in out
    assert str(safety) in out
    assert device.closed


def test_restore_reports_a_read_back_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    directory = tmp_path / "backup"
    _make_backup(directory)
    device = FakeDevice(mismatch=True)
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "restore",
            str(directory),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "read-back mismatch" in capsys.readouterr().err
    assert len(device.writes) == 213
    assert device.closed


def test_restore_reports_a_missing_manifest(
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
            "restore",
            str(tmp_path / "absent"),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "no backup manifest" in capsys.readouterr().err
    assert device.writes == []
    assert device.closed


def test_restore_refuses_a_file_that_does_not_match_the_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    directory = tmp_path / "backup"
    _make_backup(directory)
    manifest = backup.read_manifest(directory)
    victim = directory / manifest.records[0].file
    victim.write_bytes(victim.read_bytes() + b"tampered")
    device = FakeDevice()
    fake_connect(monkeypatch, device)

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "restore",
            str(directory),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "SHA-256 does not match" in capsys.readouterr().err
    assert device.writes == []
    assert device.closed


def test_restore_cannot_make_a_safety_backup_for_the_sy85(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    directory = tmp_path / "backup"
    _make_backup(directory)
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
            "restore",
            str(directory),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 1
    assert "TG500 profile only" in capsys.readouterr().err
    assert device.writes == []
    assert device.closed


# --- G01 import --------------------------------------------------------------


def test_import_g01_voice_bank_plan_needs_no_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    source = g01_image(tmp_path / "set.G01")

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "import",
            str(source),
            "--to",
            "int1-voices",
            "--source-bank",
            "voice1",
            "--plan",
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "VO00Test" in out
    assert "int1-voices 000" in out
    assert device.writes == []


def test_import_g01_voice_bank_writes_the_whole_bank(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    source = g01_image(tmp_path / "set.G01")

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "import",
            str(source),
            "--to",
            "int1-voices",
            "--source-bank",
            "voice1",
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 0
    assert len(device.writes) == 63
    assert {record.fmt for record in device.writes} == {dumps.FMT_VOICE}
    assert [record.mn for record in device.writes] == list(range(63))


def test_import_g01_append_uses_free_slots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = FakeDevice()
    fake_connect(monkeypatch, device)
    source = g01_image(tmp_path / "set.G01")
    destination = importplan.Destination.from_profile(
        banks.TG500,
        {"int1-voices": {0: record(dumps.FMT_VOICE, 0, 0, "Busy").data}},
    )
    monkeypatch.setattr(
        cli,
        "_destination_snapshot",
        lambda _device, _profile: destination,
    )

    code = cli.main(
        [
            "--port",
            "Fake",
            "--allow-write",
            "--yes",
            "import",
            str(source),
            "--to",
            "int1-voices",
            "--source-bank",
            "voice1",
            "--append",
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 0
    assert len(device.writes) == 62
    assert [record.mn for record in device.writes] == list(range(1, 63))
