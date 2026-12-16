# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A reviewed library plan hands *every* step to the wave sender.

A linked performance plus its pulled-in voice dependency must execute
through the real ``librarywavesend.send_selection`` / ``_write_rows``
path (only the sample inventory and the sample executor are synthetic
seams): the captured bulk dumps show the dependency voice first and
the parent performance second, at their planned bank/slot, with the
parent's pointer rewritten to the voice's target and the voice's user
wave remapped to the allocated waveform.  An Int2 voice dependency
takes the same path.  Subset imports send only the approved steps'
assets, and a wave-linked plan with an unresolved dependency asset
refuses before anything is sent.  No MIDI port is opened.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import Static

sys.path.insert(0, "tests")
from test_app_import_write import _fire_import_fence, _make_app, _memory_bridge, _writes

from tg500 import bundle, dumps, importplan, messages, model, sampleplan, sds
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.import_choice import ImportChoiceScreen
from tg500ed.screens.import_plan import ImportPlanScreen
from tg500ed.screens.import_single import ImportSingleScreen
from vinsynlib.ui.library import LibraryScreen


class FakeSample:
    """A stored sample duck-type with a real SDS rendering."""

    def __init__(self, digest: str, number: int, words: tuple[int, ...]) -> None:
        self.digest = digest
        self.number = number
        self.frames = len(words)
        self.words = words

    def to_sds(self) -> sds.SdsSample:
        return sds.SdsSample(
            header=sds.SampleHeader(
                channel=0,
                number=self.number,
                bits=16,
                period_ns=22676,
                frames=self.frames,
                loop_start=0,
                loop_end=0,
                loop_type=sds.LOOP_OFF,
            ),
            words=self.words,
        )


class FakeStore:
    """Wave-asset store seam: record id -> linked wave set."""

    def __init__(self, by_id: dict[int, Any]) -> None:
        self.by_id = by_id
        self.closed = False

    def sets_for_records(self, ids: list[int]) -> list[Any]:
        out: list[Any] = []
        seen: set[str] = set()
        for record_id in ids:
            wave_set = self.by_id.get(record_id)
            if wave_set is not None and wave_set.set_digest not in seen:
                out.append(wave_set)
                seen.add(wave_set.set_digest)
        return out

    def set_for_record(self, record_id: int) -> Any:
        return self.by_id.get(record_id)

    def close(self) -> None:
        self.closed = True


def _wave_set(
    set_digest: str, wave_number: int, sample_numbers: tuple[int, ...]
) -> SimpleNamespace:
    samples = tuple(
        FakeSample(f"{set_digest}-{n}", n, (n * 10 + 1, n * 10 + 2, n * 10 + 3))
        for n in sample_numbers
    )
    waveform = SimpleNamespace(
        number=wave_number,
        name="LinkWave",
        samples=tuple(sample_numbers),
        from_sample=sample_numbers[0],
        to_sample=sample_numbers[-1],
    )
    return SimpleNamespace(
        id=1,
        set_digest=set_digest,
        waveforms=(waveform,),
        samples=samples,
        keymaps={
            n: SimpleNamespace(payload=bytes([65 + (n % 26)]) * 24)
            for n in sample_numbers
        },
    )


def _voice_payload(name: str, wave_number: int) -> bytes:
    data = bytearray(206)
    data[0] = 0x11
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[119] = 3  # user-RAM wave bank
    data[120] = (wave_number >> 7) & 0x7F
    data[121] = wave_number & 0x7F
    return bytes(data)


def _perf_payload(bank_index: int, voice_number: int, name: str = "LibPerf") -> bytes:
    data = bytearray(dumps.FORMATS[dumps.FMT_PERF][1] or 256)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_memory_bank").set(data, bank_index)
    bindings.binding("layer_memory").set(data, 0)
    bindings.binding("layer_voice_number").set(data, voice_number)
    bindings.binding("layer_switch").set(data, 1)
    return bytes(data)


def _free_voice_slot(mem: Any, mt: int, slot: int) -> None:
    """Make one device voice slot an INIT (free) slot for the planner."""
    data = bytearray(206)
    data[0] = 0x22
    data[dumps.NAME_SLICE] = dumps.encode_name("Init Vce")
    mem.records[(dumps.FMT_VOICE, mt, slot)] = messages.bulk_dump(
        0, dumps.FMT_VOICE, mt, slot, bytes(data)
    )


