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

"""Decode the ``SY85WVALL`` wave-memory image inside an SY85 ``.G01``.

The image is a 512 KB snapshot of the SY85 wave RAM.  The interesting part
for the TG500 is the waveform/keymap directory, which a ``.G01`` already
contains:

* 64 eight-character waveform names at ``+0x20``;
* 64 one-byte sample-present flags at ``+0x220``;
* a 128-byte waveform table at ``+0x260``.  Each non-zero 16-bit big-endian
  entry is the *runtime* address of the first sample record of that
  waveform.  The runtime address of the sample directory is ``0xA904``, so
  the file offset is ``value - 0xA904``.  The next non-zero entry (or the end
  of the directory) gives the number of samples in the waveform.
* 30-byte sample records at ``+0x2E0``.  The original key is a plain MIDI
  note at record offset 2.  The base, loop and end fields are the SY85
  ``HML``/``MLH`` 24-bit values; they are decoded for completeness but are
  not needed for the Wave Edit assignment.

The key ranges are implicit in the order of the samples inside a waveform.
For a multi-sample waveform the first sample starts at ``C#-2`` and each
following sample starts at its own original key; each sample ends one
semitone below the next sample's original key, and the last sample ends at
``G8``.  A single-sample waveform covers the whole keyboard.  That is the
rule the SY85/TG500 Wave Edit screen uses and it is exactly what the
Ambient/Techno allocation chart shows, so the chart no longer has to be
transcribed by hand.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "DEFAULT_VOLUME",
    "HIGHEST_KEY",
    "KEYMAP_PAYLOAD_LENGTH",
    "KEY_CODE_STEP",
    "LOOP_FORWARD",
    "LOWEST_KEY",
    "MAX_PITCH_OFFSET",
    "MIN_PITCH_OFFSET",
    "PCM_OFFSET",
    "PITCH_NEUTRAL",
    "PITCH_NEUTRAL_CODE",
    "SAMPLE_FLAG_OFFSET",
    "SAMPLE_RECORD_LENGTH",
    "SAMPLE_TABLE_OFFSET",
    "SIMM_PCM_OFFSET",
    "WAVE_DISK_PCM_OFFSET",
    "WAVE_NAME_LENGTH",
    "WAVE_NAME_OFFSET",
    "WAVE_TABLE_BIAS",
    "WAVE_TABLE_OFFSET",
    "WVALL_SIGNATURES",
    "Keymap",
    "Sample",
    "WaveImage",
    "Waveform",
    "WvallError",
    "find",
    "key_code",
    "keymap_payload",
    "note_name",
    "parse",
    "parse_keymap_payload",
    "pcm_words",
    "pitch_bytes",
    "resolve_period_ns",
    "sample_region_start",
]

#: The signature is normally ``SY85WVALL``; the short form is accepted for
#: the older ``SY85WVAL`` container.
WVALL_SIGNATURES: tuple[bytes, ...] = (b"SY85WVALL", b"SY85WVAL")

#: 64 waveform names, eight bytes each.
WAVE_NAME_OFFSET = 0x20
WAVE_NAME_LENGTH = 8
WAVE_COUNT = 64

#: One present/absent byte per sample.
SAMPLE_FLAG_OFFSET = 0x220
SAMPLE_FLAG_COUNT = 64

#: 64 big-endian runtime addresses, two bytes each.
WAVE_TABLE_OFFSET = 0x260
WAVE_TABLE_SIZE = WAVE_COUNT * 2

#: The sample directory is contiguous 30-byte records.
SAMPLE_TABLE_OFFSET = 0x2E0
SAMPLE_RECORD_LENGTH = 30

#: Offset of the 16-bit rate/sample identity in a 30-byte sample record.
#:
#: Bytes 1-2 of a record are the *only* rate/sample identity in the image.
#: No identity-to-sample-period mapping is confirmed, so the value is exposed
#: as-is and callers must supply an explicit SDS period.
_RATE_IDENTITY_OFFSET = 1

#: PCM data starts this many bytes after the ``SY85WVALL`` signature.
PCM_OFFSET = 0x2000

#: PCM start in volatile/SIMM images, whose sample bases are absolute word
#: addresses rather than word offsets into the PCM area.
#:
#: Source: the non-volatile layout (PCM at ``+0x2000``) is
#: ``docs/WAVE-MEMORY-FINDINGS.md`` section 3.  In the real SY85 corpus the
#: MegaDx7 and ProPiano SIMM sets are twins of their 1 MB non-volatile sets:
#: identical frames, loops and pitches, bases differing by ``0x7C0000``
#: words (lowest SIMM base ``0x7C0000``), and the SIMM PCM stream sits one
#: ``0x1000``-byte header block earlier, at ``+0x1000``, where the NV stream
#: sits at ``+0x2000``.  The Ambient/Techno volatile image has the same
#: absolute bases and its PCM at ``+0x1000`` matches its SDS files, and the
#: Orchestral ``VIOLNSEC`` image (lowest base ``0x7C0000``) overruns a
#: ``+0x2000`` read by exactly the header-block size in words while fitting
#: at ``+0x1000``.  The shift between the layouts is therefore
#: ``(PCM_OFFSET - SIMM_PCM_OFFSET) // 2`` words, from the two PCM offsets
#: above, not a separate constant.
SIMM_PCM_OFFSET = 0x1000

#: A region start at or above this many words cannot be a word offset into
#: non-volatile wave RAM: that memory is at most two 0.5 MB SYEMB06 boards
#: (1 MB, ``docs/SAMPLE-RAM-TODO.md`` section "Hardware"), i.e. half as many
#: 16-bit words.  Such a start is an absolute SIMM/volatile address (the
#: corpus fixtures sit at ``0x7C0000`` words).
_ABSOLUTE_REGION_MIN = 0x80000

#: PCM start on a wave-only Disk2, whose header is compact instead of the
#: directory-sized normal image.
WAVE_DISK_PCM_OFFSET = 0x400

#: Runtime address of ``SAMPLE_TABLE_OFFSET`` in the SY85 wave memory.
WAVE_TABLE_BIAS = 0xA904

#: MIDI note used for the bottom of the first sample's range.
LOWEST_KEY = 1  # C#-2
#: MIDI note used for the top of the last sample's range.
HIGHEST_KEY = 127  # G8

#: Key-code units per semitone in the 16-bit TG500/SY85 key fields.
KEY_CODE_STEP = 256 / 3

#: The neutral pitch code for the TG500 sample bulk.
#:
#: The panel displays ``Pitch = 8202 - wire_code``; ``0x200A`` is Pitch 0.
#: The old stub ``00 14 00 28`` is ``0x1428`` and displays +3042.
PITCH_NEUTRAL = bytes((0x00, 0x20, 0x00, 0x0A))
#: The same neutral pitch as a 16-bit code, the form the sample record uses.
PITCH_NEUTRAL_CODE = 0x200A

#: Largest downward pitch shift a keymap can express, in pitch units.
#:
#: 22.05 kHz is ``994`` units below the 44.1 kHz base and 11.025 kHz is
#: ``1988``.  The limit is what the 16-bit keymap code can hold, not a
#: musical rule: the shift is subtracted from ``PITCH_NEUTRAL_CODE``, so
#: ``PITCH_NEUTRAL_CODE`` units is where the code reaches 0.  Real disks go
#: well past two octaves (OCEAN-1's "DEEP SEA" is 5592 units down, about 5.6
#: octaves, a deep rumble); a shift that would wrap the code into a
#: plausible-looking but wrong pitch is still refused.
MAX_PITCH_OFFSET = PITCH_NEUTRAL_CODE
#: Largest upward shift: the code reaches ``0xFFFF``.
MIN_PITCH_OFFSET = -(0xFFFF - PITCH_NEUTRAL_CODE)


def pitch_bytes(code: int) -> bytes:
    """Encode a 16-bit pitch code as the keymap's four 7-bit bytes.

    ``PITCH_NEUTRAL_CODE`` (``0x200A``) becomes :data:`PITCH_NEUTRAL`.  The
    sample record stores the code as two bytes; the ``0040SA`` keymap stores
    the same value with each byte's high bit in its own 7-bit field.
    """
    if not 0 <= code <= 0xFFFF:
        raise ValueError(f"pitch code {code} is outside 16 bits")
    return _code_bytes(code)


#: Forward loop, normal direction.
LOOP_FORWARD = 0x02
#: Default wire attenuation for a sample's keymap payload.
#:
#: The TG500 panel displays volume as ``127 - attenuation``; wire 0 is full
#: volume and wire 127 is silence.  The WVALL sample record's byte 20 is the
#: SY80-style attenuation field and is ``0x3F`` (63) for this set, so panel
#: volume 64 is the authored level.
DEFAULT_VOLUME = 63
#: Length of the TG500 0040SA keymap payload (SY99 Table 9-2 minus the
#: leading zero byte).
KEYMAP_PAYLOAD_LENGTH = 24

_NOTE_NAMES = (
    "C",
    "C#",
    "D",
    "D#",
    "E",
    "F",
    "F#",
    "G",
    "G#",
    "A",
    "A#",
    "B",
)


class WvallError(ValueError):
    """The buffer is not a readable ``SY85WVALL`` image."""


@dataclass(frozen=True)
class Sample:
    """One sample record from the wave-memory directory."""

    index: int
    original_key: int
    low_key: int
    high_key: int
    base: int
    loop_start: int
    loop_end: int
    frames: int
    raw: bytes

    @property
    def shadowed(self) -> bool:
        """Whether another sample owns this sample's whole key range.

        Key ranges are implicit (each sample runs up to the next sample's
        original key), so two samples with the same original key leave the
        earlier one an empty range: ``low`` one above ``high``.  The disk
        carries such a sample but no key selects it.  Which of the two the
        SY85 really plays is an inference from the rule, not a measurement.
        """
        return self.low_key > self.high_key

    @property
    def timing_valid(self) -> bool:
        """Whether the decoded loop/end fields look like real sample data.

        The layout is the same for every sample; this only checks that the
        decoded fields are in range: a non-negative base, 1..0x80000 frames,
        and 0 <= loop_start <= loop_end <= frames.
        """
        return (
            self.base >= 0
            and 0 < self.frames <= 0x80000
            and 0 <= self.loop_start <= self.loop_end <= self.frames
        )

    @property
    def rate_identity(self) -> int:
        """The record's bytes 1-2, kept for provenance only.

        This is **not** a rate: byte 2 is the original key and byte 1 is a
        sample-kind marker.  Use :attr:`pitch_code` for playback pitch.
        """
        if len(self.raw) < _RATE_IDENTITY_OFFSET + 2:
            raise WvallError(
                f"sample {self.index:02d} record is too short for its "
                f"rate identity ({len(self.raw)} bytes)"
            )
        return int.from_bytes(self.raw[1:3], "big")

    @property
    def pitch_code(self) -> int:
        """The record's 16-bit playback pitch (record bytes 4-5)."""
        if len(self.raw) < 6:
            raise WvallError(
                f"sample {self.index:02d} record is too short for its pitch"
            )
        return int.from_bytes(self.raw[4:6], "big")

    @property
    def pitch_offset(self) -> int:
        """The rate/pitch shift from the 44.1 kHz base, in pitch units.

        A 44.1 kHz record has offset 0; a 22.05 kHz record has 994.  The
        record's own code is ``key_code(original_key) + 125 + offset``, so
        subtracting the key code and the fixed 125 recovers the shift.
        """
        return self.pitch_code - key_code(self.original_key) - 125

    @property
    def keymap_pitch_code(self) -> int:
        """The 16-bit pitch to write into the ``0040SA`` keymap.

        The keymap's ``0x200A`` is neutral and its original-key field already
        supplies the key code, so the shift is applied downwards from neutral.
        A shift outside :data:`MAX_PITCH_OFFSET` is refused because masking it
        would produce a legal-looking but audibly wrong pitch.
        """
        offset = self.pitch_offset
        if not MIN_PITCH_OFFSET <= offset <= MAX_PITCH_OFFSET:
            raise WvallError(
                f"sample {self.index:02d} pitch offset {offset} is outside "
                f"{MIN_PITCH_OFFSET}..{MAX_PITCH_OFFSET}"
            )
        return (PITCH_NEUTRAL_CODE - offset) & 0xFFFF


