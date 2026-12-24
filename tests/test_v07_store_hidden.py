# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: hidden rows come from the shared store."""

from __future__ import annotations

from pathlib import Path

from tg500 import dumps, syxdb
from vinsynlib import syxdb as shared


def _voice(name: str, fill: int = 0x11, effect: int = 0) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[17] ^= effect
    return bytes(data)


def test_hide_and_restore_report_whether_anything_changed(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        record_id = library.insert_record(_voice("Keep"), kind="voice")
        assert library.hide(record_id) is True
        assert library.hide(record_id) is False
        assert library.restore(record_id) is True
        assert library.restore(record_id) is False


def test_list_records_and_search_can_ask_for_hidden_rows_only(
    tmp_path: Path,
) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        hidden = library.insert_record(_voice("Bright"), kind="voice")
        library.insert_record(_voice("Brite", 0x22), kind="voice")
        library.hide(hidden)
        assert [r.id for r in library.list_records(hidden_only=True)] == [hidden]
        assert [r.id for r in library.search("bri", hidden_only=True)] == [hidden]
        assert len(library.list_records()) == 1


def test_the_hidden_index_is_the_shared_class_and_stays_exact(
    tmp_path: Path,
) -> None:
    assert syxdb.HiddenSounds is shared.HiddenSounds
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        hidden = library.insert_record(_voice("Alpha"), kind="voice")
        library.hide(hidden)
        index = library.hidden_sounds()
        assert isinstance(index, shared.HiddenSounds)
        assert [r.id for r in index.find(_voice("Renamed"), "voice")] == [hidden]
        # an effect setting is part of the sound for the hidden test
        assert index.find(_voice("Alpha", effect=1), "voice") == []
