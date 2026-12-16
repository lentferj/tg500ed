# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The named import fence: every destination listed, arm, then fire.

Only the screen is exercised.  No MIDI port is opened and no device is
touched: the host app carries a spy device that records (and fails on)
any attribute access, and every check drives the real screen through
``pilot``.  The checks pin the fence rule: opening sends nothing,
``w`` before ``a`` refuses, ``a`` then ``w`` dismisses ``True``, a
stray key after arming disarms, ``q``/``escape`` dismiss ``False``,
a long list still scrolls, markup-looking names render literally, and
only lines the caller flags ``named`` are styled red.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import NoReturn

import pytest
from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Label, Static

from tg500ed.screens.import_fence import (
    FenceEntry,
    FenceSections,
    ImportFenceScreen,
)


class _SpyDevice:
    """A device stand-in that fails the test if the screen touches it."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> NoReturn:
        self.calls.append(name)
        raise AssertionError(f"spy device was accessed: {name}")

    def __call__(self, *args: object, **kwargs: object) -> NoReturn:
        self.calls.append("__call__")
        raise AssertionError("spy device was called")


class _Host(App[None]):
    """An app to hold the modal screen, with a spy device attached."""

    def __init__(self, spy_device: _SpyDevice) -> None:
        super().__init__()
        self.spy_device = spy_device

    def compose(self) -> ComposeResult:
        yield Label("host")


def _status(screen: ImportFenceScreen) -> str:
    """What the status line says, if anything."""
    return str(screen.query_one("#import-fence-status", Static).content)


def _line_widgets(screen: ImportFenceScreen) -> list[Static]:
    """The destination line widgets, top to bottom."""
    return [
        widget
        for widget in screen.query(".import-fence-line")
        if isinstance(widget, Static)
    ]


def _text(widget: Static) -> str:
    """The plain text a line widget was given to render."""
    return str(widget.content)


def _style_signature(widget: Static) -> str:
    """The widget's styling beyond the shared line class, as one string.

    Combines the extra CSS classes with the styles carried by the
    content and its rendered visual, so a red line and a plain line
    produce different signatures.
    """
    parts = [part for part in sorted(widget.classes) if part != "import-fence-line"]
    for styled in (widget.content, widget.visual):
        style = getattr(styled, "style", "")
        if style:
            parts.append(str(style))
        for span in getattr(styled, "spans", []):
            span_style = getattr(span, "style", "")
            if span_style:
                parts.append(str(span_style))
    return " ".join(parts)


def _hint_text(screen: ImportFenceScreen) -> str:
    """The pinned hint below the scroll area."""
    return str(screen.query_one("#import-fence-hint", Static).content)


def _joined_text(screen: ImportFenceScreen) -> str:
    """Every Static's text on the screen, joined for substring checks."""
    return "\n".join(
        str(widget.content)
        for widget in screen.query(Static)
        if isinstance(widget, Static)
    )


async def test_opening_the_screen_sends_nothing_and_shows_the_summary() -> None:
    """Opening only lists destinations: the spy is never touched."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        ['Int2 voices 05: "Old Name" -> "New Name"'],
        summary="1 record(s) will change.",
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        assert app.screen is screen
        assert spy.calls == []
        assert results == []
        assert not screen.armed
        summary = screen.query_one("#import-fence-summary", Static)
        assert str(summary.content) == "1 record(s) will change."
        assert [_text(widget) for widget in _line_widgets(screen)] == [
            'Int2 voices 05: "Old Name" -> "New Name"'
        ]


async def test_w_before_a_does_not_dismiss_and_says_not_armed() -> None:
    """Firing while unarmed is a refusal, never a dismissal."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(['Int2 voices 05: "Old" -> "New"'])

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        await pilot.press("w")
        await pilot.pause()

        assert app.screen is screen
        assert results == []
        assert not screen.armed
        assert _status(screen) == "not armed — press a first"
        assert spy.calls == []


