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

"""Safely clear the sysex library and its wave-asset sidecar.

Clearing is destructive, so a persistent library is first copied -- with
its asset sidecar and device manifest -- into an empty backup directory,
and the copy is verified (it opens read-only, passes
``PRAGMA integrity_check`` and holds the same record count and asset
stats as the live stores) before anything is deleted.  An advisory lock
beside the library serialises concurrent clears.  Assets are cleared
before records, so a failure cannot leave records cleared while their
``record_wave_set`` links survive to be inherited by reused record ids;
a persistent library whose asset sidecar exists is refused outright
when no asset store is supplied.  Only rows inside the two databases are
removed: the device-state manifest and every existing backup are left
exactly as they were.  An in-memory library has nothing persistent to
back up or lock, so it is simply cleared.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tg500ed import libraryassets, safety

__all__ = ["ClearReport", "LibraryClearError", "clear_library"]

#: Module-level aliases, resolved at call time (see ``_backup_function``
#: and ``_safety_dir_function``), so tests may patch either
#: ``tg500ed.libraryassets.backup_library`` / ``tg500ed.safety`` or the
#: names on this module.
_ORIGINAL_BACKUP_LIBRARY = libraryassets.backup_library
_ORIGINAL_NEW_SAFETY_DIR = safety.new_safety_dir
backup_library = _ORIGINAL_BACKUP_LIBRARY
new_safety_dir = _ORIGINAL_NEW_SAFETY_DIR

_ASSET_QUERIES = (
    ("samples", "SELECT COUNT(*) FROM sample_data"),
    ("keymaps", "SELECT COUNT(*) FROM sample_keymap"),
    ("sets", "SELECT COUNT(*) FROM wave_set"),
    ("links", "SELECT COUNT(*) FROM record_wave_set"),
)


class LibraryClearError(RuntimeError):
    """The library could not be cleared safely; nothing was changed."""


@dataclass(frozen=True)
class ClearReport:
    """What a clear removed, and where its backup went."""

    backup_dir: Path | None
    records: int
    assets: dict[str, int]
    library_path: str


# --- path and lock ------------------------------------------------------------


def _resolve_library_path(library: Any, library_path: Any) -> str:
    """The effective library path: the argument, else ``library.path``."""
    raw = library_path if library_path is not None else getattr(
        library, "path", None
    )
    if raw is None or not str(raw).strip():
        return ":memory:"
    return str(raw)


def _lock_path(library_path: str) -> Path:
    """The advisory-lock file beside a persistent library."""
    return Path(f"{library_path}.clear.lock")


@contextmanager
def _hold_lock(lock_path: Path) -> Iterator[None]:
    """Hold ``lock_path`` exclusively, or raise before anything changes."""
    try:
        import fcntl
    except ImportError as exc:  # pragma: no cover - non-POSIX platforms
        raise LibraryClearError(
            "cannot take the clear lock: fcntl is unavailable"
        ) from exc
    try:
        handle = lock_path.open("a+")
    except OSError as exc:
        raise LibraryClearError(
            f"cannot open the clear lock {lock_path}: {exc}"
        ) from exc
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LibraryClearError(
                f"library is locked by another clear ({lock_path}): {exc}"
            ) from exc
        yield
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass


# --- backup plumbing ------------------------------------------------------------


def _backup_function() -> Any:
    """The backup writer, honouring patches on either module."""
    current = globals().get("backup_library")
    if current is not None and current is not _ORIGINAL_BACKUP_LIBRARY:
        return current
    return libraryassets.backup_library


def _safety_dir_function() -> Any:
    """``new_safety_dir``, honouring patches on either module."""
    current = globals().get("new_safety_dir")
    if current is not None and current is not _ORIGINAL_NEW_SAFETY_DIR:
        return current
    return safety.new_safety_dir


def _prepare_backup_dir(backup_dir: str | Path | None) -> Path:
    """An empty/new destination: the caller's, or a fresh safety dir."""
    if backup_dir is not None:
        destination = Path(backup_dir)
        try:
            if destination.exists() and not destination.is_dir():
                raise LibraryClearError(
                    f"backup destination {destination} is not a directory"
                )
            if destination.is_dir() and any(destination.iterdir()):
                raise LibraryClearError(
                    f"backup destination {destination} is not empty"
                )
        except OSError as exc:
            raise LibraryClearError(
                f"cannot use backup destination {destination}: {exc}"
            ) from exc
        return destination
    try:
        return Path(_safety_dir_function()("library-clear-"))
    except LibraryClearError:
        raise
    except Exception as exc:
        raise LibraryClearError(f"cannot create a backup directory: {exc}") from exc


