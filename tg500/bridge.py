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

"""A MIDI session with the TG500: transport, dump, parameter change, write-back.

The wire format is Yamaha's, built and parsed in :mod:`tg500.messages` and
:mod:`tg500.dumps`; this module adds the port, the reassembly of a byte
stream into complete SysEx frames, the request/retry discipline and the
write gate.  No port is opened at import time.

The TG500 answers a dump request on ``ESI M4U XT MIDI 4`` on the bench; the
port is always chosen by a name substring because the ALSA client number
changes between boots.
"""

from __future__ import annotations

import time
from typing import Any, Protocol, runtime_checkable

from tg500 import banks, dumps, messages
from vinsynlib import midi

__all__ = [
    "DEFAULT_BULK_GAP",
    "SEND_GAP",
    "Bridge",
    "ClosedGate",
    "DeviceError",
    "DeviceTimeout",
    "DumpChecksumError",
    "OpenGate",
    "ReadBackMismatch",
    "RtMidiTransport",
    "Transport",
    "WriteGate",
    "WriteRefused",
    "WrongRecord",
    "likely_ports",
    "list_ports",
]

#: Gap between outgoing messages, in seconds.  Zero on the bench: the unit's
#: own reply latency dominates any pacing this program could add.
SEND_GAP = 0.0

#: MIDI wire rate, used to wait out a bulk frame's own transmission time.
MIDI_BITS_PER_SECOND = 31250

#: Extra settle time after a bulk dump, above its wire time, in seconds.
#: The TG500 silently drops most performance bulk dumps when they arrive
#: back-to-back; this margin makes whole-bank sends reliable.  ``Bridge``
#: leaves it disabled by default so unit tests stay fast; real connections
#: pass this value.
DEFAULT_BULK_GAP = 0.05

#: The bench port, matched by substring rather than by client number.
BENCH_PORT = "ESI M4U XT MIDI 4"


# --- errors -----------------------------------------------------------------


class DeviceError(midi.DeviceError):
    """Something about the connection, not about the music."""


class DeviceTimeout(DeviceError):
    """No reply arrived within the configured timeout."""


class DumpChecksumError(DeviceError):
    """A reply whose stored checksum does not match its body."""

    def __init__(self, message: str, record: dumps.Record) -> None:
        super().__init__(message)
        self.record = record


class WrongRecord(DeviceError):
    """A reply arrived whose format, memory type or number did not match."""

    def __init__(self, message: str, record: dumps.Record) -> None:
        super().__init__(message)
        self.record = record


class WriteRefused(DeviceError):
    """A write the gate would not allow."""


class ReadBackMismatch(DeviceError):
    """A record read back after a write did not match what was sent."""

    def __init__(
        self,
        message: str,
        sent: dumps.Record,
        received: dumps.Record,
    ) -> None:
        super().__init__(message)
        self.sent = sent
        self.received = received


# --- transport abstraction --------------------------------------------------


@runtime_checkable
class Transport(Protocol):
    """A byte-oriented MIDI transport.

    Implementations move raw bytes in both directions and return ``None``
    from :meth:`receive` on a timeout.  They do not interpret SysEx.
    """

    @property
    def name(self) -> str: ...

    def send(self, frame: bytes) -> None: ...

    def receive(self, timeout: float) -> bytes | None: ...

    def close(self) -> None: ...

    def reopen(self, *, settle: float = 0.0) -> None: ...


@runtime_checkable
class WriteGate(Protocol):
    """The lock on writing: armed means writes may proceed."""

    armed: bool

    def check(self, action: str) -> None: ...


class OpenGate:
    """A gate that is armed: every check passes.  For tests and demo only."""

    def __init__(self) -> None:
        self.armed = True

    def check(self, action: str) -> None:
        return None


class ClosedGate:
    """A gate that refuses: the default when no gate was supplied."""

    def __init__(self) -> None:
        self.armed = False

    def check(self, action: str) -> None:
        raise WriteRefused(f"write gate is closed; cannot {action}")


