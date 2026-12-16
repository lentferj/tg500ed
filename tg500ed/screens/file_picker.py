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

"""A modal file browser for the import path.

**The screen is a question, not a read.**  It lists a directory and
answers the app with one absolute path, or ``None`` when the user backs
out.  Nothing here opens the file, talks to a unit or imports
:mod:`tg500ed.app`: the app decides what to do with the answer, and this
module stays usable in a test with no application around it.

**One directory at a time.**  ``⏎`` on ``..`` or on a directory rebuilds
the table in place and keeps the screen open, so walking to the file is
arrow keys and ``⏎`` rather than a stack of screens.  ``⏎`` on a file is
the answer.  Typing filters the visible entries by a case-insensitive
substring of their names; ``⌫`` erases one filter character, and entering
or leaving a directory clears the filter.  ``escape`` always cancels,
``q`` cancels only with an empty filter (otherwise it is filter text),
and ``r`` refreshes only with an empty filter -- useful when the file
was copied in after the screen opened.  With ``allow_directories``,
``ctrl+d`` answers with the current directory instead, filter or no
filter; without it, ``ctrl+d`` does nothing.

**Every file is listed.**  A browser that hid everything but ``.syx``
would be lying about what is in the folder, and the user might be
looking for a file whose content this build can recognise under another
name.  The SysEx, MIDI and G01 extensions sort first instead, so the
common case is at the top.

**A directory that cannot be read is a message, not a crash.**  The
listing is one I/O call and it can fail with permission denied, a stale
mount or a removed drive.  The status line says which directory and
why, and the table keeps showing whatever it showed before.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.markup import escape as markup_escape
from textual.screen import ModalScreen
from textual.widgets import DataTable, Label, Static

__all__ = ["PRIORITY_SUFFIXES", "FilePickerScreen", "start_folder"]

#: Extensions the importers understand, sorted ahead of every other file.
#: They are still listed with a name like any other; the suffix only
#: decides the order.  ``.sysex`` and ``.midi`` are the long spellings of
#: the SysEx and MIDI files, ``.g01`` is a G01 bank and ``.bin`` a raw
#: record; tg500ed's importer detects content rather than trusting any of
#: them, so this list only affects where a file appears in the table.
PRIORITY_SUFFIXES = (".syx", ".sysex", ".mid", ".midi", ".g01", ".bin")

#: The row that walks up one level.  It is a row, not a binding, so it is
#: reached and opened the same way as a directory.
_PARENT = ".."

#: One row: what it is (``parent``, ``dir`` or ``file``) and where it is.
_Entry = tuple[str, Path]


def start_folder(path: str) -> str:
    """The directory a picker should open for ``path``.

    A directory is opened itself, a file is opened at its parent, and
    anything empty or unusable falls back to the home directory.  The
    answer is absolute, because it is also what the app persists as the
    remembered import folder -- a relative answer would depend on where
    the program happened to start.
    """
    home = str(Path.home())
    if not path or not path.strip():
        return home
    try:
        candidate = Path(path).expanduser()
        if candidate.is_dir():
            return os.path.abspath(candidate)
        if candidate.is_file():
            return os.path.abspath(candidate.parent)
    except OSError:
        # An unreadable path, a broken symlink or a filesystem that has
        # gone away: none of them is a directory to open.
        return home
    return home


def _literal(text: str) -> str:
    """``text`` as markup that renders as exactly itself.

    A file called ``take[1].syx`` must keep its bracket in a table cell
    instead of being read as a tag and losing it.  The framework escaper
    also handles the backslashes that would otherwise turn into escapes
    themselves.
    """
    return markup_escape(text)


def _sort_key(entry: _Entry) -> tuple[int, str]:
    """Directories first, then the import extensions, then the rest.

    Every group is ordered case-insensitively, so ``Drums`` and ``drums``
    are neighbours rather than two ends of the list.
    """
    kind, path = entry
    if kind == "dir":
        return (0, path.name.lower())
    priority = 1 if path.suffix.lower() in PRIORITY_SUFFIXES else 2
    return (priority, path.name.lower())


def _read_entries(folder: Path) -> list[_Entry]:
    """The rows for ``folder``, parent first, or an :class:`OSError`.

    ``os.scandir`` stats each entry as it goes, which is one call rather
    than one per name.  An entry whose type cannot be read is treated as
    a file: opening it answers with its path, and the import path will
    say whether it is usable.
    """
    entries: list[_Entry] = [("parent", folder.parent)]
    with os.scandir(folder) as scan:
        for item in scan:
            try:
                kind = "dir" if item.is_dir() else "file"
            except OSError:
                kind = "file"
            entries.append((kind, Path(item.path)))
    # `..` stays first; the rest are sorted among themselves.
    return [entries[0], *sorted(entries[1:], key=_sort_key)]


class FilePickerScreen(ModalScreen[str | None]):
    """Choose an import file, one directory at a time.

    ``start`` is a directory, a file or nothing; :func:`start_folder`
    decides what is opened.  The answer is the absolute path of the file
    ``⏎`` landed on, or ``None`` when the user cancels.  With
    ``allow_directories``, ``ctrl+d`` instead answers with the current
    directory.  The screen never closes on navigation, so the answer
    is always one deliberate key away.
    """

    DEFAULT_CSS = """
    FilePickerScreen { align: center middle; }
    FilePickerScreen > Vertical {
        width: 90; height: 80%; max-height: 90%;
        border: thick $accent; background: $surface; padding: 1 2;
    }
    FilePickerScreen .title { height: auto; text-style: bold; }
    FilePickerScreen .folder { height: auto; color: $text-muted; }
    FilePickerScreen DataTable { height: 1fr; }
    FilePickerScreen .status { height: auto; color: $warning; }
    FilePickerScreen .hint { height: auto; color: $text-muted; }
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel", "Cancel"),
        Binding("r", "refresh", "Refresh"),
        Binding("ctrl+d", "select_directory", "Folder"),
        # ``⏎`` answers here, so it must not be swallowed by the focused
        # DataTable's own row-selected handling.
        Binding("enter", "open", "Open", priority=True),
    ]

    #: The table's DOM id, so a test or a rule cannot reach another
    #: screen's table by accident.
    TABLE_ID = "picker-table"

    #: The line that names the directory on show.
    FOLDER_ID = "picker-folder"

    #: The line that explains an I/O failure.
    STATUS_ID = "picker-status"

    def __init__(
        self,
        *,
        start: str = "",
        title: str = "Open an import file",
        start_row: int = 0,
        allow_directories: bool = False,
    ) -> None:
        super().__init__()
        self._title = title
        self._allow_directories = allow_directories
        self._folder = Path(start_folder(start))
        #: The row to put the cursor on when the directory opens.  The
        #: app uses this to return to the file it was on after a preview
        #: was cancelled.
        self._start_row = max(0, start_row)
        #: The row a file was answered from, for the same return trip.
        self._last_row = 0
        #: Rows in table order; index *i* is the row key ``str(i)``.
        #: This is every entry in the directory; the table shows the
        #: filtered subset returned by :meth:`_visible_entries`.
        self._entries: list[_Entry] = []
        #: Text typed so far; ``""`` means no filter is active.
        self._filter = ""
        #: The last read failure, shown ahead of any filter status.
        self._load_error = ""

    # --- layout --------------------------------------------------------

    def compose(self) -> ComposeResult:
        hint = "⏎ open · type to filter · ⌫ erase · r refresh · esc / q cancel"
        if self._allow_directories:
            hint = (
                "⏎ open · type to filter · ⌫ erase · r refresh "
                "· ctrl+d folder · esc / q cancel"
            )
        with Vertical():
            yield Label(self._title, classes="title")
            # A directory name is data, not markup: ``[live]`` must not
            # change the styling of the line.  ``markup=False`` covers
            # ``_show_folder``'s later updates of the same widget.
            yield Static(
                str(self._folder), id=self.FOLDER_ID, classes="folder", markup=False
            )
            yield DataTable(
                id=self.TABLE_ID,
                cursor_type="row",
                zebra_stripes=True,
            )
            yield Static("", id=self.STATUS_ID, classes="status", markup=False)
            yield Static(hint, classes="hint", markup=False)

    def on_mount(self) -> None:
        table = self.query_one(f"#{self.TABLE_ID}", DataTable)
        table.add_column("name", key="name")
        self._load(self._folder, self._start_row)
        table.focus()

    # --- reading and drawing ------------------------------------------

    def _show_folder(self) -> None:
        """Put the current directory on the header line.

        An active filter is appended there as well as on the status
        line.  The widget has markup off, so both the path and the
        user's filter text render literally.
        """
        text = str(self._folder)
        if self._filter:
            text += f"  filter: {self._filter}"
        self.query_one(f"#{self.FOLDER_ID}", Static).update(text)

    def _set_status(self, message: str) -> None:
        """Replace the status line; an empty message clears it."""
        self.query_one(f"#{self.STATUS_ID}", Static).update(message)

    def _update_header_and_status(self) -> None:
        """Refresh the folder and status lines for the current state.

        A read failure is shown first.  Otherwise an active filter is
        shown as ``filter: <text>``, or as ``no entry matches '<text>'``
        when nothing but the ``..`` row is visible.
        """
        self._show_folder()
        if self._load_error:
            message = self._load_error
        elif self._filter:
            if any(kind != "parent" for kind, _path in self._visible_entries()):
                message = f"filter: {self._filter}"
            else:
                message = f"no entry matches '{self._filter}'"
        else:
            message = ""
        self._set_status(message)

    def _visible_entries(self) -> list[_Entry]:
        """The entries the table shows, in table order.

        With no filter this is every entry.  Otherwise a real entry is
        shown only when the filter is a case-insensitive substring of
        its name; the ``..`` row stays visible regardless, and the
        directory-first ordering of :attr:`_entries` is preserved.
        """
        if not self._filter:
            return list(self._entries)
        needle = self._filter.lower()
        return [
            entry
            for entry in self._entries
            if entry[0] == "parent" or needle in entry[1].name.lower()
        ]

    def _rebuild(self, cursor: int = 0) -> None:
        """Redraw the table from the visible entries, keeping the screen open.

        Row keys are indexes into the visible list, so with no filter
        they are the indexes into :attr:`_entries` as before.
        """
        visible = self._visible_entries()
        table = self.query_one(f"#{self.TABLE_ID}", DataTable)
        table.clear(columns=False)
        for index, (kind, path) in enumerate(visible):
            if kind == "parent":
                label = _PARENT
            elif kind == "dir":
                label = f"{path.name}/"
            else:
                label = path.name
            table.add_row(_literal(label), key=str(index))
        if visible:
            table.move_cursor(row=min(max(cursor, 0), len(visible) - 1))
        self._update_header_and_status()

    def _load(
        self, folder: Path, cursor: int = 0, *, reset_filter: bool = False
    ) -> bool:
        """Read ``folder`` into the table; on failure say so and stay put.

        The current directory is only replaced after the listing has
        been read, which is what makes a denied directory a message
        rather than an empty screen: the user keeps the rows they had.
        A successful navigation (``reset_filter``) clears the filter;
        a refresh leaves it in place.  A failed navigation keeps both
        the old listing and its filter, since the user never left.
        """
        try:
            entries = _read_entries(folder)
        except OSError as exc:
            self._load_error = f"Cannot read {folder}: {exc}"
            self._update_header_and_status()
            return False
        if reset_filter:
            self._filter = ""
        self._load_error = ""
        self._folder = folder
        self._entries = entries
        self._rebuild(cursor)
        return True

    # --- answering -----------------------------------------------------

    def action_open(self) -> None:
        """``⏎``: navigate into a directory, or answer with a file.

        The row is an index into the visible (possibly filtered) list.
        With a filter that matches nothing, ``⏎`` does nothing: the
        only visible row is ``..``, and leaving the directory while
        typing a filter would be a surprising way to lose it.
        """
        visible = self._visible_entries()
        if not visible:
            return
        if self._filter and all(kind == "parent" for kind, _path in visible):
            return
        table = self.query_one(f"#{self.TABLE_ID}", DataTable)
        row = table.cursor_row
        if not 0 <= row < len(visible):
            return
        kind, path = visible[row]
        if kind == "file":
            self._last_row = row
            self.dismiss(os.path.abspath(path))
            return
        # `..` and a directory both have a directory to open; a failed
        # read leaves the previous listing and cursor untouched.  A
        # successful move clears the filter (see `_load`).
        self._load(path, reset_filter=True)

    def action_select_directory(self) -> None:
        """``ctrl+d``: answer with the current directory, when allowed.

        Without ``allow_directories`` this does nothing at all: the
        screen stays open and the status line is untouched.  With it,
        an active filter does not block the answer -- the folder on
        show is the answer, even when no entry matches the filter.
        """
        if not self._allow_directories:
            return
        self.dismiss(os.path.abspath(self._folder))

    def on_key(self, event) -> None:
        """Typing extends the filter; ``⌫`` erases one character of it.

        A printable character appends to the filter and the table is
        redrawn with the cursor on the first visible row.  ``q`` and
        ``r`` are filter characters while a filter is active and are
        left to their bindings (cancel, refresh) when it is empty, so
        this handler runs before those bindings only for the filter
        case.  ``escape`` is not printable here, so its binding always
        cancels.  With an empty filter ``⌫`` does nothing, as before.
        """
        key = getattr(event, "key", "")
        if key == "ctrl+d":
            # Left to its binding; never filter text.
            return
        if key == "backspace":
            if not self._filter:
                return
            self._filter = self._filter[:-1]
            self._rebuild(0)
            event.stop()
            event.prevent_default()
            return
        if key in ("q", "r") and not self._filter:
            return
        character = getattr(event, "character", "") or ""
        if len(character) != 1:
            character = key if len(key) == 1 else ""
        if len(character) == 1 and (character.isprintable() or character == " "):
            self._filter += character
            self._rebuild(0)
            event.stop()
            event.prevent_default()

    def action_refresh(self) -> None:
        """``r``: re-read the current directory, staying on the same row.

        The filter is kept: only navigation clears it.
        """
        table = self.query_one(f"#{self.TABLE_ID}", DataTable)
        row = table.cursor_row if self._visible_entries() else 0
        self._load(self._folder, row)

    @property
    def allow_directories(self) -> bool:
        """Whether ``ctrl+d`` may answer with the current directory."""
        return self._allow_directories

    @property
    def folder(self) -> Path:
        """The directory currently shown."""
        return self._folder

    @property
    def last_row(self) -> int:
        """The row the last file answer came from.

        This is an index within the list visible when ``⏎`` answered
        it -- the filtered list while a filter is active, the full
        listing otherwise.  Callers reopen with no filter, so an
        unfiltered answer round-trips through ``start_row`` exactly;
        a filtered answer remembers its visible position.
        """
        return self._last_row

    def action_cancel(self) -> None:
        """``escape`` (always) / ``q`` (empty filter): answer nothing."""
        self.dismiss(None)
