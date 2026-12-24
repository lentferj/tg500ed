# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""vinsynlib 0.7.0: the help window and its text layout are the shared ones."""

from __future__ import annotations

import pytest

from tg500ed import app as app_module
from tg500ed.app import Tg500edApp
from tg500ed.screens import help as help_module
from tg500ed.screens.help import DEMO_FOOTER, HELP_SECTIONS, format_help
from vinsynlib.ui import help as shared_help


def test_the_window_is_the_shared_help_modal() -> None:
    assert app_module.HelpModal is shared_help.HelpModal
    assert "HelpModal" in app_module.__all__


def test_format_help_is_the_shared_layout_with_the_demo_footer() -> None:
    assert DEMO_FOOTER == "Demo mode never opens a MIDI port."
    assert format_help() == shared_help.render_help(HELP_SECTIONS, footer=DEMO_FOOTER)
    assert format_help(width=60) == shared_help.render_help(
        HELP_SECTIONS, footer=DEMO_FOOTER, width=60
    )
    assert format_help().endswith("\n\nDemo mode never opens a MIDI port.\n")


def test_the_rich_grid_is_gone() -> None:
    assert not hasattr(help_module, "help_table")


@pytest.mark.asyncio
async def test_question_mark_opens_the_main_sections_with_the_footer() -> None:
    app = Tg500edApp(demo=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, shared_help.HelpModal)
        assert modal.sections is HELP_SECTIONS
        assert modal._footer == DEMO_FOOTER
