# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Alias for the library browser screen."""

from __future__ import annotations

from tg500ed.screens.library import (
    LibraryScreen,
    _literal,
)

LibraryBrowser = LibraryScreen
LibraryBrowserScreen = LibraryScreen
LibraryView = LibraryScreen
LibraryPage = LibraryScreen
SyxLibraryBrowser = LibraryScreen
Library = LibraryScreen

__all__ = [
    "Library",
    "LibraryBrowser",
    "LibraryBrowserScreen",
    "LibraryPage",
    "LibraryScreen",
    "LibraryView",
    "SyxLibraryBrowser",
    "_literal",
]
