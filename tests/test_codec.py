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

"""The codec's kind table, name decoding, masks and fingerprints.

The codec is the project's half of :mod:`vinsynlib.syxdb`: it names the four
TG500 sound kinds, decodes the eight-byte name at E2's bulk 73..80 and masks
exactly that field, so a rename is not a new sound. Every width and every
offset is derived from :mod:`tg500.dumps`; these tests prove the delegation,
walk every masked bit, and show that a change inside the name is invisible to
the sound digest while a change outside it is not.

No real data directory, hardware or MIDI is touched.
"""

from __future__ import annotations

import pytest

from tg500 import bundle, dumps, params
from tg500.codec import FX_RUNS, KINDS, Tg500Codec
from vinsynlib.syxdb import extra_digest, masked_sound, sound_digest, tier

#: Every kind the codec declares, in E2's appended Table 1 order.
ALL_KINDS = ("voice", "drum", "performance", "multi")


def width(kind: str) -> int:
    """The declared payload width for ``kind``, from the dump table."""
    for candidate, length in dumps.FORMATS.values():
        if candidate == kind and length is not None:
            return length
    raise AssertionError(f"no width for {kind!r}")


def record(kind: str, name: str = "GlassPad") -> bytes:
    """A synthetic record of ``kind`` carrying an invented encoded name."""
    data = bytearray((index * 7 + 3) & 0x7F for index in range(width(kind)))
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def renamed(record_bytes: bytes) -> bytes:
    """The same record under a different eight-character name."""
    data = bytearray(record_bytes)
    data[dumps.NAME_SLICE] = dumps.encode_name("Renamed")
    return bytes(data)


def flipped(record_bytes: bytes, index: int) -> bytes:
    """The same record with one bit toggled in byte ``index``."""
    data = bytearray(record_bytes)
    data[index] ^= 0x01
    return bytes(data)


def masked_runs(kind: str) -> tuple[tuple[int, int], ...]:
    """The name run plus, for a layered kind, its reference runs."""
    runs = [(dumps.NAME_OFFSET * 8, dumps.NAME_LENGTH * 8)]
    runs.extend(bundle.reference_mask_runs(kind))
    return tuple(runs)


def mask_bytes(kind: str) -> set[int]:
    """The byte indexes any part of the mask touches."""
    return {start // 8 for start, _width in masked_runs(kind)}


def mask_bits(kind: str) -> set[int]:
    return {
        bit for start, width in masked_runs(kind) for bit in range(start, start + width)
    }


@pytest.fixture
def codec() -> Tg500Codec:
    return Tg500Codec()


# --- kind vocabulary ---------------------------------------------------------


def test_kinds_are_the_four_named_sound_groups(codec: Tg500Codec) -> None:
    assert tuple(KINDS) == ALL_KINDS
    assert tuple(codec.kinds) == ALL_KINDS


def test_setup_is_not_a_library_kind(codec: Tg500Codec) -> None:
    # A setup record is a configuration, not a sound, and E2 gives it no
    # name row; hashing eight of its parameters as a "name" would hide real
    # setup differences.
    assert dumps.SETUP not in codec.kinds
    assert dumps.FMT_SETUP in dumps.FORMATS


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_kind_width_matches_the_dump_table(codec: Tg500Codec, kind: str) -> None:
    assert codec.kinds[kind].record_bytes == width(kind)
    assert codec.kinds[kind].name == kind


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_every_declared_width_is_distinct(codec: Tg500Codec, kind: str) -> None:
    # vinsynlib resolves a bare record's kind by its exact width; two kinds
    # of one width would make that resolution ambiguous and refuse.
    others = {codec.kinds[other].record_bytes for other in ALL_KINDS if other != kind}
    assert codec.kinds[kind].record_bytes not in others


# --- names -------------------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_name_decodes_at_the_bulk_table_offset(codec: Tg500Codec, kind: str) -> None:
    data = record(kind, "ZEBRA")
    assert codec.name(data, kind) == "ZEBRA"
    assert dumps.decode_name(data[dumps.NAME_SLICE]) == "ZEBRA"


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_name_keeps_leading_centring(codec: Tg500Codec, kind: str) -> None:
    data = record(kind, "  OX")
    assert codec.name(data, kind) == "  OX"


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_name_strips_only_trailing_spaces(codec: Tg500Codec, kind: str) -> None:
    data = bytearray(record(kind))
    data[dumps.NAME_SLICE] = b"AB CD   "
    assert codec.name(bytes(data), kind) == "AB CD"


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_an_all_space_name_decodes_empty(codec: Tg500Codec, kind: str) -> None:
    data = bytearray(record(kind))
    data[dumps.NAME_SLICE] = b"        "
    assert codec.name(bytes(data), kind) == ""


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_name_refuses_an_undeclared_kind(codec: Tg500Codec, kind: str) -> None:
    with pytest.raises(ValueError, match="unknown record kind"):
        codec.name(record(kind), "setup")


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_name_refuses_a_wrong_width(codec: Tg500Codec, kind: str) -> None:
    with pytest.raises(ValueError, match=f"a {kind} record is {width(kind)} bytes"):
        codec.name(record(kind)[:-1], kind)
    with pytest.raises(ValueError, match=f"a {kind} record is {width(kind)} bytes"):
        codec.name(record(kind) + b"\x00", kind)


# --- the sound mask ----------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_mask_is_the_name_and_for_layers_the_references(
    codec: Tg500Codec, kind: str
) -> None:
    assert codec.sound_mask(kind).ranges == masked_runs(kind)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_mask_bits_are_the_expected_runs(codec: Tg500Codec, kind: str) -> None:
    assert set(codec.sound_mask(kind).bits()) == mask_bits(kind)
    assert len(codec.sound_mask(kind)) == len(mask_bits(kind))


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_mask_refuses_an_undeclared_kind(codec: Tg500Codec, kind: str) -> None:
    with pytest.raises(ValueError, match="unknown record kind"):
        codec.sound_mask("setup")


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_there_is_no_remap_or_fx_tier(codec: Tg500Codec, kind: str) -> None:
    assert codec.extra_mask(kind) is None
    assert codec.fx_bytes(record(kind), kind) is None


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_masked_sound_clears_only_the_mask(codec: Tg500Codec, kind: str) -> None:
    original = record(kind)
    masked = masked_sound(original, kind, codec)
    expected = bytearray(original)
    for bit in mask_bits(kind):
        expected[bit >> 3] &= ~(1 << (bit & 7))
    assert masked == bytes(expected)
    assert masked[dumps.NAME_SLICE] == bytes(dumps.NAME_LENGTH)


