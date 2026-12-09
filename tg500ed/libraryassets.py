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

"""Sample assets for records in the sysex library.

The library stores records; a wave-bearing import also carries sample data
that belongs in the :mod:`tg500.waveassets` sidecar beside it.  These helpers
keep that sidecar out of the library's way: they open it best-effort, capture a
source file once, link the stored set to the rows that came from that file, and
answer the small questions the library window asks per row.

Every helper tolerates a missing store (``None``) and duck-typed row objects,
so a library without a sidecar behaves exactly as it did before.
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from tg500 import syxdb, waveassets

__all__ = [
    "asset_counts",
    "asset_detail",
    "asset_marker",
    "asset_path_for",
    "asset_summary",
    "backup_library",
    "capture_and_link",
    "open_asset_store",
    "reconcile",
    "record_has_assets",
    "wave_source_paths",
]

_ASSET_DB_NAME = "wave_assets.sqlite"
_WAVE_SUFFIXES = (".g01", ".g02")
_SDS_DIR_NAMES = ("Samples", "samples")


def asset_path_for(library_path: str | None) -> str:
    """The sidecar database that belongs with ``library_path``.

    A real library file keeps its assets beside it; an in-memory library
    keeps its assets in memory; no library path uses the application's data
    directory, where the default library lives.
    """
    if library_path == ":memory:":
        return ":memory:"
    if library_path:
        return str(Path(library_path).with_name(_ASSET_DB_NAME))
    return str(Path(syxdb.Bound.data_dir()) / _ASSET_DB_NAME)


def open_asset_store(app: Any) -> waveassets.WaveAssetStore | None:
    """Open ``app``'s asset sidecar, or ``None`` when it cannot be opened.

    A demo run without a library path uses an in-memory sidecar, exactly as
    its library is in-memory.  Any SQLite or filesystem error disables the
    assets instead of breaking the library window.
    """
    library_path = getattr(app, "library_path", None)
    if library_path is None and getattr(app, "demo", False):
        library_path = ":memory:"
    try:
        return waveassets.WaveAssetStore(asset_path_for(library_path))
    except (sqlite3.Error, OSError, waveassets.WaveAssetError):
        return None


def _field(record: Any, name: str) -> Any:
    """One attribute of a row object, or of a mapping-shaped row."""
    if isinstance(record, dict):
        return record.get(name)
    return getattr(record, name, None)


#: The embedded wave-memory image's own tag; a plain record file may carry it.
_WVALL_MAGIC = b"SY85WVALL"
#: How much of a record file to scan for the embedded wave image.
#:
#: Real ``.G01`` containers place ``SY85WVALL`` at 80-128 KiB, so a bounded
#: prefix is enough and avoids reading a whole disk image just to test it.
_WVALL_SCAN_BYTES = 256 * 1024


def _looks_like_wave_source(value: str) -> bool:
    """Whether a source path is worth capturing.

    The wave-bearing containers are the ``.G01``/``.G02`` disk images; a
    plain record file qualifies when a sibling ``Samples`` directory supplies
    SDS headers, or when the file itself embeds an ``SY85WVALL`` image.  Only
    the last test reads the file, and only its bytes -- never a device.
    """
    path = Path(value)
    if path.suffix.lower() in _WAVE_SUFFIXES:
        return True
    for name in _SDS_DIR_NAMES:
        try:
            if (path.parent / name).is_dir():
                return True
        except OSError:
            continue
    try:
        if not path.is_file():
            return False
        with path.open("rb") as handle:
            return _WVALL_MAGIC in handle.read(_WVALL_SCAN_BYTES)
    except OSError:
        return False


def wave_source_paths(records: Iterable[Any]) -> list[str]:
    """Distinct non-empty source paths that may carry wave data.

    The order is first-seen and duplicates collapse by exact text, so a
    library imported from one disk captures that disk once.
    """
    paths: list[str] = []
    seen: set[str] = set()
    for record in records:
        raw = _field(record, "source_path")
        if not raw:
            continue
        text = str(raw)
        if not text or text in seen:
            continue
        if not _looks_like_wave_source(text):
            continue
        seen.add(text)
        paths.append(text)
    return paths


def _normalised_path(value: Any) -> str:
    """A comparable absolute spelling of a path, or ``""`` when empty."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    path = Path(text).expanduser()
    try:
        return str(path.resolve())
    except (OSError, RuntimeError):
        return str(path)


