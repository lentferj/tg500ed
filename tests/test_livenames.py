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

"""The live-names sidecar: what survives a restart, and what merges back.

Every file is an explicit temporary path and every name is invented. The
tests pin the project-side decisions -- the sidecar sits beside the catalog,
the key grammar is kindless, and only real bank slots are flattened back out
-- plus the shared layer's behaviours the browser relies on: a missing cache
is normal, a damaged one is survivable, and live names win over print without
erasing it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tg500 import catalog, livenames


def test_default_path_is_the_sidecar_beside_the_catalog() -> None:
    expected = Path(catalog.DEFAULT_PATH).with_name(livenames.FILE_NAME)

    assert Path(livenames.default_path()) == expected
    assert livenames.default_path() == livenames.path_for()


def test_path_for_follows_an_explicit_catalog(tmp_path: Path) -> None:
    custom = str(tmp_path / "elsewhere" / "catalog.json")

    assert livenames.path_for(custom) == str(
        tmp_path / "elsewhere" / livenames.FILE_NAME
    )


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    path = str(tmp_path / "live-names.json")
    names = {
        livenames.key("int1-voices", 0): "Invented A",
        livenames.key("multi", 15): "Invented M",
    }

    livenames.save(names, path)

    assert livenames.load(path) == names


def test_a_missing_cache_is_not_an_error(tmp_path: Path) -> None:
    assert livenames.load(str(tmp_path / "absent.json")) == {}


def test_saving_merges_banks_read_later(tmp_path: Path) -> None:
    path = str(tmp_path / "live-names.json")

    livenames.save({livenames.key("int1-voices", 0): "First"}, path)
    livenames.save({livenames.key("multi", 15): "Second"}, path)

    assert livenames.load(path) == {
        livenames.key("int1-voices", 0): "First",
        livenames.key("multi", 15): "Second",
    }


def test_the_newest_read_of_a_slot_wins(tmp_path: Path) -> None:
    path = str(tmp_path / "live-names.json")

    livenames.save({livenames.key("int1-voices", 0): "Old"}, path)
    livenames.save({livenames.key("int1-voices", 0): "New"}, path)

    assert livenames.load(path) == {livenames.key("int1-voices", 0): "New"}


def test_a_corrupt_cache_is_survivable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "live-names.json"
    path.write_text("{not json", encoding="utf-8")

    assert livenames.load(str(path)) == {}
    assert livenames.FILE_NAME in capsys.readouterr().err


def test_apply_to_overlays_live_names_without_erasing_print(
    tmp_path: Path,
) -> None:
    path = str(tmp_path / "live-names.json")
    target = catalog.Catalog([catalog.Entry("int1-voices", 0, "Printed")])
    livenames.save({livenames.key("int1-voices", 0): "Live"}, path)

    applied = livenames.apply_to(target, path)

    assert applied == 1
    assert target.display_name("int1-voices", 0) == "Live"
    assert target.name("int1-voices", 0) == "Printed"
    assert target.is_live("int1-voices", 0)
    assert target.differs("int1-voices", 0)


def test_apply_to_ignores_a_kind_component(tmp_path: Path) -> None:
    path = str(tmp_path / "live-names.json")
    target = catalog.empty()
    livenames.save({"int1-voices:voice:000": "Kinded"}, path)

    applied = livenames.apply_to(target, path)

    assert applied == 1
    assert target.live_name("int1-voices", 0) == "Kinded"


def test_apply_to_skips_keys_that_do_not_parse(tmp_path: Path) -> None:
    path = tmp_path / "live-names.json"
    path.write_text(
        json.dumps(
            {
                "int1-voices": "No Number",
                "int1-voices:x": "Not Digits",
                "int1-voices:000": "Fine",
            }
        ),
        encoding="utf-8",
    )
    target = catalog.empty()

    applied = livenames.apply_to(target, str(path))

    assert applied == 1
    assert target.display_name("int1-voices", 0) == "Fine"
    assert target.display_name("int1-voices", 1) == catalog.UNNAMED


def test_names_from_catalog_keeps_real_bank_slots_only() -> None:
    source = catalog.empty()
    source.set_live_name("int1-voices", 0, "Invented A")
    source.set_live_name("pre1-voices", 0, "Invented Rom")
    source.set_live_name("int2-drum", 0, "Invented Kit")
    source.set_live_name("multi", 15, "Invented M")
    source.set_live_name("setup", 0, "No Name Row")
    source.set_live_name("card1-voices", 0, "Absent Card")

    names = livenames.names_from_catalog(source)

    assert names == {
        livenames.key("int1-voices", 0): "Invented A",
        livenames.key("pre1-voices", 0): "Invented Rom",
        livenames.key("int2-drum", 0): "Invented Kit",
        livenames.key("multi", 15): "Invented M",
    }


def test_names_from_an_empty_catalog_is_empty() -> None:
    assert livenames.names_from_catalog(catalog.empty()) == {}


def test_a_saved_catalog_snapshot_reloads(tmp_path: Path) -> None:
    path = str(tmp_path / "live-names.json")
    source = catalog.empty()
    source.set_live_name("int1-voices", 0, "Invented A")
    source.set_live_name("multi", 15, "Invented M")

    livenames.save(livenames.names_from_catalog(source), path)
    target = catalog.empty()
    applied = livenames.apply_to(target, path)

    assert applied == 2
    assert target.display_name("int1-voices", 0) == "Invented A"
    assert target.display_name("multi", 15) == "Invented M"


def test_key_round_trips_through_the_shared_grammar() -> None:
    stored = livenames.key("int1-voices", 13)

    assert stored == "int1-voices:013"
    assert catalog.split_key(stored) == ("int1-voices", "", 13)
