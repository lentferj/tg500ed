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
# WARRANTY; without even the implied warranty of MERCHANTABILITY OR FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Tests for library wave send integration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from tg500 import syxdb, wavedevice
from tg500ed import libraryassets, librarywavesend
from tg500ed.app import Tg500edApp
from tg500ed.screens.import_progress import ImportProgressScreen
from tg500ed.screens.library_send import Tg500LibrarySender
from tg500ed.syxdbui import AssetSetScreen


@dataclass
class Row:
    id: int
    kind: str
    record: bytes
    name: str = "Piano"
    slot: int = 0


def make_set() -> SimpleNamespace:
    """Create a fake wave set with one waveform and two samples."""
    sample_a = SimpleNamespace(
        digest="digest-a",
        number=4,
        frames=3,
        period_ns=22676,
        loop_start=0,
        loop_end=0,
        words=(10, 20, 30),
    )
    sample_b = SimpleNamespace(
        digest="digest-b",
        number=5,
        frames=4,
        period_ns=22676,
        loop_start=1,
        loop_end=3,
        words=(40, 50, 60, 70),
    )
    waveform = SimpleNamespace(
        number=2, name="ProPiano", samples=(4, 5), from_sample=4, to_sample=13
    )
    return SimpleNamespace(
        id=1,
        set_digest="set-digest-1-abcdef",
        source_container="Disk1",
        source_path="/path/to/Disk1.G01",
        waveforms=(waveform,),
        samples=(sample_a, sample_b),
        keymaps={
            4: SimpleNamespace(payload=b"K" * 24),
            5: SimpleNamespace(payload=b"M" * 24),
        },
    )


def test_panel_steps_ordering_and_advance() -> None:
    """panel_steps: first row target 0 -> no advance, later rows advance."""
    rows = [
        (0, "Wave0", 0, 3),  # extra=3, target_wave=0 -> no advance
        (1, "Wave1", 4, 7),  # extra=3, target_wave=1 -> advance
        (2, "Wave2", 8, 10),  # extra=2, target_wave=2 -> advance
    ]
    steps = librarywavesend.panel_steps(rows)

    assert len(steps) == 3
    # First row: no advance
    assert steps[0][0] == 0
    assert steps[0][1][:4] == ("exit", "exit", "exit", "enter")
    # No "plus" after "enter" because advance=False
    # Second row: advance
    assert steps[1][0] == 1
    assert steps[1][1][:5] == ("exit", "exit", "exit", "enter", "plus")
    # Third row: advance
    assert steps[2][0] == 2
    assert steps[2][1][:5] == ("exit", "exit", "exit", "enter", "plus")
    # Check extra count (to - from)
    # Wave0: extra=3 -> right + plus*3. The enable sequence has 2 plus.
    assert steps[0][1].count("plus") == 2 + 3
    assert "right" in steps[0][1]
    # Wave1: extra=3, advance=True -> 1 (advance) + 2 (enable) + 3 (extra) = 6 plus
    assert steps[1][1].count("plus") == 1 + 2 + 3
    assert "right" in steps[1][1]
    # Wave2: extra=2, advance=True -> 1 (advance) + 2 (enable) + 2 (extra) = 5 plus
    assert steps[2][1].count("plus") == 1 + 2 + 2
    assert "right" in steps[2][1]


def test_panel_steps_single_sample_no_right() -> None:
    """panel_steps: extra=0 (single sample) skips right/plus."""
    rows = [(0, "Wave0", 0, 0)]  # extra=0
    steps = librarywavesend.panel_steps(rows)
    assert steps[0][0] == 0
    assert "right" not in steps[0][1]
    # Enable sequence has 2 plus even for extra=0
    assert steps[0][1].count("plus") == 2


def test_panel_steps_non_contiguous_targets_advance_by_gap() -> None:
    """A reused block below a new one still reaches its waveform."""
    rows = [(2, "Old", 0, 1), (5, "New", 4, 6)]
    steps = librarywavesend.panel_steps(rows)
    # Start at W00: two pluses reach W02, then three more reach W05.
    assert steps[0][1][:6] == ("exit", "exit", "exit", "enter", "plus", "plus")
    assert steps[1][1][:7] == (
        "exit",
        "exit",
        "exit",
        "enter",
        "plus",
        "plus",
        "plus",
    )
    # Enable sequence (2) + advance gap + extra samples.
    assert steps[0][1].count("plus") == 2 + 2 + 1
    assert steps[1][1].count("plus") == 2 + 3 + 2


