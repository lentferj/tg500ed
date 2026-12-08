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

"""The MIDI Sample Dump Standard (SDS) used by the TG500's wave memory.

This module is deliberately two layers:

* :func:`parse_header`, :func:`parse_packet`, :func:`parse_file` and their
  builders are pure frame codecs.  The captured ``sample*.syx`` files exercise
  them without a port.
* :class:`SdsClient` performs the handshake over a transport with ``send`` and
  ``receive`` methods.  It is the only part that touches a unit.

The TG500 accepts 8..16-bit SDS data and clamps sample numbers above ``$1f``
to ``$1f``.  The codec keeps the sample's declared bit depth and signed words,
so a dump can be written back without an implicit conversion.

SDS is not protected by bulk protect.  A caller that writes samples must take
an SDS backup first and dump the result back; this module never decides that
policy for the caller.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Protocol

from tg500 import messages

__all__ = [
    "DATA_PACKET_LEN",
    "PAYLOAD_LEN",
    "SAMPLE_NAME_MAX",
    "SampleHeader",
    "SdsClient",
    "SdsError",
    "SdsSample",
    "SdsTimeout",
    "ack",
    "build_file",
    "build_header",
    "build_packet",
    "cancel",
    "dump_request",
    "nak",
    "parse_file",
    "parse_header",
    "parse_packet",
    "wait",
    "wait_request",
]

SYSEX_START = 0xF0
SYSEX_END = 0xF7
UNIVERSAL_NON_REALTIME = 0x7E
SDS_DUMP_HEADER = 0x01
SDS_DATA_PACKET = 0x02
SDS_DUMP_REQUEST = 0x03
SDS_WAIT = 0x7C
SDS_CANCEL = 0x7D
SDS_NAK = 0x7E
SDS_ACK = 0x7F

HEADER_LEN = 21
DATA_PACKET_LEN = 127
PAYLOAD_LEN = 120
PAYLOAD_START = 5
CHECKSUM_POS = 125
SAMPLE_NAME_MAX = 127

#: SDS loop types.
LOOP_FORWARD = 0x00
LOOP_ALTERNATE = 0x01
LOOP_OFF = 0x7F


class SdsError(ValueError):
    """A frame or sample is not valid SDS."""


class SdsTimeout(SdsError):
    """The unit did not answer in time."""


@dataclass(frozen=True)
class SampleHeader:
    """The 21-byte SDS dump header."""

    channel: int
    number: int
    bits: int
    period_ns: int
    frames: int
    loop_start: int
    loop_end: int
    loop_type: int

    @property
    def rate(self) -> float:
        if self.period_ns <= 0:
            return 0.0
        return 1.0e9 / self.period_ns

    @property
    def seconds(self) -> float:
        return self.frames / self.rate if self.rate else 0.0

    @property
    def bytes_per_word(self) -> int:
        return (self.bits + 6) // 7


@dataclass(frozen=True)
class SdsSample:
    """A parsed sample: its header and signed words."""

    header: SampleHeader
    words: tuple[int, ...]

    def matches(self, other: SdsSample) -> bool:
        """Whether two dumps describe the same sample.

        The final SDS packet may carry extra words after ``frames``; they are
        packet fill, not sample data, and the TG500 does not preserve them.
        Compare the header and the declared frames only.
        """
        a, b = self.header, other.header
        if (
            a.bits,
            a.period_ns,
            a.frames,
            a.loop_start,
            a.loop_end,
            a.loop_type,
        ) != (
            b.bits,
            b.period_ns,
            b.frames,
            b.loop_start,
            b.loop_end,
            b.loop_type,
        ):
            return False
        return self.words[: a.frames] == other.words[: b.frames]

    @property
    def pcm16(self) -> bytes:
        """The words as little-endian signed 16-bit PCM, for WAV export."""
        if self.header.bits != 16:
            raise SdsError("only 16-bit samples have a direct PCM16 form")
        out = bytearray()
        for word in self.words:
            out += int(word).to_bytes(2, "little", signed=True)
        return bytes(out)


def _le7(data: bytes) -> int:
    value = 0
    for index, byte in enumerate(data):
        value |= (byte & 0x7F) << (7 * index)
    return value


def _put_le7(value: int, width: int) -> bytes:
    if value < 0:
        raise SdsError("a seven-bit field cannot be negative")
    return bytes((value >> (7 * index)) & 0x7F for index in range(width))


def _require_frame(frame: bytes, length: int, kind: str) -> None:
    if len(frame) != length:
        raise SdsError(f"{kind} is {len(frame)} bytes, expected {length}")
    if frame[0] != SYSEX_START or frame[-1] != SYSEX_END:
        raise SdsError(f"{kind} is not a complete SysEx frame")


def parse_header(frame: bytes) -> SampleHeader:
    """Parse one 21-byte SDS dump header."""
    _require_frame(frame, HEADER_LEN, "SDS header")
    if frame[1] != UNIVERSAL_NON_REALTIME or frame[3] != SDS_DUMP_HEADER:
        raise SdsError("not an SDS dump header")
    return SampleHeader(
        channel=frame[2] & 0x0F,
        number=_le7(frame[4:6]),
        bits=frame[6],
        period_ns=_le7(frame[7:10]),
        frames=_le7(frame[10:13]),
        loop_start=_le7(frame[13:16]),
        loop_end=_le7(frame[16:19]),
        loop_type=frame[19],
    )


def build_header(header: SampleHeader) -> bytes:
    """Build the 21-byte SDS dump header."""
    if not 0 <= header.channel <= 15:
        raise SdsError("SDS channel must be 0..15")
    if not 0 <= header.number <= 0x3FFF:
        raise SdsError("SDS sample number must be 0..16383")
    if not 8 <= header.bits <= 16:
        raise SdsError("the TG500 accepts 8..16-bit samples")
    return bytes(
        [
            SYSEX_START,
            UNIVERSAL_NON_REALTIME,
            header.channel,
            SDS_DUMP_HEADER,
            *_put_le7(header.number, 2),
            header.bits,
            *_put_le7(header.period_ns, 3),
            *_put_le7(header.frames, 3),
            *_put_le7(header.loop_start, 3),
            *_put_le7(header.loop_end, 3),
            header.loop_type & 0x7F,
            SYSEX_END,
        ]
    )


def parse_packet(frame: bytes) -> tuple[int, bytes]:
    """Parse one 127-byte data packet, returning its number and payload."""
    _require_frame(frame, DATA_PACKET_LEN, "SDS data packet")
    if frame[1] != UNIVERSAL_NON_REALTIME or frame[3] != SDS_DATA_PACKET:
        raise SdsError("not an SDS data packet")
    checksum = 0
    for byte in frame[1:CHECKSUM_POS]:
        checksum ^= byte
    if checksum & 0x7F != frame[CHECKSUM_POS]:
        raise SdsError("SDS data packet checksum does not match")
    return frame[4], bytes(frame[PAYLOAD_START : PAYLOAD_START + PAYLOAD_LEN])


def build_packet(channel: int, packet: int, payload: bytes) -> bytes:
    """Build one 127-byte data packet, padding a short payload with zeros."""
    if not 0 <= channel <= 15:
        raise SdsError("SDS channel must be 0..15")
    if not 0 <= packet <= 127:
        raise SdsError("SDS packet number must be 0..127")
    body = bytearray(payload[:PAYLOAD_LEN])
    if len(body) > PAYLOAD_LEN:
        raise SdsError("SDS payload is longer than 120 bytes")
    body.extend(bytes(PAYLOAD_LEN - len(body)))
    if any(byte > 0x7F for byte in body):
        raise SdsError("SDS payload must be seven-bit")
    frame = bytearray(
        [SYSEX_START, UNIVERSAL_NON_REALTIME, channel, SDS_DATA_PACKET, packet]
    )
    frame.extend(body)
    checksum = 0
    for byte in frame[1:]:
        checksum ^= byte
    frame.append(checksum & 0x7F)
    frame.append(SYSEX_END)
    return bytes(frame)


def _decode_words(payload: bytes, bits: int, count: int) -> list[int]:
    width = (bits + 6) // 7
    shift = width * 7 - bits
    sign = 1 << (bits - 1)
    words: list[int] = []
    for index in range(count):
        chunk = payload[index * width : (index + 1) * width]
        if len(chunk) != width:
            raise SdsError("SDS payload ended in the middle of a word")
        value = 0
        for byte in chunk:
            value = (value << 7) | byte
        value >>= shift
        words.append(value - sign)
    return words


def _encode_words(words: tuple[int, ...], bits: int) -> bytes:
    width = (bits + 6) // 7
    shift = width * 7 - bits
    sign = 1 << (bits - 1)
    out = bytearray()
    for word in words:
        value = (word + sign) << shift
        chunk = bytearray(width)
        for index in range(width - 1, -1, -1):
            chunk[index] = value & 0x7F
            value >>= 7
        out.extend(chunk)
    return bytes(out)


def parse_file(data: bytes) -> SdsSample:
    """Parse a captured SDS ``.syx`` stream into one sample."""
    frames = messages.split_sysex(data)
    if not frames:
        raise SdsError("the file holds no SysEx frames")
    header = parse_header(frames[0])
    payload = bytearray()
    for expected, frame in enumerate(frames[1:]):
        packet, body = parse_packet(frame)
        if packet != expected % 128:
            raise SdsError(
                f"SDS packet {packet} arrived where {expected % 128} was expected"
            )
        payload.extend(body)
    # A captured packet may carry a full final word group even when the
    # header's frame count stops earlier.  Keep every word the stream held so
    # a backup can be written back byte-for-byte.
    width = header.bytes_per_word
    words = _decode_words(bytes(payload), header.bits, len(payload) // width)
    return SdsSample(header=header, words=tuple(words))


def build_file(sample: SdsSample) -> bytes:
    """Build the header and data packets for one sample."""
    header = sample.header
    if len(sample.words) < header.frames:
        raise SdsError(
            f"sample has {len(sample.words)} words, header says {header.frames}"
        )
    payload = _encode_words(sample.words, header.bits)
    width = header.bytes_per_word
    per_packet = PAYLOAD_LEN // width
    frames = [build_header(header)]
    for index in range(0, header.frames, per_packet):
        chunk = payload[index * width : (index + per_packet) * width]
        if len(chunk) < PAYLOAD_LEN:
            # The last packet is padded with encoded zero words, not zero
            # bytes: a zero byte decodes to the minimum signed value.
            missing = (PAYLOAD_LEN - len(chunk)) // width
            chunk += _encode_words((0,) * missing, header.bits)
        frames.append(build_packet(header.channel, (len(frames) - 1) % 128, chunk))
    return b"".join(frames)


def dump_request(channel: int, number: int) -> bytes:
    """The standard SDS dump request for one sample number."""
    if not 0 <= channel <= 15:
        raise SdsError("SDS channel must be 0..15")
    return bytes(
        [
            SYSEX_START,
            UNIVERSAL_NON_REALTIME,
            channel,
            SDS_DUMP_REQUEST,
            *_put_le7(number, 2),
            SYSEX_END,
        ]
    )


def wait_request(channel: int) -> bytes:
    """The TG500's Sample Receive prompt: a dump request for one sample."""
    return dump_request(channel, 0)


