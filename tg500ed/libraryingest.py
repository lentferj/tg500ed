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

"""Shared recursive/archive library ingest service.

:func:`import_path` stages a file, directory or archive with
:mod:`tg500.archiveimport`, reads each candidate file with
:mod:`tg500.importer`, applies the duplicate policy, and inserts the
surviving records into a sysex library with durable provenance -- the
plain absolute path for a plain file, or the ``archive-v1:`` chain for
an archive member, never a temporary staging path.  Sample capture
runs while staging is still open (so archive members can be
materialised by :mod:`tg500ed.libraryassets`), and its failures are
reported as issues rather than aborting the import.

Counts are deterministic: ``scanned`` counts candidate files attempted
plus entries staging itself rejected; ``files_failed`` counts those
staging rejections plus candidate files whose read failed;
``imported`` and ``skipped`` count records (inserted, and turned away
by the duplicate policy or because the same sound is a hidden row, which
``hidden_skipped`` counts separately); ``linked`` sums the links written
by sample capture.  Staging issues, per-file read failures and sample-capture
failures all appear in ``issues``, in that order.  Non-record support
files -- SDS dumps under a ``Samples``/``samples`` directory or named
``sampleNN.syx``, and wave-only ``.G01``/``.G02`` containers -- are
scanned but quietly skipped: no issue, and not counted as failed.  A
record-store failure is reported once for the file current at the
time, stops the import, and still returns the counts gathered so far.
"""

from __future__ import annotations

import inspect
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tg500 import archiveimport, g01, importer
from tg500ed import libraryassets
from vinsynlib.syxdb import DuplicatePolicy, Insert, apply_policy

__all__ = ["IngestIssue", "IngestSummary", "import_path"]

#: Suffixes staged from directory and archive scans.  An explicitly
#: chosen single plain file is imported whatever its suffix; these only
#: scope the recursive/archive sweeps.
_IMPORT_SUFFIXES = (
    ".syx",
    ".sysex",
    ".mid",
    ".midi",
    ".g01",
    ".g02",
    ".bin",
)

#: SDS sample dumps are support files, not TG500 records: ``sampleNN.syx``
#: (any number of digits, any case) wherever it sits, and anything under a
#: ``Samples``/``samples`` directory.
_SAMPLE_BASENAME_RE = re.compile(r"sample\d+\.syx", re.IGNORECASE)
_SAMPLE_DIR_NAMES = frozenset({"samples"})
_SPLIT_RE = re.compile(r"[/\\!]+")

#: The importer's wording for a wave-only ``.G01`` container.  Such a file
#: holds samples for a sibling record disk, never records of its own.
_WAVE_ONLY_MARKER = "wave/sample data only"

_ARCHIVE_MAGICS = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"Rar!\x1a\x07",
    b"\x1f\x8b",
    b"\xfd7zXZ\x00",
)

#: Module-level alias, resolved at call time (see ``_capture_function``),
#: so tests may patch either ``tg500ed.libraryassets.capture_and_link``
#: or the name on this module.
_ORIGINAL_CAPTURE_AND_LINK = libraryassets.capture_and_link
capture_and_link = _ORIGINAL_CAPTURE_AND_LINK


@dataclass(frozen=True)
class IngestIssue:
    """One thing found during ingest that could not be imported."""

    path: str
    reason: str
    unsupported_archive: bool = False


@dataclass(frozen=True)
class IngestSummary:
    """The deterministic outcome of one :func:`import_path` run."""

    scanned: int = 0
    imported: int = 0
    skipped: int = 0
    files_failed: int = 0
    issues: tuple[IngestIssue, ...] = ()
    cancelled: bool = False
    linked: int = 0
    #: Of ``skipped``, the records turned away because the same sound is
    #: already in the library as a hidden row.
    hidden_skipped: int = 0


def _capture_function() -> Any:
    """``capture_and_link``, honouring patches on either module."""
    current = globals().get("capture_and_link")
    if current is not None and current is not _ORIGINAL_CAPTURE_AND_LINK:
        return current
    return libraryassets.capture_and_link


def _is_cancelled(cancel: Callable[[], bool] | None) -> bool:
    """Whether ``cancel`` asks to stop, when one was given."""
    return cancel is not None and bool(cancel())


