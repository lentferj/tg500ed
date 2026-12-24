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

"""The ``d`` detail view for a voice or performance record.

One builder serves the library window and both import windows.  It decodes a
record's parameters through :mod:`tg500.model` and answers the question the
parameter tables cannot: *which samples does this record play?*  A voice names
a wave (a memory bank and a wave number); a user-RAM wave (bank 3) stands for
a waveform of key-ranged samples, which live in a stored wave set or in the
wave image of the file being imported.  A performance reaches samples through
its layers' voices.

The builder is pure text.  Where the samples come from is the caller's
business, passed in as two small callbacks:

``describe_wave(voice_wave, data) -> list[str]``
    The sample lines for one voice's wave reference.
``resolve_voice(reference) -> (name, data[, describe_wave]) | None``
    The voice a performance layer points at, when the caller can find it.
    An optional third item replaces ``describe_wave`` for that voice, for
    callers whose samples are found through the voice's own row.

Nothing here opens a MIDI port or touches a device.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from tg500 import bundle, dumps, model, sampleplan, sds, wvall
from tg500ed.ui.legend import Legend

__all__ = [
    "RecordDetailScreen",
    "build_detail",
    "lines_from_image",
    "lines_from_stored_set",
    "wave_reference",
]

#: ``describe_wave(voice_wave, data)`` -- see the module docstring.
WaveDescriber = Callable[[sampleplan.VoiceWave, bytes], list[str]]
#: ``resolve_voice(reference)`` -- see the module docstring.
VoiceResolver = Callable[[bundle.Reference], "tuple[Any, ...] | None"]

_PAGE_TITLES = {
    "common": "Level / name",
    "osc": "Oscillator",
    "aeg": "AEG",
    "filter": "Filter",
    "peg": "PEG",
    "lfo": "LFO",
    "ctrl": "Controller",
    "effect": "Effect",
}

_INDENT = "  "


# --- small formatters --------------------------------------------------------


def _note(key: int) -> str:
    try:
        return wvall.note_name(int(key))
    except (ValueError, TypeError):
        return str(key)


def _key_from_code(code: int) -> int:
    """The MIDI key a 16-bit key code stands for (see :func:`wvall.key_code`)."""
    key = round((int(code) & 0x7FFF) / wvall.KEY_CODE_STEP) + 1
    return min(max(key, 0), wvall.HIGHEST_KEY)


def _value(binding: model.Binding, data: bytes) -> str:
    """One decoded parameter value, or ``?`` where the wire value is illegal."""
    try:
        return str(binding.get(data))
    except (ValueError, IndexError, KeyError):
        return "?"


def _binding_lines(
    bindings: Any, data: bytes, *, indent: str = _INDENT
) -> list[str]:
    return [
        f"{indent}{binding.param.name}: {_value(binding, data)}"
        for binding in bindings
    ]


def _rate_text(period_ns: int) -> str:
    if period_ns <= 0:
        return "rate ?"
    hertz = 1_000_000_000 / period_ns
    return f"{hertz / 1000:.2f} kHz"


def _loop_text(loop_type: int, start: int, end: int) -> str:
    if loop_type == sds.LOOP_OFF:
        return "no loop"
    kind = "alternating" if loop_type == sds.LOOP_ALTERNATE else "forward"
    return f"loop {kind} {start}-{end}"


# --- wave references ---------------------------------------------------------


def wave_reference(data: bytes) -> sampleplan.VoiceWave | None:
    """A voice's wave bank and number, or ``None`` if the bytes are not legal."""
    try:
        return sampleplan.parse_voice_wave(bytes(data))
    except sampleplan.SamplePlanError:
        return None


def _wave_title(wave: sampleplan.VoiceWave) -> str:
    if wave.bank == sampleplan.VOICE_WAVE_USER_BANK:
        return f"user-RAM wave W{wave.number:02d} (bank int)"
    return f"{wave.bank_name} wave {wave.number}"


def lines_from_stored_set(stored: Any, wave_number: int) -> list[str]:
    """Describe one waveform's samples from a stored wave set.

    Rate comes from the stored SDS period and the key range from the sample's
    ``0040SA`` keymap; a sample without a keymap shows no range.
    """
    waveform = next(
        (item for item in stored.waveforms if int(item.number) == int(wave_number)),
        None,
    )
    if waveform is None:
        return [
            f"wave W{int(wave_number):02d} is not in the linked set "
            f"{str(stored.set_digest)[:12]}"
        ]
    lines = [
        f"waveform W{waveform.number:02d} '{waveform.name}' "
        f"from set {str(stored.set_digest)[:12]} "
        f"({len(waveform.samples)} sample(s))"
    ]
    for number in waveform.samples:
        sample = stored.sample(number)
        if sample is None:
            lines.append(f"{_INDENT}sample {number:02d}: missing from the set")
            continue
        keys = ""
        keymap = stored.keymaps.get(number)
        if keymap is not None:
            try:
                parsed = wvall.parse_keymap_payload(bytes(keymap.payload))
            except wvall.WvallError:
                parsed = None
            if parsed is not None:
                low = _key_from_code(parsed.low_code)
                high = _key_from_code(parsed.high_code)
                keys = (
                    f"keys {_note(low)}-{_note(high)} "
                    f"(root {_note(parsed.original_key)})  "
                )
        seconds = (
            sample.frames * sample.period_ns / 1_000_000_000
            if sample.period_ns > 0
            else 0.0
        )
        lines.append(
            f"{_INDENT}sample {sample.number:02d}: {keys}"
            f"{_rate_text(sample.period_ns)}  {sample.frames} frames "
            f"({seconds:.2f} s)  "
            f"{_loop_text(sample.loop_type, sample.loop_start, sample.loop_end)}"
        )
    return lines


