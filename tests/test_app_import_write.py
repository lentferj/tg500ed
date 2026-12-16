from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fake_midi import FakeTransport
from textual.widgets import DataTable, Static

from tg500 import backup, banks, bundle, dumps, importer, importplan, messages, model
from tg500.bridge import Bridge
from tg500.importer import ImportSource, SourceRecord
from tg500.undo import SessionGate
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from an in-memory record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records = {(r.fmt, r.mt, r.mn): r.raw for r in records}
        self.gate: Any = None

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        if not messages.is_sysex(frame):
            return
        parsed = messages.parse(frame)
        if parsed.kind == messages.KIND_BULK_DUMP:
            record = dumps.parse_dump(frame)
            self.records[(record.fmt, record.mt, record.mn)] = bytes(frame)
        elif parsed.kind == messages.KIND_BULK_REQUEST:
            if parsed.fmt is None or parsed.mt is None or parsed.mn is None:
                return
            stored = self.records.get((parsed.fmt, parsed.mt, parsed.mn))
            if stored is not None:
                self.enqueue(stored)


def _record_for(target: backup.BackupTarget, name: str = "slot") -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"{name}{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records(name: str = "slot") -> list[dumps.Record]:
    return [_record_for(t, name) for t in backup.default_targets()]


def _memory_bridge(name: str = "slot") -> tuple[Bridge, MemoryDevice]:
    mem = MemoryDevice(_all_records(name))
    return Bridge(banks.TG500, mem, device_number=15), mem


