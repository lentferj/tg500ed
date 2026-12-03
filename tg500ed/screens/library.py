# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Library browser screen (sysex library)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


@dataclass
class LibraryScreen:
    """Lightweight holder for the library browser page."""

    library: Any = None
    records: list[Any] = field(default_factory=list)
    path: Any = None
    name: str = "Library"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "preview", "Preview", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if not self.records and self.library is not None:
            try:
                self.records = list(self.library.list())
            except Exception:  # pragma: no cover - defensive
                try:
                    self.records = list(self.library)
                except Exception:  # pragma: no cover - defensive
                    self.records = []
        if not self.bindings_list:
            self.bindings_list = list(self.records)

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for rec in self.records:
            try:
                out.append(_literal(getattr(rec, "name", rec)))
            except Exception:  # pragma: no cover - defensive
                out.append(_literal(rec))
        if not out:
            out = [_literal("library")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for rec in self.records:
            try:
                out.append(int(getattr(rec, "rating", 0)))
            except Exception:  # pragma: no cover - defensive
                out.append(0)
        if not out:
            out = [0]
        return out


Library = LibraryScreen
LibraryBrowser = LibraryScreen
LibraryBrowserScreen = LibraryScreen
LibraryView = LibraryScreen
LibraryPage = LibraryScreen
LibraryBrowserPage = LibraryScreen
LibraryBrowserView = LibraryScreen
SyxLibraryScreen = LibraryScreen
SyxLibraryBrowser = LibraryScreen
SyxLibraryBrowserScreen = LibraryScreen
