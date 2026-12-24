# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Edges of the shared help: exports, no copy, contextual windows, holders."""

from __future__ import annotations

import inspect

import pytest

from tg500ed import app as app_module
from tg500ed.app import Tg500edApp
from tg500ed.screens import help as help_module
from tg500ed.screens.help import HelpScreen, format_help
from vinsynlib.ui import help as shared_help


def test_no_copy_of_the_window_or_the_grid() -> None:
    assert "class HelpModal" not in inspect.getsource(app_module)
    assert "help_table" not in inspect.getsource(app_module)
    assert "def help_table" not in inspect.getsource(help_module)
    assert "help_table" not in help_module.__all__
    assert "DEMO_FOOTER" in help_module.__all__
    assert not hasattr(app_module, "_LEGEND_CAP")


def test_custom_sections_keep_the_footer_and_the_shared_long_key_rule() -> None:
    sections = (("t", (("a-very-long-key-name", "does a thing"),)),)
    text = format_help(sections)
    assert text == "t\n  a-very-long-key-name\n                does a thing\n\n" + (
        "Demo mode never opens a MIDI port.\n"
    )


def test_the_help_holder_for_the_demo_stays() -> None:
    holder = HelpScreen()
    assert holder.rows()
    assert "Demo mode never opens a MIDI port." in holder.text


@pytest.mark.asyncio
async def test_question_mark_twice_closes_and_never_stacks() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        assert isinstance(app.screen, shared_help.HelpModal)
        app.action_help()
        await pilot.pause()
        assert sum(isinstance(s, shared_help.HelpModal) for s in app.screen_stack) == 1
        await pilot.press("?")
        await pilot.pause()
        assert not isinstance(app.screen, shared_help.HelpModal)
