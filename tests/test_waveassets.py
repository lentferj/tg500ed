# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""The content-addressed sample-asset sidecar store."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tg500 import dumps, messages, sds, waveassets, wvall

# Two samples in one waveform: the first PCM words at base 0, the second at
# base 0x100 (a base low byte is shared with the loop field, so it is 0).
_WORDS: tuple[int, ...] = (100, -100, 200, -200) + (0,) * 252 + (300, -300, 400, -400)


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(  # noqa: PLR0913
    org: int,
    *,
    base: int,
    loop_start: int,
    loop_end: int,
    frames: int,
    pitch_offset: int = 0,
) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    pitch = wvall.key_code(org) + 125 + pitch_offset
    raw[4:6] = pitch.to_bytes(2, "big")
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image(
    *,
    name: bytes = b"Test 1  ",
    words: tuple[int, ...] = _WORDS,
    pitch_offset: int = 0,
) -> bytes:
    """A small SY85WVALL image with one waveform holding two samples."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = name
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 2] = b"\x01\x01"
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    records = (
        _record(
            48,
            base=0x000,
            loop_start=1,
            loop_end=3,
            frames=4,
            pitch_offset=pitch_offset,
        ),
        _record(
            72,
            base=0x100,
            loop_start=5,
            loop_end=7,
            frames=4,
            pitch_offset=pitch_offset,
        ),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in words)
    return bytes(data) + pcm


def _voice_payload(*, bank: int = 3, number: int = 0) -> bytes:
    length = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert length is not None
    payload = bytearray(length)
    payload[119] = bank
    payload[120] = (number >> 7) & 0x7F
    payload[121] = number & 0x7F
    return bytes(payload)


def _source(
    path: Path,
    *,
    image: bytes | None = None,
    bank: int = 3,
    number: int = 0,
) -> Path:
    """Write a voice bulk frame, followed by an optional WVALL image."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frame = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, 0, _voice_payload(bank=bank, number=number)
    )
    path.write_bytes(frame + (_image() if image is None else image))
    return path