def _install_seams(
    monkeypatch: pytest.MonkeyPatch, store: FakeStore, captured: dict[str, Any]
) -> None:
    """Synthetic inventory/executor seams; the sender itself stays real."""
    monkeypatch.setattr("tg500ed.librarywavesend.asset_store_for", lambda _app: store)
    slots = [
        SimpleNamespace(number=index, occupied=False, frames=0) for index in range(8)
    ]
    monkeypatch.setattr("tg500.sampleplan.inventory", lambda *a, **k: slots)
    monkeypatch.setattr("tg500.wavedevice.target_sample_digests", lambda *a, **k: {})
    monkeypatch.setattr("tg500.sampleexec.sample_ram_error", lambda *a, **k: None)

    def fake_execute(  # noqa: PLR0913 - mirrors the executor seam signature
        plan: Any,
        *,
        device: Any,
        backup_dir: Any,
        samples: Any,
        keymaps: Any,
        record_plan: Any,
        record_writer: Any,
        panel_assignment_confirmed: Any,
    ) -> Any:
        captured["plan"] = plan
        captured["samples"] = samples
        captured["keymaps"] = keymaps
        record_writer(None)
        return SimpleNamespace(failed=False, record_written=True, summary="ok")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)


async def _wait_for_screen(pilot: Any, screen_type: type) -> Any:
    for _ in range(300):
        if isinstance(pilot.app.screen, screen_type):
            return pilot.app.screen
        await asyncio.sleep(0.01)
    return pilot.app.screen


def _status_text(app: Any) -> str:
    try:
        return str(app.query_one("#status", Static).content)
    except Exception:
        return str(getattr(app, "_status_text", "") or "")


async def _drive_reviewed_import(
    pilot: Any, app: Any, screen: Any, perf_rows: list[Any]
) -> Any:
    """Library ``i`` -> target -> map row 0 -> review; returns the plan."""
    app.request_library_import(screen, perf_rows)
    await pilot.pause()
    assert isinstance(app.screen, ImportChoiceScreen)
    await pilot.press("enter")
    mapping = await _wait_for_screen(pilot, ImportSingleScreen)
    assert isinstance(mapping, ImportSingleScreen)
    await pilot.press("0", "enter")
    await pilot.pause()
    await pilot.press("ctrl+s")
    plan_screen = await _wait_for_screen(pilot, ImportPlanScreen)
    assert isinstance(plan_screen, ImportPlanScreen)
    return plan_screen.plan


async def _fire_and_wait(pilot: Any, mem: Any, expected_writes: int) -> None:
    await pilot.press("ctrl+s")
    await pilot.pause()
    await _fire_import_fence(pilot)
    for _ in range(300):
        if len(_writes(mem)) >= expected_writes:
            break
        await asyncio.sleep(0.01)
    await pilot.pause()


@pytest.mark.asyncio
async def test_linked_voice_dependency_executes_before_performance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    _free_voice_slot(mem, mt=0, slot=3)
    app = _make_app(bridge, tmp_path)
    by_id: dict[int, Any] = {}
    store = FakeStore(by_id)
    captured: dict[str, Any] = {}
    _install_seams(monkeypatch, store, captured)
    mapped: dict[str, Any] = {}

    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        voice_id = screen._library.insert_record(
            _voice_payload("LibVoice", wave_number=2),
            kind=dumps.VOICE,
            name="LibVoice",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="voice3",
            source_slot=3,
        )
        perf_id = screen._library.insert_record(
            _perf_payload(bank_index=2, voice_number=3),
            kind=dumps.PERFORMANCE,
            name="LibPerf",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="perf1",
            source_slot=0,
        )
        by_id[voice_id] = _wave_set("set-int1", wave_number=2, sample_numbers=(4, 5))
        screen._refill_keeping_place()
        await pilot.pause()
        perf_row = next(
            row
            for row in screen._library.list_records()
            if row.kind == dumps.PERFORMANCE
        )

        plan = await _drive_reviewed_import(pilot, app, screen, [perf_row])
        rows, ids, digests = app._library_wave_mapped_rows(plan)
        mapped.update(rows=rows, ids=ids, digests=digests)
        mapped["voice_id"] = voice_id
        mapped["perf_id"] = perf_id
        perf_step = next(step for step in plan.steps if step.kind == dumps.PERFORMANCE)
        mapped["perf_data"] = perf_step.data

        await _fire_and_wait(pilot, mem, expected_writes=2)

    # The whole plan reached the wave sender as explicit rows.
    assert [(row.kind, row.target_bank, row.slot) for row in mapped["rows"]] == [
        ("voice", "int1-voices", 3),
        ("performance", "int1-performances", 0),
    ]
    assert mapped["ids"] == [voice_id, perf_id]
    assert mapped["digests"] == ["set-int1", ""]
    assert bytes(mapped["rows"][1].record) == bytes(mapped["perf_data"])
    # The real send_selection ran its sample phase through the executor seam.
    assert sorted(captured["samples"]) == [0, 1]
    assert sorted(captured["keymaps"]) == [0, 1]

    writes = _writes(mem)
    assert [(w.fmt, w.mt, w.mn, w.name) for w in writes] == [
        (dumps.FMT_VOICE, 0, 3, "LibVoice"),
        (dumps.FMT_PERF, 0, 0, "LibPerf"),
    ]
    # Voice wave reference remapped to the allocated waveform 0.
    wave = sampleplan.parse_voice_wave(writes[0].data)
    assert (wave.bank, wave.number) == (sampleplan.VOICE_WAVE_USER_BANK, 0)
    # Parent pointer rewritten to the voice's planned target.
    refs = [
        ref
        for ref in bundle.performance_references(writes[1].data, "tg500")
        if ref.active
    ]
    assert [(ref.bank, ref.number) for ref in refs] == [("int1-voices", 3)]