def _handshake(channel: int, kind: int, packet: int) -> bytes:
    return bytes(
        [SYSEX_START, UNIVERSAL_NON_REALTIME, channel, kind, packet & 0x7F, SYSEX_END]
    )


def ack(channel: int, packet: int) -> bytes:
    return _handshake(channel, SDS_ACK, packet)


def nak(channel: int, packet: int) -> bytes:
    return _handshake(channel, SDS_NAK, packet)


def wait(channel: int, packet: int) -> bytes:
    return _handshake(channel, SDS_WAIT, packet)


def cancel(channel: int, packet: int) -> bytes:
    return _handshake(channel, SDS_CANCEL, packet)


class _Transport(Protocol):
    def send(self, frame: bytes) -> None: ...
    def receive(self, timeout: float) -> bytes | None: ...


class SdsClient:
    """SDS download/upload over a MIDI transport.

    The handshake is the standard one: WAIT asks for a packet, ACK accepts
    it, NAK asks for it again.  The TG500's own replies are the authority; a
    timeout is reported rather than guessed around.
    """

    def __init__(
        self,
        transport: _Transport,
        *,
        channel: int = 0,
        timeout: float = 2.0,
        gap: float = 0.02,
    ) -> None:
        self.transport = transport
        self.channel = channel
        self.timeout = timeout
        self.gap = gap
        self._buffer = bytearray()

    def _send(self, frame: bytes) -> None:
        self.transport.send(frame)
        if self.gap:
            time.sleep(self.gap)

    def _receive(self, timeout: float) -> bytes | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = messages.split_sysex(bytes(self._buffer), with_positions=True)
            if found:
                frame, end = found[0]
                del self._buffer[:end]
                return frame
            chunk = self.transport.receive(max(deadline - time.monotonic(), 0.0))
            if chunk is None:
                continue
            self._buffer.extend(chunk)
        return None

    def drain(self) -> None:
        """Discard everything already waiting in the input queue."""
        while self._receive(0.01) is not None:
            pass

    def _expect(self, timeout: float) -> bytes:
        frame = self._receive(timeout)
        if frame is None:
            raise SdsTimeout("the unit did not answer the SDS request")
        return frame

    def wait_request(self, timeout: float) -> int:
        """Wait for the unit's Sample Receive dump request and return its number."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            frame = self._receive(max(deadline - time.monotonic(), 0.0))
            if frame is None:
                continue
            if (
                len(frame) == 7
                and frame[1] == UNIVERSAL_NON_REALTIME
                and frame[3] == SDS_DUMP_REQUEST
            ):
                return _le7(frame[4:6])
        raise SdsTimeout("the unit did not send a Sample Receive request")

    def probe(self, number: int) -> SampleHeader | None:
        """Ask for a header and cancel the data stream immediately."""
        self.drain()
        self._send(dump_request(self.channel, number))
        self._send(wait(self.channel, 0))
        try:
            frame = self._receive(self.timeout)
        finally:
            self._send(cancel(self.channel, 0))
            self.drain()
        if frame is None or len(frame) != HEADER_LEN:
            return None
        try:
            header = parse_header(frame)
        except SdsError:
            return None
        return header

    def download(self, number: int, *, header: SampleHeader | None = None) -> SdsSample:
        """Dump one sample completely."""
        self.drain()
        # A probe cancels its dump after the header, so a download always
        # starts a fresh request.  A supplied header is only an expectation.
        self._send(dump_request(self.channel, number))
        self._send(wait(self.channel, 0))
        frame = self._expect(self.timeout)
        header = parse_header(frame)
        if header.number != number:
            raise SdsError(f"asked for sample {number}, unit answered {header.number}")
        width = header.bytes_per_word
        per_packet = PAYLOAD_LEN // width
        packets = (header.frames + per_packet - 1) // per_packet
        payload = bytearray()
        # The TG500 answers ACK(p)+WAIT(p) with data packet p.  The ACK is
        # for the previous packet (the header, for p=0) and the WAIT asks
        # for this one; after the last packet one more ACK closes the dump.
        for packet in range(packets):
            for _attempt in range(4):
                self._send(ack(self.channel, packet % 128))
                self._send(wait(self.channel, packet % 128))
                try:
                    frame = self._expect(self.timeout)
                except SdsTimeout:
                    continue
                if len(frame) == 6:
                    if frame[3] == SDS_NAK:
                        continue
                    if frame[3] in (SDS_ACK, SDS_WAIT):
                        continue
                    raise SdsError(f"unexpected SDS handshake {frame[3]:02X}")
                got, body = parse_packet(frame)
                if got != packet % 128:
                    continue
                payload.extend(body)
                break
            else:
                self._send(cancel(self.channel, packet % 128))
                raise SdsTimeout(f"sample {number}: no packet {packet}")
        self._send(ack(self.channel, packets % 128))
        width = header.bytes_per_word
        words = _decode_words(bytes(payload), header.bits, len(payload) // width)
        return SdsSample(header=header, words=tuple(words))

    def upload_open_loop(
        self, sample: SdsSample, *, gap: float = 0.05, channel: int | None = None
    ) -> None:
        """Send one sample without waiting for SDS handshakes.

        The TG500 accepts an unsolicited sample dump and appends it to the
        next free slot; Sector101's tutorial sends samples this way with C6.
        The caller is responsible for pacing and for having taken a backup.
        ``channel`` overrides the sample header's channel for this dump.
        """
        if channel is not None and channel != sample.header.channel:
            sample = SdsSample(
                header=replace(sample.header, channel=channel), words=sample.words
            )
        self.drain()
        for frame in messages.split_sysex(build_file(sample)):
            self.transport.send(frame)
            if gap:
                time.sleep(gap)

    def upload(self, sample: SdsSample) -> None:
        """Send one sample with the SDS handshake.

        This is for a unit that is already in Sample Receive and has sent a
        dump request.  An unsolicited dump uses :meth:`upload_open_loop`.
        """
        self.drain()
        header = sample.header
        self._send(build_header(header))
        self._wait_handshake(0, "header")
        payload = _encode_words(sample.words, header.bits)
        width = header.bytes_per_word
        per_packet = PAYLOAD_LEN // width
        packets = (header.frames + per_packet - 1) // per_packet
        for packet in range(packets):
            chunk = payload[
                packet * per_packet * width : (packet + 1) * per_packet * width
            ]
            frame = build_packet(header.channel, packet % 128, chunk)
            for _attempt in range(4):
                self._send(frame)
                result = self._wait_handshake(packet % 128, f"packet {packet}")
                if result != SDS_NAK:
                    break
            else:
                self._send(cancel(self.channel, packet % 128))
                raise SdsTimeout(f"sample {header.number}: packet {packet} refused")

    def _wait_handshake(self, packet: int, what: str) -> int:
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            frame = self._receive(max(deadline - time.monotonic(), 0.0))
            if frame is None:
                break
            if len(frame) == 6 and frame[1] == UNIVERSAL_NON_REALTIME:
                kind = frame[3]
                if kind == SDS_WAIT:
                    continue
                if kind in (SDS_ACK, SDS_NAK, SDS_CANCEL):
                    if frame[4] != packet % 128 and kind != SDS_CANCEL:
                        continue
                    return kind
        raise SdsTimeout(f"the unit did not acknowledge the SDS {what}")