@dataclass(frozen=True)
class Waveform:
    """A named waveform and the samples assigned to it."""

    index: int
    name: str
    samples: tuple[Sample, ...]

    @property
    def sample_range(self) -> tuple[int, int]:
        """The first and last sample number in the assignment."""
        indices = [sample.index for sample in self.samples]
        return min(indices), max(indices)


@dataclass(frozen=True)
class WaveImage:
    """A decoded ``SY85WVALL`` image."""

    offset: int
    names: tuple[str, ...]
    sample_flags: bytes
    waveforms: tuple[Waveform, ...]
    #: ``(waveform index, reason)`` for each waveform a lenient parse left
    #: out because its directory entry could not be read.
    unreadable: tuple[tuple[int, str], ...] = ()

    @property
    def used_sample_count(self) -> int:
        return sum(1 for flag in self.sample_flags if flag)


def note_name(note: int) -> str:
    """The Yamaha note name for a MIDI note (``C-2`` is 0)."""
    if not 0 <= note <= 127:
        raise ValueError(f"note {note} is outside 0..127")
    return f"{_NOTE_NAMES[note % 12]}{note // 12 - 2}"


def key_code(key: int) -> int:
    """Encode a MIDI key as the TG500/SY85 16-bit key code.

    The code is a pitch-step value: ``C#-2`` is 0 and each semitone is
    ``256/3`` units.  ``127`` (G8) therefore becomes ``0x2A00`` and
    ``71`` (B3) becomes ``0x1755``.
    """
    if not 0 <= key <= HIGHEST_KEY:
        raise ValueError(f"key {key} is outside 0..{HIGHEST_KEY}")
    return round((key - 1) * KEY_CODE_STEP)


