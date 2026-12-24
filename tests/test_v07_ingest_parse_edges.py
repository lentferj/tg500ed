# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the tg500 parse callback: quiet skips, explicit files, exports."""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, importer, messages
from tg500ed import libraryingest
from vinsynlib import staging


def _dump(name: str = "Alpha") -> bytes:
    data = bytearray([0x11]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data))


def _file(path: Path, display: str) -> staging.ImportFile:
    return staging.ImportFile(
        provenance=str(path), display_path=display, local_path=path
    )


def test_a_samples_parent_counts_only_for_an_explicit_file(tmp_path: Path) -> None:
    folder = tmp_path / "Samples"
    folder.mkdir()
    path = folder / "voice.syx"
    path.write_bytes(_dump())
    chosen = (_file(path, "voice.syx"),)
    assert len(libraryingest.parse_files(chosen).records) == 1
    assert libraryingest.parse_files(chosen, explicit_file=True).records == ()


def test_a_sample_basename_is_skipped_anywhere(tmp_path: Path) -> None:
    path = tmp_path / "SAMPLE07.syx"
    path.write_bytes(_dump())
    unit = libraryingest.parse_files((_file(path, "deep/SAMPLE07.syx"),))
    assert unit.records == ()
    assert unit.provenance == (str(path),)


def test_a_wave_only_refusal_is_an_empty_unit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "disk.bin"
    path.write_bytes(b"x")

    def refuse(_path: str) -> importer.ImportSource:
        raise importer.ImportFormatError(
            f"{_path}: wave/sample data only, no records to import"
        )

    monkeypatch.setattr(importer, "read_import", refuse)
    unit = libraryingest.parse_files((_file(path, "disk.bin"),))
    assert unit.records == ()
    assert unit.container == ""


def test_only_the_first_file_of_a_group_is_read(tmp_path: Path) -> None:
    good = tmp_path / "a.syx"
    good.write_bytes(_dump("Good"))
    bad = tmp_path / "b.syx"
    bad.write_bytes(b"junk")
    unit = libraryingest.parse_files((_file(good, "a.syx"), _file(bad, "b.syx")))
    assert [record.name for record in unit.records] == ["Good"]
    assert unit.label == "a.syx"


def test_the_new_names_are_exported() -> None:
    assert {"PARSE_ERRORS", "parse_files"} <= set(libraryingest.__all__)
