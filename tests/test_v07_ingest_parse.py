# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: one staged file becomes one parsed unit."""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, importer, messages
from tg500ed import libraryingest
from vinsynlib import staging
from vinsynlib.ingest import ParsedRecord, ParsedUnit


def _voice(name: str, fill: int) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _file(path: Path, display: str) -> staging.ImportFile:
    return staging.ImportFile(
        provenance=str(path), display_path=display, local_path=path
    )


def test_a_dump_file_becomes_one_unit_with_its_records(tmp_path: Path) -> None:
    path = tmp_path / "a.syx"
    first, second = _voice("Alpha", 0x11), _voice("Beta", 0x22)
    path.write_bytes(
        messages.bulk_dump(0, dumps.FMT_VOICE, 0, 3, first)
        + messages.bulk_dump(0, dumps.FMT_VOICE, 0, 4, second)
    )
    unit = libraryingest.parse_files((_file(path, "a.syx"),))
    assert isinstance(unit, ParsedUnit)
    assert unit.label == "a.syx"
    assert unit.provenance == (str(path),)
    assert unit.container == importer.read_import(str(path)).container
    assert unit.records == (
        ParsedRecord(kind="voice", record=first, name="Alpha", slot=3),
        ParsedRecord(kind="voice", record=second, name="Beta", slot=4),
    )


def test_a_sample_dump_is_an_empty_unit(tmp_path: Path) -> None:
    folder = tmp_path / "Samples"
    folder.mkdir()
    path = folder / "kick.syx"
    path.write_bytes(b"\xf0\x7e\x00\x01\xf7")
    unit = libraryingest.parse_files((_file(path, "Samples/kick.syx"),))
    assert unit == ParsedUnit(
        label="Samples/kick.syx", provenance=(str(path),), container="", records=()
    )


def test_an_unreadable_file_raises_one_of_the_parse_errors(tmp_path: Path) -> None:
    path = tmp_path / "junk.syx"
    path.write_bytes(b"not a dump at all")
    with pytest.raises(libraryingest.PARSE_ERRORS):
        libraryingest.parse_files((_file(path, "junk.syx"),))


def test_the_parse_errors_are_the_importer_and_io_failures() -> None:
    errors = libraryingest.PARSE_ERRORS
    assert errors == (
        importer.ImportFormatError,
        importer.ImportSourceError,
        OSError,
        ValueError,
    )
