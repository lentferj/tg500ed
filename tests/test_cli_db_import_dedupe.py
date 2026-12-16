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
#
# You should have received a copy of the GNU General Public License along
# with this program.  If not, see <http://www.gnu.org/licenses/>.

"""``db-import`` duplicate handling: re-imports must not double rows.

Synthetic voice records only, always in a ``tmp_path`` library; no MIDI
port is opened and ``--no-samples`` keeps sample capture out of these
tests. The sound byte toggled here (byte 0) sits outside the masked
name field, so changing it makes a different sound, while changing
only the name is a rename of the same sound.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import dumps, messages, syxdb
from tg500ed import cli


def _voice(name: str, *, sound_byte: int) -> bytes:
    width = dumps.FORMATS[dumps.FMT_VOICE][1]
    assert width is not None
    payload = bytearray(width)
    payload[0] = sound_byte
    payload[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(payload)


def _write_syx(path: Path, payloads: list[bytes]) -> Path:
    frames = b"".join(
        messages.bulk_dump(0, dumps.FMT_VOICE, 0, slot, payload)
        for slot, payload in enumerate(payloads)
    )
    path.write_bytes(frames)
    return path


def _import(
    db: Path, source: Path, capsys: pytest.CaptureFixture[str]
) -> str:
    assert cli.main(["db-import", str(source), "--db", str(db), "--no-samples"]) == 0
    return capsys.readouterr().out


def _count(db: Path) -> int:
    with syxdb.SyxLibrary(str(db)) as lib:
        return lib.count()


def test_reimporting_the_same_file_never_doubles_rows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    source = _write_syx(
        tmp_path / "in.syx",
        [_voice("Alpha", sound_byte=1), _voice("Beta", sound_byte=2)],
    )

    out = _import(db, source, capsys)
    assert "imported 2 record(s)" in out
    assert "skipped 0 duplicate(s)" in out
    assert _count(db) == 2

    out = _import(db, source, capsys)
    assert "imported 0 record(s)" in out
    assert "skipped 2 duplicate(s)" in out
    assert _count(db) == 2


def test_a_record_whose_sound_differs_is_inserted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    first = _write_syx(tmp_path / "a.syx", [_voice("Alpha", sound_byte=1)])
    assert "imported 1 record(s)" in _import(db, first, capsys)
    assert _count(db) == 1

    changed = _write_syx(tmp_path / "b.syx", [_voice("Alpha", sound_byte=9)])
    out = _import(db, changed, capsys)
    assert "imported 1 record(s)" in out
    assert "skipped 0 duplicate(s)" in out
    assert _count(db) == 2


def test_a_rename_of_the_same_sound_is_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    first = _write_syx(tmp_path / "a.syx", [_voice("Alpha", sound_byte=3)])
    _import(db, first, capsys)

    renamed = _write_syx(tmp_path / "b.syx", [_voice("Gamma", sound_byte=3)])
    out = _import(db, renamed, capsys)
    assert "imported 0 record(s)" in out
    assert "skipped 1 duplicate(s)" in out
    assert _count(db) == 1


def test_a_duplicate_inside_one_file_is_inserted_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    payload = _voice("Alpha", sound_byte=4)
    source = _write_syx(tmp_path / "in.syx", [payload, payload])

    out = _import(db, source, capsys)
    assert "imported 1 record(s)" in out
    assert "skipped 1 duplicate(s)" in out
    assert _count(db) == 1


def _fx_variant(name: str, *, sound_byte: int) -> bytes:
    """The same voice with one effect1 parameter byte (bulk 17) changed."""
    data = bytearray(_voice(name, sound_byte=sound_byte))
    data[17] ^= 0x01
    return bytes(data)


def test_a_record_differing_only_in_effects_is_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    first = _write_syx(tmp_path / "a.syx", [_voice("Vespa", sound_byte=6)])
    assert "imported 1 record(s)" in _import(db, first, capsys)

    variant = _write_syx(
        tmp_path / "b.syx", [_fx_variant("Vespa", sound_byte=6)]
    )
    out = _import(db, variant, capsys)
    assert "imported 0 record(s)" in out
    assert "skipped 1 duplicate(s)" in out
    assert _count(db) == 1


def test_keep_fx_variants_imports_the_effects_only_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "lib.db"
    first = _write_syx(tmp_path / "a.syx", [_voice("Vespa", sound_byte=6)])
    _import(db, first, capsys)
    variant = _write_syx(
        tmp_path / "b.syx", [_fx_variant("Vespa", sound_byte=6)]
    )
    code = cli.main(
        [
            "db-import",
            str(variant),
            "--db",
            str(db),
            "--no-samples",
            "--keep-fx-variants",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "imported 1 record(s)" in out
    assert _count(db) == 2
    # An exact copy is still skipped with the switch: it only keeps variants.
    code = cli.main(
        [
            "db-import",
            str(variant),
            "--db",
            str(db),
            "--no-samples",
            "--keep-fx-variants",
        ]
    )
    assert "skipped 1 duplicate(s)" in capsys.readouterr().out
    assert _count(db) == 2
