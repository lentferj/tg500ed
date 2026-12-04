# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""The write gate, the undo log, and the session that uses both.

The family invariant is that nothing is written to the instrument without a
backup, an armed gate, a read-back and a way back.  :class:`SessionGate` is
the one gate object the CLI and the TUI share: it is unarmed until
:meth:`SessionGate.arm` is given a completed, checksum-clean backup, and
:meth:`SessionGate.check` is the main-thread check to run before a worker is
created.  It implements :class:`tg500.bridge.WriteGate`, so the same object
can be handed to :class:`~tg500.bridge.Bridge`.

:class:`WriteSession` wraps a bridge with an :class:`UndoLog`.  A gated write
reads the record first, sends the new one, read-backs it, and records the
previous record as the inverse.  The entry is recorded as soon as the send
happens, so a read-back failure does not erase the way back.  :meth:`undo`
writes the most recent inverse and repeats, last-in first-out, until the log
is empty.  Undo is itself a gated write.

Nothing here touches a port; it drives whatever :class:`Bridge` it is given.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from tg500 import dumps
from tg500.backup import Backup
from tg500.bridge import Bridge, WriteRefused

__all__ = [
    "BackupRequired",
    "SessionGate",
    "UndoEntry",
    "UndoError",
    "UndoLog",
    "WriteSession",
]


class UndoError(Exception):
    """An undo operation cannot proceed as asked."""


class BackupRequired(UndoError):
    """The gate was asked to arm without a complete backup."""


class SessionGate:
    """A write gate that cannot arm without a complete backup.

    The object is deliberately small and shared: one instance is passed to
    the CLI or TUI, to the :class:`~tg500.bridge.Bridge`, and to
    :class:`WriteSession`.  ``check`` is safe to call on the main thread
    before a worker is spawned; the bridge calls it again on every write.
    """

    def __init__(self) -> None:
        self._backup: Backup | None = None
        self._armed = False

    @property
    def armed(self) -> bool:
        return self._armed and self._backup is not None

    @armed.setter
    def armed(self, value: bool) -> None:
        # WriteGate's protocol has a settable ``armed``.  Setting it true
        # must still go through arm(); only closing it is allowed here.
        if value:
            raise BackupRequired("arm the gate with a backup, not by assignment")
        self._armed = False

    @property
    def backup(self) -> Backup | None:
        return self._backup

    def arm(self, backup: Backup) -> None:
        """Arm the gate, but only for a complete, checksum-clean backup."""
        if not backup.entries:
            raise BackupRequired("refusing to arm without a backup record")
        if backup.checksum_failures:
            raise BackupRequired("refusing to arm: the backup has checksum failures")
        if not backup.manifest_path.is_file():
            raise BackupRequired(
                f"refusing to arm: no manifest at {backup.manifest_path}"
            )
        self._backup = backup
        self._armed = True

    def disarm(self) -> None:
        """Close the gate; the recorded backup stays available for re-arming."""
        self._armed = False

    def check(self, action: str) -> None:
        """Refuse unless the gate is armed and a backup is still recorded."""
        if not self.armed:
            raise WriteRefused(f"write gate is closed; cannot {action}")


@dataclass(frozen=True)
class UndoEntry:
    """The inverse of one gated write."""

    action: str
    before: dumps.Record
    after: dumps.Record


class UndoLog:
    """A last-in, first-out stack of record inverses."""

    def __init__(self) -> None:
        self._entries: list[UndoEntry] = []

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[UndoEntry]:
        return iter(self._entries)

    @property
    def entries(self) -> tuple[UndoEntry, ...]:
        return tuple(self._entries)

    @property
    def last(self) -> UndoEntry | None:
        return self._entries[-1] if self._entries else None

    def record(
        self, action: str, before: dumps.Record, after: dumps.Record
    ) -> UndoEntry:
        """Push the inverse of one write, in write order."""
        entry = UndoEntry(action=action, before=before, after=after)
        self._entries.append(entry)
        return entry

    def pop(self) -> UndoEntry | None:
        """Remove and return the most recent inverse."""
        if not self._entries:
            return None
        return self._entries.pop()

    def clear(self) -> None:
        self._entries.clear()


class WriteSession:
    """Gated writes with read-back and a repeatable undo log."""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge
        self.log = UndoLog()

    @property
    def gate(self) -> SessionGate | None:
        gate = self.bridge.gate
        if isinstance(gate, SessionGate):
            return gate
        return None

    def _require_gate(self, action: str) -> None:
        gate = self.bridge.gate
        if gate is None:
            raise WriteRefused(f"write gate is absent; cannot {action}")
        gate.check(action)
        if not gate.armed:
            raise WriteRefused(f"write gate is not armed; cannot {action}")

    def write(self, record: dumps.Record, *, action: str = "") -> dumps.Record:
        """Read the old record, write the new one, read back, and log the inverse."""
        label = action or f"write {record.kind} {record.name}"
        self._require_gate(label)
        before = self.bridge.read_record(record.fmt, record.mt, record.mn)
        self.bridge.write_record(record)
        # Record the way back as soon as the send happened.  If the read-back
        # fails, the inverse must still be available.
        self.log.record(label, before, record)
        return self.bridge.read_back(record)

    def undo(self) -> UndoEntry | None:
        """Undo the most recent write; return ``None`` when there is none."""
        entry = self.log.last
        if entry is None:
            return None
        label = f"undo {entry.action}"
        self._require_gate(label)
        self.bridge.write_record(entry.before)
        self.bridge.read_back(entry.before)
        self.log.pop()
        return entry

    def undo_all(self) -> int:
        """Undo every recorded write, newest first; return the count undone.

        Each inverse is itself a gated write with read-back (see :meth:`undo`).
        Stops at the first failure, leaving that entry on the log, and a locked
        gate refuses everything without sending anything.  ``0`` means there
        was nothing to undo.
        """
        count = 0
        while self.undo() is not None:
            count += 1
        return count
