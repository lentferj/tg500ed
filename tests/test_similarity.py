# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Similar-sounds scoring, and the dedupe screen's review-only view of it."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from textual.coordinate import Coordinate
from textual.widgets import DataTable, Static

from tg500 import dumps, similarity, syxdb, waveassets
from tg500ed.app import Tg500edApp
from tg500ed.demo import DemoDevice
from tg500ed.recorddetail import RecordDetailScreen
from vinsynlib.ui.dedupe import DedupeScreen


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's default config path is relative to the working directory.

    These tests press ``a``/``p``, which save the library's toggles, and the
    screen reads them back; run in a scratch directory so neither touches (or
    depends on) the developer's own ``config.toml``.
    """
    monkeypatch.chdir(tmp_path)


TOTAL_LEVEL = 117
WAVE_BANK = 119
WAVE_HI, WAVE_LO = 120, 121
CARD_BANK = 81
CARD_ID_HI, CARD_ID_LO = 82, 83
AEG_MODE = 149


def _voice(name: str = "Base", **changes: int) -> bytes:
    """A valid preset-wave voice with its level up; ``changes`` set bytes."""
    data = bytearray(DemoDevice().voice)
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    data[WAVE_BANK] = 0
    data[WAVE_HI], data[WAVE_LO] = 0, 10
    data[TOTAL_LEVEL] = 127
    for offset, value in changes.items():
        data[int(offset.removeprefix("b"))] = value
    return bytes(data)


def _row(ident: int, data: bytes, digest: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=ident,
        kind="voice",
        record=data,
        name=f"V{ident}",
        sound_digest=digest if digest is not None else f"d{ident}",
    )


# --- scoring -----------------------------------------------------------------


def test_identical_voices_have_no_distance() -> None:
    distance, differences = similarity.compare_voices(_voice(), _voice())
    assert (distance, differences) == (0.0, ())


def test_the_name_is_not_compared() -> None:
    distance, _ = similarity.compare_voices(_voice("Alpha"), _voice("Zulu"))
    assert distance == 0.0


def test_a_level_change_is_cheap_and_a_choice_change_is_not() -> None:
    level, level_diffs = similarity.compare_voices(
        _voice(), _voice(**{f"b{TOTAL_LEVEL}": 105})
    )
    mode, mode_diffs = similarity.compare_voices(
        _voice(**{f"b{AEG_MODE}": 0}), _voice(**{f"b{AEG_MODE}": 0x40})
    )
    assert 0 < level < 1
    assert [d.name for d in level_diffs] == ["voice total level"]
    assert (level_diffs[0].a, level_diffs[0].b) == ("127", "105")
    assert mode >= 5
    assert mode_diffs[0].name == "aeg mode"
    assert mode > level


def test_an_out_of_range_value_is_flagged_not_guessed() -> None:
    # MC1 cutoff range: a zero pair does not decode, which real libraries hold.
    good = _voice(b87=1, b88=20)
    bad = _voice(b87=0, b88=0)
    _, differences = similarity.compare_voices(good, bad)
    assert [d.invalid for d in differences] == [True]
    assert "out of range" in differences[0].text()


# --- pairing -----------------------------------------------------------------


def test_voices_on_the_same_wave_pair_and_other_waves_do_not() -> None:
    rows = [
        _row(1, _voice()),
        _row(2, _voice(**{f"b{TOTAL_LEVEL}": 105})),
        _row(3, _voice(**{f"b{WAVE_LO}": 11})),  # a different wave
    ]
    report = similarity.find_similar(rows)
    assert [(p.a.id, p.b.id) for p in report.pairs] == [(1, 2)]
    assert report.scanned == 3
    assert report.pairs[0].score > 99
    assert "voice total level" in report.pairs[0].reason


def test_a_silent_voice_is_not_paired_with_an_audible_one() -> None:
    rows = [_row(1, _voice(**{f"b{TOTAL_LEVEL}": 0})), _row(2, _voice())]
    assert similarity.find_similar(rows).pairs == ()


def test_two_silent_voices_still_pair() -> None:
    quiet = {f"b{TOTAL_LEVEL}": 0}
    rows = [_row(1, _voice(**quiet)), _row(2, _voice(b60=40, **quiet))]
    assert len(similarity.find_similar(rows).pairs) == 1


def test_pairs_the_exact_check_already_reports_are_left_to_it() -> None:
    rows = [_row(1, _voice(), "same"), _row(2, _voice(b60=40), "same")]
    assert similarity.find_similar(rows).pairs == ()


def test_far_apart_voices_fall_below_the_cutoff() -> None:
    far = {f"b{offset}": 90 for offset in range(122, 200, 2)}
    rows = [_row(1, _voice()), _row(2, _voice(**far))]
    assert similarity.find_similar(rows).pairs == ()
    assert len(similarity.find_similar(rows, min_score=0).pairs) == 1


def test_card_waves_need_the_same_card() -> None:
    card = {f"b{WAVE_BANK}": 2}
    rows = [
        _row(1, _voice(b81=0, b82=0, b83=5, **card)),
        _row(2, _voice(b81=0, b82=0, b83=5, b60=30, **card)),
        _row(3, _voice(b81=0, b82=0, b83=6, b60=30, **card)),  # another card id
    ]
    report = similarity.find_similar(rows)
    assert [(p.a.id, p.b.id) for p in report.pairs] == [(1, 2)]


def test_user_waves_compare_by_content_not_slot_number() -> None:
    user = {f"b{WAVE_BANK}": 3}
    rows = [
        _row(1, _voice(**user, **{f"b{WAVE_LO}": 2})),
        _row(2, _voice(**user, **{f"b{WAVE_LO}": 9, f"b{TOTAL_LEVEL}": 100})),
        _row(3, _voice(**user, **{f"b{WAVE_LO}": 2, f"b{TOTAL_LEVEL}": 100})),
    ]
    contents = {1: "piano", 2: "piano", 3: "organ"}  # slot 2 is not slot 2
    report = similarity.find_similar(
        rows, resolve_user_wave=lambda row, wave: contents[row.id]
    )
    assert [(p.a.id, p.b.id) for p in report.pairs] == [(1, 2)]


def test_user_waves_that_cannot_be_verified_are_counted_and_left_out() -> None:
    user = {f"b{WAVE_BANK}": 3}
    rows = [_row(1, _voice(**user)), _row(2, _voice(**user, b60=40))]
    assert similarity.find_similar(rows).unverified == 2
    unresolved = similarity.find_similar(rows, resolve_user_wave=lambda r, w: None)
    assert (unresolved.unverified, unresolved.pairs) == (2, ())


def test_the_best_pairs_come_first_and_the_limit_is_reported() -> None:
    rows = [
        _row(1, _voice()),
        _row(2, _voice(**{f"b{TOTAL_LEVEL}": 126})),
        _row(3, _voice(**{f"b{TOTAL_LEVEL}": 40})),
    ]
    report = similarity.find_similar(rows, limit=2)
    assert len(report.pairs) == 2
    assert report.truncated == 1
    assert report.pairs[0].score >= report.pairs[1].score


def test_a_cancelled_scan_says_so() -> None:
    rows = [_row(1, _voice()), _row(2, _voice(b60=30))]
    report = similarity.find_similar(rows, cancel=lambda: True)
    assert report.cancelled and report.pairs == ()


def test_anything_but_a_voice_is_ignored() -> None:
    drum = SimpleNamespace(id=9, kind="drum", record=b"\x00" * 675, sound_digest="x")
    assert similarity.find_similar([drum]).scanned == 0


# --- the sidecar signature ---------------------------------------------------


def test_waveform_signature_is_content_not_slot(tmp_path: Path) -> None:
    store = waveassets.WaveAssetStore(tmp_path / "assets.sqlite")
    try:
        conn = store._connection
        for digest in ("s1", "s2"):
            conn.execute(
                "INSERT INTO sample_data "
                "(digest, bits, period_ns, frames, loop_start, loop_end, "
                "loop_type, pcm) VALUES (?, 16, 22675, 1, 0, 0, 0, x'0000')",
                (digest,),
            )
        for set_id, wave in ((1, 2), (2, 9)):
            conn.execute(
                "INSERT INTO wave_set (id, set_digest, source_path, "
                "source_container, panel_assignment) VALUES (?, ?, 'p', 'g01', '')",
                (set_id, f"set{set_id}"),
            )
            conn.execute(
                "INSERT INTO wave_set_sample (set_id, position, source_number, "
                "sample_digest, keymap_digest, pitch, rate_source) "
                "VALUES (?, 0, 0, 's1', NULL, 8202, 'sds')",
                (set_id,),
            )
            conn.execute(
                "INSERT INTO wave_set_waveform (set_id, source_wave, name, "
                "from_sample, to_sample, sample_digests_json) "
                "VALUES (?, ?, 'w', 0, 0, '[0]')",
                (set_id, wave),
            )
            conn.execute(
                "INSERT INTO record_wave_set (record_id, set_id, role) "
                "VALUES (?, ?, 'root')",
                (set_id * 10, set_id),
            )
        conn.commit()
        a = store.waveform_signature(10, 2)
        b = store.waveform_signature(20, 9)
        assert a is not None and a == b
        assert store.waveform_signature(10, 5) is None  # no such waveform
        assert store.waveform_signature(99, 2) is None  # not linked
    finally:
        store.close()


# --- the dedupe screen -------------------------------------------------------


def _library(tmp_path: Path) -> tuple[syxdb.SyxLibrary, list[int]]:
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    ids = [
        library.insert_record(_voice("BA Slap"), kind=dumps.VOICE),
        library.insert_record(
            _voice("BA Slap", **{f"b{TOTAL_LEVEL}": 105}), kind=dumps.VOICE
        ),
        library.insert_record(_voice("Other", **{f"b{WAVE_LO}": 11}), kind=dumps.VOICE),
    ]
    return library, ids


async def _open_similar(app: Tg500edApp, pilot, library) -> DedupeScreen:
    app._open_dedupe(library=library)
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, DedupeScreen)
    await pilot.press("s")
    await app.workers.wait_for_complete()
    await pilot.pause()
    return screen


@pytest.mark.asyncio
async def test_s_lists_similar_pairs_for_review(tmp_path: Path) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            table = screen.query_one("#dedupe-table", DataTable)
            assert screen._mode == "similar"
            assert [(p.a.id, p.b.id) for p in screen._pairs] == [(ids[0], ids[1])]
            assert table.row_count == 1
            assert "1 similar pair" in screen._status
            assert "voice total level" in str(table.get_row_at(0))
    finally:
        library.close()


@pytest.mark.asyncio
async def test_similar_view_never_merges_or_erases(tmp_path: Path) -> None:
    library, _ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            before = library.count(inactive=True)
            await pilot.press("m")
            await pilot.press("d")
            await pilot.pause()
            assert "review only" in screen._status
            assert library.count(inactive=True) == before
            assert library.list_hidden() == []
    finally:
        library.close()


@pytest.mark.asyncio
async def test_enter_compares_the_pair_and_esc_returns(tmp_path: Path) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            await pilot.press("enter")
            await pilot.pause()
            detail = app.screen
            assert isinstance(detail, RecordDetailScreen)
            text = "\n".join(detail.lines)
            assert f"id {ids[0]}" in text and f"id {ids[1]}" in text
            assert "voice total level: 127 → 105" in text
            assert "not a probability" in text
            await pilot.press("escape")
            await pilot.pause()
            assert app.screen is screen
            await pilot.press("escape")  # back to the exact view, still open
            await pilot.pause()
            assert app.screen is screen and screen._mode == "exact"
            await pilot.press("escape")
            await pilot.pause()
            assert not isinstance(app.screen, DedupeScreen)
    finally:
        library.close()


@pytest.mark.asyncio
async def test_1_and_2_hide_the_chosen_voice_only(tmp_path: Path) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            await pilot.press("2")
            await pilot.pause()
            assert [row.id for row in library.list_hidden()] == [ids[1]]
            assert screen._pairs == []  # the pair is gone with its member
            assert library.get(ids[0]).active is True
            assert "hid row" in screen._status
            assert screen._pairs == []
    finally:
        library.close()


@pytest.mark.asyncio
async def test_H_hides_an_exact_duplicate_row_without_erasing_it(
    tmp_path: Path,
) -> None:
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    first = library.insert_record(_voice("Alpha"), kind=dumps.VOICE, rating=3)
    second = library.insert_record(_voice("Beta"), kind=dumps.VOICE, rating=1)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            await pilot.press("down")  # the duplicate, not the survivor
            await pilot.pause()
            await pilot.press("H")
            await pilot.pause()
            assert [row.id for row in library.list_hidden()] == [second]
            assert library.get(second) is not None
            assert library.duplicate_groups() == []
            assert library.get(first).active is True
    finally:
        library.close()


@pytest.mark.asyncio
async def test_leaving_the_similar_view_stops_a_running_scan(tmp_path: Path) -> None:
    library, _ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    started = threading.Event()

    def slow_provide(rows, cancel, progress):
        started.set()
        for _ in range(500):
            if cancel():
                break
            threading.Event().wait(0.01)
        return similarity.find_similar(rows, cancel=cancel)

    try:
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            screen._similar_provider = slow_provide
            await pilot.press("s")
            assert started.wait(2)
            token_cancel = screen._scan_cancel
            assert token_cancel is not None
            await pilot.press("escape")
            await pilot.pause()
            assert token_cancel.is_set()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert screen._mode == "exact"
            assert screen._pairs == []
    finally:
        library.close()


# --- preview, sides and hiding the focused voice -----------------------------


class _StubPreviewer:
    """Records what the screen asked to load; always verifies."""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, str, bool | None]] = []

    def preview(self, record: bytes, kind: str, play: bool | None = None):
        from vinsynlib.ui.library import PREVIEW_VERIFIED, PreviewResult

        self.calls.append((bytes(record), kind, play))
        return PreviewResult(PREVIEW_VERIFIED, "", bool(play))


class _StubGate:
    def __init__(self, armed: bool = False) -> None:
        self.armed = armed

    def toggle(self) -> bool:
        self.armed = not self.armed
        return self.armed

    def describe(self) -> str:
        return "write gate ARMED" if self.armed else "write gate locked"


@pytest.mark.asyncio
async def test_l_previews_the_focused_side_and_arrows_jump_between_them(
    tmp_path: Path,
) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    stub = _StubPreviewer()
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            screen._previewer, screen._write_gate = stub, _StubGate(armed=True)
            table = screen.query_one("#dedupe-table", DataTable)
            first, second = library.get(ids[0]), library.get(ids[1])

            await pilot.press("l")
            assert [c[0] for c in stub.calls] == [first.record]  # first by default
            assert "loaded and verified" in screen._status
            assert str(table.get_cell_at(Coordinate(0, 2))).startswith("▶")
            assert not str(table.get_cell_at(Coordinate(0, 4))).startswith("▶")

            await pilot.press("right")
            await pilot.press("l")
            assert [c[0] for c in stub.calls] == [first.record, second.record]
            assert "loaded and verified" in screen._status
            assert str(table.get_cell_at(Coordinate(0, 4))).startswith("▶")
            assert not str(table.get_cell_at(Coordinate(0, 2))).startswith("▶")

            await pilot.press("left")
            await pilot.press("l")
            assert stub.calls[-1][0] == first.record
            await pilot.press("tab")  # tab switches too
            await pilot.press("l")
            assert stub.calls[-1][0] == second.record
            assert {c[1] for c in stub.calls} == {"voice"}
            assert table.cursor_row == 0  # jumping sides never moves the row
    finally:
        library.close()


@pytest.mark.asyncio
async def test_H_hides_the_focused_side_in_the_similar_view(tmp_path: Path) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            await pilot.press("right", "H")
            await pilot.pause()
            assert [row.id for row in library.list_hidden()] == [ids[1]]
            assert library.get(ids[0]).active is True
            assert screen._pairs == []
    finally:
        library.close()


@pytest.mark.asyncio
async def test_H_hides_the_first_side_when_it_is_focused(tmp_path: Path) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            await _open_similar(app, pilot, library)
            await pilot.press("H")
            await pilot.pause()
            assert [row.id for row in library.list_hidden()] == [ids[0]]
    finally:
        library.close()


@pytest.mark.asyncio
async def test_l_previews_the_highlighted_row_in_the_exact_view(
    tmp_path: Path,
) -> None:
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    library.insert_record(_voice("Alpha"), kind=dumps.VOICE, rating=3)
    second = library.insert_record(_voice("Beta"), kind=dumps.VOICE, rating=1)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    stub = _StubPreviewer()
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            screen._previewer, screen._write_gate = stub, _StubGate(armed=True)
            await pilot.press("down", "l")
            assert stub.calls[-1][0] == library.get(second).record
            assert "loaded and verified" in screen._status
            await pilot.press("right")  # no sides here: says so, changes nothing
            assert "similar view" in screen._status
    finally:
        library.close()


@pytest.mark.asyncio
async def test_preview_in_the_demo_app_is_refused_not_crashed(tmp_path: Path) -> None:
    library, _ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            screen._write_gate = _StubGate(armed=True)
            await pilot.press("l")
            assert "no real MIDI port" in screen._status
            status = screen.query_one("#dedupe-status", Static)
            assert status.has_class("refused")
    finally:
        library.close()


@pytest.mark.asyncio
async def test_w_arms_the_gate_and_p_toggles_the_audition(tmp_path: Path) -> None:
    library, _ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    stub, gate = _StubPreviewer(), _StubGate()
    arms: list[object] = []

    def fake_arm(on_done=None) -> None:
        arms.append(on_done)
        gate.armed = True
        if on_done is not None:
            on_done()

    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app.arm_write_with_popup = fake_arm  # type: ignore[method-assign]
            screen = await _open_similar(app, pilot, library)
            screen._previewer, screen._write_gate = stub, gate
            await pilot.press("w")
            assert len(arms) == 1 and "ARMED" in screen._status
            assert screen._auto_play is False
            await pilot.press("p", "l")
            assert screen._auto_play is True and stub.calls[-1][2] is True
            await pilot.press("p", "l")
            assert stub.calls[-1][2] is False
            await pilot.press("w")  # armed: locks it again
            assert not gate.armed and "locked" in screen._status
            calls = len(stub.calls)
            await pilot.press("l")
            assert len(stub.calls) == calls  # a locked gate never previews
            assert "write gate is locked" in screen._status
    finally:
        library.close()


@pytest.mark.asyncio
async def test_a_locked_gate_refuses_the_preview_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live app with the gate off: styled status line, no previewer call."""
    from test_app_autoload import FakeDevice
    from textual.widgets import Static

    import tg500ed.app as app_module

    monkeypatch.setattr(app_module, "Bridge", FakeDevice)
    monkeypatch.setattr(app_module, "RtMidiTransport", lambda _port: object())
    monkeypatch.setattr(app_module, "cache_bank_names", lambda _banks: None)
    library, _ids = _library(tmp_path)
    app = app_module.Tg500edApp(
        port="fakeport",
        demo=False,
        config_path=str(tmp_path / "config.toml"),
        favorites_path=":memory:",
        library_path=str(tmp_path / "app-library.db"),
    )
    try:
        async with app.run_test(size=(120, 40)) as pilot:
            for _ in range(100):
                if isinstance(app.device, FakeDevice):
                    break
                await pilot.pause()
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            status = screen.query_one("#dedupe-status", Static)
            assert not status.has_class("refused")
            assert screen._previewer is not None
            previewer = Mock(wraps=screen._previewer)
            screen._previewer = previewer
            await pilot.press("l")
            await pilot.pause()
            assert "write gate is locked; press w to arm it" in screen._status
            assert status.has_class("refused")
            previewer.preview.assert_not_called()
            assert not any(
                "write gate is locked" in note.message for note in app._notifications
            )
            await pilot.press("r")  # the next message is not styled as a refusal
            await pilot.pause()
            assert not status.has_class("refused")
    finally:
        library.close()


