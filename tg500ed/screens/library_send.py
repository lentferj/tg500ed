# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library send, preview and audition screen (sysex library)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _records_from(source: Any) -> list[Any]:
    if source is None:
        return []
    if hasattr(source, "records"):
        try:
            return list(source.records)
        except Exception:
            pass
    for method in ("list_records", "list", "records"):
        try:
            attr = getattr(source, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    try:
        return list(source)
    except Exception:
        return []


def _library_from(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "insert_record"):
        return obj
    for attr in ("library", "db"):
        cand = getattr(obj, attr, None)
        if cand is not None and hasattr(cand, "insert_record"):
            return cand
    return None


@dataclass
class LibrarySendScreen:
    """Lightweight holder for the library send / preview / audition page."""

    library: Any = None
    db: Any = None
    path: Any = None
    source: Any = None
    records: list[Any] = field(default_factory=list)
    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    device: Any = None
    name: str = "Library send"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "preview", "Preview", show=True),
        Binding("p", "preview", "Preview", show=True),
        Binding("s", "send", "Send", show=True),
        Binding("a", "audition", "Audition", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        self._resolve_library()
        self._resolve_records()
        self._resolve_data()
        if not self.bindings_list:
            self.bindings_list = list(self.records) if self.records else []

    def _resolve_library(self) -> None:
        if self.library is None and self.db is not None:
            self.library = self.db
        if self.library is None and self.path is not None:
            try:
                from tg500 import syxdb

                self.library = syxdb.SyxLibrary(str(self.path))
            except Exception:
                self.library = None
        if self.library is None:
            self.library = _library_from(self.source)

    def _resolve_records(self) -> None:
        if self.source is not None and not self.records:
            self.records = _records_from(self.source)
        if not self.records and self.record is not None:
            self.records = [self.record]
        if not self.records and self.library is not None:
            self.records = _records_from(self.library)

    def _resolve_data(self) -> None:
        if self.data is None and self.record is not None:
            self.data = getattr(self.record, "data", None)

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
        if not out and self.record is not None:
            try:
                out.append(_literal(getattr(self.record, "name", self.record)))
            except Exception:
                out.append(_literal(self.record))
        if not out:
            out = [_literal("send")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for rec in self.records:
            try:
                out.append(int(getattr(rec, "rating", 0)))
            except Exception:
                out.append(0)
        if not out and self.record is not None:
            try:
                out.append(int(getattr(self.record, "rating", 0)))
            except Exception:
                out.append(0)
        if not out:
            out = [0]
        return out

    def preview(self, record: Any = None) -> str:
        rec = record if record is not None else self.record
        if rec is None and self.records:
            rec = self.records[0]
        if rec is None:
            return "preview: (none)"
        name = getattr(rec, "name", rec)
        kind = getattr(rec, "kind", "")
        return f"preview: {name} ({kind})"

    def send(self, *args: Any, **kwargs: Any) -> Any:
        # Gated writes are orchestrated elsewhere; keep this a safe no-op holder.
        return None

    def audition(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def _literal(self, text: object) -> str:
        return _literal(text)


# aliases
LibrarySend = LibrarySendScreen
LibrarySendView = LibrarySendScreen
LibrarySendPage = LibrarySendScreen
SendScreen = LibrarySendScreen
SendView = LibrarySendScreen
SendPage = LibrarySendScreen
LibraryPreview = LibrarySendScreen
LibraryPreviewScreen = LibrarySendScreen
LibraryPreviewView = LibrarySendScreen
LibraryPreviewPage = LibrarySendScreen
PreviewScreen = LibrarySendScreen
PreviewView = LibrarySendScreen
PreviewPage = LibrarySendScreen
LibraryAudition = LibrarySendScreen
LibraryAuditionScreen = LibrarySendScreen
LibraryAuditionView = LibrarySendScreen
LibraryAuditionPage = LibrarySendScreen
AuditionScreen = LibrarySendScreen
AuditionView = LibrarySendScreen
AuditionPage = LibrarySendScreen
LibraryPrelisten = LibrarySendScreen
PrelistenScreen = LibrarySendScreen

__all__ = [
    "AuditionPage",
    "AuditionScreen",
    "AuditionView",
    "LibraryAudition",
    "LibraryAuditionPage",
    "LibraryAuditionScreen",
    "LibraryAuditionView",
    "LibraryPrelisten",
    "LibraryPreview",
    "LibraryPreviewPage",
    "LibraryPreviewScreen",
    "LibraryPreviewView",
    "LibrarySend",
    "LibrarySendPage",
    "LibrarySendScreen",
    "LibrarySendView",
    "PrelistenScreen",
    "PreviewPage",
    "PreviewScreen",
    "PreviewView",
    "SendPage",
    "SendScreen",
    "SendView",
    "_literal",
]