def test_panel_steps_ranges_starting_above_zero() -> None:
    """Valid ranges starting above zero produce correct steps."""
    # Waveforms at target 0 and 1, but slot ranges start at 10 and 20
    rows = [
        (0, "Wave0", 10, 12),  # extra=2
        (1, "Wave1", 20, 23),  # extra=3, advance=1
    ]
    steps = librarywavesend.panel_steps(rows)
    assert len(steps) == 2
    # Wave0: no advance, extra=2
    assert steps[0][0] == 0
    assert steps[0][1].count("plus") == 2 + 2
    assert "right" in steps[0][1]
    # Wave1: advance by 1, extra=3
    assert steps[1][0] == 1
    assert steps[1][1].count("plus") == 1 + 2 + 3
    assert "right" in steps[1][1]


def test_panel_rows_ranges_starting_above_zero() -> None:
    """panel_rows accepts valid ranges starting above zero."""
    # Create wave sets with target slots starting at 10
    wave_set = SimpleNamespace(
        id=1,
        set_digest="set-digest-1",
        waveforms=(
            SimpleNamespace(
                number=0, name="Wave0", samples=(4, 5), from_sample=4, to_sample=5
            ),
        ),
        samples=(
            SimpleNamespace(digest="digest-a", number=4, frames=3, words=(10, 20, 30)),
            SimpleNamespace(digest="digest-b", number=5, frames=3, words=(40, 50, 60)),
        ),
        keymaps={},
    )

    # Plan with target slots 10, 11
    from tg500 import sds, wavedevice

    class FakeSample:
        def __init__(self, digest: str, number: int):
            self.digest = digest
            self.number = number
            self.frames = 3
            self.words = (10, 20, 30)

        def to_sds(self) -> sds.SdsSample:
            return sds.SdsSample(
                header=sds.SampleHeader(
                    channel=0,
                    number=self.number,
                    bits=16,
                    period_ns=22676,
                    frames=3,
                    loop_start=0,
                    loop_end=0,
                    loop_type=sds.LOOP_OFF,
                ),
                words=self.words,
            )

    sample_a = FakeSample("digest-a", 4)
    sample_b = FakeSample("digest-b", 5)
    plan = wavedevice.PlannedWaveSend(
        samples=(
            wavedevice.PlannedWaveSample(
                sample=sample_a, target_slot=10, source_waves=(0,)
            ),
            wavedevice.PlannedWaveSample(
                sample=sample_b, target_slot=11, source_waves=(0,)
            ),
        ),
        keymaps=(),
        remaps={0: 0},
        panel=(),
        base=0,
        set_digests=(),
    )

    rows = librarywavesend.panel_rows([wave_set], plan)
    assert rows == ((0, "Wave0", 10, 11),)

    # Verify panel_steps works with these rows
    steps = librarywavesend.panel_steps(list(rows))
    assert steps[0][0] == 0
    assert steps[0][1].count("plus") == 2 + 1  # enable(2) + extra(1)


def test_panel_steps_refuses_out_of_order_rows() -> None:
    """A decreasing target would drive the panel backwards."""
    with pytest.raises(wavedevice.WaveDeviceError):
        librarywavesend.panel_steps([(3, "A", 0, 0), (1, "B", 1, 1)])


def test_asset_summary_with_fake_store_and_record() -> None:
    """asset_summary returns detailed lines including set digest and waveforms."""
    store = SimpleNamespace()
    record = SimpleNamespace(id=1)

    # Patch _linked_set to return our fake set
    original_linked_set = libraryassets._linked_set

    def fake_linked_set(store_arg: Any, record_arg: Any) -> Any:
        if store_arg is store and record_arg is record:
            return make_set()
        return original_linked_set(store_arg, record_arg)

    try:
        libraryassets._linked_set = fake_linked_set  # type: ignore[assignment]
        lines = libraryassets.asset_summary(cast(Any, store), record)
    finally:
        libraryassets._linked_set = original_linked_set

    assert len(lines) >= 4
    assert lines[0].startswith("set set-digest-1")
    assert "Disk1" in lines[0]
    assert "/path/to/Disk1.G01" in lines[0]
    assert "samples 2" in lines[1]
    assert "keymaps 2" in lines[1]
    assert "waveforms 1" in lines[1]
    assert 'W02 "ProPiano" samples 04-13' in lines[2]
    assert "sample 004" in lines[3]
    assert "3 frames" in lines[3]
    assert "22676 ns" in lines[3]
    assert "loop 0-0" in lines[3]
    assert "sample 005" in lines[4]
    assert "4 frames" in lines[4]
    assert "loop 1-3" in lines[4]


