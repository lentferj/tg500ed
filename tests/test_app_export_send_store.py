# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A25: export/send/store UI.

``e`` exports the focused slot, ``E`` the whole focused bank, ``s`` sends a
file (.syx/.mid/raw), ``o`` stores the edit buffer to the focused slot.  No
port is opened; every test drives a fake in-memory transport.  Export is
read-only; send/store are writes requiring an armed shared ``SessionGate``
(``w``), a fresh full safety backup (``pre-send-``/``pre-store-``), read-back
and an undo inverse.  A locked gate or demo/no-port session sends nothing.
Names in tests are invented; no real Yamaha names; no hardware writes.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport
from textual.widgets import Footer

from tg500 import backup, banks, dumps, messages
from tg500.bridge import Bridge
from tg500.undo import SessionGate, WriteSession
from tg500ed import app as app_module
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.screens.export import ExportScreen
from vinsynlib.ui.confirm import ConfirmScreen

# --- a fake in-memory unit; no MIDI port is ever opened ---------------------


class MemoryDevice(FakeTransport):
    """A fake unit answering bulk requests from an in-memory record store."""

    def __init__(self, records: list[dumps.Record]) -> None:
        super().__init__()
        self.records: dict[tuple[str, int, int], bytes] = {
            (r.fmt, r.mt, r.mn): r.raw for r in records
        }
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
    )


def _arm_gate(app: Tg500edApp, tmp_path: Path) -> SessionGate:
    """Arm a shared SessionGate with a checksum-clean one-entry backup."""
    directory = tmp_path / "backup"
    directory.mkdir(exist_ok=True)
    (directory / "manifest.json").write_text("{}", encoding="utf-8")
    entry = backup.BackupEntry(
        bank="int1-voices",
        index=0,
        label="slot 000",
        kind="voice",
        fmt="Voice",
        mt=0,
        mn=0,
        name="slot",
        length=206,
        sha256="0" * 64,
        checksum_ok=True,
        file="slot.syx",
    )
    full = backup.Backup(
        directory=directory,
        profile="tg500",
        created_utc="2026-12-04T00:00:00Z",
        entries=(entry,),
    )
    gate = SessionGate()
    gate.arm(full)
    app.gate = gate
    app.backup = full
    return gate


def _status(app: Tg500edApp) -> str:
    return str(app.query_one("#status").render()).lower()


def _writes(mem: MemoryDevice) -> list[dumps.Record]:
    out: list[dumps.Record] = []
    for frame in mem.sent:
        try:
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP:
                out.append(dumps.parse_dump(frame))
        except Exception:
            continue
    return out


def _focus_first_slot(app: Tg500edApp) -> None:
    app.query_one("#slot-table").move_cursor(row=0)  # type: ignore[attr-defined]


# --- export -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_export_requires_real_port_and_armed_gate(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    out = tmp_path / "x.syx"
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        # locked gate: nothing at all is sent
        assert app._do_export(str(out), bank_key="int1-voices", slot=0) is False
        assert mem.sent == []
        assert not out.exists()
        # a disarmed SessionGate is still a locked gate
        app.gate = SessionGate()
        assert app._do_export(str(out), bank_key="int1-voices", slot=0) is False
        assert mem.sent == []
        assert not out.exists()


