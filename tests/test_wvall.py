"""SY85WVALL waveform/keymap decoder and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tg500 import wvall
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
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
    raw[8:11] = _hml(base + loop_start - 1)
    raw[11:14] = _mlh(base + loop_end)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:30] = bytes.fromhex("0200013f000000283f3fff00")[:13]
    return bytes(raw)


def _image() -> bytes:
    data = bytearray(0x2000)
    data[:9] = b"SY85WVALL"
    for index, name in enumerate((b"Test 1  ", b"Test 2  ")):
        start = wvall.WAVE_NAME_OFFSET + index * wvall.WAVE_NAME_LENGTH
        data[start : start + 8] = name
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + 4] = b"\x03" * 4
    for index, runtime in enumerate(
        (
            wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET,
            wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET + 3 * 30,
        )
    ):
        start = wvall.WAVE_TABLE_OFFSET + index * 2
        data[start : start + 2] = runtime.to_bytes(2, "big")
    records = (
        _record(48, base=0x0000, loop_start=9, loop_end=1359, frames=1500),
        _record(72, base=0x0600, loop_start=229, loop_end=566, frames=660),
        _record(84, base=0x0900, loop_start=185, loop_end=522, frames=540),
        _record(60, base=0x0C00, loop_start=10, loop_end=100, frames=200),
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    return bytes(data)


def _pcm_sample(base: int, frames: int, *, index: int = 0) -> wvall.Sample:
    return wvall.Sample(
        index=index,
        original_key=60,
        low_key=1,
        high_key=127,
        base=base,
        loop_start=0,
        loop_end=frames,
        frames=frames,
        raw=b"",
    )


def _pcm_image(words: tuple[int, ...], *, base: int = 0) -> bytes:
    head = b"SY85WVALL".ljust(wvall.PCM_OFFSET, b"\x00")
    body = bytes(2 * base) + b"".join(
        word.to_bytes(2, "big", signed=True) for word in words
    )
    return head + body


def _pcm_data(length: int) -> bytes:
    """Deterministic audio-like 16-bit PCM with no long zero runs."""
    words = [((index * 337) % 24000) - 12000 for index in range(length // 2)]
    return b"".join(word.to_bytes(2, "big", signed=True) for word in words)


def _wave_only_disk(length: int = wvall.PCM_OFFSET) -> bytes:
    data = bytearray(length)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_DISK_PCM_OFFSET :] = _pcm_data(length - wvall.WAVE_DISK_PCM_OFFSET)
    return bytes(data)


def test_note_names() -> None:
    assert wvall.note_name(0) == "C-2"
    assert wvall.note_name(1) == "C#-2"
    assert wvall.note_name(48) == "C2"
    assert wvall.note_name(71) == "B3"
    assert wvall.note_name(72) == "C4"
    assert wvall.note_name(84) == "C5"
    assert wvall.note_name(127) == "G8"


def test_parse_assigns_samples_and_key_ranges() -> None:
    image = wvall.parse(_image())
    assert image.offset == 0
    assert image.used_sample_count == 4
    assert [wave.index for wave in image.waveforms] == [0, 1]
    first, second = image.waveforms
    assert first.name == "Test 1"
    assert first.sample_range == (0, 2)
    assert [sample.index for sample in first.samples] == [0, 1, 2]
    assert [
        (sample.original_key, sample.low_key, sample.high_key)
        for sample in first.samples
    ] == [(48, 1, 71), (72, 72, 83), (84, 84, 127)]
    assert second.name == "Test 2"
    assert second.sample_range == (3, 3)
    assert second.samples[0].original_key == 60
    assert (second.samples[0].low_key, second.samples[0].high_key) == (1, 127)


def test_sample_timing_fields_are_decoded() -> None:
    image = wvall.parse(_image())
    first = image.waveforms[0].samples[0]
    assert first.base == 0
    assert (first.loop_start, first.loop_end, first.frames) == (9, 1359, 1500)
    assert first.timing_valid


def test_pcm_words_decode_known_words() -> None:
    words = (-32768, -1, 0, 1, 0x1234, 32767)
    data = _pcm_image(words)
    decoded = wvall.pcm_words(data, _pcm_sample(0, len(words)))
    assert decoded == words
    assert decoded[0] == -32768
    assert decoded[-1] == 32767


def test_pcm_words_read_from_base() -> None:
    base = 0x0600
    words = (-2, -1, 0, 1, 2)
    data = _pcm_image(words, base=base)
    decoded = wvall.pcm_words(data, _pcm_sample(base, len(words)))
    assert decoded == words
    assert decoded[0] == -2
    assert decoded[-1] == 2


def test_pcm_words_auto_finds_embedded_image() -> None:
    words = (-1234, 5678)
    data = b"SY85ALL" + bytes(0x100) + _pcm_image(words)
    assert wvall.pcm_words(data, _pcm_sample(0, len(words))) == words


def test_pcm_words_rejects_short_image() -> None:
    data = _pcm_image((1, 2, 3))
    with pytest.raises(wvall.WvallError):
        wvall.pcm_words(data, _pcm_sample(0, 4))
    with pytest.raises(wvall.WvallError):
        wvall.pcm_words(data, _pcm_sample(len(data), 1))


def test_pcm_words_rejects_bad_offset() -> None:
    data = _pcm_image((1,))
    with pytest.raises(wvall.WvallError):
        wvall.pcm_words(data, _pcm_sample(0, 1), offset=1)
    with pytest.raises(wvall.WvallError):
        wvall.pcm_words(data, _pcm_sample(0, 1), offset=len(data))


def test_pcm_words_zero_frames_is_empty() -> None:
    data = _pcm_image((1, 2))
    assert wvall.pcm_words(data, _pcm_sample(0, 0)) == ()
    assert wvall.pcm_words(data, _pcm_sample(len(data), 0)) == ()


@pytest.mark.parametrize("base, frames", [(-2, 0), (0, -1)])
def test_pcm_words_rejects_negative_fields(base: int, frames: int) -> None:
    data = _pcm_image((1, 2))
    sample = _pcm_sample(base, frames)
    with pytest.raises(wvall.WvallError):
        wvall.pcm_words(data, sample)


def test_find_and_parse_an_embedded_image() -> None:
    outer = b"SY85ALL" + bytes(0x100) + _image()
    offset = wvall.find(outer)
    assert offset == 0x107
    image = wvall.parse(outer)
    assert image.offset == offset
    assert image.waveforms[0].name == "Test 1"


def test_bad_waveform_pointer_refuses() -> None:
    data = bytearray(_image())
    start = wvall.WAVE_TABLE_OFFSET + 2
    data[start : start + 2] = (wvall.WAVE_TABLE_BIAS + 1).to_bytes(2, "big")
    with pytest.raises(wvall.WvallError):
        wvall.parse(bytes(data))


def test_missing_signature_refuses() -> None:
    with pytest.raises(wvall.WvallError):
        wvall.parse(bytes(0x1000))


def test_cli_g01_waves_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    code = cli.main(["g01-waves", str(path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["used_samples"] == 4
    assert payload["waveforms"][0]["name"] == "Test 1"
    assert payload["waveforms"][0]["samples"][0]["org_name"] == "C2"


def test_cli_g01_waves_panel(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    code = cli.main(["g01-waves", str(path), "--panel"])
    assert code == 0
    out = capsys.readouterr().out
    assert 'W00 "Test 1": assign samples 00-02' in out
    assert "Org C2 (48), Low C#-2 (1), High B3 (71)" in out


def test_key_code_encoding() -> None:
    assert wvall.key_code(1) == 0
    assert wvall.key_code(71) == 0x1755
    assert wvall.key_code(72) == 0x17AB
    assert wvall.key_code(83) == 0x1B55
    assert wvall.key_code(127) == 0x2A00


def test_keymap_payload_round_trip() -> None:
    image = wvall.parse(_image())
    sample = image.waveforms[0].samples[0]
    payload = wvall.keymap_payload(sample)
    assert len(payload) == wvall.KEYMAP_PAYLOAD_LENGTH
    assert payload[:8] == b"SAMPLE01"
    decoded = wvall.parse_keymap_payload(payload)
    assert decoded.high_code == 0x1755
    assert decoded.original_key == 48
    assert decoded.low_code == 0
    assert decoded.loop_mode == wvall.LOOP_FORWARD
    assert decoded.volume == 63
    assert decoded.pitch == wvall.PITCH_NEUTRAL
    assert wvall.pitch_bytes(wvall.PITCH_NEUTRAL_CODE) == wvall.PITCH_NEUTRAL
    assert wvall.pitch_bytes(0x1028) == bytes((0x00, 0x10, 0x00, 0x28))
    second = wvall.parse_keymap_payload(
        wvall.keymap_payload(image.waveforms[0].samples[1])
    )
    assert second.high_code == 0x1B55
    assert second.original_key == 72
    assert second.low_code == 0x17AB
    third = wvall.parse_keymap_payload(
        wvall.keymap_payload(image.waveforms[0].samples[2])
    )
    assert third.high_code == 0xAA00
    assert third.original_key == 84
    assert third.low_code == 0x1BAB
    assert third.matches(wvall.Keymap(0x2A00, 84, wvall.PITCH_NEUTRAL, 2, 63, 0x1BAB))


def test_cli_g01_keymap_send_dry_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "set.G01"
    path.write_bytes(_image())
    code = cli.main(["g01-keymap-send", str(path), "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    assert "00 org C2 low C#-2 high B3" in out
    assert "f0 43 00 7a 00 32" in out


def test_rate_identity_from_parsed_image() -> None:
    image = wvall.parse(_image())
    samples = image.waveforms[0].samples
    assert samples[0].rate_identity == 0x5530
    assert samples[1].rate_identity == 0x5548


def test_rate_identity_needs_record_bytes() -> None:
    with pytest.raises(wvall.WvallError):
        _ = _pcm_sample(0, 0).rate_identity


def test_resolve_period_ns_accepts_explicit_period() -> None:
    sample = wvall.parse(_image()).waveforms[0].samples[0]
    assert wvall.resolve_period_ns(sample, 22675) == 22675


def test_resolve_period_ns_refuses_missing_period() -> None:
    sample = wvall.parse(_image()).waveforms[0].samples[0]
    with pytest.raises(wvall.WvallError) as excinfo:
        wvall.resolve_period_ns(sample)
    message = str(excinfo.value)
    assert "pitch offset" in message
    assert str(sample.pitch_offset) in message


@pytest.mark.parametrize("period_ns", [0, -1, 0x200000])
def test_resolve_period_ns_rejects_out_of_range(period_ns: int) -> None:
    sample = wvall.parse(_image()).waveforms[0].samples[0]
    with pytest.raises(wvall.WvallError):
        wvall.resolve_period_ns(sample, period_ns)


def _hml_bytes(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh_bytes(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def test_parse_sample_reads_the_aligned_word_base() -> None:
    # ProPiano Disk1 sample 21: base 0x00B800, 45,872 frames.
    raw = bytes.fromhex(
        "0f 55 2b 00 10 1a 00 b8 01 18 ae 6b 30 01 01 6b 2f 02 "
        "00 01 3f 00 00 00 28 3f 3f ff 0e 00"
    )

    sample = wvall._parse_sample(21, raw, 43, 47)

    assert sample.base == 0x00B800
    assert sample.frames == 45872
    assert sample.loop_start == 24751
    assert sample.loop_end == 45872


def test_combine_disks_reads_pcm_across_the_disk_boundary() -> None:
    bias = 0x3776
    base = 0x100
    record = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    record[0] = 0x0F
    record[1] = 0x55
    record[2] = 48
    record[6:8] = (base >> 8).to_bytes(2, "big")
    record[8:11] = _hml_bytes(base)
    record[11:14] = _mlh_bytes(base + 3)
    record[14:17] = _hml_bytes(base + 3)
    record[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    primary = bytearray(wvall.PCM_OFFSET)
    primary[:9] = b"SY85WVALL"
    primary[wvall.WAVE_NAME_OFFSET + 20 * 8 : wvall.WAVE_NAME_OFFSET + 21 * 8] = (
        b"PROPIANO"
    )
    primary[wvall.SAMPLE_FLAG_OFFSET + 20] = 1
    runtime = bias + wvall.SAMPLE_TABLE_OFFSET + 20 * 30
    primary[wvall.WAVE_TABLE_OFFSET + 40 : wvall.WAVE_TABLE_OFFSET + 42] = (
        runtime.to_bytes(2, "big")
    )
    start = wvall.SAMPLE_TABLE_OFFSET + 20 * 30
    primary[start : start + 30] = record
    # Two sample words live in Disk1, the remaining two in Disk2.
    primary += b"".join(word.to_bytes(2, "big", signed=True) for word in (11, 12))
    # Disk2's PCM begins at 0x400 with the words that continue Disk1's
    # stream; the rest of its compact-header window is ordinary PCM.
    secondary = bytearray(_wave_only_disk())
    pair = b"".join(word.to_bytes(2, "big", signed=True) for word in (13, 14))
    secondary[wvall.WAVE_DISK_PCM_OFFSET : wvall.WAVE_DISK_PCM_OFFSET + 4] = pair

    combined, image = wvall.combine_disks(bytes(primary), bytes(secondary))

    sample = image.waveforms[0].samples[0]
    assert (sample.index, sample.base, sample.frames) == (20, base, 4)
    assert wvall.pcm_words(
        combined,
        sample,
        offset=image.offset,
        region_start=wvall.sample_region_start(image),
    ) == (11, 12, 13, 14)


def test_pcm_words_reads_relative_to_the_region_start() -> None:
    """Absolute SIMM bases address a stream that starts at the lowest base."""
    words = (1, 2, 3, 4)
    data = _pcm_image(words)
    sample = _pcm_sample(0x800, len(words))
    assert wvall.pcm_words(data, sample, region_start=0x800) == words
    assert wvall.sample_region_start(wvall.parse(_image())) == 0
    with pytest.raises(wvall.WvallError, match="below"):
        wvall.pcm_words(data, _pcm_sample(0x700, 1), region_start=0x800)


def test_combine_disks_requires_pcm_on_the_primary_disk() -> None:
    with pytest.raises(wvall.WvallError, match="no PCM"):
        wvall.combine_disks(_image()[:0x1000], _wave_only_disk())


def test_empty_image_is_not_a_wave_only_disk() -> None:
    empty = bytearray(wvall.PCM_OFFSET)
    empty[:9] = b"SY85WVALL"
    assert not wvall.is_wave_only_disk(bytes(empty))
    assert wvall.wave_disk_pcm_offset(bytes(empty)) == wvall.PCM_OFFSET
    # Too short to even hold the compact-header PCM window.
    assert not wvall.is_wave_only_disk(bytes(empty[:0x1000]))


@pytest.mark.parametrize("signature", wvall.WVALL_SIGNATURES)
def test_wave_only_disk_accepts_pcm_after_compact_header(signature: bytes) -> None:
    disk = bytearray(_wave_only_disk())
    disk[: len(signature)] = signature
    assert wvall.is_wave_only_disk(bytes(disk))
    assert wvall.wave_disk_pcm_offset(bytes(disk)) == wvall.WAVE_DISK_PCM_OFFSET


def test_keymap_pitch_code_refuses_an_impossible_offset() -> None:
    """A pitch offset beyond the rate range raises rather than wrapping."""
    import dataclasses

    base = _pcm_sample(0, 1)
    raw = bytearray(30)
    offset = wvall.MAX_PITCH_OFFSET + 1
    raw[4:6] = (wvall.key_code(base.original_key) + 125 + offset).to_bytes(2, "big")
    sample = dataclasses.replace(base, raw=bytes(raw))

    assert sample.pitch_offset == offset
    with pytest.raises(wvall.WvallError, match="outside"):
        _ = sample.keymap_pitch_code


def test_keymap_pitch_code_accepts_the_two_octave_limit() -> None:
    """Exactly MAX_PITCH_OFFSET is still encodable."""
    import dataclasses

    base = _pcm_sample(0, 1)
    raw = bytearray(30)
    raw[4:6] = (
        wvall.key_code(base.original_key) + 125 + wvall.MAX_PITCH_OFFSET
    ).to_bytes(2, "big")
    sample = dataclasses.replace(base, raw=bytes(raw))

    code = sample.keymap_pitch_code
    assert 0 <= code <= 0xFFFF
