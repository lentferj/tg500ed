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

"""Read a user's file into source records, ready for an import.

Three containers carry the same bulk dumps: a raw SysEx stream (``.syx``, and
Yamaha's "all" files are such a stream), a Standard MIDI File whose track
events carry the SysEx, and a bare record file with no header at all.  The
record layer itself is :mod:`tg500.dumps`'s: a frame is parsed by
:func:`tg500.messages.parse` and :func:`tg500.dumps.parse_dump`, so the
format name, memory type/number, payload width and checksum are read once, by
the code the device path also uses.

The importer adds only what a file needs: container detection, SMF event
extraction, and the import-shaped result.  Detection is by content, never by
extension -- a ``.syx`` that holds a MIDI file is read as one, and a ``.bin``
that holds SysEx is read as SysEx -- because the file a user picked is the
evidence and its name is only a hint.

An SMF needs its own reader for two reasons a naive ``F0``..``F7`` scan gets
wrong.  In an SMF the ``F0`` is followed by a variable-length event length,
not by the message body; and a long dump may be split across a continuing
``F7`` event, with the first fragment in the ``F0`` event and the rest in
one or more ``F7`` events.  Both are joined here, and a fragment left open at
the end of a track is refused rather than imported half a record.

Every bulk dump is validated before it becomes a :class:`SourceRecord`:
unknown format names, wrong payload widths and bad checksums raise a named
error that says which frame failed.  A file is never imported partially with
the bad frame quietly dropped -- a silence about a bad checksum is the one
thing an import must not do.  Non-TG500 SysEx in a mixed MIDI file is skipped
by the same rule the device uses: only the ``F0 43 0n 7A`` bulk-dump envelope
is ours, and a foreign manufacturer's message is not a TG500 record.

A bare record file has no header, so its width decides its kind: E2's 206
(normal voice), 675 (drum voice), 256 (performance), 254 (multi) and 288
(setup) bytes.  A file of an exact multiple of one width is read as that many
records; a length that is a multiple of two widths is ambiguous and refused
rather than guessed.  Raw records have no checksum and no memory number, so
those fields are :data:`None`.

No port is opened and nothing is written: this module only reads the file the
user named.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tg500 import dumps, g01, messages

__all__ = [
    "CONTAINER_G01",
    "CONTAINER_RAW",
    "CONTAINER_SMF",
    "CONTAINER_SYX",
    "ImportChecksumError",
    "ImportFormatError",
    "ImportSource",
    "ImportSourceError",
    "SourceRecord",
    "read_import",
]

#: Container names :attr:`ImportSource.container` can carry.
CONTAINER_SYX = "syx"
CONTAINER_SMF = "smf"
CONTAINER_RAW = "raw"
CONTAINER_G01 = "g01"

#: The raw record widths E2 defines, mapped to the format that owns them.
#:
#: A width with no verified format -- only the unverified SY85 setup has a
#: ``None`` length -- is left out rather than guessed.  The mapping is built
#: from :data:`tg500.dumps.FORMATS`, so a corrected width moves with it.
_RAW_FORMATS: dict[int, str] = {
    length: fmt
    for fmt, (_kind, length) in dumps.FORMATS.items()
    if length is not None and fmt not in dumps.UNVERIFIED_FORMATS
}


# --- errors -----------------------------------------------------------------


class ImportSourceError(ValueError):
    """A file cannot be read as the import it claims to be."""


class ImportFormatError(ImportSourceError):
    """The file is not a recognised TG500 dump container or record."""


class ImportChecksumError(ImportSourceError):
    """A bulk dump parsed, but its stored checksum does not match."""


# --- the result --------------------------------------------------------------


@dataclass(frozen=True)
class SourceRecord:
    """One record from a file, at its 0-based position in that file.

    ``raw`` is the bulk payload between the memory number and the checksum,
    exactly what :class:`tg500.dumps.Record` calls ``data`` and what the
    sysex library stores.  The frame around it is not kept: ``fmt``, ``mt``
    and ``mn`` are enough to rebuild it with
    :func:`tg500.messages.bulk_dump` when the record is sent back to a unit.
    ``mt`` and ``mn`` are :data:`None` for a bare record file, which has no
    header to carry them; ``device`` is :data:`None` for the same reason.
    ``source_bank`` names the bank inside the source container (a `.G01`
    bank such as ``voice1`` or a TG500 bank key) and ``source_profile`` says
    which convention that bank key uses.
    """

    index: int
    kind: str
    name: str
    raw: bytes
    fmt: str
    mt: int | None
    mn: int | None
    device: int | None
    source_bank: str | None = None
    source_profile: str | None = None
    #: The library row's favourite flag, when the source is the sysex
    #: library. File sources leave it false and the mapping screen's F view
    #: simply reports that there are no favourites.
    favourite: bool = False


@dataclass(frozen=True)
class ImportSource:
    """What one file the user picked turned out to hold."""

    path: str
    container: str
    records: tuple[SourceRecord, ...]
    device: int | None

    @property
    def kinds(self) -> tuple[str, ...]:
        """The record kinds in first-appearance order, without repeats."""
        return tuple(dict.fromkeys(record.kind for record in self.records))

    def summary(self) -> str:
        """One sentence naming how many records came from where."""
        noun = "record" if len(self.records) == 1 else "records"
        return f"{len(self.records)} {noun} from {self.path}"


# --- shared record construction ---------------------------------------------


def _payload_name(data: bytes, kind: str) -> str:
    """A bare payload's name, or ``"?"`` when it has no readable one.

    The setup group has no name row in E2, so its bytes at 73..80 are
    parameters rather than text and are never reported as a name.  For the
    named groups the decoder is :func:`tg500.dumps.decode_name`; a field
    with a byte outside E2's 32..127 range is reported as
    :data:`tg500.dumps.UNKNOWN_NAME`, which is what the frame parser does
    with the same bytes.
    """
    if kind == dumps.SETUP:
        return dumps.UNKNOWN_NAME
    try:
        return dumps.decode_name(data[dumps.NAME_SLICE])
    except ValueError:
        return dumps.UNKNOWN_NAME


def _source_bank(kind: str, memory_type: int | None) -> str | None:
    """The TG500 bank a bulk frame's memory type names, when it is direct."""
    if memory_type is None or memory_type == 127:
        return None
    if kind == dumps.VOICE:
        return {0: "int1-voices", 3: "int2-voices"}.get(memory_type)
    if kind == dumps.PERFORMANCE:
        return {0: "int1-performances"}.get(memory_type)
    if kind == dumps.MULTI:
        return "multi" if memory_type == 0 else None
    return None


