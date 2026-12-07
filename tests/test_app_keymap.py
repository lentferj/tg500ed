# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors

"""A26b1: key-driven keymap regression tests for the A17-A25 bindings.

Every test drives the real application shell through ``run_test()``, presses
the key with ``pilot.press(...)``, and asserts the key reaches the intended
handler.  No MIDI port is opened: a fake in-memory transport answers bulk
requests from an invented record store, and no byte is written to any unit.
Names are invented; no real hardware names appear.  No native Textual
``Footer`` is added.  No existing test file is rewritten.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fake_midi import FakeTransport
from textual.widgets import Footer

from tg500 import backup, banks, dumps, messages
from tg500.bridge import Bridge
from tg500ed.app import Tg500edApp

VOICE_FMT = "0065VC"


def _record_for(target: backup.BackupTarget, name: str = "x") -> dumps.Record:
    length = dumps.FORMATS[target.fmt][1] or 206
    data = bytearray(length)
    data[dumps.NAME_SLICE] = dumps.encode_name(f"{name}{target.index:03d}")
    frame = messages.bulk_dump(0, target.fmt, target.mt, target.mn, bytes(data))
    return dumps.parse_dump(frame)


def _all_records(name: str = "x") -> list[dumps.Record]:
    return [_record_for(t, name) for t in backup.default_targets()]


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


def _memory_bridge(name: str = "x") -> tuple[Any, MemoryDevice]:
    mem = MemoryDevice(_all_records(name))
    bridge: Any = Bridge(banks.TG500, mem, device_number=15)
    return bridge, mem


@pytest.fixture
def live_app(tmp_path: Path) -> Tg500edApp:
    bridge, _mem = _memory_bridge("Alpha")
    app = Tg500edApp(
        device=bridge,
        demo=False,
        port="fake",
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "library.db"),
    )
    return app


def _spy(monkeypatch: pytest.MonkeyPatch, app: Tg500edApp, name: str) -> list[Any]:
    """Record calls to ``app.<name>`` and still run the real handler."""
    calls: list[Any] = []
    original = getattr(app, name)

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return original(*args, **kwargs)

    monkeypatch.setattr(app, name, spy)
    return calls


async def _ready(app: Tg500edApp, pilot: Any) -> None:
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()


# --- A17: sysex library + dedupe -------------------------------------------


@pytest.mark.asyncio
async def test_main_legend_shows_the_command_keys(live_app: Tg500edApp) -> None:
    from tg500ed.ui.legend import BrowserLegend

    async with live_app.run_test() as pilot:
        await pilot.pause()
        legend = live_app.query_one(BrowserLegend)
        blocks = legend.blocks
        for hint in (
            "I import",
            "L library",
            "D dedupe",
            "x effects",
            "s send",
            "o store",
            "W wave RAM",
            "N init",
            "ctrl+e export",
            "E export bank",
            "ctrl+o remote",
            "/ search",
            "? help",
        ):
            assert hint in blocks
        assert legend.MAX_LINES >= 3


@pytest.mark.asyncio
async def test_key_L_reaches_library(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_library")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("L")
        await pilot.pause()
        assert calls
        assert not list(live_app.screen.query(Footer))


@pytest.mark.asyncio
async def test_key_D_reaches_dedupe(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_dedupe")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("D")
        await pilot.pause()
        assert calls


# --- A18: library send / preview / audition shares the armed gate ----------


@pytest.mark.asyncio
async def test_key_w_reaches_arm_write(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_arm_write")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("w")
        await pilot.pause()
        assert calls


# --- A19: backup / restore --------------------------------------------------


@pytest.mark.asyncio
async def test_key_b_reaches_backup(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_backup")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("b")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_R_reaches_restore(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_restore")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("R")
        await pilot.pause()
        assert calls


# --- A20: undo + write gate -------------------------------------------------


@pytest.mark.asyncio
async def test_key_u_reaches_undo(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_undo")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("u")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_U_reaches_undo_all(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_undo_all")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("U")
        await pilot.pause()
        assert calls


# --- A21: favourites / rating / tags / notes / filters ----------------------


@pytest.mark.asyncio
async def test_key_f_reaches_toggle_favourite(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_toggle_favourite")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("f")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_asterisk_reaches_edit_rating(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_edit_rating")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("*")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_t_reaches_edit_tags(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_edit_tags")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("t")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_n_reaches_edit_note(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_edit_note")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("n")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_F_reaches_cycle_favourites(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_cycle_favourites")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("F")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_v_reaches_cycle_favourites(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_cycle_favourites")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("v")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_V_reaches_rating_filter(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_rating_filter")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("V")
        await pilot.pause()
        assert calls


# --- A22: search fields / filters share the same keymap --------------------
# (A22 adds `S`/`C`; the listed A26b1 keys include `v`/`V`, covered above.)


# --- A23: init -------------------------------------------------------------


@pytest.mark.asyncio
async def test_key_N_reaches_init(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_init")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("N")
        await pilot.pause()
        assert calls


# --- A24: remote panel -----------------------------------------------------


@pytest.mark.asyncio
async def test_key_ctrl_o_reaches_remote(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_remote")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("ctrl+o")
        await pilot.pause()
        assert calls


# --- A25: export / send / store --------------------------------------------


@pytest.mark.asyncio
async def test_key_ctrl_e_reaches_export(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_export")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("ctrl+e")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_e_reaches_the_editor(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_open_editor")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("e")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_E_reaches_export_bank(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_export_bank")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("E")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_s_reaches_send(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_send")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("s")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_o_reaches_store(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_store")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("o")
        await pilot.pause()
        assert calls


@pytest.mark.asyncio
async def test_key_ctrl_n_reaches_init_bank(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_init_bank")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("ctrl+n")
        await pilot.pause()
        assert calls


# --- import reaches its handler (A13/A16; listed for the A26b1 keymap) -----


@pytest.mark.asyncio
async def test_key_I_reaches_import(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _spy(monkeypatch, live_app, "action_import")
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("I")
        await pilot.pause()
        assert calls


# --- `g`: no A17-A25 binding; key-driven no-op regression guard ------------

_A17_A25_ACTIONS = (
    "action_library",
    "action_dedupe",
    "action_arm_write",
    "action_backup",
    "action_restore",
    "action_undo",
    "action_undo_all",
    "action_toggle_favourite",
    "action_edit_rating",
    "action_edit_tags",
    "action_edit_note",
    "action_cycle_favourites",
    "action_rating_filter",
    "action_init",
    "action_remote",
    "action_export",
    "action_export_bank",
    "action_send",
    "action_store",
    "action_import",
)


@pytest.mark.asyncio
async def test_key_g_reaches_no_handler(
    live_app: Tg500edApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``g`` is not a bound key: it reaches no A17-A25 handler, no crash."""
    calls: list[str] = []
    for name in _A17_A25_ACTIONS:
        original = getattr(live_app, name)

        def make_spy(action_name: str, wrapped: Any) -> Any:
            def spy(*args: Any, **kwargs: Any) -> Any:
                calls.append(action_name)
                return wrapped(*args, **kwargs)

            return spy

        monkeypatch.setattr(live_app, name, make_spy(name, original))
    async with live_app.run_test() as pilot:
        await _ready(live_app, pilot)
        await pilot.press("g")
        await pilot.pause()
        assert calls == []
