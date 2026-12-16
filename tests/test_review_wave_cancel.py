# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Cooperative cancellation on the synchronous reviewed wave path.

The reviewed import worker calls
``Tg500LibrarySender.send_planned(..., prefer_async_wave=False)`` and the
operator's Stop/Esc sets ``app._import_cancelled``.  These tests use a
synthetic SDS transport (no MIDI port is opened) and patch only the
sample inventory, the transport and ``time.sleep``; the real
``send_selection``, sample executor, record writer and write session
run, so a cancel that arrives in ``send_planned`` must observably reach
the executor and the record loop.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tg500 import banks, dumps, messages, sds, wavedevice
from tg500.undo import SessionGate
from tg500ed import librarywavesend
from tg500ed.screens.library_send import (
    Tg500LibrarySender,
    _call_library_wave_send_selection,
    _write_rows,
)


@dataclass
class Row:
    id: int
    kind: str
    record: bytes
    name: str = "Piano"
    slot: int = 0


class FakeSample:
    """A stored sample whose SDS form the planner/executor consume."""

    def __init__(self, number: int, words: tuple[int, ...]) -> None:
        self.number = number
        self.words = words
        self.frames = len(words)

    def to_sds(self) -> sds.SdsSample:
        return sds.SdsSample(
            header=sds.SampleHeader(
                channel=0,
                number=self.number,
                bits=16,
                period_ns=22676,
                frames=len(self.words),
                loop_start=0,
                loop_end=0,
                loop_type=sds.LOOP_OFF,
            ),
            words=self.words,
        )


def make_wave_set() -> SimpleNamespace:
    """One waveform (source wave 2) over two samples, no keymaps."""
    waveform = SimpleNamespace(
        number=2, name="ProPiano", samples=(4, 5), from_sample=4, to_sample=13
    )
    return SimpleNamespace(
        id=1,
        set_digest="set-digest-cancel",
        waveforms=(waveform,),
        samples=(FakeSample(4, (10, 20, 30)), FakeSample(5, (40, 50, 60))),
        keymaps={},
    )


def voice_payload(bank: int = 3, wave: int = 2) -> bytes:
    payload = bytearray(206)
    payload[119] = bank
    payload[120] = (wave >> 7) & 0x7F
    payload[121] = wave & 0x7F
    return bytes(payload)


def _is_sds(frame: bytes, kind: int) -> bool:
    return (
        len(frame) >= 4
        and frame[0] == sds.SYSEX_START
        and frame[1] == sds.UNIVERSAL_NON_REALTIME
        and frame[3] == kind
    )


def _le7_two(frame: bytes) -> int:
    return frame[4] | (frame[5] << 7)


class SyntheticTransport:
    """SDS transport storing open-loop uploads and answering dump asks.

    Uploads arrive as header+packet frames per sample.  A dump request
    followed by WAIT(0) gets the stored header; further WAITs get the
    stored data packets, so both ``headers`` and ``full`` verification in
    the real executor are answered.  ``completed_uploads`` counts whole
    samples received, which lets a test's cancel flip mid-phase.
    """

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.uploads: dict[int, list[bytes]] = {}
        self.completed_uploads = 0
        self._queue: deque[bytes] = deque()
        self._current: list[bytes] | None = None
        self._pending_number: int | None = None
        self._header_sent = False

    @property
    def dump_requests(self) -> int:
        return sum(
            1
            for frame in self.sent
            if len(frame) == 7 and _is_sds(frame, sds.SDS_DUMP_REQUEST)
        )

    @property
    def ack_frames(self) -> int:
        return sum(1 for frame in self.sent if _is_sds(frame, sds.SDS_ACK))

    @property
    def uploaded_headers(self) -> int:
        return sum(
            1 for frame in self.sent if _is_sds(frame, sds.SDS_DUMP_HEADER)
        )

    def send(self, frame: bytes) -> None:
        frame = bytes(frame)
        self.sent.append(frame)
        if _is_sds(frame, sds.SDS_DUMP_HEADER):
            self._current = [frame]
        elif _is_sds(frame, sds.SDS_DATA_PACKET):
            self._accept_packet(frame)
        elif _is_sds(frame, sds.SDS_DUMP_REQUEST) and len(frame) == 7:
            self._pending_number = _le7_two(frame)
            self._header_sent = False
        elif _is_sds(frame, sds.SDS_WAIT):
            self._answer_wait(frame[4])

    def _accept_packet(self, frame: bytes) -> None:
        if self._current is None:
            return
        self._current.append(frame)
        header = sds.parse_header(self._current[0])
        per_packet = sds.PAYLOAD_LEN // header.bytes_per_word
        expected = (header.frames + per_packet - 1) // per_packet
        if len(self._current) - 1 >= expected:
            self.uploads[header.number] = list(self._current)
            self._current = None
            self.completed_uploads += 1

    def _answer_wait(self, packet: int) -> None:
        if self._pending_number is None:
            return
        frames = self.uploads.get(self._pending_number)
        if not frames:
            return
        if not self._header_sent:
            if packet == 0:
                self._queue.append(frames[0])
                self._header_sent = True
            return
        index = packet + 1
        if index < len(frames):
            self._queue.append(frames[index])

    def receive(self, timeout: float) -> bytes | None:
        del timeout
        if self._queue:
            return self._queue.popleft()
        return None