def _report(
    progress: Callable[[int, int, str], None] | None,
    done: int,
    total: int,
    display: str,
) -> None:
    """Report one finished candidate file, when a callback was given."""
    if progress is not None:
        progress(done, total, display)


def _accepts_keyword(func: Any, name: str) -> bool:
    """Whether ``func`` can be called with keyword ``name``.

    Callables whose signature cannot be inspected are assumed able to
    take it; the caller retries without it if that proves wrong.
    """
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return True
    if name in parameters:
        return True
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )


def _capture_linked(
    store: Any,
    library: Any,
    import_file: archiveimport.ImportFile,
    *,
    period_ns: int | None,
    sds_dir: str | Path | None,
) -> tuple[int, list[IngestIssue]]:
    """Capture one file's samples; failures become issues, never raises.

    The already-staged ``import_file.local_path`` is handed to the
    capture so an archive member is captured from the staged tree
    (siblings included) instead of decoding its archive again; a
    capture callable that predates that option is called without it.
    """
    failures: list[str] = []
    capture = _capture_function()
    kwargs: dict[str, Any] = {
        "period_ns": period_ns,
        "sds_dir": sds_dir,
        "failures": failures,
    }
    if _accepts_keyword(capture, "local_path"):
        kwargs["local_path"] = import_file.local_path
    try:
        try:
            result = capture(
                store, library, import_file.provenance, **kwargs
            )
        except TypeError as exc:
            if "local_path" not in kwargs or "local_path" not in str(exc):
                raise
            kwargs.pop("local_path")
            result = capture(
                store, library, import_file.provenance, **kwargs
            )
        linked = int(result) if result is not None else 0
    except Exception as exc:
        reason = (
            f"sample capture failed: {exc}" if str(exc) else ("sample capture failed")
        )
        return 0, [IngestIssue(path=import_file.display_path, reason=reason)]
    issues = [
        IngestIssue(
            path=import_file.display_path,
            reason=f"sample capture failed: {failure}",
        )
        for failure in failures
    ]
    return linked, issues


def _looks_like_archive(path: Path) -> bool:
    """Whether ``path`` is an archive by suffix or by leading magic."""
    if archiveimport.is_archive_path(path):
        return True
    try:
        with path.open("rb") as handle:
            header = handle.read(512)
    except OSError:
        return False
    if header.startswith(_ARCHIVE_MAGICS):
        return True
    return len(header) >= 262 and header[257:262] == b"ustar"


def _stage_extensions(path: Path) -> tuple[str, ...] | None:
    """Extension filter for staging ``path``.

    Directories and archives are swept for supported suffixes only; an
    explicit single plain file passes no filter, so content detection
    judges it whatever its name.
    """
    if path.is_dir():
        return _IMPORT_SUFFIXES
    if path.is_file():
        return _IMPORT_SUFFIXES if _looks_like_archive(path) else None
    return _IMPORT_SUFFIXES


def _is_explicit_file(path: str | Path) -> bool:
    """Whether ``path`` is one plain file (not an archive) the user chose."""
    chosen = Path(path)
    return chosen.is_file() and not _looks_like_archive(chosen)


def _is_sample_support_file(
    import_file: archiveimport.ImportFile, *, explicit_file: bool = False
) -> bool:
    """Whether ``import_file`` is an SDS dump under a ``Samples`` folder.

    Only folders *inside* the chosen source count: the display path
    (relative for a directory sweep, ``!``-joined for an archive
    member).  Folders above the source -- ``~/Samples/my voices`` --
    never do, nor does the staging directory of an archive member.  The
    one exception is ``explicit_file``, a single plain file the user
    chose directly: its immediate parent folder is the only context
    there is, so a ``Samples`` parent is recognised.  A ``sampleNN.syx``
    basename counts wherever it sits.
    """
    display_parts = [part for part in _SPLIT_RE.split(import_file.display_path) if part]
    directories = display_parts[:-1]
    if explicit_file:
        directories = [*directories, import_file.local_path.parent.name]
    if any(part.lower() in _SAMPLE_DIR_NAMES for part in directories):
        return True
    basenames = {import_file.local_path.name}
    if display_parts:
        basenames.add(display_parts[-1])
    return any(_SAMPLE_BASENAME_RE.fullmatch(name) for name in basenames)


