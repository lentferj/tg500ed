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

from __future__ import annotations

from pathlib import Path

import pytest

from tg500 import config


def test_defaults(tmp_path: Path):
    path = tmp_path / "config.toml"
    assert config.port(str(path)) == ""
    assert config.device_number(str(path)) == 15


def test_config_read(tmp_path: Path):
    path = tmp_path / "config.toml"
    text = (
        "# tg500ed local config - gitignored, safe to delete.\n"
        'port = "ESI"\n'
        "device_number = 7\n"
    )
    path.write_text(text, encoding="utf-8")
    assert config.port(str(path)) == "ESI"
    assert config.device_number(str(path)) == 7


def test_missing_file_fallback(tmp_path: Path):
    path = tmp_path / "nope.toml"
    assert config.port(str(path)) == ""
    assert config.device_number(str(path)) == 15


def test_ui_state_round_trip(tmp_path: Path):
    path = str(tmp_path / "config.toml")
    config.save_ui_state(
        bank="int1-voices",
        slot=7,
        view="favs",
        rating=4,
        rating_at_least=False,
        categories=["voice", "drum"],
        autoload=True,
        path=path,
    )
    state = config.load_ui_state(path)
    assert state == {
        "bank": "int1-voices",
        "slot": 7,
        "view": "favs",
        "rating": 4,
        "rating_at_least": False,
        "categories": ["drum", "voice"],
        "autoload": True,
    }


def test_ui_state_unset_removes_keys(tmp_path: Path):
    path = str(tmp_path / "config.toml")
    config.save_ui_state(bank="multi", slot=3, autoload=True, path=path)
    config.save_ui_state(bank=None, slot=None, autoload=None, path=path)
    assert config.load_ui_state(path) == {}


def test_ui_state_rejects_bad_values(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text(
        "ui_bank = 7\nui_slot = -1\nui_view = 12\nui_rating = 9\n"
        'ui_autoload = "yes"\nui_categories = " , "\n',
        encoding="utf-8",
    )
    assert config.load_ui_state(str(path)) == {}


def test_import_folder_round_trip(tmp_path: Path):
    path = str(tmp_path / "config.toml")
    assert config.load_import_folder(path) == ""
    config.save_import_folder("/music/syx", path)
    assert config.load_import_folder(path) == "/music/syx"


def test_import_folder_rejects_non_strings(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text('"import.folder" = 7\n', encoding="utf-8")
    assert config.load_import_folder(str(path)) == ""
    with pytest.raises(TypeError):
        config.save_import_folder(7, str(path))  # type: ignore[arg-type]