class FakeDevice:
    """Bridge-shaped fake: stored voice slots plus the SDS transport."""

    def __init__(self, transport: SyntheticTransport) -> None:
        self.transport = transport
        self.channel = 0
        self.device_number = 0
        self.profile = banks.TG500
        self.gate: Any = None
        self.timeout = 2.0
        self.sent: list[bytes] = []
        self.written_records: list[dumps.Record] = []
        self.stored: dict[tuple[int, int], bytes] = {}

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))

    def _stored_data(self, mn: int) -> bytes:
        data = self.stored.get((0, mn))
        if data is not None:
            return data
        for (_mt, slot), value in self.stored.items():
            if slot == mn:
                return value
        payload = bytearray(206)
        payload[dumps.NAME_SLICE] = dumps.encode_name(f"old{mn:03d}")
        return bytes(payload)

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        return dumps.parse_dump(
            messages.bulk_dump(0, fmt, mt, mn, self._stored_data(mn))
        )

    def write_record(self, record: dumps.Record) -> None:
        self.stored[(record.mt, record.mn)] = bytes(record.data)
        self.written_records.append(record)

    def read_back(self, record: dumps.Record) -> dumps.Record:
        read = self.read_record(record.fmt, record.mt, record.mn)
        if read.data != record.data:
            raise AssertionError("read-back differs from the written record")
        return read

    def read_bulk_frame(self, fmt: str, mt: int, mn: int) -> bytes:
        return messages.bulk_dump(0, fmt, mt, mn, self._stored_data(mn))


def _armed_gate(tmp_path: Path) -> SessionGate:
    manifest = tmp_path / "backup-manifest.json"
    manifest.write_text("{}\n", encoding="utf-8")
    gate = SessionGate()
    gate.arm(
        SimpleNamespace(
            entries=[SimpleNamespace(name="backup")],
            checksum_failures=[],
            manifest_path=manifest,
        )
    )
    return gate


def _make_world(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    verify: str = "full",
    cancelled: bool = False,
) -> tuple[SimpleNamespace, FakeDevice, SyntheticTransport, list[str], list[int]]:
    """Fake app/device plus inventory/time/safety-dir seams only."""
    transport = SyntheticTransport()
    device = FakeDevice(transport)
    statuses: list[str] = []
    app = SimpleNamespace(
        device=device,
        channel=0,
        library_path=str(tmp_path / "library.sqlite"),
        _import_timeout=2.0,
        port="x",
        demo=False,
        gate=_armed_gate(tmp_path),
        _import_sample_verify=verify,
        _import_cancelled=cancelled,
        _set_status=statuses.append,
    )
    slots = [SimpleNamespace(number=n, occupied=False, frames=0) for n in range(4)]
    inventory_calls: list[int] = []

    def fake_inventory(*_args: object, **_kwargs: object) -> list[object]:
        inventory_calls.append(1)
        return list(slots)

    monkeypatch.setattr("tg500.sampleplan.inventory", fake_inventory)
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)
    counter = [0]

    def fake_new_safety_dir(prefix: str) -> Path:
        counter[0] += 1
        path = tmp_path / f"safety-{counter[0]}-{prefix}"
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr("tg500ed.safety.new_safety_dir", fake_new_safety_dir)
    return app, device, transport, statuses, inventory_calls


def _manifest_path(tmp_path: Path) -> Path:
    return tmp_path / "wave_device_state.json"


