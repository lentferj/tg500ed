# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""No trace of the old staging copy remains; the shared one is wired right."""

from __future__ import annotations

import inspect
from pathlib import Path

from tg500ed import libraryassets

ROOT = Path(__file__).resolve().parents[1]


def test_no_python_file_mentions_the_old_module() -> None:
    offenders = [
        str(path.relative_to(ROOT))
        for folder in ("tg500", "tg500ed", "tests", "tools", "quality")
        for path in (ROOT / folder).rglob("*.py")
        if not path.name.startswith("test_v07_")
        and "archiveimport" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_the_old_staging_tests_left_with_the_module() -> None:
    assert sorted(p.name for p in (ROOT / "tests").glob("test_archiveimport*.py")) == []
    assert not (ROOT / "tg500" / "archiveimport.py").exists()


def test_materialising_uses_the_tg500_prefix() -> None:
    source = inspect.getsource(libraryassets)
    assert 'temp_prefix="tg500-materialize-"' in source
    assert "staging.materialize_source(" in source


def test_the_limits_doc_points_at_the_shared_module() -> None:
    text = (ROOT / "docs" / "LIBRARY-IMPORT-AND-CLEAR.md").read_text(encoding="utf-8")
    assert "vinsynlib.staging.ArchiveLimits" in text
    assert "tg500.archiveimport" not in text
