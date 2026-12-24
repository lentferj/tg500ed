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

"""A content-addressed SQLite sidecar store for TG500 sample assets.

The sound library in :mod:`tg500.syxdb` stores records, not the wave memory
those records may depend on.  This module keeps that missing half in its own
database beside the library: SDS sample data, ``0040SA`` keymaps, and the
waveform worksheets of a captured source set.  Everything is addressed by
content, so one sample used by two sets, or one set imported twice, is stored
once.

A :class:`WaveAssetStore` is deliberately independent of the shared sysexdb
schema: records are linked by id through :meth:`WaveAssetStore.link_record`,
and the sidecar can later migrate into the shared store without changing the
link keys.  Capturing does not guess a rate: a captured ``Samples/``
directory's SDS headers are authoritative; otherwise embedded WVALL PCM is
stored at the wave memory's 44.1 kHz base with the record's own pitch offset,
and an explicit ``period_ns`` overrides that base.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tg500 import dumps, importer, sampleconvert, sampleexec, sampleplan, sds, wvall

__all__ = [
    "EMBEDDED_BASE_PERIOD_NS",
    "SCHEMA_VERSION",
    "StoredKeymap",
    "StoredSample",
    "StoredWaveSet",
    "StoredWaveform",
    "WaveAssetError",
    "WaveAssetStore",
    "keymap_digest",
    "sample_digest",
]

#: Version of the sidecar schema, stored in SQLite's ``user_version``.
SCHEMA_VERSION = 2

#: The wave memory's base sample period: 44.1 kHz.
#:
#: The WVALL record's pitch offset is a downward shift from this base.
#: Embedded PCM is stored at this period and the offset is written into the
#: keymap, so the source playback is reproduced without decoding a separate
#: rate.  This matches the hardware-verified 44.1 kHz + neutral-pitch import.
EMBEDDED_BASE_PERIOD_NS = 22675

#: Domain separator so a sample digest can never be confused with another
#: sha256 of the same bytes.  The header fields and PCM follow it.
_SAMPLE_DIGEST_MAGIC = b"tg500ed-sample-1\x00"

#: The canonical set document's own version.  Changing it intentionally
#: invalidates old set digests, while the sample/keymap digests stay stable.
_SET_DIGEST_VERSION = 1


class WaveAssetError(ValueError):
    """A sample asset or the sidecar store cannot be read or written."""


def _pcm_bytes(words: Iterable[int]) -> bytes:
    """Encode signed words as 16-bit big-endian PCM, refusing a wider value."""
    out = bytearray()
    for word in words:
        try:
            out += int(word).to_bytes(2, "big", signed=True)
        except OverflowError as exc:
            raise WaveAssetError(
                f"sample word {word} is not a signed 16-bit value"
            ) from exc
    return bytes(out)


def _words_from_pcm(pcm: bytes) -> tuple[int, ...]:
    """Decode 16-bit big-endian PCM into signed words."""
    if len(pcm) % 2:
        raise WaveAssetError(
            f"stored PCM is {len(pcm)} bytes, not a whole number of 16-bit words"
        )
    return tuple(
        int.from_bytes(pcm[index : index + 2], "big", signed=True)
        for index in range(0, len(pcm), 2)
    )


def sample_digest(sample: sds.SdsSample) -> str:
    """The content digest of one SDS sample: its header fields and PCM words.

    The sample's number and MIDI channel are excluded: the same waveform at a
    different source slot or channel is the same stored content.  Only the
    declared ``frames`` words are hashed; any padding words after ``frames``
    (for example the final SDS packet fill) are excluded.  A sample with fewer
    words than ``frames`` is truncated and cannot be digested.
    """
    header = sample.header
    if len(sample.words) < header.frames:
        raise WaveAssetError(
            f"sample has {len(sample.words)} words but header declares "
            f"{header.frames} frames"
        )
    digest = hashlib.sha256()
    digest.update(_SAMPLE_DIGEST_MAGIC)
    for value in (
        header.bits,
        header.period_ns,
        header.frames,
        header.loop_start,
        header.loop_end,
        header.loop_type,
    ):
        digest.update(int(value).to_bytes(8, "big", signed=True))
    digest.update(_pcm_bytes(sample.words[: header.frames]))
    return digest.hexdigest()


def keymap_digest(payload: bytes) -> str:
    """The content digest of a ``0040SA`` keymap payload."""
    return hashlib.sha256(bytes(payload)).hexdigest()


@dataclass(frozen=True)
class StoredSample:
    """One sample as the sidecar stores it: its SDS header and PCM words."""

    digest: str
    number: int
    bits: int
    period_ns: int
    frames: int
    loop_start: int
    loop_end: int
    loop_type: int
    pcm: bytes
    #: The 16-bit ``0040SA`` keymap pitch (``0x200A`` neutral).
    pitch: int = wvall.PITCH_NEUTRAL_CODE
    #: How ``period_ns`` was chosen: ``sds``, ``explicit`` or ``embedded-base``.
    rate_source: str = "sds"

    def to_sds(self) -> sds.SdsSample:
        """Rebuild the SDS sample, with this stored number as its header number."""
        return sds.SdsSample(
            header=sds.SampleHeader(
                channel=0,
                number=self.number,
                bits=self.bits,
                period_ns=self.period_ns,
                frames=self.frames,
                loop_start=self.loop_start,
                loop_end=self.loop_end,
                loop_type=self.loop_type,
            ),
            words=_words_from_pcm(self.pcm),
        )


@dataclass(frozen=True)
class StoredKeymap:
    """One content-addressed ``0040SA`` keymap payload."""

    digest: str
    payload: bytes


@dataclass(frozen=True)
class StoredWaveform:
    """One source waveform and the samples it assigns."""

    number: int
    name: str
    samples: tuple[int, ...]
    from_sample: int
    to_sample: int


@dataclass(frozen=True)
class StoredWaveSet:
    """One captured source wave set, linked to library records by id."""

    id: int
    set_digest: str
    source_path: str
    source_container: str
    panel_assignment: str
    samples: tuple[StoredSample, ...]
    keymaps: dict[int, StoredKeymap]
    waveforms: tuple[StoredWaveform, ...]

    def sample(self, number: int) -> StoredSample | None:
        """The stored sample with this source number, or ``None``."""
        for stored in self.samples:
            if stored.number == number:
                return stored
        return None


_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS sample_data (
    digest TEXT PRIMARY KEY,
    bits INTEGER NOT NULL,
    period_ns INTEGER NOT NULL,
    frames INTEGER NOT NULL,
    loop_start INTEGER NOT NULL,
    loop_end INTEGER NOT NULL,
    loop_type INTEGER NOT NULL,
    pcm BLOB NOT NULL,
    created_at REAL NOT NULL DEFAULT (CAST(strftime('%s', 'now') AS REAL))
);

CREATE TABLE IF NOT EXISTS sample_keymap (
    digest TEXT PRIMARY KEY,
    payload BLOB NOT NULL,
    created_at REAL NOT NULL DEFAULT (CAST(strftime('%s', 'now') AS REAL))
);

CREATE TABLE IF NOT EXISTS wave_set (
    id INTEGER PRIMARY KEY,
    set_digest TEXT NOT NULL UNIQUE,
    source_path TEXT NOT NULL,
    source_container TEXT NOT NULL,
    panel_assignment TEXT NOT NULL,
    created_at REAL NOT NULL DEFAULT (CAST(strftime('%s', 'now') AS REAL))
);

CREATE TABLE IF NOT EXISTS wave_set_sample (
    set_id INTEGER NOT NULL REFERENCES wave_set(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    source_number INTEGER NOT NULL,
    sample_digest TEXT NOT NULL REFERENCES sample_data(digest),
    keymap_digest TEXT REFERENCES sample_keymap(digest),
    pitch INTEGER NOT NULL DEFAULT {wvall.PITCH_NEUTRAL_CODE},
    rate_source TEXT NOT NULL DEFAULT 'sds',
    PRIMARY KEY (set_id, source_number)
);

CREATE TABLE IF NOT EXISTS wave_set_waveform (
    set_id INTEGER NOT NULL REFERENCES wave_set(id) ON DELETE CASCADE,
    source_wave INTEGER NOT NULL,
    name TEXT NOT NULL,
    from_sample INTEGER NOT NULL,
    to_sample INTEGER NOT NULL,
    sample_digests_json TEXT NOT NULL,
    PRIMARY KEY (set_id, source_wave)
);

CREATE TABLE IF NOT EXISTS record_wave_set (
    record_id INTEGER NOT NULL,
    set_id INTEGER NOT NULL REFERENCES wave_set(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    PRIMARY KEY (record_id, set_id)
);

CREATE INDEX IF NOT EXISTS wave_set_sample_digest
    ON wave_set_sample(sample_digest);
CREATE INDEX IF NOT EXISTS record_wave_set_set
    ON record_wave_set(set_id);
"""


