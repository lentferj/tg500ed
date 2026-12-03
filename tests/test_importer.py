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

"""Synthetic tests for reading a file into import-shaped source records.

Every payload is built in memory or comes from ``tests/fixtures``, whose
names are invented.  No Yamaha voice, performance, multi, drum or preset name
is used, no real backup is read and no MIDI port is opened.

The importer's job is narrow: decide which of the three containers a file
holds, extract the bulk frames, and turn each into a :class:`SourceRecord`.
The tests therefore pin the container decision (including that the extension
is a hint and never evidence), every accepted record width and format, the
SMF event corner cases that a naive ``F0`` scan gets wrong, and the named
refusals a bad file must produce.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, importer, messages

#: The committed fixtures; all names inside them are invented.
FIXTURES = Path(__file__).resolve().with_name("fixtures")

#: (format, kind, payload width, invented name) for the five TG500 formats.
FORMAT_CASES = [
    (dumps.FMT_VOICE, dumps.VOICE, 206, "TEST PAD"),
    (dumps.FMT_DRUM, dumps.DRUM, 675, "DEMO KIT"),
    (dumps.FMT_PERF, dumps.PERFORMANCE, 256, "BASS MX1"),
    (dumps.FMT_MULTI, dumps.MULTI, 254, "MULTI"),
    (dumps.FMT_SETUP, dumps.SETUP, 288, "SETUP 01"),
]

#: (fixture, kind, format, width, decoded name) for the raw records.
RAW_CASES = [
    ("voice.bin", dumps.VOICE, dumps.FMT_VOICE, 206, "Rawvoic"),
    ("drum.bin", dumps.DRUM, dumps.FMT_DRUM, 675, "Rawdrum"),
    ("performance.bin", dumps.PERFORMANCE, dumps.FMT_PERF, 256, "Rawperf"),
    ("multi.bin", dumps.MULTI, dumps.FMT_MULTI, 254, "Rawmult"),
    ("setup.bin", dumps.SETUP, dumps.FMT_SETUP, 288, dumps.UNKNOWN_NAME),
]


# --- synthetic bytes ---------------------------------------------------------


def payload(fmt: str, name: str, fill: int = 0x11) -> bytes:
    """A record's payload, with ``name`` in the documented name field."""
    width = dumps.FORMATS[fmt][1]
    assert width is not None
    data = bytearray([fill]) * width
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def frame(
    fmt: str,
    name: str = "TEST",
    *,
    mt: int = 0,
    mn: int = 0,
    device: int = 0,
) -> bytes:
    """A complete bulk-dump frame around a synthetic payload."""
    return messages.bulk_dump(device, fmt, mt, mn, payload(fmt, name))


def write(tmp_path: Path, name: str, data: bytes) -> str:
    """Write ``data`` under ``tmp_path`` and return the path as a string."""
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def varlen(value: int) -> bytes:
    """Encode one SMF variable-length quantity."""
    out = bytearray([value & 0x7F])
    value >>= 7
    while value:
        out.insert(0, 0x80 | (value & 0x7F))
        value >>= 7
    return bytes(out)


def event(delta: int, data: bytes) -> bytes:
    """One SMF event with a short delta time."""
    return varlen(delta) + data


def sysex_event(chunk: bytes) -> bytes:
    """An ``F0`` SMF event whose body omits the leading ``F0``."""
    return event(0, bytes([messages.SYSEX_START]) + varlen(len(chunk)) + chunk)


def continuation(chunk: bytes) -> bytes:
    """An ``F7`` SMF event carrying the rest of a split SysEx."""
    return event(0, bytes([messages.EOX]) + varlen(len(chunk)) + chunk)


def end_of_track() -> bytes:
    """The mandatory end-of-track meta event."""
    return event(0, b"\xff\x2f\x00")


def smf(*track_bodies: bytes) -> bytes:
    """A format-1 SMF built from the given ``MTrk`` bodies."""
    header = (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (1).to_bytes(2, "big")
        + len(track_bodies).to_bytes(2, "big")
        + (96).to_bytes(2, "big")
    )
    chunks = b"".join(
        b"MTrk" + len(body).to_bytes(4, "big") + body for body in track_bodies
    )
    return header + chunks


