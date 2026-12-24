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
source file once, link the stored set to the user-wave voice rows that came
from that file (performances and preset/card voices need no samples), and
answer the small questions the library window asks per row.

Every helper tolerates a missing store (``None``) and duck-typed row objects,
so a library without a sidecar behaves exactly as it did before.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from tg500 import sampleplan, syxdb, waveassets, wvall
from vinsynlib import staging

__all__ = [
    "UNLINKED_MARKER",
    "asset_counts",
    "asset_detail",
    "asset_marker",
    "asset_path_for",
    "asset_summary",
    "backup_library",
    "capture_and_link",
    "needs_assets",
    "open_asset_store",
    "reconcile",
    "record_has_assets",
    "record_wave_number",
    "unlinked_rows",
    "wave_in_set",
    "wave_source_paths",
]

_ASSET_DB_NAME = "wave_assets.sqlite"
_WAVE_SUFFIXES = (".g01", ".g02")
#: Archive members worth an automatic capture attempt during a scan: only
#: the disk images.  A ``.syx`` member is not auto-discovered here;
#: :func:`capture_and_link` still captures it when handed the provenance
#: directly (the ingest capture handles an embedded-wave ``.syx`` before
#: reconcile ever scans for wave sources).
_ARCHIVE_MEMBER_SUFFIXES = (".g01", ".g02")
_SDS_DIR_NAMES = ("Samples", "samples")
_ARCHIVE_PREFIX = "archive-v1:"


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

    Archive provenance (``archive-v1:``) is recognised by decoding it and
    looking at its innermost member: only a ``.g01``/``.g02`` member counts
    as a wave source without touching the filesystem, exactly like a plain
    ``.G01`` path that may not exist yet.  A ``.syx`` (or any other) archive
    member is not auto-discovered here, so a scan never materialises an
    archive just to decide; :func:`capture_and_link` still captures any
    archive provenance it is handed directly, so such a member is captured
    when a caller names it.  A malformed ``archive-v1:`` string is not a
    wave source here; :func:`capture_and_link` reports it as a failure
    instead.  A plain (non-archive) ``.syx`` path is unaffected: it still
    qualifies via a sibling ``Samples`` directory or an embedded image.
    """
    decoded = staging.decode_archive_provenance(value)
    if decoded is not None:
        _archive, members = decoded
        innermost = members[-1] if members else ""
        return Path(innermost).suffix.lower() in _ARCHIVE_MEMBER_SUFFIXES
    if value.startswith(_ARCHIVE_PREFIX):
        return False
    path = Path(value)
    if path.suffix.lower() in _WAVE_SUFFIXES:
        return True
    return _has_sibling_sds_directory(path) or _embeds_wave_image(path)


def _has_sibling_sds_directory(path: Path) -> bool:
    """Whether a ``Samples``/``samples`` directory sits beside ``path``."""
    for name in _SDS_DIR_NAMES:
        try:
            if (path.parent / name).is_dir():
                return True
        except OSError:
            continue
    return False


def _embeds_wave_image(path: Path) -> bool:
    """Whether the file's scanned prefix carries an ``SY85WVALL`` image."""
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
    """A comparable absolute spelling of a path, or ``""`` when empty.

    Archive provenance is not a filesystem path -- resolving it would
    mangle the JSON member chain -- so it compares by its exact text.
    The same applies to a malformed ``archive-v1:`` string, which
    :func:`capture_and_link` then reports as a failure for that text.
    """
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if (
        staging.decode_archive_provenance(text) is not None
        or text.startswith(_ARCHIVE_PREFIX)
    ):
        return text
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


def _record_payload(record: Any) -> bytes | None:
    """The record payload bytes carried by a row, whichever field holds them.

    Import records carry ``raw``; library (``SyxRecord``) rows -- the rows
    this module links -- carry the same bytes in ``record`` instead, which
    is why :func:`tg500.sampleplan.record_needs_samples` (it reads ``raw``
    only) cannot be applied to them directly.  Dict rows use the same keys.
    """
    for name in ("raw", "record", "data", "payload"):
        value = _field(record, name)
        if value is None:
            continue
        if isinstance(value, (bytes, bytearray, memoryview)):
            return bytes(value)
    return None


