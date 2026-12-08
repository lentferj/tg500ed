# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The read-only sample phase of the import plan screen."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from textual.app import App
from textual.widgets import DataTable, Static

from tg500 import wvall
from tg500ed.screens.import_plan import (
    ImportPlanScreen,
    SamplePlanRow,
    sample_plan_rows,
)


def _image() -> wvall.WaveImage:
    sample = wvall.Sample(
        index=3,
        original_key=48,
        low_key=1,
        high_key=71,
        base=0,
        loop_start=0,
        loop_end=120,
        frames=120,
        raw=bytes(30),
    )
    wave = wvall.Waveform(index=1, name="Kick", samples=(sample,))
    return wvall.WaveImage(
        offset=0,
        names=("Kick",),
        sample_flags=b"\x01",
        waveforms=(wave,),
    )


def _entry(
    number: int = 3, target_slot: int = 0, waveform_number: int = 1
) -> SimpleNamespace:
    return SimpleNamespace(
        source_number=number,
        target_slot=target_slot,
        waveform_number=waveform_number,
    )


def _plan() -> SimpleNamespace:
    return SimpleNamespace(samples=[_entry()], keymaps=[_entry()])


def test_sample_plan_rows_builds_sample_and_keymap_rows() -> None:
    rows = sample_plan_rows(_plan(), _image())

    assert [row.role for row in rows] == ["sample", "keymap"]
    assert [row.number for row in rows] == [3, 3]
    assert [row.target_slot for row in rows] == [0, 0]
    assert rows == [
        SamplePlanRow(
            number=3,
            frames=120,
            rate=None,
            target_slot=0,
            waveform="Kick",
            role="sample",
        ),
        SamplePlanRow(
            number=3,
            frames=120,
            rate=None,
            target_slot=0,
            waveform="Kick",
            role="keymap",
        ),
    ]


def test_sample_plan_rows_falls_back_to_the_waveform_number() -> None:
    plan = SimpleNamespace(samples=[_entry(waveform_number=7)], keymaps=[])

    rows = sample_plan_rows(plan, _image())

    assert rows[0].waveform == "W07"


def test_sample_plan_rows_without_a_plan_is_empty() -> None:
    assert sample_plan_rows(None) == []
    assert sample_plan_rows(None, _image()) == []


@pytest.mark.asyncio
async def test_the_screen_shows_the_sample_table_panel_and_warnings() -> None:
    plan = SimpleNamespace(
        steps=[],
        warnings=(),
        skipped=(),
        samples=[_entry()],
        keymaps=[_entry()],
    )
    screen = ImportPlanScreen(
        plan,
        sample_plan=plan,
        image=_image(),
        sample_warnings=("panel still unknown",),
    )
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-samples", DataTable)
        assert table.row_count == 2
        assert table.get_row_at(0)[0] == "S03"
        assert table.get_row_at(0)[1] == "120 fr"
        assert table.get_row_at(0)[2] == "00"
        assert table.get_row_at(0)[3] == "Kick"
        assert table.get_row_at(0)[4] == "sample"
        assert table.get_row_at(1)[4] == "keymap"

        summary = str(screen.query_one("#import-plan-summary", Static).render())
        assert "· 1 sample(s), 1 keymap(s)" in summary

        panel = screen.query_one("#import-plan-panel", Static)
        assert panel.has_class("required")
        assert "panel step after this import" in str(panel.render())
        assert "Assign waveforms" in str(panel.render())

        notes = str(screen.query_one("#import-plan-notes", Static).render())
        assert "sample: panel still unknown" in notes

        verify = screen.query_one("#import-plan-verify", Static)
        assert "Sample verification: full" in str(verify.render())
        await pilot.press("v")
        await pilot.pause()
        assert "Sample verification: headers" in str(verify.render())
        assert app._import_sample_verify == "headers"  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_a_confirmed_panel_needs_no_red_row() -> None:
    plan = SimpleNamespace(
        steps=[],
        warnings=(),
        skipped=(),
        samples=[_entry()],
        keymaps=[_entry()],
    )
    screen = ImportPlanScreen(
        plan,
        sample_plan=plan,
        image=_image(),
        panel_assignment_required=False,
    )
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        panel = screen.query_one("#import-plan-panel", Static)
        assert not panel.has_class("required")
        assert str(panel.render()) == ""


@pytest.mark.asyncio
async def test_escape_dismisses_the_screen_with_none() -> None:
    screen = ImportPlanScreen(SimpleNamespace(steps=[], warnings=(), skipped=()))
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        results: list[Any] = []
        app.push_screen(screen, results.append)
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()

        assert results == [None]
        assert not isinstance(app.screen, ImportPlanScreen)