def midi_file(*track_bodies: bytes) -> bytes:
    """A one-track SMF carrying the given events."""
    return smf(*track_bodies)


# --- SysEx streams -----------------------------------------------------------


def test_single_voice_syx_fixture_reads_one_record() -> None:
    source = importer.read_import(str(FIXTURES / "single-voice.bin"))

    assert source.container == importer.CONTAINER_SYX
    assert source.device == 0
    assert len(source.records) == 1
    (record,) = source.records
    assert record.index == 0
    assert record.kind == dumps.VOICE
    assert record.name == "Fixture1"
    assert record.fmt == dumps.FMT_VOICE
    assert record.mt == 0
    assert record.mn == 0
    assert record.device == 0
    assert len(record.raw) == 206


def test_all_kinds_syx_fixture_keeps_file_order_and_metadata() -> None:
    source = importer.read_import(str(FIXTURES / "all-kinds.bin"))

    assert source.container == importer.CONTAINER_SYX
    assert source.device == 0
    assert [record.index for record in source.records] == list(range(6))
    assert [record.kind for record in source.records] == [
        dumps.VOICE,
        dumps.DRUM,
        dumps.PERFORMANCE,
        dumps.MULTI,
        dumps.SETUP,
        dumps.VOICE,
    ]
    assert [record.name for record in source.records] == [
        "Fixture1",
        "DrumFix",
        "PerfFix",
        "MultiFix",
        "SetupFix",
        "EditFix",
    ]
    assert [record.mt for record in source.records] == [0, 1, 2, 3, 4, 127]
    assert [record.mn for record in source.records] == [0, 63, 0, 0, 0, 0]
    assert [len(record.raw) for record in source.records] == [
        206,
        675,
        256,
        254,
        288,
        206,
    ]
    assert source.kinds == (
        dumps.VOICE,
        dumps.DRUM,
        dumps.PERFORMANCE,
        dumps.MULTI,
        dumps.SETUP,
    )


def test_edit_buffer_dump_is_an_ordinary_voice_record() -> None:
    source = importer.read_import(str(FIXTURES / "all-kinds.bin"))
    edit = source.records[-1]

    assert edit.kind == dumps.VOICE
    assert edit.mt == 127
    assert edit.name == "EditFix"
    assert len(edit.raw) == 206
    assert edit.raw[dumps.NAME_SLICE] == dumps.encode_name("EditFix")


@pytest.mark.parametrize(("fmt", "kind", "width", "name"), FORMAT_CASES)
def test_syx_reads_every_tg500_format(
    tmp_path: Path, fmt: str, kind: str, width: int, name: str
) -> None:
    path = write(tmp_path, "one.bin", frame(fmt, name, mt=2, mn=5, device=5))

    source = importer.read_import(path)

    (record,) = source.records
    assert source.container == importer.CONTAINER_SYX
    assert source.device == 5
    assert record.index == 0
    assert record.kind == kind
    assert record.name == name
    assert record.fmt == fmt
    assert record.mt == 2
    assert record.mn == 5
    assert record.device == 5
    assert record.raw == payload(fmt, name)
    assert len(record.raw) == width


def test_syx_skips_foreign_sysex_but_keeps_our_records(tmp_path: Path) -> None:
    foreign = bytes([messages.SYSEX_START, 0x7E, 0x7F, 0x09, 0x01, messages.EOX])
    stream = (
        foreign
        + frame(dumps.FMT_VOICE, "FIRST")
        + bytes([0xFE])
        + foreign
        + frame(dumps.FMT_DRUM, "SECOND")
    )
    path = write(tmp_path, "mixed.syx", stream)

    source = importer.read_import(path)

    assert [record.name for record in source.records] == ["FIRST", "SECOND"]
    assert [record.index for record in source.records] == [0, 1]
    assert source.kinds == (dumps.VOICE, dumps.DRUM)


def test_source_device_is_the_first_accepted_frame(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "devices.syx",
        frame(dumps.FMT_VOICE, "ONE", device=3)
        + frame(dumps.FMT_VOICE, "TWO", device=9),
    )

    source = importer.read_import(path)

    assert source.device == 3
    assert [record.device for record in source.records] == [3, 9]