# --- auto-preview ------------------------------------------------------------


def _two_group_library(tmp_path: Path) -> tuple[syxdb.SyxLibrary, list[int]]:
    """Two exact-duplicate groups, so the exact view has four rows."""
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    ids = [
        library.insert_record(_voice("Aaa"), kind=dumps.VOICE, rating=2),
        library.insert_record(_voice("Aab"), kind=dumps.VOICE, rating=1),
        library.insert_record(_voice("Bbb", b60=40), kind=dumps.VOICE, rating=2),
        library.insert_record(_voice("Bbc", b60=40), kind=dumps.VOICE, rating=1),
    ]
    return library, ids


@pytest.mark.asyncio
async def test_a_previews_the_voice_the_cursor_lands_on(tmp_path: Path) -> None:
    library, ids = _two_group_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    stub = _StubPreviewer()
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            screen._previewer, screen._write_gate = stub, _StubGate(armed=True)
            assert screen._auto_preview is False

            await pilot.press("down")  # off: moving previews nothing
            await pilot.pause(0.7)
            assert stub.calls == []

            await pilot.press("a")
            assert screen._auto_preview is True
            await pilot.pause(0.7)
            assert stub.calls == []  # turning it on does not preview the current row

            await pilot.press("down")
            await pilot.pause(0.7)
            assert [c[0] for c in stub.calls] == [library.get(ids[2]).record]

            await pilot.press("down", "down")  # a quick run: only the last one loads
            await pilot.pause(0.8)
            assert [c[0] for c in stub.calls][1:] == [library.get(ids[3]).record]

            await pilot.press("a")
            await pilot.press("up")
            await pilot.pause(0.7)
            assert len(stub.calls) == 2  # off again
    finally:
        library.close()


