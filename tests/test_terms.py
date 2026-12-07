# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Yamaha terminology, checked once so screens cannot say "programs"."""

from __future__ import annotations

from tg500.terms import plural_for_kind


def test_record_kinds_use_the_yamaha_plurals() -> None:
    assert plural_for_kind("voice") == "voices"
    assert plural_for_kind("performance") == "performances"
    assert plural_for_kind("multi") == "multis"
    assert plural_for_kind("drum") == "drum kits"
    assert plural_for_kind("drum kit") == "drum kits"
    assert plural_for_kind("setup") == "setups"


def test_unknown_kind_falls_back_to_records() -> None:
    assert plural_for_kind("") == "records"
    assert plural_for_kind("something else") == "records"
