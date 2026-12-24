# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Wave capture that survives a bad waveform, duplicate keys and deep pitch."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_library_asset_linking import _make_app, _record
from textual.widgets import Static

from tg500 import dumps, messages, syxdb, waveassets, wvall
from tg500ed import libraryassets
from tg500ed.syxdbui import Tg500LibraryScreen


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _image(waves: list[list[int]]) -> bytes:
    """An image whose waveforms hold samples with the given original keys.

    ``waves[i]`` lists the original keys of waveform ``i``'s samples, in
    directory order; each sample is four frames of PCM.
    """
    count = sum(len(keys) for keys in waves)
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    for index in range(len(waves)):
        start = wvall.WAVE_NAME_OFFSET + index * wvall.WAVE_NAME_LENGTH
        data[start : start + 8] = f"Wave {index}  ".encode()[:8]
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + count] = b"\x01" * count
    first = 0
    for index, keys in enumerate(waves):
        runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET + first * 30
        start = wvall.WAVE_TABLE_OFFSET + index * 2
        data[start : start + 2] = runtime.to_bytes(2, "big")
        first += len(keys)
    number = 0
    for keys in waves:
        for key in keys:
            record = _record(
                key, base=number * 0x100, loop_start=1, loop_end=3, frames=4
            )
            start = wvall.SAMPLE_TABLE_OFFSET + number * wvall.SAMPLE_RECORD_LENGTH
            data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
            number += 1
    pcm = b"".join((1000 + i).to_bytes(2, "big") for i in range(number * 0x100))
    return bytes(data) + pcm


def _voice(name: str, wave: int, *, reverse: bool = False) -> bytes:
    payload = bytearray(dumps.FORMATS[dumps.FMT_VOICE][1] or 206)
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    payload[117] = 127
    payload[119] = 3 | (4 if reverse else 0)
    payload[120], payload[121] = (wave >> 7) & 0x7F, wave & 0x7F
    return bytes(payload)


def _disk(tmp_path: Path, waves: list[list[int]], voices: list[bytes]) -> Path:
    source = tmp_path / "Disk" / "set.G01"
    source.parent.mkdir(parents=True, exist_ok=True)
    frames = b"".join(
        messages.bulk_dump(0, dumps.FMT_VOICE, 0, mn, voice)
        for mn, voice in enumerate(voices)
    )
    source.write_bytes(frames + _image(waves))
    return source


# --- duplicate original keys --------------------------------------------------


def test_samples_on_one_key_give_the_earlier_ones_an_empty_range() -> None:
    image = wvall.parse(_image([[72, 72, 72]]))
    ranges = [(s.low_key, s.high_key, s.shadowed) for s in image.waveforms[0].samples]
    # the first covers everything below the key, the last everything from it up,
    # and the one between has no key at all
    assert ranges == [(1, 71, False), (72, 71, True), (72, 127, False)]


def test_a_shadowed_sample_in_the_middle_of_a_waveform() -> None:
    samples = wvall.parse(_image([[48, 60, 60, 72]])).waveforms[0].samples
    assert [(s.original_key, s.low_key, s.high_key, s.shadowed) for s in samples] == [
        (48, 1, 59, False),
        (60, 60, 59, True),
        (60, 60, 71, False),
        (72, 72, 127, False),
    ]


def test_ties_keep_directory_order() -> None:
    samples = wvall.parse(_image([[60, 60]])).waveforms[0].samples
    assert [s.index for s in samples] == [0, 1]
    assert [s.shadowed for s in samples] == [False, False] or samples[
        0
    ].shadowed is False
    # the first of two tied samples starts the waveform, so it keeps 1..59
    assert (samples[0].low_key, samples[0].high_key) == (1, 59)
    assert (samples[1].low_key, samples[1].high_key) == (60, 127)


def test_a_genuinely_impossible_range_is_still_refused() -> None:
    with pytest.raises(wvall.WvallError, match="impossible key range"):
        wvall._key_ranges([(0, 0, b""), (1, 0, b"")])


def test_a_shadowed_sample_still_builds_a_keymap() -> None:
    sample = wvall.parse(_image([[72, 72, 72]])).waveforms[0].samples[1]
    parsed = wvall.parse_keymap_payload(wvall.keymap_payload(sample))
    assert parsed.high_code < parsed.low_code  # an empty range, as the disk implies


# --- one bad waveform ---------------------------------------------------------


def test_a_lenient_parse_keeps_the_readable_waveforms() -> None:
    data = _image([[60], [0, 0]])  # keys 0,0 cannot be given ranges
    with pytest.raises(wvall.WvallError, match="impossible key range"):
        wvall.parse(data)  # strict stays the default
    image = wvall.parse(data, strict=False)
    assert [w.index for w in image.waveforms] == [0]
    assert [index for index, _ in image.unreadable] == [1]
    assert "impossible key range" in image.unreadable[0][1]


def test_capture_keeps_the_good_waveforms_and_reports_the_bad_one(
    tmp_path: Path,
) -> None:
    source = _disk(tmp_path, [[60], [0, 0]], [_voice("Good", 0), _voice("Bad", 1)])
    skipped: dict[int, str] = {}
    with waveassets.WaveAssetStore(":memory:") as store:
        stored = store.capture_source(source, skipped=skipped)
    assert stored is not None
    assert [w.number for w in stored.waveforms] == [0]
    assert list(skipped) == [1]
    assert "waveform 01 'Wave 1'" in skipped[1]
    assert "impossible key range" in skipped[1]


