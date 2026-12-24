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

"""tg500ed's file picker, built on the shared vinsynlib picker.

The screen is :class:`vinsynlib.ui.picker.FilePickerScreen` (one directory
at a time, type to filter, ``⌫`` erases or with an empty filter opens the
parent, ``home`` returns to the start folder, ``ctrl+d`` answers with the
current folder where allowed, ``remembered_folder`` says where to reopen);
this module only fixes tg500ed's suffix order and default title.
"""

from __future__ import annotations

from vinsynlib.ui import picker as _picker
from vinsynlib.ui.picker import start_folder

__all__ = ["PRIORITY_SUFFIXES", "FilePickerScreen", "start_folder"]

#: Extensions the importers understand, sorted ahead of every other file.
#: They are still listed with a name like any other; the suffix only
#: decides the order.  ``.sysex`` and ``.midi`` are the long spellings of
#: the SysEx and MIDI files, ``.g01`` is a G01 bank and ``.bin`` a raw
#: record; tg500ed's importer detects content rather than trusting any of
#: them, so this list only affects where a file appears in the table.
PRIORITY_SUFFIXES = (".syx", ".sysex", ".mid", ".midi", ".g01", ".bin")


class FilePickerScreen(_picker.FilePickerScreen):
    """The shared picker with the import suffixes first and an import title."""

    def __init__(
        self,
        *,
        start: str = "",
        title: str = "Open an import file",
        start_row: int = 0,
        allow_directories: bool = False,
    ) -> None:
        super().__init__(
            start=start,
            title=title,
            start_row=start_row,
            allow_directories=allow_directories,
            priority_suffixes=PRIORITY_SUFFIXES,
        )