def _code_bytes(code: int) -> bytes:
    """Split a 16-bit code into two 7-bit MSB/low pairs.

    The wire format gives each byte its own seven-bit MSB, so a low byte
    such as ``0xAB`` becomes ``01 2B`` rather than being truncated.
    """
    if not 0 <= code <= 0xFFFF:
        raise ValueError(f"key code {code} is outside 16 bits")
    high = (code >> 8) & 0xFF
    low = code & 0xFF
    return bytes((high >> 7, high & 0x7F, low >> 7, low & 0x7F))


def _code_from_bytes(raw: bytes) -> int:
    high = (raw[0] << 7) | raw[1]
    low = (raw[2] << 7) | raw[3]
    return (high << 8) | low


@dataclass(frozen=True)
class Keymap:
    """The editable per-sample fields in a TG500 ``0040SA`` payload."""

    high_code: int
    original_key: int
    pitch: bytes
    loop_mode: int
    volume: int
    low_code: int

    def matches(self, other: Keymap) -> bool:
        """Compare the editable values, ignoring the contextual top-key flag."""
        return (
            (self.high_code & 0x7FFF) == (other.high_code & 0x7FFF)
            and self.original_key == other.original_key
            and self.pitch == other.pitch
            and self.loop_mode == other.loop_mode
            and self.volume == other.volume
            and (self.low_code & 0x7FFF) == (other.low_code & 0x7FFF)
        )


