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

"""Convert one decoded WVALL sample into an SDS sample without guessing.

The SY85 wave-memory record has no confirmed mapping from its rate identity
to a sample period, so :func:`to_sds_sample` requires an explicit
``period_ns`` and never derives one from the record bytes.  Samples 0..31 use
the verified record layout; samples 32 and later use a second, unverified
layout in the captured corpus, so they are refused rather than converted with
guessed loop or PCM fields.  The loop fields are carried through exactly as
captured: the SDS format allows a loop end at or beyond the frame count.
"""

from __future__ import annotations

from tg500 import sds, wvall

__all__ = [
    "VERIFIED_SAMPLE_LIMIT",
    "SampleConvertError",
    "to_sds_sample",
]

#: Sample numbers below this use the verified record layout.
VERIFIED_SAMPLE_LIMIT = 32


class SampleConvertError(ValueError):
    """A WVALL sample cannot be converted to SDS without guessing."""


def _find_sample(image: wvall.WaveImage, number: int) -> wvall.Sample:
    for waveform in image.waveforms:
        for sample in waveform.samples:
            if sample.index == number:
                return sample
    raise SampleConvertError(f"sample {number} is not present in the WVALL image")


def to_sds_sample(  # noqa: PLR0913 - the callers set every SDS field
    data: bytes,
    number: int,
    *,
    period_ns: int | None = None,
    channel: int = 0,
    loop_type: int = sds.LOOP_FORWARD,
    offset: int | None = None,
) -> sds.SdsSample:
    """Convert sample ``number`` from a WVALL image to an SDS sample.

    ``data`` may be a bare ``SY85WVALL`` image or a ``.G01`` containing one;
    ``offset`` is the optional signature offset and is auto-found otherwise.
    Samples 0..31 use the verified record layout; samples 32 and later are
    refused because their PCM and loop fields cannot be trusted.  Every field
    that cannot be decoded with confidence is refused with
    :class:`SampleConvertError` instead of being guessed or clamped; the loop
    fields are carried through as captured, so their end may exceed the frame
    count.
    """
    image = wvall.parse(data, offset)
    sample = _find_sample(image, number)
    if number >= VERIFIED_SAMPLE_LIMIT:
        raise SampleConvertError(
            f"sample {number} uses the unverified record layout of samples "
            f"{VERIFIED_SAMPLE_LIMIT} and above; its PCM and loop fields "
            f"cannot be trusted"
        )
    if sample.base < 0:
        raise SampleConvertError(
            f"sample {number} has negative frame base {sample.base}; "
            f"refusing to convert"
        )
    if sample.base % 2 != 0:
        raise SampleConvertError(
            f"sample {number} has odd frame base {sample.base}; PCM is 16-bit "
            f"so its first word is not byte-aligned"
        )
    if sample.frames <= 0:
        raise SampleConvertError(
            f"sample {number} has {sample.frames} frames at base {sample.base}; "
            f"refusing to convert"
        )
    try:
        resolved_period = wvall.resolve_period_ns(sample, period_ns)
    except wvall.WvallError as exc:
        raise SampleConvertError(str(exc)) from exc
    words = wvall.pcm_words(data, sample, offset=image.offset)
    frames = len(words)
    if not 0 <= sample.loop_start <= sample.loop_end <= 0x1FFFFF:
        raise SampleConvertError(
            f"sample {number} loop {sample.loop_start}..{sample.loop_end} is "
            f"outside the SDS loop field range 0..0x1FFFFF"
        )
    if not 0 < frames <= 0x1FFFFF:
        raise SampleConvertError(
            f"sample {number} has {frames} frames, outside the SDS field "
            f"range 1..0x1FFFFF"
        )
    header = sds.SampleHeader(
        channel=channel,
        number=number,
        bits=16,
        period_ns=resolved_period,
        frames=frames,
        loop_start=sample.loop_start,
        loop_end=sample.loop_end,
        loop_type=loop_type & 0x7F,
    )
    return sds.SdsSample(header=header, words=words)