# --- content, not extension --------------------------------------------------


def test_extension_is_a_hint_not_evidence(tmp_path: Path) -> None:
    song = midi_file(sysex_event(frame(dumps.FMT_VOICE, "SONG")[1:]) + end_of_track())
    sysex = frame(dumps.FMT_VOICE, "STREAM")
    bare = payload(dumps.FMT_VOICE, "BARE")

    as_syx = importer.read_import(write(tmp_path, "song.syx", song))
    as_mid = importer.read_import(write(tmp_path, "stream.mid", sysex))
    as_bare = importer.read_import(write(tmp_path, "bare.syx", bare))

    assert as_syx.container == importer.CONTAINER_SMF
    assert as_mid.container == importer.CONTAINER_SYX
    assert as_bare.container == importer.CONTAINER_RAW


def test_mthd_anywhere_but_the_start_is_not_an_smf(tmp_path: Path) -> None:
    # Detection is anchored at byte zero; a bare record that happens to spell
    # the marker later is still a bare record.
    data = payload(dumps.FMT_VOICE, "BARE") + b"MThd"
    path = write(tmp_path, "bare.bin", data)

    with pytest.raises(importer.ImportFormatError):
        importer.read_import(path)


# --- SMF ---------------------------------------------------------------------


def test_song_fixture_joins_split_and_complete_sysex() -> None:
    source = importer.read_import(str(FIXTURES / "song.bin"))

    assert source.container == importer.CONTAINER_SMF
    assert source.device == 0
    assert [record.kind for record in source.records] == [
        dumps.VOICE,
        dumps.PERFORMANCE,
    ]
    assert [record.name for record in source.records] == ["Fixture1", "PerfFix"]
    assert [len(record.raw) for record in source.records] == [206, 256]


def test_smf_joins_a_split_sysex_and_skips_the_foreign_one(tmp_path: Path) -> None:
    target = frame(dumps.FMT_VOICE, "SPLIT", mt=1, mn=2)
    split_at = 20
    body = b"".join(
        (
            sysex_event(target[1:split_at]),
            continuation(target[split_at:]),
            sysex_event(b"\x7e\x7f\x09\x01\xf7"),
            end_of_track(),
        )
    )
    path = write(tmp_path, "split.mid", midi_file(body))

    source = importer.read_import(path)

    (record,) = source.records
    assert source.container == importer.CONTAINER_SMF
    assert record.name == "SPLIT"
    assert record.mt == 1
    assert record.mn == 2
    assert record.raw == payload(dumps.FMT_VOICE, "SPLIT")


def test_smf_reads_an_f7_escape_carrying_a_whole_message(tmp_path: Path) -> None:
    target = frame(dumps.FMT_VOICE, "ESCAPE")
    body = continuation(target) + end_of_track()
    path = write(tmp_path, "escaped.mid", midi_file(body))

    source = importer.read_import(path)

    (record,) = source.records
    assert record.name == "ESCAPE"
    assert record.raw == payload(dumps.FMT_VOICE, "ESCAPE")


def test_smf_reads_tracks_in_file_order(tmp_path: Path) -> None:
    first = sysex_event(frame(dumps.FMT_VOICE, "TRKONE")[1:]) + end_of_track()
    second = sysex_event(frame(dumps.FMT_DRUM, "TRKTWO")[1:]) + end_of_track()
    path = write(tmp_path, "two-tracks.mid", smf(first, second))

    source = importer.read_import(path)

    assert [record.name for record in source.records] == ["TRKONE", "TRKTWO"]
    assert [record.index for record in source.records] == [0, 1]


def test_smf_skips_unknown_chunks_by_their_length(tmp_path: Path) -> None:
    body = sysex_event(frame(dumps.FMT_VOICE, "CHUNK")[1:]) + end_of_track()
    header = (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (1).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + (96).to_bytes(2, "big")
    )
    unknown = b"XYZW" + (4).to_bytes(4, "big") + b"\x00\x01\x02\x03"
    track = b"MTrk" + len(body).to_bytes(4, "big") + body
    path = write(tmp_path, "chunks.mid", header + unknown + track)

    source = importer.read_import(path)

    (record,) = source.records
    assert record.name == "CHUNK"