@pytest.mark.asyncio
async def test_linked_int2_voice_dependency_writes_int2_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    _free_voice_slot(mem, mt=3, slot=4)
    app = _make_app(bridge, tmp_path)
    by_id: dict[int, Any] = {}
    store = FakeStore(by_id)
    captured: dict[str, Any] = {}
    _install_seams(monkeypatch, store, captured)
    mapped: dict[str, Any] = {}

    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        voice_id = screen._library.insert_record(
            _voice_payload("LibVoice", wave_number=5),
            kind=dumps.VOICE,
            name="LibVoice",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="voice2",
            source_slot=4,
        )
        perf_id = screen._library.insert_record(
            _perf_payload(bank_index=1, voice_number=4),
            kind=dumps.PERFORMANCE,
            name="LibPerf",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="perf1",
            source_slot=0,
        )
        by_id[voice_id] = _wave_set("set-int2", wave_number=5, sample_numbers=(4, 5))
        screen._refill_keeping_place()
        await pilot.pause()
        perf_row = next(
            row
            for row in screen._library.list_records()
            if row.kind == dumps.PERFORMANCE
        )

        plan = await _drive_reviewed_import(pilot, app, screen, [perf_row])
        rows, ids, digests = app._library_wave_mapped_rows(plan)
        mapped.update(rows=rows, ids=ids, digests=digests)
        mapped["voice_id"] = voice_id
        mapped["perf_id"] = perf_id

        await _fire_and_wait(pilot, mem, expected_writes=2)

    assert [(row.kind, row.target_bank, row.slot) for row in mapped["rows"]] == [
        ("voice", "int2-voices", 4),
        ("performance", "int1-performances", 0),
    ]
    assert mapped["ids"] == [voice_id, perf_id]
    assert mapped["digests"] == ["set-int2", ""]
    assert sorted(captured["samples"]) == [0, 1]

    writes = _writes(mem)
    # Int2 voices live at memory type 3: never Int1 (mt 0) slot 4.
    assert [(w.fmt, w.mt, w.mn, w.name) for w in writes] == [
        (dumps.FMT_VOICE, 3, 4, "LibVoice"),
        (dumps.FMT_PERF, 0, 0, "LibPerf"),
    ]
    wave = sampleplan.parse_voice_wave(writes[0].data)
    assert (wave.bank, wave.number) == (sampleplan.VOICE_WAVE_USER_BANK, 0)
    refs = [
        ref
        for ref in bundle.performance_references(writes[1].data, "tg500")
        if ref.active
    ]
    assert [(ref.bank, ref.number) for ref in refs] == [("int2-voices", 4)]