def test_asset_summary_empty_when_no_store() -> None:
    """asset_summary returns [] when store is None."""
    assert libraryassets.asset_summary(None, SimpleNamespace()) == []


def test_asset_summary_empty_when_no_linked_set() -> None:
    """asset_summary returns [] when no linked set."""
    store = SimpleNamespace()
    record = SimpleNamespace(id=999)

    original_linked_set = libraryassets._linked_set

    def fake_linked_set(store_arg: Any, record_arg: Any) -> Any:
        return None

    try:
        libraryassets._linked_set = fake_linked_set  # type: ignore[assignment]
        assert libraryassets.asset_summary(cast(Any, store), record) == []
    finally:
        libraryassets._linked_set = original_linked_set


def test_asset_summary_caps_sample_lines_at_16() -> None:
    """asset_summary caps sample lines at 16 with '+N more'."""
    store = SimpleNamespace()
    record = SimpleNamespace(id=1)

    # Create a set with 20 samples
    samples = []
    for i in range(20):
        samples.append(
            SimpleNamespace(
                number=i,
                frames=4,
                period_ns=22676,
                loop_start=0,
                loop_end=4,
                words=(1, 2, 3, 4),
            )
        )
    fake_set = SimpleNamespace(
        id=1,
        set_digest="set-digest-" + "x" * 20,
        source_container="Disk",
        source_path="/path/Disk.G01",
        waveforms=(
            SimpleNamespace(
                number=0,
                name="Wave",
                samples=tuple(range(20)),
                from_sample=0,
                to_sample=19,
            ),
        ),
        samples=tuple(samples),
        keymaps={},
    )

    original_linked_set = libraryassets._linked_set

    def fake_linked_set(store_arg: Any, record_arg: Any) -> Any:
        return fake_set

    try:
        libraryassets._linked_set = fake_linked_set  # type: ignore[assignment]
        lines = libraryassets.asset_summary(cast(Any, store), record)
    finally:
        libraryassets._linked_set = original_linked_set

    # Should have: set line, counts line, 1 waveform line,
    # 16 sample lines, 1 "... +4 more"
    sample_lines = [line for line in lines if line.startswith("sample ")]
    assert len(sample_lines) == 16
    assert any("+4 more" in line for line in lines)


def test_start_library_wave_send_returns_false_when_no_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """start_library_wave_send returns False when store has no sets."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    # Monkeypatch asset_store_for to return a store with no sets
    class EmptyStore:
        def sets_for_records(self, ids: list[int]) -> list:
            return []

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "tg500ed.librarywavesend.asset_store_for", lambda _app: EmptyStore()
    )

    result = app.start_library_wave_send([Row(1, "voice", b"x")])
    assert result is False


@pytest.mark.asyncio
async def test_start_library_wave_send_refuses_when_import_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """start_library_wave_send returns True and refuses when _import_running is True."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    class StoreWithSets:
        def sets_for_records(self, ids: list[int]) -> list:
            return [SimpleNamespace()]

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "tg500ed.librarywavesend.asset_store_for", lambda _app: StoreWithSets()
    )
    monkeypatch.setattr(
        "tg500ed.librarywavesend.resolve_record_ids", lambda _app, _rows, **_kw: [1]
    )

    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_running = True
        result = app.start_library_wave_send([Row(1, "voice", b"x")])
        assert result is True
        assert "refused" in app._status_text.lower()


@pytest.mark.asyncio
async def test_library_wave_done_sets_pending_ranges_and_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_library_wave_done sets panel ranges, assignment pending, status."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    async with app.run_test() as pilot:
        await pilot.pause()

        # Mock the plan and result
        plan = SimpleNamespace(
            base=0,
            panel=(
                (0, "ProPiano", 0, 9),
                (1, "E.Piano", 10, 15),
            ),
        )
        result = SimpleNamespace(
            plan=plan,
            sent_samples=3,
            reused_samples=1,
            panel=((0, "ProPiano", 0, 9), (1, "E.Piano", 10, 15)),
        )

        # Monkeypatch _offer_panel_assignment to record the call
        offer_called = {"called": False}

        def mock_offer(**kwargs: Any) -> None:
            offer_called["called"] = True

        monkeypatch.setattr(app, "_offer_panel_assignment", mock_offer)

        # Call _library_wave_done directly
        app._library_wave_done(result)

        assert app._pending_panel_ranges == (
            (0, "ProPiano", 0, 9),
            (1, "E.Piano", 10, 15),
        )
        assert app._pending_panel_base == 0
        assert app._pending_panel_waves == (0, 1)
        assert app._panel_assignment_pending is True
        assert app._library_wave_running is False
        assert "samples sent 3" in app._status_text
        assert "reused 1" in app._status_text
        assert offer_called["called"] is True


