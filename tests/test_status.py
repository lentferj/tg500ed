# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The shared status palette: orange attention, red refusal."""

from __future__ import annotations

from tg500ed.ui.status import status_class


def test_connecting_and_working_lines_are_attention() -> None:
    assert status_class("connecting to ESI M4U XT MIDI 4 ...") == "attention"
    assert status_class("scanning MIDI ports ...") == "attention"
    assert status_class("reading preset names: 3/8 (pre1) ...") == "attention"
    assert status_class("import: resolving bank dependencies ...") == "attention"
    assert status_class("probing SDS headers ... 40/64") == "attention"


def test_refusals_and_failures_are_red() -> None:
    assert status_class("import refused: BulkPr is on") == "refused"
    assert status_class("write gate is locked") == "refused"
    assert status_class("offline: no port") == "refused"
    assert status_class("import: write failed: mismatch") == "refused"


def test_ordinary_lines_have_no_class() -> None:
    assert status_class("imported 48 record(s)") == ""
    assert status_class("ready") == ""


def test_explicit_flags_win() -> None:
    assert status_class("connecting ...", refused=True) == "refused"
    assert status_class("import refused", attention=True) == "attention"