async def test_a_then_w_dismisses_true_and_sends_nothing() -> None:
    """Arming sends nothing either; firing only collects consent."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(['Int2 voices 05: "Old" -> "New"'])

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed
        assert _status(screen) == "armed — press w to write"
        assert spy.calls == []

        await pilot.press("w")
        await pilot.pause()

        assert results == [True]
        assert app.screen is not screen
        assert spy.calls == []


@pytest.mark.parametrize("stray", ["x", "enter"])
async def test_stray_key_after_arming_disarms(stray: str) -> None:
    """A stray key spends the arm: the following ``w`` must not fire."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(['Int2 voices 05: "Old" -> "New"'])

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed

        await pilot.press(stray)
        await pilot.pause()
        assert not screen.armed
        assert app.screen is screen

        await pilot.press("w")
        await pilot.pause()
        assert app.screen is screen
        assert results == []
        assert _status(screen) == "not armed — press a first"
        assert spy.calls == []


@pytest.mark.parametrize("key", ["q", "escape"])
async def test_q_and_escape_each_dismiss_false(key: str) -> None:
    """Both cancel keys refuse consent."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(['Int2 voices 05: "Old" -> "New"'])

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        await pilot.press(key)
        await pilot.pause()

        assert results == [False]
        assert app.screen is not screen
        assert spy.calls == []


async def test_a_200_line_list_renders_and_the_last_line_is_reachable() -> None:
    """A long dependency list overflows into the scroll region, not out."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    lines = [f"line {index:03d}" for index in range(200)]
    screen = ImportFenceScreen(lines)

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        widgets = _line_widgets(screen)
        assert [_text(widget) for widget in widgets] == lines

        scroll = screen.query_one("#import-fence-scroll", VerticalScroll)
        assert scroll.max_scroll_y > 0

        await pilot.press("end")
        await pilot.pause()

        assert scroll.scroll_y == scroll.max_scroll_y
        last = widgets[-1]
        assert _text(last) == "line 199"
        # The last line now sits inside the scroll region's viewport.
        assert last.region.y >= scroll.region.y
        assert last.region.bottom <= scroll.region.bottom


async def test_a_line_containing_bracket_markup_is_displayed_literally() -> None:
    """A name like ``[b]`` is text, not a style instruction."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    line = 'Int2 voices 05: "[b]Old[/b]" -> "[b]New"'
    screen = ImportFenceScreen([line])

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        (widget,) = _line_widgets(screen)
        assert _text(widget) == line
        assert str(widget.visual) == line


async def test_named_flags_style_only_the_flagged_lines_red() -> None:
    """Only the line replacing a named program is styled."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        [
            'Int2 voices 05: "Old Name" -> "New Name"',
            'Int2 voices 06: "(free)" -> "Other Name"',
        ],
        named=[True, False],
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        first, second = _line_widgets(screen)
        assert "red" in _style_signature(first)
        assert "red" not in _style_signature(second)
        assert _style_signature(first) != _style_signature(second)
        assert first.has_class("named")
        assert not second.has_class("named")
        assert _text(first) == 'Int2 voices 05: "Old Name" -> "New Name"'
        assert _text(second) == 'Int2 voices 06: "(free)" -> "Other Name"'


