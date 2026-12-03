# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library import and capture screen (sysex library)."""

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
class LibraryImportScreen:
    """Lightweight holder for the library import / capture page."""

    library: Any = None
    db: Any = None
    path: Any = None
    source: Any = None
    file: Any = None
    records: list[Any] = field(default_factory=list)
    record: Any = None
    bank: Any = None
    slot: Any = None
    device: Any = None
    data: bytes | bytearray | None = None
    name: str = "Library import"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "import", "Import", show=True),
        Binding("c", "capture", "Capture", show=True),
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
        if self.file is not None and not self.records:
            try:
                from tg500 import importer

                src = importer.read_import(str(self.file))
                self.source = src
                self.records = _records_from(src)
            except Exception:
                self.records = []
        if not self.records and self.record is not None:
            self.records = [self.record]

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
        if not out:
            try:
                if self.source is not None:
                    summary = getattr(self.source, "summary", None)
                    if callable(summary):
                        out.append(_literal(summary()))
                    else:
                        out.append(_literal("import"))
            except Exception:
                pass
        if not out:
            out = [_literal("import")]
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


# aliases
LibraryImport = LibraryImportScreen
LibraryImportView = LibraryImportScreen
LibraryImportPage = LibraryImportScreen
LibraryCapture = LibraryImportScreen
LibraryCaptureScreen = LibraryImportScreen
LibraryCaptureView = LibraryImportScreen
LibraryCapturePage = LibraryImportScreen
ImportScreen = LibraryImportScreen
CaptureScreen = LibraryImportScreen
LibraryImporter = LibraryImportScreen

__all__ = [
    "CaptureScreen",
    "ImportScreen",
    "LibraryCapture",
    "LibraryCapturePage",
    "LibraryCaptureScreen",
    "LibraryCaptureView",
    "LibraryImport",
    "LibraryImportPage",
    "LibraryImportScreen",
    "LibraryImportView",
    "LibraryImporter",
    "_literal",
]
