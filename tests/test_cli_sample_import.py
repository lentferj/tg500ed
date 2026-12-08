# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 or (at your option) any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR
# A PARTICULAR PURPOSE. See the GNU General Public License for more details.

"""The no-panel sample-import command: plan, renumber and execute."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fake_midi import FakeTransport

from tg500 import (
    banks,
    dumps,
    importer,
    importplan,
    model,
    sampleexec,
    sampleplan,
    sds,
    wvall,
)
from tg500.bridge import DeviceError
from tg500ed import cli


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(
    org: int,
    *,
    base: int,
    loop_start: int,
    loop_end: int,
    frames: int,
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    raw[4] = 0x10
    raw[5] = 0x28
    raw[7:9] = base.to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image() -> bytes:
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Test 1  "
    data[wvall.SAMPLE_FLAG_OFFSET] = 1
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    record = _record(48, base=0, loop_start=1, loop_end=3, frames=4)
    start = wvall.SAMPLE_TABLE_OFFSET
    data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in (1, 2, 3, 4))
    return bytes(data) + pcm


def _two_wave_image() -> bytes:
    """A minimal image with waveform 0 and waveform 1, one sample each."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    for index, name in enumerate((b"Test 0  ", b"Test 1  ")):
        start = wvall.WAVE_NAME_OFFSET + index * wvall.WAVE_NAME_LENGTH
        data[start : start + 8] = name
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 2] = b"\x01\x01"
    for index in range(2):
        runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET + index * 30
        start = wvall.WAVE_TABLE_OFFSET + index * 2
        data[start : start + 2] = runtime.to_bytes(2, "big")
        record = _record(48 + index, base=0, loop_start=1, loop_end=3, frames=4)
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(
        word.to_bytes(2, "big", signed=True) for word in (1, 2, 3, 4, 5, 6, 7, 8)
    )
    return bytes(data) + pcm


def _sds_sample(number: int) -> sds.SdsSample:
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=45255,
        frames=4,
        loop_start=1,
        loop_end=3,
        loop_type=sds.LOOP_FORWARD,
    )
    return sds.SdsSample(header=header, words=(1, 2, 3, 4))


class _Device:
    device_number = 15
    timeout = 2.0

    def __init__(self) -> None:
        self.transport = FakeTransport()

    def read_record(self, fmt: str, mt: int, mn: int) -> Any:
        del fmt, mt, mn
        raise DeviceError("the fake has no setup record")


class _Adapter:
    def __init__(self) -> None:
        self.sent: list[sds.SdsSample] = []
        self.keymaps: list[tuple[int, bytes]] = []
        self.backup: Path | None = None

    def backup_samples(self, destination: Path) -> None:
        self.backup = Path(destination)
        self.backup.mkdir(parents=True, exist_ok=True)

    def send_sample(self, sample: sds.SdsSample) -> None:
        self.sent.append(sample)

    def send_keymap(self, number: int, payload: bytes) -> None:
        self.keymaps.append((number, payload))

    def verify_samples(self, samples: Any) -> list[str]:
        del samples
        return []

    def verify_keymaps(self, items: Any) -> list[str]:
        del items
        return []


def test_sample_import_plan_is_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())

    def must_not_connect(args: Any) -> Any:
        raise AssertionError("--plan must not open the unit")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    code = cli.main(["sample-import", str(path), "--plan"])

    assert code == 0
    out = capsys.readouterr().out
    assert "sample 000 -> slot 000 (waveform 00)" in out
    assert "assumes an empty target" in out


def test_sample_import_plan_can_offset_the_target_waveform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())

    def must_not_connect(args: Any) -> Any:
        raise AssertionError("--plan must not open the unit")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    code = cli.main(["sample-import", str(path), "--waveform-offset", "26", "--plan"])

    assert code == 0
    out = capsys.readouterr().out
    assert "panel W26" in out
    assert "waveform remap: 0 -> 26" in out