def _is_bulk_dump_frame(frame: bytes) -> bool:
    """Whether a complete SysEx frame is a TG500 bulk dump.

    The envelope check is deliberately the cheap prefix, not a full parse:
    it is what separates "ours" from some other manufacturer's message in a
    mixed MIDI file.  A frame that claims the TG500 bulk envelope and then
    fails to parse is an error, not a foreign message to skip.
    """
    return (
        len(frame) >= 4
        and frame[0] == messages.SYSEX_START
        and frame[1] == messages.YAMAHA
        and (frame[2] & 0xF0) == messages.BULK_DUMP_FUNCTION
        and frame[3] == messages.BULK_ID
    )


def _records_from_frames(
    frames: list[bytes], path: str, container: str
) -> ImportSource:
    """Parse every TG500 bulk dump in ``frames``, in file order.

    A foreign manufacturer's SysEx is skipped; a frame that claims the
    TG500 bulk envelope but fails its structure, format or checksum raises
    the named error for that failure.  The first accepted frame's device
    number becomes the source's device.
    """
    records: list[SourceRecord] = []
    device: int | None = None
    for position, frame in enumerate(frames):
        if not _is_bulk_dump_frame(frame):
            continue
        try:
            parsed = messages.parse(frame)
            record = dumps.parse_dump(frame)
        except ValueError as exc:
            raise ImportFormatError(f"{path}: bulk frame {position}: {exc}") from exc
        if not record.checksum_ok:
            raise ImportChecksumError(
                f"{path}: bulk frame {position} ({record.fmt}) has a bad checksum"
            )
        if device is None:
            device = parsed.device
        records.append(
            SourceRecord(
                index=len(records),
                kind=record.kind,
                name=record.name,
                raw=record.data,
                fmt=record.fmt,
                mt=record.mt,
                mn=record.mn,
                device=parsed.device,
                source_bank=_source_bank(record.kind, record.mt),
                source_profile="tg500",
            )
        )
    if not records:
        raise ImportFormatError(f"{path} holds no TG500 bulk records")
    return ImportSource(
        path=path,
        container=container,
        records=tuple(records),
        device=device,
    )


