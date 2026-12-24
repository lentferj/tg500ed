# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the shared hidden-row index behind the tg500 wrapper."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from tg500 import dumps, syxdb
from tg500.codec import Tg500Codec


def _voice(name: str, fill: int = 0x11) -> bytes:
    data = bytearray([fill]) * 206
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


def _drum(fill: int = 0x41) -> bytes:
    width = syxdb._CODEC.kinds["drum"].record_bytes
    return bytes([fill]) * width


def test_kind_filters_the_hidden_listing_and_the_index(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        voice = library.insert_record(_voice("Alpha"), kind="voice")
        drum = library.insert_record(_drum(), kind="drum")
        library.hide(drum)
        library.hide(voice)
        assert [r.id for r in library.list_hidden()] == [voice, drum]
        assert [r.id for r in library.list_hidden(kind="drum")] == [drum]
        assert len(library.hidden_sounds(kind="drum")) == 1
        assert library.hidden_sounds(kind="drum").find(_voice("Alpha"), "voice") == []


def test_hidden_only_wins_over_inactive(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        hidden = library.insert_record(_voice("Alpha"), kind="voice")
        library.insert_record(_voice("Beta", 0x22), kind="voice")
        library.hide(hidden)
        rows = library.list_records(hidden_only=True, inactive=True)
        assert [r.id for r in rows] == [hidden]


def test_hiding_a_missing_row_is_still_a_key_error(tmp_path: Path) -> None:
    with syxdb.SyxLibrary(str(tmp_path / "lib.db")) as library:
        with pytest.raises(KeyError):
            library.hide(999)
        with pytest.raises(KeyError):
            library.restore(999)


def test_the_index_needs_its_codec_by_keyword() -> None:
    assert len(syxdb.HiddenSounds([], codec=Tg500Codec())) == 0
    with pytest.raises(TypeError):
        syxdb.HiddenSounds([])  # type: ignore[call-arg]


def test_the_wrapper_keeps_no_copy_of_the_index() -> None:
    assert "class HiddenSounds" not in inspect.getsource(syxdb)
    assert "HiddenSounds" in syxdb.__all__