def _record_needs_samples(record: Any) -> bool:
    """Whether a row references user-RAM wave bank 3 and so needs samples.

    This is the :mod:`tg500.sampleplan` rule (``payload_needs_samples``,
    the rule behind ``record_needs_samples``): only a ``voice`` whose
    payload byte 119 names bank ``VOICE_WAVE_USER_BANK`` (3) needs sample
    assets.  Performances and every other kind, preset/card voices, and
    rows with no recognisable kind/payload never need them.
    """
    kind = _field(record, "kind")
    kind = getattr(kind, "value", kind)
    if isinstance(kind, (bytes, bytearray)):
        kind = bytes(kind).decode("ascii", errors="ignore")
    if isinstance(kind, str):
        kind = kind.strip().lower()
    payload = _record_payload(record)
    if payload is None:
        return False
    return sampleplan.payload_needs_samples(kind, payload)


def _note_failure(failures: list[str] | None, path: object) -> None:
    """Append ``path`` to a caller's failure list, when one was given."""
    if failures is not None:
        failures.append(str(path))


def _path_may_exist(value: str) -> bool:
    """Whether a source may still be there to capture from.

    Archive provenance exists when its outermost archive does; the member
    itself is only known once materialised.  A malformed ``archive-v1:``
    string counts as present so :func:`capture_and_link` records it as a
    failure rather than :func:`reconcile` silently skipping it.
    """
    text = str(value)
    decoded = staging.decode_archive_provenance(text)
    if decoded is not None:
        archive, _members = decoded
        try:
            return archive.expanduser().exists()
        except OSError:
            return False
    if text.startswith(_ARCHIVE_PREFIX):
        return True
    try:
        return Path(text).expanduser().exists()
    except OSError:
        return False


def _is_readable_file(path: Path) -> bool:
    """Whether ``path`` is an existing readable regular file."""
    try:
        return path.is_file() and os.access(path, os.R_OK)
    except OSError:
        return False


def _capture_for_link(  # noqa: PLR0913 -- the capture options
    store: Any,
    text: str,
    *,
    period_ns: int | None,
    sds_dir: str | Path | None,
    local_path: str | Path | None = None,
    skipped: dict[int, str] | None = None,
) -> Any:
    """Capture ``text`` into ``store``, materialising archive provenance.

    A malformed ``archive-v1:`` string also takes the archive branch:
    materialisation raises :class:`ArchiveError` for it, which the caller
    records as a failure.  Plain paths keep the original call shape.

    When ``local_path`` names an existing readable file and ``text`` is
    archive provenance (decodable or malformed), that staged file is
    captured directly with ``text`` passed through as the provenance, so
    the archive is not decoded again; sibling ``Disk2``/``Samples``
    members already sit beside it in the staged tree.  An unusable
    ``local_path`` falls back to materialising as before.
    """
    # Only passed when asked for, so a store without the option still works.
    extra: dict[str, Any] = {} if skipped is None else {"skipped": skipped}
    decoded = staging.decode_archive_provenance(text)
    if decoded is not None or text.startswith(_ARCHIVE_PREFIX):
        if local_path is not None:
            staged_path = Path(local_path)
            if _is_readable_file(staged_path):
                return store.capture_source(
                    staged_path,
                    period_ns=period_ns,
                    sds_dir=sds_dir,
                    provenance=text,
                    **extra,
                )
        with staging.materialize_source(
            text, temp_prefix="tg500-materialize-"
        ) as staged_path:
            return store.capture_source(
                staged_path,
                period_ns=period_ns,
                sds_dir=sds_dir,
                provenance=text,
                **extra,
            )
    return store.capture_source(
        text, period_ns=period_ns, sds_dir=sds_dir, **extra
    )


def _unlink_root_link(store: Any, record: Any) -> bool:
    """Remove ``record``'s root link, when it has one and the store allows it.

    Returns whether a link was removed.  Used for matching rows that do
    not need samples, so a stale root link left by an earlier broad link
    does not keep marking a performance or preset voice as carrying wave
    assets.  Stores without ``unlink_record`` are left as they are.
    """
    record_id = _record_id(record)
    if record_id is None or _linked_set(store, record) is None:
        return False
    unlink = getattr(store, "unlink_record", None)
    if not callable(unlink):
        return False
    try:
        unlink(record_id, role="root")
    except (sqlite3.Error, waveassets.WaveAssetError, TypeError):
        return False
    return True


def _write_root_link(store: Any, record: Any, stored_id: int) -> bool:
    """Link ``record`` to ``stored_id`` as root, replacing a stale root.

    Returns whether a link was written.  A row already linked to this set
    is left alone; a row linked to a different set first loses its root
    link (when the store can unlink), so it never keeps preferring an old
    set.  Stores without ``unlink_record`` keep the plain link behaviour.
    """
    record_id = _record_id(record)
    if record_id is None:
        return False
    existing = _linked_set(store, record)
    if existing is not None and existing.id == stored_id:
        return False
    try:
        if existing is not None:
            unlink = getattr(store, "unlink_record", None)
            if callable(unlink):
                unlink(record_id, role="root")
        store.link_record(record_id, stored_id, "root")
    except (sqlite3.Error, waveassets.WaveAssetError):
        return False
    return True