def _is_wave_only_container(import_file: archiveimport.ImportFile) -> bool:
    """Whether a ``.g01``/``.g02`` candidate is a wave-only container.

    Detection is by content (``g01.read``), never by the folder it sits
    in, and a file the reader refuses -- a corrupt ``.G01`` -- is not
    waved through here: it falls through to the importer, which reports
    it as an issue.
    """
    names = {
        import_file.display_path.lower(),
        import_file.local_path.name.lower(),
    }
    if not any(name.endswith((".g01", ".g02")) for name in names):
        return False
    try:
        return g01.read(import_file.local_path).is_wave_container
    except (OSError, ValueError):
        return False


def _is_wave_only_error(exc: Exception) -> bool:
    """Whether an importer failure says the file holds only wave data."""
    return _WAVE_ONLY_MARKER in str(exc).lower()


def _is_quietly_skipped(
    import_file: archiveimport.ImportFile, *, explicit_file: bool = False
) -> bool:
    """Whether ``import_file`` is support data holding no records."""
    return _is_sample_support_file(
        import_file, explicit_file=explicit_file
    ) or _is_wave_only_container(import_file)


def _store_records(  # noqa: PLR0913, PLR0917 -- the ingest context
    source: importer.ImportSource,
    import_file: archiveimport.ImportFile,
    library: Any,
    effective_policy: Any,
    cancel: Callable[[], bool] | None,
    hidden: Any = None,
) -> tuple[int, int, int, IngestIssue | None, bool, int]:
    """Store one file's records under the duplicate policy.

    Returns ``(inserted, imported, skipped, failure, cancelled,
    hidden_skipped)`` for this file alone.  A record whose exact sound
    (everything but the name) matches a hidden row is skipped before the
    policy runs and counted in ``hidden_skipped`` as well as ``skipped``:
    hiding is the user's decision to keep that sound out, and an import
    must not undo it.  A library ``ValueError``, ``RuntimeError`` or
    ``sqlite3.Error`` stops at the offending record and comes back as
    the ``failure`` issue instead of raising, so the caller can report
    it once and stop the whole import with its counts preserved.
    """
    inserted = 0
    imported = 0
    skipped = 0
    hidden_skipped = 0
    for record_index, record in enumerate(source.records):
        if record_index > 0 and _is_cancelled(cancel):
            return inserted, imported, skipped, None, True, hidden_skipped
        try:
            if hidden is not None and hidden.find(record.raw, record.kind):
                skipped += 1
                hidden_skipped += 1
                continue
            decision = apply_policy(
                library.find_matches(record.raw, kind=record.kind),
                effective_policy,
            )
            if not isinstance(decision, Insert):
                skipped += 1
                continue
            library.insert_record(
                record.raw,
                kind=record.kind,
                source_kind=source.container,
                source_path=import_file.provenance,
                source_slot=record.mn,
                name=record.name,
            )
        except (ValueError, RuntimeError, sqlite3.Error) as exc:
            message = str(exc) or exc.__class__.__name__
            issue = IngestIssue(
                path=import_file.display_path,
                reason=f"record store failed: {message}",
            )
            return inserted, imported, skipped, issue, False, hidden_skipped
        imported += 1
        inserted += 1
    return inserted, imported, skipped, None, False, hidden_skipped


def _hidden_index(library: Any, policy: Any) -> Any:
    """The library's hidden-sound index, or ``None`` when none applies.

    ``BYPASS`` is "never skip" and so also ignores hidden rows.  A library
    without the index (a stand-in that predates hiding) has nothing hidden
    to honour, and a store that cannot list its rows must not stop an import.
    """
    if policy is DuplicatePolicy.BYPASS:
        return None
    build = getattr(library, "hidden_sounds", None)
    if not callable(build):
        return None
    try:
        index = build()
    except (ValueError, RuntimeError, sqlite3.Error):
        return None
    return index if len(index) else None