# --- SMF ---------------------------------------------------------------------


def _varlen(data: bytes, index: int) -> tuple[int, int]:
    """Read one SMF variable-length quantity, returning value and next index."""
    value = 0
    for _ in range(4):
        if index >= len(data):
            break
        byte = data[index]
        index += 1
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            return value, index
    raise ImportFormatError("malformed variable-length quantity in MIDI track")


def _channel_data_length(status: int) -> int:
    """How many data bytes one channel message carries."""
    return 1 if (status & 0xF0) in (0xC0, 0xD0) else 2


def _apply_sysex_event(
    status: int,
    chunk: bytes,
    pending: bytearray | None,
    frames: list[bytes],
    track_number: int,
) -> bytearray | None:
    """Join one ``F0`` or ``F7`` event into the message being assembled.

    An ``F0`` event starts a message: the frame's leading ``F0`` plus the
    event body.  A following ``F7`` event continues it only when its body
    starts with a data byte; a body starting with a status byte is an
    escaped raw event and is not a continuation.  The message is emitted as
    soon as the assembled bytes end in ``F7``.
    """
    if status == messages.SYSEX_START:
        if pending is not None:
            raise ImportFormatError(
                f"MIDI track {track_number}: a new SysEx starts before the "
                "previous one is terminated"
            )
        pending = bytearray(bytes([messages.SYSEX_START]) + chunk)
    elif pending is None:
        # An escaped F7 event may carry a whole SysEx; anything else is not
        # a message this importer can use.
        if not chunk.startswith(bytes([messages.SYSEX_START])):
            return None
        pending = bytearray(chunk)
    else:
        if chunk and chunk[0] & 0x80:
            raise ImportFormatError(
                f"MIDI track {track_number}: an escaped status event splits "
                "a SysEx that is still open"
            )
        pending += chunk
    if pending.endswith(bytes([messages.EOX])):
        frames.append(bytes(pending))
        return None
    return pending


def _skip_meta(body: bytes, cursor: int, track_number: int) -> int:
    """Skip one meta event's type and data, returning the next index."""
    if cursor >= len(body):
        raise ImportFormatError(f"MIDI track {track_number}: a meta event is truncated")
    cursor += 1  # meta type
    length, cursor = _varlen(body, cursor)
    if cursor + length > len(body):
        raise ImportFormatError(f"MIDI track {track_number}: a meta event is truncated")
    return cursor + length


def _read_sysex_chunk(body: bytes, cursor: int, track_number: int) -> tuple[bytes, int]:
    """Read one SysEx event's data, returning it and the next index."""
    length, cursor = _varlen(body, cursor)
    if cursor + length > len(body):
        raise ImportFormatError(
            f"MIDI track {track_number}: a SysEx event is truncated"
        )
    return body[cursor : cursor + length], cursor + length


def _skip_system(body: bytes, status: int, cursor: int, track_number: int) -> int:
    """Skip one system-common event, returning the next index."""
    length = 1 if status in (0xF1, 0xF3) else 2 if status == 0xF2 else 0
    if cursor + length > len(body):
        raise ImportFormatError(
            f"MIDI track {track_number}: a system event is truncated"
        )
    return cursor + length


