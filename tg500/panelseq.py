# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 or (at your option) any later version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR
# A PARTICULAR PURPOSE. See the GNU General Public License for more details.

"""The proven Wave Edit assignment switch sequence.

The TG500 has no MIDI readback for the waveform table, so this module only
*drives* the twelve remote panel switches.  It reproduces the sequence that
was run on the unit on 2026-12-06 to enable W00-W25 and set their From/To
ranges; nothing here can verify the result.

The sequence starts on the **Assign** screen of the waveform *before* the
first one to assign.  One iteration does:

``exit`` x3 -> UTL, ``enter`` -> UTL WAVE, ``plus`` -> next waveform,
``edit`` -> Wave Edit, ``enter`` -> subpage menu,
``page plus enter`` -> 1-2 Enable, ``plus`` -> on,
``page minus enter`` -> 1-1 Assign, then ``right`` and ``plus`` x N to raise
``To`` by ``N = samples - 1``.

The TG500 sets ``From`` to the next free sample when a waveform is enabled, so
only ``To`` is driven.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Sequence
from typing import Any

from tg500 import messages, wvall

__all__ = [
    "PANEL_SWITCHES",
    "PanelSequenceError",
    "PanelTapper",
    "assignment_steps",
    "waveform_assignments",
]

#: The twelve switches the TG500 exposes over the remote-switch message.
PANEL_SWITCHES: dict[str, int] = {
    "play": 0,
    "edit": 1,
    "store": 2,
    "utility": 3,
    "left": 4,
    "right": 5,
    "page": 6,
    "memory": 7,
    "minus": 8,
    "plus": 9,
    "enter": 10,
    "exit": 11,
}


class PanelSequenceError(ValueError):
    """A waveform group cannot be assigned by the proven sequence."""


def assignment_steps(extra: int, *, advance: bool = True) -> tuple[str, ...]:
    """The switch names that assign the current or next waveform.

    ``extra`` is ``samples - 1``; zero is a single-sample waveform and skips
    the ``right``/``plus`` pair.  With ``advance`` the sequence starts on the
    previous waveform's Assign screen and moves to the next waveform; without
    it, it assigns the waveform the panel is already on.  The first target
    waveform W0 has no previous screen, so its sequence must not advance.
    """
    if extra < 0:
        raise PanelSequenceError(f"extra sample count {extra} is negative")
    prefix: tuple[str, ...] = ("exit", "exit", "exit", "enter")
    if advance:
        prefix += ("plus",)
    steps: tuple[str, ...] = (
        *prefix,
        "edit",
        "enter",
        "page",
        "plus",
        "enter",
        "plus",
        "page",
        "minus",
        "enter",
    )
    if extra:
        steps += ("right",) + ("plus",) * extra
    return steps


def waveform_assignments(
    image: wvall.WaveImage,
    waveforms: Iterable[int] | None = None,
    *,
    base: int = 0,
) -> tuple[tuple[int, str, int, int, int, tuple[str, ...]], ...]:
    """The assignment sequence for each selected waveform, in source order.

    Returns ``(waveform_number, name, first_sample, last_sample, extra, steps)``
    per waveform.  ``waveforms=None`` selects every waveform.  The sequence
    always advances to the next waveform number, so the panel must start on
    the Assign screen immediately before the first returned waveform.
    """
    available = {wave.index: wave for wave in image.waveforms}
    if waveforms is None:
        wave_list = list(image.waveforms)
    else:
        requested = list(dict.fromkeys(waveforms))
        missing = sorted(set(requested).difference(available))
        if missing:
            raise PanelSequenceError(
                "source has no waveform(s) " + ", ".join(map(str, missing))
            )
        wave_list = [available[number] for number in requested]
    result: list[tuple[int, str, int, int, int, tuple[str, ...]]] = []
    for position, wave in enumerate(wave_list):
        first, last = wave.sample_range
        extra = len(wave.samples) - 1
        advance = base != 0 or position > 0
        result.append(
            (
                wave.index,
                wave.name,
                first,
                last,
                extra,
                assignment_steps(extra, advance=advance),
            )
        )
    return tuple(result)


class PanelTapper:
    """Send the remote-switch taps for one or more assignment sequences."""

    def __init__(
        self,
        device: Any,
        *,
        press: float = 0.06,
        release: float = 0.12,
        settle: float = 0.3,
    ) -> None:
        self._device = device
        self._press = float(press)
        self._release = float(release)
        self._settle = float(settle)

    def tap(self, name: str) -> None:
        """Press and release one named switch."""
        try:
            number = PANEL_SWITCHES[name]
        except KeyError:
            raise PanelSequenceError(f"unknown panel switch {name!r}") from None
        self._device.send(messages.switch_remote(number, True))
        time.sleep(self._press)
        self._device.send(messages.switch_remote(number, False))
        time.sleep(self._release)

    def run(self, steps: Sequence[str]) -> None:
        """Run one sequence and settle before the next waveform."""
        for name in steps:
            self.tap(name)
        time.sleep(self._settle)