def keymap_payload(
    sample: Sample,
    *,
    volume: int = DEFAULT_VOLUME,
    loop_mode: int = LOOP_FORWARD,
    pitch: bytes = PITCH_NEUTRAL,
    name: bytes | None = None,
) -> bytes:
    """Build the 24-byte TG500 keymap payload for ``sample``.

    The TG500 ignores the eight-byte name field in ``0040SA``, so the
    generated ``SAMPLEnn`` name is only there to keep the frame well formed.
    """
    if not 0 <= volume <= 0x7F:
        raise ValueError(f"volume {volume} is outside 0..127")
    if not 0 <= loop_mode <= 0x7F:
        raise ValueError(f"loop mode {loop_mode} is outside 0..127")
    if len(pitch) != 4 or any(not 0 <= byte <= 0x7F for byte in pitch):
        raise ValueError("pitch must be four 7-bit bytes")
    raw_name = name if name is not None else f"SAMPLE{sample.index + 1:02d}".encode()
    if len(raw_name) > 8:
        raise ValueError("sample name must be at most eight bytes")
    high = key_code(sample.high_key)
    if sample.high_key == HIGHEST_KEY:
        # The TG500/SY85 directory marks the top key (G8) with 0x8000.
        high |= 0x8000
    low = key_code(sample.low_key)
    return bytes(
        raw_name.ljust(8)
        + _code_bytes(high)
        + bytes((sample.original_key,))
        + bytes(pitch)
        + bytes((loop_mode, 0, volume))
        + _code_bytes(low)
    )


