# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

from __future__ import annotations

import pytest

from tg500 import banks, dumps, messages

TG = banks.TG500
SY = banks.SY85


def _setup_frame(fmt: str) -> bytes:
    data = bytes(288)
    return messages.bulk_dump(0, fmt, 0, 0, data)


def test_detect_profile_from_setup_format() -> None:
    assert banks.detect_profile(_setup_frame(dumps.FMT_SETUP)) is TG
    assert banks.detect_profile(_setup_frame(dumps.FMT_SY85_SETUP)) is SY
    assert banks.detect_profile(b"garbage") is None


def test_detect_profile_from_raw_format_text() -> None:
    assert banks.detect_profile(b"\xf0\x43\x00\x7a\x02\x3a0066SY") is TG
    assert banks.detect_profile(b"\xf0\x43\x00\x7a\x02\x3a0065SY") is SY


def test_detect_profile_ignores_a_bulk_request_echo() -> None:
    request = messages.dump_request(15, dumps.FMT_SETUP, 0, 0)

    assert banks.detect_profile(request) is None


def test_tg500_verified_and_writable() -> None:
    assert TG.verified is True
    assert TG.writes_allowed is True
    assert TG.setup_format == dumps.FMT_SETUP
    assert TG.model_id == 0x29


def test_sy85_unverified_and_read_only() -> None:
    assert SY.verified is False
    assert SY.writes_allowed is False
    assert SY.setup_format == dumps.FMT_SY85_SETUP
    assert SY.model_id == 0x29
    for b in SY.banks:
        assert b.writable is False
        assert b.rom is False


def test_sy85_bank_set() -> None:
    # E1: four internal banks hold 256 voices, i.e. 64 per bank.
    for i in range(1, 5):
        assert banks.bank(SY, f"int{i}-voices").count == 64
        assert banks.bank(SY, f"int{i}-voices").memory_type == (i - 1) * 3
    # E1/E3: two internal performance banks of 64.
    assert banks.bank(SY, "int1-performances").count == 64
    assert banks.bank(SY, "int2-performances").count == 64
    # E1: ten songs, one multi per song.
    assert banks.bank(SY, "multi").count == 10
    assert banks.bank(SY, "setup").format == dumps.FMT_SY85_SETUP


def test_sy85_selects_documented_banks_only() -> None:
    sel = banks.selection(SY, "int4-voices", 3)
    assert (sel.cc0, sel.cc32, sel.program) == (0, 9, 3)
    perf = banks.selection(SY, "int2-performances", 0)
    assert (perf.cc0, perf.cc32, perf.program) == (0, 67, 0)
    with pytest.raises(ValueError):
        banks.selection(SY, "multi", 0)


def test_tg500_multi_bank_select_is_decimal_16() -> None:
    # E2 prints "Internal1 Multi 00,16"; 16 is decimal, not 0x86.
    sel = banks.selection(TG, "multi", 2)
    assert (sel.cc0, sel.cc32, sel.program) == (0, 16, 2)


def test_profile_bank_order_stable() -> None:
    keys1 = [b.key for b in TG.banks]
    keys2 = [b.key for b in TG.banks]
    assert keys1 == keys2
    assert keys1[0] == "int1-voices"
    assert len({b.key for b in TG.banks}) == len(TG.banks)


def test_no_duplicate_bank_keys() -> None:
    for profile in (TG, SY):
        keys = [b.key for b in profile.banks]
        assert len(keys) == len(set(keys))


def test_no_real_yamaha_names() -> None:
    for b in TG.banks + SY.banks:
        assert "Yamaha" not in b.label
