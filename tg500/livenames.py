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

"""Names read off the unit, kept between runs.

The generated catalog says what a backup or a scan held when it was made;
the live layer says what the unit answers now. They are kept apart all the
way to the screen, and the live layer is cached in a sidecar so a restart
shows the unit's names before it has asked the unit anything.

The format, the lenient reader and the write-then-rename save are
:mod:`vinsynlib.livenames`'s. This module adds the per-project default path
(beside the generated catalog), the kindless key grammar the TG500 banks use,
and :func:`names_from_catalog` for flattening a catalog's live layer back
into the mapping the shared writer wants.

A missing sidecar is normal; a damaged one is a warning, not a crash. Names
are a convenience, and refusing to open the browser over a cache the unit
can rebuild would be the wrong trade.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from tg500 import banks, catalog, dumps
from vinsynlib import livenames as _livenames
from vinsynlib.catalog import split_key
from vinsynlib.livenames import FILE_NAME, key

__all__ = [
    "FILE_NAME",
    "apply_to",
    "default_path",
    "key",
    "load",
    "names_from_catalog",
    "path_for",
    "save",
]


def path_for(catalog_path: str | None = None) -> str:
    """The sidecar beside ``catalog_path``, or beside the built-in catalog.

    Live names are one unit's current contents, read against a particular
    catalog's bank layout, so the two files travel together: point the
    browser at another catalog and it should read that catalog's names.
    """
    return os.path.join(
        os.path.dirname(os.path.abspath(catalog_path or catalog.DEFAULT_PATH)),
        FILE_NAME,
    )


def default_path() -> str:
    """Where the hardware-read names live, beside the generated catalog."""
    return path_for()


def load(path: str | None = None) -> dict[str, str]:
    """Previously-read names, keyed ``"BANK:NNN"``. Empty if there are none."""
    return _livenames.load(path or default_path())


def save(names: Mapping[str, str], path: str | None = None) -> None:
    """Write ``names`` into the sidecar. Best effort -- a cache is not required.

    The shared writer merges rather than replaces, so a bank saved later
    does not drop one saved earlier, and writes through a temporary plus
    :func:`os.replace` so a crash leaves the previous file intact.
    """
    _livenames.save(path or default_path(), dict(names))


def apply_to(target: catalog.Catalog, path: str | None = None) -> int:
    """Lay the stored names over ``target``. Returns how many were applied.

    A TG500 bank id already fixes its kind, so a middle kind component in a
    stored key is read and ignored. That makes the old kindless shape and
    the family's ``BANK:KIND:NNN`` shape land on the same slot. A key that
    does not parse is skipped rather than guessed at: a name attached to the
    wrong slot is worse than a missing one, because it is a plausible wrong
    answer.
    """
    applied = 0
    for stored, name in load(path).items():
        try:
            bank_id, _kind, number = split_key(stored)
        except ValueError:
            continue
        target.set_live_name(bank_id, number, name)
        applied += 1
    return applied


def names_from_catalog(
    source: catalog.Catalog,
    profile: banks.Profile = banks.TG500,
) -> dict[str, str]:
    """Flatten ``source``'s live layer into the mapping :func:`save` wants.

    The shared catalog keeps its live layer private, so the known bank and
    slot ids are walked instead. That is the same surface the browser uses,
    and it deliberately ignores the setup: it has no name row. A slot with
    no live name is left out rather than written as an empty string.
    """
    names: dict[str, str] = {}
    for bank in profile.banks:
        if not bank.present or bank.kind == dumps.SETUP:
            continue
        for index in range(bank.count):
            live = source.live_name(bank.key, index)
            if live is not None:
                names[key(bank.key, index)] = live
    return names