@pytest.mark.asyncio
async def test_library_wave_done_with_no_panel_does_not_offer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_library_wave_done with empty panel does not call _offer_panel_assignment."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    async with app.run_test() as pilot:
        await pilot.pause()

        plan = SimpleNamespace(base=0, panel=())
        result = SimpleNamespace(
            plan=plan,
            sent_samples=0,
            reused_samples=0,
            panel=(),
        )

        offer_called = {"called": False}

        def mock_offer(**kwargs: Any) -> None:
            offer_called["called"] = True

        monkeypatch.setattr(app, "_offer_panel_assignment", mock_offer)

        app._library_wave_done(result)

        assert app._panel_assignment_pending is False
        assert offer_called["called"] is False


def test_send_planned_routes_to_app_start_library_wave_send_when_sets_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """send_planned routes to app.start_library_wave_send when sets exist."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    # Mock gate as armed
    app.gate = SimpleNamespace(armed=True)

    row = Row(1, "voice", b"x")
    bank = SimpleNamespace(rows=[row])

    # Track calls
    calls = {"start_wave_send": False, "write_rows": False}

    def mock_start_wave_send(
        _rows_arg: list[Any], *, ids: list[int] | None = None
    ) -> bool:
        calls["start_wave_send"] = True
        return True

    def mock_write_rows(*_args: Any, **_kwargs: Any) -> None:
        calls["write_rows"] = True

    monkeypatch.setattr(app, "start_library_wave_send", mock_start_wave_send)
    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", mock_write_rows)

    # Monkeypatch asset_store_for and resolve_record_ids
    class StoreWithSets:
        def sets_for_records(self, ids: list[int]) -> list:
            return [SimpleNamespace()]

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "tg500ed.librarywavesend.asset_store_for", lambda _app: StoreWithSets()
    )
    monkeypatch.setattr(
        "tg500ed.librarywavesend.resolve_record_ids", lambda _app, _rows, **_kw: [1]
    )
    monkeypatch.setattr("tg500ed.screens.library_send._gate_refusal", lambda _app: None)

    sender = Tg500LibrarySender(app)
    sender.send_planned(bank)

    assert calls["start_wave_send"] is True
    assert calls["write_rows"] is False


def test_Tg500LibrarySender_send_planned_calls_write_rows_when_no_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tg500LibrarySender.send_planned calls _write_rows when no sets exist."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    app.gate = SimpleNamespace(armed=True)

    row = Row(1, "voice", b"x")
    bank = SimpleNamespace(rows=[row])

    calls = {"write_rows": False}

    def mock_write_rows(*_args: Any, **_kwargs: Any) -> dict:
        calls["write_rows"] = True
        return {}

    monkeypatch.setattr("tg500ed.screens.library_send._write_rows", mock_write_rows)

    class EmptyStore:
        def sets_for_records(self, ids: list[int]) -> list:
            return []

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "tg500ed.librarywavesend.asset_store_for", lambda _app: EmptyStore()
    )
    monkeypatch.setattr(
        "tg500ed.librarywavesend.resolve_record_ids", lambda _app, _rows, **_kw: [1]
    )
    monkeypatch.setattr("tg500ed.screens.library_send._gate_refusal", lambda _app: None)

    sender = Tg500LibrarySender(app)
    sender.send_planned(bank)

    assert calls["write_rows"] is True


def test_AssetSetScreen_compose_smoke() -> None:
    """AssetSetScreen compose smoke test."""
    lines = ["line 1", "line 2", "line 3"]
    screen = AssetSetScreen(lines, title="Test Assets")
    # Just verify it can be instantiated and has the right content
    assert screen._lines == lines
    assert screen._title == "Test Assets"


def test_resolve_record_ids_with_source_row_like_objects(tmp_path: Path) -> None:
    """resolve_record_ids works for SourceRow-like objects without .id."""
    # Create a real library with one record
    lib_path = tmp_path / "library.db"
    lib = syxdb.SyxLibrary(str(lib_path))
    payload = b"x" * 206
    record_id = lib.insert_record(
        kind="voice",
        record=payload,
        name="TestVoice",
    )
    lib.close()

    # Create SourceRow-like object without .id but with matching record
    class SourceRow:
        def __init__(self, record: bytes, name: str):
            self.record = record
            self.name = name
            self.kind = "voice"
            self.slot = 0

    row = SourceRow(payload, "TestVoice")

    app = SimpleNamespace(library_path=str(lib_path))

    ids = librarywavesend.resolve_record_ids(app, [row])
    assert ids == [record_id]


def test_resolve_record_ids_raises_when_not_found(tmp_path: Path) -> None:
    """resolve_record_ids raises ValueError when row not found in library."""
    lib_path = tmp_path / "library.db"
    lib = syxdb.SyxLibrary(str(lib_path))
    payload = b"x" * 206
    lib.insert_record(kind="voice", record=payload, name="Existing")
    lib.close()

    class SourceRow:
        def __init__(self, record: bytes, name: str):
            self.record = record
            self.name = name
            self.kind = "voice"

    row = SourceRow(b"y" * 206, "Missing")

    app = SimpleNamespace(library_path=str(lib_path))

    with pytest.raises(ValueError, match="library row not found"):
        librarywavesend.resolve_record_ids(app, [row])


def test_remapped_payloads_uses_position_key_when_no_id() -> None:
    """remapped_payloads uses positional index as key when row has no .id."""
    from tg500 import dumps

    class RowNoId:
        def __init__(self, record: bytes, kind: str = dumps.VOICE):
            self.record = record
            self.kind = kind

    rows = [RowNoId(b"a"), RowNoId(b"b")]
    remaps = {2: 0}

    # Patch remap_voice_payload to return different payload

    original_remap = wavedevice.remap_voice_payload

    def fake_remap(payload: bytes, _remaps_arg: dict[int, int]) -> bytes:
        return payload + b"-remapped"

    try:
        wavedevice.remap_voice_payload = fake_remap  # type: ignore[assignment]
        payloads = librarywavesend.remapped_payloads(rows, remaps)
    finally:
        wavedevice.remap_voice_payload = original_remap

    # Keys should be positional indices 0 and 1
    assert 0 in payloads
    assert 1 in payloads
    assert payloads[0] == b"a-remapped"
    assert payloads[1] == b"b-remapped"


@pytest.mark.asyncio
async def test_write_rows_looks_up_payloads_by_position_when_no_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_write_rows applies position-keyed payload override for rows without .id."""
    from tg500 import dumps
    from tg500ed.screens.library_send import _write_rows

    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    # Create a proper 206-byte voice record
    voice_record = bytearray(206)
    voice_record[dumps.NAME_SLICE] = dumps.encode_name("Original")
    original_payload = bytes(voice_record)

    overridden_record = bytearray(206)
    overridden_record[dumps.NAME_SLICE] = dumps.encode_name("Overrid")
    overridden_payload = bytes(overridden_record)

    # Create a row without .id
    class RowNoId:
        def __init__(
            self,
            record: bytes,
            kind: str = "voice",
            name: str = "Test",
            slot: int | None = None,
        ):
            self.record = record
            self.kind = kind
            self.name = name
            self.slot = slot

    rows = [RowNoId(original_payload, slot=0)]
    payloads = {0: overridden_payload}  # keyed by position 0

    # Mock the device and backup to avoid real MIDI
    from tg500 import messages

    class FakeDevice:
        def __init__(self):
            self.sent = []

        def send(self, frame: bytes) -> None:
            self.sent.append(frame)

    device = FakeDevice()
    app.device = device

    # Mock backup
    monkeypatch.setattr(
        "tg500.backup.backup_targets",
        lambda *a, **k: SimpleNamespace(directory=str(tmp_path / "backup"), entries=[]),
    )

    # Mock WriteSession to return an instance that passes isinstance check
    class MockWriteSession:
        def __init__(self, device):
            self.device = device
            self.log = SimpleNamespace(
                last=SimpleNamespace(after=SimpleNamespace(mn=0))
            )

        def write(self, record, action):
            device.send(messages.bulk_dump(0, dumps.FMT_VOICE, 0, 0, record.data))

    monkeypatch.setattr("tg500.undo.WriteSession", MockWriteSession)
    # Patch _gate_refusal in the module where _write_rows imports it from
    import tg500ed.screens.library_send as library_send_module

    monkeypatch.setattr(library_send_module, "_gate_refusal", lambda _app: None)

    async with app.run_test() as pilot:
        await pilot.pause()
        result = _write_rows(app, rows, payloads=payloads)

        # Check that the overridden payload was sent
        assert result["slots"] == [0]
        # The sent frame should contain "Overrid"
        assert any(b"Overrid" in f for f in device.sent)
        # And not contain "Original"
        assert not any(b"Original" in f for f in device.sent)


