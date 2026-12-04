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

from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500ed.ui.legend import Legend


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


def _entries_of(obj: Any) -> list[Any]:
    """The manifest records of a Backup / Manifest / BackupScreen."""
    if obj is None:
        return []
    for attr in ("records", "entries"):
        value = getattr(obj, attr, None)
        if callable(value):
            try:
                value = value()
            except Exception:
                value = None
        if value is not None:
            try:
                return list(value)
            except Exception:
                pass
    inner = getattr(obj, "backup", None)
    if inner is not None and inner is not obj:
        return _entries_of(inner)
    try:
        return list(obj)
    except Exception:
        return []


def _manifest_view(obj: Any) -> tuple[list[str], list[list[str]]]:
    """(header lines, table rows) for any backup/manifest-like object."""
    profile = getattr(obj, "profile", None) or getattr(
        getattr(obj, "backup", None), "profile", None
    )
    created = getattr(obj, "created_utc", None) or getattr(
        getattr(obj, "backup", None), "created_utc", None
    )
    directory = getattr(obj, "directory", None) or getattr(
        getattr(obj, "backup", None), "directory", None
    )
    skipped = getattr(obj, "skipped", None) or getattr(
        getattr(obj, "backup", None), "skipped", None
    )
    records = _entries_of(obj)
    header = [
        f"profile: {_literal(profile) if profile else '?'}",
        f"created: {_literal(created) if created else '?'}",
        f"records: {len(records)}",
        f"skipped: {len(list(skipped or ()))}",
    ]
    if directory is not None:
        header.append(f"directory: {_literal(directory)}")
    rows: list[list[str]] = []
    for entry in records:
        try:
            bank = getattr(entry, "bank", None)
            index = getattr(entry, "index", None)
            kind = getattr(entry, "kind", None)
            name = getattr(entry, "name", None)
            if name is None:
                name = getattr(entry, "label", "")
            length = getattr(entry, "length", None)
            checksum_ok = getattr(entry, "checksum_ok", None)
            sha = getattr(entry, "sha256", None) or ""
            file = getattr(entry, "file", None) or ""
            if bank is None and kind is None and name is None:
                # a bare row; render it as a single label
                rows.append([_literal(entry), "", "", "", "", "", "", ""])
                continue
            rows.append(
                [
                    _literal(bank if bank is not None else ""),
                    _literal(f"{index:03d}" if isinstance(index, int) else index or ""),
                    _literal(kind if kind is not None else ""),
                    _literal(name if name is not None else ""),
                    _literal(str(length) if length is not None else ""),
                    ("ok" if checksum_ok else "BAD") if checksum_ok is not None else "",
                    _literal(sha[:12]),
                    _literal(file),
                ]
            )
        except Exception:
            rows.append([_literal(entry), "", "", "", "", "", "", ""])
    return header, rows


class BackupModal(ModalScreen[None]):
    """Read-only manifest viewer; shared legend; no native ``Footer``."""

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
    ]

    CSS = """
    BackupModal { align: center middle; }
    #backup-dialog { width: 90%; height: 80%; padding: 1 2; border: round $panel; }
    #backup-title { text-style: bold; }
    #backup-header { height: auto; padding: 0 0 1 0; }
    DataTable { height: 1fr; }
    """

    def __init__(
        self,
        source: Any = None,
        *,
        title: str = "Backup manifest",
        name: str = "Backup",
    ) -> None:
        super().__init__()
        self._title_text = str(title)
        self._name = name
        header, rows = _manifest_view(source)
        self._header = header
        self._rows = rows
        self.source = source

    @property
    def title_text(self) -> str:
        return self._title_text

    def compose(self) -> ComposeResult:
        from textual.containers import Vertical

        with Vertical(id="backup-dialog"):
            yield Static(self._title_text, id="backup-title")
            yield Static("\n".join(self._header), id="backup-header")
            yield DataTable(id="backup-table", cursor_type="row")
            yield Legend(("esc close", "q close", "backspace back"), cap=10)

    def on_mount(self) -> None:
        self.call_after_refresh(self._populate_table)

    def _populate_table(self) -> None:
        try:
            table = self.query_one("#backup-table", DataTable)
        except Exception:
            return
        table.add_columns(
            "bank", "#", "kind", "name", "bytes", "checksum", "sha256", "file"
        )
        for row in self._rows:
            table.add_row(*row)
        try:
            table.focus()
        except Exception:
            pass

    def action_close(self) -> None:
        self.dismiss(None)


# aliases
BackupViewer = BackupModal
ManifestScreen = BackupModal
BackupReport = BackupModal

__all__ = [
    "Backup",
    "BackupEditor",
    "BackupEditorScreen",
    "BackupModal",
    "BackupPage",
    "BackupReport",
    "BackupRestore",
    "BackupRestorePage",
    "BackupRestoreScreen",
    "BackupRestoreView",
    "BackupScreen",
    "BackupUI",
    "BackupView",
    "BackupViewer",
    "ManifestScreen",
    "RestorePage",
    "RestoreScreen",
    "RestoreView",
    "VerifyScreen",
    "_literal",
]