def test_a_disk_with_no_readable_waveform_still_raises(tmp_path: Path) -> None:
    source = _disk(tmp_path, [[0, 0]], [_voice("Bad", 0)])
    with (
        waveassets.WaveAssetStore(":memory:") as store,
        pytest.raises(waveassets.WaveAssetError, match="cannot be read"),
    ):
        store.capture_source(source)


def test_capture_and_link_links_the_good_voices_only(tmp_path: Path) -> None:
    source = _disk(
        tmp_path,
        [[60], [0, 0]],
        [_voice("Good", 0), _voice("GoodRev", 0, reverse=True), _voice("Bad", 1)],
    )
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    ids = [
        library.insert_record(
            _voice(name, wave, reverse=rev),
            kind=dumps.VOICE,
            source_path=str(source),
        )
        for name, wave, rev in (
            ("Good", 0, False),
            ("GoodRev", 0, True),
            ("Bad", 1, False),
        )
    ]
    skipped: dict[int, str] = {}
    with waveassets.WaveAssetStore(":memory:") as store:
        links = libraryassets.capture_and_link(
            store, library, str(source), skipped=skipped
        )
        marks = [libraryassets.asset_marker(store, library.get(i)) for i in ids]
    library.close()
    assert links == 2
    assert marks == ["(s)", "(s)", "(s!)"]
    assert list(skipped) == [1]


def test_a_shadowed_disk_captures_every_voice(tmp_path: Path) -> None:
    """The Steeldrm shape: three samples on one key used to fail the disk."""
    source = _disk(tmp_path, [[72, 72, 72]], [_voice("Drum", 0)])
    with waveassets.WaveAssetStore(":memory:") as store:
        stored = store.capture_source(source)
    assert stored is not None
    assert len(stored.samples) == 3 and len(stored.keymaps) == 3


# --- deep pitch ---------------------------------------------------------------


def _sample_with_offset(offset: int) -> wvall.Sample:
    base = wvall.parse(_image([[60]])).waveforms[0].samples[0]
    raw = bytearray(base.raw)
    raw[4:6] = (wvall.key_code(base.original_key) + 125 + offset).to_bytes(2, "big")
    import dataclasses

    return dataclasses.replace(base, raw=bytes(raw))


def test_a_deep_rumble_is_a_legal_pitch() -> None:
    # OCEAN-1's "DEEP SEA": 5592 units down, about 5.6 octaves, not a wrap.
    code = _sample_with_offset(5592).keymap_pitch_code
    assert code == wvall.PITCH_NEUTRAL_CODE - 5592 == 2610


def test_a_pitch_that_would_wrap_the_code_is_still_refused() -> None:
    too_low = _sample_with_offset(wvall.PITCH_NEUTRAL_CODE + 1)
    with pytest.raises(wvall.WvallError, match="pitch offset"):
        _ = too_low.keymap_pitch_code  # the code would go below zero
    assert _sample_with_offset(wvall.PITCH_NEUTRAL_CODE).keymap_pitch_code == 0
    # the highest shift a record can carry upward still fits 16 bits
    highest = -(wvall.key_code(60) + 125)
    assert highest > wvall.MIN_PITCH_OFFSET
    assert _sample_with_offset(highest).keymap_pitch_code == (
        wvall.PITCH_NEUTRAL_CODE - highest
    )


# --- the library says why -----------------------------------------------------


async def _open(app, pilot) -> Tg500LibraryScreen:
    await pilot.pause()
    app._open_library()
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, Tg500LibraryScreen)
    return screen


def _text(screen, widget: str) -> str:
    return str(screen.query_one(widget, Static).render())


@pytest.mark.asyncio
async def test_the_library_links_the_rest_of_the_disk_and_names_the_bad_wave(
    tmp_path: Path,
) -> None:
    source = _disk(tmp_path, [[60], [0, 0]], [_voice("Good", 0), _voice("Bad", 1)])
    app = _make_app(tmp_path)
    async with app.run_test(size=(150, 40)) as pilot:
        screen = await _open(app, pilot)
        good = screen._library.insert_record(
            _voice("Good", 0), kind=dumps.VOICE, source_path=str(source)
        )
        bad = screen._library.insert_record(
            _voice("Bad", 1), kind=dumps.VOICE, source_path=str(source)
        )
        screen._refill_keeping_place()
        await pilot.pause()

        def mark(record_id: int) -> str:
            record = screen._library.get(record_id)
            return libraryassets.asset_marker(screen._asset_store, record)

        assert (mark(good), mark(bad)) == ("(s)", "(s!)")
        assert "1 waveform(s) of set.G01 could not be read" in _text(
            screen, "#library-status"
        )
        reason = screen._unlinked_reason(screen._library.get(bad))
        assert "waveform could not be read" in reason
        assert "waveform 01 'Wave 1'" in reason
        assert screen._unlinked_reason(screen._library.get(good)) == ""


@pytest.mark.asyncio
async def test_a_voice_on_another_disks_wave_is_told_so(tmp_path: Path) -> None:
    source = _disk(tmp_path, [[60]], [_voice("Good", 0), _voice("Away", 5)])
    app = _make_app(tmp_path)
    async with app.run_test(size=(150, 40)) as pilot:
        screen = await _open(app, pilot)
        screen._library.insert_record(
            _voice("Good", 0), kind=dumps.VOICE, source_path=str(source)
        )
        away = screen._library.insert_record(
            _voice("Away", 5), kind=dumps.VOICE, source_path=str(source)
        )
        screen._refill_keeping_place()
        await pilot.pause()
        reason = screen._unlinked_reason(screen._library.get(away))
        assert "has no waveform 5" in reason
        assert "another disk" in reason