async def test_without_named_flags_no_line_is_styled() -> None:
    """The default ``named=None`` styles nothing."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        [
            'Int2 voices 05: "Old Name" -> "New Name"',
            'Int2 voices 06: "Other Old" -> "Other New"',
        ]
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        for widget in _line_widgets(screen):
            assert _style_signature(widget) == ""
            assert not widget.has_class("named")


def test_fence_entry_defaults_and_is_frozen() -> None:
    """A minimal entry is a selected, unnamed destination; it cannot mutate."""
    entry = FenceEntry("I2-05", old="Old Name", new="New Name")
    assert entry.label == "I2-05"
    assert entry.old == "Old Name"
    assert entry.new == "New Name"
    assert entry.role == "selected"
    assert not entry.named
    with pytest.raises(FrozenInstanceError):
        entry.label = "I2-06"  # type: ignore[misc]

    sections = FenceSections(
        entries=[entry],
        identical=[FenceEntry("I2-07", old="Same", new="Same")],
        notes=["a note"],
        backup_hint="the backup is taken first.",
    )
    assert sections.entries == (entry,)
    assert sections.notes == ("a note",)
    assert sections.backup_hint == "the backup is taken first."


async def test_entries_render_counts_and_red_styling() -> None:
    """Structured entries render the counts, the loss warning and each line."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[
            FenceEntry(
                "I2-05", old="Old Name", new="New Name", role="selected", named=True
            ),
            FenceEntry("I2-06", old="", new="Other Name"),
            FenceEntry(
                "I3-01", old="Dep Old", new="Dep New", role="dependency", named=False
            ),
        ],
        title="Write to Int2 voices",
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        assert str(screen.query_one("#import-fence-title", Static).content) == (
            "Write to Int2 voices"
        )
        joined = _joined_text(screen)
        assert "3 record(s) will be written" in joined
        assert "1 of 3 hold a program that will be lost" in joined

        lost_widget = screen.query_one("#import-fence-lost", Static)
        lost_signature = _style_signature(lost_widget)
        assert "red" in lost_signature
        assert "bold" in lost_signature

        lines = _line_widgets(screen)
        assert [_text(widget) for widget in lines] == [
            'I2-05: "Old Name" -> "New Name"',
            'I2-06: "unknown" -> "Other Name"',
            'I3-01: "Dep Old" -> "Dep New" (dependency)',
        ]
        assert "red" in _style_signature(lines[0])
        assert lines[0].has_class("named")
        assert "red" not in _style_signature(lines[1])
        assert not lines[1].has_class("named")
        assert not lines[2].has_class("named")

        # The unarmed hint is pinned below (outside) the scroll area.
        assert _hint_text(screen) == (
            "press a to arm, then w to write · ↑↓ scroll · esc/q cancel"
        )
        scroll = screen.query_one("#import-fence-scroll", VerticalScroll)
        hint = screen.query_one("#import-fence-hint", Static)
        assert len(scroll.query("#import-fence-hint")) == 0
        assert hint.region.y >= scroll.region.bottom
        assert spy.calls == []


async def test_entries_with_no_lost_program_is_dim() -> None:
    """With nothing named to lose, the loss line is dim, not red."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[
            FenceEntry("I2-05", old="", new="New Name"),
            FenceEntry("I2-06", old="INIT VCE", new="Other Name"),
        ]
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        lost_widget = screen.query_one("#import-fence-lost", Static)
        assert str(lost_widget.content) == "0 of 2 hold a program that will be lost"
        signature = _style_signature(lost_widget)
        assert "dim" in signature
        assert "red" not in signature


async def test_entries_identical_notes_and_backup_hint_render() -> None:
    """Identical entries are listed as skipped and never counted as written."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[
            FenceEntry("I2-05", old="Old", new="New", named=True),
            FenceEntry("I2-06", old="", new="Other"),
        ],
        identical=[
            FenceEntry("I2-07", old="Same", new="Same"),
            FenceEntry("I2-08", old="Also Same", new="Also Same", role="dependency"),
        ],
        notes=["Sample note: 1 sample.", "Panel note."],
        backup_hint="the whole-bank backup is taken first",
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        joined = _joined_text(screen)
        assert "2 record(s) will be written" in joined
        assert len(_line_widgets(screen)) == 2
        assert "2 identical, skipped" in joined
        header = screen.query_one("#import-fence-identical", Static)
        assert "dim" in _style_signature(header)
        identical_texts = [
            str(widget.content)
            for widget in screen.query(".import-fence-identical-line")
            if isinstance(widget, Static)
        ]
        assert identical_texts == ["I2-07", "I2-08 (dependency)"]
        assert "Sample note: 1 sample." in joined
        assert "Panel note." in joined
        assert "the whole-bank backup is taken first" in joined

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed
        assert (
            "Armed: w writes exactly I2-05, I2-06; "
            "the whole-bank backup is taken first." in _joined_text(screen)
        )
        assert _hint_text(screen) == (
            "ARMED — w writes 2 record(s); any other key disarms · esc/q cancel"
        )