def _no_success_status(statuses: list[str]) -> bool:
    return not any(text.startswith("sent ") for text in statuses)


# --- forwarding seams -------------------------------------------------------


def test_helper_forwards_cancel_verify_status_by_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit callback reaches ``send_selection`` as the same object."""
    captured: dict[str, Any] = {}

    def fake_send_selection(  # noqa: PLR0913 - mirrors the real seam
        _app: Any,
        _store: Any,
        _rows: Any,
        *,
        ids: Any = None,
        sets: Any = None,
        row_set_digests: Any = None,
        cancel: Any = None,
        verify: Any = None,
        on_status: Any = None,
    ) -> str:
        captured.update(
            ids=ids,
            sets=sets,
            row_set_digests=row_set_digests,
            cancel=cancel,
            verify=verify,
            on_status=on_status,
        )
        return "sentinel"

    def my_cancel() -> bool:
        return False

    def my_status(_text: str) -> None:
        pass

    monkeypatch.setattr(librarywavesend, "send_selection", fake_send_selection)
    app = SimpleNamespace(_import_cancelled=False, _import_sample_verify="headers")
    wave_set = make_wave_set()
    result = _call_library_wave_send_selection(
        app,
        None,
        [Row(7, "voice", voice_payload())],
        ids=[7],
        sets=[wave_set],
        row_set_digests=["set-digest-cancel"],
        cancel=my_cancel,
        verify="off",
        on_status=my_status,
    )
    assert result == "sentinel"
    assert captured["cancel"] is my_cancel
    assert captured["verify"] == "off"
    assert captured["on_status"] is my_status
    assert captured["ids"] == [7]
    assert captured["sets"] == [wave_set]
    assert captured["row_set_digests"] == ["set-digest-cancel"]


def test_helper_defaults_cancel_from_stop_flag_and_verify_from_app(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No explicit seams: the app's Stop flag and verify preference apply."""
    captured: dict[str, Any] = {}

    def fake_send_selection(_app: Any, _store: Any, _rows: Any, **kwargs: Any) -> str:
        captured.update(kwargs)
        return "sentinel"

    monkeypatch.setattr(librarywavesend, "send_selection", fake_send_selection)
    app = SimpleNamespace(_import_cancelled=True, _import_sample_verify="headers")
    row = Row(7, "voice", voice_payload())
    _call_library_wave_send_selection(
        app, None, [row], ids=[7], sets=[], row_set_digests=None
    )
    assert captured["verify"] == "headers"
    assert captured["cancel"]() is True
    app._import_cancelled = False
    assert captured["cancel"]() is False


def test_helper_preserves_narrow_double_without_new_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A double spelling only ``ids=`` still gets exactly ``ids=``."""
    captured: dict[str, Any] = {}

    def fake_narrow(_app: Any, _store: Any, _rows: Any, *, ids: Any = None) -> str:
        captured["ids"] = ids
        return "sentinel"

    def my_cancel() -> bool:
        return True

    def my_status(_text: str) -> None:
        pass

    monkeypatch.setattr(librarywavesend, "send_selection", fake_narrow)
    app = SimpleNamespace(_import_cancelled=True, _import_sample_verify="off")
    result = _call_library_wave_send_selection(
        app,
        None,
        [Row(7, "voice", voice_payload())],
        ids=[7],
        sets=[make_wave_set()],
        row_set_digests=["set-digest-cancel"],
        cancel=my_cancel,
        verify="off",
        on_status=my_status,
    )
    assert result == "sentinel"
    assert captured == {"ids": [7]}


# --- behavioural cancellation through the real workflow ---------------------


def test_cancel_before_send_zero_mutations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop already pressed: default cancel blocks before any traffic."""
    app, device, transport, statuses, inventory_calls = _make_world(
        tmp_path, monkeypatch, cancelled=True
    )
    rows = [
        Row(1, "voice", voice_payload(), slot=0),
        Row(2, "voice", voice_payload(), slot=1),
    ]
    with pytest.raises(wavedevice.WaveDeviceError, match="cancelled"):
        Tg500LibrarySender(app).send_planned(
            SimpleNamespace(rows=rows),
            ids=[1, 2],
            sets=[make_wave_set()],
            prefer_async_wave=False,
        )
    assert transport.sent == []
    assert device.written_records == []
    assert inventory_calls == []
    assert getattr(app, "session", None) is None
    assert not _manifest_path(tmp_path).exists()
    assert _no_success_status(statuses)


