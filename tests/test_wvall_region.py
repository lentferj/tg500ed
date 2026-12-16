"""SIMM/volatile and non-volatile WVALL images decode to the same PCM.

The synthetic twins below mirror the real corpus layout: the non-volatile
image carries PCM at ``PCM_OFFSET`` with bases starting at word 0, while the
SIMM image carries the identical PCM one header block earlier at
``SIMM_PCM_OFFSET`` with every base (and the absolute loop/end fields)
raised by ``0x7C0000`` words, as in the MegaDx7/ProPiano twins.
"""

from __future__ import annotations

import pytest

from tg500 import sampleconvert, wvall

#: Absolute word address added to every SIMM sample base.
SIMM_BASE_SHIFT = 0x7C0000

#: (original key, relative base in words, frames) for the invented samples.
_SAMPLES = (
    (48, 0x0000, 32),
    (60, 0x0100, 24),
    (72, 0x0200, 40),
)

#: Invented PCM stream, long enough to cover every sample's relative range.
_STREAM_WORDS = tuple(((index * 337) % 24000) - 12000 for index in range(0x300))


def _hml(value: int) -> bytes:
    return bytes(((value >> 16) & 0x7F, (value >> 8) & 0xFF, value & 0xFF))


def _mlh(value: int) -> bytes:
    return bytes(((value >> 8) & 0xFF, value & 0xFF, (value >> 16) & 0x7F))


def _record(org: int, *, base: int, frames: int) -> bytes:
    raw = bytearray(wvall.SAMPLE_RECORD_LENGTH)
    raw[0] = 0x17
    raw[1] = 0x55
    raw[2] = org
    raw[4] = 0x10
    raw[5] = 0x28
    assert base % 256 == 0
    raw[6:8] = (base >> 8).to_bytes(2, "big")
    raw[8:11] = _hml(base)
    raw[11:14] = _mlh(base + frames - 1)
    raw[14:17] = _hml(base + frames - 1)
    raw[17:29] = bytes.fromhex("0200013f000000283f3fff00")
    return bytes(raw)


def _image(*, simm: bool, frames_override: dict[int, int] | None = None) -> bytes:
    """Build one twin; ``simm`` raises bases and moves PCM to its offset."""
    pcm_offset = wvall.SIMM_PCM_OFFSET if simm else wvall.PCM_OFFSET
    shift = SIMM_BASE_SHIFT if simm else 0
    stream_words = _STREAM_WORDS
    data = bytearray(pcm_offset + 2 * len(stream_words))
    data[:9] = b"SY85WVALL"
    data[wvall.WAVE_NAME_OFFSET : wvall.WAVE_NAME_OFFSET + 8] = b"Test 1  "
    data[wvall.SAMPLE_FLAG_OFFSET : wvall.SAMPLE_FLAG_OFFSET + len(_SAMPLES)] = (
        b"\x01" * len(_SAMPLES)
    )
    runtime = wvall.WAVE_TABLE_BIAS + wvall.SAMPLE_TABLE_OFFSET
    data[wvall.WAVE_TABLE_OFFSET : wvall.WAVE_TABLE_OFFSET + 2] = runtime.to_bytes(
        2, "big"
    )
    for index, (org, relative_base, declared_frames) in enumerate(_SAMPLES):
        frames = declared_frames
        if frames_override and index in frames_override:
            frames = frames_override[index]
        record = _record(org, base=relative_base + shift, frames=frames)
        start = wvall.SAMPLE_TABLE_OFFSET + index * wvall.SAMPLE_RECORD_LENGTH
        data[start : start + wvall.SAMPLE_RECORD_LENGTH] = record
    pcm = b"".join(word.to_bytes(2, "big", signed=True) for word in stream_words)
    data[pcm_offset : pcm_offset + len(pcm)] = pcm
    return bytes(data)


def _samples_by_index(image: wvall.WaveImage) -> dict[int, wvall.Sample]:
    return {
        sample.index: sample
        for waveform in image.waveforms
        for sample in waveform.samples
    }


def _decoded(data: bytes, image: wvall.WaveImage) -> dict[int, tuple[int, ...]]:
    region_start = wvall.sample_region_start(image)
    return {
        sample.index: wvall.pcm_words(
            data, sample, offset=image.offset, region_start=region_start
        )
        for waveform in image.waveforms
        for sample in waveform.samples
    }


def test_simm_and_nonvolatile_twins_decode_identical_pcm() -> None:
    nv_data = _image(simm=False)
    simm_data = _image(simm=True)
    nv_image = wvall.parse(nv_data)
    simm_image = wvall.parse(simm_data)

    assert wvall.sample_region_start(nv_image) == 0
    assert wvall.sample_region_start(simm_image) == SIMM_BASE_SHIFT

    nv_samples = _samples_by_index(nv_image)
    simm_samples = _samples_by_index(simm_image)
    for index, (_org, _relative_base, frames) in enumerate(_SAMPLES):
        assert simm_samples[index].base == nv_samples[index].base + SIMM_BASE_SHIFT
        assert simm_samples[index].frames == nv_samples[index].frames == frames
        assert simm_samples[index].loop_start == nv_samples[index].loop_start
        assert simm_samples[index].loop_end == nv_samples[index].loop_end
        assert simm_samples[index].pitch_offset == nv_samples[index].pitch_offset

    nv_decoded = _decoded(nv_data, nv_image)
    simm_decoded = _decoded(simm_data, simm_image)
    assert simm_decoded == nv_decoded
    for index, (_org, relative_base, frames) in enumerate(_SAMPLES):
        expected = _STREAM_WORDS[relative_base : relative_base + frames]
        assert nv_decoded[index] == expected
        assert simm_decoded[index] == expected


def test_simm_twins_convert_to_identical_sds_words() -> None:
    nv_data = _image(simm=False)
    simm_data = _image(simm=True)
    for index, (_org, _base, frames) in enumerate(_SAMPLES):
        nv_result = sampleconvert.to_sds_sample(nv_data, index, period_ns=22675)
        simm_result = sampleconvert.to_sds_sample(simm_data, index, period_ns=22675)
        assert simm_result.words == nv_result.words
        assert simm_result.header.frames == nv_result.header.frames == frames


def test_simm_sample_overrunning_the_image_raises() -> None:
    """A SIMM sample ending past the image is refused, not truncated."""
    # The last sample declares far more frames than the image holds.
    data = _image(simm=True, frames_override={2: 0x10000})
    image = wvall.parse(data)
    sample = _samples_by_index(image)[2]
    assert sample.frames == 0x10000
    with pytest.raises(wvall.WvallError):
        wvall.pcm_words(
            data,
            sample,
            offset=image.offset,
            region_start=wvall.sample_region_start(image),
        )
    with pytest.raises(sampleconvert.SampleConvertError):
        sampleconvert.to_sds_sample(data, 2, period_ns=22675)
