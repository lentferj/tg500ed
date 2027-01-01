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
:mod:`vinsynlib.staging`, reads every staged file with
:func:`vinsynlib.ingest.parse_staged` (using :func:`parse_files` and
:mod:`tg500.importer`), and then commits the parsed units with
:func:`vinsynlib.ingest.commit_units`: one transaction per file, so each
file is stored whole or not at all.  Records keep durable provenance --
the plain absolute path for a plain file, or the ``archive-v1:`` chain
for an archive member, never a temporary staging path.  Sample capture
runs while staging is still open (so archive members can be
materialised by :mod:`tg500ed.libraryassets`), and its failures are
reported as issues rather than aborting the import.

Counts are deterministic: ``scanned`` counts every staged file plus
entries staging itself rejected; ``files_failed`` counts those staging
rejections, files whose read failed, and files rolled back by a store
error; ``imported`` and ``skipped`` count records (inserted, and turned
away by the duplicate policy or because the same sound is a hidden row,
which ``hidden_skipped`` counts separately); ``linked`` sums the links
written by sample capture.  ``progress(done, total, display)`` runs
once per committed file, quietly skipped files included as empty units.
A cancel while files are still being read commits nothing; a cancel
while committing keeps the files already committed.  Staging issues and
read failures come first in ``issues``, then store and sample-capture
failures: a store error rolls that whole file back, is reported once as
``record store failed: <message>`` with the file's display path, counts
in ``files_failed`` and ``units_rolled_back``, skips capture for that
file, and ends the import.  Non-record support files -- SDS dumps under
a ``Samples``/``samples`` directory or named ``sampleNN.syx``, and
wave-only ``.G01``/``.G02`` containers -- are scanned but quietly
skipped: no issue, and not counted as failed.
"""

from __future__ import annotations

import contextlib
import dataclasses
import inspect
import re
from collections.abc import Callable, Iterator, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from tg500 import dumps, g01, importer, similarity, syxdb
from tg500ed import libraryassets
from vinsynlib import ingest, staging
from vinsynlib.ingest import IngestIssue, ParsedRecord, ParsedUnit
from vinsynlib.syxdb import DuplicatePolicy

__all__ = [
    "DEFAULT_SIMILAR_THRESHOLD",
    "PARSE_ERRORS",
    "SIMILAR_HIDE",
    "SIMILAR_SKIP",
    "IngestIssue",
    "IngestSummary",
    "import_path",
    "parse_files",
]

#: ``similar`` option of :func:`import_path`: leave out an incoming voice
#: that scores at or above the threshold against a kept one.
SIMILAR_SKIP = "skip"
#: ``similar`` option of :func:`import_path`: import such a voice hidden.
SIMILAR_HIDE = "hide"
_SIMILAR_MODES = (SIMILAR_SKIP, SIMILAR_HIDE)
#: The default minimum score (out of 100) that makes a voice "similar".
DEFAULT_SIMILAR_THRESHOLD = 80.0

_SIMILAR_SKIPPED = "similar_skipped"
_SIMILAR_HIDDEN = "similar_hidden"
_SIMILAR_UNVERIFIED = "similar_unverified"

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


class IngestSummary(ingest.IngestSummary):
    """The shared ingest summary plus ``linked``, the sample links in ``extra``."""

    @property
    def linked(self) -> int:
        """The number of sample links written by sample capture."""
        return int(self.extra.get("linked", 0))

    @property
    def similar_skipped(self) -> int:
        """Voices left out as similar to a kept one (also in ``skipped``)."""
        return int(self.extra.get(_SIMILAR_SKIPPED, 0))

    @property
    def similar_hidden(self) -> int:
        """Voices imported hidden as similar to a kept one (in ``imported``)."""
        return int(self.extra.get(_SIMILAR_HIDDEN, 0))

    @property
    def similar_unverified(self) -> int:
        """User-wave voices the similarity check could not verify."""
        return int(self.extra.get(_SIMILAR_UNVERIFIED, 0))


def _as_summary(summary: ingest.IngestSummary) -> IngestSummary:
    """Copy every field of a shared summary into this module's subclass."""
    return IngestSummary(
        **{
            item.name: getattr(summary, item.name)
            for item in dataclasses.fields(summary)
        }
    )


@dataclasses.dataclass(frozen=True)
class _IncomingVoice:
    """An incoming voice, shaped like a library row for the similarity index."""

    kind: str
    record: bytes
    sound_digest: str


def _zero_similar_counts() -> dict[str, int]:
    return {_SIMILAR_SKIPPED: 0, _SIMILAR_HIDDEN: 0, _SIMILAR_UNVERIFIED: 0}


