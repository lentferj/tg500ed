"""WVALL to SDS sample conversion."""

from __future__ import annotations

import pytest

from tg500 import sampleconvert, sds, wvall

_WORDS = (-32768, -1, 32767, 0)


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
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image(records: list[bytes], words: tuple[int, ...]) -> bytes:
    data = bytearray(wvall.PCM_OFFSET)
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Test 1  "
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + len(records)] = (
        b"\x01" * len(records)
    )
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    for index, record in enumerate(records):
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in words)
    return bytes(data) + pcm


def _one_sample_image() -> bytes:
    record = _record(48, base=0, loop_start=1, loop_end=3, frames=4)
    return _image([record], _WORDS)


def test_converts_one_sample() -> None:
    result = sampleconvert.to_sds_sample(_one_sample_image(), 0, period_ns=22675)
    header = result.header
    assert header.channel == 0
    assert header.number == 0
    assert header.bits == 16
    assert header.period_ns == 22675
    assert header.frames == 4
    assert header.loop_start == 1
    assert header.loop_end == 3
    assert header.loop_type == sds.LOOP_FORWARD
    assert result.words == _WORDS


def test_explicit_offset_finds_embedded_image() -> None:
    prefix = b"SY85ALL" + bytes(0x100)
    data = prefix + _one_sample_image()
    result = sampleconvert.to_sds_sample(data, 0, period_ns=22675, offset=len(prefix))
    assert result.header.frames == 4
    assert result.words == _WORDS


def test_explicit_period_is_used_as_given() -> None:
    result = sampleconvert.to_sds_sample(_one_sample_image(), 0, period_ns=45351)
    assert result.header.period_ns == 45351


def test_missing_period_is_refused() -> None:
    with pytest.raises(sampleconvert.SampleConvertError):
        sampleconvert.to_sds_sample(_one_sample_image(), 0)


@pytest.mark.parametrize("period_ns", [0, 0x200000])
def test_out_of_range_period_is_refused(period_ns: int) -> None:
    with pytest.raises(sampleconvert.SampleConvertError):
        sampleconvert.to_sds_sample(_one_sample_image(), 0, period_ns=period_ns)


def test_missing_sample_is_refused() -> None:
    with pytest.raises(sampleconvert.SampleConvertError):
        sampleconvert.to_sds_sample(_one_sample_image(), 7, period_ns=45351)


def test_build_file_round_trips() -> None:
    result = sampleconvert.to_sds_sample(_one_sample_image(), 0, period_ns=45351)
    parsed = sds.parse_file(sds.build_file(result))
    assert parsed.header == result.header
    assert parsed.words[: result.header.frames] == result.words[: result.header.frames]
    assert result.header.frames == len(result.words)
    assert len(result.words[: result.header.frames]) == result.header.frames


def test_loop_start_after_loop_end_is_refused() -> None:
    record = _record(48, base=0, loop_start=3, loop_end=1, frames=4)
    image = _image([record], _WORDS)
    with pytest.raises(sampleconvert.SampleConvertError) as excinfo:
        sampleconvert.to_sds_sample(image, 0, period_ns=45351)
    assert "loop" in str(excinfo.value)


def test_loop_end_beyond_frames_is_carried_through() -> None:
    record = _record(48, base=0, loop_start=2, loop_end=12, frames=8)
    words = (1, 2, 3, 4, 5, 6, 7, 8)
    image = _image([record], words)
    result = sampleconvert.to_sds_sample(image, 0, period_ns=45351)
    assert result.header.frames == 8
    assert result.header.loop_start == 2
    assert result.header.loop_end == 12
    assert len(result.words) == 8


def test_every_sample_number_converts() -> None:
    """Samples 32 and 47 use the same layout as 0..31."""
    records = [
        _record(index + 1, base=0x100 * index, loop_start=1, loop_end=3, frames=4)
        for index in range(48)
    ]
    image = _image(records, (0,) * (0x100 * 47 + 4))
    for number in (0, 31, 32, 47):
        result = sampleconvert.to_sds_sample(image, number, period_ns=45351)
        assert result.header.number == number
        assert result.header.frames == 4


def test_absolute_bases_are_read_from_the_region_start() -> None:
    """A SIMM-style image starts its PCM stream at the lowest base."""
    records = [
        _record(48, base=0x800, loop_start=1, loop_end=3, frames=4),
        _record(72, base=0x900, loop_start=1, loop_end=3, frames=4),
    ]
    padding = (0,) * 0xFC
    image = _image(records, (1, 2, 3, 4, *padding, 5, 6, 7, 8))
    first = sampleconvert.to_sds_sample(image, 0, period_ns=22675)
    second = sampleconvert.to_sds_sample(image, 1, period_ns=22675)
    assert first.words == (1, 2, 3, 4)
    assert second.words == (5, 6, 7, 8)