# --- port helpers -----------------------------------------------------------


def _rtmidi() -> Any:
    try:
        import rtmidi
    except ImportError as exc:
        raise DeviceError(
            "python-rtmidi is not installed, so no MIDI port can be opened. "
            "tg500ed still runs with --demo, which opens none."
        ) from exc
    return rtmidi


def list_ports() -> tuple[list[str], list[str]]:
    """``(inputs, outputs)`` as rtmidi names them.  No port is opened."""
    rtmidi = _rtmidi()
    midi_in = rtmidi.MidiIn()
    midi_out = rtmidi.MidiOut()
    try:
        return list(midi_in.get_ports()), list(midi_out.get_ports())
    finally:
        for client in (midi_in, midi_out):
            try:
                client.delete()
            except Exception:  # pragma: no cover - teardown
                pass


def likely_ports() -> list[str]:
    """Ports whose name suggests the instrument.  Only an ordering hint."""
    try:
        _inputs, outputs = list_ports()
    except DeviceError:
        return []
    wanted = ("esi", "m4u", "tg", "yamaha", "tg500")
    return [port for port in outputs if any(w in port.lower() for w in wanted)]


# --- rtmidi transport -------------------------------------------------------


class RtMidiTransport:
    """A transport over python-rtmidi, opened by a port-name substring."""

    def __init__(self, substring: str, *, timeout: float = 2.0) -> None:
        if not substring:
            raise DeviceError("a port-name substring is required")
        self._substring = substring
        self._timeout = timeout
        self._open()

    def _open(self) -> None:
        inputs, outputs = list_ports()
        out_name = self._match(outputs, "output")
        in_name = self._match(inputs, "input")

        rtmidi = _rtmidi()
        self._out = rtmidi.MidiOut()
        self._in = rtmidi.MidiIn(queue_size_limit=8192)
        try:
            self._out.open_port(outputs.index(out_name))
            self._in.open_port(inputs.index(in_name))
            # Keep SysEx; drop clock and active-sensing noise.
            self._in.ignore_types(sysex=False)
        except Exception as exc:
            self.close()
            raise DeviceError(
                f"could not open ports {out_name!r}/{in_name!r}: {exc}"
            ) from exc
        self._name = out_name

    def reopen(self, *, settle: float = 0.0) -> None:
        """Close the ports, wait ``settle`` seconds, and open them again.

        A dropped reply can leave this session out of phase with the unit's
        stream, and waiting gives the operating system time to release the
        port before it is asked for again.
        """
        self.close()
        if settle:
            time.sleep(settle)
        self._open()

    def _match(self, names: list[str], direction: str) -> str:
        matches = [name for name in names if self._substring.lower() in name.lower()]
        if not matches:
            raise DeviceError(
                f"no {direction} port name contains {self._substring!r}; have {names}"
            )
        return matches[0]

    @property
    def name(self) -> str:
        return self._name

    def send(self, frame: bytes) -> None:
        self._out.send_message(list(frame))

    def receive(self, timeout: float) -> bytes | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            message = self._in.get_message()
            if message is not None:
                data = message[0]
                return bytes(data)
            time.sleep(0.002)
        return None

    def drain(self) -> None:
        """Empty the rtmidi input queue before a fresh request."""
        while True:
            message = self._in.get_message()
            if message is None:
                return

    def close(self) -> None:
        for client in (getattr(self, "_in", None), getattr(self, "_out", None)):
            if client is None:
                continue
            try:
                client.close_port()
            except Exception:  # pragma: no cover - teardown
                pass
            try:
                client.delete()
            except Exception:  # pragma: no cover - teardown
                pass


# --- bridge -----------------------------------------------------------------


