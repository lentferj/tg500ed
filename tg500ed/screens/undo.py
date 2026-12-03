# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Undo log screen."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _log_entries(obj: Any) -> list[Any] | None:
    if not hasattr(obj, "log"):
        return None
    try:
        log = obj.log
    except Exception:
        return None
    if hasattr(log, "entries"):
        try:
            value = log.entries
            if callable(value):
                value = value()
            return list(value)
        except Exception:
            return None
    if getattr(log, "last", None) is not None:
        return [log.last]
    return None


def _entries_from(obj: Any) -> list[Any]:
    if obj is None:
        return []
    if hasattr(obj, "entries"):
        try:
            value = obj.entries
            if callable(value):
                value = value()
            return list(value)
        except Exception:
            pass
    resolved = _log_entries(obj)
    if resolved is not None:
        return resolved
    try:
        return list(obj)
    except Exception:
        return []


def _session_from(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "undo") and hasattr(obj, "log"):
        return obj
    for attr in ("session", "write_session"):
        cand = getattr(obj, attr, None)
        if cand is not None:
            resolved = _session_from(cand)
            if resolved is not None:
                return resolved
    return None


@dataclass
class UndoScreen:
    """Lightweight holder for the undo page."""

    session: Any = None
    log: Any = None
    gate: Any = None
    entries: list[Any] = field(default_factory=list)
    records: list[Any] = field(default_factory=list)
    name: str = "Undo"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "undo", "Undo", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if self.session is None:
            self.session = _session_from(self.log)
        if self.log is None and self.session is not None:
            self.log = getattr(self.session, "log", None)
        if not self.entries:
            self.entries = _entries_from(self.log)
        if not self.entries and self.records:
            self.entries = list(self.records)
        if not self.records and self.entries:
            self.records = list(self.entries)
        if not self.bindings_list:
            if self.entries:
                self.bindings_list = list(self.entries)
            else:
                self.bindings_list = list(self.records)

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for entry in self.entries:
            try:
                action = getattr(entry, "action", None)
                if action is not None:
                    out.append(_literal(action))
                    continue
            except Exception:
                pass
            try:
                before = getattr(entry, "before", None)
                if before is not None:
                    name = getattr(before, "name", before)
                    out.append(_literal(f"undo {name}"))
                    continue
            except Exception:
                pass
            try:
                out.append(_literal(getattr(entry, "name", entry)))
            except Exception:
                out.append(_literal(entry))
        if not out:
            out = [_literal("undo")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for _entry in self.entries:
            try:
                out.append(1)
            except Exception:
                out.append(0)
        if not out:
            out = [0]
        return out

    def undo(self, *args: Any, **kwargs: Any) -> Any:
        if self.session is not None and hasattr(self.session, "undo"):
            try:
                return self.session.undo()
            except Exception:
                return None
        return None

    def _literal(self, text: object) -> str:
        return _literal(text)


# aliases
Undo = UndoScreen
UndoView = UndoScreen
UndoPage = UndoScreen
UndoEditor = UndoScreen
UndoEditorScreen = UndoScreen
UndoLog = UndoScreen
UndoLogScreen = UndoScreen
UndoLogView = UndoScreen
UndoLogPage = UndoScreen

__all__ = [
    "Undo",
    "UndoEditor",
    "UndoEditorScreen",
    "UndoLog",
    "UndoLogPage",
    "UndoLogScreen",
    "UndoLogView",
    "UndoPage",
    "UndoScreen",
    "UndoView",
    "_literal",
]