@pytest.mark.parametrize("kind", ("performance", "multi"))
def test_reference_bits_do_not_change_the_sound_digest(
    codec: Tg500Codec, kind: str
) -> None:
    original = record(kind)
    data = bytearray(original)
    # The first reference run starts at the layer/part bank byte.
    start = codec.sound_mask(kind).ranges[1][0]
    data[start >> 3] ^= 1 << (start & 7)
    assert sound_digest(original, kind, codec) == sound_digest(bytes(data), kind, codec)


@pytest.mark.parametrize("kind", ("performance", "multi"))
def test_switch_bits_still_change_the_sound_digest(
    codec: Tg500Codec, kind: str
) -> None:
    original = record(kind)
    data = bytearray(original)
    # The layer/part switch is the top bit of the voice-number low byte,
    # which the mask deliberately leaves alone.
    runs = codec.sound_mask(kind).ranges
    voice_low = next(start for start, width in runs if width in (6, 7))
    data[voice_low >> 3] ^= 0x80
    assert sound_digest(original, kind, codec) != sound_digest(bytes(data), kind, codec)


# --- fingerprints ------------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_a_rename_keeps_the_sound_digest(codec: Tg500Codec, kind: str) -> None:
    original = record(kind, "Alpha")
    same = renamed(original)
    assert sound_digest(original, kind, codec) == sound_digest(same, kind, codec)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_an_edit_outside_the_name_changes_the_sound_digest(
    codec: Tg500Codec, kind: str
) -> None:
    original = record(kind)
    # The byte before the name field is a real parameter for every kind.
    assert sound_digest(original, kind, codec) != sound_digest(
        flipped(original, dumps.NAME_OFFSET - 1), kind, codec
    )


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_an_edit_inside_the_name_is_the_only_silent_one(
    codec: Tg500Codec, kind: str
) -> None:
    original = record(kind)
    for bit in mask_bits(kind):
        data = bytearray(original)
        data[bit >> 3] ^= 1 << (bit & 7)
        assert sound_digest(original, kind, codec) == sound_digest(
            bytes(data), kind, codec
        )


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_extra_digest_is_empty_without_a_remap_tier(
    codec: Tg500Codec, kind: str
) -> None:
    assert extra_digest(record(kind), kind, codec) == ""


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_tier_calls_two_names_the_same_sound(codec: Tg500Codec, kind: str) -> None:
    assert tier(record(kind, "Alpha"), record(kind, "Beta"), codec) == "full"


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_tier_refuses_two_different_sounds(codec: Tg500Codec, kind: str) -> None:
    with pytest.raises(ValueError, match="sounds differ"):
        tier(record(kind), flipped(record(kind), 0), codec)


