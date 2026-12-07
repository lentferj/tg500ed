# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""What the Yamaha TG500 calls things, declared once."""

from __future__ import annotations

from vinsynlib.terms import Terminology, register

__all__ = ["TERMS", "TERMS_DICT", "plural_for_kind"]

#: A small vocabulary table: singular, plural, short label.
TERMS_DICT: dict[str, dict[str, str]] = {
    "voice": {"singular": "voice", "plural": "voices", "short": "V"},
    "performance": {"singular": "performance", "plural": "performances", "short": "P"},
    "multi": {"singular": "multi", "plural": "multis", "short": "M"},
    "drum kit": {"singular": "drum kit", "plural": "drum kits", "short": "D"},
    "setup": {"singular": "setup", "plural": "setups", "short": "S"},
    "part": {"singular": "part", "plural": "parts", "short": "Pt"},
    "layer": {"singular": "layer", "plural": "layers", "short": "L"},
    "slot": {"singular": "slot", "plural": "slots", "short": "Sl"},
    "bank": {"singular": "bank", "plural": "banks", "short": "B"},
    "source": {"singular": "source", "plural": "sources", "short": "Src"},
    "search": {"singular": "search", "plural": "searches", "short": "Find"},
    "favourites": {"singular": "favourite", "plural": "favourites", "short": "Fav"},
    "rating": {"singular": "rating", "plural": "ratings", "short": "Rate"},
    "tags": {"singular": "tag", "plural": "tags", "short": "Tag"},
    "note": {"singular": "note", "plural": "notes", "short": "Note"},
    "library": {"singular": "library", "plural": "libraries", "short": "Lib"},
    "backup": {"singular": "backup", "plural": "backups", "short": "Bak"},
    "restore": {"singular": "restore", "plural": "restores", "short": "Rst"},
    "undo": {"singular": "undo", "plural": "undos", "short": "Undo"},
    "edit buffer": {
        "singular": "edit buffer",
        "plural": "edit buffers",
        "short": "Buf",
    },
}

TERMS = Terminology(
    app_name="tg500ed",
    sound="voice",
    container="bank",
    device="Yamaha TG500",
    own={
        "performance": "performance",
        "multi": "multi",
        "drum kit": "drum kit",
        "setup": "setup",
        "part": "part",
        "layer": "layer",
        "slot": "slot",
        "source": "source",
        "library": "library",
        "backup": "backup",
        "restore": "restore",
        "undo": "undo",
        "edit buffer": "edit buffer",
    },
)

register(TERMS)


def plural_for_kind(kind: str) -> str:
    """The Yamaha plural for a record kind: voice -> voices.

    The TG500 calls its rhythm record a ``drum kit``; the bank profile and
    the bulk records call the kind ``drum``.  Both resolve here, so a screen
    never shows a generic "programs" where the manual says voices,
    performances, multis, drum kits or setups.  An unknown kind falls back
    to the neutral plural.
    """
    key = "drum kit" if kind in {"drum", "drum kit"} else str(kind)
    entry = TERMS_DICT.get(key)
    return entry["plural"] if entry else "records"
