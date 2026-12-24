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
#
# You should have received a copy of the GNU General Public License along
# with this program. If not, see <https://www.gnu.org/licenses/>.

"""Safely clear the sysex library and its tg500ed sidecars.

Clearing is destructive, so the actual backup/lock/verify/delete is
delegated to :func:`vinsynlib.syxdb.clear_library`: it takes a portable
lock beside the library (``fcntl`` on POSIX, ``msvcrt`` on Windows),
copies the library and every sidecar into the backup directory as an
online SQLite snapshot, verifies the library copy (``PRAGMA
integrity_check`` and the same record count) and each sidecar copy
(sidecar-defined stats), then clears sidecars before records while the
library's write reservation is held until the delete commits.  This
module supplies the two tg500ed sidecars: the wave-asset store
(backed up, verified by its asset counts, then cleared) and the
device-state manifest (backed up and verified by size and CRC-32, but
never changed).

A persistent library whose asset sidecar exists is refused outright
when no asset store is supplied, because clearing only the records
would leave ``record_wave_set`` links behind for reused record ids to
inherit.  When no sidecar file exists, a records-only clear is allowed.
An in-memory library has nothing persistent to back up or lock, so it
is simply cleared.
"""

from __future__ import annotations

import sqlite3
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tg500ed import libraryassets, safety
from vinsynlib import syxdb as _syxdb

__all__ = ["ClearReport", "LibraryClearError", "clear_library"]

#: The shared clear's refusal, re-exported so callers (the library
#: screen) keep a single error type to catch.
LibraryClearError = _syxdb.LibraryClearError

#: Module-level alias, resolved at call time (see ``_safety_dir_function``),
#: so tests may patch either ``tg500ed.safety.new_safety_dir`` or this name.
_ORIGINAL_NEW_SAFETY_DIR = safety.new_safety_dir
new_safety_dir = _ORIGINAL_NEW_SAFETY_DIR

_ASSET_QUERIES = (
    ("samples", "SELECT COUNT(*) FROM sample_data"),
    ("keymaps", "SELECT COUNT(*) FROM sample_keymap"),
    ("sets", "SELECT COUNT(*) FROM wave_set"),
    ("links", "SELECT COUNT(*) FROM record_wave_set"),
)


@dataclass(frozen=True)
class ClearReport:
    """What a clear removed, and where its backup went."""

    backup_dir: Path | None
    records: int
    assets: dict[str, int]
    library_path: str


def _resolve_library_path(library: Any, library_path: Any) -> str:
    """The effective library path: the argument, else ``library.path``."""
    raw = library_path if library_path is not None else getattr(
        library, "path", None
    )
    if raw is None or not str(raw).strip():
        return ":memory:"
    return str(raw)


def _safety_dir_function() -> Any:
    """``new_safety_dir``, honouring patches on either module."""
    current = globals().get("new_safety_dir")
    if current is not None and current is not _ORIGINAL_NEW_SAFETY_DIR:
        return current
    return safety.new_safety_dir


def _backup_destination(backup_dir: str | Path | None) -> Path:
    """The backup directory: the caller's, or a fresh safety dir."""
    if backup_dir is not None:
        return Path(backup_dir)
    try:
        return Path(_safety_dir_function()("library-clear-"))
    except LibraryClearError:
        raise
    except Exception as exc:
        raise LibraryClearError(
            f"cannot create a backup directory: {exc}"
        ) from exc


def _normalise_counts(raw: Any) -> dict[str, int]:
    """A ``dict[str, int]`` copy of a sidecar's count mapping."""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise LibraryClearError("clear_assets did not return asset counts")
    try:
        return {str(key): int(value) for key, value in raw.items()}
    except (TypeError, ValueError) as exc:
        raise LibraryClearError(
            "clear_assets did not return asset counts"
        ) from exc