def test_smf_with_only_foreign_sysex_holds_no_record(tmp_path: Path) -> None:
    body = sysex_event(b"\x7e\x7f\x09\x01\xf7") + end_of_track()
    path = write(tmp_path, "foreign.mid", midi_file(body))

    with pytest.raises(importer.ImportFormatError, match="no TG500 bulk records"):
        importer.read_import(path)


def test_smf_refuses_an_unterminated_sysex(tmp_path: Path) -> None:
    target = frame(dumps.FMT_VOICE, "OPEN")
    body = sysex_event(target[1:20]) + end_of_track()
    path = write(tmp_path, "open.mid", midi_file(body))

    with pytest.raises(importer.ImportFormatError, match="unterminated"):
        importer.read_import(path)


def test_smf_refuses_a_new_sysex_before_the_previous_one_ends(
    tmp_path: Path,
) -> None:
    first = frame(dumps.FMT_VOICE, "ONE")
    second = frame(dumps.FMT_VOICE, "TWO")
    body = sysex_event(first[1:20]) + sysex_event(second[1:20]) + end_of_track()
    path = write(tmp_path, "nested.mid", midi_file(body))

    with pytest.raises(importer.ImportFormatError, match="new SysEx"):
        importer.read_import(path)


def test_smf_refuses_an_escaped_status_splitting_an_open_sysex(
    tmp_path: Path,
) -> None:
    target = frame(dumps.FMT_VOICE, "OPEN")
    body = sysex_event(target[1:20]) + continuation(b"\x90\x3c\x64") + end_of_track()
    path = write(tmp_path, "escaped-status.mid", midi_file(body))

    with pytest.raises(importer.ImportFormatError, match="escaped status"):
        importer.read_import(path)


def test_smf_refuses_a_truncated_channel_event(tmp_path: Path) -> None:
    path = write(tmp_path, "truncated.mid", midi_file(b"\x00\x90\x3c"))

    with pytest.raises(importer.ImportFormatError, match="channel event"):
        importer.read_import(path)


def test_smf_refuses_a_truncated_meta_event(tmp_path: Path) -> None:
    path = write(tmp_path, "meta.mid", midi_file(b"\x00\xff\x2f\x05\x00"))

    with pytest.raises(importer.ImportFormatError, match="meta event"):
        importer.read_import(path)


def test_smf_refuses_a_truncated_header(tmp_path: Path) -> None:
    data = b"MThd" + (6).to_bytes(4, "big") + b"\x00\x00"
    path = write(tmp_path, "short-header.mid", data)

    with pytest.raises(importer.ImportFormatError):
        importer.read_import(path)


def test_smf_refuses_a_truncated_chunk_header(tmp_path: Path) -> None:
    header = (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (1).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + (96).to_bytes(2, "big")
    )
    path = write(tmp_path, "short-chunk.mid", header + b"MTr")

    with pytest.raises(importer.ImportFormatError, match="truncated chunk header"):
        importer.read_import(path)


def test_smf_refuses_a_chunk_that_runs_past_the_end(tmp_path: Path) -> None:
    header = (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (1).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + (96).to_bytes(2, "big")
    )
    data = header + b"MTrk" + (100).to_bytes(4, "big") + b"\x00\xff\x2f\x00"
    path = write(tmp_path, "long-chunk.mid", data)

    with pytest.raises(importer.ImportFormatError, match="runs past the end"):
        importer.read_import(path)


def test_smf_without_a_track_is_refused(tmp_path: Path) -> None:
    header = (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (1).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + (96).to_bytes(2, "big")
    )
    path = write(tmp_path, "no-track.mid", header)

    with pytest.raises(importer.ImportFormatError, match="no MTrk"):
        importer.read_import(path)


# --- bare records ------------------------------------------------------------


@pytest.mark.parametrize(("name", "kind", "fmt", "width", "decoded"), RAW_CASES)
def test_raw_fixture_reads_each_width(
    name: str, kind: str, fmt: str, width: int, decoded: str
) -> None:
    source = importer.read_import(str(FIXTURES / "raw" / name))

    (record,) = source.records
    assert source.container == importer.CONTAINER_RAW
    assert source.device is None
    assert record.index == 0
    assert record.kind == kind
    assert record.fmt == fmt
    assert record.name == decoded
    assert record.mt is None
    assert record.mn is None
    assert record.device is None
    assert len(record.raw) == width