def test_resolve_record_ids_uses_the_live_library(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A passed-in in-memory library is used; no library is reopened by path."""
    lib = syxdb.SyxLibrary(":memory:")
    payload = b"x" * 206
    record_id = lib.insert_record(kind="voice", record=payload, name="DemoVoice")

    class SourceRow:
        def __init__(self, record: bytes, name: str):
            self.record = record
            self.name = name
            self.kind = "voice"

    def refuse_reopen(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("resolve_record_ids must not reopen the library")

    monkeypatch.setattr("tg500ed.librarywavesend.syxdb.SyxLibrary", refuse_reopen)
    try:
        # library_path=None would otherwise fall back to the default database.
        app = SimpleNamespace(library_path=None)
        ids = librarywavesend.resolve_record_ids(
            app, [SourceRow(payload, "DemoVoice")], library=lib
        )
    finally:
        lib.close()

    assert ids == [record_id]


@pytest.mark.asyncio
async def test_start_library_wave_send_opens_the_store_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The probe store is handed to the worker instead of being reopened."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )

    class StoreWithSets:
        def __init__(self) -> None:
            self.closed = False

        def sets_for_records(self, ids: list[int]) -> list:
            return [SimpleNamespace()]

        def close(self) -> None:
            self.closed = True

    opened: list[StoreWithSets] = []

    def make_store(_app: Any) -> StoreWithSets:
        store = StoreWithSets()
        opened.append(store)
        return store

    received: dict[str, Any] = {}

    def record_worker(
        rows: list[Any],
        ids: list[int],
        sets: list[Any],
        row_set_digests: list[str] | None = None,
    ) -> None:
        received["store"] = "worker_called"
        received["ids"] = ids
        received["sets"] = sets
        received["row_set_digests"] = row_set_digests
        # The store is already closed by start_library_wave_send before calling worker
        # So we don't close it here

    monkeypatch.setattr("tg500ed.librarywavesend.asset_store_for", make_store)
    monkeypatch.setattr(
        "tg500ed.librarywavesend.resolve_record_ids", lambda _app, _rows, **_kw: [1]
    )
    monkeypatch.setattr(app, "_library_wave_worker", record_worker)
    monkeypatch.setattr(app, "_cancel_import", lambda: None)

    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_running = False
        assert app.start_library_wave_send([Row(1, "voice", b"x")]) is True

    assert len(opened) == 1
    assert received["store"] == "worker_called"
    assert received["ids"] == [1]
    assert received["sets"] is not None
    assert opened[0].closed is True


def test_file_import_clears_a_deferred_library_panel_range(tmp_path: Path) -> None:
    """A new file import must not inherit the previous library send's ranges."""
    app = Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )
    app._pending_panel_ranges = ((0, "OldLibraryWave", 0, 9),)
    app._panel_assignment_pending = True
    app._import_source = None

    app._prepare_sample_phase(SimpleNamespace(steps=()))

    assert app._pending_panel_ranges == ()


