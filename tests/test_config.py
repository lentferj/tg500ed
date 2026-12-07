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


def test_repair_config_flattens_an_unquoted_dotted_key(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text(
        'port = "ESI"\n'
        "channel = 2\n"
        'import.folder = "/music/syx"\n'
        'ui_bank = "int1-voices"\n',
        encoding="utf-8",
    )
    assert config.load_import_folder(str(path)) == ""
    assert config.repair_config(str(path)) is True
    assert config.port(str(path)) == "ESI"
    assert config.load_channel(str(path)) == 2
    assert config.load_import_folder(str(path)) == "/music/syx"
    assert Path(f"{path}.bak").exists()
    # The writer previously refused because the file held a table; after
    # the repair the rest of the UI state saves normally.
    config.save_ui_state(bank="int2-voices", path=str(path))
    assert config.load_ui_state(str(path))["bank"] == "int2-voices"


def test_repair_config_leaves_flat_or_list_files_alone(tmp_path: Path):
    flat = tmp_path / "flat.toml"
    flat.write_text('port = "ESI"\n', encoding="utf-8")
    assert config.repair_config(str(flat)) is False
    listing = tmp_path / "list.toml"
    listing.write_text("items = [1, 2]\n", encoding="utf-8")
    assert config.repair_config(str(listing)) is False


def test_save_ui_state_keeps_a_dotted_key_quoted(tmp_path: Path):
    path = tmp_path / "config.toml"
    config.save_import_folder("/music/syx", str(path))
    config.save_ui_state(bank="int1-voices", slot=3, path=str(path))
    text = path.read_text(encoding="utf-8")
    assert '"import.folder"' in text
    assert config.load_import_folder(str(path)) == "/music/syx"
    # A second save must not turn the quoted key into a TOML table.
    config.save_ui_state(bank="pre4-voices", slot=0, path=str(path))
    assert config.load_import_folder(str(path)) == "/music/syx"
    assert config.load_ui_state(str(path))["bank"] == "pre4-voices"


def test_save_ui_state_heals_a_legacy_unquoted_key(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text('import.folder = "/music/syx"\n', encoding="utf-8")
    config.save_ui_state(bank="int1-voices", slot=3, path=str(path))
    assert config.load_import_folder(str(path)) == "/music/syx"
    assert config.load_ui_state(str(path))["bank"] == "int1-voices"


def test_library_folder_is_separate_from_the_direct_import_folder(
    tmp_path: Path,
):
    path = tmp_path / "config.toml"
    config.save_import_folder("/direct", str(path))
    config.save_library_folder("/library", str(path))
    config.save_ui_state(bank="int1-voices", path=str(path))
    assert config.load_import_folder(str(path)) == "/direct"
    assert config.load_library_folder(str(path)) == "/library"
    text = path.read_text(encoding="utf-8")
    assert '"import.folder"' in text
    assert '"library.import.folder"' in text