def _make_app(device: Any, tmp_path: Path, *, demo: bool = False) -> Tg500edApp:
    return Tg500edApp(
        device=device,
        demo=demo,
        port="" if demo else "fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


def _writes(mem: MemoryDevice) -> list[dumps.Record]:
    out: list[dumps.Record] = []
    for frame in mem.sent:
        try:
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP:
                out.append(dumps.parse_dump(frame))
        except Exception:
            continue
    return out


async def _fire_import_fence(pilot: Any) -> Any:
    """Wait for the import fence, then arm (``a``) and fire (``w``)."""
    from tg500ed.screens.import_fence import ImportFenceScreen

    for _ in range(200):
        if isinstance(pilot.app.screen, ImportFenceScreen):
            break
        await asyncio.sleep(0.01)
    fence = pilot.app.screen
    assert isinstance(fence, ImportFenceScreen)
    await pilot.press("a")
    await pilot.pause()
    await pilot.press("w")
    await pilot.pause()
    return fence


def _raw_file(path: Path, names: tuple[str, ...]) -> Path:
    width = dumps.FORMATS[dumps.FMT_VOICE][1] or 206
    chunks: list[bytes] = []
    for name in names:
        data = bytearray(width)
        data[dumps.NAME_SLICE] = dumps.encode_name(name)
        chunks.append(bytes(data))
    path.write_bytes(b"".join(chunks))
    return path


@pytest.mark.asyncio
async def test_import_write_demo_refuses(tmp_path: Path) -> None:
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    app = _make_app(DemoDevice(), tmp_path, demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        assert app._import_write() is False
        assert "demo mode" in str(app.query_one("#status", Static).content).lower()


@pytest.mark.asyncio
async def test_import_write_locked_gate_sends_nothing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        mem.sent.clear()
        assert app._import_write(bank="int1-voices", slot=0) is False
        assert mem.sent == []
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_import_write_maps_records_and_keeps_undo(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma", "Delta"))
    source = importer.read_import(str(path))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        app.action_arm_write()
        assert isinstance(app.gate, SessionGate) and app.gate.armed
        mem.sent.clear()

        assert app._import_write(bank="int1-voices", slot=3) is True

        stored = [
            record
            for record in _writes(mem)
            if record.fmt == dumps.FMT_VOICE and record.mt == 0
        ]
        assert [record.mn for record in stored] == [3, 4]
        assert stored[0].data == source.records[0].raw
        assert stored[1].data == source.records[1].raw
        assert mem.records[(dumps.FMT_VOICE, 0, 3)] == messages.bulk_dump(
            15,
            dumps.FMT_VOICE,
            0,
            3,
            source.records[0].raw,
        )
        # read-back request follows each stored write
        for record in stored:
            write_index = next(
                i
                for i, frame in enumerate(mem.sent)
                if messages.parse(frame).kind == messages.KIND_BULK_DUMP
                and dumps.parse_dump(frame).mn == record.mn
            )
            assert any(
                messages.parse(frame).kind == messages.KIND_BULK_REQUEST
                and messages.parse(frame).mt == 0
                and messages.parse(frame).mn == record.mn
                for frame in mem.sent[write_index + 1 :]
            )
        backup = app.backup
        assert backup is not None
        # The gate's arm backup was still current (nothing written since), so
        # it was reused rather than dumping the whole unit a second time.
        assert backup is app.gate.backup
        assert backup is not None
        assert backup.directory.name.startswith("pre-arm-")
        assert app.session is not None
        assert len(app.session.log) == 2
        assert app.session.log.last is not None
        assert app.session.log.last.action.startswith("import Int1 voices")


@pytest.mark.asyncio
async def test_import_refuses_before_any_write_when_a_later_record_is_bad(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)

    def row(name: str, mt: int) -> Any:
        data = bytearray(dumps.FORMATS[dumps.FMT_VOICE][1] or 206)
        data[dumps.NAME_SLICE] = dumps.encode_name(name)
        return type(
            "R",
            (),
            {
                "name": name,
                "fmt": dumps.FMT_VOICE,
                "mt": mt,
                "mn": 0,
                "raw": bytes(data),
            },
        )()

    source = type("S", (), {"records": [row("Alpha", 0), row("Beta", 99)]})()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        armed_backup = app.backup
        mem.sent.clear()
        assert app._import_write(bank="int1-voices", slot=0, source=source) is False
        # The first record was valid but nothing may be written: the whole
        # batch is validated before the safety backup and the first write.
        assert _writes(mem) == []
        assert app.backup is armed_backup
        assert "no writable target" in str(app.query_one("#status", Static).render())


def test_target_resolution_uses_the_record_format() -> None:
    from tg500ed.app import _target_bank_for_record

    voice = _target_bank_for_record(banks.TG500, 0, 0, dumps.FMT_VOICE)
    perf = _target_bank_for_record(banks.TG500, 0, 0, dumps.FMT_PERF)
    multi = _target_bank_for_record(banks.TG500, 0, 0, dumps.FMT_MULTI)
    setup = _target_bank_for_record(banks.TG500, 0, 0, dumps.FMT_SETUP)
    assert voice is not None and voice.key == "int1-voices"
    assert perf is not None and perf.key == "int1-performances"
    assert multi is not None and multi.key == "multi"
    assert setup is not None and setup.key == "setup"


def test_import_screen_target_mapping() -> None:
    from tg500ed.screens.library_import import LibraryImportScreen

    screen = LibraryImportScreen(records=[], bank="int1-voices", slot=3)
    # empty records -> fallback
    assert screen.target_mapping("int1-voices", 3) == ["import"]
    rec = type("R", (), {"name": "Alpha", "rating": 0, "data": b""})()
    screen2 = LibraryImportScreen(records=[rec], bank="int1-voices", slot=3)
    assert screen2.target_mapping("int1-voices", 3) == ["Alpha -> int1-voices 003"]


@pytest.mark.asyncio
async def test_import_single_mapping_writes_the_typed_target(tmp_path: Path) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen
    from tg500ed.screens.import_single import ImportSingleScreen

    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Gamma",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        # Import: Whole bank / Append / Single-multiple -> target bank.
        await pilot.press("down", "down", "enter")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        await pilot.press("5", "enter")
        await pilot.pause()
        # locked gate: ctrl+s refuses and keeps the map.
        mem.sent.clear()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        assert _writes(mem) == []
        assert app.screen.query_one("#single-import-status", Static).has_class(
            "refused"
        )
        assert app.screen.query_one("#single-import-gate", Static).has_class("locked")
        # armed: plan, then the named fence, then write.
        app.action_arm_write()
        await pilot.press("ctrl+s")
        for _ in range(200):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportPlanScreen):
                break
        assert isinstance(app.screen, ImportPlanScreen)
        await pilot.press("ctrl+s")
        await _fire_import_fence(pilot)
        for _ in range(200):
            await asyncio.sleep(0.01)
            if any(w.fmt == dumps.FMT_VOICE and w.mn == 5 for w in _writes(mem)):
                break
        stored = [w for w in _writes(mem) if w.fmt == dumps.FMT_VOICE and w.mn == 5]
        assert len(stored) == 1
        assert stored[0].name == "Gamma"


@pytest.mark.asyncio
async def test_whole_bank_plan_keeps_the_plan_when_the_gate_is_locked(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen
    from tg500ed.screens.import_single import ImportSingleScreen

    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("enter")  # Whole bank
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        for _ in range(300):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportSingleScreen):
                break
        assert isinstance(app.screen, ImportSingleScreen)
        # Whole bank opens the mapping pre-filled with the proposal.
        assert app.screen._assignments == {0: 0, 1: 1}
        mem.sent.clear()
        # Locked gate refuses in place; the map is kept.
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert isinstance(app.screen, ImportSingleScreen)
        assert _writes(mem) == []
        assert app.screen.query_one("#single-import-status", Static).has_class(
            "refused"
        )
        assert app.screen.query_one("#single-import-gate", Static).has_class("locked")
        # Arm in the same screen, then confirm through plan and fence.
        app.action_arm_write()
        await pilot.press("ctrl+s")
        for _ in range(300):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportPlanScreen):
                break
        assert isinstance(app.screen, ImportPlanScreen)
        await pilot.press("ctrl+s")
        await _fire_import_fence(pilot)
        for _ in range(300):
            await asyncio.sleep(0.01)
            names = [w.name for w in _writes(mem) if w.name in ("Alpha", "Beta")]
            if names == ["Alpha", "Beta"]:
                break
        names = [w.name for w in _writes(mem) if w.name in ("Alpha", "Beta")]
        assert names == ["Alpha", "Beta"]


@pytest.mark.asyncio
async def test_import_shows_progress_until_the_write_finishes(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen
    from tg500ed.screens.import_progress import ImportProgressScreen
    from tg500ed.screens.import_single import ImportSingleScreen

    mem = SlowMemoryDevice(_all_records("Orig"))
    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "many.bin", ("A", "B", "C", "D"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("enter")  # Whole bank
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        for _ in range(300):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportSingleScreen):
                break
        assert isinstance(app.screen, ImportSingleScreen)
        assert app.screen._assignments == {0: 0, 1: 1, 2: 2, 3: 3}
        app.action_arm_write()
        await pilot.press("ctrl+s")
        for _ in range(300):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportPlanScreen):
                break
        assert isinstance(app.screen, ImportPlanScreen)
        await pilot.press("ctrl+s")
        await _fire_import_fence(pilot)
        for _ in range(300):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportProgressScreen):
                break
        assert isinstance(app.screen, ImportProgressScreen)
        # The meter stays up while the worker writes.
        for _ in range(400):
            await asyncio.sleep(0.01)
            if not isinstance(app.screen, ImportProgressScreen):
                break
        assert not isinstance(app.screen, ImportProgressScreen)
        assert any(w.name in ("A", "B", "C", "D") for w in _writes(mem))


