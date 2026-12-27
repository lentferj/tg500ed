# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The status documents record the vinsynlib adoption."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (ROOT / "docs" / name).read_text(encoding="utf-8")


def test_status_names_the_adoption_and_the_floor() -> None:
    text = _read("STATUS.md")
    stands = text.split("## Where the project stands", 1)[1]
    # Historical 0.7.1 extraction remains named; the current floor is 0.8.0.
    assert "0.7.1" in stands
    assert "vinsynlib[ui]>=0.8.0" in stands
    assert "0.8.0" in stands


def test_the_parity_matrix_names_the_shared_library_modules() -> None:
    rows = [
        line
        for line in _read("SIBLING-PARITY-MATRIX.md").splitlines()
        if line.startswith("| Library | `syxdbui/")
    ]
    assert len(rows) == 1
    row = rows[0]
    # Historical 0.7.1 extraction remains named; current floor is 0.8.0.
    assert "vinsynlib.staging`/`ingest`/`similarity`" in row
    assert "0.7.1" in row
    assert "vinsynlib.ui.dedupe" in row
    assert "0.8.0" in row