def _matching_records(library: Any, target: str) -> list[Any]:
    """Library rows whose normalised source path is exactly ``target``.

    Rows share few distinct source paths, so each distinct spelling is
    normalised (a filesystem ``resolve``) once rather than once per row.
    """
    cache: dict[str, str] = {}
    matching: list[Any] = []
    for record in _library_records(library):
        raw = _field(record, "source_path")
        key = "" if raw is None else str(raw)
        normalised = cache.get(key)
        if normalised is None:
            normalised = cache[key] = _normalised_path(raw)
        if normalised == target:
            matching.append(record)
    return matching


def record_wave_number(record: Any) -> int | None:
    """The user-RAM wave number a row's voice references, or ``None``."""
    return _record_wave_number(record)


def _record_wave_number(record: Any) -> int | None:
    """The user-RAM wave number a row's voice references, or ``None``."""
    payload = _record_payload(record)
    if payload is None:
        return None
    try:
        wave = sampleplan.parse_voice_wave(payload)
    except sampleplan.SamplePlanError:
        return None
    return wave.number


def wave_in_set(record: Any, stored: Any) -> bool:
    """Whether the wave a sample-needing row references is in ``stored``.

    A disk's voices may point at waves that live on another disk; such a
    row cannot be written from this set (it has no waveform for it) and is
    therefore never linked to it.  A row whose wave cannot be read is
    treated as absent.
    """
    number = _record_wave_number(record)
    if number is None or stored is None:
        return False
    return any(waveform.number == number for waveform in stored.waveforms)


def _links_to(record: Any, stored: Any) -> bool:
    """Whether ``record`` belongs linked to ``stored``."""
    return _record_needs_samples(record) and wave_in_set(record, stored)


def _unlink_non_linkable(store: Any, records: Iterable[Any], stored: Any) -> None:
    """Remove stale root links from rows that do not belong on ``stored``.

    That is rows that need no samples and sample-needing rows whose wave
    is absent from the captured set (it lives on another disk).  A row
    ``stored`` itself is linked to is kept only when it is linkable.
    """
    for record in records:
        if not _links_to(record, stored):
            _unlink_root_link(store, record)


def _unlink_non_needing(store: Any, records: Iterable[Any]) -> None:
    """Remove stale root links from rows that do not need samples."""
    for record in records:
        if not _record_needs_samples(record):
            _unlink_root_link(store, record)


def _link_needing(store: Any, records: Iterable[Any], stored: Any) -> int:
    """Link every row whose wave is in ``stored``; return links written."""
    links = 0
    for record in records:
        if _links_to(record, stored) and _write_root_link(store, record, stored.id):
            links += 1
    return links


def capture_and_link(  # noqa: PLR0913 - the capture options are the call contract
    store: waveassets.WaveAssetStore | None,
    library: Any,
    source_path: str,
    *,
    period_ns: int | None = None,
    sds_dir: str | Path | None = None,
    failures: list[str] | None = None,
    local_path: str | Path | None = None,
    reasons: dict[str, str] | None = None,
    skipped: dict[int, str] | None = None,
) -> int:
    """Capture one source file's wave assets and link its library rows.

    Only rows that need samples are linked: by the
    :mod:`tg500.sampleplan` rule, a ``voice`` whose payload byte 119 names
    user-RAM wave bank 3 (``VOICE_WAVE_USER_BANK``).  Performances, every
    other kind and preset/card voices from the same source are not linked,
    and a stale root link on such a matching row is removed where the
    store supports unlinking, so it does not keep showing wave assets.

    Returns how many record links were written (unlinks are not links).  A
    repeated capture writes none: the content-addressed set is the same,
    and a row already linked to it is left alone.  A missing store, an
    uncapturable file or a broken library is a quiet zero, never an
    exception into the UI.  When ``failures`` is given, a path whose
    capture raised (including a WVALL failure a store let escape) is
    appended to it, so its length is the failure count for the caller.
    ``reasons``, when given, also maps each failed path to the error text,
    so a caller can say *why* a file's samples were not captured.
    ``skipped`` maps the index of each waveform that could not be read to
    the reason: the file's other waveforms still capture and link, and only
    voices on a skipped waveform stay unlinked.

    An ``archive-v1:`` provenance string is materialised first -- sibling
    ``Disk2`` and ``Samples`` members inside the archive resolve against
    the staged layout -- and the bare staged path is captured with the
    provenance passed through, so the stored set carries the durable
    archive provenance rather than a temporary staging path.  Rows are
    matched against the provenance text itself.  This direct capture
    works for any archive member handed to it, including a ``.syx``
    member that :func:`wave_source_paths` does not auto-discover.  A
    needing row whose existing root link points at a different set has
    that stale root link removed before the new set is linked, so a
    record never keeps preferring an old set; the replaced row still
    counts as one written link.

    ``local_path``, when given for archive provenance, is an
    already-staged copy of the member (for example during ingest, while
    the staging tree holding its sibling ``Disk2``/``Samples`` members
    is still open): an existing readable file there is captured
    directly, with the durable provenance passed through as above,
    instead of decoding the archive again.  Without a usable
    ``local_path`` -- and for plain paths, whose handling is unchanged --
    the archive is materialised as before.
    """
    if store is None or library is None:
        return 0
    target = _normalised_path(source_path)
    if not target:
        return 0
    text = str(source_path).strip()
    matching = _matching_records(library, target)
    try:
        stored = _capture_for_link(
            store,
            text,
            period_ns=period_ns,
            sds_dir=sds_dir,
            local_path=local_path,
            skipped=skipped,
        )
    except (
        staging.ArchiveError,
        OSError,
        sqlite3.Error,
        waveassets.WaveAssetError,
        wvall.WvallError,
    ) as exc:
        _note_failure(failures, source_path)
        if reasons is not None:
            reasons[str(source_path)] = str(exc) or exc.__class__.__name__
        _unlink_non_needing(store, matching)
        return 0
    if stored is None:
        _unlink_non_needing(store, matching)
        return 0

    _unlink_non_linkable(store, matching, stored)
    return _link_needing(store, matching, stored)


