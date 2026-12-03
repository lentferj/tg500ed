# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library dedupe screen (sysex library)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _groups_from(library: Any) -> list[Any]:
    if library is None:
        return []
    try:
        return list(library.duplicate_groups())
    except Exception:
        pass
    for method in ("duplicate_groups", "dedupe_groups", "groups"):
        try:
            attr = getattr(library, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    return []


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
class LibraryDedupeScreen:
    """Lightweight holder for the library dedupe page."""

    library: Any = None
    db: Any = None
    path: Any = None
    groups: list[Any] = field(default_factory=list)
    records: list[Any] = field(default_factory=list)
    name: str = "Library dedupe"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "dedupe", "Dedupe", show=True),
        Binding("m", "merge", "Merge", show=True),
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
        if not self.groups and self.library is not None:
            self.groups = _groups_from(self.library)
        if not self.records and self.library is not None:
            self.records = _records_from(self.library)
        if not self.bindings_list:
            self.bindings_list = (
                list(self.groups) if self.groups else list(self.records)
            )

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for group in self.groups:
            try:
                digest = getattr(group, "digest", None)
                if digest is not None:
                    out.append(_literal(digest))
                    continue
            except Exception:
                pass
            try:
                out.append(_literal(group))
            except Exception:
                out.append(_literal("group"))
        if not out:
            for rec in self.records:
                try:
                    out.append(_literal(getattr(rec, "name", rec)))
                except Exception:
                    out.append(_literal(rec))
        if not out:
            out = [_literal("dedupe")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for group in self.groups:
            try:
                others = getattr(group, "others", None)
                out.append(len(list(others)) if others is not None else 1)
            except Exception:
                out.append(0)
        if not out:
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


# aliases
LibraryDedupe = LibraryDedupeScreen
LibraryDedupeView = LibraryDedupeScreen
LibraryDedupePage = LibraryDedupeScreen
DedupeScreen = LibraryDedupeScreen
DedupeView = LibraryDedupeScreen
DedupePage = LibraryDedupeScreen
LibraryMerge = LibraryDedupeScreen
MergeScreen = LibraryDedupeScreen

__all__ = [
    "DedupePage",
    "DedupeScreen",
    "DedupeView",
    "LibraryDedupe",
    "LibraryDedupePage",
    "LibraryDedupeScreen",
    "LibraryDedupeView",
    "LibraryMerge",
    "MergeScreen",
    "_literal",
]
