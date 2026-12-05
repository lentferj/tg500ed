# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Help and key-map screen."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


#: Short help text shown by the ``?`` binding. Invented, no Yamaha content.
HELP_TEXT = """tg500ed keys

  arrows / j k   move
  tab / h l      switch pane
  enter          select the focused slot on the unit (CC0/CC32/PC)
  p              open the focused slot's editor (voice/performance/multi/drum/setup)
  [ ] / c        MIDI channel down / up / picker (1-16)
  r              reload banks and live names
  ctrl+s         scan MIDI ports and reconnect to the unit
  x              effects editor (measured map or refusal)
  /              search (printed/live name, tags, notes)
  f              favourite (persisted)
  *              rating 0-5
  t              tags
  n              note
  v / F          view: all / favourites / non-favourites (restored on launch)
  V              rating filter
  C              category filter (bank kind)
  S              search fields (printed / live / tags / note)
  a              auto-load: select the focused slot on the unit (persisted)
  u              undo last write
  U              undo all writes
  w              arm write gate
  I              import a file (preview, then i to map/write; Esc stops
                 a running import between records)
  L              sysex library browser
  D              sysex library dedupe
  N              init voice/drum/performance/multi (needs w)
  ctrl+o         remote panel: 12 panel switches (needs w; EXIT/cancel after each)
  e / E          export focused slot / whole bank to a .syx file (needs w)
  s              send a file (.syx/.mid/raw) to the unit (needs w)
  o              store edit buffer to focused slot (needs w)
  b              backup whole unit (manifest shown)
  R              restore (two confirmations; needs w)
  Esc            clear search / close a modal
  ?              this help
  q              quit

In a stored-record editor (voice, performance, multi, drum, setup):
  + / -          change the focused parameter
  enter          save through the armed gate (fresh backup + read-back)
  r              revert unsaved changes
  u              undo the last save
  w              arm the write gate (full backup)
  [ ]            next / previous page (manual pages: common, osc, aeg,
                 filter, peg, lfo, ctrl, effect)

Demo mode never opens a MIDI port.
"""


@dataclass
class HelpScreen:
    """Lightweight holder for the help / key-map page."""

    name: str = "Help"
    text: str = HELP_TEXT
    entries: list[Any] = field(default_factory=list)
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("question_mark", "close", "Close", show=True),
    ]

    def __post_init__(self) -> None:
        if not self.entries:
            self.entries = [line for line in self.text.splitlines() if line.strip()]
        if not self.bindings_list:
            self.bindings_list = list(self.entries)

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out = [_literal(line) for line in self.entries]
        if not out:
            out = [_literal("help")]
        return out

    def values(self) -> list[int]:
        out = [1 for _ in self.entries]
        if not out:
            out = [0]
        return out

    def _literal(self, text: object) -> str:
        return _literal(text)


# aliases
Help = HelpScreen
HelpView = HelpScreen
HelpPage = HelpScreen
HelpEditor = HelpScreen
HelpEditorScreen = HelpScreen

__all__ = [
    "HELP_TEXT",
    "Help",
    "HelpEditor",
    "HelpEditorScreen",
    "HelpPage",
    "HelpScreen",
    "HelpView",
    "_literal",
]