#: The wave image's own tag, and how far into a file to look for it.
_WVALL_TAG = b"SY85WVALL"
_WVALL_SCAN_BYTES = 256 * 1024


def _require_readable(path: Path, image: Any) -> None:
    """Refuse an image none of whose waveforms could be read.

    A lenient parse leaves unreadable waveforms out; if that leaves nothing,
    the image is as unusable as a strict parse would have said, with the
    first reason.
    """
    if image.unreadable and not image.waveforms:
        raise wvall.WvallError(image.unreadable[0][1])


def _capturable_voices(source: Any, image: Any) -> list[Any]:
    """The source's voices whose user-RAM wave this image actually holds.

    Only voices that reference the user-RAM bank are planned.  A file may
    also carry voices with a malformed or out-of-range bank (the ProPiano
    Disk1 has one with bank 4), and those must not abort the capture of the
    rest.  A disk's voices may also point at waves that live on another disk
    (a shared wave memory): those are left out here rather than refusing the
    whole file, and stay unlinked.
    """
    present = {waveform.index for waveform in image.waveforms}
    voices = []
    for record in source.records:
        if getattr(record, "kind", None) != dumps.VOICE:
            continue
        try:
            wave = sampleplan.parse_voice_wave(record.raw)
        except sampleplan.SamplePlanError:
            continue
        if wave.bank == sampleplan.VOICE_WAVE_USER_BANK and wave.number in present:
            voices.append(record)
    return voices