def _library_records(library: Any) -> list[Any]:
    """Every row of a duck-typed library, inactive ones included."""
    if library is None:
        return []
    try:
        return list(library.list_records(inactive=True))
    except TypeError:
        try:
            return list(library.list_records())
        except Exception:
            return []
    except Exception:
        return []


def _record_id(record: Any) -> int | None:
    value = _field(record, "id")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _linked_set(store: Any, record: Any) -> Any:
    """The set linked to a record, or ``None`` for a missing/broken link."""
    if store is None:
        return None
    record_id = _record_id(record)
    if record_id is None:
        return None
    try:
        return store.set_for_record(record_id)
    except Exception:
        return None


def capture_and_link(
    store: waveassets.WaveAssetStore | None,
    library: Any,
    source_path: str,
    *,
    period_ns: int | None = None,
    sds_dir: str | Path | None = None,
) -> int:
    """Capture one source file's wave assets and link its library rows.

    Returns how many record links were written.  A repeated capture writes
    none: the content-addressed set is the same, and a row already linked to
    it is left alone.  A missing store, an uncapturable file or a broken
    library is a quiet zero, never an exception into the UI.
    """
    if store is None or library is None:
        return 0
    target = _normalised_path(source_path)
    if not target:
        return 0
    try:
        stored = store.capture_source(source_path, period_ns=period_ns, sds_dir=sds_dir)
    except (OSError, sqlite3.Error, waveassets.WaveAssetError):
        return 0
    if stored is None:
        return 0

    links = 0
    for record in _library_records(library):
        if _normalised_path(_field(record, "source_path")) != target:
            continue
        record_id = _record_id(record)
        if record_id is None:
            continue
        existing = _linked_set(store, record)
        if existing is not None and existing.id == stored.id:
            continue
        try:
            store.link_record(record_id, stored.id, "root")
        except (sqlite3.Error, waveassets.WaveAssetError):
            continue
        links += 1
    return links


def reconcile(
    store: waveassets.WaveAssetStore | None,
    library: Any,
    paths: Iterable[str] | None = None,
    *,
    period_ns: int | None = None,
) -> int:
    """Capture every wave-bearing path and link its rows; return link count.

    ``paths`` defaults to :func:`wave_source_paths` over the whole library.
    Paths that no longer exist are skipped, so a library whose source disk is
    gone still opens.
    """
    if store is None:
        return 0
    if paths is None:
        paths = wave_source_paths(_library_records(library))
    total = 0
    for path in paths:
        if not path:
            continue
        try:
            if not Path(str(path)).expanduser().exists():
                continue
        except OSError:
            continue
        total += capture_and_link(store, library, str(path), period_ns=period_ns)
    return total


def _device_state_path(library_path: str | None) -> Path:
    """The device manifest that belongs with the library's sidecar."""
    return Path(asset_path_for(library_path)).with_name("wave_device_state.json")