def _skip_channel(body: bytes, status: int, cursor: int, track_number: int) -> int:
    """Skip one channel event's data bytes, returning the next index."""
    length = _channel_data_length(status)
    if cursor + length > len(body):
        raise ImportFormatError(
            f"MIDI track {track_number}: a channel event is truncated"
        )
    if any(value & 0x80 for value in body[cursor : cursor + length]):
        raise ImportFormatError(
            f"MIDI track {track_number}: a channel event has a status "
            "byte where a data byte belongs"
        )
    return cursor + length


def _sysex_from_track(body: bytes, track_number: int) -> list[bytes]:
    """Every complete SysEx message in one ``MTrk`` body, in event order."""
    frames: list[bytes] = []
    pending: bytearray | None = None
    running: int | None = None
    cursor = 0
    while cursor < len(body):
        _delta, cursor = _varlen(body, cursor)
        if cursor >= len(body):
            raise ImportFormatError(
                f"MIDI track {track_number}: an event has no status byte"
            )
        byte = body[cursor]
        if byte & 0x80:
            status = byte
            cursor += 1
            running = status if status < 0xF0 else None
        else:
            if running is None:
                raise ImportFormatError(
                    f"MIDI track {track_number}: a data byte has no status"
                )
            status = running

        if status == 0xFF:
            cursor = _skip_meta(body, cursor, track_number)
        elif status in (messages.SYSEX_START, messages.EOX):
            chunk, cursor = _read_sysex_chunk(body, cursor, track_number)
            pending = _apply_sysex_event(status, chunk, pending, frames, track_number)
        elif 0xF1 <= status <= 0xF6:
            cursor = _skip_system(body, status, cursor, track_number)
        elif 0xF8 <= status <= 0xFE:
            # Real-time bytes carry no data and are not running-status events.
            pass
        else:
            cursor = _skip_channel(body, status, cursor, track_number)

    if pending is not None:
        raise ImportFormatError(
            f"MIDI track {track_number}: a SysEx is unterminated at the end "
            "of the track"
        )
    return frames


def _sysex_from_smf(data: bytes) -> list[bytes]:
    """Every complete SysEx message inside a Standard MIDI File.

    The header chunk is checked and its declared length honoured; unknown
    chunk types are skipped by their length, as the format allows.  Tracks
    are read in file order.  A file with no track, or a chunk whose length
    runs past the end of the file, is refused rather than read partially.
    """
    if len(data) < 14 or data[:4] != b"MThd":
        raise ImportFormatError("not a Standard MIDI File: no MThd header")
    header_length = int.from_bytes(data[4:8], "big")
    if header_length < 6 or 8 + header_length > len(data):
        raise ImportFormatError("Standard MIDI File has a truncated header")
    cursor = 8 + header_length
    frames: list[bytes] = []
    track_number = 0
    while cursor < len(data):
        if cursor + 8 > len(data):
            raise ImportFormatError("Standard MIDI File has a truncated chunk header")
        chunk_id = data[cursor : cursor + 4]
        length = int.from_bytes(data[cursor + 4 : cursor + 8], "big")
        start = cursor + 8
        end = start + length
        if end > len(data):
            raise ImportFormatError(
                f"Standard MIDI File chunk {chunk_id!r} runs past the end"
            )
        if chunk_id == b"MTrk":
            track_number += 1
            frames.extend(_sysex_from_track(data[start:end], track_number))
        cursor = end
    if track_number == 0:
        raise ImportFormatError("Standard MIDI File holds no MTrk chunks")
    return frames


# --- SY85 .G01 ---------------------------------------------------------------