def lines_from_image(image: Any, wave_number: int) -> list[str]:
    """Describe one waveform's samples from a decoded ``SY85WVALL`` image."""
    waveform = next(
        (item for item in image.waveforms if int(item.index) == int(wave_number)),
        None,
    )
    if waveform is None:
        return [f"wave W{int(wave_number):02d} is not in the source's wave image"]
    lines = [
        f"waveform W{waveform.index:02d} '{str(waveform.name).strip()}' from the "
        f"source's wave image ({len(waveform.samples)} sample(s))"
    ]
    for sample in waveform.samples:
        try:
            shift = sample.pitch_offset
            rate = "44.1 kHz" if shift == 0 else f"pitch {shift:+d}"
        except wvall.WvallError:
            rate = "pitch ?"
        shadowed = bool(getattr(sample, "shadowed", False))
        keys = (
            "none"
            if shadowed
            else f"{_note(sample.low_key)}-{_note(sample.high_key)}"
        )
        note = (
            "  SHADOWED (another sample has the same original key; no key "
            "selects this one)"
            if shadowed
            else ""
        )
        lines.append(
            f"{_INDENT}sample {sample.index:02d}: keys {keys} "
            f"(root {_note(sample.original_key)})  {rate}  "
            f"{sample.frames} frames  loop {sample.loop_start}-{sample.loop_end}"
            f"{note}"
        )
    return lines


def _wave_section(
    data: bytes,
    describe_wave: WaveDescriber | None,
    *,
    heading: str = "Wave and samples",
    indent: str = "",
) -> list[str]:
    wave = wave_reference(data)
    lines = [f"{indent}{heading}"]
    if wave is None:
        return [*lines, f"{indent}{_INDENT}wave reference is not readable"]
    lines.append(f"{indent}{_INDENT}uses {_wave_title(wave)}")
    if wave.bank != sampleplan.VOICE_WAVE_USER_BANK:
        lines.append(
            f"{indent}{_INDENT}built-in wave: no user samples are needed"
        )
        return lines
    if describe_wave is None:
        lines.append(f"{indent}{_INDENT}no sample source is available here")
        return lines
    try:
        described = describe_wave(wave, data)
    except Exception as exc:  # a lookup must never break the view
        described = [f"sample lookup failed: {exc}"]
    lines.extend(f"{indent}{_INDENT}{line}" for line in described)
    return lines


# --- record kinds ------------------------------------------------------------


def _voice_lines(data: bytes, describe_wave: WaveDescriber | None) -> list[str]:
    lines = _wave_section(data, describe_wave)
    for page in model.VOICE_PAGE_ORDER:
        lines.append("")
        lines.append(_PAGE_TITLES.get(page, page))
        lines.extend(_binding_lines(model.voice_page_bindings(page), data))
    return lines


def _layer_summary(position: int, data: bytes) -> str:
    bindings = model.PERF_BINDINGS[position]

    def get(key: str) -> str:
        try:
            return str(bindings.get(data, key))
        except (ValueError, IndexError, KeyError):
            return "?"

    try:
        low = _note(bindings.get(data, "layer_note_limit_low"))
        high = _note(bindings.get(data, "layer_note_limit_high"))
        keys = f"{low}-{high}"
    except (ValueError, IndexError, KeyError):
        keys = "?"
    return (
        f"volume {get('layer_volume')}  keys {keys}  "
        f"note shift {get('layer_note_shift')}  pan {get('layer_pan')}"
    )


