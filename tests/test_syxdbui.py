# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Wiring of the shared sysex-library screen to the TG500 application."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tg500ed.demo import DemoDevice
from tg500ed.syxdblib import Tg500CaptureSource, row_note
from tg500ed.syxdbui import build_library_screen
from vinsynlib.favorites import Favorites
from vinsynlib.ui.library import LibraryScreen


class _App:
    def __init__(self, *, library_path: str | None, demo: bool, config_path: str):
        self.library_path = library_path
        self.demo = demo
        self._config_path = config_path
        self.favourites = Favorites(":memory:", app_name="tg500ed")
        self.device = DemoDevice()
        self.banks: list[Any] = []
        self.current_bank_index = 0
        self.profile_obj = None

    def _favourite_bank_id(self, bank: Any) -> str:
        return str(getattr(bank, "key", "") or getattr(bank, "name", ""))

    def _current_favourite_target(self) -> None:
        return None


def _rows() -> list[Any]:
    return []


def test_factory_wires_every_application_seam(tmp_path: Path) -> None:
    app = _App(
        library_path=str(tmp_path / "library.db"),
        demo=False,
        config_path=str(tmp_path / "config.toml"),
    )
    screen = build_library_screen(app, import_source=_rows)

    assert isinstance(screen, LibraryScreen)
    assert str(screen._library.path) == str(tmp_path / "library.db")
    assert screen._import_source is _rows
    assert isinstance(screen._capture_source, Tg500CaptureSource)
    assert screen._write_gate is not None
    assert screen._send_handler is not None
    assert screen._previewer is not None
    assert screen._ui_state_path == str(tmp_path / "config.toml")
    assert screen._ui_state_settings is not None
    assert screen._row_note is row_note


def test_factory_uses_a_memory_store_in_demo(tmp_path: Path) -> None:
    app = _App(
        library_path=None,
        demo=True,
        config_path=str(tmp_path / "config.toml"),
    )
    screen = build_library_screen(app)

    assert isinstance(screen, LibraryScreen)
    assert screen._library.path == ":memory:"
    assert screen._import_source is None
