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

    def test_send_param_bytes(self):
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
