# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Conformance checks for the tg500ed shell."""

from __future__ import annotations

from pathlib import Path

from textual.binding import Binding

from tg500.terms import TERMS, TERMS_DICT
from tg500ed.app import KEY_HINTS, Tg500edApp
from tg500ed.screens.help import HELP_TEXT
from tg500ed.ui.legend import Legend


def test_every_binding_has_help() -> None:
    bindings = getattr(Tg500edApp, "BINDINGS", [])
    for binding in bindings:
        desc = (
            binding.description
            if isinstance(binding, Binding)
            else binding[2]
            if len(binding) == 3
            else None
        )
        assert desc, f"binding {binding!r} has no help string"


def test_key_map_lists_every_binding_action() -> None:
    text = (Path(__file__).parents[1] / "docs" / "KEY-MAP.md").read_text(
        encoding="utf-8"
    )
    for binding in Tg500edApp.BINDINGS:
        action = binding.action if isinstance(binding, Binding) else binding[1]
        assert f"| {action} |" in text, f"{action} is missing from KEY-MAP.md"


def test_help_names_the_new_entry_points() -> None:
    for token in (
        "MIDI channel",
        "import a file",
        "sysex library browser",
        "dedupe",
        "effects editor",
        "export focused slot",
        "send a file",
        "store edit buffer",
        "remote panel",
    ):
        assert token in HELP_TEXT


def test_legend_within_cap() -> None:
    assert len(KEY_HINTS) <= 10
    widget = Legend(KEY_HINTS, cap=10)
    assert widget.blocks == tuple(KEY_HINTS[:10])


def test_vocabulary_no_duplicates_or_empty() -> None:
    keys = list(TERMS_DICT.keys())
    assert len(keys) == len(set(keys))
    for key, value in TERMS_DICT.items():
        assert key.strip() != ""
        for field in ("singular", "plural", "short"):
            assert value.get(field, "").strip() != ""
    from vinsynlib import conformance

    problems = conformance.check_terms(TERMS)
    assert not problems, "\n".join(problems)