@pytest.mark.asyncio
async def test_auto_preview_follows_the_side_jump_and_the_row(tmp_path: Path) -> None:
    library, ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    stub = _StubPreviewer()
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            screen._previewer, screen._write_gate = stub, _StubGate(armed=True)
            await pilot.press("a")
            await pilot.press("right")
            await pilot.pause(0.7)
            assert [c[0] for c in stub.calls] == [library.get(ids[1]).record]
            await pilot.press("left")
            await pilot.pause(0.7)
            assert stub.calls[-1][0] == library.get(ids[0]).record
            assert len(stub.calls) == 2
            await pilot.press("left")  # already first: nothing to load again
            await pilot.pause(0.7)
            assert len(stub.calls) == 2
    finally:
        library.close()


@pytest.mark.asyncio
async def test_a_refused_auto_preview_keeps_its_toggle_and_says_why(
    tmp_path: Path,
) -> None:
    from vinsynlib.ui.library import PREVIEW_REFUSED, PreviewResult

    class Refusing:
        calls = 0

        def preview(self, record, kind, play=None):
            Refusing.calls += 1
            return PreviewResult(
                PREVIEW_REFUSED, "write gate is locked; press w to arm it"
            )

    library, _ids = _two_group_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            screen._previewer = Refusing()
            screen._write_gate = _StubGate(armed=True)
            await pilot.press("a", "down")
            await pilot.pause(0.7)
            assert Refusing.calls == 1
            assert screen._auto_preview is True  # shared keeps the toggle on
            assert "write gate is locked" in screen._status
            assert screen.query_one("#dedupe-status", Static).has_class("refused")
            await pilot.press("down")
            await pilot.pause(0.7)
            assert Refusing.calls == 2
    finally:
        library.close()