def _make_backup(destination: Path, library_path: str) -> None:
    """Copy the live files into ``destination`` or raise unchanged."""
    try:
        _backup_function()(library_path, destination)
    except LibraryClearError:
        raise
    except Exception as exc:
        raise LibraryClearError(
            f"failed to back up the library to {destination}: {exc}"
        ) from exc


# --- read-only SQLite verification ----------------------------------------------


def _open_readonly(path: Path) -> sqlite3.Connection:
    """A read-only connection to ``path``, or a clear error."""
    try:
        uri = f"{path.expanduser().resolve().as_uri()}?mode=ro"
    except (OSError, RuntimeError, ValueError) as exc:
        raise LibraryClearError(f"cannot open {path} read-only: {exc}") from exc
    try:
        return sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise LibraryClearError(f"cannot open {path} read-only: {exc}") from exc


def _check_integrity(connection: sqlite3.Connection, path: Path) -> None:
    """Require ``PRAGMA integrity_check`` to answer exactly ``ok``."""
    try:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
    except sqlite3.Error as exc:
        raise LibraryClearError(f"integrity check failed for {path}: {exc}") from exc
    if len(rows) != 1 or str(rows[0][0]) != "ok":
        raise LibraryClearError(f"integrity check failed for {path}: {rows!r}")


def _sqlite_record_count(path: Path) -> int:
    """The verified ``records`` row count of the database at ``path``."""
    connection = _open_readonly(path)
    try:
        _check_integrity(connection, path)
        row = connection.execute("SELECT COUNT(*) FROM records").fetchone()
        if row is None:
            raise LibraryClearError(f"no record count readable in {path}")
        return int(row[0])
    except LibraryClearError:
        raise
    except (sqlite3.Error, TypeError, ValueError) as exc:
        raise LibraryClearError(f"cannot read records from {path}: {exc}") from exc
    finally:
        connection.close()


def _normalise_stats(raw: Any) -> dict[str, int] | None:
    """A ``dict[str, int]`` copy of a stats mapping, or ``None``."""
    if not isinstance(raw, dict):
        return None
    try:
        return {str(key): int(value) for key, value in raw.items()}
    except (TypeError, ValueError):
        return None


def _sqlite_asset_stats(path: Path) -> dict[str, int]:
    """The verified asset stats of the sidecar database at ``path``."""
    connection = _open_readonly(path)
    try:
        _check_integrity(connection, path)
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
        raise LibraryClearError(f"cannot read asset stats from {path}: {exc}") from exc
    finally:
        connection.close()


def _object_record_count(library: Any) -> int | None:
    """The live row count from the library object, when it can answer."""
    count = getattr(library, "count", None)
    if callable(count):
        for kwargs in ({"inactive": True}, {}):
            try:
                return int(count(**kwargs))
            except TypeError:
                continue
            except Exception:
                break
    list_records = getattr(library, "list_records", None)
    if callable(list_records):
        for kwargs in ({"inactive": True}, {}):
            try:
                return len(list(list_records(**kwargs)))
            except TypeError:
                continue
            except Exception:
                break
    return None


def _live_record_count(library: Any, library_path: str) -> int:
    """How many records the live library holds right now."""
    counted = _object_record_count(library)
    if counted is not None:
        return counted
    try:
        return _sqlite_record_count(Path(library_path))
    except LibraryClearError as exc:
        raise LibraryClearError(
            f"cannot count the live records in {library_path}: {exc}"
        ) from exc


def _same_path(first: str, second: Path) -> bool:
    """Whether two spellings name the same file, best effort."""
    try:
        return Path(first).expanduser().resolve() == second.expanduser().resolve()
    except (OSError, RuntimeError):
        return first == str(second)


def _store_asset_stats(store: Any, sidecar: Path) -> dict[str, int] | None:
    """The store's own stats, when it is this library's sidecar store."""
    if store is None:
        return None
    stats = getattr(store, "stats", None)
    if not callable(stats):
        return None
    store_path = getattr(store, "path", None)
    if store_path is not None:
        text = str(store_path)
        if text == ":memory:" or not _same_path(text, sidecar):
            return None
    try:
        return _normalise_stats(stats())
    except Exception:
        return None


def _expected_asset_stats(
    store: Any, sidecar: Path, sidecar_existed: bool
) -> list[dict[str, int]]:
    """Stats the copied sidecar must match, from the live sidecar/store."""
    if not sidecar_existed:
        return []
    expected = [_sqlite_asset_stats(sidecar)]
    from_store = _store_asset_stats(store, sidecar)
    if from_store is not None and from_store not in expected:
        expected.append(from_store)
    return expected


