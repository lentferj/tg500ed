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

"""A fake MIDI transport for tests: scripted byte chunks, no rtmidi."""

from __future__ import annotations

from collections.abc import Iterable


class FakeTransport:
    """A transport whose replies come from a scripted queue of byte chunks.

    :meth:`send` records every frame.  :meth:`receive` returns the next queued
    chunk, or ``None`` when the queue is empty, which the bridge reads as a
    timeout.  A chunk may be a partial frame, a whole frame, or several frames
    in one read; reassembly is the bridge's job.
    """

    def __init__(
        self,
        replies: Iterable[bytes | None] | bytes | None = None,
        *,
        name: str = "fake",
    ) -> None:
        if replies is None:
            self._chunks: list[bytes | None] = []
        elif isinstance(replies, (bytes, bytearray)):
            self._chunks = [bytes(replies)]
        else:
            self._chunks = list(replies)
        self._name = name
        self.sent: list[bytes] = []
        self.closed = False

    @property
    def name(self) -> str:
        return self._name

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))

    def receive(self, _timeout: float = 0.0) -> bytes | None:
        if not self._chunks:
            return None
        return self._chunks.pop(0)

    def close(self) -> None:
        self.closed = True

    def reopen(self, *, settle: float = 0.0) -> None:
        """Reopen after :meth:`close`; a fake holds no port to reopen."""
        del settle
        self.closed = False

    def enqueue(self, chunk: bytes | None) -> None:
        """Append one more reply chunk after construction."""
        self._chunks.append(None if chunk is None else bytes(chunk))

    def __enter__(self) -> FakeTransport:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
