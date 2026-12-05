"""The preset-name sidecar is profile-scoped and lenient."""

from __future__ import annotations

from pathlib import Path

from tg500 import presetnames


def test_round_trip_per_profile(tmp_path: Path) -> None:
    path = str(tmp_path / "preset-names.json")
    presetnames.save("tg500", {"pre1-voices:000": "AP Grand"}, path)
    presetnames.save("sy85", {"pre1-voices:000": "Other"}, path)
    assert presetnames.load("tg500", path) == {"pre1-voices:000": "AP Grand"}
    assert presetnames.load("sy85", path) == {"pre1-voices:000": "Other"}


def test_save_merges(tmp_path: Path) -> None:
    path = str(tmp_path / "preset-names.json")
    presetnames.save("tg500", {"pre1-voices:000": "AP Grand"}, path)
    presetnames.save("tg500", {"pre1-voices:001": "AP Chors"}, path)
    names = presetnames.load("tg500", path)
    assert names["pre1-voices:000"] == "AP Grand"
    assert names["pre1-voices:001"] == "AP Chors"


def test_missing_or_damaged_file_is_empty(tmp_path: Path) -> None:
    assert presetnames.load("tg500", str(tmp_path / "absent.json")) == {}
    damaged = tmp_path / "damaged.json"
    damaged.write_text("{not json", encoding="utf-8")
    assert presetnames.load("tg500", str(damaged)) == {}
