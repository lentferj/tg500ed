# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

from __future__ import annotations

import pytest

from tg500 import banks, dumps

TG = banks.TG500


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