def _make_progress_app(tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )


@pytest.mark.asyncio
async def test_progress_watch_keeps_dialog_up_during_library_wave(
    tmp_path: Path,
) -> None:
    """The 0.4s watchdog must not dismiss a library send's progress dialog."""
    app = _make_progress_app(tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = ImportProgressScreen(total=4)
        app.push_screen(screen)
        await pilot.pause()
        app._import_running = False
        app._library_wave_running = True

        # Let the watchdog interval fire at least once.
        await pilot.pause(0.5)

        assert app.screen is screen


@pytest.mark.asyncio
async def test_progress_stop_cancels_library_wave_and_keeps_dialog(
    tmp_path: Path,
) -> None:
    """Esc asks the library worker to stop, then a second press closes."""
    app = _make_progress_app(tmp_path)
    stops: list[bool] = []
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_running = False
        app._library_wave_running = True
        screen = ImportProgressScreen(total=4, on_stop=lambda: stops.append(True))
        app.push_screen(screen)
        await pilot.pause()

        screen.action_request_stop()
        await pilot.pause()

        assert stops == [True]
        assert app.screen is screen

        # A second request is the way out; the worker was already asked.
        screen.action_request_stop()
        await pilot.pause()
        assert not isinstance(app.screen, ImportProgressScreen)


@pytest.mark.asyncio
async def test_progress_without_running_worker_dismisses_without_cancel(
    tmp_path: Path,
) -> None:
    """With no worker running the dialog closes and never calls on_stop."""
    app = _make_progress_app(tmp_path)
    stops: list[bool] = []
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_running = False
        app._library_wave_running = False

        watched = ImportProgressScreen(total=4, on_stop=lambda: stops.append(True))
        app.push_screen(watched)
        await pilot.pause()
        watched._watch_worker()
        await pilot.pause()
        assert not isinstance(app.screen, ImportProgressScreen)

        pressed = ImportProgressScreen(total=4, on_stop=lambda: stops.append(True))
        app.push_screen(pressed)
        await pilot.pause()
        pressed.action_request_stop()
        await pilot.pause()
        assert not isinstance(app.screen, ImportProgressScreen)

        assert stops == []


def _voice_payload(bank: int = 3, number: int = 1) -> bytes:
    """Create a 206-byte voice payload with the given wave bank and number."""
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (number >> 7) & 0x7F
    payload[121] = number & 0x7F
    return bytes(payload)


def _make_library_app(tmp_path: Path) -> Tg500edApp:
    """Create an app configured for library import testing."""
    return Tg500edApp(
        device=cast(Any, SimpleNamespace(transport=object(), channel=0)),
        demo=False,
        port="fake",
        library_path=str(tmp_path / "library.db"),
        config_path=str(tmp_path / "config.toml"),
    )


def _make_source_record(  # noqa: PLR0913
    *,
    kind: str = "voice",
    name: str = "TestVoice",
    bank: int = 3,
    number: int = 7,
    source_bank: str = "voice",
    mn: int = 0,
    index: int = 0,
) -> SimpleNamespace:
    """Create a source record with the given wave bank/number."""
    return SimpleNamespace(
        kind=kind,
        name=name,
        raw=_voice_payload(bank=bank, number=number),
        source_bank=source_bank,
        mn=mn,
        index=index,
        source_profile="tg500",
        favourite=False,
        fmt="0065VC",
        mt=None,
        device=None,
    )


def test_library_import_with_bank3_voice_sets_unresolved_waves(
    tmp_path: Path,
) -> None:
    """A library bank-3 voice sets unresolved waves and a warning."""
    app = _make_library_app(tmp_path)
    app._import_from_library = True
    app._import_source = SimpleNamespace(
        path="sysex library · voice",
        container="library",
        records=(_make_source_record(bank=3, number=7, source_bank="voice", mn=7),),
        device=None,
    )
    plan = SimpleNamespace(steps=())

    app._prepare_sample_phase(plan)

    assert app._pending_sample_plan is None
    assert app._pending_unresolved_waves == (("voice", 7, 7),)
    assert len(app._pending_sample_warnings) == 1
    warning = app._pending_sample_warnings[0]
    assert "library import cannot resolve sample assets" in warning
    assert "voice 007 -> wave 07" in warning
    assert "L library screen (i)" in warning


def test_library_import_with_preset_voice_no_unresolved(
    tmp_path: Path,
) -> None:
    """Library source with a preset/card voice (bank 0) leaves unresolved empty."""
    app = _make_library_app(tmp_path)
    app._import_from_library = True
    app._import_source = SimpleNamespace(
        path="sysex library · voice",
        container="library",
        records=(_make_source_record(bank=0, number=12, source_bank="voice", mn=12),),
        device=None,
    )
    plan = SimpleNamespace(steps=())

    app._prepare_sample_phase(plan)

    assert app._pending_sample_plan is None
    assert app._pending_unresolved_waves == ()
    assert len(app._pending_sample_warnings) == 1
    assert "records only" in app._pending_sample_warnings[0]


def test_library_import_with_mixed_voices_only_bank3_unresolved(
    tmp_path: Path,
) -> None:
    """Library source with mixed voices only marks bank-3 ones as unresolved."""
    app = _make_library_app(tmp_path)
    app._import_from_library = True
    app._import_source = SimpleNamespace(
        path="sysex library · voice",
        container="library",
        records=(
            _make_source_record(bank=0, number=5, source_bank="voice", mn=5),
            _make_source_record(bank=3, number=3, source_bank="voice", mn=3),
            _make_source_record(bank=2, number=8, source_bank="voice", mn=8),
            _make_source_record(bank=3, number=1, source_bank="voice", mn=1),
        ),
        device=None,
    )
    plan = SimpleNamespace(steps=())

    app._prepare_sample_phase(plan)

    assert app._pending_sample_plan is None
    assert app._pending_unresolved_waves == (("voice", 3, 3), ("voice", 1, 1))
    assert len(app._pending_sample_warnings) == 1
    warning = app._pending_sample_warnings[0]
    assert "library import cannot resolve sample assets" in warning
    assert "voice 003 -> wave 03" in warning
    assert "voice 001 -> wave 01" in warning


def test_plan_only_reports_the_voices_it_writes_not_the_whole_library(
    tmp_path: Path,
) -> None:
    """Two plain voices out of many sample voices must not be flagged.

    The library source holds every voice of the kind; scanning all of them
    listed each user-wave voice as unresolved and refused the import of two
    voices that need no samples.
    """
    app = _make_library_app(tmp_path)
    app._import_from_library = True
    sample_voices = [
        _make_source_record(bank=3, number=n, source_bank="voice", mn=n, index=n)
        for n in range(10, 20)
    ]
    plain_a = _make_source_record(
        bank=0, number=1, source_bank="voice", mn=1, index=1, name="PlainA"
    )
    plain_b = _make_source_record(
        bank=2, number=2, source_bank="voice", mn=2, index=2, name="PlainB"
    )
    app._import_source = SimpleNamespace(
        path="sysex library · voice",
        container="library",
        records=(plain_a, plain_b, *sample_voices),
        device=None,
    )
    steps = tuple(
        SimpleNamespace(
            target=SimpleNamespace(bank="int1-voices", slot=slot),
            data=record.raw,
            source_name=record.name,
            kind="voice",
            source_bank="voice",
            source_number=record.mn,
        )
        for slot, record in enumerate((plain_a, plain_b))
    )

    app._prepare_sample_phase(SimpleNamespace(steps=steps))

    assert app._pending_unresolved_waves == ()
    warning = " ".join(app._pending_sample_warnings)
    assert "cannot resolve sample assets" not in warning


def test_plan_with_a_sample_voice_still_reports_only_that_voice(
    tmp_path: Path,
) -> None:
    app = _make_library_app(tmp_path)
    app._import_from_library = True
    sample = _make_source_record(
        bank=3, number=5, source_bank="voice", mn=5, index=5, name="Sampled"
    )
    others = [
        _make_source_record(bank=3, number=n, source_bank="voice", mn=n, index=n)
        for n in (20, 21, 22)
    ]
    app._import_source = SimpleNamespace(
        path="sysex library · voice",
        container="library",
        records=(sample, *others),
        device=None,
    )
    step = SimpleNamespace(
        target=SimpleNamespace(bank="int1-voices", slot=0),
        data=sample.raw,
        source_name=sample.name,
        kind="voice",
        source_bank="voice",
        source_number=5,
    )

    app._prepare_sample_phase(SimpleNamespace(steps=(step,)))

    assert app._pending_unresolved_waves == (("voice", 5, 5),)


@pytest.mark.asyncio
async def test_import_plan_write_refuses_unresolved_waves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_import_plan_write refuses when _pending_unresolved_waves is non-empty."""
    app = _make_library_app(tmp_path)
    app.gate = SimpleNamespace(armed=True)
    app._import_from_library = True
    app._import_source = SimpleNamespace(
        path="sysex library · voice",
        container="library",
        records=(_make_source_record(bank=3, number=7, source_bank="voice", mn=7),),
        device=None,
    )

    # Prepare a plan with one step
    from tg500 import importplan

    step = SimpleNamespace(
        target=SimpleNamespace(bank="int1-voices", slot=0),
        data=_voice_payload(bank=3, number=7),
        source_name="TestVoice",
        kind="voice",
        # Real planner steps always carry the source identity.
        source_bank="voice",
        source_number=7,
    )
    plan = importplan.ImportPlan(steps=(step,))  # type: ignore[arg-type]

    # Mock safety backup and session to avoid real device I/O
    monkeypatch.setattr(app, "_armed_gate_for_write", lambda _op: app.gate)
    monkeypatch.setattr(app, "_bulk_protect_on", lambda: False)
    monkeypatch.setattr(
        app,
        "_fresh_safety",
        lambda *a, **k: SimpleNamespace(directory=str(tmp_path / "safety")),
    )
    monkeypatch.setattr(
        app,
        "_shared_session",
        lambda d, g: SimpleNamespace(
            write=lambda record, action: SimpleNamespace(name="Written"),
        ),
    )
    monkeypatch.setattr(app, "_refresh_imported_banks", lambda *a, **k: None)

    async with app.run_test() as pilot:
        await pilot.pause()
        # Prepare the sample phase (sets up unresolved waves)
        app._prepare_sample_phase(plan)
        assert app._pending_unresolved_waves == (("voice", 7, 7),)

        # Now call _import_plan_write - it should refuse
        ok = app._import_plan_write(plan)

        assert ok is False
        assert "not in the sample plan" in app._status_text
        assert "voice 007 -> wave 07" in app._status_text