def _disk1_image() -> bytes:
    """A directory image whose single sample spans into a Disk2 PCM tail."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"TwoDisk "
    data[wvall.SAMPLE_FLAG_OFFSET] = 1
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    record = _record(48, base=0x100, loop_start=1, loop_end=3, frames=4)
    data[wvall.SAMPLE_TABLE_OFFSET : wvall.SAMPLE_TABLE_OFFSET + 30] = record
    data += b"".join(word.to_bytes(2, "big", signed=True) for word in (11, 12))
    return bytes(data)


def _wave_only_disk() -> bytes:
    """Disk2: a compact header followed by PCM, with no waveform directory."""
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    words = [((index * 337) % 24000) - 12000 for index in range(0x0E00)]
    data[wvall.WAVE_DISK_PCM_OFFSET :] = b"".join(
        word.to_bytes(2, "big", signed=True) for word in words
    )
    data[wvall.WAVE_DISK_PCM_OFFSET : wvall.WAVE_DISK_PCM_OFFSET + 4] = b"".join(
        word.to_bytes(2, "big", signed=True) for word in (13, 14)
    )
    return bytes(data)


def _sds_file(
    path: Path, *, number: int, period_ns: int, words: tuple[int, ...]
) -> Path:
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=period_ns,
        frames=len(words),
        loop_start=0,
        loop_end=len(words),
        loop_type=sds.LOOP_FORWARD,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sds.build_file(sds.SdsSample(header=header, words=words)))
    return path


def test_capture_stores_samples_keymaps_and_waveforms(tmp_path: Path) -> None:
    source = _source(tmp_path / "Disk1" / "set.G01")
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source, period_ns=22675)

        assert captured is not None
        assert captured.source_path == str(source)
        assert captured.source_container == "syx"
        assert captured.panel_assignment == "unknown"
        assert [sample.number for sample in captured.samples] == [0, 1]

        first = captured.sample(0)
        assert first is not None
        assert (first.bits, first.period_ns, first.frames) == (16, 22675, 4)
        assert (first.loop_start, first.loop_end, first.loop_type) == (1, 3, 0)
        assert first.pcm == b"".join(
            word.to_bytes(2, "big", signed=True) for word in _WORDS[:4]
        )
        rebuilt = first.to_sds()
        assert rebuilt.header.number == 0
        assert rebuilt.header.frames == 4
        assert rebuilt.words == _WORDS[:4]

        second = captured.sample(1)
        assert second is not None
        assert second.frames == 4
        assert second.pcm == b"".join(
            word.to_bytes(2, "big", signed=True) for word in _WORDS[256:260]
        )
        assert captured.sample(9) is None

        image = wvall.parse(_image())
        expected_keymaps = {
            sample.index: wvall.keymap_payload(sample, volume=0)
            for waveform in image.waveforms
            for sample in waveform.samples
        }
        assert set(captured.keymaps) == {0, 1}
        for number, payload in expected_keymaps.items():
            stored = captured.keymaps[number]
            assert stored.payload == payload
            assert stored.digest == waveassets.keymap_digest(payload)

        assert len(captured.waveforms) == 1
        waveform = captured.waveforms[0]
        assert (waveform.number, waveform.name) == (0, "Test 1")
        assert waveform.samples == (0, 1)
        assert (waveform.from_sample, waveform.to_sample) == (0, 1)


def test_capture_combines_a_sibling_wave_disk(tmp_path: Path) -> None:
    source = _source(tmp_path / "Disk1" / "set.G01", image=_disk1_image())
    disk2 = tmp_path / "Disk2" / "set.G01"
    disk2.parent.mkdir(parents=True)
    disk2.write_bytes(_wave_only_disk())

    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source, period_ns=22675)

    assert captured is not None
    sample = captured.sample(0)
    assert sample is not None
    assert sample.to_sds().words == (11, 12, 13, 14)


def test_capture_is_idempotent_and_dedups_content(tmp_path: Path) -> None:
    first = _source(tmp_path / "one" / "set.G01")
    second = _source(tmp_path / "two" / "set.G01")
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        a = store.capture_source(first, period_ns=22675)
        b = store.capture_source(second, period_ns=22675)

        assert a is not None and b is not None
        assert a.id == b.id
        assert a.set_digest == b.set_digest
        assert b.source_path == str(first)
        assert store.capture_source(first, period_ns=22675) == a

        # A different waveform name is different set content, but its sample
        # and keymap bytes are identical, so only the set is new.
        other = _source(tmp_path / "three" / "set.G01", image=_image(name=b"Other   "))
        c = store.capture_source(other, period_ns=22675)
        assert c is not None
        assert c.id != a.id
        assert c.set_digest != a.set_digest
        assert store.stats() == {
            "samples": 2,
            "keymaps": 2,
            "sets": 2,
            "links": 0,
        }
        assert store.set_by_digest(a.set_digest) == a


def test_record_links_and_reopen(tmp_path: Path) -> None:
    source = _source(tmp_path / "set.G01")
    path = tmp_path / "assets.sqlite"
    store = waveassets.WaveAssetStore(path)
    try:
        captured = store.capture_source(source, period_ns=22675)
        assert captured is not None
        store.link_record(7, captured.id)
        store.link_record(8, captured.id, role="voice-dependency")
        store.link_record(7, captured.id)
        assert store.set_for_record(7) == captured
        assert store.set_for_record(9) is None
        assert store.sets_for_records([7, 8, 7]) == [captured]
        assert store.record_ids(captured.id) == [7, 8]
        assert store.list_sets() == [captured]
        assert store.stats()["links"] == 2
        with pytest.raises(waveassets.WaveAssetError):
            store.link_record(1, captured.id + 1)
    finally:
        store.close()

    with waveassets.WaveAssetStore(path) as reopened:
        assert reopened.path == str(path)
        stored = reopened.set_for_record(8)
        assert stored is not None
        assert stored.id == captured.id
        assert stored.set_digest == captured.set_digest
        assert stored.samples == captured.samples
        assert stored.keymaps == captured.keymaps
        assert stored.waveforms == captured.waveforms
        assert reopened.record_ids(captured.id) == [7, 8]


def test_capture_prefers_sibling_sds_samples(tmp_path: Path) -> None:
    source = _source(tmp_path / "set.G01")
    _sds_file(
        tmp_path / "Samples" / "sample00.syx",
        number=0,
        period_ns=45351,
        words=(11, 12),
    )
    _sds_file(
        tmp_path / "Samples" / "sample01.syx",
        number=1,
        period_ns=45351,
        words=(13, 14),
    )
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source)

        assert captured is not None
        first = captured.sample(0)
        second = captured.sample(1)
        assert first is not None and second is not None
        assert first.period_ns == 45351
        assert second.period_ns == 45351
        assert first.rate_source == "sds"
        assert first.pitch == wvall.PITCH_NEUTRAL_CODE
        expected = sds.parse_file((tmp_path / "Samples" / "sample00.syx").read_bytes())
        assert first.pcm == b"".join(
            word.to_bytes(2, "big", signed=True) for word in expected.words
        )


def test_capture_explicit_sds_dir(tmp_path: Path) -> None:
    source = _source(tmp_path / "set.G01")
    directory = tmp_path / "captured"
    _sds_file(directory / "sample00.syx", number=0, period_ns=22675, words=(21,))
    _sds_file(directory / "sample01.syx", number=1, period_ns=22675, words=(22,))
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source, sds_dir=directory)
        assert captured is not None
        stored_sample = captured.sample(0)
        assert stored_sample is not None
        assert stored_sample.period_ns == 22675
        assert stored_sample.rate_source == "sds"
        assert stored_sample.pitch == wvall.PITCH_NEUTRAL_CODE


def test_capture_refuses_unreadable_sources(tmp_path: Path) -> None:
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        assert store.capture_source(tmp_path / "missing.G01") is None
        assert store.capture_source(tmp_path) is None

        no_image = tmp_path / "voice.syx"
        no_image.write_bytes(
            messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, _voice_payload())
        )
        assert store.capture_source(no_image, period_ns=22675) is None

        wave_only = tmp_path / "wave-only.syx"
        wave_only.write_bytes(_image())
        assert store.capture_source(wave_only, period_ns=22675) is None
        assert store.stats()["sets"] == 0


def test_capture_embedded_uses_base_rate_and_pitch(tmp_path: Path) -> None:
    """No SDS files: store at 44.1 kHz and apply the record's pitch offset."""
    source = _source(tmp_path / "set.G01")
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source)
        assert captured is not None
        assert store.stats()["sets"] == 1
        stored = captured.sample(0)
        assert stored is not None
        assert stored.period_ns == waveassets.EMBEDDED_BASE_PERIOD_NS
        assert stored.rate_source == "embedded-base"
        assert stored.pitch == wvall.PITCH_NEUTRAL_CODE
        assert stored.to_sds().header.period_ns == (waveassets.EMBEDDED_BASE_PERIOD_NS)
        keymap = wvall.parse_keymap_payload(captured.keymaps[0].payload)
        assert keymap.pitch == wvall.PITCH_NEUTRAL