def _read_g01(path: str) -> ImportSource:
    """Read an SY85 ``SY85ALL``/``SY85SYNALL`` container as source records.

    The voices and performances are converted to the TG500 bulk payloads at
    read time, so the rest of the import path only ever sees records it
    already understands.  The source bank key is kept for dependency
    resolution: a performance's layer points at ``voice1``..``voice4``,
    which are the container's own names.
    """
    try:
        image = g01.read(path)
    except g01.G01Error as exc:
        raise ImportFormatError(f"{path}: {exc}") from exc
    if image.is_wave_container:
        raise ImportFormatError(
            f"{path}: wave/sample data only, no records to import; its samples "
            "are taken from here automatically when the record disk next to it "
            "(same file name in a sibling folder) is imported"
        )
    if image.is_sequence_container:
        raise ImportFormatError(
            f"{path}: song/sequence .G01 containers are out of scope"
        )
    records: list[SourceRecord] = []
    for bank_key in ("perf1", "perf2", "voice1", "voice2", "voice3", "voice4"):
        bank_records = image.banks.get(bank_key)
        if not bank_records:
            continue
        performance = bank_key.startswith("perf")
        used = bank_records if performance else bank_records[:63]
        for record in used:
            if performance:
                raw = g01.performance_payload(record)
                fmt = dumps.FMT_PERF
                kind = dumps.PERFORMANCE
            else:
                raw = g01.voice_payload(record)
                fmt = dumps.FMT_VOICE
                kind = dumps.VOICE
            records.append(
                SourceRecord(
                    index=len(records),
                    kind=kind,
                    name=record.name,
                    raw=raw,
                    fmt=fmt,
                    mt=None,
                    mn=record.index,
                    device=None,
                    source_bank=bank_key,
                    source_profile="sy85",
                )
            )
    if not records:
        raise ImportFormatError(f"{path}: the .G01 holds no voices or performances")
    return ImportSource(
        path=path,
        container=CONTAINER_G01,
        records=tuple(records),
        device=None,
    )


# --- raw records -------------------------------------------------------------


def _read_raw(data: bytes, path: str) -> ImportSource:
    """Read a headerless file as one or more fixed-width payloads.

    A length that is a multiple of two different widths is ambiguous and
    refused; a length that matches none is refused with the widths E2
    defines.  The records are cut in file order at the one matching width.
    """
    widths = [width for width in _RAW_FORMATS if len(data) % width == 0]
    if not widths:
        known = ", ".join(str(width) for width in sorted(_RAW_FORMATS))
        raise ImportFormatError(
            f"{path} is {len(data)} bytes, which is not a raw TG500 record "
            f"or a whole number of them ({known} bytes)"
        )
    if len(widths) > 1:
        known = ", ".join(str(width) for width in sorted(widths))
        raise ImportFormatError(
            f"{path} is {len(data)} bytes, a whole multiple of more than one "
            f"record width ({known}); the kind cannot be resolved"
        )
    width = widths[0]
    fmt = _RAW_FORMATS[width]
    kind = dumps.format_spec(fmt)[0]
    records: list[SourceRecord] = []
    for index in range(len(data) // width):
        raw = data[index * width : (index + 1) * width]
        records.append(
            SourceRecord(
                index=index,
                kind=kind,
                name=_payload_name(raw, kind),
                raw=raw,
                fmt=fmt,
                mt=None,
                mn=None,
                device=None,
            )
        )
    return ImportSource(
        path=path,
        container=CONTAINER_RAW,
        records=tuple(records),
        device=None,
    )


# --- entry point -------------------------------------------------------------


def read_import(path: str) -> ImportSource:
    """Read one file into source records, whatever container it holds.

    Detection is by content: ``MThd`` is a Standard MIDI File, an ``F0``
    anywhere is a SysEx stream, and anything else is a bare record file.
    The extension is never consulted.  A file that yields no TG500 bulk
    record -- empty, truncated, foreign, or a length that is not a record --
    raises :class:`ImportFormatError`; a dump whose stored checksum is wrong
    raises :class:`ImportChecksumError`.  Both are
    :class:`ImportSourceError`, so a caller can report one sentence for
    either.
    """
    data = Path(path).read_bytes()
    if not data:
        raise ImportFormatError(f"{path} is empty")
    if g01.signature(data):
        return _read_g01(path)
    if data.startswith(b"MThd"):
        frames = _sysex_from_smf(data)
        return _records_from_frames(frames, path, CONTAINER_SMF)
    if bytes([messages.SYSEX_START]) in data:
        frames = messages.split_sysex(data)
        return _records_from_frames(frames, path, CONTAINER_SYX)
    return _read_raw(data, path)