def test_raw_fixture_reads_several_records_in_order() -> None:
    source = importer.read_import(str(FIXTURES / "raw" / "two-voices.bin"))

    assert source.container == importer.CONTAINER_RAW
    assert [record.index for record in source.records] == [0, 1]
    assert [record.name for record in source.records] == ["RawOne", "RawTwo"]
    assert source.kinds == (dumps.VOICE,)


def test_raw_setup_reports_no_name(tmp_path: Path) -> None:
    # Setup has no name row in E2; bytes at 73..80 are parameters, even when
    # a synthetic payload writes readable text there.
    path = write(tmp_path, "setup.bin", payload(dumps.FMT_SETUP, "SETUP 01"))

    (record,) = importer.read_import(path).records

    assert record.kind == dumps.SETUP
    assert record.name == dumps.UNKNOWN_NAME


def test_raw_length_that_is_a_multiple_of_two_widths_is_refused(
    tmp_path: Path,
) -> None:
    # 4608 is 18 x 256 and 16 x 288; guessing between them would be a lie.
    path = write(tmp_path, "ambiguous.bin", bytes(4608))

    with pytest.raises(importer.ImportFormatError, match="more than one"):
        importer.read_import(path)


def test_raw_length_that_matches_no_width_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, "odd.bin", bytes(100))

    with pytest.raises(importer.ImportFormatError, match="not a raw TG500 record"):
        importer.read_import(path)


def test_empty_file_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, "empty.bin", b"")

    with pytest.raises(importer.ImportFormatError, match="is empty"):
        importer.read_import(path)


def test_truncated_syx_frame_is_dropped_and_leaves_no_record(
    tmp_path: Path,
) -> None:
    path = write(tmp_path, "truncated.syx", frame(dumps.FMT_VOICE, "CUT")[:-1])

    with pytest.raises(importer.ImportFormatError, match="no TG500 bulk records"):
        importer.read_import(path)


# --- parsing failures --------------------------------------------------------


def test_bad_checksum_fixture_is_a_named_error() -> None:
    with pytest.raises(importer.ImportChecksumError, match="bad checksum"):
        importer.read_import(str(FIXTURES / "bad-checksum.bin"))


def test_bad_checksum_in_a_syx_stream_names_the_frame(tmp_path: Path) -> None:
    bad = bytearray(frame(dumps.FMT_VOICE, "BROKEN"))
    bad[-2] ^= 0x01
    path = write(tmp_path, "bad.syx", bytes(bad))

    with pytest.raises(importer.ImportChecksumError, match=r"bulk frame 0 \(0065VC\)"):
        importer.read_import(path)


def test_unknown_format_fixture_is_a_named_error() -> None:
    with pytest.raises(importer.ImportFormatError, match="unknown bulk format"):
        importer.read_import(str(FIXTURES / "unknown-format.bin"))


def test_wrong_payload_length_is_a_named_error(tmp_path: Path) -> None:
    short = messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(205))
    path = write(tmp_path, "short.syx", short)

    with pytest.raises(importer.ImportFormatError, match="206"):
        importer.read_import(path)


def test_named_errors_share_the_source_error_base() -> None:
    assert issubclass(importer.ImportFormatError, importer.ImportSourceError)
    assert issubclass(importer.ImportChecksumError, importer.ImportSourceError)
    assert issubclass(importer.ImportSourceError, ValueError)


# --- result surface ----------------------------------------------------------


def test_summary_names_the_count_and_the_file() -> None:
    one = importer.read_import(str(FIXTURES / "single-voice.bin"))
    many = importer.read_import(str(FIXTURES / "all-kinds.bin"))

    assert one.path == str(FIXTURES / "single-voice.bin")
    assert one.summary() == f"1 record from {one.path}"
    assert many.summary() == f"6 records from {many.path}"


def test_missing_file_is_not_masked_as_a_format_error(tmp_path: Path) -> None:
    missing = str(tmp_path / "does-not-exist.bin")

    with pytest.raises(FileNotFoundError):
        importer.read_import(missing)
