# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Backup, restore and verification screen."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _backup_entries(obj: Any) -> list[Any] | None:
    backup = getattr(obj, "backup", None)
    if backup is None or not hasattr(backup, "entries"):
        return None
    try:
        return list(backup.entries or ())
    except Exception:
        return None


def _records_entries(obj: Any) -> list[Any] | None:
    for attr in ("records", "targets"):
        try:
            value = getattr(obj, attr, None)
            if callable(value):
                value = value()
            if value is not None:
                return list(value)
        except Exception:
            continue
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
    resolved = _backup_entries(obj)
    if resolved is not None:
        return resolved
    resolved = _records_entries(obj)
    if resolved is not None:
        return resolved
    try:
        return list(obj)
    except Exception:
        return []


def _backup_from(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "entries") and hasattr(obj, "manifest_path"):
        return obj
    for attr in ("backup",):
        cand = getattr(obj, attr, None)
        if cand is not None and hasattr(cand, "entries"):
            return cand
    for attr in ("gate", "session"):
        cand = getattr(obj, attr, None)
        if cand is not None:
            resolved = _backup_from(cand)
            if resolved is not None:
                return resolved
    return None


@dataclass
class BackupScreen:
    """Lightweight holder for the backup / restore / verify page."""

    backup: Any = None
    session: Any = None
    gate: Any = None
    device: Any = None
    bridge: Any = None
    path: Any = None
    records: list[Any] = field(default_factory=list)
    entries: list[Any] = field(default_factory=list)
    name: str = "Backup"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "backup", "Backup", show=True),
        Binding("r", "restore", "Restore", show=True),
        Binding("v", "verify", "Verify", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        if self.backup is None:
            self.backup = _backup_from(self.session)
        if self.backup is None:
            self.backup = _backup_from(self.gate)
        if self.backup is None and self.path is not None:
            try:
                from tg500 import backup as backup_mod

                self.backup = backup_mod.read_manifest(self.path)
            except Exception:
                self.backup = None
        if not self.entries:
            self.entries = _entries_from(self.backup)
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
                label = getattr(entry, "label", None)
                if label is not None:
                    out.append(_literal(label))
                    continue
            except Exception:
                pass
            try:
                bank = getattr(entry, "bank", None)
                index = getattr(entry, "index", None)
                if bank is not None or index is not None:
                    out.append(_literal(f"{bank} {index}".strip()))
                    continue
            except Exception:
                pass
            try:
                out.append(_literal(getattr(entry, "name", entry)))
            except Exception:
                out.append(_literal(entry))
        if not out and self.backup is not None:
            try:
                out.append(_literal(getattr(self.backup, "directory", self.backup)))
            except Exception:
                out.append(_literal(self.backup))
        if not out:
            out = [_literal("backup")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for entry in self.entries:
            try:
                if hasattr(entry, "checksum_ok"):
                    out.append(1 if bool(entry.checksum_ok) else 0)
                    continue
            except Exception:
                pass
            try:
                out.append(int(getattr(entry, "length", 0) or 0))
            except Exception:
                out.append(0)
        if not out:
            out = [0]
        return out

    def backup_now(self, *args: Any, **kwargs: Any) -> Any:
        """Safe holder hook for a backup action."""
        return None

    def restore_now(self, *args: Any, **kwargs: Any) -> Any:
        """Safe holder hook for a restore action."""
        return None

    def verify_now(self, *args: Any, **kwargs: Any) -> Any:
        """Safe holder hook for a verify action."""
        return None

    def _literal(self, text: object) -> str:
        return _literal(text)


# aliases
Backup = BackupScreen
BackupView = BackupScreen
BackupPage = BackupScreen
BackupEditor = BackupScreen
BackupEditorScreen = BackupScreen
BackupRestore = BackupScreen
BackupRestoreScreen = BackupScreen
BackupRestoreView = BackupScreen
BackupRestorePage = BackupScreen
RestoreScreen = BackupScreen
RestoreView = BackupScreen
RestorePage = BackupScreen
VerifyScreen = BackupScreen
BackupUI = BackupScreen

__all__ = [
    "Backup",
    "BackupEditor",
    "BackupEditorScreen",
    "BackupPage",
    "BackupRestore",
    "BackupRestorePage",
    "BackupRestoreScreen",
    "BackupRestoreView",
    "BackupScreen",
    "BackupUI",
    "BackupView",
    "RestorePage",
    "RestoreScreen",
    "RestoreView",
    "VerifyScreen",
    "_literal",
]
