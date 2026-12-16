# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""Resolved-plan review rows on the import plan screen.

Every plan, destination payload and gate is hand-built in memory; no
MIDI port is opened.  The screen is driven through ``app.run_test()``
with a plain textual app, as in ``test_import_plan_samples.py``.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from rich.text import Text
from textual.app import App
from textual.widgets import DataTable, Static

from tg500 import dumps, importplan, importreview
from tg500ed.screens.import_plan import ImportPlanScreen


def _voice(name: str, marker: int = 0) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[0] = marker
    return bytes(data)


def _step(
    *, slot: int, name: str, data: bytes, root: bool = True
) -> importplan.Step:
    return importplan.Step(
        kind=dumps.VOICE,
        target=importplan.Target("int1-voices", slot),
        data=data,
        source_bank="voice1",
        source_number=slot,
        source_name=name,
        root=root,
    )


def _sampled_voice(name: str) -> bytes:
    """A voice payload naming user-RAM waveform 1, so it earns ``(s)``."""
    data = bytearray(_voice(name))
    data[119] = 3
    data[120] = 0
    data[121] = 1
    return bytes(data)


def _plan(*steps: importplan.Step) -> importplan.ImportPlan:
    return importplan.ImportPlan(steps=tuple(steps))


def _cell(table: DataTable, row: int, column: int) -> str:
    return str(table.get_row_at(row)[column])


def _summary(screen: ImportPlanScreen) -> str:
    return str(screen.query_one("#import-plan-summary", Static).render())


def _labels(table: DataTable) -> list[str]:
    return [str(column.label) for column in table.columns.values()]


class _GateApp(App[Any]):
    """A bare app whose arm action flips the fake gate a test handed it."""

    def __init__(self, gate: SimpleNamespace) -> None:
        super().__init__()
        self.plan_gate = gate

    def action_arm_write(self) -> None:
        self.plan_gate.armed = True


@pytest.mark.asyncio
async def test_without_review_kwargs_the_screen_keeps_five_columns() -> None:
    plan = _plan(_step(slot=0, name="Alpha", data=_voice("Alpha", 1)))
    screen = ImportPlanScreen(plan)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert len(table.columns) == 5
        assert _labels(table) == ["#", "kind", "source", "target", "role"]
        assert len(table.get_row_at(0)) == 5

        summary = _summary(screen)
        assert "1 record(s): 1 selected, 0 dependencies" in summary
        assert "this overwrites stored memory" in summary
        assert "named overwrite" not in summary
        assert "identical (skipped)" not in summary
        assert screen.review_steps is None
        assert screen.review_counts is None


@pytest.mark.asyncio
async def test_destination_object_adds_current_and_state_columns() -> None:
    same = _voice("Held", 3)
    destination = importplan.Destination(
        records={
            "int1-voices": {
                0: _voice("OldName", 1),
                1: _voice("INIT", 2),
                2: same,
                4: b"short",
            }
        }
    )
    plan = _plan(
        _step(slot=0, name="Alpha", data=_voice("Alpha", 9)),
        _step(slot=1, name="Bravo", data=_voice("Bravo", 9)),
        _step(slot=2, name="Other", data=same),
        _step(slot=3, name="Delta", data=_voice("Delta", 9)),
        _step(slot=4, name="Echo", data=_voice("Echo", 9)),
    )
    screen = ImportPlanScreen(plan, destination=destination)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert len(table.columns) == 7
        assert _labels(table) == [
            "#",
            "kind",
            "source",
            "target",
            "role",
            "current",
            "state",
        ]

        # A named program in the slot: overwrite, styled bold red.
        assert _cell(table, 0, 5) == "OldName"
        assert _cell(table, 0, 6) == "overwrite"
        state_cell = table.get_row_at(0)[6]
        assert isinstance(state_cell, Text)
        assert state_cell.style == "bold red"

        # A factory INIT slot is a plain write.
        assert _cell(table, 1, 5) == "INIT"
        assert _cell(table, 1, 6) == "write"

        # Identical bytes win even though the names differ; dimmed.
        assert _cell(table, 2, 5) == "Held"
        assert _cell(table, 2, 6) == "identical"
        identical_cell = table.get_row_at(2)[6]
        assert isinstance(identical_cell, Text)
        assert identical_cell.style == "dim"

        # No record in the slot at all: shown as (empty), a plain write.
        assert _cell(table, 3, 5) == "(empty)"
        assert _cell(table, 3, 6) == "write"

        # An unreadable name payload is reported as ? and counts as named.
        assert _cell(table, 4, 5) == "?"
        assert _cell(table, 4, 6) == "overwrite"