def _read_source(path: Path) -> bytes | None:
    """Read a source file, or ``None`` when it is not a readable file."""
    try:
        if not path.is_file():
            return None
        return path.read_bytes()
    except OSError:
        return None


def _wave_disk_companion(path: Path) -> Path | None:
    """Find the wave-data Disk2 beside a 1 MB set's directory Disk1.

    This is the same lookup the app and CLI use: a sibling directory holds a
    file with the same name, and that file is a wave-only ``SY85WVALL`` disk.
    """
    try:
        candidates = path.parent.parent.glob(f"*/{path.name}")
    except OSError:
        return None
    for candidate in candidates:
        if candidate == path or not candidate.is_file():
            continue
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        if wvall.is_wave_only_disk(data):
            return candidate
    return None


def _sds_directory(source: Path, sds_dir: str | Path | None) -> Path | None:
    """The directory of captured ``sampleNN.syx`` files, if one exists."""
    if sds_dir is not None:
        directory = Path(sds_dir)
        return directory if directory.is_dir() else None
    for name in ("Samples", "samples"):
        directory = source.parent / name
        if directory.is_dir():
            return directory
    return None


def _sds_sample(directory: Path | None, number: int) -> sds.SdsSample | None:
    """Parse ``sampleNN.syx`` from the captured directory, if it is there."""
    if directory is None:
        return None
    try:
        data = (directory / f"sample{number:02d}.syx").read_bytes()
    except OSError:
        return None
    try:
        return sds.parse_file(data)
    except sds.SdsError:
        return None


def _stored_samples_and_pitches(
    directory: Path | None,
    data: bytes,
    plan: sampleplan.SamplePlan,
    by_number: Mapping[int, wvall.Sample],
    period_ns: int | None,
) -> tuple[list[StoredSample], dict[int, int]]:
    """Convert a plan's samples and choose each keymap pitch.

    Captured SDS headers win; otherwise explicit ``period_ns`` or the
    embedded 44.1 kHz base is used, with the record's pitch offset carried
    into the keymap.
    """
    samples: list[StoredSample] = []
    keymap_pitch: dict[int, int] = {}
    for entry in plan.samples:
        number = entry.source_number
        captured = _sds_sample(directory, number)
        if captured is not None:
            pitch = wvall.PITCH_NEUTRAL_CODE
            rate_source = "sds"
        elif period_ns is not None:
            try:
                captured = sampleconvert.to_sds_sample(
                    data, number, period_ns=period_ns
                )
            except sampleconvert.SampleConvertError as exc:
                raise WaveAssetError(
                    f"cannot convert sample {number:02d}: {exc}"
                ) from exc
            pitch = wvall.PITCH_NEUTRAL_CODE
            rate_source = "explicit"
        else:
            try:
                captured = sampleconvert.to_sds_sample(
                    data, number, period_ns=EMBEDDED_BASE_PERIOD_NS
                )
            except sampleconvert.SampleConvertError as exc:
                raise WaveAssetError(
                    f"cannot convert sample {number:02d}: {exc}"
                ) from exc
            source_sample = by_number.get(number)
            pitch = (
                source_sample.keymap_pitch_code
                if source_sample is not None
                else wvall.PITCH_NEUTRAL_CODE
            )
            rate_source = "embedded-base"
        keymap_pitch[number] = pitch
        header = captured.header
        samples.append(
            StoredSample(
                digest=sample_digest(captured),
                number=number,
                bits=header.bits,
                period_ns=header.period_ns,
                frames=header.frames,
                loop_start=header.loop_start,
                loop_end=header.loop_end,
                loop_type=header.loop_type,
                pcm=_pcm_bytes(captured.words),
                pitch=pitch,
                rate_source=rate_source,
            )
        )
    return samples, keymap_pitch


