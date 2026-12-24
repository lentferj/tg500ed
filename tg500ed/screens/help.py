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

#: Help for the sysex library window (``L``), opened with ``?`` there.
LIBRARY_HELP_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "The sysex library",
        (
            (
                "",
                "A persistent store of sound records (voices, drums, "
                "performances, multis) kept on this computer, beside the "
                "wave assets of any user-RAM waveforms they use. Nothing "
                "here touches the unit until you send or preview a record.",
            ),
        ),
    ),
    (
        "Moving and finding",
        (
            ("up / down", "move; home / end jump to the first / last row"),
            (
                "/",
                "search record names (a regular expression, case-insensitive); "
                "esc clears it",
            ),
            (
                "v",
                "view: all, then favourites, non-favourites, and last the "
                "hidden records. Hidden records are only shown here",
            ),
            ("T", "record kind: all, voice, performance, multi, drum, setup"),
            ("s", "sort: id, name, rating, added (newest first)"),
            ("V", "rating filter: exactly or at least N stars"),
            (
                "d",
                "detail of the highlighted record: every parameter, and the "
                "samples a user-RAM voice depends on",
            ),
            (
                "esc",
                "backs out one layer at a time: search, rating filter, view, "
                "then closes the window. q closes at once",
            ),
        ),
    ),
    (
        "Annotating",
        (
            ("f", "favourite on / off"),
            ("*", "rating 0-5"),
            ("t / n", "tags / note"),
        ),
    ),
    (
        "Adding records",
        (
            (
                "I",
                "import a file, a folder (ctrl+d in the picker) or an archive "
                "(zip, gz, xz, tar). You choose the duplicate policy first; "
                "the import runs in the background and esc stops it. "
                "A sound that matches a hidden record is skipped and counted "
                "as already hidden",
            ),
            (
                "c",
                "capture: read the focused slot (or bank) of the main browser "
                "from the unit and store it. Same duplicate policy question; "
                "hidden sounds are not stored again",
            ),
        ),
    ),
    (
        "Using records",
        (
            (
                "l",
                "preview: load the highlighted record into the unit's edit "
                "buffer, read it back and verify. Needs the write gate (w). "
                "Nothing is stored in a slot",
            ),
            ("a", "auto-preview: preview each record the cursor rests on"),
            ("p", "auto-play: audition a short phrase after a verified load"),
            (
                "i",
                "send the visible rows to the unit through the reviewed "
                "import flow (target bank, mapping, safety backup). Needs w",
            ),
            ("w", "arm the write gate (takes a full safety backup) or lock it"),
            (
                "A",
                "sample assets of the highlighted record: the stored wave set, "
                "its samples and keymaps",
            ),
        ),
    ),
    (
        "Tidying up",
        (
            (
                "D",
                "dedupe: exact duplicate groups, hiding, and a ranked review "
                "of near-duplicates (press ? there for its own help)",
            ),
            (
                "H",
                "hide the highlighted record, or restore it in the hidden "
                "view. Reversible: the record keeps its id, source, rating, "
                "tags, note and samples, and an import of the same sound will "
                "not bring it back",
            ),
            (
                "E",
                "erase the highlighted record for good (asks first). Prefer "
                "H if the sound could come back with a later import",
            ),
            ("B", "back up the library, its wave assets and the device manifest"),
            ("C", "clear the whole library behind three confirmations"),
        ),
    ),
    (
        "Reading the table",
        (
            ("(s)", "last column: the record has linked sample assets"),
            (
                "(s!)",
                "the voice plays a user-RAM wave, so it depends on sample "
                "RAM, but no samples are linked. Sending it would not bring "
                "them. d or A on the row says why (the source file's samples "
                "could not be captured, or its wave is not in the file)",
            ),
            ("Name #n", "same name more than once; capitals are told apart"),
        ),
    ),
)