def _sqlite_asset_stats(path: Path) -> dict[str, int]:
    """The verified asset stats of the sidecar database at ``path``."""
    try:
        uri = f"{path.expanduser().resolve().as_uri()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
    except (sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
        raise LibraryClearError(f"cannot open {path} read-only: {exc}") from exc
    try:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
        if len(rows) != 1 or str(rows[0][0]) != "ok":
            raise LibraryClearError(
                f"integrity check failed for {path}: {rows!r}"
            )
        stats: dict[str, int] = {}
        for key, query in _ASSET_QUERIES:
            row = connection.execute(query).fetchone()
            if row is None:
                raise LibraryClearError(f"no asset stats readable in {path}")
            stats[key] = int(row[0])
        return stats
    except LibraryClearError:
        raise
    except (sqlite3.Error, TypeError, ValueError) as exc:
        raise LibraryClearError(
            f"cannot read asset stats from {path}: {exc}"
        ) from exc
    finally:
        connection.close()


class _AssetSidecar:
    """The wave-asset sidecar, cleared and verified with the library."""

    def __init__(self, store: Any, path: Path) -> None:
        self._store = store
        self._path = path

    @property
    def path(self) -> Path:
        """The sidecar's file."""
        return self._path

    def stats(self, path: Path | None = None) -> dict[str, int]:
        """The live asset counts, or those of a copy at ``path``."""
        return _sqlite_asset_stats(self._path if path is None else path)

    def clear(self) -> dict[str, int]:
        """Delete the sidecar's contents and report what was removed."""
        return _normalise_counts(self._store.clear_assets())


class _ManifestSidecar:
    """The device-state manifest, backed up and verified but never changed."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        """The manifest's file."""
        return self._path

    def stats(self, path: Path | None = None) -> dict[str, int]:
        """The manifest's size and CRC-32, live or from a copy."""
        target = self._path if path is None else path
        data = target.read_bytes()
        return {"bytes": len(data), "crc32": zlib.crc32(data)}

    def clear(self) -> dict[str, int]:
        """The manifest is preserved; clearing it removes nothing."""
        return {}


def _shared_store(library: Any) -> _syxdb.SyxLibrary:
    """The vinsynlib store the shared clear operates on."""
    shared = getattr(library, "shared", library)
    if not isinstance(shared, _syxdb.SyxLibrary):
        raise LibraryClearError("the library cannot clear its records")
    return shared


def clear_library(
    library: Any,
    store: Any | None = None,
    *,
    library_path: str | None = None,
    backup_dir: str | Path | None = None,
) -> ClearReport:
    """Back up, verify, then clear the library and its tg500ed sidecars.

    The real work is :func:`vinsynlib.syxdb.clear_library`: it holds a
    portable lock beside the library, copies the library and every
    sidecar into ``backup_dir`` (or a fresh ``library-clear-`` safety
    directory) as an online SQLite snapshot, verifies the library copy
    (record count over a read-only connection after an integrity-checked
    backup) and each sidecar copy, then clears sidecars before records
    while a write reservation keeps other library writers out until the
    delete commits.  The two tg500ed sidecars are the wave-asset store
    (cleared and reported) and the device-state manifest (backed up and
    verified, but never changed).

    A persistent library whose asset sidecar exists is refused when
    ``store`` is ``None``, because clearing only the records would
    leave ``record_wave_set`` links behind for reused record ids to
    inherit.  When no sidecar file exists, a records-only clear is
    allowed and the report's ``assets`` is empty.  When a store is
    given but no sidecar file exists, the store is cleared after the
    records (there is no sidecar to back up) and a failure is reported
    with the verified backup left in place.  An in-memory library needs
    no backup (``backup_dir`` is reported as ``None``) and no lock.
    """
    shared = _shared_store(library)
    effective = _resolve_library_path(shared, library_path)

    if effective == ":memory:":
        sidecars: list[_syxdb.Sidecar] = []
        asset_sidecar: _AssetSidecar | None = None
        if store is not None:
            asset_sidecar = _AssetSidecar(store, Path(":memory:"))
            sidecars.append(asset_sidecar)
        shared_report = _syxdb.clear_library(
            shared, backup_dir=":memory:", sidecars=sidecars
        )
        assets = (
            dict(shared_report.sidecars[0])
            if asset_sidecar is not None
            else {}
        )
        return ClearReport(
            backup_dir=None,
            records=shared_report.records,
            assets=assets,
            library_path=":memory:",
        )

    sidecar = Path(libraryassets.asset_path_for(effective))
    if store is None and sidecar.is_file():
        raise LibraryClearError(
            f"refusing to clear {effective}: the asset sidecar {sidecar} "
            "exists but no asset store was supplied (missing asset "
            "store); clearing the records alone would leave stale "
            "record_wave_set links that reused record ids could inherit"
        )

    destination = _backup_destination(backup_dir)
    sidecars = []
    asset_sidecar = None
    if store is not None and sidecar.is_file():
        asset_sidecar = _AssetSidecar(store, sidecar)
        sidecars.append(asset_sidecar)
    manifest = sidecar.with_name("wave_device_state.json")
    if manifest.is_file():
        sidecars.append(_ManifestSidecar(manifest))

    shared_report = _syxdb.clear_library(
        shared, backup_dir=destination, sidecars=sidecars
    )

    if asset_sidecar is not None:
        assets = dict(shared_report.sidecars[0])
    elif store is not None:
        try:
            assets = _normalise_counts(store.clear_assets())
        except Exception as exc:
            raise LibraryClearError(
                "failed to clear the library assets after clearing the "
                f"records; the verified backup remains at {destination}: "
                f"{exc}"
            ) from exc
    else:
        assets = {}

    return ClearReport(
        backup_dir=destination,
        records=shared_report.records,
        assets=assets,
        library_path=effective,
    )