def _stored_waveforms(
    image: wvall.WaveImage, plan: sampleplan.SamplePlan
) -> tuple[StoredWaveform, ...]:
    """One worksheet entry per waveform the plan references, first seen first."""
    by_number = {wave.index: wave for wave in image.waveforms}
    order: list[int] = []
    for entry in plan.samples:
        if entry.waveform_number not in order:
            order.append(entry.waveform_number)
    stored: list[StoredWaveform] = []
    for number in order:
        wave = by_number.get(number)
        if wave is None:
            raise WaveAssetError(
                f"the sample plan references waveform {number}, "
                "which is not in the source image"
            )
        samples = tuple(sample.index for sample in wave.samples)
        stored.append(
            StoredWaveform(
                number=number,
                name=wave.name,
                samples=samples,
                from_sample=min(samples) if samples else 0,
                to_sample=max(samples) if samples else 0,
            )
        )
    return tuple(stored)


def _set_digest(
    waveforms: tuple[StoredWaveform, ...],
    sample_digests: list[str],
    keymap_digests: list[str],
) -> str:
    """The canonical digest of a set's waveforms, samples and keymaps."""
    document = {
        "version": _SET_DIGEST_VERSION,
        "waveforms": [
            {
                "number": waveform.number,
                "name": waveform.name,
                "samples": list(waveform.samples),
                "from_sample": waveform.from_sample,
                "to_sample": waveform.to_sample,
            }
            for waveform in waveforms
        ],
        "samples": sample_digests,
        "keymaps": keymap_digests,
    }
    canonical = json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