def _verify_backup(
    destination: Path,
    library_path: str,
    live_records: int,
    sidecar: Path,
    expected_assets: list[dict[str, int]],
) -> None:
    """Require the backup to hold exactly the live stores' contents."""
    copied_library = destination / Path(library_path).name
    if not copied_library.is_file():
        raise LibraryClearError(
            f"backup is missing the library file {copied_library}"
        )
    copied_records = _sqlite_record_count(copied_library)
    if copied_records != live_records:
        raise LibraryClearError(
            f"backup holds {copied_records} records, "
            f"the live library holds {live_records}"
        )
    if not expected_assets:
        return
    copied_sidecar = destination / sidecar.name
    if not copied_sidecar.is_file():
        raise LibraryClearError(f"backup is missing the asset sidecar {copied_sidecar}")
    copied_stats = _sqlite_asset_stats(copied_sidecar)
    for expected in expected_assets:
        if copied_stats != expected:
            raise LibraryClearError(
                f"backup asset stats {copied_stats} do not match "
                f"the live stats {expected}"
            )


# --- clearing ---------------------------------------------------------------------


def _clear_records(library: Any) -> int:
    """Delete every library row, wrapping any refusal as a clear error."""
    clear = getattr(library, "clear_records", None)
    if not callable(clear):
        raise LibraryClearError("the library cannot clear its records")
    try:
        result = clear()
    except LibraryClearError:
        raise
    except Exception as exc:
        raise LibraryClearError(f"failed to clear the library records: {exc}") from exc
    try:
        return int(result)
    except (TypeError, ValueError) as exc:
        raise LibraryClearError(
            "clear_records did not return a record count"
        ) from exc


def _clear_assets(store: Any) -> dict[str, int]:
    """Delete every asset row, wrapping any refusal as a clear error."""
    clear = getattr(store, "clear_assets", None)
    if not callable(clear):
        raise LibraryClearError("the asset store cannot clear its assets")
    try:
        result = clear()
    except LibraryClearError:
        raise
    except Exception as exc:
        raise LibraryClearError(f"failed to clear the library assets: {exc}") from exc
    if result is None:
        return {}
    normalised = _normalise_stats(result)
    if normalised is None:
        raise LibraryClearError("clear_assets did not return asset counts")
    return normalised


def clear_library(
    library: Any,
    store: Any | None = None,
    *,
    library_path: str | None = None,
    backup_dir: str | Path | None = None,
) -> ClearReport:
    """Back up, verify, then clear the library (and its assets, if given).

    A persistent library is copied to ``backup_dir`` (or a fresh
    ``library-clear-`` safety directory) under an advisory lock, and the
    copy is verified against the live stores before any row is deleted.
    Any backup, verification or lock failure raises
    :class:`LibraryClearError` with the data untouched; a failure while
    clearing also raises, with the verified backup left in place.  The
    device-state manifest and existing backups are never touched.  An
    in-memory library needs no backup (``backup_dir`` is reported as
    ``None``) and no lock, and may be cleared without a store.  A
    persistent library whose asset sidecar exists is refused when
    ``store`` is ``None`` (a missing asset store), because clearing only
    the records would leave ``record_wave_set`` links behind for reused
    record ids to inherit; when no sidecar exists, a records-only clear
    is allowed and the report's ``assets`` is empty.  When a store is
    given, its assets are cleared before the records, so an asset-clear
    failure leaves the records (and their links) untouched, while a
    record-clear failure after the assets are gone still raises with
    the verified backup in place.
    """
    effective = _resolve_library_path(library, library_path)
    if effective == ":memory:":
        assets = _clear_assets(store) if store is not None else {}
        records = _clear_records(library)
        return ClearReport(
            backup_dir=None, records=records, assets=assets, library_path=effective
        )
    sidecar = Path(libraryassets.asset_path_for(effective))
    if store is None and sidecar.is_file():
        raise LibraryClearError(
            f"refusing to clear {effective}: the asset sidecar {sidecar} "
            "exists but no asset store was supplied (missing asset "
            "store); clearing the records alone would leave stale "
            "record_wave_set links that reused record ids could inherit"
        )
    with _hold_lock(_lock_path(effective)):
        destination = _prepare_backup_dir(backup_dir)
        live_records = _live_record_count(library, effective)
        sidecar_existed = sidecar.is_file()
        expected_assets = _expected_asset_stats(store, sidecar, sidecar_existed)
        _make_backup(destination, effective)
        _verify_backup(
            destination, effective, live_records, sidecar, expected_assets
        )
        assets = _clear_assets(store) if store is not None else {}
        try:
            records = _clear_records(library)
        except LibraryClearError as exc:
            if store is not None:
                raise LibraryClearError(
                    "failed to clear the library records after clearing "
                    f"the assets; the verified backup remains at "
                    f"{destination}: {exc}"
                ) from exc
            raise
        return ClearReport(
            backup_dir=destination,
            records=records,
            assets=assets,
            library_path=effective,
        )