def parse_keymap_payload(payload: bytes) -> Keymap:
    """Decode the 24-byte TG500 ``0040SA`` keymap payload."""
    if len(payload) < KEYMAP_PAYLOAD_LENGTH:
        raise WvallError(
            f"keymap payload is {len(payload)} bytes, need {KEYMAP_PAYLOAD_LENGTH}"
        )
    return Keymap(
        high_code=_code_from_bytes(payload[8:12]),
        original_key=payload[12],
        pitch=bytes(payload[13:17]),
        loop_mode=payload[17],
        volume=((payload[18] & 0x7F) << 7) | (payload[19] & 0x7F),
        low_code=_code_from_bytes(payload[20:24]),
    )


def sample_region_start(image: WaveImage) -> int:
    """The lowest sample base in ``image``, as stored.

    Normal and 1 MB non-volatile images start at 0, matching their PCM
    area at :data:`PCM_OFFSET`.  The volatile/SIMM variants keep absolute
    wave-memory addresses instead (around ``0x7C0000`` words in the corpus
    fixtures, whose NV twins start at 0 with bases exactly that much lower),
    so their lowest base is returned as-is and :func:`pcm_words` maps an
    absolute region start to :data:`SIMM_PCM_OFFSET`.  Either way
    ``sample.base - sample_region_start(image)`` is the sample's word
    offset within the PCM stream.
    """
    bases = [sample.base for waveform in image.waveforms for sample in waveform.samples]
    return min(bases) if bases else 0


def resolve_period_ns(sample: Sample, period_ns: int | None = None) -> int:
    """Return an explicit SDS sample period for ``sample``.

    The record does not store a rate as such; its pitch offset is relative to
    the 44.1 kHz base.  This helper therefore never guesses a rate: the
    caller passes ``period_ns`` explicitly (the library's base+pitch policy
    computes one).  The accepted value is the SDS 3x7-bit period field,
    ``1..0x1FFFFF`` nanoseconds.
    """
    if period_ns is None:
        raise WvallError(
            f"sample {sample.index:02d} pitch offset "
            f"{sample.pitch_offset} has no invented period; pass period_ns "
            f"explicitly"
        )
    if not 0 < period_ns <= 0x1FFFFF:
        raise WvallError(
            f"sample {sample.index:02d} period_ns {period_ns} is outside 1..{0x1FFFFF}"
        )
    return period_ns


def find(data: bytes) -> int:
    """Return the offset of the ``SY85WVALL`` signature in ``data``."""
    for signature in WVALL_SIGNATURES:
        offset = data.find(signature)
        if offset >= 0:
            return offset
    raise WvallError("no SY85WVALL image found")


def _decode_name(raw: bytes) -> str:
    if not all(0x20 <= byte <= 0x7F for byte in raw):
        return ""
    return raw.decode("ascii").rstrip()


def _hml(raw: bytes) -> int:
    """Decode a high/mid/low 24-bit value."""
    return (raw[0] << 16) | (raw[1] << 8) | raw[2]


def _mlh(raw: bytes) -> int:
    """Decode a mid/low/high 24-bit value (the SY85 loop-end order)."""
    return (raw[2] << 16) | (raw[0] << 8) | raw[1]


def _key_ranges(samples: list[tuple[int, int, bytes]]) -> list[tuple[int, int]]:
    """Compute ``(low, high)`` for each sample in one waveform.

    ``samples`` is a list of ``(record_index, original_key, raw)`` in the
    order stored in the waveform table.
    """
    ordered = sorted(samples, key=lambda item: item[1])
    keys = [item[1] for item in ordered]
    ranges: list[tuple[int, int]] = []
    for position, key in enumerate(keys):
        low = LOWEST_KEY if position == 0 else key
        high = (keys[position + 1] - 1) if position + 1 < len(keys) else HIGHEST_KEY
        # Equal original keys give the earlier sample an empty range (low is
        # exactly high + 1): that is a shadowed sample, not a corrupt one.
        if low == high + 1 and high >= 0 and low <= 127:
            ranges.append((low, high))
            continue
        if not 0 <= low <= high <= 127:
            raise WvallError(
                f"sample {ordered[position][0]:02d} has an impossible key "
                f"range {low}..{high} (original key {key})"
            )
        ranges.append((low, high))
    return ranges