def reconcile(
    store: waveassets.WaveAssetStore | None,
    library: Any,
    paths: Iterable[str] | None = None,
    *,
    period_ns: int | None = None,
    failures: list[str] | None = None,
) -> int:
    """Capture every wave-bearing path and link its rows; return link count.

    ``paths`` defaults to :func:`wave_source_paths` over the whole library.
    Paths that no longer exist are skipped, so a library whose source disk is
    gone still opens; an archive provenance exists when its outermost
    archive does.  A path whose capture fails -- including a
    :class:`tg500.wvall.WvallError` or :class:`vinsynlib.staging.ArchiveError`
    a store or helper lets escape -- is counted and skipped, never raised
    into the UI: when ``failures`` is given, each such path is appended to
    it, so ``len(failures)`` is the failure count while the return value
    stays the link count.
    """
    if store is None:
        return 0
    if paths is None:
        paths = wave_source_paths(_library_records(library))
    total = 0
    for path in paths:
        if not path:
            continue
        if not _path_may_exist(str(path)):
            continue
        try:
            if failures is None:
                total += capture_and_link(
                    store, library, str(path), period_ns=period_ns
                )
            else:
                total += capture_and_link(
                    store,
                    library,
                    str(path),
                    period_ns=period_ns,
                    failures=failures,
                )
        except (
            staging.ArchiveError,
            wvall.WvallError,
            waveassets.WaveAssetError,
            OSError,
            sqlite3.Error,
        ):
            _note_failure(failures, path)
            continue
    return total


def _device_state_path(library_path: str | None) -> Path:
    """The device manifest that belongs with the library's sidecar."""
    return Path(asset_path_for(library_path)).with_name("wave_device_state.json")


def _verify_library_backup(path: Path) -> None:
    """Require the snapshot to be a readable, intact SQLite database."""
    uri = f"{path.resolve().as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        rows = connection.execute("PRAGMA integrity_check").fetchall()
    finally:
        connection.close()
    if rows != [("ok",)]:
        raise waveassets.WaveAssetError(f"integrity check failed for {path}: {rows!r}")


def _snapshot_library(library: Path, copy: Path) -> None:
    """Create and verify a snapshot without opening the source for writing."""
    with tempfile.NamedTemporaryFile(dir=copy.parent, delete=False) as temp:
        temporary = Path(temp.name)
    try:
        uri = f"{library.resolve().as_uri()}?mode=ro"
        source = sqlite3.connect(uri, uri=True)
        try:
            snapshot = sqlite3.connect(temporary)
            try:
                source.backup(snapshot)
            finally:
                snapshot.close()
        finally:
            source.close()
        _verify_library_backup(temporary)
        os.replace(temporary, copy)
    finally:
        temporary.unlink(missing_ok=True)