@pytest.mark.asyncio
async def test_mapping_destination_adds_current_and_state_columns() -> None:
    destination = {
        "int1-voices": {
            0: ("Kept", b"old-bytes"),
            1: ("", b"old-bytes"),
            2: ("Kept", b"same-bytes"),
        }
    }
    plan = _plan(
        _step(slot=0, name="Alpha", data=b"new-bytes"),
        _step(slot=1, name="Bravo", data=b"new-bytes"),
        _step(slot=2, name="Other", data=b"same-bytes"),
    )
    screen = ImportPlanScreen(plan, destination=destination)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert len(table.columns) == 7
        assert _labels(table)[-2:] == ["current", "state"]
        assert _cell(table, 0, 5) == "Kept"
        assert _cell(table, 0, 6) == "overwrite"
        assert _cell(table, 1, 5) == "(empty)"
        assert _cell(table, 1, 6) == "write"
        assert _cell(table, 2, 5) == "Kept"
        assert _cell(table, 2, 6) == "identical"


@pytest.mark.asyncio
async def test_review_steps_win_over_destination_and_can_refuse() -> None:
    refused = importreview.classify(
        index=0,
        name="Alpha",
        bank="int1-voices",
        slot=0,
        payload=b"new-bytes",
        current=b"old-bytes",
        current_name="OldName",
        refused_reason="slot 0 is locked",
    )
    assert refused.state == "refused"
    destination = {
        "int1-voices": {
            0: ("OldName", b"old-bytes"),
            1: ("", b"old-bytes"),
        }
    }
    plan = _plan(
        _step(slot=0, name="Alpha", data=b"new-bytes"),
        _step(slot=1, name="Bravo", data=b"new-bytes"),
    )
    screen = ImportPlanScreen(
        plan, destination=destination, review_steps=[refused]
    )
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert len(table.columns) == 7
        # Recomputation from the destination would say overwrite; the
        # supplied refused row wins, and is styled bold red.
        assert _cell(table, 0, 5) == "OldName"
        assert _cell(table, 0, 6) == "refused"
        state_cell = table.get_row_at(0)[6]
        assert isinstance(state_cell, Text)
        assert state_cell.style == "bold red"
        # A step with no supplied row is classified from the destination.
        assert _cell(table, 1, 6) == "write"


@pytest.mark.asyncio
async def test_review_steps_alone_add_columns_without_a_destination() -> None:
    refused = importreview.classify(
        index=0,
        name="Alpha",
        bank="int1-voices",
        slot=0,
        payload=b"new-bytes",
        current=b"old-bytes",
        current_name="OldName",
        refused_reason="slot 0 is locked",
    )
    plan = _plan(_step(slot=0, name="Alpha", data=b"new-bytes"))
    screen = ImportPlanScreen(plan, review_steps=[refused])
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert len(table.columns) == 7
        assert _cell(table, 0, 5) == "OldName"
        assert _cell(table, 0, 6) == "refused"
        assert (
            "0 writes · 0 named overwrites · 0 identical (skipped)"
            " · 0 dependency records" in _summary(screen)
        )


@pytest.mark.asyncio
async def test_counts_line_uses_the_singular_wording() -> None:
    destination = {
        "int1-voices": {
            0: ("", b"old-bytes"),
            1: ("Kept", b"old-bytes"),
            2: ("Kept", b"same-bytes"),
        }
    }
    plan = _plan(
        _step(slot=0, name="Alpha", data=b"new-bytes"),
        _step(slot=1, name="Bravo", data=b"new-bytes"),
        _step(slot=2, name="Other", data=b"same-bytes", root=False),
    )
    screen = ImportPlanScreen(plan, destination=destination)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        assert (
            "1 write · 1 named overwrite · 1 identical (skipped)"
            " · 1 dependency record" in _summary(screen)
        )


@pytest.mark.asyncio
async def test_counts_line_uses_plural_wording_and_reports_zeroes() -> None:
    destination = {
        "int1-voices": {
            0: ("", b"old-bytes"),
            1: ("INIT", b"old-bytes"),
            2: ("Kept", b"old-bytes"),
            3: ("Kept", b"old-bytes"),
        }
    }
    plan = _plan(
        _step(slot=0, name="Alpha", data=b"new-bytes"),
        _step(slot=1, name="Bravo", data=b"new-bytes", root=False),
        _step(slot=2, name="Delta", data=b"new-bytes"),
        _step(slot=3, name="Echo", data=b"new-bytes", root=False),
    )
    screen = ImportPlanScreen(plan, destination=destination)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        assert (
            "2 writes · 2 named overwrites · 0 identical (skipped)"
            " · 2 dependency records" in _summary(screen)
        )