async def test_sections_kwarg_renders_entries() -> None:
    """A bundled FenceSections is equivalent to the individual kwargs."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        sections=FenceSections(
            entries=[FenceEntry("I2-05", old="Old", new="New", named=True)],
            notes=["Bundled note."],
        )
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        assert [_text(widget) for widget in _line_widgets(screen)] == [
            'I2-05: "Old" -> "New"'
        ]
        assert "1 record(s) will be written" in _joined_text(screen)
        assert "Bundled note." in _joined_text(screen)


async def test_scrolling_while_armed_keeps_arm_and_w_then_fires() -> None:
    """Scroll keys read the list without spending the arm; ``w`` still fires."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[
            FenceEntry(f"I2-{index:02d}", old=f"Old{index}", new=f"New{index}")
            for index in range(12)
        ]
    )

    async with app.run_test(size=(100, 18)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed
        labels = ", ".join(f"I2-{index:02d}" for index in range(12))
        assert f"Armed: w writes exactly {labels}; the backup is taken first." in (
            _joined_text(screen)
        )

        for key in ("down", "pagedown", "end", "home", "up", "pageup"):
            await pilot.press(key)
            await pilot.pause()
            assert screen.armed, key
            assert _hint_text(screen).startswith("ARMED")

        await pilot.press("w")
        await pilot.pause()
        assert results == [True]
        assert app.screen is not screen
        assert spy.calls == []


async def test_stray_key_and_second_a_disarm_entries() -> None:
    """A stray key (and a second ``a``) spends the arm in structured form."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[FenceEntry("I2-05", old="Old", new="New")]
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed

        await pilot.press("x")
        await pilot.pause()
        assert not screen.armed
        assert "Armed: w writes" not in _joined_text(screen)
        assert _hint_text(screen) == (
            "press a to arm, then w to write · ↑↓ scroll · esc/q cancel"
        )

        await pilot.press("w")
        await pilot.pause()
        assert app.screen is screen
        assert results == []
        assert _status(screen) == "not armed — press a first"

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed
        await pilot.press("a")
        await pilot.pause()
        assert not screen.armed
        assert app.screen is screen
        assert spy.calls == []


async def test_legacy_scroll_does_not_disarm_and_hint_updates() -> None:
    """The legacy constructor gets the same scroll-safe, pinned-hint fence."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        [
            'Int2 voices 05: "Old" -> "New"',
            'Int2 voices 06: "Other Old" -> "Other New"',
            'Int2 voices 07: "Third Old" -> "Third New"',
        ]
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        scroll = screen.query_one("#import-fence-scroll", VerticalScroll)
        hint = screen.query_one("#import-fence-hint", Static)
        assert hint.region.y >= scroll.region.bottom

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed
        assert _hint_text(screen) == (
            "ARMED — w writes 3 record(s); any other key disarms · esc/q cancel"
        )

        await pilot.press("down")
        await pilot.pause()
        assert screen.armed

        await pilot.press("w")
        await pilot.pause()
        assert results == [True]


async def test_200_entry_list_scrolls_with_hint_still_visible() -> None:
    """A long structured list scrolls to the end; the hint never scrolls away."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[
            FenceEntry(f"E{index:03d}", old=f"Old{index}", new=f"New{index}")
            for index in range(200)
        ]
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        widgets = _line_widgets(screen)
        assert len(widgets) == 200
        scroll = screen.query_one("#import-fence-scroll", VerticalScroll)
        assert scroll.max_scroll_y > 0

        await pilot.press("a")
        await pilot.pause()
        assert screen.armed

        await pilot.press("end")
        await pilot.pause()
        assert screen.armed
        assert scroll.scroll_y == scroll.max_scroll_y
        last = widgets[-1]
        assert _text(last) == 'E199: "Old199" -> "New199"'
        assert last.region.y >= scroll.region.y
        assert last.region.bottom <= scroll.region.bottom

        hint = screen.query_one("#import-fence-hint", Static)
        assert _hint_text(screen) == (
            "ARMED — w writes 200 record(s); any other key disarms · esc/q cancel"
        )
        assert hint.region.y >= scroll.region.bottom
        assert hint.region.bottom <= app.screen.region.bottom
        assert spy.calls == []


async def test_entry_markup_names_render_literally() -> None:
    """Names like ``[b]x[/b]`` in entries are text, not a style instruction."""
    spy = _SpyDevice()
    app = _Host(spy)
    results: list[bool | None] = []
    screen = ImportFenceScreen(
        entries=[
            FenceEntry(
                "I2-05", old="[b]Old[/b]", new="[b]x[/b]", named=True
            )
        ]
    )

    async with app.run_test(size=(100, 32)) as pilot:
        await app.push_screen(screen, results.append)
        await pilot.pause()

        (widget,) = _line_widgets(screen)
        expected = 'I2-05: "[b]Old[/b]" -> "[b]x[/b]"'
        assert _text(widget) == expected
        assert str(widget.visual) == expected
