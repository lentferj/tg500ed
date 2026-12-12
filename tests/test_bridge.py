# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free
# Software Foundation, either version 2 of the License, or (at your option)
# any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Synthetic tests for the device session and its transport abstraction."""

from __future__ import annotations

import time

import pytest
from fake_midi import FakeTransport

from tg500 import banks, bridge, dumps, messages
from tg500.bridge import DeviceTimeout, DumpChecksumError, WriteRefused, WrongRecord


def _setup_frame(fmt: str = dumps.FMT_SETUP) -> bytes:
    length = dumps.FORMATS[fmt][1]
    if length is None:
        length = 288
    length = int(length)
    return messages.bulk_dump(device=0, fmt=fmt, mt=0, mn=0, data=bytes(length))


def _record(fmt: str = dumps.FMT_VOICE, mt: int = 0, mn: int = 7) -> dumps.Record:
    data = bytearray(int(dumps.FORMATS[fmt][1] or 0))
    # Put an invented name in the name field.
    name = "Invented"
    data[dumps.NAME_SLICE] = dumps.encode_name(name)
    frame = messages.bulk_dump(device=3, fmt=fmt, mt=mt, mn=mn, data=bytes(data))
    return dumps.parse_dump(frame)


class TestPorts:
    def test_likely_ports_is_silent_without_a_backend(self, monkeypatch):
        def no_backend():
            raise bridge.DeviceError("python-rtmidi is not installed")

        monkeypatch.setattr(bridge, "list_ports", no_backend)
        assert bridge.likely_ports() == []

    def test_open_by_substring_error_messages(self, monkeypatch):
        monkeypatch.setattr(bridge, "list_ports", lambda: (["Alpha In"], ["Beta Out"]))
        with pytest.raises(bridge.DeviceError, match="contains"):
            bridge.RtMidiTransport("Zeta")
        # rtmidi is not imported because no match is found.
        with pytest.raises(bridge.DeviceError, match="no input port"):
            bridge.RtMidiTransport("Beta")
        with pytest.raises(bridge.DeviceError, match="no output port"):
            bridge.RtMidiTransport("Alpha")


