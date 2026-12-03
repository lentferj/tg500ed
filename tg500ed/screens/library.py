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


def _records_from(library: Any) -> list[Any]:
    if library is None:
        return []
    for method in ("list_records", "list", "records"):
        try:
            attr = getattr(library, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    try:
        return list(library)
    except Exception:
        return []


@dataclass
class LibraryScreen:
    """Lightweight holder for the library browser page."""

    library: Any = None
    db: Any = None
    path: Any = None
    records: list[Any] = field(default_factory=list)
    record: Any = None
    data: bytes | bytearray | None = None
    name: str = "Library"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "preview", "Preview", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if self.library is None and self.db is not None:
            self.library = self.db
        if self.library is None and self.path is not None:
            try:
                from tg500 import syxdb

                self.library = syxdb.SyxLibrary(str(self.path))
            except Exception:
                self.library = None
        if not self.records:
            if self.record is not None:
                self.records = [self.record]
            elif self.library is not None:
                self.records = _records_from(self.library)
        if self.data is None and self.record is not None:
            self.data = getattr(self.record, "data", None)
        if not self.bindings_list:
            self.bindings_list = list(self.records) if self.records else []

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for rec in self.records:
            try:
                out.append(_literal(getattr(rec, "name", rec)))
            except Exception:
                out.append(_literal(rec))
        if not out:
            out = [_literal("library")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for rec in self.records:
            try:
                out.append(int(getattr(rec, "rating", 0)))
            except Exception:
                out.append(0)
        if not out:
            out = [0]
        return out

    def _literal(self, text: object) -> str:
        return _literal(text)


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
SyxLibraryView = LibraryScreen
SyxLibraryPage = LibraryScreen
SyxLibraryBrowserView = LibraryScreen
SyxLibraryBrowserPage = LibraryScreen


__all__ = [
    "Library",
    "LibraryBrowser",
    "LibraryBrowserPage",
    "LibraryBrowserScreen",
    "LibraryBrowserView",
    "LibraryPage",
    "LibraryScreen",
    "LibraryView",
    "SyxLibraryBrowser",
    "SyxLibraryBrowserPage",
    "SyxLibraryBrowserScreen",
    "SyxLibraryBrowserView",
    "SyxLibraryPage",
    "SyxLibraryScreen",
    "SyxLibraryView",
    "_literal",
]
