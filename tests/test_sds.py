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
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""SDS frame codec and the download/upload handshake."""

from __future__ import annotations

import pytest

from tg500 import sds


def sample(number: int = 7, frames: int = 45) -> sds.SdsSample:
    words = tuple(((index * 37) % 65536) - 32768 for index in range(frames))
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=22675,
        frames=frames,
        loop_start=0,
        loop_end=frames - 1,
        loop_type=sds.LOOP_FORWARD,
    )
    return sds.SdsSample(header=header, words=words)


def test_header_and_packet_round_trip() -> None:
    original = sample()
    header = sds.parse_header(sds.build_header(original.header))
    assert header == original.header
    packet = sds.build_packet(0, 3, bytes(range(120)))
    number, payload = sds.parse_packet(packet)
    assert number == 3
    assert payload == bytes(range(120))


def test_file_round_trip_keeps_the_final_packet_padding() -> None:
    original = sample(frames=45)
    data = sds.build_file(original)
    parsed = sds.parse_file(data)
    assert parsed.header == original.header
    assert parsed.words[:45] == original.words
    assert sds.build_file(parsed) == data


def test_a_bad_packet_checksum_is_refused() -> None:
    packet = bytearray(sds.build_packet(0, 0, bytes(120)))
    packet[10] ^= 1
    with pytest.raises(sds.SdsError, match="checksum"):
        sds.parse_packet(bytes(packet))


def test_the_packet_number_wraps_at_128() -> None:
    many = sample(frames=40 * 130)
    data = sds.build_file(many)
    parsed = sds.parse_file(data)
    assert len(parsed.words) >= 40 * 130
    assert sds.build_file(parsed) == data


def test_dump_request_is_lsb_first() -> None:
    assert sds.dump_request(0, 0x2E) == bytes(
        [0xF0, 0x7E, 0x00, 0x03, 0x2E, 0x00, 0xF7]
    )


class FakeSdsTransport:
    """Answer one SDS download/upload from an in-memory sample."""

    def __init__(self, sample: sds.SdsSample) -> None:
        self.sample = sample
        self.queue: list[bytes] = []
        self.sent: list[bytes] = []
        self.header_sent = False
        self.packet = 0
        self.uploaded: list[bytes] = []

    def send(self, frame: bytes) -> None:
        self.sent.append(frame)
        if len(frame) == 7 and frame[3] == sds.SDS_DUMP_REQUEST:
            self.queue.append(sds.build_header(self.sample.header))
            self.header_sent = True
            self.packet = 0
        elif len(frame) == 6 and frame[3] == sds.SDS_WAIT:
            if self.header_sent and self.packet < self._packets():
                self.queue.append(self._packet(self.packet))
                self.packet += 1
        elif len(frame) == 6 and frame[3] == sds.SDS_CANCEL:
            self.queue.clear()
        elif len(frame) == 21 and frame[3] == sds.SDS_DUMP_HEADER:
            self.queue.append(sds.ack(0, 0))
        elif len(frame) == sds.DATA_PACKET_LEN and frame[3] == sds.SDS_DATA_PACKET:
            self.uploaded.append(frame)
            self.queue.append(sds.ack(0, frame[4]))

    def _packets(self) -> int:
        per_packet = sds.PAYLOAD_LEN // self.sample.header.bytes_per_word
        return (len(self.sample.words) + per_packet - 1) // per_packet

    def _packet(self, index: int) -> bytes:
        width = self.sample.header.bytes_per_word
        per_packet = sds.PAYLOAD_LEN // width
        payload = sds._encode_words(self.sample.words, self.sample.header.bits)
        chunk = payload[index * per_packet * width : (index + 1) * per_packet * width]
        if len(chunk) < sds.PAYLOAD_LEN:
            missing = (sds.PAYLOAD_LEN - len(chunk)) // width
            chunk += sds._encode_words((0,) * missing, self.sample.header.bits)
        return sds.build_packet(0, index % 128, chunk)

    def receive(self, timeout: float) -> bytes | None:
        del timeout
        return self.queue.pop(0) if self.queue else None


def test_probe_reads_the_header_and_cancels() -> None:
    transport = FakeSdsTransport(sample())
    client = sds.SdsClient(transport, gap=0)
    header = client.probe(7)
    assert header is not None and header.number == 7
    assert transport.sent[-1][3] == sds.SDS_CANCEL


def test_download_reassembles_every_word() -> None:
    original = sample(frames=45)
    transport = FakeSdsTransport(original)
    client = sds.SdsClient(transport, gap=0)
    downloaded = client.download(7)
    assert downloaded.header == original.header
    assert downloaded.words[:45] == original.words


def test_upload_sends_header_and_packets() -> None:
    original = sample(frames=45)
    transport = FakeSdsTransport(original)
    client = sds.SdsClient(transport, gap=0)
    client.upload(original)
    assert transport.uploaded
    assert transport.sent[0][3] == sds.SDS_DUMP_HEADER


def test_matches_ignores_the_final_packet_fill() -> None:
    original = sample(frames=45)
    parsed = sds.parse_file(sds.build_file(original))
    assert parsed.matches(original)
    changed = sds.SdsSample(
        header=parsed.header,
        words=(
            *parsed.words[:44],
            parsed.words[44] + 1,
            *parsed.words[45:],
        ),
    )
    assert not changed.matches(original)


def test_matches_checks_the_header() -> None:
    original = sample(frames=45)
    other = sds.SdsSample(
        header=sds.SampleHeader(
            channel=original.header.channel,
            number=original.header.number,
            bits=16,
            period_ns=original.header.period_ns + 1,
            frames=original.header.frames,
            loop_start=original.header.loop_start,
            loop_end=original.header.loop_end,
            loop_type=original.header.loop_type,
        ),
        words=original.words,
    )
    assert not other.matches(original)


def test_open_loop_sends_header_then_packets_without_handshake() -> None:
    original = sample(frames=45)
    transport = FakeSdsTransport(original)
    client = sds.SdsClient(transport, gap=0)
    client.upload_open_loop(original, gap=0)
    assert len(transport.sent) == 1 + 2  # header + two packets for 45 words
    assert len(transport.sent[0]) == sds.HEADER_LEN
    assert all(len(frame) == sds.DATA_PACKET_LEN for frame in transport.sent[1:])
    assert all(frame[3] != sds.SDS_ACK for frame in transport.sent)
