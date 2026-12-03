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

"""Printed names, bound to the TG500's banks.

The storage grammar is :mod:`vinsynlib.catalog`'s: display-numbered keys of
the form ``BANK:NNN`` (or ``BANK:KIND:NNN``), the ``"--"`` placeholder for a
slot nothing names, and the split between printed and live names. What this
module adds is the instrument's half -- where its generated catalog lives,
which bank ids it uses, and the one meaning a printed/live disagreement has
on this unit.

A TG500 bank is homogeneous, so keys here are kindless: ``int1-voices:007``
is the eighth slot of the first internal voice bank. The number is the same
zero-based index :mod:`tg500.banks` and the backup manifest use, which is
also how the unit's own 000..063 voice numbering reads.

The catalog file is generated locally from the user's own backup or unit and
lives in ``tg500/data/catalog.json``; that directory is gitignored, because
the names belong to Yamaha or to the user's work, not to this project. A
missing file is normal and means the browser shows slot numbers only.

Two names of the same file are deliberately kept apart. :func:`load` returns
printed names; :mod:`tg500.livenames` overlays what the unit answered. A
disagreement in a writable bank means the user has saved their own work
there; in a ROM bank it means the printed list is wrong, and the unit is
right. :meth:`Catalog.disagreement` words that distinction, while the
library itself only reports that the two differ.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

from tg500 import banks, dumps
from vinsynlib.catalog import (
    UNNAMED,
    Entry,
    display_to_wire,
    dump,
    make_key,
    split_key,
    wire_to_display,
)
from vinsynlib.catalog import (
    Catalog as _Catalog,
)
from vinsynlib.catalog import (
    load as _load,
)

__all__ = [
    "DEFAULT_PATH",
    "UNNAMED",
    "Catalog",
    "CatalogError",
    "Entry",
    "RecordReader",
    "display_to_wire",
    "dump",
    "empty",
    "from_backup",
    "from_device",
    "load",
    "make_key",
    "split_key",
    "wire_to_display",
]

#: Where the generated, gitignored catalog lives.
DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "catalog.json"
)


class CatalogError(Exception):
    """A name source could not be turned into a catalog."""


class RecordReader(Protocol):
    """What a unit read needs: one addressed bulk record at a time."""

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record: ...


class Catalog(_Catalog):
    """Printed names, plus whatever has been read from a unit.

    A thin binding over :class:`vinsynlib.catalog.Catalog`. It adds only the
    wording for a printed/live disagreement, which depends on the bank's
    writability and is the one thing the shared layer cannot know.
    """

    def disagreement(
        self,
        bank_id: str,
        number: int,
        *,
        writable: bool = False,
        kind: str = "",
    ) -> str | None:
        """Why the unit and the printed list differ here, or ``None``.

        Both name sources must speak for there to be a disagreement. In a
        writable bank it means somebody saved their own work; in a ROM bank
        it means the printed list is wrong and the unit is authoritative.
        """
        if not self.differs(bank_id, number, kind):
            return None
        if writable:
            return "saved over the factory preset"
        return "the printed list is wrong; the unit is right"


def empty() -> Catalog:
    """A catalog that knows no names. What you get with no data file."""
    return Catalog()


def load(path: str | None = None) -> Catalog:
    """Load the generated catalog, or an empty one when it is absent.

    Parsing -- including the per-row skip and its warning -- is the shared
    loader's. The binding only adopts the loaded state into the subclass so
    :meth:`Catalog.disagreement` is available at the call site.
    """
    base = _load(DEFAULT_PATH if path is None else path)
    bound = Catalog.__new__(Catalog)
    bound.__dict__.update(base.__dict__)
    return bound


def _name_of(name: str) -> str | None:
    """A usable name, or ``None`` for an empty or unreadable one."""
    cleaned = name.strip()
    if not cleaned or cleaned == dumps.UNKNOWN_NAME:
        return None
    return cleaned


def from_backup(
    directory: Path | str,
    *,
    profile: banks.Profile = banks.TG500,
) -> Catalog:
    """Read names from a tg500ed backup directory's manifest.

    The manifest already carries each record's bank, slot index and decoded
    name, so no ``.syx`` file is opened again. Edit buffers are not bank
    slots and the setup has no name row, so both are skipped; so is a slot
    whose name is empty or was unreadable. A missing or malformed manifest
    raises the backup layer's :class:`~tg500.backup.ManifestError`.
    """
    from tg500 import backup

    manifest = backup.read_manifest(directory)
    entries: list[Entry] = []
    for row in manifest.records:
        if row.bank == backup.EDIT_BUFFER_BANK:
            continue
        if row.kind == dumps.SETUP:
            continue
        name = _name_of(row.name)
        if name is None:
            continue
        entries.append(Entry(row.bank, row.index, name))
    source = (
        f"backup {Path(directory).resolve()} ({manifest.created_utc}); "
        f"profile {profile.name}"
    )
    return Catalog(entries, source=source)


def _read_bank(
    device: RecordReader,
    bank: banks.Bank,
    *,
    entries: list[Entry],
) -> None:
    """Read one direct bank's names into ``entries``."""
    if bank.memory_type is None:
        raise CatalogError(f"{bank.key} is direct-read but has no memory type")
    for index in range(bank.count):
        mn = bank.first + index
        record = device.read_record(bank.format, bank.memory_type, mn)
        if (record.fmt, record.mt, record.mn) != (bank.format, bank.memory_type, mn):
            raise CatalogError(
                f"{bank.key} {index:03d}: asked for {bank.format} "
                f"mt={bank.memory_type} mn={mn}, got {record.fmt} "
                f"mt={record.mt} mn={record.mn}"
            )
        name = _name_of(record.name)
        if name is not None:
            entries.append(Entry(bank.key, index, name))


def from_device(
    device: RecordReader,
    *,
    profile: banks.Profile = banks.TG500,
    source: str = "",
) -> Catalog:
    """Read the internal banks' names from a connected unit.

    Only banks the unit answers directly are read. ROM and card banks need
    a bank select before the edit-buffer dump, which changes the unit's
    current selection; that is left to the live scan rather than done by a
    catalog generator. Setup has no name row and is skipped. The session is
    read-only: this function requests records and nothing else.
    """
    entries: list[Entry] = []
    for bank in profile.banks:
        if not bank.present or bank.rom or not bank.direct_read:
            continue
        if bank.kind == dumps.SETUP:
            continue
        _read_bank(device, bank, entries=entries)
    label = source or f"unit ({profile.name})"
    return Catalog(entries, source=label)
