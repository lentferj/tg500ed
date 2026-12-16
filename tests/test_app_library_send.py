# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""A18: library send / preview / audition over a fake device.

Every write is gated: a locked gate sends nothing; an armed gate takes a full
safety backup first, writes through ``WriteSession`` with read-back, and keeps
an undo inverse.  Preview loads the (non-store) edit buffer and verifies.
Audition sends a short phrase.  No MIDI port is opened; names are invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport

from tg500 import backup, banks, dumps, messages, model
from tg500.bridge import Bridge
from tg500.undo import SessionGate
from tg500ed.app import Tg500edApp
from tg500ed.screens.library_send import (
    AppWriteGate,
    Tg500LibraryPreviewer,
    Tg500LibrarySender,
    _audition,
)
from vinsynlib.ui.library import (
    PREVIEW_MISMATCH,
    PREVIEW_REFUSED,
    PREVIEW_VERIFIED,
    SourceBank,
    SourceRow,
)

VOICE_BYTES = dumps.FORMATS[dumps.FMT_VOICE][1] or 206


def _voice_bytes(name: str = "Alpha") -> bytes:
    data = bytearray(VOICE_BYTES)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    return bytes(data)


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from a record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records: dict[tuple[str, int, int], bytes] = {
            (r.fmt, r.mt, r.mn): r.raw for r in records
        }

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))
        if not messages.is_sysex(frame):
            return  # e.g. audition note-on/off / CC123: not SysEx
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


def _record_for(target: backup.BackupTarget) -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"x{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records() -> list[dumps.Record]:
    return [_record_for(t) for t in backup.default_targets()]


def _memory_bridge(
    extra: list[dumps.Record] | None = None,
) -> tuple[Bridge, MemoryDevice]:
    mem = MemoryDevice(_all_records() + list(extra or []))
    bridge = Bridge(banks.TG500, mem, device_number=15)
    return bridge, mem


def _voice_row(name: str = "Alpha", slot: int | None = None) -> SourceRow:
    return SourceRow(
        name=name,
        record=_voice_bytes(name),
        kind=dumps.VOICE,
        slot=slot,
    )


def _bank(*rows: SourceRow) -> SourceBank:
    return SourceBank(label="test", rows=tuple(rows), library_selection=True)


def _writes(mem: MemoryDevice) -> list[dumps.Record]:
    out: list[dumps.Record] = []
    for frame in mem.sent:
        try:
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP:
                out.append(dumps.parse_dump(frame))
        except Exception:
            continue
    return out