class WaveAssetStore:
    """The SQLite sidecar of content-addressed sample assets.

    Opening the store creates its schema when needed and enables foreign
    keys.  A store is a context manager; :meth:`close` releases the single
    connection.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = str(path)
        if self._path != ":memory:":
            target = Path(self._path).expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            self._path = str(target)
        self._connection = sqlite3.connect(self._path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    @property
    def path(self) -> str:
        """The database file this store opened (or ``:memory:``)."""
        return self._path

    def _create_schema(self) -> None:
        version = int(self._connection.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise WaveAssetError(
                f"wave asset database schema {version} is newer than "
                f"this tg500ed supports ({SCHEMA_VERSION})"
            )
        self._connection.executescript(_SCHEMA)
        if version < SCHEMA_VERSION:
            self._migrate(version)
            self._connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        self._connection.commit()

    def _migrate(self, version: int) -> None:
        """Bring an older sidecar up to :data:`SCHEMA_VERSION` in place.

        Version 1 had no per-sample pitch or rate-source provenance; its
        rows were all SDS-neutral, which the column defaults preserve.
        """
        if version >= SCHEMA_VERSION:
            return
        columns = {
            str(row["name"])
            for row in self._connection.execute(
                "PRAGMA table_info(wave_set_sample)"
            ).fetchall()
        }
        if "pitch" not in columns:
            self._connection.execute(
                "ALTER TABLE wave_set_sample ADD COLUMN "
                f"pitch INTEGER NOT NULL DEFAULT {wvall.PITCH_NEUTRAL_CODE}"
            )
        if "rate_source" not in columns:
            self._connection.execute(
                "ALTER TABLE wave_set_sample ADD COLUMN "
                "rate_source TEXT NOT NULL DEFAULT 'sds'"
            )

    def close(self) -> None:
        """Close the database connection."""
        self._connection.close()

    def __enter__(self) -> WaveAssetStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- capture ----------------------------------------------------------

    def capture_source(  # noqa: C901, PLR0911, PLR0912 - one branch per shape
        self,
        source_path: str | Path,
        *,
        period_ns: int | None = None,
        sds_dir: str | Path | None = None,
        provenance: str | None = None,
        skipped: dict[int, str] | None = None,
    ) -> StoredWaveSet | None:
        """Capture a source file's sample assets into the store.

        The file must hold a readable ``SY85WVALL`` image (a sibling wave-only
        Disk2 is combined automatically) and TG500 records that reference it.
        Samples come from ``sds_dir`` (or a sibling ``Samples``/``samples``
        directory) when captured SDS files exist.  Otherwise the embedded PCM
        is stored at the wave memory's 44.1 kHz base period and the record's
        own pitch offset is preserved in the keymap; ``period_ns`` overrides
        that base for a caller who knows the source rate.

        ``provenance``, when supplied, is stored verbatim as the set's
        ``source_path`` instead of the path derived from ``source_path``.
        Callers that materialise an archive member pass the durable
        ``archive-v1:`` provenance string this way, so a temporary staging
        path is never persisted.  When it is omitted the importer's path
        for ``source_path`` is stored, exactly as before.

        Returns the stored set, reusing an existing one with the same content
        (with its originally stored ``source_path`` unchanged), or ``None``
        when there is nothing capturable: no readable file, no wave image,
        or no user-RAM sample dependency.  Voices that name a wave this image
        does not hold are left out of the capture (their wave lives on
        another disk).  A waveform whose directory entry cannot be read is
        left out too, and ``skipped`` (when given) maps its index to the
        reason, so the voices on the disk's other waveforms still capture;
        a wave image with *no* readable waveform raises
        :class:`WaveAssetError` with the reason.
        """
        path = Path(source_path)
        data = _read_source(path)
        if data is None:
            return None
        try:
            image = wvall.parse(data, strict=False)
            _require_readable(path, image)
        except wvall.WvallError as exc:
            if _WVALL_TAG in data[:_WVALL_SCAN_BYTES]:
                # The file does carry a wave image, but it cannot be read
                # (for example samples sharing an original key): say so
                # instead of looking like a file with no samples at all.
                raise WaveAssetError(
                    f"the wave image in {path} cannot be read: {exc}"
                ) from exc
            return None

        companion = _wave_disk_companion(path)
        if companion is not None:
            try:
                data, image = wvall.combine_disks(
                    data, companion.read_bytes(), strict=False
                )
                _require_readable(path, image)
            except OSError as exc:
                raise WaveAssetError(
                    f"cannot read the wave-data disk {companion}: {exc}"
                ) from exc
            except wvall.WvallError as exc:
                raise WaveAssetError(
                    f"cannot combine the wave disks from {path}: {exc}"
                ) from exc

        if skipped is not None:
            for wave_index, reason in image.unreadable:
                name = image.names[wave_index].strip() or "?"
                skipped[wave_index] = f"waveform {wave_index:02d} '{name}': {reason}"
        try:
            source = importer.read_import(str(path))
        except importer.ImportSourceError:
            # A wave-only image or a file with no readable bulk record has
            # nothing to link; the image alone is not a library row.
            return None
        user_voices = _capturable_voices(source, image)
        if not user_voices:
            return None
        try:
            plan = sampleplan.plan_samples_for_records(
                user_voices,
                source_image=image,
                occupied=(),
                limit=64,
                policy="append",
            )
        except sampleplan.SamplePlanError:
            return None
        except wvall.WvallError as exc:
            raise WaveAssetError(
                f"cannot plan samples from {path}: {exc}"
            ) from exc
        if not plan.samples:
            # No voice in the file references user-RAM samples.
            return None
        directory = _sds_directory(path, sds_dir)
        by_number = {
            sample.index: sample
            for waveform in image.waveforms
            for sample in waveform.samples
        }
        try:
            samples, keymap_pitch = _stored_samples_and_pitches(
                directory, data, plan, by_number, period_ns
            )

            keymap_payloads = sampleexec.keymaps_for_plan(
                image, plan, volume=0, pitch_by_number=keymap_pitch
            )
        except wvall.WvallError as exc:
            # Conversion/keymap helpers may still surface a WVALL failure
            # (for example a pitch code the record cannot encode); capture
            # reports it as an asset error, never as a raw WvallError.
            raise WaveAssetError(
                f"cannot capture samples from {path}: {exc}"
            ) from exc
        keymaps: dict[int, StoredKeymap] = {}
        for number, payload in keymap_payloads.items():
            keymaps[number] = StoredKeymap(
                digest=keymap_digest(payload), payload=payload
            )

        waveforms = _stored_waveforms(image, plan)
        digest = _set_digest(
            waveforms,
            [sample.digest for sample in samples],
            [keymaps[number].digest for number in sorted(keymaps)],
        )
        if provenance is not None:
            # Store the caller's durable provenance, not the staged path
            # the importer derived from the materialised member.
            source = replace(source, path=provenance)
        return self._store_set(digest, source, samples, keymaps, waveforms)

    def _store_set(
        self,
        set_digest: str,
        source: importer.ImportSource,
        samples: list[StoredSample],
        keymaps: dict[int, StoredKeymap],
        waveforms: tuple[StoredWaveform, ...],
    ) -> StoredWaveSet:
        existing = self.set_by_digest(set_digest)
        if existing is not None:
            return existing
        connection = self._connection
        with connection:
            for sample in samples:
                connection.execute(
                    "INSERT OR IGNORE INTO sample_data "
                    "(digest, bits, period_ns, frames, loop_start, loop_end, "
                    "loop_type, pcm) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        sample.digest,
                        sample.bits,
                        sample.period_ns,
                        sample.frames,
                        sample.loop_start,
                        sample.loop_end,
                        sample.loop_type,
                        sample.pcm,
                    ),
                )
            for stored_keymap in keymaps.values():
                connection.execute(
                    "INSERT OR IGNORE INTO sample_keymap (digest, payload) "
                    "VALUES (?, ?)",
                    (stored_keymap.digest, stored_keymap.payload),
                )
            cursor = connection.execute(
                "INSERT INTO wave_set "
                "(set_digest, source_path, source_container, panel_assignment) "
                "VALUES (?, ?, ?, ?)",
                (
                    set_digest,
                    source.path,
                    source.container,
                    sampleplan.PANEL_ASSIGNMENT_UNKNOWN,
                ),
            )
            set_id = cursor.lastrowid
            if set_id is None:
                raise WaveAssetError("SQLite did not return a wave set id")
            for position, sample in enumerate(samples):
                keymap = keymaps.get(sample.number)
                connection.execute(
                    "INSERT INTO wave_set_sample "
                    "(set_id, position, source_number, sample_digest, "
                    "keymap_digest, pitch, rate_source) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        set_id,
                        position,
                        sample.number,
                        sample.digest,
                        None if keymap is None else keymap.digest,
                        sample.pitch,
                        sample.rate_source,
                    ),
                )
            for waveform in waveforms:
                connection.execute(
                    "INSERT INTO wave_set_waveform "
                    "(set_id, source_wave, name, from_sample, to_sample, "
                    "sample_digests_json) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        set_id,
                        waveform.number,
                        waveform.name,
                        waveform.from_sample,
                        waveform.to_sample,
                        json.dumps(list(waveform.samples)),
                    ),
                )
        stored = self._set_from_id(int(set_id))
        if stored is None:
            raise WaveAssetError(f"wave set {set_id} disappeared after storing it")
        return stored

    # --- reading ----------------------------------------------------------

    def _set_from_id(self, set_id: int) -> StoredWaveSet | None:
        connection = self._connection
        row = connection.execute(
            "SELECT id, set_digest, source_path, source_container, "
            "panel_assignment FROM wave_set WHERE id = ?",
            (set_id,),
        ).fetchone()
        if row is None:
            return None
        sample_rows = connection.execute(
            "SELECT source_number, sample_digest, keymap_digest, pitch, "
            "rate_source FROM wave_set_sample WHERE set_id = ? ORDER BY position",
            (set_id,),
        ).fetchall()
        samples: list[StoredSample] = []
        keymaps: dict[int, StoredKeymap] = {}
        keymap_payloads: dict[str, bytes] = {}
        for sample_row in sample_rows:
            number = int(sample_row["source_number"])
            digest = str(sample_row["sample_digest"])
            data_row = connection.execute(
                "SELECT bits, period_ns, frames, loop_start, loop_end, "
                "loop_type, pcm FROM sample_data WHERE digest = ?",
                (digest,),
            ).fetchone()
            if data_row is None:
                raise WaveAssetError(f"sample data {digest} is missing")
            samples.append(
                StoredSample(
                    digest=digest,
                    number=number,
                    bits=int(data_row["bits"]),
                    period_ns=int(data_row["period_ns"]),
                    frames=int(data_row["frames"]),
                    loop_start=int(data_row["loop_start"]),
                    loop_end=int(data_row["loop_end"]),
                    loop_type=int(data_row["loop_type"]),
                    pcm=bytes(data_row["pcm"]),
                    pitch=int(sample_row["pitch"]),
                    rate_source=str(sample_row["rate_source"]),
                )
            )
            keymap_digest = sample_row["keymap_digest"]
            if keymap_digest is not None:
                digest_text = str(keymap_digest)
                payload = keymap_payloads.get(digest_text)
                if payload is None:
                    keymap_row = connection.execute(
                        "SELECT payload FROM sample_keymap WHERE digest = ?",
                        (digest_text,),
                    ).fetchone()
                    if keymap_row is None:
                        raise WaveAssetError(f"keymap {digest_text} is missing")
                    payload = bytes(keymap_row["payload"])
                    keymap_payloads[digest_text] = payload
                keymaps[number] = StoredKeymap(digest=digest_text, payload=payload)
        waveform_rows = connection.execute(
            "SELECT source_wave, name, from_sample, to_sample, "
            "sample_digests_json FROM wave_set_waveform "
            "WHERE set_id = ? ORDER BY rowid",
            (set_id,),
        ).fetchall()
        waveforms = tuple(
            StoredWaveform(
                number=int(waveform_row["source_wave"]),
                name=str(waveform_row["name"]),
                samples=tuple(
                    int(item)
                    for item in json.loads(waveform_row["sample_digests_json"])
                ),
                from_sample=int(waveform_row["from_sample"]),
                to_sample=int(waveform_row["to_sample"]),
            )
            for waveform_row in waveform_rows
        )
        return StoredWaveSet(
            id=int(row["id"]),
            set_digest=str(row["set_digest"]),
            source_path=str(row["source_path"]),
            source_container=str(row["source_container"]),
            panel_assignment=str(row["panel_assignment"]),
            samples=tuple(samples),
            keymaps=keymaps,
            waveforms=waveforms,
        )

    def set_by_digest(self, set_digest: str) -> StoredWaveSet | None:
        """The set with this content digest, or ``None``."""
        row = self._connection.execute(
            "SELECT id FROM wave_set WHERE set_digest = ?", (set_digest,)
        ).fetchone()
        if row is None:
            return None
        return self._set_from_id(int(row["id"]))

    def list_sets(self) -> list[StoredWaveSet]:
        """Every stored wave set, oldest first, linked or not."""
        rows = self._connection.execute(
            "SELECT id FROM wave_set ORDER BY id"
        ).fetchall()
        stored: list[StoredWaveSet] = []
        for row in rows:
            item = self._set_from_id(int(row["id"]))
            if item is not None:
                stored.append(item)
        return stored

    # --- record links -----------------------------------------------------

    def link_record(self, record_id: int, set_id: int, role: str = "root") -> None:
        """Link a library record id to a wave set, updating its role."""
        if (
            self._connection.execute(
                "SELECT 1 FROM wave_set WHERE id = ?", (set_id,)
            ).fetchone()
            is None
        ):
            raise WaveAssetError(f"wave set {set_id} does not exist")
        with self._connection:
            self._connection.execute(
                "INSERT INTO record_wave_set (record_id, set_id, role) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(record_id, set_id) DO UPDATE SET role = excluded.role",
                (record_id, set_id, role),
            )

    def unlink_record(self, record_id: int, *, role: str | None = None) -> int:
        """Delete a record's links to wave sets and return how many went.

        With ``role`` only links carrying that role are removed; without
        it every link for the record goes. The sets, samples and keymaps
        themselves are untouched, and unlinking a record with no matching
        link is a no-op returning zero.
        """
        with self._connection:
            if role is None:
                cursor = self._connection.execute(
                    "DELETE FROM record_wave_set WHERE record_id = ?",
                    (record_id,),
                )
            else:
                cursor = self._connection.execute(
                    "DELETE FROM record_wave_set "
                    "WHERE record_id = ? AND role = ?",
                    (record_id, role),
                )
        return int(cursor.rowcount)

    def has_link(self, record_id: int) -> bool:
        """Whether a record is linked to any set, without loading the set."""
        row = self._connection.execute(
            "SELECT 1 FROM record_wave_set WHERE record_id = ? LIMIT 1",
            (record_id,),
        ).fetchone()
        return row is not None

    def set_for_record(self, record_id: int) -> StoredWaveSet | None:
        """The first linked set for a record (a root link wins), or ``None``."""
        row = self._connection.execute(
            "SELECT set_id FROM record_wave_set WHERE record_id = ? "
            "ORDER BY CASE role WHEN 'root' THEN 0 ELSE 1 END, set_id LIMIT 1",
            (record_id,),
        ).fetchone()
        if row is None:
            return None
        return self._set_from_id(int(row["set_id"]))

    def waveform_signature(
        self, record_id: int, wave_number: int
    ) -> tuple[tuple[str, str, int], ...] | None:
        """What the record's user waveform actually plays, or ``None``.

        A user-RAM voice names a waveform *slot*, and the same slot number
        holds different samples in different source sets.  The signature
        is the content instead: one ``(sample digest, keymap digest, pitch)``
        triple per sample of the waveform, in source-sample order, so two
        voices from different disks compare equal exactly when they play the
        same sound.  ``None`` means it cannot be verified: the record has no
        linked set, or the set has no such waveform or a missing sample.

        Only digests are read, never PCM, so it is cheap enough to call for
        every user-wave voice of a large library.
        """
        row = self._connection.execute(
            "SELECT r.set_id, w.sample_digests_json "
            "FROM record_wave_set r "
            "JOIN wave_set_waveform w "
            "ON w.set_id = r.set_id AND w.source_wave = ? "
            "WHERE r.record_id = ? "
            "ORDER BY CASE r.role WHEN 'root' THEN 0 ELSE 1 END, r.set_id "
            "LIMIT 1",
            (wave_number, record_id),
        ).fetchone()
        if row is None:
            return None
        try:
            numbers = [int(value) for value in json.loads(row["sample_digests_json"])]
        except (TypeError, ValueError):
            return None
        if not numbers:
            return None
        signature: list[tuple[str, str, int]] = []
        for number in numbers:
            sample = self._connection.execute(
                "SELECT sample_digest, keymap_digest, pitch "
                "FROM wave_set_sample WHERE set_id = ? AND source_number = ?",
                (int(row["set_id"]), number),
            ).fetchone()
            if sample is None:
                return None
            signature.append(
                (
                    str(sample["sample_digest"]),
                    str(sample["keymap_digest"] or ""),
                    int(sample["pitch"]),
                )
            )
        return tuple(signature)

    def has_set_for_source(self, source_path: str) -> bool:
        """Whether a set was captured from ``source_path`` (its stored path)."""
        row = self._connection.execute(
            "SELECT 1 FROM wave_set WHERE source_path = ? LIMIT 1",
            (str(source_path),),
        ).fetchone()
        return row is not None

    def sets_for_records(self, record_ids: Iterable[int]) -> list[StoredWaveSet]:
        """The union of linked sets, deduplicated in first-seen order."""
        result: list[StoredWaveSet] = []
        seen: set[int] = set()
        for record_id in record_ids:
            rows = self._connection.execute(
                "SELECT set_id FROM record_wave_set WHERE record_id = ? "
                "ORDER BY set_id",
                (record_id,),
            ).fetchall()
            for row in rows:
                set_id = int(row["set_id"])
                if set_id in seen:
                    continue
                stored = self._set_from_id(set_id)
                if stored is not None:
                    seen.add(set_id)
                    result.append(stored)
        return result

    def record_ids(self, set_id: int) -> list[int]:
        """Every library record id linked to a set, ascending."""
        return [
            int(row["record_id"])
            for row in self._connection.execute(
                "SELECT record_id FROM record_wave_set WHERE set_id = ? "
                "ORDER BY record_id",
                (set_id,),
            )
        ]

    # --- summary ----------------------------------------------------------

    def clear_assets(self) -> dict[str, int]:
        """Delete every stored asset row and return the pre-clear counts.

        All six sidecar tables are emptied in one transaction, children
        before the rows they reference: links, set waveforms, set samples,
        sets, then the content-addressed sample and keymap payloads. The
        return value is the :meth:`stats` counts from before the clear,
        so a caller can report what went; afterwards :meth:`stats` is all
        zeros. Only rows in this database are touched -- no file outside
        it is read, written or removed.
        """
        with self._connection:
            counts = self.stats()
            self._connection.execute("DELETE FROM record_wave_set")
            self._connection.execute("DELETE FROM wave_set_waveform")
            self._connection.execute("DELETE FROM wave_set_sample")
            self._connection.execute("DELETE FROM wave_set")
            self._connection.execute("DELETE FROM sample_data")
            self._connection.execute("DELETE FROM sample_keymap")
        return counts

    def stats(self) -> dict[str, int]:
        """The row counts: ``samples``, ``keymaps``, ``sets`` and ``links``."""
        queries = (
            ("samples", "SELECT COUNT(*) FROM sample_data"),
            ("keymaps", "SELECT COUNT(*) FROM sample_keymap"),
            ("sets", "SELECT COUNT(*) FROM wave_set"),
            ("links", "SELECT COUNT(*) FROM record_wave_set"),
        )
        return {
            key: int(self._connection.execute(query).fetchone()[0])
            for key, query in queries
        }