def _parse_sample(index: int, raw: bytes, low: int, high: int) -> Sample:
    if len(raw) < SAMPLE_RECORD_LENGTH:
        raise WvallError(f"sample {index:02d} record is truncated")
    # The base is a 16-bit word address with an implied zero low byte: wave
    # memory allocates in 256-word (512-byte) blocks.  raw[8] is the high byte
    # of the loop-start field, not the base's low byte; reading it as part of
    # the base shortened every sample from 32 upward by one word per 0x100.
    base = int.from_bytes(raw[6:8], "big") << 8
    loop_start = _hml(raw[8:11]) - base + 1
    loop_end = _mlh(raw[11:14]) - base
    frames = _hml(raw[14:17]) - base + 1
    return Sample(
        index=index,
        original_key=raw[2],
        low_key=low,
        high_key=high,
        base=base,
        loop_start=loop_start,
        loop_end=loop_end,
        frames=frames,
        raw=raw,
    )


def _read_waveform(  # noqa: PLR0913, PLR0917 -- one directory entry's coordinates
    data: bytes,
    offset: int,
    name: str,
    wave_index: int,
    start: int,
    end: int,
    directory_end: int,
) -> Waveform:
    """Decode one waveform's sample records from the directory."""
    if (
        start < SAMPLE_TABLE_OFFSET
        or end > directory_end
        or end <= start
        or (start - SAMPLE_TABLE_OFFSET) % SAMPLE_RECORD_LENGTH
        or (end - SAMPLE_TABLE_OFFSET) % SAMPLE_RECORD_LENGTH
    ):
        raise WvallError(
            f"waveform {wave_index:02d} points outside the sample "
            f"directory ({start:#x}..{end:#x})"
        )
    first = (start - SAMPLE_TABLE_OFFSET) // SAMPLE_RECORD_LENGTH
    last = (end - SAMPLE_TABLE_OFFSET) // SAMPLE_RECORD_LENGTH
    records = [
        (
            sample_index,
            data[
                offset
                + SAMPLE_TABLE_OFFSET
                + sample_index * SAMPLE_RECORD_LENGTH : offset
                + SAMPLE_TABLE_OFFSET
                + (sample_index + 1) * SAMPLE_RECORD_LENGTH
            ],
        )
        for sample_index in range(first, last)
    ]
    # Stable: samples sharing an original key stay in directory order.
    records.sort(key=lambda item: item[1][2])
    ranges = _key_ranges([(sample_index, raw[2], raw) for sample_index, raw in records])
    samples = tuple(
        _parse_sample(sample_index, raw, low, high)
        for (sample_index, raw), (low, high) in zip(records, ranges, strict=True)
    )
    return Waveform(index=wave_index, name=name, samples=samples)


