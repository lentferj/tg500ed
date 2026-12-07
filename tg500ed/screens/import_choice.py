# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""The import flow's choice dialog: Esc and q both step back.

``vinsynlib``'s shared :class:`ChoiceScreen` binds only ``escape`` to cancel;
in the import flow ``q`` must not fall through to the app's quit binding, and
both keys mean "go back to the previous step", not "abandon the import".
"""

from __future__ import annotations

from typing import ClassVar

from textual.binding import Binding, BindingType

from vinsynlib.ui.modals import ChoiceScreen

__all__ = ["ImportChoiceScreen"]


class ImportChoiceScreen(ChoiceScreen):
    """A choice list whose ``q`` behaves like ``escape``."""

    BINDINGS: ClassVar[list[BindingType]] = [
        *ChoiceScreen.BINDINGS,
        Binding("q", "cancel", "Back"),
    ]
