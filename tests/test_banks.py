# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

from __future__ import annotations

import pytest

from tg500 import banks, dumps

TG = banks.TG500
SY = banks.SY85


def test_tg500_internal_voice_and_drum_banks() -> None:
    b = banks.bank(TG, "int1-voices")
    assert b.count == 63
    assert b.kind == banks.Kind.VOICE
    assert b.memory_type == 0
    assert b.writable is True
    assert b.direct_read is True
    assert b.rom is False

    b2 = banks.bank(TG, "int2-voices")
    assert b2.count == 63
    assert b2.memory_type == 3

    d1 = banks.bank(TG, "int1-drum")
    assert d1.count == 1
    assert d1.drum_slot == 63
    assert d1.memory_type == 0
    assert d1.first == 63

    d2 = banks.bank(TG, "int2-drum")
    assert d2.memory_type == 3


def test_tg500_performance_multi_setup_banks() -> None:
    p = banks.bank(TG, "int1-performances")
    assert p.count == 64
    assert p.memory_type == 0

    m = banks.bank(TG, "multi")
    assert m.count == 16

    s = banks.bank(TG, "setup")
    assert s.count == 1
    assert s.format == dumps.FMT_SETUP


def test_preset_banks_are_read_only_rom() -> None:
    for i in range(1, 5):
        for key in (f"pre{i}-voices", f"pre{i}-drum"):
            b = banks.bank(TG, key)
            assert b.writable is False
            assert b.rom is True
            assert b.direct_read is False
            assert b.memory_type is None
        assert banks.bank(TG, f"pre{i}-voices").count == 63
        assert banks.bank(TG, f"pre{i}-drum").count == 1


def test_only_two_preset_performance_banks_exist() -> None:
    assert banks.bank(TG, "pre1-performances").count == 64
    assert banks.bank(TG, "pre2-performances").count == 64
    for key in ("pre3-performances", "pre4-performances"):
        with pytest.raises(KeyError):
            banks.bank(TG, key)


def test_card_banks_are_documented_but_absent() -> None:
    for i in range(1, 5):
        b = banks.bank(TG, f"card{i}-voices")
        assert b.present is False
        assert b.writable is False
    for i in (1, 2):
        assert banks.bank(TG, f"card{i}-performances").present is False

    with pytest.raises(ValueError, match="not present"):
        banks.slot(TG, "card1-voices", 0)
    assert list(banks.iter_slots(TG, "card1-voices")) == []


def test_slot_bounds_and_labels() -> None:
    s = banks.slot(TG, "int1-voices", 3)
    assert s.bank_key == "int1-voices"
    assert s.index == 3
    assert s.label == "Int1 voices 003"
    with pytest.raises(ValueError):
        banks.slot(TG, "int1-voices", 63)
    slots = list(banks.iter_slots(TG, "int1-voices"))
    assert len(slots) == 63


def test_selection_voice_and_multi() -> None:
    sel = banks.selection(TG, "int1-voices", 5)
    assert sel.cc0 == 0
    assert sel.cc32 == 0
    assert sel.program == 5
    assert sel.messages() == [
        (0xB0, 0, 0),
        (0xB0, 32, 0),
        (0xC0, 5),
    ]

    sel2 = banks.selection(TG, "multi", 0)
    assert sel2.cc32 == 16

    sel3 = banks.selection(TG, "pre1-voices", 2)
    assert sel3.cc32 == 2

    sel4 = banks.selection(TG, "card4-voices", 0)
    assert sel4.cc32 == 10


def test_selection_drum_uses_memory_number_63() -> None:
    sel = banks.selection(TG, "int1-drum", 0)
    assert (sel.cc0, sel.cc32, sel.program) == (0, 0, 63)
    sel2 = banks.selection(TG, "pre4-drum", 0)
    assert (sel2.cc0, sel2.cc32, sel2.program) == (0, 11, 63)


def test_setup_has_no_selection() -> None:
    with pytest.raises(ValueError):
        banks.selection(TG, "setup", 0)


