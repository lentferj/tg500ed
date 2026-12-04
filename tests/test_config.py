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