def _make_app(device: Any, tmp_path: Path) -> Tg500edApp:
    return Tg500edApp(
        device=device,
        demo=False,
        port="fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )


# --- locked gate sends nothing ----------------------------------------------


@pytest.mark.asyncio
async def test_locked_gate_sends_nothing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        before = len(mem.sent)
        assert app.gate is None
        sender = Tg500LibrarySender(app)
        with pytest.raises(ValueError, match="reviewed import flow"):
            sender.send(_bank(_voice_row()))
        # no write frames emitted while the gate is locked
        assert _writes(mem) == []
        assert len(mem.sent) == before


@pytest.mark.asyncio
async def test_demo_sends_nothing(tmp_path: Path) -> None:
    from tg500ed.demo import DemoDevice

    app = Tg500edApp(
        device=DemoDevice(), demo=True, port="", config_path=str(tmp_path / "c.toml")
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        sender = Tg500LibrarySender(app)
        with pytest.raises(ValueError, match="reviewed import flow"):
            sender.send(_bank(_voice_row()))
        # nothing armed, nothing written
        assert app.session is None or getattr(app.session, "log", None) is None


# --- armed gate: backup + read-back + undo ----------------------------------


@pytest.mark.asyncio
async def test_armed_gate_sends_stored_slot_with_backup_and_undo(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        assert isinstance(app.gate, SessionGate)
        assert app.gate.armed
        mem.sent.clear()

        sender = Tg500LibrarySender(app)
        # The direct entry point refuses even with the gate armed: only the
        # reviewed import flow (mapping -> review -> fence) may write.
        with pytest.raises(ValueError, match="reviewed import flow"):
            sender.send(_bank(_voice_row("Gamma", slot=5)))
        assert _writes(mem) == []
        mem.sent.clear()
        sender.send_planned(_bank(_voice_row("Gamma", slot=5)))

        writes = _writes(mem)
        stored = [w for w in writes if w.mt != 127]
        assert stored, "no stored-slot write emitted"
        # stored write went to a writable voice bank slot
        w = stored[0]
        assert w.fmt == dumps.FMT_VOICE
        assert w.mt in (0, 3)  # int1 / int2
        assert w.mn == 5
        # read-back verification request was issued for the written slot
        assert any(
            messages.parse(f).kind == messages.KIND_BULK_REQUEST
            and messages.parse(f).mt == w.mt
            and messages.parse(f).mn == w.mn
            for f in mem.sent
        )
        # full safety backup taken first
        assert app.backup is not None
        assert Path(app.backup.directory).is_dir()
        assert (
            (Path(app.backup.directory) / "manifest.json").is_file()
            or (Path(app.backup.directory) / app.backup.manifest_path.name).is_file()
            or app.backup.manifest_path.is_file()
        )
        assert app.backup.entries
        # undo inverse kept
        assert app.session is not None
        assert len(app.session.log) == 1
        entry = app.session.log.last
        assert entry is not None
        assert entry.after.mn == w.mn


# --- preview: load edit buffer + verify -------------------------------------


@pytest.mark.asyncio
async def test_preview_loads_edit_buffer_and_verifies(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        assert app.gate.armed
        mem.sent.clear()

        result = Tg500LibraryPreviewer(app).preview(_voice_bytes("Gamma"), dumps.VOICE)
        assert result.outcome == PREVIEW_VERIFIED
        assert result.played is False
        writes = _writes(mem)
        assert len(writes) == 1
        w = writes[0]
        assert w.mt == 127  # edit buffer, not a stored slot
        assert w.mn == 0
        assert w.fmt == dumps.FMT_VOICE
        # read back
        assert any(
            messages.parse(f).kind == messages.KIND_BULK_REQUEST for f in mem.sent
        )


@pytest.mark.asyncio
async def test_preview_refused_when_locked(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        before = len(mem.sent)
        result = Tg500LibraryPreviewer(app).preview(_voice_bytes(), dumps.VOICE)
        assert result.outcome == PREVIEW_REFUSED
        assert len(mem.sent) == before  # nothing sent


@pytest.mark.asyncio
async def test_preview_mismatch_reported(tmp_path: Path) -> None:
    _bridge, _mem = _memory_bridge()

    class Corrupt(MemoryDevice):
        def send(self, frame: bytes) -> None:
            # answer read-back with one flipped byte
            if not messages.is_sysex(frame):
                self.sent.append(bytes(frame))
                return
            parsed = messages.parse(frame)
            if (
                parsed.kind == messages.KIND_BULK_REQUEST
                and parsed.mt == 127
                and parsed.fmt is not None
                and parsed.mn is not None
            ):
                stored = self.records.get((parsed.fmt, parsed.mt, parsed.mn))
                if stored is not None:
                    bad = messages.parse(stored)
                    raw = bytearray(bad.data or b"")
                    raw[0] ^= 0x01
                    self.enqueue(
                        messages.bulk_dump(
                            0,
                            bad.fmt or parsed.fmt,
                            bad.mt if bad.mt is not None else parsed.mt,
                            bad.mn if bad.mn is not None else parsed.mn,
                            bytes(raw),
                        )
                    )
                    self.sent.append(bytes(frame))
                    return
            super().send(frame)

    mem2 = Corrupt(_all_records())
    bridge2 = Bridge(banks.TG500, mem2, device_number=15)
    app = _make_app(bridge2, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        result = Tg500LibraryPreviewer(app).preview(_voice_bytes("Gamma"), dumps.VOICE)
        assert result.outcome == PREVIEW_MISMATCH


# --- audition ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_preview_autoplay_auditions_short_phrase(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        app.channel = 2
        mem.sent.clear()

        previewer = Tg500LibraryPreviewer(app, autoplay=lambda: True)
        result = previewer.preview(_voice_bytes("Gamma"), dumps.VOICE)
        assert result.outcome == PREVIEW_VERIFIED
        assert result.played is True

        ch = 2
        note_ons = [f for f in mem.sent if len(f) == 3 and f[0] == (0x90 | ch)]
        note_offs = [f for f in mem.sent if len(f) == 3 and f[0] == (0x80 | ch)]
        assert note_ons and note_offs  # a short phrase
        # all-notes-off in finally
        assert any(f == bytes((0xB0 | ch, 123, 0)) for f in mem.sent)


@pytest.mark.asyncio
async def test_preview_accepts_the_shared_screens_play_keyword(tmp_path: Path) -> None:
    """vinsynlib's screen calls ``preview(record, kind, play=<auto-play>)``."""
    bridge, _mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        previewer = Tg500LibraryPreviewer(app, autoplay=lambda: True)
        silent = previewer.preview(_voice_bytes("Gamma"), dumps.VOICE, play=False)
        assert silent.outcome == PREVIEW_VERIFIED
        assert silent.played is False
        loud = Tg500LibraryPreviewer(app).preview(
            _voice_bytes("Gamma"), dumps.VOICE, play=True
        )
        assert loud.played is True


def test_audition_sends_notes_and_all_off() -> None:
    mem = FakeTransport()
    _audition(mem, 0)
    assert any(f[0] == 0x90 for f in mem.sent)
    assert any(f[0] == 0x80 for f in mem.sent)
    assert bytes((0xB0, 123, 0)) in mem.sent


@pytest.mark.asyncio
async def test_library_send_reuses_the_shared_session(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        before = app.session
        assert before is not None
        Tg500LibrarySender(app).send_planned(_bank(_voice_row("Shared", slot=5)))
        assert app.session is before
        # A targeted safety copy of the one slot, not a whole-unit dump.
        assert app.backup is not None
        assert len(app.backup.entries) == 1
        assert app.backup.entries[0].index == 5


@pytest.mark.asyncio
async def test_library_send_refuses_an_overrun_before_any_write(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    rows = [_voice_row(f"Row{i:03d}") for i in range(64)]
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")  # `w`
        await pilot.pause()
        mem.sent.clear()
        with pytest.raises(ValueError):
            Tg500LibrarySender(app).send_planned(_bank(*rows))
        assert _writes(mem) == []


# --- write-gate shim + screen wiring ----------------------------------------


@pytest.mark.asyncio
async def test_write_gate_shim_protocol(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        shim = AppWriteGate(app)
        assert shim.armed is False
        assert shim.check() is not None  # locked -> refusal
        assert "locked" in shim.describe().lower()
        await pilot.press("w")  # `w`
        await pilot.pause()
        assert shim.armed is True
        assert shim.check() is None
        assert "armed" in shim.describe().lower()


@pytest.mark.asyncio
async def test_library_screen_wired_with_sender_and_previewer(tmp_path: Path) -> None:
    from vinsynlib.ui.library import LibraryScreen

    bridge, _mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app._open_library()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LibraryScreen)
        assert screen._send_handler is not None
        assert screen._previewer is not None
        assert isinstance(screen._previewer, Tg500LibraryPreviewer)
        assert isinstance(screen._write_gate, AppWriteGate)


@pytest.mark.asyncio
async def test_library_send_warns_about_missing_performance_dependencies(
    tmp_path: Path,
) -> None:
    bridge, _mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    data = bytearray(256)
    data[dumps.NAME_SLICE] = dumps.encode_name("LonePerf")
    bindings = model.PERF_BINDINGS[1]
    bindings.binding("layer_memory_bank").set(data, 0)
    bindings.binding("layer_memory").set(data, 0)
    bindings.binding("layer_voice_number").set(data, 3)
    bindings.binding("layer_switch").set(data, 1)
    row = SourceRow(
        name="LonePerf",
        record=bytes(data),
        kind="performance",
        slot=0,
        source_kind="raw",
        source_path="perf.syx",
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("w")
        await pilot.pause()
        Tg500LibrarySender(app).send_planned(_bank(row))
        status = str(app.query_one("#status").render())
        assert "dependency warning" in status
        assert "int1-voices 03" in status
        assert "not in this selection" in status


# --- unique destination slots ------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_source_slots_get_distinct_destinations(
    tmp_path: Path,
) -> None:
    from tg500ed.screens.library_send import _write_rows

    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    rows = [_voice_row("Row0", slot=0), _voice_row("Row1", slot=0)]
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        mem.sent.clear()
        result = _write_rows(app, rows)
        stored = _writes(mem)
        assert result["slots"] == [0, 1]
        assert {record.mn for record in stored} == {0, 1}


@pytest.mark.asyncio
async def test_source_slot_outside_the_bank_falls_back(tmp_path: Path) -> None:
    from tg500ed.screens.library_send import _write_rows

    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        mem.sent.clear()
        result = _write_rows(app, [_voice_row("Outside", slot=999)])
        assert result["slots"] == [0]
        assert [record.mn for record in _writes(mem)] == [0]


@pytest.mark.asyncio
async def test_selection_larger_than_the_bank_writes_nothing(tmp_path: Path) -> None:
    from tg500ed.screens.library_send import _write_rows

    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    count = banks.bank(banks.TG500, "int1-voices").count
    rows = [_voice_row(f"Row{index}") for index in range(count + 1)]
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        mem.sent.clear()
        with pytest.raises(ValueError, match="refusing to write"):
            _write_rows(app, rows)
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_distinct_source_slots_keep_their_own(tmp_path: Path) -> None:
    from tg500ed.screens.library_send import _write_rows

    bridge, mem = _memory_bridge()
    app = _make_app(bridge, tmp_path)
    rows = [_voice_row("Row0", slot=3), _voice_row("Row1", slot=5)]
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_arm_write()
        mem.sent.clear()
        result = _write_rows(app, rows)
        assert result["slots"] == [3, 5]
        assert {record.mn for record in _writes(mem)} == {3, 5}