@pytest.mark.asyncio
async def test_confirm_prompt_without_a_review_keeps_todays_wording() -> None:
    gate = SimpleNamespace(armed=True)
    plan = _plan(
        _step(slot=0, name="Alpha", data=_voice("Alpha", 1)),
        _step(slot=1, name="Bravo", data=_voice("Bravo", 1)),
    )
    screen = ImportPlanScreen(plan, gate=gate)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        dismissed: list[Any] = []
        original_dismiss = screen.dismiss

        def _spy(result: Any = None) -> None:
            dismissed.append(result)
            original_dismiss(result)

        screen.dismiss = _spy  # type: ignore[method-assign]

        await pilot.press("ctrl+s")
        await pilot.pause()
        assert dismissed == [plan]
        assert app.screen is not screen
        assert (
            screen._confirm_prompt_text()
            == "Write 2 record(s)? This overwrites stored memory."
        )


@pytest.mark.asyncio
async def test_confirm_prompt_with_a_review_names_the_overwrites() -> None:
    gate = SimpleNamespace(armed=True)
    destination = {
        "int1-voices": {
            0: ("", b"old-bytes"),
            1: ("Kept", b"old-bytes"),
            2: ("Kept", b"same-bytes"),
        }
    }
    plan = _plan(
        _step(slot=0, name="Alpha", data=b"new-bytes"),
        _step(slot=1, name="Bravo", data=b"new-bytes"),
        _step(slot=2, name="Other", data=b"same-bytes"),
    )
    screen = ImportPlanScreen(plan, gate=gate, destination=destination)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        dismissed: list[Any] = []
        original_dismiss = screen.dismiss

        def _spy(result: Any = None) -> None:
            dismissed.append(result)
            original_dismiss(result)

        screen.dismiss = _spy  # type: ignore[method-assign]

        await pilot.press("ctrl+s")
        await pilot.pause()
        assert dismissed == [plan]
        assert app.screen is not screen
        # The identical step is skipped, so two records are written and
        # one of them replaces a named program.
        assert screen._confirm_prompt_text() == (
            "Write 2 record(s)? 1 of them replace a named program. "
            "This overwrites stored memory."
        )


@pytest.mark.asyncio
async def test_verify_bulkpr_and_gate_paths_still_work_with_a_review() -> None:
    gate = SimpleNamespace(armed=False)
    state = {"on": True}
    destination = {"int1-voices": {0: ("Kept", b"old-bytes")}}
    plan = _plan(_step(slot=0, name="Alpha", data=b"new-bytes"))
    screen = ImportPlanScreen(
        plan,
        gate=gate,
        destination=destination,
        protect_check=lambda: state["on"],
        on_protect_off=lambda: state.update(on=False) or True,
    )
    app = _GateApp(gate)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        verify = screen.query_one("#import-plan-verify", Static)
        assert "Sample verification: full" in str(verify.render())
        await pilot.press("v")
        await pilot.pause()
        assert "Sample verification: headers" in str(verify.render())

        await pilot.press("ctrl+s")
        await pilot.pause()
        status = screen.query_one("#import-plan-status", Static)
        assert "BulkPr" in str(status.render())
        assert status.has_class("refused")
        assert app.screen is screen

        await pilot.press("p")
        await pilot.pause()
        protect = screen.query_one("#import-plan-protect", Static)
        assert "BulkPr: off" in str(protect.render())

        await pilot.press("w")
        await pilot.pause()
        assert gate.armed is True
        gate_line = screen.query_one("#import-plan-gate", Static)
        assert "ARMED" in str(gate_line.render())

        dismissed: list[Any] = []
        original_dismiss = screen.dismiss

        def _spy(result: Any = None) -> None:
            dismissed.append(result)
            original_dismiss(result)

        screen.dismiss = _spy  # type: ignore[method-assign]

        await pilot.press("ctrl+s")
        await pilot.pause()
        assert dismissed == [plan]
        assert app.screen is not screen
        assert screen._confirm_prompt_text() == (
            "Write 1 record(s)? 1 of them replace a named program. "
            "This overwrites stored memory."
        )