class Bridge:
    """A session with one unit, over a transport."""

    def __init__(  # noqa: PLR0913 - the connection options are all optional
        self,
        profile: banks.Profile,
        transport: Transport,
        *,
        device_number: int = 15,
        timeout: float = 2.0,
        gate: WriteGate | None = None,
        bulk_gap: float | None = None,
    ) -> None:
        self.profile = profile
        self.transport = transport
        self.device_number = device_number
        self.timeout = timeout
        self.gate = gate
        self.bulk_gap = bulk_gap
        self._buffer = bytearray()

    # -- detection ----------------------------------------------------------

    def detect(self) -> banks.Profile | None:
        """Ask for each documented setup dump and pick the profile it proves.

        The TG500 answers ``0066SY`` and the SY85 ``0065SY``; trying both is
        what makes this a detection rather than an assumption.  The profile
        on the wire, never the port name, decides.
        """
        seen: set[str] = set()
        for profile in (banks.TG500, banks.SY85):
            fmt = profile.setup_format
            if fmt in seen:
                continue
            seen.add(fmt)
            self.send(messages.dump_request(self.device_number, fmt, 0, 0))
            for frame in self._receive_frames(self.timeout) or ():
                found = banks.detect_profile(frame)
                if found is not None:
                    self.profile = found
                    return found
        return None

    # -- low level ----------------------------------------------------------

    def send(self, frame: bytes) -> None:
        """Send one frame and pace the next one.

        A bulk dump also waits out its own MIDI transmission time plus
        :attr:`bulk_gap`; without that the TG500 drops most performance
        records sent as a quick batch.
        """
        self.transport.send(frame)
        delay = SEND_GAP
        if (
            self.bulk_gap is not None
            and len(frame) >= 4
            and frame[0] == messages.SYSEX_START
            and frame[1] == messages.YAMAHA
            and frame[3] == messages.BULK_ID
            and (frame[2] & 0xF0) == messages.BULK_DUMP_FUNCTION
        ):
            delay += len(frame) * 10 / MIDI_BITS_PER_SECOND + self.bulk_gap
        time.sleep(delay)

    def _extract_frames(self, data: bytes) -> tuple[list[bytes], bytes]:
        """Split complete frames off the front of ``data``.

        Bytes before the first ``F0`` are discarded; a partial trailing frame
        stays in the returned leftover.  Real-time bytes (F8..FF) inside frames
        are ignored by the parser, so we use ``with_positions=True`` to advance
        the buffer by the exact raw byte count consumed.
        """
        remaining = bytearray(data)
        frames: list[bytes] = []
        while True:
            found = messages.split_sysex(bytes(remaining), with_positions=True)
            if not found:
                break
            frame, end_index = found[0]
            del remaining[:end_index]
            frames.append(frame)
        return frames, bytes(remaining)

    def _receive_frames(self, timeout: float) -> list[bytes] | None:
        """Collect complete SysEx frames, reassembling split reads."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(deadline - time.monotonic(), 0.0)
            chunk = self.transport.receive(remaining)
            if chunk is None:
                break
            self._buffer.extend(chunk)
            frames, leftover = self._extract_frames(bytes(self._buffer))
            if frames:
                self._buffer = bytearray(leftover)
                return frames
        frames, leftover = self._extract_frames(bytes(self._buffer))
        if frames:
            self._buffer = bytearray(leftover)
            return frames
        return None

    def drain(self, settle: float = 0.02) -> None:
        """Discard replies already waiting in the transport's input queue.

        Only a transport with its own ``drain`` (the real rtmidi one) is
        flushed; scripted test transports keep their queued chunks so the
        retry/stale-frame tests still see them.
        """
        del settle
        self._buffer.clear()
        drain = getattr(self.transport, "drain", None)
        if callable(drain):
            try:
                drain()
            except Exception:
                pass

    # -- reads --------------------------------------------------------------

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        """Request one record, ignoring late frames until the match or timeout.

        A busy unit can answer an earlier request after the next one is sent;
        raising on the first wrong frame shifted every following read by one.
        The reader now keeps the last wrong record for the error, but waits
        for the matching one until the attempt's deadline.
        """
        request = messages.dump_request(self.device_number, fmt, mt, mn)
        last_wrong: dumps.Record | None = None
        for _attempt in range(2):
            self.drain()
            self.send(request)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                frames = self._receive_frames(max(deadline - time.monotonic(), 0.0))
                if frames is None:
                    time.sleep(0.002)
                    continue
                for frame in frames:
                    try:
                        record = dumps.parse_dump(frame)
                    except ValueError:
                        continue
                    if record.fmt != fmt or record.mt != mt or record.mn != mn:
                        last_wrong = record
                        continue
                    if not record.checksum_ok:
                        raise DumpChecksumError(
                            f"bad checksum for {fmt} mt={mt} mn={mn}", record
                        )
                    return record
        if last_wrong is not None:
            raise WrongRecord(
                f"expected {fmt} mt={mt} mn={mn}, "
                f"got {last_wrong.fmt} mt={last_wrong.mt} mn={last_wrong.mn}",
                last_wrong,
            )
        raise DeviceTimeout(f"no reply for {fmt} mt={mt} mn={mn}")

    def read_edit_buffer(self, fmt: str, mt: int = 127, mn: int = 0) -> dumps.Record:
        """Read an edit buffer (memory type 127) after a ROM bank select."""
        return self.read_record(fmt, mt, mn)

    def read_bulk_frame(self, fmt: str, mt: int, mn: int) -> bytes:
        """Request one raw bulk frame, ignoring late/stale frames."""
        request = messages.dump_request(self.device_number, fmt, mt, mn)
        expected = b"LM  " + fmt.encode("ascii")
        last_error: DeviceError | None = None
        for _attempt in range(2):
            self.drain()
            self.send(request)
            deadline = time.monotonic() + self.timeout
            while time.monotonic() < deadline:
                frames = self._receive_frames(max(deadline - time.monotonic(), 0.0))
                if frames is None:
                    time.sleep(0.002)
                    continue
                for frame in frames:
                    if (
                        len(frame) >= 34
                        and frame[0] == messages.SYSEX_START
                        and frame[1] == messages.YAMAHA
                        and frame[3] == messages.BULK_ID
                        and frame[6:16] == expected
                        and frame[30] == mt
                        and frame[31] == mn
                    ):
                        if messages.checksum(frame[6:-2]) != frame[-2]:
                            raise DeviceError(f"bad checksum for {fmt} mt={mt} mn={mn}")
                        return frame
            last_error = DeviceTimeout(f"no matching frame for {fmt} mt={mt} mn={mn}")
        if last_error is None:  # pragma: no cover - both attempts set it
            last_error = DeviceTimeout(f"no reply for {fmt} mt={mt} mn={mn}")
        raise last_error

    # -- parameters ---------------------------------------------------------

    def send_param(self, group: int, subgroup: int, param: int, value: int) -> None:
        """Send one parameter change."""
        if not self.profile.writes_allowed:
            raise WriteRefused(f"writes are disabled for profile {self.profile.name}")
        self.send(
            messages.parameter_change(self.device_number, group, subgroup, param, value)
        )

    # -- writes -------------------------------------------------------------

    def write_record(self, record: dumps.Record) -> None:
        """Send a record, but only if the gate is armed."""
        if not record.kind:
            raise WriteRefused("record has no kind")
        if not self.profile.writes_allowed:
            raise WriteRefused(f"writes are disabled for profile {self.profile.name}")
        if self.gate is None:
            raise WriteRefused("write gate is absent")
        self.gate.check(f"write {record.kind} mt={record.mt} mn={record.mn}")
        if not self.gate.armed:
            raise WriteRefused("write gate is not armed")
        self.send(
            messages.bulk_dump(
                self.device_number, record.fmt, record.mt, record.mn, record.data
            )
        )

    def read_back(self, record: dumps.Record) -> dumps.Record:
        """Read the same record back and compare its data."""
        read = self.read_record(record.fmt, record.mt, record.mn)
        if read.data != record.data:
            raise ReadBackMismatch("read-back data differs", record, read)
        return read
