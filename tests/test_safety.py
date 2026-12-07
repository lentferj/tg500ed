# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Automatic safety copies live under the safety root, not directly in /tmp."""

from __future__ import annotations

from pathlib import Path

from tg500ed import safety


def test_new_safety_dir_lives_under_the_safety_root(tmp_path: Path) -> None:
    # The autouse conftest fixture points the root at the test's tmp_path;
    # the helper must follow the module setting rather than mkdtemp's default.
    assert safety.SAFETY_BACKUP_ROOT.name == "safety"
    assert safety.SAFETY_BACKUP_ROOT.parent == tmp_path
    path = safety.new_safety_dir("pre-arm-")
    assert path.is_dir()
    assert path.parent == safety.SAFETY_BACKUP_ROOT
    assert path.name.startswith("pre-arm-")