def parse(data: bytes, offset: int | None = None, *, strict: bool = True) -> WaveImage:
    """Decode a WVALL image from ``data``.

    ``data`` may be a bare ``SY85WVALL`` image or a whole ``.G01``; when
    ``offset`` is omitted the signature is located automatically.

    By default one unreadable waveform fails the whole image.  With
    ``strict=False`` that waveform is left out and listed in
    :attr:`WaveImage.unreadable` instead, so a disk with one bad waveform
    still yields the others.  Damage to the image as a whole (signature,
    directory size) always raises.
    """
    if offset is None:
        offset = find(data)
    if not any(data.startswith(sig, offset) for sig in WVALL_SIGNATURES):
        raise WvallError(f"no SY85WVALL signature at offset {offset:#x}")
    if len(data) < offset + SAMPLE_TABLE_OFFSET:
        raise WvallError("WVALL image is too short for its directory")

    names = tuple(
        _decode_name(
            data[
                offset + WAVE_NAME_OFFSET + i * WAVE_NAME_LENGTH : offset
                + WAVE_NAME_OFFSET
                + (i + 1) * WAVE_NAME_LENGTH
            ]
        )
        for i in range(WAVE_COUNT)
    )
    flag_start = offset + SAMPLE_FLAG_OFFSET
    flags = bytes(data[flag_start : flag_start + SAMPLE_FLAG_COUNT])
    present_indices = [index for index, flag in enumerate(flags) if flag]
    record_count = (max(present_indices) + 1) if present_indices else SAMPLE_FLAG_COUNT
    directory_end = SAMPLE_TABLE_OFFSET + record_count * SAMPLE_RECORD_LENGTH
    if len(data) < offset + directory_end:
        raise WvallError("WVALL image is too short for its sample records")

    table = [
        int.from_bytes(
            data[
                offset + WAVE_TABLE_OFFSET + i * 2 : offset
                + WAVE_TABLE_OFFSET
                + (i + 1) * 2
            ],
            "big",
        )
        for i in range(WAVE_COUNT)
    ]
    used = [(i, value) for i, value in enumerate(table) if value]
    if not used:
        return WaveImage(offset=offset, names=names, sample_flags=flags, waveforms=())

    # The directory's runtime address depends on the wave-memory size.  A
    # 1 MB image (e.g. ProPiano) uses a different bias from the 512 KB sets.
    # Infer it from the first used waveform and the first used sample record.
    _first_wave_index, first_runtime = used[0]
    first_sample_index = present_indices[0] if present_indices else 0
    inferred_bias = first_runtime - (
        SAMPLE_TABLE_OFFSET + first_sample_index * SAMPLE_RECORD_LENGTH
    )
    bias = inferred_bias if inferred_bias > 0 else WAVE_TABLE_BIAS

    waveforms: list[Waveform] = []
    unreadable: list[tuple[int, str]] = []
    for position, (wave_index, runtime) in enumerate(used):
        next_runtime = (
            used[position + 1][1] if position + 1 < len(used) else bias + directory_end
        )
        try:
            waveforms.append(
                _read_waveform(
                    data,
                    offset,
                    names[wave_index],
                    wave_index,
                    runtime - bias,
                    next_runtime - bias,
                    directory_end,
                )
            )
        except WvallError as exc:
            if strict:
                raise
            unreadable.append((wave_index, str(exc)))

    return WaveImage(
        offset=offset,
        names=names,
        sample_flags=flags,
        waveforms=tuple(waveforms),
        unreadable=tuple(unreadable),
    )


def _pcm_like(data: bytes, start: int, end: int) -> bool:
    """Whether ``data[start:end]`` looks like 16-bit PCM rather than padding.

    An empty wave image is zero-filled and an erased one repeats a single
    value, while real PCM has many non-zero words with a wide spread of
    values.  Require both a minimum density and a minimum variety, so a
    merely non-zero header or fill pattern does not pass.
    """
    window = data[start:end]
    if len(window) != end - start:
        return False
    words = [
        int.from_bytes(window[i : i + 2], "big") for i in range(0, len(window) - 1, 2)
    ]
    non_zero = [word for word in words if word]
    return len(non_zero) * 8 >= len(words) and len(set(non_zero)) >= 16


def is_wave_only_disk(data: bytes) -> bool:
    """Whether ``data`` is a wave-data disk with no waveform directory.

    The second disk of a 1 MB two-disk set (e.g. ProPiano Disk2) carries only
    PCM after a compact ``0x400``-byte header: its flags and waveform table
    are all zero and the space up to the normal ``PCM_OFFSET`` is PCM, not
    zero padding.  That PCM requirement separates it from an ordinary empty
    WVALL image, which has the same empty directory but is zero-filled.
    """
    if not any(data.startswith(sig, 0) for sig in WVALL_SIGNATURES):
        return False
    if len(data) < PCM_OFFSET:
        return False
    flags = data[SAMPLE_FLAG_OFFSET : SAMPLE_FLAG_OFFSET + SAMPLE_FLAG_COUNT]
    table = data[WAVE_TABLE_OFFSET : WAVE_TABLE_OFFSET + WAVE_COUNT * 2]
    return (
        not any(flags)
        and not any(table)
        and _pcm_like(data, WAVE_DISK_PCM_OFFSET, PCM_OFFSET)
    )


