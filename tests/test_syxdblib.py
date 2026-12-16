# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""TG500 adapters for the shared sysex library (capture, note, autoplay)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from tg500 import dumps, syxdb
from tg500ed.demo import DemoDevice
from tg500ed.syxdblib import Tg500CaptureSource, autoplay_reader, row_note
from vinsynlib.favorites import Favorites


@dataclass
class _Slot:
    name: str


@dataclass
class _Bank:
    name: str
    kind: str
    key: str
    slots: list[_Slot] = field(default_factory=list)


class _App:
    """The smallest application surface the capture source reads."""

    def __init__(self, bank: _Bank, *, device: DemoDevice | None = None) -> None:
        self.banks = [bank]
        self.current_bank_index = 0
        self.device = device or DemoDevice()
        self.favourites = Favorites(":memory:", app_name="tg500ed")
        self.profile_obj = None
        self._target_slot = 0

    def _favourite_bank_id(self, bank: _Bank) -> str:
        return bank.key

    def _current_favourite_target(self) -> tuple[_Bank, _Slot, str, int]:
        bank = self.banks[self.current_bank_index]
        return bank, bank.slots[self._target_slot], bank.key, self._target_slot


def _bank() -> _Bank:
    return _Bank(
        name="Int1 voices",
        kind="voice",
        key="int1-voices",
        slots=[_Slot("Alpha"), _Slot("Beta"), _Slot("Gamma")],
    )


def test_capture_copies_favourite_annotations() -> None:
    bank = _bank()
    app = _App(bank)
    app._target_slot = 2
    app.favourites.set_rating(bank.key, 2, 4)
    app.favourites.set_tags(bank.key, 2, "bright, bass")
    app.favourites.set_note(bank.key, 2, "evening set")

    source = Tg500CaptureSource(app)
    items = source.items()

    assert len(items) == 1
    item = items[0]
    assert item.slot == 2
    assert item.name == "Gamma"
    assert item.kind == "voice"
    assert item.favourite is True
    assert item.rating == 4
    assert item.tags == "bright, bass"
    assert item.note == "evening set"
    assert source.failures == []


def test_capture_without_a_favourite_keeps_defaults() -> None:
    bank = _bank()
    app = _App(bank)
    app._target_slot = 1

    item = Tg500CaptureSource(app).items()[0]

    assert item.favourite is False
    assert item.rating == 0
    assert item.tags == ""
    assert item.note == ""


def test_capture_label_names_the_bank() -> None:
    app = _App(_bank())
    assert Tg500CaptureSource(app).label() == "Int1 voices"


def test_row_note_for_a_stored_record_and_raw_bytes() -> None:
    data = bytearray((index * 7 + 3) & 0x7F for index in range(206))
    data[dumps.NAME_SLICE] = dumps.encode_name("Alpha")
    raw = bytes(data)
    sound = syxdb.library_sound_digest(raw, dumps.VOICE)
    full = syxdb.full_digest(raw)
    expected = f"sound {sound[:16]} · full {full[:16]}"

    assert row_note(raw) == expected

    with __import__("tempfile").TemporaryDirectory() as td:
        lib = syxdb.SyxLibrary(str(Path(td) / "lib.db"))
        try:
            lib.insert_record(raw, kind=dumps.VOICE, name="Alpha")
            record = lib.list_records()[0]
            assert row_note(record) == expected
        finally:
            lib.close()


def test_row_note_unknown_width_is_empty() -> None:
    assert row_note(b"\x00" * 13) == ""


def test_autoplay_reader_reads_the_persisted_toggle(tmp_path: Path) -> None:
    assert autoplay_reader(None)() is False

    config_path = str(tmp_path / "config.toml")
    from tg500 import config

    config.settings().save_ui_state("library.autoplay", True, config_path)
    assert autoplay_reader(config_path)() is True