@pytest.mark.asyncio
async def test_subset_import_sends_only_approved_dependency_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    _free_voice_slot(mem, mt=0, slot=3)
    _free_voice_slot(mem, mt=0, slot=5)
    app = _make_app(bridge, tmp_path)
    by_id: dict[int, Any] = {}
    store = FakeStore(by_id)
    captured: dict[str, Any] = {}
    _install_seams(monkeypatch, store, captured)
    mapped: dict[str, Any] = {}

    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        voice_a_id = screen._library.insert_record(
            _voice_payload("VoiceA", wave_number=2),
            kind=dumps.VOICE,
            name="VoiceA",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="voice3",
            source_slot=3,
        )
        voice_b_id = screen._library.insert_record(
            _voice_payload("VoiceB", wave_number=9),
            kind=dumps.VOICE,
            name="VoiceB",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="voice3",
            source_slot=5,
        )
        perf_a_id = screen._library.insert_record(
            _perf_payload(bank_index=2, voice_number=3, name="PerfA"),
            kind=dumps.PERFORMANCE,
            name="PerfA",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="perf1",
            source_slot=0,
        )
        screen._library.insert_record(
            _perf_payload(bank_index=2, voice_number=5, name="PerfB"),
            kind=dumps.PERFORMANCE,
            name="PerfB",
            source_kind="g01",
            source_path="VINTAGE.G01",
            source_label="perf1",
            source_slot=1,
        )
        by_id[voice_a_id] = _wave_set("set-a", wave_number=2, sample_numbers=(4, 5))
        by_id[voice_b_id] = _wave_set(
            "set-b", wave_number=9, sample_numbers=(20, 21, 22)
        )
        screen._refill_keeping_place()
        await pilot.pause()
        all_rows = list(screen._library.list_records())
        perf_a = next(row for row in all_rows if row.name == "PerfA")
        perf_b = next(row for row in all_rows if row.name == "PerfB")

        # Both performances are selected, but only the first is mapped.
        plan = await _drive_reviewed_import(pilot, app, screen, [perf_a, perf_b])
        rows, ids, digests = app._library_wave_mapped_rows(plan)
        mapped.update(rows=rows, ids=ids, digests=digests)
        mapped["voice_a_id"] = voice_a_id
        mapped["perf_a_id"] = perf_a_id

        await _fire_and_wait(pilot, mem, expected_writes=2)

    assert [(row.kind, row.target_bank, row.slot) for row in mapped["rows"]] == [
        ("voice", "int1-voices", 3),
        ("performance", "int1-performances", 0),
    ]
    assert mapped["ids"] == [voice_a_id, perf_a_id]
    assert mapped["digests"] == ["set-a", ""]
    # Set B (3 samples) belongs to the unassigned root: never sent.
    assert len(captured["samples"]) == 2
    assert sorted(captured["samples"]) == [0, 1]

    writes = _writes(mem)
    assert [(w.fmt, w.mt, w.mn, w.name) for w in writes] == [
        (dumps.FMT_VOICE, 0, 3, "VoiceA"),
        (dumps.FMT_PERF, 0, 0, "PerfA"),
    ]


@pytest.mark.asyncio
async def test_unresolved_dependency_asset_refuses_before_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500.importer import ImportSource

    bridge, mem = _memory_bridge("Orig")
    _free_voice_slot(mem, mt=0, slot=3)
    app = _make_app(bridge, tmp_path)
    voice_row = SimpleNamespace(
        id=101,
        kind="voice",
        record=_voice_payload("LibVoice", wave_number=2),
        name="LibVoice",
        source_label="voice3",
        source_slot=3,
        source_path="VINTAGE.G01",
        source_kind="g01",
        favourite=False,
    )
    perf_row = SimpleNamespace(
        id=102,
        kind="performance",
        record=_perf_payload(bank_index=2, voice_number=3),
        name="LibPerf",
        source_label="perf1",
        source_slot=0,
        source_path="VINTAGE.G01",
        source_kind="g01",
        favourite=False,
    )
    app._library_source_rows = {"voice": [voice_row], "performance": [perf_row]}
    roots, records = app._library_import_records("performance", [perf_row])
    app._import_source = ImportSource(
        path="sysex library · performance",
        container="library",
        records=tuple(records),
        device=None,
    )
    app._import_target_bank = "int1-performances"
    app._import_from_library = True
    app._library_import_rows = [perf_row]
    app._library_wave_ids = [102]
    app._library_wave_sets = [SimpleNamespace(set_digest="perf-set")]
    app._library_wave_row_set_digests = ["perf-set"]

    executed: list[Any] = []

    def fake_execute(*args: Any, **kwargs: Any) -> Any:
        executed.append(True)
        return SimpleNamespace(failed=False, summary="must not run")

    monkeypatch.setattr("tg500.sampleexec.execute_sample_import", fake_execute)

    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        await pilot.pause()
        mem.sent.clear()
        plan = app._build_single_plan([(roots[0], 0)])
        assert app._library_wave_write(plan) is False
        assert _writes(mem) == []
        assert executed == []
        assert "refused" in _status_text(app)
        assert "nothing sent" in _status_text(app)


def test_root_only_mapped_rows_keep_their_explicit_target(tmp_path: Path) -> None:
    app = Tg500edApp(
        device=DemoDevice(),
        demo=True,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )
    row = SimpleNamespace(
        id=11,
        kind="voice",
        record=_voice_payload("Solo", wave_number=7),
        name="Solo",
        source_label="",
        source_slot=None,
        source_path="",
        source_kind="",
        favourite=False,
    )
    app._library_import_rows = [row]
    app._library_wave_ids = [11]
    app._library_wave_sets = [SimpleNamespace(set_digest="set-1")]
    app._library_wave_row_set_digests = ["set-1"]
    step = importplan.Step(
        kind=dumps.VOICE,
        target=importplan.Target("int2-voices", 5),
        data=row.record,
        source_bank="voice",
        source_number=0,
        source_name="Solo",
        root=True,
    )
    rows, ids, digests = app._library_wave_mapped_rows(
        importplan.ImportPlan(steps=(step,))
    )
    assert [(r.kind, r.target_bank, r.slot, r.id) for r in rows] == [
        ("voice", "int2-voices", 5, 11)
    ]
    assert ids == [11]
    assert digests == ["set-1"]