def test_capture_embedded_halves_the_rate_with_a_pitch_shift(
    tmp_path: Path,
) -> None:
    """A 22.05 kHz record becomes neutral minus one octave of pitch."""
    source = _source(tmp_path / "slow.G01", image=_image(pitch_offset=994))
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source)
        assert captured is not None
        stored = captured.sample(0)
        assert stored is not None
        assert stored.period_ns == waveassets.EMBEDDED_BASE_PERIOD_NS
        assert stored.pitch == wvall.PITCH_NEUTRAL_CODE - 994
        keymap = wvall.parse_keymap_payload(captured.keymaps[0].payload)
        assert keymap.pitch == wvall.pitch_bytes(wvall.PITCH_NEUTRAL_CODE - 994)


def test_capture_explicit_period_overrides_the_base(tmp_path: Path) -> None:
    source = _source(tmp_path / "set.G01")
    with waveassets.WaveAssetStore(tmp_path / "assets.sqlite") as store:
        captured = store.capture_source(source, period_ns=22675)
        assert captured is not None
        stored = captured.sample(0)
        assert stored is not None
        assert stored.period_ns == 22675
        assert stored.rate_source == "explicit"
        assert stored.pitch == wvall.PITCH_NEUTRAL_CODE
        keymap = wvall.parse_keymap_payload(captured.keymaps[0].payload)
        assert keymap.pitch == wvall.PITCH_NEUTRAL


def test_digests_are_content_addressed() -> None:
    header = sds.SampleHeader(
        channel=0,
        number=0,
        bits=16,
        period_ns=22675,
        frames=2,
        loop_start=0,
        loop_end=2,
        loop_type=sds.LOOP_FORWARD,
    )
    sample = sds.SdsSample(header=header, words=(1, 2))
    moved = sds.SdsSample(
        header=sds.SampleHeader(
            channel=3,
            number=9,
            bits=16,
            period_ns=22675,
            frames=2,
            loop_start=0,
            loop_end=2,
            loop_type=sds.LOOP_FORWARD,
        ),
        words=(1, 2),
    )
    changed = sds.SdsSample(header=header, words=(1, 3))

    assert waveassets.sample_digest(sample) == waveassets.sample_digest(moved)
    assert waveassets.sample_digest(sample) != waveassets.sample_digest(changed)
    assert waveassets.keymap_digest(b"abc") == waveassets.keymap_digest(b"abc")
    assert waveassets.keymap_digest(b"abc") != waveassets.keymap_digest(b"abd")