def wave_disk_pcm_offset(data: bytes) -> int:
    """The PCM start of a wave-only disk, or the normal WVALL PCM offset."""
    return WAVE_DISK_PCM_OFFSET if is_wave_only_disk(data) else PCM_OFFSET


def combine_disks(
    primary: bytes, secondary: bytes, *, strict: bool = True
) -> tuple[bytes, WaveImage]:
    """Combine a 1 MB set's directory disk and its wave-data disk.

    ``primary`` (Disk1) contains the embedded ``SY85WVALL`` directory and the
    first part of the PCM.  ``secondary`` (Disk2) is a wave-only disk whose
    PCM continues immediately after Disk1's PCM.  The returned buffer starts
    at the primary's WVALL signature, so its PCM is at the normal
    ``PCM_OFFSET`` and sample bases address the concatenated stream.

    This assumes the primary's WVALL image runs exactly to the end of the
    file: trailing padding or container bytes are taken as PCM and shift
    Disk2's data, corrupting every sample that crosses the boundary.  The
    image has no length field to verify that, so the only check made here is
    that the primary has PCM after its directory.  Disk1 must be passed whole
    and untrimmed.
    """
    image = parse(primary, strict=strict)
    if not image.waveforms and not image.unreadable:
        raise WvallError("the primary disk has no waveform directory")
    if len(primary) - image.offset < PCM_OFFSET:
        raise WvallError("the primary disk has no PCM after its waveform directory")
    if not is_wave_only_disk(secondary):
        raise WvallError("the secondary disk is not a wave-only SY85WVALL file")
    start = wave_disk_pcm_offset(secondary)
    combined = primary[image.offset :] + secondary[start:]
    return combined, parse(combined, strict=strict)


def pcm_words(
    data: bytes,
    sample: Sample,
    *,
    offset: int | None = None,
    region_start: int = 0,
) -> tuple[int, ...]:
    """Decode one sample's PCM as signed 16-bit big-endian words.

    The PCM area is mono 16-bit signed big-endian and begins after the
    ``SY85WVALL`` signature: at :data:`PCM_OFFSET` in normal and
    non-volatile images and at :data:`SIMM_PCM_OFFSET` in volatile/SIMM
    images (see that constant for the fixture evidence).  Sample ``base``
    is in frames, so its first word is at
    ``offset + pcm_offset + 2 * (base - region_start)``, where
    ``pcm_offset`` is selected by ``region_start``: an absolute start at or
    above :data:`_ABSOLUTE_REGION_MIN` words (around ``0x7C0000`` in the
    fixtures, far beyond the 1 MB NV word capacity) selects
    :data:`SIMM_PCM_OFFSET`, otherwise :data:`PCM_OFFSET`.  ``region_start``
    is the image's lowest base (see :func:`sample_region_start`).  A sample
    whose range would run past the end of ``data`` raises instead of being
    truncated.  An empty sample (``frames == 0``) decodes to ``()``.
    """
    if offset is None:
        offset = find(data)
    if not any(data.startswith(sig, offset) for sig in WVALL_SIGNATURES):
        raise WvallError(f"no SY85WVALL signature at offset {offset:#x}")
    if sample.base < 0:
        raise WvallError(
            f"sample {sample.index:02d} has negative base {sample.base} "
            f"({sample.frames} frames)"
        )
    relative = sample.base - region_start
    if relative < 0:
        raise WvallError(
            f"sample {sample.index:02d} base {sample.base} is below the "
            f"image's first base {region_start}"
        )
    if sample.frames < 0:
        raise WvallError(
            f"sample {sample.index:02d} has negative frame count "
            f"{sample.frames} (base {sample.base})"
        )
    if sample.frames == 0:
        return ()
    pcm_offset = SIMM_PCM_OFFSET if region_start >= _ABSOLUTE_REGION_MIN else PCM_OFFSET
    start = offset + pcm_offset + 2 * relative
    end = start + 2 * sample.frames
    if start < 0 or end > len(data):
        raise WvallError(
            f"sample {sample.index:02d} PCM range {start:#x}..{end:#x} "
            f"(base {sample.base:#x}, {sample.frames} frames) is outside "
            f"the {len(data):#x}-byte image"
        )
    return tuple(
        int.from_bytes(data[i : i + 2], "big", signed=True)
        for i in range(start, end, 2)
    )