#: Help for the dedupe window (``D``), opened with ``?`` there.
DEDUPE_HELP_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Dedupe",
        (
            (
                "",
                "Two ways to find records you do not need twice. Exact "
                "duplicates are the same sound apart from the name and the "
                "effect settings; similar sounds are voices that share a "
                "waveform and differ only slightly. Nothing touches the unit "
                "unless you preview.",
            ),
        ),
    ),
    (
        "Exact duplicates (opens here)",
        (
            (
                "",
                "One group per sound. The survivor is marked best: highest "
                "rating, then a favourite, then the earliest import. Tier "
                "full means identical; fx-only means only the effects differ.",
            ),
            (
                "k / enter",
                "keep the best, discard every other row of the group. "
                "Ratings, favourite, tags and note are folded into the "
                "survivor. Asks first",
            ),
            ("m", "merge the highlighted duplicate into the survivor"),
            ("d", "discard the highlighted row without merging. Cannot be undone"),
            (
                "H",
                "hide the highlighted row instead of discarding it: it leaves "
                "the library views but keeps everything, and re-importing the "
                "same sound will not bring it back. Restore it in the library "
                "(v to the hidden view, then H)",
            ),
            ("r", "recompute the groups"),
        ),
    ),
    (
        "Similar sounds (s)",
        (
            (
                "",
                "Voices that play the same waveform, ranked by a score out of "
                "100. It is a ranking, not a probability: a score near 100 means "
                "few or small changes, a lower one more or larger ones. "
                "Pitch, envelope and filter changes weigh more than level or "
                "controller changes. User-RAM waves are compared by their "
                "sample content, not their slot number; voices whose wave "
                "cannot be checked are counted and left out. A silent voice "
                "(total level 0) is never paired with an audible one.",
            ),
            (
                "",
                "This view only reviews: nothing is merged or erased from it. "
                "The scan runs in the background and esc stops it.",
            ),
            ("enter", "compare the pair parameter by parameter (A to B)"),
            (
                "/",
                "search voice names (a regular expression, case-insensitive): "
                "shows the pairs where either voice matches. An empty search "
                "clears it; esc clears it too, before it leaves the view",
            ),
            (
                "left / right / tab",
                "jump between the first and second voice of the pair; the "
                "marked one (▶) is the one l, a and H act on",
            ),
            ("H", "hide the marked voice"),
            ("1 / 2", "hide the first / second voice directly"),
            ("r", "scan again"),
            ("s / esc", "back to the exact duplicates"),
        ),
    ),
    (
        "Auditioning (both views)",
        (
            (
                "l",
                "preview the highlighted voice (in the similar view, the "
                "marked side): it loads into the unit's edit buffer and is "
                "read back. Needs the write gate",
            ),
            ("w", "arm the write gate (full safety backup) or lock it"),
            (
                "a",
                "auto-preview: load whatever the cursor lands on after a short "
                "pause. Turns itself off if a preview is refused",
            ),
            (
                "p",
                "auto-play: audition a short phrase after a verified load. "
                "a and p are shared with the library window",
            ),
        ),
    ),
    (
        "Leaving",
        (
            (
                "esc / q",
                "close. In the similar view esc first returns to the exact "
                "view and stops a running scan",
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


def help_table(
    sections: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = HELP_SECTIONS,
    footer: tuple[str, str] | None = ("Demo mode", "never opens a MIDI port."),
) -> Any:
    """The help as a Rich grid: fixed key column, wrapping description column.

    A grid keeps continuation lines under the description instead of at the
    left margin, which is what made the old fixed-width Static unreadable.
    A row with no keys is a paragraph: its text starts in the description
    column and wraps there.
    """
    from rich.table import Table

    table = Table.grid(padding=(0, 2), expand=True)
    table.add_column(no_wrap=True, style="bold")
    table.add_column(overflow="fold")
    for title, rows in sections:
        table.add_row("", title, style="bold")
        for key, description in rows:
            table.add_row(f"  {key}" if key else "", description)
        table.add_row("", "")
    if footer is not None:
        table.add_row(*footer)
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
    "DEDUPE_HELP_SECTIONS",
    "HELP_SECTIONS",
    "HELP_TEXT",
    "LIBRARY_HELP_SECTIONS",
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