def test_sample_digest_round_trip_ignores_packet_padding() -> None:
    header = sds.SampleHeader(
        channel=0,
        number=3,
        bits=16,
        period_ns=22675,
        frames=45,
        loop_start=0,
        loop_end=44,
        loop_type=sds.LOOP_FORWARD,
    )
    original = sds.SdsSample(
        header=header,
        words=tuple(((index * 37) % 65536) - 32768 for index in range(45)),
    )
    parsed = sds.parse_file(sds.build_file(original))

    assert len(parsed.words) > original.header.frames
    assert waveassets.sample_digest(parsed) == waveassets.sample_digest(original)


def test_sample_digest_ignores_words_after_frames() -> None:
    header = sds.SampleHeader(
        channel=0,
        number=0,
        bits=16,
        period_ns=22675,
        frames=2,
        loop_start=0,
        loop_end=2,
        loop_type=sds.LOOP_FORWARD,
    )
    original = sds.SdsSample(header=header, words=(100, -200))
    padded = sds.SdsSample(header=header, words=(100, -200, 999, -999))

    assert waveassets.sample_digest(padded) == waveassets.sample_digest(original)


def test_sample_digest_changes_for_word_inside_frames() -> None:
    header = sds.SampleHeader(
        channel=0,
        number=0,
        bits=16,
        period_ns=22675,
        frames=2,
        loop_start=0,
        loop_end=2,
        loop_type=sds.LOOP_FORWARD,
    )
    original = sds.SdsSample(header=header, words=(100, -200))
    changed = sds.SdsSample(header=header, words=(100, -201))

    assert waveassets.sample_digest(changed) != waveassets.sample_digest(original)


def test_sample_digest_rejects_truncated_sample() -> None:
    header = sds.SampleHeader(
        channel=0,
        number=0,
        bits=16,
        period_ns=22675,
        frames=4,
        loop_start=0,
        loop_end=4,
        loop_type=sds.LOOP_FORWARD,
    )
    truncated = sds.SdsSample(header=header, words=(1, 2, 3))

    with pytest.raises(waveassets.WaveAssetError, match="frames"):
        waveassets.sample_digest(truncated)


def test_schema_v1_is_migrated_with_pitch_columns(tmp_path: Path) -> None:
    """A version-1 sidecar opens and gains the pitch provenance columns."""
    path = tmp_path / "v1.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE wave_set_sample ("
        "set_id INTEGER NOT NULL, position INTEGER NOT NULL, "
        "source_number INTEGER NOT NULL, sample_digest TEXT NOT NULL, "
        "keymap_digest TEXT, PRIMARY KEY (set_id, source_number));"
        "PRAGMA user_version = 1;"
    )
    connection.commit()
    connection.close()

    with waveassets.WaveAssetStore(path):
        pass
    connection = sqlite3.connect(path)
    columns = {
        str(row[1]) for row in connection.execute("PRAGMA table_info(wave_set_sample)")
    }
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    connection.close()
    assert {"pitch", "rate_source"} <= columns
    assert version == waveassets.SCHEMA_VERSION


def test_new_schema_pitch_default_is_neutral(tmp_path: Path) -> None:
    """A row that omits pitch stores the neutral keymap code, not a sharp one."""
    path = tmp_path / "store.sqlite"
    with waveassets.WaveAssetStore(path):
        pass
    connection = sqlite3.connect(path)
    connection.execute(
        "INSERT INTO wave_set_sample "
        "(set_id, position, source_number, sample_digest) "
        "VALUES (1, 0, 0, 'digest')"
    )
    pitch = connection.execute(
        "SELECT pitch FROM wave_set_sample WHERE set_id = 1"
    ).fetchone()[0]
    connection.close()

    assert pitch == wvall.PITCH_NEUTRAL_CODE


def test_migrated_v1_pitch_default_is_neutral(tmp_path: Path) -> None:
    """The ALTER TABLE default matches the schema default after migration."""
    path = tmp_path / "v1-default.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript(
        "CREATE TABLE wave_set_sample ("
        "set_id INTEGER NOT NULL, position INTEGER NOT NULL, "
        "source_number INTEGER NOT NULL, sample_digest TEXT NOT NULL, "
        "keymap_digest TEXT, PRIMARY KEY (set_id, source_number));"
        "PRAGMA user_version = 1;"
    )
    connection.commit()
    connection.close()

    with waveassets.WaveAssetStore(path):
        pass
    connection = sqlite3.connect(path)
    connection.execute(
        "INSERT INTO wave_set_sample "
        "(set_id, position, source_number, sample_digest) "
        "VALUES (2, 0, 0, 'digest')"
    )
    pitch = connection.execute(
        "SELECT pitch FROM wave_set_sample WHERE set_id = 2"
    ).fetchone()[0]
    connection.close()

    assert pitch == wvall.PITCH_NEUTRAL_CODE
