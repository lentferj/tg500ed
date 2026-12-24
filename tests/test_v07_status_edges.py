# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the status shim: delegation, flags, exports, no copied lists."""

from __future__ import annotations

import inspect
from typing import Any

import pytest

from tg500ed.ui import status
from vinsynlib.ui import status as shared


def test_the_shared_classifier_does_the_work(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def spy(text: str, **kwargs: Any) -> str:
        calls.append({"text": text, **kwargs})
        return "attention"

    monkeypatch.setattr(shared, "status_class", spy)
    assert status.status_class("hello", refused=True) == "attention"
    assert calls == [
        {
            "text": "hello",
            "refused": True,
            "attention": False,
            "warning_words": status.WARNING_WORDS,
        }
    ]


def test_refusal_wins_over_attention_and_flags_win_over_words() -> None:
    assert status.status_class("import refused: reading bank A") == "refused"
    assert status.status_class("protect is on", attention=True) == "attention"
    assert status.status_class("ready", refused=True) == "refused"
    assert status.status_class("ready") == ""


def test_exports_and_no_copied_word_lists() -> None:
    assert status.__all__ == [
        "ATTENTION_WORDS",
        "TG500_WARNING_WORDS",
        "WARNING_WORDS",
        "status_class",
    ]
    source = inspect.getsource(status)
    assert '"connecting"' not in source
    assert '"offline"' not in source