def test_tier_refuses_records_of_different_kinds(codec: Tg500Codec) -> None:
    with pytest.raises(ValueError, match="different kinds"):
        tier(record("voice"), record("drum"), codec)


# --- the library's FX tier ---------------------------------------------------

#: A byte inside every kind's effect block (bulk 17: an effect1 parameter row
#: for a voice, an effect parameter for the other kinds) and one reserved byte
#: that is not an effect setting.
FX_BYTE = 17
RESERVED_BYTE = 0


@pytest.fixture
def fx_codec() -> Tg500Codec:
    return Tg500Codec(fx_tier=True)


def _fx_offsets(kind: str) -> set[int]:
    return {
        offset
        for start, count in FX_RUNS[kind]
        for offset in range(start, start + count)
    }


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_fx_runs_cover_exactly_the_named_effect_rows(kind: str) -> None:
    """The hand-kept byte runs must agree with E2's parameter tables.

    Every named, non-reserved ``effect...`` row of the common block is inside
    a run, and no other named parameter is -- so an edit to a table cannot
    silently hide a real sound change behind the FX tier.
    """
    table = {
        "voice": params.VOICE,
        "drum": params.DRUM,
        "performance": params.PERF,
        "multi": params.MULTI,
    }[kind]
    covered = _fx_offsets(kind)
    for row in table.rows:
        if row.bulk is None or row.subgroup != 0 or row.reserved:
            continue
        offsets = {row.bulk} | ({row.bulk_hi} if row.bulk_hi is not None else set())
        is_effect = row.name.lower().startswith("effect")
        if is_effect:
            assert offsets <= covered, f"{row.name} at {offsets} is not covered"
        elif not row.unknown:
            assert not offsets & covered, f"{row.name} at {offsets} is wrongly FX"
    name_bytes = set(range(dumps.NAME_OFFSET, dumps.NAME_OFFSET + dumps.NAME_LENGTH))
    assert not covered & name_bytes
    assert RESERVED_BYTE not in covered


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_the_default_codec_is_exact_about_effects(codec: Tg500Codec, kind: str) -> None:
    original = record(kind)
    assert codec.fx_bytes(original, kind) is None
    assert sound_digest(original, kind, codec) != sound_digest(
        flipped(original, FX_BYTE), kind, codec
    )


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_fx_tier_ignores_only_effects_and_the_name(
    fx_codec: Tg500Codec, kind: str
) -> None:
    original = record(kind)
    digest = sound_digest(original, kind, fx_codec)
    assert sound_digest(flipped(original, FX_BYTE), kind, fx_codec) == digest
    assert sound_digest(renamed(original), kind, fx_codec) == digest
    # A reserved byte and a byte outside the effect block are still sound.
    assert sound_digest(flipped(original, RESERVED_BYTE), kind, fx_codec) != digest
    # Byte 81 follows the name: neither an effect byte nor a masked pointer.
    outside = dumps.NAME_OFFSET + dumps.NAME_LENGTH
    assert outside not in _fx_offsets(kind)
    assert outside not in {bit >> 3 for bit in mask_bits(kind)}
    assert sound_digest(flipped(original, outside), kind, fx_codec) != digest


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_fx_bytes_report_the_effect_block(fx_codec: Tg500Codec, kind: str) -> None:
    original = record(kind)
    fx = fx_codec.fx_bytes(original, kind)
    assert fx is not None
    assert len(fx) == sum(count for _start, count in FX_RUNS[kind])
    assert fx != fx_codec.fx_bytes(flipped(original, FX_BYTE), kind)
    assert fx == fx_codec.fx_bytes(renamed(original), kind)
    assert fx == fx_codec.fx_bytes(flipped(original, RESERVED_BYTE), kind)


def test_fx_bytes_refuse_a_wrong_width_or_kind(fx_codec: Tg500Codec) -> None:
    with pytest.raises(ValueError):
        fx_codec.fx_bytes(b"short", "voice")
    with pytest.raises(ValueError):
        fx_codec.fx_bytes(record("voice"), "setup")