def backup_library(
    library_path: str | None,
    destination: str | Path,
    *,
    force: bool = False,
) -> list[tuple[Path, Path]]:
    """Copy the library, its sidecar and the device manifest into a directory.

    Returns ``(source, copy)`` pairs for the files that existed.  A missing
    file is skipped rather than failing the backup; an in-memory library has
    nothing persistent to copy.  A non-empty destination is refused unless
    ``force`` is set.
    """
    if library_path in (None, ":memory:"):
        return []
    target = Path(destination)
    if target.exists():
        if not target.is_dir():
            raise waveassets.WaveAssetError(f"{target} is not a directory")
        if any(target.iterdir()) and not force:
            raise waveassets.WaveAssetError(
                f"{target} is not empty; pass force to overwrite"
            )
    target.mkdir(parents=True, exist_ok=True)
    library = Path(str(library_path))
    sources: list[Path] = [
        library,
        Path(asset_path_for(library_path)),
        _device_state_path(library_path),
    ]
    # A WAL-mode SQLite database is only consistent together with its
    # journal sidecars.  The shipped store uses the default rollback journal,
    # but a database created or opened by another tool may not, so copy the
    # sidecars whenever they exist.
    for base in list(sources):
        for suffix in ("-wal", "-shm"):
            sidecar = Path(f"{base}{suffix}")
            if sidecar.is_file():
                sources.append(sidecar)
    copied: list[tuple[Path, Path]] = []
    for source in sources:
        if not source.is_file():
            continue
        copy = target / source.name
        shutil.copy2(source, copy)
        copied.append((source, copy))
    return copied


def record_has_assets(store: waveassets.WaveAssetStore | None, record: Any) -> bool:
    """Whether a library row is linked to any stored wave set."""
    return _linked_set(store, record) is not None


def asset_marker(store: waveassets.WaveAssetStore | None, record: Any) -> str:
    """The table's short marker: ``"(s)"`` when the row has wave assets."""
    return "(s)" if record_has_assets(store, record) else ""


def asset_detail(store: waveassets.WaveAssetStore | None, record: Any) -> str:
    """The detail line's asset segment, e.g. ``samples 4 · waves 2 · set …``."""
    stored = _linked_set(store, record)
    if stored is None:
        return ""
    return (
        f"samples {len(stored.samples)} · waves {len(stored.waveforms)} "
        f"· set {stored.set_digest[:12]}"
    )


def asset_counts(
    store: waveassets.WaveAssetStore | None, records: Iterable[Any]
) -> tuple[int, int]:
    """Distinct wave sets and total samples across ``records``."""
    if store is None:
        return (0, 0)
    sets: set[int] = set()
    samples = 0
    for record in records:
        stored = _linked_set(store, record)
        if stored is None or stored.id in sets:
            continue
        sets.add(stored.id)
        samples += len(stored.samples)
    return (len(sets), samples)


def asset_summary(store: waveassets.WaveAssetStore | None, record: Any) -> list[str]:
    """Detailed asset lines for a modal display.

    Returns an empty list when no store or no linked set.  Lines:
    - set <digest[:12]> · <container> · <source_path>
    - samples N, keymaps N, waveforms N
    - one line per waveform: W<number:02d> "<name>" samples <from:02d>-<to:02d>
    - one line per sample (capped at 16): sample <number:03d> <frames> frames
      <period_ns> ns loop <loop_start>-<loop_end>
    """
    if store is None:
        return []
    stored = _linked_set(store, record)
    if stored is None:
        return []
    lines: list[str] = []
    lines.append(
        f"set {stored.set_digest[:12]} · {stored.source_container} · "
        f"{stored.source_path}"
    )
    lines.append(
        f"samples {len(stored.samples)} · keymaps {len(stored.keymaps)} · "
        f"waveforms {len(stored.waveforms)}"
    )
    for waveform in stored.waveforms:
        lines.append(
            f'W{waveform.number:02d} "{waveform.name}" samples '
            f"{waveform.from_sample:02d}-{waveform.to_sample:02d}"
        )
    for idx, sample in enumerate(stored.samples):
        if idx >= 16:
            remaining = len(stored.samples) - idx
            lines.append(f"... +{remaining} more")
            break
        pitch = getattr(sample, "pitch", 0x200A)
        source = getattr(sample, "rate_source", "sds")
        lines.append(
            f"sample {sample.number:03d} {sample.frames} frames "
            f"{sample.period_ns} ns pitch {pitch:#06x} ({source}) "
            f"loop {sample.loop_start}-{sample.loop_end}"
        )
    return lines
