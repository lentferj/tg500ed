# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Alias for the library send / preview / audition screen."""

from __future__ import annotations

from tg500ed.screens.library_send import *  # noqa: F403
from tg500ed.screens.library_send import LibrarySendScreen, _literal

LibraryAuditionScreen = LibrarySendScreen  # type: ignore[misc]
LibraryAudition = LibrarySendScreen  # type: ignore[misc]

__all__ = ["LibraryAudition", "LibraryAuditionScreen", "LibrarySendScreen", "_literal"]