def _copy_companions(
    library_path: str, target: Path
) -> list[tuple[Path, Path]]:
    copied: list[tuple[Path, Path]] = []
    companions = (
        Path(asset_path_for(library_path)),
        _device_state_path(library_path),
    )
    for base in companions:
        for source in (base, Path(f"{base}-wal"), Path(f"{base}-shm")):
            if source.is_file():
                copy = target / source.name
                shutil.copy2(source, copy)
                copied.append((source, copy))
    return copied


def backup_library(
    library_path: str | None,
    destination: str | Path,
    *,
    force: bool = False,
) -> list[tuple[Path, Path]]:
    """Copy the library, its sidecar and the device manifest into a directory.

    The library is opened read-only for an online SQLite snapshot including
    committed WAL data, without running migrations; the copy must pass
    ``PRAGMA integrity_check``); sidecar and device manifest travel as
    companions with their journals, a missing companion is skipped.  Returns
    ``(source, copy)`` pairs, library first; in-memory -> nothing; a missing
    library file, a non-empty destination without ``force``, an unreadable
    library or a failed integrity check raise ``WaveAssetError``.
    """
    if library_path in (None, ":memory:"):
        return []
    library = Path(library_path)
    if not library.is_file():
        raise waveassets.WaveAssetError(f"library {library} does not exist")
    try:
        target = Path(destination)
        if target.exists() and not target.is_dir():
            raise waveassets.WaveAssetError(f"{target} is not a directory")
        if target.is_dir() and any(target.iterdir()) and not force:
            raise waveassets.WaveAssetError(
                f"{target} is not empty; pass force to overwrite"
            )
        target.mkdir(parents=True, exist_ok=True)
        copy = target / library.name
        if copy.resolve() == library.resolve():
            raise waveassets.WaveAssetError("backup destination is the live database")
        if any(Path(f"{copy}{suffix}").exists() for suffix in ("-wal", "-shm")):
            raise waveassets.WaveAssetError(
                "backup destination has existing SQLite journals"
            )
        _snapshot_library(library, copy)

        return [(library, copy), *_copy_companions(library_path, target)]
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        if isinstance(exc, waveassets.WaveAssetError):
            raise
        raise waveassets.WaveAssetError(str(exc)) from exc


def needs_assets(record: Any) -> bool:
    """Whether a library row references user-RAM waves, so it can be linked.

    Public spelling of the link rule: only such rows are ever linked to a
    wave set, so only they can be "unlinked" in a meaningful sense.
    """
    return _record_needs_samples(record)


def unlinked_rows(
    store: Any, linked_ids: set[int] | None, records: Iterable[Any]
) -> int:
    """How many sample-needing rows of one source file still need a link.

    Like counting ``needs_assets`` rows without a link, except that rows
    whose wave is absent from the set their siblings are linked to (the
    wave lives on another disk) are not counted: they are deliberately
    unlinked, and counting them would re-capture the file on every open.
    ``linked_ids`` is the optional set of linked row ids, as the library
    screen builds it; without it the store is asked per row.
    """
    needing = [record for record in records if _record_needs_samples(record)]

    def linked(record: Any) -> bool:
        if linked_ids is not None:
            rid = _record_id(record)
            return rid is not None and rid in linked_ids
        return record_has_assets(store, record)

    missing = [record for record in needing if not linked(record)]
    if not missing or len(missing) == len(needing):
        return len(missing)
    sibling = next(record for record in needing if linked(record))
    stored = _linked_set(store, sibling)
    if stored is None:
        return len(missing)
    return sum(1 for record in missing if wave_in_set(record, stored))


def record_has_assets(store: waveassets.WaveAssetStore | None, record: Any) -> bool:
    """Whether a library row is linked to any stored wave set.

    Uses the store's cheap link query when it has one; loading the whole
    set (with its PCM) per row made the library's ``S`` column cost seconds.
    """
    has_link = getattr(store, "has_link", None)
    if callable(has_link):
        record_id = _record_id(record)
        if record_id is None:
            return False
        try:
            return bool(has_link(record_id))
        except Exception:
            return False
    return _linked_set(store, record) is not None


#: Marker for a voice that plays a user-RAM wave but has no linked samples.
UNLINKED_MARKER = "(s!)"


def asset_marker(store: waveassets.WaveAssetStore | None, record: Any) -> str:
    """The table's short marker.

    ``"(s)"`` when the row is linked to a stored wave set.  ``"(s!)"`` when
    the voice plays a user-RAM wave (so it depends on sample RAM) but
    nothing is linked: the samples are missing from the library, so sending
    the voice would not bring them along.  Empty for every other row.  The
    second is decided from the record's own bytes, so it costs nothing.
    """
    if record_has_assets(store, record):
        return "(s)"
    return UNLINKED_MARKER if _record_needs_samples(record) else ""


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