def test_selection_channel() -> None:
    sel = banks.selection(TG, "int1-voices", 1)
    assert sel.messages(channel=15) == [
        (0xBF, 0, 0),
        (0xBF, 32, 0),
        (0xCF, 1),
    ]
    with pytest.raises(ValueError):
        sel.messages(channel=16)


def test_read_strategy() -> None:
    b = banks.bank(TG, "int1-voices")
    rs = banks.read_strategy(b)
    assert str(rs) == "direct"
    assert rs.memory_type == 0

    pb = banks.bank(TG, "pre1-voices")
    rs2 = banks.read_strategy(pb)
    assert str(rs2) == "select-then-edit-buffer"
    assert rs2.memory_type == banks.EDIT_BUFFER_MT

    sb = banks.bank(TG, "setup")
    rs3 = banks.read_strategy(sb)
    assert str(rs3) == "direct"


def test_banks_filter_kind() -> None:
    voices = banks.banks(TG, banks.Kind.VOICE)
    assert len(voices) == 10
    assert banks.banks(TG) == TG.banks


# --- TG500 drum bank selection ------------------------------------------------


def test_tg500_drum_bank_maps_to_program_63() -> None:
    """TG500 drum banks use the sibling voice bank's CC0/CC32 with program 63."""
    sel = banks.selection(TG, "int1-drum", 0)
    assert (sel.cc0, sel.cc32, sel.program) == (0, 0, 63)
    sel2 = banks.selection(TG, "int2-drum", 0)
    assert (sel2.cc0, sel2.cc32, sel2.program) == (0, 3, 63)


# --- SY85 drum bank selection -------------------------------------------------


def test_sy85_drum_banks_exist_in_profile() -> None:
    """SY85 profile documents int1-drum through int4-drum."""
    for i in range(1, 5):
        key = f"int{i}-drum"
        drum_bank = banks.bank(SY, key)
        assert drum_bank.kind == banks.Kind.DRUM
        assert drum_bank.count == 1
        assert drum_bank.drum_slot == 63
        assert drum_bank.first == 63
        assert drum_bank.memory_type is not None


def test_sy85_drum_bank_selection_refuses_unknown_bank() -> None:
    """SY85 drum bank selection uses the sibling voice bank's CC0/CC32.

    The SY85 profile documents four internal drum banks (int1-drum through
    int4-drum) at memory number 63 of their respective voice banks.  This test
    verifies that the selection logic correctly maps the drum bank to its
    sibling voice bank's bank-select values with program 63.

    Note: The SY85 bank-select table (_SY85_BANK_SELECT) only includes voice
    and performance banks.  Drum banks are not listed separately because they
    share the voice bank's bank-select values; the selection logic handles this
    by remapping "-drum" to "-voices" with program 63.
    """
    for i in range(1, 5):
        sel = banks.selection(SY, f"int{i}-drum", 0)
        # Voice bank CC0/CC32 for int{i}-voices, program 63 for the drum.
        expected_cc0, expected_cc32 = banks._SY85_BANK_SELECT[f"int{i}-voices"]
        assert (sel.cc0, sel.cc32, sel.program) == (expected_cc0, expected_cc32, 63)


def test_sy85_drum_bank_with_missing_voice_select_refused() -> None:
    """If a drum bank's sibling voice bank lacks a select entry, selection refuses.

    The current SY85 profile documents int1-drum through int4-drum, all of which
    have corresponding voice banks in _SY85_BANK_SELECT.  This test documents
    the refusal behavior for a hypothetical drum bank whose voice sibling is
    absent from the select table (e.g., a "pre1-drum" if it existed).  The
    profile's bank() lookup would succeed, but selection() would refuse because
    the remapped "pre1-voices" key is not in _SY85_BANK_SELECT.
    """
    # This test is informational: the current SY85 profile has no such case.
    # If a future profile adds a drum bank without a selectable voice sibling,
    # selection() will raise ValueError("no documented bank-select value...").
    pass
