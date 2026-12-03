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

"""A TG500 that is not there.

Every name here is invented, and no MIDI port is ever opened, so demo mode
is safe to run beside a session driving real hardware.
"""

from __future__ import annotations

__all__ = ["DemoDevice"]

#: Synthetic record sizes, in bytes, matching the TG500 bulk formats.
VOICE_BYTES = 206
PERFORMANCE_BYTES = 256
MULTI_BYTES = 254
DRUM_BYTES = 675
SETUP_BYTES = 288


class DemoDevice:
    """A synthetic TG500/SY85 for offline use."""

    def __init__(self, *, latency: float = 0.0, channel: int = 0) -> None:
        self.description = "demo (no MIDI ports opened)"
        self.channel = channel
        self.port: str | None = None
        self.recv_port: str | None = None
        self.latency = latency
        self._closed = False
        # Invented records, one of each kind, of the real record sizes.
        self.voice = bytes(VOICE_BYTES)
        self.performance = bytes(PERFORMANCE_BYTES)
        self.multi = bytes(MULTI_BYTES)
        self.drum = bytes(DRUM_BYTES)
        self.setup = bytes(SETUP_BYTES)

    def close(self) -> None:
        self._closed = True