def import_path(  # noqa: PLR0913, PLR0915 -- the ingest options are the contract
    path: str | Path,
    library: Any,
    *,
    store: Any | None = None,
    recursive: bool = True,
    policy: Any = None,
    capture_samples: bool = True,
    period_ns: int | None = None,
    sds_dir: str | Path | None = None,
    progress: Callable[[int, int, str], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> IngestSummary:
    """Import ``path`` into ``library`` and report what happened.

    ``path`` may be a plain file, a directory (walked recursively
    unless ``recursive`` is false) or an archive; staging is done by
    :func:`tg500.archiveimport.stage_import_source` and its temporary
    extraction is removed on return.  ``policy`` defaults to
    :data:`vinsynlib.syxdb.DuplicatePolicy.DISCARD_SOUND`; a record the
    policy does not insert counts as skipped.  ``progress(done, total,
    display)`` is called after each candidate file finishes, and
    ``cancel`` is checked between files and between records; a true
    answer stops further work with ``cancelled`` set.  When ``store``
    is given and ``capture_samples`` is true, samples are captured for
    each file that produced an insertion, counting the links written;
    capture failures are issues, never aborting the import.  SDS dumps
    under a ``Samples``/``samples`` directory or named ``sampleNN.syx``
    and wave-only ``.G01``/``.G02`` containers are quietly skipped.  A
    record-store failure (``ValueError``, ``RuntimeError`` or
    ``sqlite3.Error`` from the library) is reported once for the current
    file, stops the import without capturing that file's samples, and
    returns the summary gathered so far instead of raising.
    """
    effective_policy = DuplicatePolicy.DISCARD_SOUND if policy is None else policy
    issues: list[IngestIssue] = []
    scanned = 0
    imported = 0
    skipped = 0
    files_failed = 0
    linked = 0
    cancelled = False
    hidden_skipped = 0
    hidden = _hidden_index(library, effective_policy)

    with archiveimport.stage_import_source(
        path, recursive=recursive, extensions=_stage_extensions(Path(path))
    ) as staged:
        total = len(staged.files)
        for scan_issue in staged.issues:
            issues.append(
                IngestIssue(
                    path=scan_issue.path,
                    reason=scan_issue.reason,
                    unsupported_archive=scan_issue.unsupported_archive,
                )
            )
        # Entries staging rejected (corrupt or unsupported archives and
        # the like) were scanned and failed before becoming candidates.
        scanned += len(staged.issues)
        files_failed += len(staged.issues)

        done = 0
        for import_file in staged.files:
            if _is_cancelled(cancel):
                cancelled = True
                break
            scanned += 1
            if _is_quietly_skipped(
                import_file, explicit_file=_is_explicit_file(path)
            ):
                # SDS dumps and wave-only disks hold no records; a normal
                # sample folder must not turn a whole import into a failure.
                done += 1
                _report(progress, done, total, import_file.display_path)
                continue
            try:
                source = importer.read_import(str(import_file.local_path))
            except (
                importer.ImportFormatError,
                importer.ImportSourceError,
                OSError,
                ValueError,
            ) as exc:
                if _is_wave_only_error(exc):
                    done += 1
                    _report(progress, done, total, import_file.display_path)
                    continue
                files_failed += 1
                issues.append(
                    IngestIssue(
                        path=import_file.display_path,
                        reason=str(exc) or exc.__class__.__name__,
                    )
                )
                done += 1
                _report(progress, done, total, import_file.display_path)
                continue

            (
                inserted,
                file_imported,
                file_skipped,
                store_issue,
                cancelled,
                file_hidden,
            ) = _store_records(
                source,
                import_file,
                library,
                effective_policy,
                cancel,
                hidden,
            )
            imported += file_imported
            skipped += file_skipped
            hidden_skipped += file_hidden
            # A store failure is likely a broken database: report this
            # file once and stop entirely, keeping the counts so far.
            store_failed = store_issue is not None
            if store_issue is not None:
                files_failed += 1
                issues.append(store_issue)

            done += 1
            if (
                inserted
                and store is not None
                and capture_samples
                and not store_failed
            ):
                file_linked, capture_issues = _capture_linked(
                    store,
                    library,
                    import_file,
                    period_ns=period_ns,
                    sds_dir=sds_dir,
                )
                linked += file_linked
                issues.extend(capture_issues)
            _report(progress, done, total, import_file.display_path)
            if cancelled or store_failed:
                break

    return IngestSummary(
        scanned=scanned,
        imported=imported,
        skipped=skipped,
        files_failed=files_failed,
        issues=tuple(issues),
        cancelled=cancelled,
        linked=linked,
        hidden_skipped=hidden_skipped,
    )
