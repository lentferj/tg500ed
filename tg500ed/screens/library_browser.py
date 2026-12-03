# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Alias for the library browser screen."""

from __future__ import annotations

from tg500ed.screens.library import (
    LibraryScreen as LibraryBrowser,
)
from tg500ed.screens.library import (
    LibraryScreen as LibraryBrowserScreen,
)
from tg500ed.screens.library import (
    LibraryScreen as LibraryView,
)
from tg500ed.screens.library import (
    _literal,
)

__all__ = ["LibraryBrowser", "LibraryBrowserScreen", "LibraryView", "_literal"]