class _SimilarGate:
    """The library as :func:`vinsynlib.ingest.commit_units` sees it.

    Every call passes through to ``library`` except ``insert_record`` and
    ``transaction``.  ``commit_units`` only inserts a record that survived
    the hidden-sound check and the duplicate policy, so this is the last
    gate: an incoming voice scoring at least ``threshold`` against an
    active library voice (or one this run already imported visibly) is
    dropped under ``skip`` or inserted and hidden under ``hide``.  A voice
    on a user-RAM wave has no linked samples yet, so its waveform cannot
    be verified: it is imported as usual and counted as unverified.

    Counts are per unit: ``transaction`` starts them afresh, a rolled-back
    unit forgets them (and its index additions), and ``take_counts``
    hands them over once the unit has committed.
    """

    def __init__(self, library: Any, mode: str, threshold: float) -> None:
        self._library = library
        self._mode = mode
        self._threshold = threshold
        self._index = similarity.SimilarIndex(library.list_records(kind=dumps.VOICE))
        self._added: list[_IncomingVoice] = []
        self._counts = _zero_similar_counts()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._library, name)

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        self._added = []
        self._counts = _zero_similar_counts()
        try:
            with self._library.transaction():
                yield
        except BaseException:
            for row in self._added:
                self._index.discard(row)
            self._added = []
            self._counts = _zero_similar_counts()
            raise

    def insert_record(self, record: Any, *, kind: str, **kwargs: Any) -> int:
        if kind != dumps.VOICE:
            return int(self._library.insert_record(record, kind=kind, **kwargs))
        data = bytes(record)
        probe = _IncomingVoice(
            kind=kind,
            record=data,
            sound_digest=syxdb.library_sound_digest(data, kind),
        )
        if self._index.key(probe) is None:
            self._counts[_SIMILAR_UNVERIFIED] += 1
            return int(self._library.insert_record(record, kind=kind, **kwargs))
        hit = self._index.best_match(probe, min_score=self._threshold)
        if hit is None:
            record_id = int(self._library.insert_record(record, kind=kind, **kwargs))
            self._index.add(probe)
            self._added.append(probe)
            return record_id
        if self._mode == SIMILAR_SKIP:
            self._counts[_SIMILAR_SKIPPED] += 1
            return 0
        record_id = int(self._library.insert_record(record, kind=kind, **kwargs))
        self._library.hide(record_id)
        self._counts[_SIMILAR_HIDDEN] += 1
        return record_id

    def take_counts(self) -> dict[str, int]:
        """The committed unit's counts; the next unit starts from zero."""
        counts = self._counts
        self._counts = _zero_similar_counts()
        self._added = []
        return counts


def _similar_gate(library: Any, mode: str | None, threshold: float) -> Any:
    """Validate the similarity option; a gate around ``library`` when set."""
    if mode is None:
        return None
    if mode not in _SIMILAR_MODES:
        raise ValueError(f"unknown similar-sound mode: {mode!r}")
    if not 0.0 <= threshold <= 100.0:
        raise ValueError("the similarity threshold is a score from 0 to 100")
    return _SimilarGate(library, mode, float(threshold))


def _capture_function() -> Any:
    """``capture_and_link``, honouring patches on either module."""
    current = globals().get("capture_and_link")
    if current is not None and current is not _ORIGINAL_CAPTURE_AND_LINK:
        return current
    return libraryassets.capture_and_link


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
    import_file: staging.ImportFile,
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
            result = capture(store, library, import_file.provenance, **kwargs)
        except TypeError as exc:
            if "local_path" not in kwargs or "local_path" not in str(exc):
                raise
            kwargs.pop("local_path")
            result = capture(store, library, import_file.provenance, **kwargs)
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
    if staging.is_archive_path(path):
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
    import_file: staging.ImportFile, *, explicit_file: bool = False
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


def _is_wave_only_container(import_file: staging.ImportFile) -> bool:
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
    import_file: staging.ImportFile, *, explicit_file: bool = False
) -> bool:
    """Whether ``import_file`` is support data holding no records."""
    return _is_sample_support_file(
        import_file, explicit_file=explicit_file
    ) or _is_wave_only_container(import_file)


#: Read failures that become an issue for one file instead of stopping the
#: import; the ``parse_errors`` of :func:`vinsynlib.ingest.parse_staged`.
PARSE_ERRORS: tuple[type[Exception], ...] = (
    importer.ImportFormatError,
    importer.ImportSourceError,
    OSError,
    ValueError,
)


def _empty_unit(import_file: staging.ImportFile) -> ParsedUnit:
    """A parsed unit with no records and no container."""
    return ParsedUnit(
        label=import_file.display_path,
        provenance=(import_file.provenance,),
        container="",
        records=(),
    )


def parse_files(
    files: Sequence[staging.ImportFile], *, explicit_file: bool = False
) -> ParsedUnit:
    """The ``parse`` callback of :func:`vinsynlib.ingest.parse_staged`.

    Sample dumps, wave-only containers and wave-only refusals give a unit
    with no records.  Other ``PARSE_ERRORS`` propagate so the shared parse
    reports an issue.  ``explicit_file`` means the user chose this one
    plain file directly.  Only the first file of the group is read.
    """
    import_file = files[0]
    if _is_quietly_skipped(import_file, explicit_file=explicit_file):
        return _empty_unit(import_file)
    try:
        source = importer.read_import(str(import_file.local_path))
    except PARSE_ERRORS as exc:
        if _is_wave_only_error(exc):
            return _empty_unit(import_file)
        raise
    return ParsedUnit(
        label=import_file.display_path,
        provenance=(import_file.provenance,),
        container=source.container,
        records=tuple(
            ParsedRecord(
                kind=record.kind,
                record=record.raw,
                name=record.name,
                slot=record.mn,
            )
            for record in source.records
        ),
    )