def test_cancel_during_sample_phase_no_records_no_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel lands after sample 1: sample 2 and the records never send."""
    app, device, transport, statuses, _calls = _make_world(tmp_path, monkeypatch)

    def cancel() -> bool:
        return transport.completed_uploads >= 1

    rows = [Row(7, "voice", voice_payload(), slot=0)]
    with pytest.raises(wavedevice.WaveDeviceError, match="cancelled"):
        Tg500LibrarySender(app).send_planned(
            SimpleNamespace(rows=rows),
            ids=[7],
            sets=[make_wave_set()],
            prefer_async_wave=False,
            cancel=cancel,
        )
    assert transport.completed_uploads == 1
    assert transport.uploaded_headers == 1
    assert device.written_records == []
    assert getattr(app, "session", None) is None
    assert not _manifest_path(tmp_path).exists()
    assert _no_success_status(statuses)


def test_cancel_after_first_record_no_second_first_inverse_retained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel lands during record 1: it stays undoable, record 2 never sends."""
    app, device, transport, statuses, _calls = _make_world(tmp_path, monkeypatch)

    def cancel() -> bool:
        return len(device.written_records) >= 1

    rows = [
        Row(1, "voice", voice_payload(), slot=0),
        Row(2, "voice", voice_payload(), slot=1),
    ]
    with pytest.raises(wavedevice.WaveDeviceError, match="cancelled"):
        Tg500LibrarySender(app).send_planned(
            SimpleNamespace(rows=rows),
            ids=[1, 2],
            sets=[make_wave_set()],
            prefer_async_wave=False,
            cancel=cancel,
        )
    assert transport.completed_uploads == 2
    assert transport.ack_frames > 0  # full verify downloads happened
    assert [record.mn for record in device.written_records] == [0]
    session = app.session
    assert len(session.log) == 1
    entry = session.log.entries[0]
    assert entry.after.mn == 0
    assert entry.before.name == "old000"
    assert "cancelled after 1" in " ".join(statuses)
    assert not _manifest_path(tmp_path).exists()
    assert _no_success_status(statuses)


def test_write_rows_cancel_between_records_keeps_first_inverse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plain record loop stops between writes, keeping the inverse."""
    app, device, _transport, statuses, _calls = _make_world(tmp_path, monkeypatch)

    def cancel() -> bool:
        return len(device.written_records) >= 1

    rows = [
        Row(1, "voice", voice_payload(), slot=0),
        Row(2, "voice", voice_payload(), slot=1),
    ]
    with pytest.raises(ValueError, match="cancelled after 1"):
        _write_rows(app, rows, cancel=cancel)
    assert [record.mn for record in device.written_records] == [0]
    assert len(app.session.log) == 1
    assert app.session.log.entries[0].before.name == "old000"
    assert _no_success_status(statuses)


def test_send_planned_plain_default_cancel_blocks_write_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No wave sets: the default Stop-flag cancel still blocks the records."""
    app, device, _transport, _statuses, _calls = _make_world(
        tmp_path, monkeypatch, cancelled=True
    )
    rows = [Row(1, "voice", voice_payload(), slot=0)]
    with pytest.raises(ValueError, match="cancelled"):
        Tg500LibrarySender(app).send_planned(
            SimpleNamespace(rows=rows),
            ids=[1],
            sets=[],
            prefer_async_wave=False,
        )
    assert device.written_records == []


def test_selected_verify_mode_forwarded_headers_skips_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_import_sample_verify=headers`` reaches the executor: probes only."""
    app, device, transport, statuses, _calls = _make_world(
        tmp_path, monkeypatch, verify="headers"
    )
    status_texts: list[str] = []
    rows = [Row(7, "voice", voice_payload(), slot=0)]
    result = Tg500LibrarySender(app).send_planned(
        SimpleNamespace(rows=rows),
        ids=[7],
        sets=[make_wave_set()],
        prefer_async_wave=False,
        on_status=status_texts.append,
    )
    assert result.sent_samples == 2
    assert transport.completed_uploads == 2
    assert transport.dump_requests == 2
    assert transport.ack_frames == 0
    assert [record.mn for record in device.written_records] == [0]
    assert _manifest_path(tmp_path).exists()
    assert any("sending 2 sample(s)" in text for text in status_texts)
    assert any(text.startswith("sent 1 record") for text in statuses)