@pytest.mark.asyncio
async def test_auto_preview_starts_from_the_librarys_saved_setting(
    tmp_path: Path,
) -> None:
    from tg500 import config

    config_path = str(tmp_path / "config.toml")
    config.settings().save_ui_state("library.autopreview", True, config_path)
    library, _ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True, config_path=config_path)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            assert app.screen._auto_preview is True
    finally:
        library.close()


@pytest.mark.asyncio
async def test_the_toggles_are_shared_with_the_library_window(tmp_path: Path) -> None:
    from tg500 import config

    config_path = str(tmp_path / "config.toml")
    library, _ids = _library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True, config_path=config_path)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            await pilot.press("a", "p")
            settings = config.settings()
            assert settings.load_ui_bool("library.autopreview", config_path) is True
            assert settings.load_ui_bool("library.autoplay", config_path) is True
            await pilot.press("a")
            assert settings.load_ui_bool("library.autopreview", config_path) is False
            assert settings.load_ui_bool("library.autoplay", config_path) is True
    finally:
        library.close()


# --- search ------------------------------------------------------------------


def _searchable_library(tmp_path: Path) -> tuple[syxdb.SyxLibrary, dict[str, int]]:
    """Two similar pairs on different waves: BA Slap/BA Slap and Zed One/Zed Two."""
    library = syxdb.SyxLibrary(str(tmp_path / "lib.db"))
    ids = {
        "slap1": library.insert_record(_voice("BA Slap"), kind=dumps.VOICE),
        "slap2": library.insert_record(
            _voice("BA Slap", **{f"b{TOTAL_LEVEL}": 105}), kind=dumps.VOICE
        ),
        "zed1": library.insert_record(
            _voice("Zed One", **{f"b{WAVE_LO}": 20}), kind=dumps.VOICE
        ),
        "zed2": library.insert_record(
            _voice("Zed Two", **{f"b{WAVE_LO}": 20, f"b{TOTAL_LEVEL}": 100}),
            kind=dumps.VOICE,
        ),
    }
    return library, ids