def import_path(  # noqa: PLR0913 -- the ingest options are the contract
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
    similar: str | None = None,
    similar_threshold: float = DEFAULT_SIMILAR_THRESHOLD,
    reading_progress: Callable[[int, int, str], None] | None = None,
) -> IngestSummary:
    """Import ``path`` into ``library`` and report what happened.

    ``path`` may be a plain file, a directory (walked recursively unless
    ``recursive`` is false) or an archive.  Staging with
    :func:`vinsynlib.staging.stage_import_source` stays open until the
    commit finishes; its temporary extraction is removed on return.
    Every staged file is read first with
    :func:`vinsynlib.ingest.parse_staged`, and then the parsed units are
    committed with :func:`vinsynlib.ingest.commit_units` -- one
    transaction per file, so each file is stored whole or not at all.
    ``policy`` defaults to
    :data:`vinsynlib.syxdb.DuplicatePolicy.DISCARD_SOUND`; a record the
    policy does not insert, or whose sound matches a hidden row (unless
    the policy is ``BYPASS``), counts as skipped, hidden rows in
    ``hidden_skipped``.  ``scanned`` counts every staged file plus
    staging rejections; ``reading_progress(done, total, display)`` is called
    after each file is read, ``progress(done, total, display)`` after each file
    is committed, quietly skipped files included as empty units.
    ``cancel`` stops either half with ``cancelled`` set: while reading,
    nothing is committed; while committing, files already committed stay
    committed.  When ``store`` is given and ``capture_samples`` is true,
    samples are captured for each file that inserted records, counting
    the links written in ``linked``; capture failures are issues.  SDS
    dumps under a ``Samples``/``samples`` directory or named
    ``sampleNN.syx`` and wave-only ``.G01``/``.G02`` containers are
    quietly skipped.  ``issues`` holds staging issues and read failures
    first, then store and sample-capture failures.  A store error rolls
    that whole file back, is reported once as ``record store failed:
    <message>`` with the file's display path, counts in ``files_failed``
    and ``units_rolled_back``, skips capture for that file, and ends the
    import.

    ``similar`` adds a check after the duplicate policy, with the rules of
    the library's similar-sounds scan (:class:`tg500.similarity.SimilarIndex`):
    a voice scoring at least ``similar_threshold`` (out of 100, default 80)
    against an active library voice, or one this run already imported
    visibly, is left out under :data:`SIMILAR_SKIP` (counted in ``skipped``
    and ``similar_skipped``) or imported hidden under :data:`SIMILAR_HIDE`
    (counted in ``imported`` and ``similar_hidden``).  Existing rows are
    never changed.  A voice on a user-RAM wave cannot be verified before
    its samples are linked, so it is imported as usual and counted in
    ``similar_unverified``.  An unknown mode or a threshold outside 0-100
    is a :class:`ValueError`.
    """
    effective_policy = DuplicatePolicy.DISCARD_SOUND if policy is None else policy
    gate = _similar_gate(library, similar, similar_threshold)
    with staging.stage_import_source(
        path,
        recursive=recursive,
        extensions=_stage_extensions(Path(path)),
        temp_prefix="tg500-import-",
    ) as staged:
        batch = ingest.parse_staged(
            staged,
            parse=partial(parse_files, explicit_file=_is_explicit_file(path)),
            parse_errors=PARSE_ERRORS,
            progress=reading_progress,
            cancel=cancel,
        )
        if batch.cancelled:
            return _as_summary(ingest.combine(batch, ingest.IngestSummary()))
        by_provenance = {item.provenance: item for item in staged.files}

        def after_unit(
            unit: ParsedUnit, imported: int
        ) -> tuple[dict[str, int], list[IngestIssue]]:
            counts: dict[str, int] = {}
            if gate is not None:
                counts = gate.take_counts()
                # ``commit_units`` counted a voice the gate left out as
                # imported; only the inserted ones have samples to link.
                imported -= counts[_SIMILAR_SKIPPED]
            if imported <= 0 or store is None or not capture_samples:
                return counts, []
            provenance = unit.provenance[0] if unit.provenance else None
            import_file = (
                by_provenance.get(provenance) if provenance is not None else None
            )
            if import_file is None:
                return counts, []
            linked, issues = _capture_linked(
                store,
                library,
                import_file,
                period_ns=period_ns,
                sds_dir=sds_dir,
            )
            return {**counts, "linked": linked}, issues

        committed = ingest.commit_units(
            library if gate is None else gate,
            batch.units,
            policy=effective_policy,
            hidden="auto",
            after_unit=after_unit,
            on_store_error="stop",
            progress=progress,
            cancel=cancel,
        )
        if gate is not None:
            left_out = int(committed.extra.get(_SIMILAR_SKIPPED, 0))
            committed = dataclasses.replace(
                committed,
                imported=committed.imported - left_out,
                skipped=committed.skipped + left_out,
            )
        return _as_summary(ingest.combine(batch, committed))
