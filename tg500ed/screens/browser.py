# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""The two-pane browser screen."""

from __future__ import annotations

from typing import Any


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


class BrowserScreen:
    """Lightweight holder for browser pane state, used by tests and screens."""

    def __init__(self, banks: list[Any] | None = None) -> None:
        self.banks = list(banks) if banks is not None else []
        self.current_bank_index = 0
        self.search_query = ""

    @property
    def current_bank(self) -> Any:
        if not self.banks:
            return None
        return self.banks[self.current_bank_index]
