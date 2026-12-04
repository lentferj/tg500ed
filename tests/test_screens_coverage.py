# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Coverage tests for previously uncovered editor screens."""

from __future__ import annotations

from pathlib import Path

from tg500 import dumps, initial, syxdb
from tg500ed.demo import DemoDevice
from tg500ed.screens.browser import BrowserScreen
from tg500ed.screens.browser import _literal as browser_literal
from tg500ed.screens.library import LibraryScreen
from tg500ed.screens.library import _literal as library_literal
from tg500ed.screens.library_audition import (
    LibraryAuditionScreen,
)
from tg500ed.screens.library_audition import (
    _literal as audition_literal,
)
from tg500ed.screens.library_browser import (
    LibraryBrowserScreen,
)
from tg500ed.screens.library_browser import (
    _literal as library_browser_literal,
)
from tg500ed.screens.library_preview import (
    LibraryPreviewScreen,
)
from tg500ed.screens.library_preview import (
    _literal as preview_literal,
)
from tg500ed.screens.setup import SetupScreen
from tg500ed.screens.setup import _literal as setup_literal
from tg500ed.screens.voice_amp import VoiceAmpScreen
from tg500ed.screens.voice_amp import _literal as voice_amp_literal
from tg500ed.screens.voice_amp_filter import (
    VoiceAmpScreen as VoiceAmpFilterScreen,
)
from tg500ed.screens.voice_amp_filter import (
    _literal as voice_amp_filter_literal,
)
from tg500ed.screens.voice_filter import (
    VoiceAmpScreen as VoiceFilterScreen,
)
from tg500ed.screens.voice_filter import (
    _literal as voice_filter_literal,
)
from tg500ed.screens.voice_lfo import VoiceLfoScreen
from tg500ed.screens.voice_lfo import _literal as voice_lfo_literal
from tg500ed.screens.voice_pitch import VoicePitchScreen
from tg500ed.screens.voice_pitch import _literal as voice_pitch_literal


def _voice_record():
    return initial.initial_record(dumps.VOICE)


def _invented_bytes() -> bytes:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name("Alpha")
    return bytes(data)


def test_browser_literal_and_empty_state() -> None:
    assert browser_literal("abc") == "abc"
    screen = BrowserScreen()
    assert screen.banks == []
    assert screen.current_bank is None
    assert screen.search_query == ""


def test_browser_with_banks() -> None:
    screen = BrowserScreen(banks=["Bank A", "Bank B"])
    assert screen.current_bank == "Bank A"
    screen.current_bank_index = 1
    assert screen.current_bank == "Bank B"
    screen.search_query = "demo"
    assert screen.search_query == "demo"


def test_library_literal_and_rows(tmp_path: Path) -> None:
    assert library_literal("abc") == "abc"
    db_path = tmp_path / "lib.db"
    lib = syxdb.SyxLibrary(str(db_path))
    try:
        lib.insert_record(_invented_bytes(), kind=dumps.VOICE, name="Alpha")
        screen = LibraryScreen(library=lib)
        assert screen.rows() == ["Alpha"]
        assert screen.values() == [0]
    finally:
        lib.close()


def test_library_empty_state() -> None:
    screen = LibraryScreen()
    assert screen.rows() == ["library"]
    assert screen.values() == [0]
    assert screen.BINDINGS


def test_library_browser_alias() -> None:
    screen = LibraryBrowserScreen()
    assert library_browser_literal("abc") == "abc"
    assert screen.rows() == ["library"]
    assert screen.BINDINGS


def test_setup_literal_and_rows() -> None:
    assert setup_literal("abc") == "abc"
    screen = SetupScreen()
    assert len(screen.rows()) == 18
    assert screen.rows()[0] == "master note shift"
    assert screen.BINDINGS


def test_setup_values_with_data() -> None:
    dev = DemoDevice()
    screen = SetupScreen(data=dev.setup)
    vals = screen.values()
    assert len(vals) == 18
    assert all(isinstance(v, int) for v in vals)


def test_setup_empty_state() -> None:
    screen = SetupScreen()
    assert screen.values() == []


def test_voice_amp_literal_rows_values() -> None:
    assert voice_amp_literal("abc") == "abc"
    screen = VoiceAmpScreen(record=_voice_record())
    assert screen.rows()
    assert len(screen.rows()) == len(screen.values())
    assert screen.rows()[0] == "effect mode"
    assert screen.values()[0] == 2
    assert screen.BINDINGS
    empty = VoiceAmpScreen()
    assert empty.values() == []


def test_voice_amp_filter_literal_rows_values() -> None:
    assert voice_amp_filter_literal("abc") == "abc"
    screen = VoiceAmpFilterScreen(record=_voice_record())
    assert screen.rows()
    assert len(screen.rows()) == len(screen.values())
    assert screen.BINDINGS
    empty = VoiceAmpFilterScreen()
    assert empty.values() == []


def test_voice_filter_literal_rows_values() -> None:
    assert voice_filter_literal("abc") == "abc"
    screen = VoiceFilterScreen(record=_voice_record())
    assert screen.rows()
    assert len(screen.rows()) == len(screen.values())
    assert screen.BINDINGS
    empty = VoiceFilterScreen()
    assert empty.values() == []


def test_voice_lfo_literal_rows_values() -> None:
    assert voice_lfo_literal("abc") == "abc"
    screen = VoiceLfoScreen(record=_voice_record())
    assert screen.rows()
    assert len(screen.rows()) == len(screen.values())
    assert screen.BINDINGS
    empty = VoiceLfoScreen()
    assert empty.values() == []


def test_voice_pitch_literal_rows_values() -> None:
    assert voice_pitch_literal("abc") == "abc"
    screen = VoicePitchScreen(record=_voice_record())
    assert screen.rows()
    assert len(screen.rows()) == len(screen.values())
    assert screen.BINDINGS
    empty = VoicePitchScreen()
    assert empty.values() == []


def test_library_send_preview_with_record() -> None:
    screen = LibraryAuditionScreen(record=None, device=DemoDevice())
    assert "preview: (none)" in screen.preview()
    assert screen.rows() == ["send"]
    assert screen.values() == [0]


def test_library_preview_with_library(tmp_path: Path) -> None:
    db_path = tmp_path / "lib.db"
    lib = syxdb.SyxLibrary(str(db_path))
    try:
        lib.insert_record(_invented_bytes(), kind=dumps.VOICE, name="Alpha")
        screen = LibraryPreviewScreen(library=lib, device=DemoDevice())
        assert preview_literal("abc") == "abc"
        assert screen.rows() == ["Alpha"]
        assert screen.values() == [0]
        assert "preview: Alpha" in screen.preview()
        assert screen.send() is None
        assert screen.audition() is None
        assert screen.BINDINGS
    finally:
        lib.close()


def test_library_audition_empty_state() -> None:
    screen = LibraryAuditionScreen(device=DemoDevice())
    assert audition_literal("abc") == "abc"
    assert screen.rows() == ["send"]
    assert screen.values() == [0]
    assert "preview: (none)" in screen.preview()
