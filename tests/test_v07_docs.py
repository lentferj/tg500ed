# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The status documents record the vinsynlib 0.7.0 adoption."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (ROOT / "docs" / name).read_text(encoding="utf-8")


def test_status_names_the_adoption_and_the_floor() -> None:
    text = _read("STATUS.md")
    stands = text.split("## Where the project stands", 1)[1]
    assert "vinsynlib 0.7.0 adopted" in stands
    assert "`vinsynlib[ui]>=0.7.0`" in stands


def test_the_parity_matrix_names_the_shared_library_modules() -> None:
    rows = [
        line
        for line in _read("SIBLING-PARITY-MATRIX.md").splitlines()
        if line.startswith("| Library | `syxdbui/")
    ]
    assert len(rows) == 1
    assert "`vinsynlib.staging`/`ingest`/`similarity` (0.7.0)" in rows[0]