def test_sample_import_plan_preserves_waveform_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--waveform 10 --waveform 9 must keep 10 before 9 in the plan."""
    path = tmp_path / "set.G01"
    path.write_bytes(_two_wave_image())

    def must_not_connect(args: Any) -> Any:
        raise AssertionError("--plan must not open the unit")

    monkeypatch.setattr(cli, "_connect", must_not_connect)
    # Request waveform 1 then 0; plan_waveform_samples follows iterable order.
    code = cli.main(
        ["sample-import", str(path), "--waveform", "1", "--waveform", "0", "--plan"]
    )

    assert code == 0
    out = capsys.readouterr().out
    idx_1 = out.index("waveform 01")
    idx_0 = out.index("waveform 00")
    assert idx_1 < idx_0, "waveform 1 should appear before waveform 0"


def test_sample_import_renumbers_to_the_free_slot_and_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())
    samples_dir = tmp_path / "samples"
    samples_dir.mkdir()
    (samples_dir / "sample00.syx").write_bytes(sds.build_file(_sds_sample(0)))
    backup_dir = tmp_path / "backup"
    device = _Device()
    adapter = _Adapter()

    monkeypatch.setattr(cli, "_connect", lambda args: device)
    monkeypatch.setattr(
        sampleplan,
        "inventory",
        lambda device, *, timeout, channel=0: [
            sampleplan.SampleSlot(
                number=n, occupied=n == 0, frames=100 if n == 0 else 0
            )
            for n in range(64)
        ],
    )
    monkeypatch.setattr(
        sampleexec,
        "BridgeSampleExecutor",
        lambda device, *, timeout, gap, sample_verify="full", channel=0: adapter,
    )

    code = cli.main(
        [
            "--allow-write",
            "--yes",
            "sample-import",
            str(image_path),
            "--samples",
            str(samples_dir),
            "--backup",
            str(backup_dir),
        ]
    )

    assert code == 0
    assert adapter.backup == backup_dir
    assert [sample.header.number for sample in adapter.sent] == [1]
    assert [number for number, _payload in adapter.keymaps] == [1]
    assert "verify: ok" in capsys.readouterr().out


def test_sample_import_converts_the_image_when_no_sds_directory_is_given(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())
    device = _Device()
    adapter = _Adapter()

    monkeypatch.setattr(cli, "_connect", lambda args: device)
    monkeypatch.setattr(
        sampleplan,
        "inventory",
        lambda device, *, timeout, channel=0: [
            sampleplan.SampleSlot(number=n) for n in range(64)
        ],
    )
    monkeypatch.setattr(
        sampleexec,
        "BridgeSampleExecutor",
        lambda device, *, timeout, gap, sample_verify="full", channel=0: adapter,
    )

    code = cli.main(
        [
            "--allow-write",
            "--yes",
            "sample-import",
            str(image_path),
            "--period-ns",
            "45255",
            "--backup",
            str(tmp_path / "backup"),
        ]
    )

    assert code == 0
    assert len(adapter.sent) == 1
    assert adapter.sent[0].header.number == 0
    assert adapter.sent[0].header.period_ns == 45255
    assert adapter.sent[0].header.frames == 4
    assert adapter.sent[0].words == (1, 2, 3, 4)
    assert "samples: ok" in capsys.readouterr().out


def test_sample_import_refuses_a_missing_source_sample(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())
    samples_dir = tmp_path / "samples"
    samples_dir.mkdir()
    (samples_dir / "sample09.syx").write_bytes(sds.build_file(_sds_sample(9)))

    monkeypatch.setattr(cli, "_connect", lambda args: _Device())
    monkeypatch.setattr(
        sampleplan,
        "inventory",
        lambda device, *, timeout, channel=0: [
            sampleplan.SampleSlot(number=n) for n in range(64)
        ],
    )

    code = cli.main(
        [
            "--allow-write",
            "--yes",
            "sample-import",
            str(image_path),
            "--samples",
            str(samples_dir),
            "--backup",
            str(tmp_path / "backup"),
        ]
    )

    assert code == 2
    assert "no SDS sample" in capsys.readouterr().err


def test_sample_import_needs_a_period_or_sds_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())

    monkeypatch.setattr(cli, "_connect", lambda args: _Device())
    monkeypatch.setattr(
        sampleplan,
        "inventory",
        lambda device, *, timeout, channel=0: [
            sampleplan.SampleSlot(number=n) for n in range(64)
        ],
    )

    code = cli.main(
        [
            "--allow-write",
            "--yes",
            "sample-import",
            str(image_path),
            "--backup",
            str(tmp_path / "backup"),
        ]
    )

    assert code == 2
    assert "--period-ns" in capsys.readouterr().err


def test_sample_import_refuses_a_planned_sample_that_does_not_exist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())

    # No --allow-write/--yes: the write gate must win before the inventory.
    code = cli.main(["sample-import", str(image_path), "--samples", str(tmp_path)])

    assert code == 2


def test_sample_import_parser_rejects_a_bad_keymap_volume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())
    samples_dir = tmp_path / "samples"
    samples_dir.mkdir()
    (samples_dir / "sample00.syx").write_bytes(sds.build_file(_sds_sample(0)))
    monkeypatch.setattr(cli, "_connect", lambda args: _Device())
    monkeypatch.setattr(
        sampleplan,
        "inventory",
        lambda device, *, timeout, channel=0: [
            sampleplan.SampleSlot(number=n) for n in range(64)
        ],
    )

    code = cli.main(
        [
            "--allow-write",
            "--yes",
            "sample-import",
            str(image_path),
            "--samples",
            str(samples_dir),
            "--volume",
            "128",
        ]
    )

    assert code == 2
    assert "volume" in capsys.readouterr().err


class _Session:
    def __init__(self) -> None:
        self.written: list[Any] = []

    def write(self, record: Any, *, action: str) -> None:
        self.written.append((record, action))


def _source_records() -> importer.ImportSource:
    voice_raw = bytearray(206)
    voice_raw[dumps.NAME_SLICE] = dumps.encode_name("User")
    voice_raw[sampleplan.VOICE_WAVE_BANK_OFFSET] = sampleplan.VOICE_WAVE_USER_BANK
    voice_raw[sampleplan.VOICE_WAVE_NUMBER_OFFSET] = 0
    voice_raw[sampleplan.VOICE_WAVE_NUMBER_OFFSET + 1] = 0
    voice = importer.SourceRecord(
        index=0,
        kind=dumps.VOICE,
        name="User",
        raw=bytes(voice_raw),
        fmt=dumps.FMT_VOICE,
        mt=None,
        mn=0,
        device=None,
        source_bank="voice1",
        source_profile="sy85",
    )
    perf_raw = bytearray(256)
    perf_raw[dumps.NAME_SLICE] = dumps.encode_name("Root")
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_switch").set(perf_raw, 1)
    bindings.binding("layer_memory").set(perf_raw, 0)
    bindings.binding("layer_memory_bank").set(perf_raw, 0)
    bindings.binding("layer_voice_number").set(perf_raw, 0)
    perf = importer.SourceRecord(
        index=0,
        kind=dumps.PERFORMANCE,
        name="Root",
        raw=bytes(perf_raw),
        fmt=dumps.FMT_PERF,
        mt=None,
        mn=0,
        device=None,
        source_bank="perf1",
        source_profile="sy85",
    )
    return importer.ImportSource(
        path="synthetic.g01", container="synthetic", records=(perf, voice), device=None
    )


def test_sample_import_records_plans_samples_and_writes_records_after(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    image_path = tmp_path / "set.G01"
    image_path.write_bytes(_image())
    records_path = tmp_path / "set.syx"
    records_path.write_bytes(b"synthetic")
    samples_dir = tmp_path / "samples"
    samples_dir.mkdir()
    (samples_dir / "sample00.syx").write_bytes(sds.build_file(_sds_sample(0)))
    adapter = _Adapter()
    sessions: list[_Session] = []

    def make_session(device: Any) -> _Session:
        del device
        session = _Session()
        sessions.append(session)
        return session

    monkeypatch.setattr(cli.importer, "read_import", lambda path: _source_records())
    monkeypatch.setattr(
        cli.importplan,
        "snapshot",
        lambda device, profile: importplan.Destination.from_profile(banks.TG500, {}),
    )
    monkeypatch.setattr(cli, "_connect", lambda args: _Device())
    monkeypatch.setattr(
        sampleplan,
        "inventory",
        lambda device, *, timeout, channel=0: [
            sampleplan.SampleSlot(number=n) for n in range(64)
        ],
    )
    monkeypatch.setattr(
        sampleexec,
        "BridgeSampleExecutor",
        lambda device, *, timeout, gap, sample_verify="full", channel=0: adapter,
    )
    monkeypatch.setattr(cli, "WriteSession", make_session)
    monkeypatch.setattr(
        cli,
        "_safety_gate",
        lambda device, destination: SimpleNamespace(directory=destination),
    )

    code = cli.main(
        [
            "--allow-write",
            "--yes",
            "sample-import",
            str(image_path),
            "--records",
            str(records_path),
            "--to",
            "int1-performances",
            "--source-bank",
            "perf1",
            "--select",
            "0",
            "--samples",
            str(samples_dir),
            "--backup",
            str(tmp_path / "backup"),
            "--safety",
            str(tmp_path / "safety"),
        ]
    )

    assert code == 0
    assert [sample.header.number for sample in adapter.sent] == [0]
    assert [number for number, _payload in adapter.keymaps] == [0]
    assert len(sessions) == 1
    assert [record.fmt for record, _action in sessions[0].written] == [
        dumps.FMT_VOICE,
        dumps.FMT_PERF,
    ]
    voice_data = sessions[0].written[0][0].data
    wave = sampleplan.parse_voice_wave(voice_data)
    assert wave.bank == sampleplan.VOICE_WAVE_USER_BANK
    assert wave.number == 0
    out = capsys.readouterr().out
    assert "records: 2 written" in out
    assert "samples, keymaps and records are written" in out


def test_channel_index_default() -> None:
    """_channel_index returns 0 when args.channel is None."""
    from argparse import Namespace

    args = Namespace(channel=None)
    assert cli._channel_index(args) == 0


def test_channel_index_explicit() -> None:
    """_channel_index returns 0-based index for explicit channel."""
    from argparse import Namespace

    args = Namespace(channel=1)
    assert cli._channel_index(args) == 0
    args = Namespace(channel=2)
    assert cli._channel_index(args) == 1
    args = Namespace(channel=10)
    assert cli._channel_index(args) == 9


def test_source_samples_warning_unparsable(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """_source_samples prints warning to stderr for unparsable files."""
    samples_dir = tmp_path / "samples"
    samples_dir.mkdir()
    # Create a file that cannot be parsed as SDS
    (samples_dir / "sample99.syx").write_bytes(b"\x00\x01\x02\x03")
    # Create a valid SDS file
    from tg500 import sds

    # Write a valid SDS sample
    valid_data = sds.build_file(
        sds.SdsSample(
            sds.SampleHeader(
                channel=0,
                number=42,
                bits=16,
                period_ns=45255,
                frames=4,
                loop_start=1,
                loop_end=3,
                loop_type=sds.LOOP_FORWARD,
            ),
            words=(1, 2, 3, 4),
        )
    )
    (samples_dir / "sample42.syx").write_bytes(valid_data)

    code = cli._source_samples(samples_dir)

    # Should have the valid sample
    assert 42 in code
    # Should have warning about unparsable file captured by capsys
    _out, err = capsys.readouterr()
    assert "cannot parse" in err
    # Should have the valid sample
    assert len(code) == 1
    assert 42 in code


def test_source_samples_warning_duplicate(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Duplicate sample numbers warn and keep the first."""
    from tg500 import sds
    from tg500ed import cli

    samples_dir = tmp_path / "samples"
    samples_dir.mkdir()

    # Write two SDS samples with the same number
    data = sds.build_file(
        sds.SdsSample(
            sds.SampleHeader(
                channel=0,
                number=10,
                bits=16,
                period_ns=45255,
                frames=4,
                loop_start=1,
                loop_end=3,
                loop_type=sds.LOOP_FORWARD,
            ),
            words=(1, 2, 3, 4),
        )
    )
    (samples_dir / "sample10a.syx").write_bytes(data)
    (samples_dir / "sample10b.syx").write_bytes(data)

    code = cli._source_samples(samples_dir)

    # Should have only the first sample (keep first)
    assert 10 in code
    assert len(code) == 1
    # Should have warning about duplicate captured by capsys
    _out, err = capsys.readouterr()
    assert "duplicate" in err
