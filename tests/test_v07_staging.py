# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: archive and folder staging is the shared module."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tg500 import dumps, messages, syxdb
from tg500ed import libraryingest
from vinsynlib import staging


def _syx(name: str, fill: int) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data))


def test_the_project_copy_of_staging_is_gone() -> None:
    root = Path(__file__).resolve().parents[1]
    assert not (root / "tg500" / "archiveimport.py").exists()
    assert libraryingest.staging is staging


def test_an_archive_import_stages_under_the_tg500_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("a.syx", _syx("Alpha", 0x11))
    seen: list[dict[str, Any]] = []
    original = staging.stage_import_source

    def recording(source: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return original(source, **kwargs)

    monkeypatch.setattr(staging, "stage_import_source", recording)
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = libraryingest.import_path(archive, library)
        rows = library.list_records()
    assert summary.imported == 1
    assert [kwargs.get("temp_prefix") for kwargs in seen] == ["tg500-import-"]
    assert rows[0].source_path.startswith("archive-v1:")


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="POSIX")
def test_a_symlinked_folder_is_reported_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "b.syx").write_bytes(_syx("Beta", 0x22))
    source = tmp_path / "source"
    source.mkdir()
    (source / "a.syx").write_bytes(_syx("Alpha", 0x11))
    (source / "linked").symlink_to(outside, target_is_directory=True)
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        summary = libraryingest.import_path(source, library)
        names = [row.name for row in library.list_records()]
    assert names == ["Alpha"]
    assert [(i.path, i.reason) for i in summary.issues] == [
        ("linked", "symlinked directory not followed")
    ]