async def _search(pilot, text: str) -> None:
    await pilot.press("slash")
    await pilot.pause()
    for char in text:
        await pilot.press(char if char != " " else "space")
    await pilot.press("enter")
    await pilot.pause()


def _pair_ids(screen: DedupeScreen) -> list[tuple[int, int]]:
    return [(p.a.id, p.b.id) for p in screen._pairs]


@pytest.mark.asyncio
async def test_slash_narrows_the_pairs_by_either_voices_name(tmp_path: Path) -> None:
    from textual.widgets import Static

    library, ids = _searchable_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            table = screen.query_one("#dedupe-table", DataTable)
            assert len(screen._all_pairs) == 2 and table.row_count == 2

            await _search(pilot, "ZED")  # case-insensitive
            assert _pair_ids(screen) == [(ids["zed1"], ids["zed2"])]
            assert table.row_count == 1
            assert len(screen._all_pairs) == 2
            assert "1 of 2" in screen._status
            title = str(screen.query_one("#dedupe-title", Static).render())
            assert "search ZED" in title

            await _search(pilot, "two$")  # matches the second voice only
            assert _pair_ids(screen) == [(ids["zed1"], ids["zed2"])]

            await _search(pilot, "nothing")
            assert screen._pairs == [] and table.row_count == 0
            assert "0 of 2" in screen._status
    finally:
        library.close()