@pytest.mark.asyncio
async def test_bank_kinds_render_browser_slot_id_targets() -> None:
    plan = _plan(
        _step(slot=0, name="Alpha", data=_voice("Alpha", 1)),
        replace(
            _step(slot=3, name="Perf", data=b"perf-bytes"),
            kind=dumps.PERFORMANCE,
            target=importplan.Target("int1-performances", 3),
        ),
        replace(
            _step(slot=2, name="Multi", data=b"multi-bytes"),
            kind=dumps.MULTI,
            target=importplan.Target("multi", 2),
        ),
    )
    screen = ImportPlanScreen(
        plan,
        bank_kinds={
            "int1-voices": "voice",
            "int1-performances": "performance",
            "multi": "multi",
        },
    )
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert _cell(table, 0, 3) == "I1-00"
        assert _cell(table, 1, 3) == "I1P-03"
        assert _cell(table, 2, 3) == "M-02"


@pytest.mark.asyncio
async def test_source_cell_appends_provenance_and_keeps_sample_marker() -> None:
    plan = _plan(
        replace(
            _step(slot=5, name="Gold Pad", data=_voice("Gold Pad", 1)),
            source_bank="voice3",
            source_number=3,
        ),
        _step(slot=1, name="Alpha", data=_sampled_voice("Alpha")),
        replace(
            _step(slot=2, name="Plain", data=_voice("Plain", 1)),
            source_bank="",
        ),
    )
    screen = ImportPlanScreen(plan)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        # DataTable stores the markup-escaped source; Rich renders the
        # provenance brackets literally.
        assert _cell(table, 0, 2) == r"Gold Pad \[voice3 03]"
        assert Text.from_markup(_cell(table, 0, 2)).plain == "Gold Pad [voice3 03]"
        assert Text.from_markup(_cell(table, 1, 2)).plain == "Alpha (s) [voice1 01]"
        assert _cell(table, 2, 2) == "Plain"


@pytest.mark.asyncio
async def test_parents_label_dependencies_with_their_selected_parent() -> None:
    plan = _plan(
        _step(slot=0, name="Alpha", data=_voice("Alpha", 1)),
        _step(slot=1, name="Bravo", data=_voice("Bravo", 1), root=False),
        _step(slot=2, name="Charlie", data=_voice("Charlie", 1), root=False),
    )
    screen = ImportPlanScreen(plan, parents={1: "Alpha"})
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert _cell(table, 0, 4) == "selected"
        assert _cell(table, 1, 4) == "dependency of Alpha"
        # A dependency with no mapped parent keeps the plain word.
        assert _cell(table, 2, 4) == "dependency"


@pytest.mark.asyncio
async def test_without_new_kwargs_rendering_is_unchanged_for_bankless_steps() -> None:
    plan = _plan(
        replace(_step(slot=0, name="Alpha", data=_voice("Alpha", 1)), source_bank=""),
        replace(
            _step(slot=1, name="Bravo", data=_voice("Bravo", 1), root=False),
            source_bank="",
        ),
    )
    screen = ImportPlanScreen(plan)
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        assert _labels(table) == ["#", "kind", "source", "target", "role"]
        assert [_cell(table, 0, col) for col in range(5)] == [
            "0",
            dumps.VOICE,
            "Alpha",
            "int1-voices 00",
            "selected",
        ]
        assert [_cell(table, 1, col) for col in range(5)] == [
            "1",
            dumps.VOICE,
            "Bravo",
            "int1-voices 01",
            "dependency",
        ]
        assert screen.bank_kinds is None
        assert screen.parents is None
        assert "width: 108; max-width: 98%" in ImportPlanScreen.CSS


@pytest.mark.asyncio
async def test_markup_in_names_and_parent_names_is_displayed_literally() -> None:
    plan = _plan(
        replace(
            _step(slot=0, name="[b]Gold", data=_voice("[b]Gold", 1)),
            source_number=2,
        ),
        _step(slot=1, name="Bravo", data=_voice("Bravo", 1), root=False),
    )
    screen = ImportPlanScreen(plan, parents={1: "[b]Parent"})
    app: App[Any] = App()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()

        table = screen.query_one("#import-plan-table", DataTable)
        source_cell = _cell(table, 0, 2)
        assert source_cell == r"\[b]Gold \[voice1 02]"
        rendered = Text.from_markup(source_cell)
        assert rendered.plain == "[b]Gold [voice1 02]"
        assert list(rendered.spans) == []

        role_cell = _cell(table, 1, 4)
        assert role_cell == r"dependency of \[b]Parent"
        rendered_role = Text.from_markup(role_cell)
        assert rendered_role.plain == "dependency of [b]Parent"
        assert list(rendered_role.spans) == []
