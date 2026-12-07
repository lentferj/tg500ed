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


#: Structured help: one section title and ``(keys, description)`` rows.
#: Keeping the rows structured lets the modal wrap long descriptions under
#: their own column instead of hard-wrapping the source text.
HELP_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "tg500ed keys",
        (
            ("arrows / j k", "move"),
            ("tab / h l", "switch pane"),
            (
                "enter",
                "select the focused slot on the unit (Bank Select + PC)",
            ),
            ("p / e", "open the focused slot's editor"),
            ("[ ] / c", "MIDI channel down / up / picker (1-16)"),
            ("r", "reload banks and live names"),
            ("S", "read preset bank names (second press stops)"),
            ("ctrl+shift+p", "re-read preset names and refresh the cache"),
            ("x", "effects editor (measured map or refusal)"),
            ("/", "search (printed/live name, tags, notes)"),
            ("f", "favourite (persisted)"),
            ("*", "rating 0-5"),
            ("t", "tags"),
            ("n", "note"),
            (
                "v / F",
                "view: all → this bank's favourites → every favourite of this "
                "kind (all VCE or all PERF banks), restored on launch",
            ),
            ("V", "rating filter"),
            ("C", "category filter (bank kind)"),
            ("ctrl+f", "search fields (printed / live / tags / note)"),
            ("ctrl+s", "scan MIDI ports and reconnect to the unit"),
            (
                "a",
                "auto-load: select the focused slot on the unit (persisted)",
            ),
            ("z / Z", "undo last / all writes (u / U also work)"),
            ("w", "arm write gate"),
            ("W", "wave RAM: sample map, SDS sizes, source worksheet"),
            (
                "I",
                "import a file or the sysex library: source bank → whole / "
                "append / single mapping (ctrl+s writes; Esc/q steps back "
                "one screen; Esc stops a running import)",
            ),
            ("L", "sysex library browser"),
            ("D", "sysex library dedupe"),
            ("N", "init the focused voice/drum/performance/multi record (needs w)"),
            (
                "ctrl+n",
                "init every record in the focused bank (bank backup under "
                "backups/safety/; undo is per record)",
            ),
            (
                "ctrl+o",
                "remote panel: 12 panel switches (needs w; EXIT/cancel after each)",
            ),
            (
                "ctrl+e / E",
                "export focused slot / whole bank to a .syx file (needs w)",
            ),
            ("s", "send a file (.syx/.mid/raw) to the unit (needs w)"),
            ("o", "store edit buffer to focused slot (needs w)"),
            ("b / B", "backup whole unit (manifest shown)"),
            ("R", "restore (two confirmations; needs w)"),
            ("Esc", "clear search / close a modal"),
            ("?", "this help"),
            ("i", "device info (port, channel, gate)"),
            ("g", "global/setup record"),
            ("q", "quit"),
        ),
    ),
    (
        "Browser markers",
        (
            ("♥", "favourite"),
            ("≠", "printed name differs from the live name (case/spacing ignored)"),
        ),
    ),
    (
        "Stored-record editors (voice, performance, multi, drum, setup)",
        (
            ("+ / -", "change the focused parameter"),
            (
                "enter",
                "save through the armed gate (fresh backup + read-back)",
            ),
            ("r", "revert unsaved changes"),
            ("u", "undo the last save"),
            ("n", "rename the record (8 characters)"),
            ("w", "arm the write gate (full backup)"),
            (
                "[ ]",
                "next / previous page (manual pages: common, osc, aeg, "
                "filter, peg, lfo, ctrl, effect)",
            ),
        ),
    ),
)

#: Column where descriptions start in the plain-text form of the help.
_HELP_KEY_COLUMN = 16


def format_help(
    sections: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = HELP_SECTIONS,
    width: int = 78,
) -> str:
    """Render the structured help as plain text with aligned continuations."""
    from textwrap import wrap

    lines: list[str] = []
    for title, rows in sections:
        if lines:
            lines.append("")
        lines.append(title)
        for key, description in rows:
            prefix = f"  {key:<{_HELP_KEY_COLUMN - 2}}"
            available = max(20, width - _HELP_KEY_COLUMN)
            parts = wrap(description, width=available) or [""]
            lines.append(prefix + parts[0])
            lines.extend(" " * _HELP_KEY_COLUMN + part for part in parts[1:])
    lines.append("")
    lines.append("Demo mode never opens a MIDI port.")
    return "\n".join(lines) + "\n"


#: Short help text shown by the ``?`` binding. Generated from the rows above
#: so the modal and this text never disagree. Invented, no Yamaha content.
HELP_TEXT = format_help()


def help_table() -> Any:
    """The help as a Rich grid: fixed key column, wrapping description column.

    A grid keeps continuation lines under the description instead of at the
    left margin, which is what made the old fixed-width Static unreadable.
    """
    from rich.table import Table

    table = Table.grid(padding=(0, 2), expand=True)
    table.add_column(no_wrap=True, style="bold")
    table.add_column(overflow="fold")
    for title, rows in HELP_SECTIONS:
        table.add_row("", title, style="bold")
        for key, description in rows:
            table.add_row(f"  {key}", description)
        table.add_row("", "")
    table.add_row("Demo mode", "never opens a MIDI port.")
    return table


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
    "HELP_SECTIONS",
    "HELP_TEXT",
    "Help",
    "HelpEditor",
    "HelpEditorScreen",
    "HelpPage",
    "HelpScreen",
    "HelpView",
    "_literal",
    "format_help",
    "help_table",
]