@pytest.mark.asyncio
async def test_a_bad_pattern_is_refused_and_the_old_search_stays(
    tmp_path: Path,
) -> None:
    library, ids = _searchable_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            await _search(pilot, "slap")
            await _search(pilot, "(")
            assert "not a valid regular expression" in screen._status
            assert screen._search == "slap"
            assert _pair_ids(screen) == [(ids["slap1"], ids["slap2"])]
    finally:
        library.close()


@pytest.mark.asyncio
async def test_esc_clears_the_search_before_it_leaves_the_view(tmp_path: Path) -> None:
    library, _ids = _searchable_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            await _search(pilot, "zed")
            await pilot.press("escape")
            await pilot.pause()
            assert screen._mode == "similar" and screen._search == ""
            assert len(screen._pairs) == 2
            assert "search cleared" in screen._status
            await pilot.press("escape")
            await pilot.pause()
            assert screen._mode == "exact"

            await pilot.press("s")  # coming back starts unfiltered
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert screen._search == "" and len(screen._pairs) == 2

            await _search(pilot, "zed")
            await pilot.press("slash")  # the prompt opens with the search in it
            await pilot.pause()
            await pilot.press("backspace", "backspace", "backspace", "enter")
            await pilot.pause()  # an emptied prompt clears the search as well
            assert screen._search == "" and len(screen._pairs) == 2
    finally:
        library.close()


