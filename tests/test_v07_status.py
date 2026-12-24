# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the status palette is the shared one plus TG500 phrases."""

from __future__ import annotations

from tg500ed.ui import status
from vinsynlib.ui import status as shared


def test_the_tg500_phrases_stay_red() -> None:
    assert status.TG500_WARNING_WORDS == (
        "no tg500 answered",
        "protect is on",
        "bulkpr is on",
        "bulk writes are ignored",
    )
    assert status.status_class("probe: No TG500 answered on port 2") == "refused"
    assert status.status_class("Memory Protect is ON") == "refused"
    assert status.status_class("bulk writes are ignored by the unit") == "refused"


def test_the_shared_words_apply() -> None:
    assert status.status_class("sample data missing for wave 3") == "refused"
    assert status.status_class("archive member truncated") == "refused"
    assert status.status_class("staging archive ...") == "attention"
    assert status.status_class("waiting for the unit ...") == "attention"


def test_the_word_lists_are_built_from_the_shared_ones() -> None:
    assert status.ATTENTION_WORDS is shared.ATTENTION_WORDS
    assert status.WARNING_WORDS == shared.WARNING_WORDS + status.TG500_WARNING_WORDS
