# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Review fixes: Samples ancestors, staging/materialise parity, cleanup."""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

from tg500 import archiveimport, dumps, messages, syxdb
from tg500ed.libraryingest import import_path


def _syx(name: str, fill: int = 0x11) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, bytes(data))


def _materialise_all(path: Path, limits: archiveimport.ArchiveLimits, ext):
    results = {}
    with archiveimport.stage_import_source(
        path, extensions=ext, limits=limits
    ) as staged:
        files = [f.provenance for f in staged.files]
        issues = list(staged.issues)
    for prov in files:
        with archiveimport.materialize_source(prov, limits=limits) as got:
            results[prov] = got.read_bytes()
    return results, issues


def test_samples_ancestor_above_source_does_not_hide_files(tmp_path: Path) -> None:
    src = tmp_path / "Samples" / "TG500 voices"
    src.mkdir(parents=True)
    (src / "a.syx").write_bytes(_syx("Alpha", 0x11))
    (src / "b.syx").write_bytes(_syx("Beta", 0x22))
    with syxdb.SyxLibrary(str(tmp_path / "lib.sqlite")) as lib:
        summary = import_path(src, lib)
    assert summary.imported == 2
    assert summary.issues == ()


def test_samples_folder_inside_source_still_skipped(tmp_path: Path) -> None:
    src = tmp_path / "Samples" / "set"
    (src / "Samples").mkdir(parents=True)
    (src / "Samples" / "kick.syx").write_bytes(b"not a TG500 dump")
    (src / "a.syx").write_bytes(_syx("Alpha"))
    with syxdb.SyxLibrary(str(tmp_path / "lib.sqlite")) as lib:
        summary = import_path(src, lib)
    assert summary.imported == 1
    assert summary.issues == ()


def test_explicit_file_in_samples_folder_still_recognised(tmp_path: Path) -> None:
    f = tmp_path / "Samples" / "kick.syx"
    f.parent.mkdir()
    f.write_bytes(b"not a TG500 dump")
    with syxdb.SyxLibrary(str(tmp_path / "lib.sqlite")) as lib:
        summary = import_path(f, lib)
    assert summary.imported == 0
    assert summary.issues == ()


def test_zip_member_count_budget_matches_staging(tmp_path: Path) -> None:
    z = tmp_path / "pack.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.txt", b"hello")
        zf.writestr("b.txt", b"hello")
        zf.writestr("c.syx", _syx("Gamma"))
    lim = archiveimport.ArchiveLimits(max_members=2)
    results, issues = _materialise_all(z, lim, [".syx"])
    assert issues == []
    assert list(results.values()) == [_syx("Gamma")]


def test_zip_total_bytes_budget_matches_staging(tmp_path: Path) -> None:
    z = tmp_path / "pack.zip"
    with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("big.wav", b"\x01" * 4000)
        zf.writestr("c.syx", _syx("Gamma"))
    lim = archiveimport.ArchiveLimits(max_total_bytes=4100)
    results, issues = _materialise_all(z, lim, [".syx"])
    assert issues == []
    assert list(results.values()) == [_syx("Gamma")]


def test_zip_duplicate_suffix_resolves_to_right_member(tmp_path: Path) -> None:
    z = tmp_path / "pack.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("x/a.syx", _syx("One", 0x11))
        zf.writestr("x/a.txt", b"skipped")
        zf.writestr("x/a.syx", _syx("Two", 0x22))
    results, _issues = _materialise_all(z, archiveimport.ArchiveLimits(), [".syx"])
    assert sorted(results.values()) == sorted([_syx("One", 0x11), _syx("Two", 0x22)])


def test_tar_total_bytes_budget_matches_staging(tmp_path: Path) -> None:
    t = tmp_path / "pack.tar"
    with tarfile.open(t, "w") as tf:
        for name, data in (("big.wav", b"\x01" * 4000), ("c.syx", _syx("Gamma"))):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    lim = archiveimport.ArchiveLimits(max_total_bytes=4100)
    results, issues = _materialise_all(t, lim, [".syx"])
    assert issues == []
    assert list(results.values()) == [_syx("Gamma")]


def test_zip_file_and_directory_name_clash_reports_issue(tmp_path: Path) -> None:
    z = tmp_path / "odd.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.syx", b"\xf0\xf7")
        zf.writestr("a.syx/b.syx", b"\xf0\xf7")
        zf.writestr("c.syx", b"\xf0\xf7")
    with archiveimport.stage_import_source(z, extensions=[".syx"]) as staged:
        names = [f.display_path for f in staged.files]
        assert any(i.path.endswith("a.syx/b.syx") for i in staged.issues)
    assert any(n.endswith("c.syx") for n in names)


def test_tar_file_and_directory_name_clash_reports_issue(tmp_path: Path) -> None:
    t = tmp_path / "odd.tar"
    with tarfile.open(t, "w") as tf:
        for name in ("a.syx", "a.syx/b.syx", "c.syx"):
            info = tarfile.TarInfo(name)
            info.size = 2
            tf.addfile(info, io.BytesIO(b"\xf0\xf7"))
    with archiveimport.stage_import_source(t, extensions=[".syx"]) as staged:
        assert any(i.path.endswith("a.syx/b.syx") for i in staged.issues)