def _performance_lines(
    data: bytes,
    profile: str,
    describe_wave: WaveDescriber | None,
    resolve_voice: VoiceResolver | None,
) -> list[str]:
    lines = ["Layers"]
    try:
        references = bundle.performance_references(data, profile)
    except (ValueError, IndexError, KeyError):
        references = ()
    for reference in references:
        state = "on" if reference.active else "off"
        lines.append(
            f"{_INDENT}layer {reference.position} [{state}]  voice "
            f"{reference.bank} {reference.number}  "
            f"{_layer_summary(reference.position, data)}"
        )
        if not reference.active:
            continue
        resolved = resolve_voice(reference) if resolve_voice is not None else None
        if resolved is None:
            lines.append(
                f"{_INDENT * 2}voice not found here; its samples cannot be shown"
            )
            continue
        voice_name, voice_data = resolved[0], bytes(resolved[1])
        voice_describe = resolved[2] if len(resolved) > 2 else describe_wave
        lines.append(f"{_INDENT * 2}voice '{voice_name}'")
        lines.extend(
            _wave_section(
                voice_data,
                voice_describe,
                heading="wave and samples",
                indent=_INDENT * 2,
            )
        )
    lines.append("")
    lines.append("Common (effects, controllers)")
    lines.extend(_binding_lines(model.PERF_BINDINGS[0].bindings, data))
    for position in range(1, 5):
        lines.append("")
        lines.append(f"Layer {position} parameters")
        lines.extend(_binding_lines(model.PERF_BINDINGS[position].bindings, data))
    return lines


def _generic_lines(kind: str, data: bytes) -> list[str]:
    lines = [f"The {kind} detail shows the record's common parameters only."]
    tables = {
        dumps.MULTI: model.MULTI_BINDINGS.get(0),
        dumps.DRUM: model.DRUM_BINDINGS.get(0),
    }
    table = tables.get(kind)
    if table is not None:
        lines.append("")
        lines.extend(_binding_lines(table.bindings, data))
    return lines


def build_detail(  # noqa: PLR0913 - the optional lookups are keyword-only
    kind: str,
    data: bytes,
    *,
    name: str = "",
    profile: str = "tg500",
    describe_wave: WaveDescriber | None = None,
    resolve_voice: VoiceResolver | None = None,
    note: str = "",
) -> list[str]:
    """The detail text for one record, one string per line.

    ``kind`` is the record kind (``voice``, ``performance``, ...); ``data``
    its payload bytes.  ``note`` is an optional extra header line, for
    example where the record comes from.
    """
    payload = bytes(data)
    shown = name or _safe_name(payload)
    header = [f"{kind}: {shown}"]
    if note:
        header.append(note)
    header.append("")
    if kind == dumps.VOICE:
        body = _voice_lines(payload, describe_wave)
    elif kind == dumps.PERFORMANCE:
        body = _performance_lines(payload, profile, describe_wave, resolve_voice)
    else:
        body = _generic_lines(kind, payload)
    return [*header, *body]


def _safe_name(data: bytes) -> str:
    try:
        return dumps.decode_name(data[dumps.NAME_SLICE]).strip()
    except (ValueError, IndexError):
        return "?"


# --- the screen --------------------------------------------------------------


class RecordDetailScreen(ModalScreen[None]):
    """A scrollable, read-only view of one record's detail lines."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "close", "Close"),
        Binding("q", "close", "Close"),
        Binding("d", "close", "Close"),
        Binding("down", "scroll_down", "Down", show=False),
        Binding("up", "scroll_up", "Up", show=False),
        Binding("pagedown", "page_down", "Page down", show=False),
        Binding("pageup", "page_up", "Page up", show=False),
        Binding("home", "scroll_home", "Top", show=False),
        Binding("end", "scroll_end", "Bottom", show=False),
    ]

    CSS = """
    RecordDetailScreen { align: center middle; }
    #record-detail-dialog {
        width: 96%; max-width: 110; height: 90%;
        padding: 1 2; border: thick $accent; background: $surface;
    }
    #record-detail-title { height: auto; text-style: bold; }
    #record-detail-scroll { height: 1fr; }
    #record-detail-text { width: 100%; height: auto; }
    """

    def __init__(self, lines: list[str], *, title: str = "Detail") -> None:
        super().__init__()
        self._lines = [str(line) for line in lines]
        self._title = str(title)

    @property
    def lines(self) -> list[str]:
        return list(self._lines)

    def compose(self) -> ComposeResult:
        from textual.containers import Vertical

        with Vertical(id="record-detail-dialog"):
            yield Static(self._title, id="record-detail-title", markup=False)
            with VerticalScroll(id="record-detail-scroll"):
                yield Static(
                    "\n".join(self._lines), id="record-detail-text", markup=False
                )
            yield Legend(("↑↓ PgUp/PgDn scroll", "d / esc / q close"), cap=4)

    def on_mount(self) -> None:
        try:
            self.query_one("#record-detail-scroll", VerticalScroll).focus()
        except Exception:
            pass

    def _scroll(self) -> VerticalScroll:
        return self.query_one("#record-detail-scroll", VerticalScroll)

    def action_close(self) -> None:
        self.dismiss(None)

    def action_scroll_down(self) -> None:
        self._scroll().scroll_down()

    def action_scroll_up(self) -> None:
        self._scroll().scroll_up()

    def action_page_down(self) -> None:
        self._scroll().scroll_page_down()

    def action_page_up(self) -> None:
        self._scroll().scroll_page_up()

    def action_scroll_home(self) -> None:
        self._scroll().scroll_home()

    def action_scroll_end(self) -> None:
        self._scroll().scroll_end()
