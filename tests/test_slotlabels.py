# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Shared slot labels: browser slot ids and source provenance."""

from __future__ import annotations

from types import SimpleNamespace

from tg500 import banks
from tg500.importer import SourceRecord
from tg500ed.ui.slotlabels import bank_prefix, slot_id, source_label


def test_bank_prefix_names_the_bank() -> None:
    assert bank_prefix("int1-voices", "voice") == "I1"
    assert bank_prefix("int2-voices", "voice") == "I2"
    assert bank_prefix("pre3-voices", "voice") == "P3"
    assert bank_prefix("card4-voices", "voice") == "C4"
    assert bank_prefix("int1-performances", "performance") == "I1P"
    assert bank_prefix("pre2-performances", "performance") == "P2P"
    assert bank_prefix("card1-performances", "performance") == "C1P"
    # Drum banks keep their voice bank's prefix.
    assert bank_prefix("int1-drum", "drum") == "I1"
    assert bank_prefix("int2-drum", "drum") == "I2"
    assert bank_prefix("multi", "multi") == "M"
    assert bank_prefix("setup", "setup") == "S"


def test_slot_id_renders_browser_style_ids() -> None:
    assert slot_id("int2-voices", "voice", 5) == "I2-05"
    assert slot_id("int1-performances", "performance", 3) == "I1P-03"
    assert slot_id("multi", "multi", 2) == "M-02"
    assert slot_id("int1-drum", "drum", 63) == "I1-63"
    assert slot_id("setup", "setup", 0) == "S-00"
    assert slot_id("pre1-voices", "voice", 4) == "P1-04"
    assert slot_id("card1-voices", "voice", 0) == "C1-00"


def test_slot_id_matches_the_browser_for_every_writable_bank() -> None:
    from tg500ed.app import _Bank, _slot_id

    writable = [bank for bank in banks.TG500.banks if bank.writable]
    assert writable  # the equality check below must not run vacuously
    for bank in writable:
        browser_bank = _Bank(bank.label, bank.kind, bank.key)
        last = bank.first + bank.count - 1
        for number in sorted({0, bank.first, last}):
            assert slot_id(bank.key, bank.kind, number) == _slot_id(
                browser_bank, number
            ), f"{bank.key} slot {number}"


def test_source_label_uses_the_stored_slot_when_there_is_one() -> None:
    record = SourceRecord(
        index=9,
        kind="voice",
        name="Example",
        raw=b"",
        fmt="",
        mt=0,
        mn=5,
        device=None,
        source_bank="voice1",
    )
    assert source_label(record) == "voice1 05"
    # Memory number 0 is a real slot, not a missing one.
    assert source_label(SimpleNamespace(source_bank="voice1", mn=0, index=9)) == (
        "voice1 00"
    )


def test_source_label_library_root_rule_uses_the_index() -> None:
    # Library roots have mn=None and source_bank=kind; the library-root
    # rule renders the 0-based index rather than inventing a slot.
    record = SimpleNamespace(source_bank="voice", mn=None, index=2)
    assert source_label(record) == "voice 02"
    record = SimpleNamespace(source_bank="multi", mn=None, index=12)
    assert source_label(record) == "multi 12"


def test_source_label_falls_back_to_the_file_position() -> None:
    assert source_label(SimpleNamespace(source_bank=None, mn=None, index=0)) == "#1"
    assert source_label(SimpleNamespace(source_bank=None, mn=5, index=2)) == "#3"
    assert source_label(SimpleNamespace(source_bank="", mn=None, index=4)) == "#5"
    # A record with none of the attributes still gets a file position.
    assert source_label(SimpleNamespace()) == "#1"