@pytest.mark.asyncio
async def test_a_search_survives_a_rescan_and_a_hide(tmp_path: Path) -> None:
    library, ids = _searchable_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = await _open_similar(app, pilot, library)
            await _search(pilot, "zed")
            await pilot.press("r")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert screen._search == "zed"
            assert _pair_ids(screen) == [(ids["zed1"], ids["zed2"])]

            await pilot.press("H")  # hides the focused (first) voice
            await pilot.pause()
            assert [r.id for r in library.list_hidden()] == [ids["zed1"]]
            assert screen._pairs == []
            assert [(p.a.id, p.b.id) for p in screen._all_pairs] == [
                (ids["slap1"], ids["slap2"])
            ]
            await pilot.press("escape")  # clearing shows what is left
            await pilot.pause()
            assert _pair_ids(screen) == [(ids["slap1"], ids["slap2"])]
    finally:
        library.close()


@pytest.mark.asyncio
async def test_slash_in_the_exact_view_points_to_the_similar_view(
    tmp_path: Path,
) -> None:
    library, _ids = _searchable_library(tmp_path)
    app = Tg500edApp(device=DemoDevice(), demo=True)
    try:
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            app._open_dedupe(library=library)
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, DedupeScreen)
            await pilot.press("slash")
            await pilot.pause()
            assert screen is app.screen  # no prompt opened
            assert "press s first" in screen._status
    finally:
        library.close()