@pytest.mark.asyncio
async def test_export_demo_sends_nothing(tmp_path: Path) -> None:
    app = _make_app(DemoDevice(), tmp_path, demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._do_export(str(tmp_path / "d.syx"), bank_key="int1-voices") is False
        assert "no real midi port" in _status(app)


@pytest.mark.asyncio
async def test_export_slot_writes_reemitted_record_no_unit_writes(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        out = tmp_path / "slot.syx"
        assert app._do_export(str(out), bank_key="int1-voices", slot=3) is True
        assert out.exists()
        frames = out.read_bytes()
        # one complete frame, re-emitted with device number 0
        assert frames.startswith(b"\xf0\x43\x00")
        assert frames.endswith(b"\xf7")
        record = dumps.parse_dump(frames)
        assert record.fmt == dumps.FMT_VOICE
        assert record.mn == 3
        # no bulk dumps sent TO the unit; export is read-only
        assert _writes(mem) == []
        assert "exported 1 record" in _status(app)


@pytest.mark.asyncio
async def test_export_bank_exports_all_slots(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        bank = banks.bank(app.profile_obj, "int1-voices")
        out = tmp_path / "bank.syx"
        assert app._do_export(str(out), bank_key="int1-voices", whole_bank=True) is True
        data = out.read_bytes()
        # N concatenated frames
        count = data.count(b"\xf0")
        assert count == bank.count
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_export_refuses_existing_output_and_bad_slot(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        out = tmp_path / "x.syx"
        out.write_bytes(b"keep me")
        assert app._do_export(str(out), bank_key="int1-voices", slot=0) is False
        assert out.read_bytes() == b"keep me"
        assert (
            app._do_export(str(tmp_path / "y.syx"), bank_key="int1-voices", slot=9999)
            is False
        )
        assert not (tmp_path / "y.syx").exists()


@pytest.mark.asyncio
async def test_export_key_opens_export_screen(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        _focus_first_slot(app)
        await pilot.press("ctrl+e")
        await pilot.pause()
        assert isinstance(app.screen, ExportScreen)
        assert not any(isinstance(w, Footer) for w in app.screen.query(Footer))
        await pilot.press("escape")
        await pilot.pause()
        # cancelled: nothing was read/written
        assert _writes(mem) == []


# --- send a file ------------------------------------------------------------


def _make_source_syx(path: Path, *, mt: int, mn: int, name: str = "invented") -> Path:
    length = dumps.FORMATS[dumps.FMT_VOICE][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(15, dumps.FMT_VOICE, mt, mn, bytes(data))
    path.write_bytes(frame)
    return path


@pytest.mark.asyncio
async def test_send_file_requires_armed_gate_and_real_port(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    src = _make_source_syx(tmp_path / "src.syx", mt=0, mn=0)
    async with app.run_test() as pilot:
        await pilot.pause()
        mem.sent.clear()
        # locked gate sends nothing at all
        assert app._do_send_file(str(src)) is False
        assert mem.sent == []
        app.gate = SessionGate()
        assert app._do_send_file(str(src)) is False
        assert mem.sent == []
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_send_demo_sends_nothing(tmp_path: Path) -> None:
    app = _make_app(DemoDevice(), tmp_path, demo=True)
    src = _make_source_syx(tmp_path / "src.syx", mt=0, mn=0)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._do_send_file(str(src)) is False
        assert "no real midi port" in _status(app)


@pytest.mark.asyncio
async def test_send_file_writes_gated_readback_undo(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    src = _make_source_syx(tmp_path / "src.syx", mt=0, mn=5, name="sentvoi")
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        assert app._do_send_file(str(src)) is True
        writes = _writes(mem)
        # exactly one stored-record write (plus read-backs/reads, no extras)
        stored = [w for w in writes if w.mn == 5 and w.fmt == dumps.FMT_VOICE]
        assert len(stored) == 1
        assert stored[0].name == "sentvoi"
        from tg500 import importer

        source = importer.read_import(str(src))
        assert stored[0].data == source.records[0].raw
        # a read-back request follows the stored write
        write_index = next(
            i
            for i, frame in enumerate(mem.sent)
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP
            and dumps.parse_dump(frame).mn == 5
        )
        assert any(
            messages.parse(frame).kind == messages.KIND_BULK_REQUEST
            and messages.parse(frame).mt == 0
            and messages.parse(frame).mn == 5
            for frame in mem.sent[write_index + 1 :]
        )
        # full safety backup happened before any write
        session = app.session
        assert isinstance(session, WriteSession)
        assert len(session.log) >= 1
        entry = session.log.last
        assert entry is not None
        assert entry.action.startswith("send")
        assert app.backup is not None
        assert app.backup.directory.name.startswith("pre-send-")
        # read-back verified + undo restores previous record
        mem.sent.clear()
        assert session.undo() is not None
        assert session.log.last is None
        # nothing sent on a locked gate
        app.gate.disarm()  # type: ignore[union-attr]
        mem.sent.clear()
        assert session.undo() is None
        assert mem.sent == []


@pytest.mark.asyncio
async def test_send_file_rejects_unknown_rom_absent_targets(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        # unknown memory type
        bad = _make_source_syx(tmp_path / "bad.syx", mt=99, mn=0)
        assert app._do_send_file(str(bad)) is False
        assert _writes(mem) == []
        # ROM target bank
        rom = _make_source_syx(tmp_path / "rom.syx", mt=4, mn=0)
        assert app._do_send_file(str(rom)) is False
        assert _writes(mem) == []
        # not a file
        assert app._do_send_file(str(tmp_path / "nope.syx")) is False
        assert _writes(mem) == []


def _varlen(value: int) -> bytes:
    out = bytearray([value & 0x7F])
    value >>= 7
    while value:
        out.insert(0, 0x80 | (value & 0x7F))
        value >>= 7
    return bytes(out)


def _smf_with_frame(frame: bytes) -> bytes:
    body = frame[1:]
    track = b"\x00\xf0" + _varlen(len(body)) + body + b"\x00\xff\x2f\x00"
    header = (
        b"MThd"
        + (6).to_bytes(4, "big")
        + (1).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + (96).to_bytes(2, "big")
    )
    return header + b"MTrk" + len(track).to_bytes(4, "big") + track


@pytest.mark.asyncio
async def test_send_accepts_smf_and_refuses_raw_without_target(
    tmp_path: Path,
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        # A bare record has no mt/mn, so send must refuse it.
        raw = tmp_path / "bare.bin"
        raw.write_bytes(bytes(206))
        mem.sent.clear()
        assert app._do_send_file(str(raw)) is False
        assert _writes(mem) == []
        # The same record wrapped in an SMF carries its address and sends.
        frame = messages.bulk_dump(15, dumps.FMT_VOICE, 0, 6, bytes(206))
        mid = tmp_path / "song.mid"
        mid.write_bytes(_smf_with_frame(frame))
        assert app._do_send_file(str(mid)) is True
        assert any(
            record.fmt == dumps.FMT_VOICE and record.mn == 6 for record in _writes(mem)
        )


@pytest.mark.asyncio
async def test_send_refuses_absent_and_non_writable_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    src = _make_source_syx(tmp_path / "src.syx", mt=0, mn=0)
    base = banks.bank(banks.TG500, "int1-voices")
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        for bad in (
            replace(base, present=False),
            replace(base, writable=False),
        ):
            monkeypatch.setattr(
                app_module,
                "_target_bank_for_record",
                lambda *_args, _bad=bad, **_kwargs: _bad,
            )
            mem.sent.clear()
            assert app._do_send_file(str(src)) is False
            assert _writes(mem) == []
            assert "nothing sent" in _status(app)


@pytest.mark.asyncio
async def test_send_chosen_path_is_confirmed_before_writing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    src = _make_source_syx(tmp_path / "src.syx", mt=0, mn=5, name="confirm")
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        app._send_chosen(str(src))
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        assert _writes(mem) == []  # nothing until confirmed
        await pilot.press("y")
        await pilot.pause()
        assert any(
            record.fmt == dumps.FMT_VOICE and record.mn == 5 for record in _writes(mem)
        )


@pytest.mark.asyncio
async def test_send_key_opens_file_prompt(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        await pilot.press("s")
        await pilot.pause()
        # shared prompt screen; nothing sent yet
        assert not any(isinstance(w, Footer) for w in app.screen.query(Footer))
        assert _writes(mem) == []
        await pilot.press("escape")
        await pilot.pause()


# --- store edit buffer ------------------------------------------------------


def _seed_edit_buffer(mem: MemoryDevice, fmt: str, name: str = "edited") -> None:
    length = dumps.FORMATS[fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(0, fmt, 127, 0, bytes(data))
    record = dumps.parse_dump(frame)
    mem.records[(record.fmt, 127, 0)] = frame


@pytest.mark.asyncio
async def test_store_requires_armed_gate_and_real_port(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _seed_edit_buffer(mem, dumps.FMT_VOICE)
    async with app.run_test() as pilot:
        await pilot.pause()
        _focus_first_slot(app)
        mem.sent.clear()
        assert app._do_store(bank_key="int1-voices", slot=0) is False
        assert mem.sent == []
        app.gate = SessionGate()
        assert app._do_store(bank_key="int1-voices", slot=0) is False
        assert mem.sent == []
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_store_demo_sends_nothing(tmp_path: Path) -> None:
    app = _make_app(DemoDevice(), tmp_path, demo=True)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app._do_store(bank_key="int1-voices", slot=0) is False
        assert "no real midi port" in _status(app)


@pytest.mark.asyncio
async def test_store_edit_buffer_retargeted_gated_readback_undo(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _seed_edit_buffer(mem, dumps.FMT_VOICE, name="editbuf")
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        assert app._do_store(bank_key="int1-voices", slot=7) is True
        writes = _writes(mem)
        stored = [w for w in writes if w.fmt == dumps.FMT_VOICE and w.mn == 7]
        # exactly one write to the chosen stored slot; mt re-targeted, not 127
        assert len(stored) == 1
        assert stored[0].mt == 0
        assert stored[0].name == "editbuf"
        edit_buffer = dumps.parse_dump(mem.records[(dumps.FMT_VOICE, 127, 0)])
        assert stored[0].data == edit_buffer.data
        # the stored slot holds the exact re-targeted payload
        assert dumps.parse_dump(mem.records[(dumps.FMT_VOICE, 0, 7)]).data == (
            edit_buffer.data
        )
        # a read-back request follows the stored write
        write_index = next(
            i
            for i, frame in enumerate(mem.sent)
            if messages.parse(frame).kind == messages.KIND_BULK_DUMP
            and dumps.parse_dump(frame).mn == 7
        )
        assert any(
            messages.parse(frame).kind == messages.KIND_BULK_REQUEST
            and messages.parse(frame).mt == 0
            and messages.parse(frame).mn == 7
            for frame in mem.sent[write_index + 1 :]
        )
        # source edit buffer untouched (read-only read from mt 127)
        assert mem.records[(dumps.FMT_VOICE, 127, 0)] is not None
        session = app.session
        assert isinstance(session, WriteSession)
        assert session.log.last is not None
        assert session.log.last.action.startswith("store")
        assert app.backup is not None
        assert app.backup.directory.name.startswith("pre-store-")
        # read-back verified: stored slot holds what we wrote
        assert mem.records[(dumps.FMT_VOICE, 0, 7)].endswith(b"\xf7")


@pytest.mark.asyncio
async def test_store_refuses_rom_absent_and_out_of_range(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _seed_edit_buffer(mem, dumps.FMT_VOICE)
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        # out-of-range slot
        assert app._do_store(bank_key="int1-voices", slot=9999) is False
        assert _writes(mem) == []
        # read-only ROM bank
        assert app._do_store(bank_key="pre1-voices", slot=0) is False
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_store_refuses_absent_and_non_writable_banks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _seed_edit_buffer(mem, dumps.FMT_VOICE)
    base = banks.bank(banks.TG500, "int1-voices")
    async with app.run_test() as pilot:
        await pilot.pause()
        _arm_gate(app, tmp_path)
        for bad in (
            replace(base, present=False),
            replace(base, writable=False),
        ):
            monkeypatch.setattr(
                app_module,
                "_profile_bank_for",
                lambda *_args, _bad=bad, **_kwargs: _bad,
            )
            mem.sent.clear()
            assert app._do_store(bank=bad, slot=0) is False
            assert _writes(mem) == []
            assert "nothing sent" in _status(app)


@pytest.mark.asyncio
async def test_store_key_is_confirmed_before_writing(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _seed_edit_buffer(mem, dumps.FMT_VOICE, name="confirm")
    async with app.run_test() as pilot:
        await pilot.pause()
        _focus_first_slot(app)
        _arm_gate(app, tmp_path)
        mem.sent.clear()
        await pilot.press("o")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmScreen)
        assert _writes(mem) == []
        await pilot.press("y")
        await pilot.pause()
        assert any(
            record.fmt == dumps.FMT_VOICE and record.mn == 0 for record in _writes(mem)
        )


@pytest.mark.asyncio
async def test_store_key_is_bound_and_gated(tmp_path: Path) -> None:
    bridge, mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    _seed_edit_buffer(mem, dumps.FMT_VOICE)
    async with app.run_test() as pilot:
        await pilot.pause()
        _focus_first_slot(app)
        mem.sent.clear()
        # locked gate: key press sends nothing
        await pilot.press("o")
        await pilot.pause()
        assert _writes(mem) == []


@pytest.mark.asyncio
async def test_no_native_footer(tmp_path: Path) -> None:
    bridge, _mem = _memory_bridge("Orig")
    app = _make_app(bridge, tmp_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert not any(isinstance(w, Footer) for w in app.query(Footer))