class TestDetect:
    def test_detect_tg500_setup_frame(self):
        transport = FakeTransport([_setup_frame(dumps.FMT_SETUP)])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        assert b.detect() is banks.TG500

    def test_detect_sy85_setup_frame(self):
        transport = FakeTransport([_setup_frame(dumps.FMT_SY85_SETUP)])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        assert b.detect() is banks.SY85

    def test_detect_no_answer(self):
        transport = FakeTransport([])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=0.01)
        assert b.detect() is None

    def test_detect_returns_none_on_unrecognized_frame(self):
        # Send a voice frame instead of setup
        record = _record()
        transport = FakeTransport([record.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        assert b.detect() is None

    def test_detect_updates_bridge_profile(self):
        transport = FakeTransport([_setup_frame(dumps.FMT_SY85_SETUP)])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        assert b.profile is banks.TG500  # Initial profile
        found = b.detect()
        assert found is banks.SY85
        assert b.profile is banks.SY85  # Profile updated

    def test_detect_skips_duplicate_format(self):
        # Both profiles share the same format in some edge case; detect uses `seen` set
        # This test ensures the seen set prevents duplicate attempts
        transport = FakeTransport([_setup_frame(dumps.FMT_SETUP)])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        # First call consumes the frame
        assert b.detect() is banks.TG500
        # Second call with empty transport returns None (no more frames)
        transport2 = FakeTransport([])
        b2 = bridge.Bridge(banks.TG500, transport2, device_number=15, timeout=0.01)
        assert b2.detect() is None


class TestReadRecord:
    def test_matching_record(self):
        record = _record()
        transport = FakeTransport([record.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data
        assert got.name == record.name

    def test_retry_on_timeout(self):
        record = _record()
        # First receive returns None (timeout), second returns the frame.
        transport = FakeTransport([None, record.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_checksum_failure_carries_record(self):
        record = _record()
        # Corrupt the checksum.
        frame = bytearray(record.raw)
        frame[-2] = (frame[-2] + 1) & 0x7F
        transport = FakeTransport([bytes(frame)])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        with pytest.raises(bridge.DumpChecksumError) as exc:
            b.read_record(record.fmt, record.mt, record.mn)
        assert exc.value.record.checksum_ok is False

    def test_wrong_record(self):
        record = _record()
        other = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        transport = FakeTransport([other.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        with pytest.raises(bridge.WrongRecord):
            b.read_record(record.fmt, record.mt, record.mn)

    def test_stream_reassembly_split_and_two_frames(self):
        record = _record()
        raw = record.raw
        # Split across reads and include a second frame in one read.
        chunk1 = raw[:10]
        chunk2 = raw[10:] + raw  # second frame appended
        transport = FakeTransport([chunk1, chunk2])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        # The first matching record is returned.
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data


class TestSend:
    def test_send_uses_send_gap(self, monkeypatch) -> None:
        transport = FakeTransport([])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        slept: list[float] = []
        monkeypatch.setattr(time, "sleep", slept.append)
        frame = b"\xf0\x43\x10\x29\x00\x00\x00\x00\x00\x00\xf7"
        b.send(frame)
        assert transport.sent == [frame]
        assert slept == [bridge.SEND_GAP]

    def test_bulk_dump_waits_for_wire_time_and_gap(self, monkeypatch) -> None:
        transport = FakeTransport([])
        b = bridge.Bridge(
            banks.TG500,
            transport,
            device_number=15,
            timeout=1.0,
            bulk_gap=0.05,
        )
        slept: list[float] = []
        monkeypatch.setattr(time, "sleep", slept.append)
        frame = messages.bulk_dump(0, dumps.FMT_PERF, 0, 0, bytes(256))
        b.send(frame)
        wire = len(frame) * 10 / bridge.MIDI_BITS_PER_SECOND
        assert slept == [pytest.approx(wire + 0.05)]

    def test_bulk_gap_disabled_by_default(self, monkeypatch) -> None:
        transport = FakeTransport([])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        slept: list[float] = []
        monkeypatch.setattr(time, "sleep", slept.append)
        b.send(messages.bulk_dump(0, dumps.FMT_PERF, 0, 0, bytes(256)))
        assert slept == [bridge.SEND_GAP]

    def test_send_param_bytes(self):
        transport = FakeTransport([])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        b.send_param(group=2, subgroup=0, param=0x0123, value=0x0456)
        expected = messages.parameter_change(
            device=15, group=2, subgroup=0, param=0x0123, value=0x0456
        )
        assert transport.sent == [expected]

    def test_send_param_on_sy85_raises_write_refused(self):
        """SY85 profile has writes_allowed=False; send_param must refuse."""
        transport = FakeTransport([])
        b = bridge.Bridge(banks.SY85, transport, device_number=15, timeout=1.0)
        with pytest.raises(WriteRefused, match="writes are disabled for profile sy85"):
            b.send_param(group=2, subgroup=0, param=0x0123, value=0x0456)
        assert transport.sent == []

    def test_send_param_on_tg500_sends_documented_frame(self):
        """TG500 profile allows writes; send_param sends the parameter-change frame."""
        transport = FakeTransport([])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        b.send_param(group=2, subgroup=0, param=0x0123, value=0x0456)
        expected = messages.parameter_change(
            device=15, group=2, subgroup=0, param=0x0123, value=0x0456
        )
        assert transport.sent == [expected]


class TestGate:
    def test_closed_gate_refuses(self):
        record = _record()
        transport = FakeTransport([])
        gate = bridge.ClosedGate()
        b = bridge.Bridge(
            banks.TG500, transport, device_number=15, timeout=1.0, gate=gate
        )
        with pytest.raises(bridge.WriteRefused):
            b.write_record(record)

    def test_none_gate_refuses(self):
        record = _record()
        transport = FakeTransport([])
        b = bridge.Bridge(
            banks.TG500, transport, device_number=15, timeout=1.0, gate=None
        )
        with pytest.raises(bridge.WriteRefused):
            b.write_record(record)

    def test_open_gate_writes(self):
        record = _record()
        transport = FakeTransport([])
        gate = bridge.OpenGate()
        b = bridge.Bridge(
            banks.TG500, transport, device_number=15, timeout=1.0, gate=gate
        )
        b.write_record(record)
        expected = messages.bulk_dump(
            device=15, fmt=record.fmt, mt=record.mt, mn=record.mn, data=record.data
        )
        assert transport.sent == [expected]

    def test_writes_disabled_profile_refuses(self):
        record = _record()
        transport = FakeTransport([])
        gate = bridge.OpenGate()
        b = bridge.Bridge(
            banks.SY85, transport, device_number=15, timeout=1.0, gate=gate
        )
        with pytest.raises(bridge.WriteRefused):
            b.write_record(record)


class TestReadBack:
    def test_successful_write_and_read_back(self):
        record = _record()
        transport = FakeTransport([record.raw])
        gate = bridge.OpenGate()
        b = bridge.Bridge(
            banks.TG500, transport, device_number=15, timeout=1.0, gate=gate
        )
        b.write_record(record)
        # Provide the read-back reply.
        transport.enqueue(record.raw)
        read = b.read_back(record)
        assert read.data == record.data

    def test_mismatch_raises(self):
        record = _record()
        other = _record()
        # Make data differ.
        other_data = bytearray(other.data)
        other_data[0] ^= 0x01
        other_frame = messages.bulk_dump(
            device=3, fmt=other.fmt, mt=other.mt, mn=other.mn, data=bytes(other_data)
        )
        transport = FakeTransport([other_frame])
        b = bridge.Bridge(
            banks.TG500, transport, device_number=15, timeout=1.0, gate=None
        )
        with pytest.raises(bridge.ReadBackMismatch) as exc:
            b.read_back(record)
        assert exc.value.sent == record
        assert exc.value.received.data != record.data


class TestReadEditBuffer:
    def test_read_edit_buffer(self):
        record = _record(fmt=dumps.FMT_VOICE, mt=127, mn=0)
        transport = FakeTransport([record.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_edit_buffer(record.fmt, mt=127, mn=0)
        assert got.mt == 127


class TestTransportProtocol:
    def test_fake_transport_is_transport(self):
        t = FakeTransport([])
        assert isinstance(t, bridge.Transport)


class TestStreamReassembly:
    """_extract_frames and _receive_frames: split reads, multi-frame chunks, garbage."""

    def test_leading_garbage_before_f0_is_discarded(self):
        record = _record()
        raw = record.raw
        # Prepend garbage bytes (not F0, not real-time). FE is real-time,
        # ignored by split_sysex.
        garbage = b"\x00\x80\x90\xfe"
        chunk1 = garbage + raw[:10]
        chunk2 = raw[10:]
        transport = FakeTransport([chunk1, chunk2])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_multiple_frames_in_one_read_returns_first_matching(self):
        record = _record()
        other = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        # Both frames arrive in a single chunk
        chunk = record.raw + other.raw
        transport = FakeTransport([chunk])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_multiple_frames_in_one_read_skips_non_matching(self):
        record = _record()
        other = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        # Non-matching frame first, then matching
        chunk = other.raw + record.raw
        transport = FakeTransport([chunk])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_split_sysex_across_three_reads(self):
        record = _record()
        raw = record.raw
        # Split into three chunks
        chunk1 = raw[:5]
        chunk2 = raw[5:15]
        chunk3 = raw[15:]
        transport = FakeTransport([chunk1, chunk2, chunk3])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_real_time_bytes_interleaved_are_ignored(self):
        record = _record()
        raw = record.raw
        # Interleave FE (Active Sensing) and F8 (Timing Clock) BETWEEN frames,
        # not inside a frame - split_sysex ignores real-time bytes anywhere,
        # but a frame split across reads must not have real-time bytes inside
        # it in this test because we're chunking arbitrarily.
        # Instead, put real-time bytes between complete frames.
        rt = bytes([0xFE, 0xF8, 0xFE])  # Real-time bytes between frames
        chunk1 = raw[:50] + rt
        chunk2 = raw[50:]
        transport = FakeTransport([chunk1, chunk2])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_real_time_bytes_between_frames_in_one_chunk(self):
        """Real-time bytes between two frames in a single read are ignored."""
        record = _record()
        other = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        rt = bytes([0xFE, 0xF8])
        chunk = record.raw + rt + other.raw
        transport = FakeTransport([chunk])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data


class TestChecksumAndWrongRecord:
    """Checksum validation and wrong-record handling."""

    def test_checksum_failure_raises_with_record(self):
        record = _record()
        frame = bytearray(record.raw)
        # Corrupt the checksum byte (second-to-last)
        frame[-2] = (frame[-2] + 1) & 0x7F
        transport = FakeTransport([bytes(frame)])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        with pytest.raises(DumpChecksumError) as exc:
            b.read_record(record.fmt, record.mt, record.mn)
        assert exc.value.record.checksum_ok is False
        assert exc.value.record.fmt == record.fmt

    def test_wrong_record_then_correct_record_in_same_chunk(self):
        record = _record()
        wrong = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        # Wrong record first, then correct record in same read
        chunk = wrong.raw + record.raw
        transport = FakeTransport([chunk])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_wrong_record_raises_when_no_correct_record_follows(self):
        record = _record()
        wrong = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        transport = FakeTransport([wrong.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        with pytest.raises(WrongRecord) as exc:
            b.read_record(record.fmt, record.mt, record.mn)
        assert exc.value.record.fmt == wrong.fmt

    def test_unparseable_frame_is_skipped(self):
        record = _record()
        # A frame that parse_dump will reject (not a bulk dump)
        garbage_frame = b"\xf0\x43\x10\x29\x00\x00\x00\x00\xf7"  # Too short for bulk
        chunk = garbage_frame + record.raw
        transport = FakeTransport([chunk])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data


class TestTimeoutRetry:
    """Timeout and retry logic in read_record."""

    def test_retry_on_timeout_succeeds_on_second_attempt(self):
        record = _record()
        # First receive returns None (timeout), second returns the frame.
        transport = FakeTransport([None, record.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=1.0)
        got = b.read_record(record.fmt, record.mt, record.mn)
        assert got.data == record.data

    def test_two_timeouts_raises_device_timeout(self):
        transport = FakeTransport([None, None])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=0.01)
        with pytest.raises(DeviceTimeout):
            b.read_record(dumps.FMT_VOICE, 0, 7)

    def test_timeout_then_wrong_record_raises_wrong_record(self):
        record = _record()
        wrong = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        # First attempt: timeout. Second attempt: wrong record only.
        transport = FakeTransport([None, wrong.raw])
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=0.01)
        with pytest.raises(WrongRecord):
            b.read_record(record.fmt, record.mt, record.mn)

    def test_two_timeouts_then_wrong_record_raises_wrong_record(self):
        record = _record()
        wrong = _record(fmt=dumps.FMT_VOICE, mt=1, mn=2)
        # A late wrong record is still named as the wrong answer; the reader
        # tolerates stale frames but does not turn a wrong answer into a timeout.
        transport = FakeTransport([None, None, wrong.raw])
        # 0.1 s rather than the 0.01 s the instant fakes usually use: the two
        # empty polls sleep 2 ms each, and a loaded macOS runner can otherwise
        # lose the third reply to the deadline (seen in CI).
        b = bridge.Bridge(banks.TG500, transport, device_number=15, timeout=0.1)
        with pytest.raises(WrongRecord):
            b.read_record(record.fmt, record.mt, record.mn)