@pytest.mark.asyncio
async def test_progress_popup_escapes_when_the_worker_is_done(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_progress import ImportProgressScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = ImportProgressScreen(total=4)
        app.push_screen(screen)
        await pilot.pause()
        app._import_running = False
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, ImportProgressScreen)


@pytest.mark.asyncio
async def test_progress_watchdog_cannot_pop_the_default_screen(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_progress import ImportProgressScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = ImportProgressScreen(total=4)
        app.push_screen(screen)
        await pilot.pause()
        assert app.screen is screen
        screen.dismiss(None)
        await pilot.pause()
        assert app.screen is not screen
        app._import_running = False

        # The interval callback can fire after the worker dismissed the popup.
        screen._watch_worker()
        await pilot.pause()
        assert len(app.screen_stack) >= 1


@pytest.mark.asyncio
async def test_planning_popup_consumes_w(tmp_path: Path) -> None:
    from tg500ed.screens.import_planning import ImportPlanningScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = ImportPlanningScreen("Resolving ...")
        app.push_screen(screen)
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        assert app.gate is None
        assert isinstance(app.screen, ImportPlanningScreen)
        assert app.screen.query_one("#import-planning-status", Static).has_class(
            "attention"
        )


@pytest.mark.asyncio
async def test_progress_popup_colours_work_and_refusal(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_progress import ImportProgressScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = ImportProgressScreen(total=4)
        app.push_screen(screen)
        await pilot.pause()
        screen.set_status("taking a full safety backup ...")
        status = screen.query_one("#import-progress-status", Static)
        assert status.has_class("attention")
        screen.set_status("BulkPr is on; bulk writes are ignored")
        assert status.has_class("refused")
        assert not status.has_class("attention")


@pytest.mark.asyncio
async def test_planning_popup_is_visible_while_the_plan_resolves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500ed.screens.import_planning import ImportPlanningScreen
    from tg500ed.screens.import_single import ImportSingleScreen

    real_snapshot = importplan.snapshot
    started = threading.Event()
    release = threading.Event()

    def slow_snapshot(*args: Any, **kwargs: Any) -> Any:
        started.set()
        release.wait(5)
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(importplan, "snapshot", slow_snapshot)
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("enter")  # Whole bank
        await pilot.pause()
        await pilot.press("enter")  # first target bank
        # Hold the resolver until the popup has certainly been seen; a fixed
        # sleep made this flaky when the suite was busy.
        for _ in range(500):
            await asyncio.sleep(0.01)
            if started.is_set():
                break
        assert started.is_set()
        await pilot.pause()
        assert isinstance(app.screen, ImportPlanningScreen)
        release.set()
        for _ in range(300):
            await asyncio.sleep(0.01)
            if isinstance(app.screen, ImportSingleScreen):
                try:
                    app.screen.query_one("#source-table")
                except Exception:
                    continue
                break
        await pilot.pause()
        # The read finished into the pre-filled mapping, not a plan.
        assert isinstance(app.screen, ImportSingleScreen)
        assert app.screen._assignments == {0: 0, 1: 1}
        assert not isinstance(app._import_planning, ImportPlanningScreen)


@pytest.mark.asyncio
async def test_import_plan_shows_bulk_protect_and_refuses_ctrl_s(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_plan import ImportPlanScreen

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    state = {"on": True}

    class _Step:
        kind = "voice"
        source_name = "Alpha"
        root = True
        target = SimpleNamespace(bank="int1-voices", slot=0)

    plan = SimpleNamespace(steps=[_Step()], warnings=(), skipped=())
    screen = ImportPlanScreen(
        plan,
        protect_check=lambda: state["on"],
        on_protect_off=lambda: state.update(on=False) or True,
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app.push_screen(screen)
        await pilot.pause()
        line = screen.query_one("#import-plan-protect", Static)
        assert "BulkPr: ON" in str(line.render())
        assert line.has_class("on")
        await pilot.press("ctrl+s")
        await pilot.pause()
        status = screen.query_one("#import-plan-status", Static)
        assert "BulkPr" in str(status.render())
        assert status.has_class("refused")
        assert isinstance(app.screen, ImportPlanScreen)
        await pilot.press("p")
        await pilot.pause()
        assert "BulkPr: off" in str(line.render())
        assert not line.has_class("on")


@pytest.mark.asyncio
async def test_import_refresh_updates_the_browser_and_status(tmp_path: Path) -> None:
    from tg500ed.app import _Bank, _Slot

    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.banks = [
            _Bank(
                name="Int1 voices",
                kind="voice",
                key="int1-voices",
                slots=[_Slot(name=f"slot{index}") for index in range(4)],
            )
        ]
        app.current_bank_index = 0
        app._populate_banks()
        app._populate_slots()
        app._refresh_imported_banks(
            [("int1-voices", 2, "Fresh")], str(tmp_path / "safety"), 1
        )
        assert app.banks[0].slots[2].name == "Fresh"
        text = str(app.query_one("#status", Static).render())
        assert "read back and verified" in text
        assert "browser refreshed" in text


@pytest.mark.asyncio
async def test_import_reuses_the_gate_backup_instead_of_a_second_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    monkeypatch.setattr(
        importplan,
        "snapshot",
        lambda _device, profile: importplan.Destination.from_profile(profile, {}),
    )
    calls: list[int] = []
    real_backup = backup.backup_all

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real_backup(*args, **kwargs)

    monkeypatch.setattr(backup, "backup_all", counting)
    app._import_source = _g01_source()
    app._import_source_bank = "perf1"
    app._import_mode = "single"
    app._import_source_slot = 0
    plan = app._build_g01_plan("int1-performances", 0)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        assert len(calls) == 1
        assert app._import_plan_write(plan) is True
        # The arm backup was still the pre-write state: no second full dump.
        assert len(calls) == 1
        assert "read back and verified" in str(
            app.query_one("#status", Static).render()
        )


@pytest.mark.asyncio
async def test_plan_snapshot_refreshes_the_browser_names(tmp_path: Path) -> None:
    from tg500 import importplan
    from tg500ed.app import _Bank, _Slot

    bridge, _mem = _memory_bridge("Real")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        view = _Bank(
            "Int1 voices",
            "voice",
            "int1-voices",
            [_Slot(name="Init Vce") for _ in range(63)],
        )
        app.banks = [view]
        app.current_bank_index = 0
        app._populate_banks()
        app._populate_slots()
        destination = importplan.snapshot(bridge, banks.TG500)
        app._apply_snapshot_names(destination)
        assert view.slots[0].name == "Real000"
        assert "refreshed" in str(app.query_one("#status", Static).render())


def test_bank_highlight_after_slot_pane_teardown_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    app.current_bank_index = 1
    # A queued row-highlight from a replaced bank table can arrive after the
    # import has switched the pane away or the app is shutting down.
    monkeypatch.setattr(app, "query", lambda _selector: [])
    event: Any = SimpleNamespace(
        data_table=SimpleNamespace(id="bank-table"), cursor_row=0
    )
    app.on_data_table_row_highlighted(event)
    assert app.current_bank_index == 1


@pytest.mark.asyncio
async def test_import_focuses_the_written_bank_and_persists_the_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tg500 import livenames
    from tg500.importer import read_import
    from tg500ed.app import _Bank, _Slot

    saved: dict[str, str] = {}
    monkeypatch.setattr(livenames, "save", lambda names, path=None: saved.update(names))
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        voices = _Bank(
            "Int1 voices",
            "voice",
            "int1-voices",
            [_Slot(name="Init Vce") for _ in range(63)],
        )
        multi = _Bank(
            "Multi", "multi", "multi", [_Slot(name="Init Multi") for _ in range(16)]
        )
        app.banks = [multi, voices]
        app.current_bank_index = 0
        app._populate_banks()
        app._populate_slots()
        path = _raw_file(tmp_path / "rec.bin", ("Alpha", "Beta"))
        source = read_import(str(path))
        app._import_source = source
        app._import_target_bank = "int1-voices"
        plan = app._build_single_plan([(source.records[0], 3), (source.records[1], 4)])
        app.action_arm_write()
        assert app._import_plan_write(plan) is True
        # The import switched away from the Multi pane to the written bank.
        assert app.banks[app.current_bank_index] is voices
        assert voices.slots[3].name == "Alpha"
        assert voices.slots[4].name == "Beta"
        assert saved.get("int1-voices:003") == "Alpha"
        # Switching to the written bank recomposes the pane; on a loaded
        # runner the table can land a tick after the import call returns.
        table = None
        for _ in range(300):
            found = app.query("#slot-table")
            if len(found):
                table = found.first(DataTable)
                break
            await asyncio.sleep(0.01)
        assert table is not None
        assert table.get_row_at(3)[1] == "Alpha"


class SlowMemoryDevice(MemoryDevice):
    """MemoryDevice that spends time on each bulk dump, so a cancel can win."""

    delay = 0.15

    def send(self, frame: bytes) -> None:
        try:
            slow = messages.is_sysex(frame) and (
                messages.parse(frame).kind == messages.KIND_BULK_DUMP
            )
        except Exception:
            slow = False
        if slow:
            time.sleep(self.delay)
        super().send(frame)


@pytest.mark.asyncio
async def test_import_can_be_cancelled_between_records(tmp_path: Path) -> None:
    mem = SlowMemoryDevice(_all_records("Orig"))
    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    path = _raw_file(tmp_path / "many.bin", ("A", "B", "C", "D"))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_source = importer.read_import(str(path))
        app.action_arm_write()
        before = len(_writes(mem))
        app._start_import(bank="int1-voices", slot=0)
        for _ in range(80):
            if len(_writes(mem)) - before >= 1:
                break
            await asyncio.sleep(0.05)
        await pilot.press("escape")
        for _ in range(60):
            if not app._import_running:
                break
            await asyncio.sleep(0.1)
        assert not app._import_running
        writes = len(_writes(mem)) - before
        assert 0 < writes < 4
        assert "cancelled after" in str(app.query_one("#status").render())


def _g01_source() -> ImportSource:
    voice_data = bytearray(206)
    voice_data[dumps.NAME_SLICE] = dumps.encode_name("Dep")
    voice = SourceRecord(
        index=3,
        kind=dumps.VOICE,
        name="Dep",
        raw=bytes(voice_data),
        fmt=dumps.FMT_VOICE,
        mt=None,
        mn=3,
        device=None,
        source_bank="voice1",
        source_profile="sy85",
    )
    perf_data = bytearray(256)
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_memory_bank").set(perf_data, 0)
    bindings.binding("layer_memory").set(perf_data, 0)
    bindings.binding("layer_voice_number").set(perf_data, 3)
    bindings.binding("layer_switch").set(perf_data, 1)
    performance = SourceRecord(
        index=0,
        kind=dumps.PERFORMANCE,
        name="Root",
        raw=bytes(perf_data),
        fmt=dumps.FMT_PERF,
        mt=None,
        mn=0,
        device=None,
        source_bank="perf1",
        source_profile="sy85",
    )
    return ImportSource(
        path="synthetic.g01",
        container="g01",
        records=(voice, performance),
        device=None,
    )


@pytest.mark.asyncio
async def test_g01_plan_writes_dependencies_then_the_performance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    monkeypatch.setattr(
        importplan,
        "snapshot",
        lambda _device, profile: importplan.Destination.from_profile(profile, {}),
    )
    app._import_source = _g01_source()
    app._import_source_bank = "perf1"
    app._import_mode = "single"
    app._import_source_slot = 0
    plan = app._build_g01_plan("int1-performances", 0)
    assert [(step.kind, step.target.bank, step.target.slot) for step in plan.steps] == [
        ("voice", "int1-voices", 3),
        ("performance", "int1-performances", 0),
    ]

    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        mem.sent.clear()
        assert app._import_plan_write(plan) is True
        writes = _writes(mem)
        assert [(record.fmt, record.mt, record.mn) for record in writes] == [
            (dumps.FMT_VOICE, 0, 3),
            (dumps.FMT_PERF, 0, 0),
        ]
        refs = bundle.performance_references(writes[-1].data)
        assert (refs[0].bank, refs[0].number) == ("int1-voices", 3)


def _voice_payload(name: str, marker: int = 0) -> bytes:
    data = bytearray(206)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[0] = marker % 256
    return bytes(data)


class _ProgressSpy:
    """Records the progress callbacks ``_import_plan_write`` posts."""

    def __init__(self) -> None:
        self.statuses: list[str] = []
        self.steps: list[tuple[int, int, Any, str, int]] = []

    def set_status(self, text: str) -> None:
        self.statuses.append(str(text))

    def set_progress(
        self,
        done: int,
        total: int,
        slot: int | None = None,
        name: str = "",
        failures: int = 0,
    ) -> None:
        self.steps.append((done, total, slot, str(name), failures))


class _FailSlotOneDevice(MemoryDevice):
    """Refuses the bulk dump for voice slot 1, mid-sweep."""

    def send(self, frame: bytes) -> None:
        try:
            parsed = messages.parse(frame)
        except Exception:
            parsed = None
        if (
            parsed is not None
            and parsed.kind == messages.KIND_BULK_DUMP
            and parsed.mn == 1
        ):
            raise RuntimeError("boom on slot 01")
        super().send(frame)


@pytest.mark.asyncio
async def test_import_plan_write_skips_identical_step_and_reports_counts(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    same = _voice_payload("Orig003", marker=7)
    orig004 = _voice_payload("Orig004", marker=9)
    # Seed the fake unit with the stated baseline bytes, so the sparse
    # reviewed snapshot matches the live device it claims to document.
    mem.records[(dumps.FMT_VOICE, 0, 3)] = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, 3, same
    )
    mem.records[(dumps.FMT_VOICE, 0, 4)] = messages.bulk_dump(
        0, dumps.FMT_VOICE, 0, 4, orig004
    )
    destination = importplan.Destination.from_profile(
        banks.TG500,
        {"int1-voices": {3: same, 4: orig004}},
    )
    plan = importplan.ImportPlan(
        steps=(
            importplan.Step(
                kind=dumps.VOICE,
                target=importplan.Target("int1-voices", 3),
                data=same,
                source_bank="voice1",
                source_number=3,
                source_name="Orig003",
                root=True,
            ),
            importplan.Step(
                kind=dumps.VOICE,
                target=importplan.Target("int1-voices", 4),
                data=_voice_payload("Gamma004", marker=11),
                source_bank="voice1",
                source_number=4,
                source_name="Gamma",
                root=True,
            ),
        )
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = destination
        app._import_destination = destination
        app.action_arm_write()
        mem.sent.clear()
        progress = _ProgressSpy()
        assert app._import_plan_write(plan, progress=progress) is True
        for _ in range(200):
            if any("identical 1" in text for text in progress.statuses):
                break
            await pilot.pause()
            await asyncio.sleep(0.01)
        # The identical step sent no dump and added no undo entry.
        assert [(w.fmt, w.mt, w.mn) for w in _writes(mem)] == [
            (dumps.FMT_VOICE, 0, 4)
        ]
        assert app.session is not None
        assert len(app.session.log) == 1
        status = str(app.query_one("#status", Static).render())
        assert "written 1" in status
        assert "identical 1" in status
        assert "failed 0" in status
        assert "unattempted 0" in status
        assert "read back and verified" in status
        assert any("identical 1" in text for text in progress.statuses)


@pytest.mark.asyncio
async def test_import_plan_write_failure_mid_sweep_reports_counts_and_backup(
    tmp_path: Path,
) -> None:
    mem = _FailSlotOneDevice(_all_records("Orig"))
    bridge = Bridge(banks.TG500, mem, device_number=15)
    app = _make_app(bridge, tmp_path)
    destination = importplan.Destination.from_profile(banks.TG500, {})
    plan = importplan.ImportPlan(
        steps=tuple(
            importplan.Step(
                kind=dumps.VOICE,
                target=importplan.Target("int1-voices", slot),
                data=_voice_payload(f"{name}00{slot}", marker=slot + 1),
                source_bank="voice1",
                source_number=slot,
                source_name=name,
                root=True,
            )
            for slot, name in enumerate(("Alpha", "Beta", "Gamma"))
        )
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        app._plan_destination = destination
        app._import_destination = destination
        app.action_arm_write()
        assert app.backup is not None
        armed_directory = str(app.backup.directory)
        mem.sent.clear()
        progress = _ProgressSpy()
        assert app._import_plan_write(plan, progress=progress) is False
        # The import's one safety backup is the fresh preflight backup, not
        # the gate's arm backup a second dump used to replace it with.
        assert app._fresh_preflight_backup is not None
        backup_directory = str(app._fresh_preflight_backup.directory)
        assert backup_directory != armed_directory
        assert str(app.backup.directory) == backup_directory
        for _ in range(200):
            if any("failed 1" in text for text in progress.statuses):
                break
            await pilot.pause()
            await asyncio.sleep(0.01)
        assert [(w.fmt, w.mt, w.mn) for w in _writes(mem)] == [
            (dumps.FMT_VOICE, 0, 0)
        ]
        assert app.session is not None
        assert len(app.session.log) == 1
        status = str(app.query_one("#status", Static).render())
        assert "written 1" in status
        assert "identical 0" in status
        assert "failed 1" in status
        assert "unattempted 1" in status
        assert backup_directory in status
        assert "1 record(s) written before the failure" in status
        assert any(
            "failed 1" in text and backup_directory in text
            for text in progress.statuses
        )


@pytest.mark.asyncio
async def test_import_single_mapping_carries_destination_payloads(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.import_single import ImportSingleScreen

    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    # Slot 05 on the fake unit holds exactly these bytes (name + zeroes).
    path = _raw_file(tmp_path / "rec.bin", ("Orig005",))
    async with app.run_test() as pilot:
        await pilot.pause()
        app._import_path_chosen(str(path))
        await pilot.pause()
        await pilot.press("down", "down", "enter")  # Single / multiple
        await pilot.pause()
        await pilot.press("enter")  # first target bank starts the read
        for _ in range(500):
            if isinstance(app.screen, ImportSingleScreen):
                break
            await asyncio.sleep(0.01)
        assert isinstance(app.screen, ImportSingleScreen)
        await pilot.pause()
        screen = app.screen
        assert screen._slot_payloads is not None
        expected = dumps.parse_dump(mem.records[(dumps.FMT_VOICE, 0, 5)]).data
        assert screen._slot_payloads[5] == expected
        await pilot.press("5", "enter")
        await pilot.pause()
        table = screen.query_one("#source-table", DataTable)
        assert "identical" in str(table.get_row_at(0)[3])
