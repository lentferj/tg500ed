# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""Read-only source and target wave memory for the sample import.

Wave W2 models what the sample import knows before anything is written: the
target sample slots, the source waveforms with their sample groups and key
ranges, and the local wave-assignment manifest that stands in for the
target's unreadable waveform table.  Nothing here writes to a device; the
panel steps confirm waveform names and Enable/From/To assignments later, and
only then move the manifest out of the unknown assignment state.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from tg500 import bundle, dumps, sds, wvall

__all__ = [
    "MANIFEST_SCHEMA_VERSION",
    "PANEL_ASSIGNMENT_UNKNOWN",
    "VOICE_WAVE_BANKS",
    "VOICE_WAVE_USER_BANK",
    "Manifest",
    "PlannedSampleSend",
    "SampleEntry",
    "SamplePlan",
    "SamplePlanError",
    "SampleSlot",
    "VoiceWave",
    "WaveformPlan",
    "dense_wave_remaps",
    "free_slot_report",
    "inventory",
    "manifest_from_image",
    "parse_voice_wave",
    "payload_needs_samples",
    "plan_sample_voices",
    "plan_samples_for_records",
    "plan_waveform_samples",
    "record_needs_samples",
    "remap_voice_wave",
    "select_free_slots",
    "source_waveform",
    "voice_source_waveform",
]

#: The schema version of the sample-plan manifest document.
MANIFEST_SCHEMA_VERSION: int = 1

#: The panel-assignment state until a panel step confirms a waveform.
PANEL_ASSIGNMENT_UNKNOWN: str = "unknown"

#: The ``0065VC`` voice payload offset of the wave memory bank.
VOICE_WAVE_BANK_OFFSET: int = 119

#: The ``0065VC`` voice payload offset of the 14-bit wave number, MS7 first.
VOICE_WAVE_NUMBER_OFFSET: int = 120

#: Bits of the bank byte: the bank is b0-b1, the reverse switch is b2.
VOICE_WAVE_BANK_MASK: int = 0b011
VOICE_WAVE_REVERSE_BIT: int = 0b100
VOICE_WAVE_BANK_BYTE_MASK: int = VOICE_WAVE_BANK_MASK | VOICE_WAVE_REVERSE_BIT

#: The voice payload bytes the wave reference spans: bank plus wave number.
VOICE_WAVE_FIELD_LENGTH: int = VOICE_WAVE_NUMBER_OFFSET + 2

#: Wave memory bank names by number: pre1, pre2, card and int/user RAM.
VOICE_WAVE_BANKS: tuple[str, ...] = ("pre1", "pre2", "card", "int")

#: Wave memory bank holding user-RAM (internal) waves that need source samples.
VOICE_WAVE_USER_BANK: int = 3


class SamplePlanError(ValueError):
    """The sample plan or its manifest cannot be read or written."""


@dataclass(frozen=True)
class SampleSlot:
    """One target sample slot in the TG500 wave memory."""

    number: int
    occupied: bool = False
    name: str = ""
    rate: float | None = None
    frames: int = 0
    loop_start: int = 0
    loop_end: int = 0
    loop_type: int = 0
    keymap: wvall.Keymap | None = None

    @property
    def seconds(self) -> float:
        """The sample's duration in seconds, or 0.0 without a usable rate."""
        if self.rate is None or self.rate <= 0.0 or self.frames <= 0:
            return 0.0
        return self.frames / self.rate


@dataclass(frozen=True)
class WaveformPlan:
    """One source waveform and the sample group it covers."""

    number: int
    name: str
    samples: tuple[int, ...] = ()
    low_key: int = wvall.LOWEST_KEY
    high_key: int = wvall.HIGHEST_KEY


@dataclass(frozen=True)
class SampleEntry:
    """One source sample: its waveform group and key range."""

    number: int
    waveform_number: int
    original_key: int
    low_key: int
    high_key: int
    frames: int = 0
    loop_start: int = 0
    loop_end: int = 0


@dataclass(frozen=True)
class VoiceWave:
    """The wave memory bank and waveform one voice payload names."""

    bank: int
    number: int
    #: The voice's reverse switch (bit 2 of the bank byte).  Not part of the
    #: wave's identity, so it is left out of equality and hashing.
    reverse: bool = field(default=False, compare=False)

    @property
    def bank_name(self) -> str:
        """The bank's short name: ``pre1``, ``pre2``, ``card`` or ``int``."""
        return VOICE_WAVE_BANKS[self.bank]


def parse_voice_wave(payload: bytes) -> VoiceWave:
    """Read a voice's wave bank and wave number from its ``0065VC`` payload.

    ``payload`` is the 206-byte data area of a voice record.  Offset 119 holds
    the wave memory bank in bits 0-1 (0 pre1, 1 pre2, 2 card, 3 int/user RAM)
    and the voice's reverse switch in bit 2 (the ``tg500e2`` data list: "wave
    memory bank b0,b1 / reverse switch b2"); offsets 120-121 hold the 14-bit
    wave number, most significant seven bits first.  A reversed voice names
    the same wave, so it must not be mistaken for an unreadable bank.  Raises
    :class:`SamplePlanError` for a payload shorter than the field, bits above
    the reverse switch (undocumented, so not guessed at), or wave-number
    bytes that do not fit 14 bits.
    """
    if len(payload) < VOICE_WAVE_FIELD_LENGTH:
        raise SamplePlanError(
            f"voice payload is {len(payload)} bytes; "
            f"the wave bank/number need at least {VOICE_WAVE_FIELD_LENGTH}"
        )
    bank_byte = payload[VOICE_WAVE_BANK_OFFSET]
    if bank_byte & ~VOICE_WAVE_BANK_BYTE_MASK:
        raise SamplePlanError(
            f"voice wave bank byte 0x{bank_byte:02X} has bits set beyond the "
            f"bank (b0-b1) and reverse switch (b2)"
        )
    bank = bank_byte & VOICE_WAVE_BANK_MASK
    reverse = bool(bank_byte & VOICE_WAVE_REVERSE_BIT)
    high = payload[VOICE_WAVE_NUMBER_OFFSET]
    low = payload[VOICE_WAVE_NUMBER_OFFSET + 1]
    if high > 0x7F or low > 0x7F:
        raise SamplePlanError(
            f"voice wave number bytes 0x{high:02X} 0x{low:02X} do not fit 14 bits"
        )
    return VoiceWave(bank=bank, number=(high << 7) | low, reverse=reverse)


def payload_needs_samples(kind: str | None, payload: bytes) -> bool:
    """Whether one record payload names a user-RAM waveform.

    Only voices carry the wave reference.  A bank-3 voice needs sample data;
    preset/card waves do not.  A malformed payload is treated as "no" so a
    browser marker never hides the record itself.
    """
    if kind != dumps.VOICE:
        return False
    try:
        return parse_voice_wave(payload).bank == VOICE_WAVE_USER_BANK
    except SamplePlanError:
        return False


def record_needs_samples(record: Any) -> bool:
    """Whether an import/browser record depends on extra sample data."""
    return payload_needs_samples(
        getattr(record, "kind", None), bytes(getattr(record, "raw", b""))
    )


def remap_voice_wave(payload: bytes, wave_number: int) -> bytes:
    """Return ``payload`` with its wave reference set to user-RAM waveform.

    A TG500 user waveform always lives in the internal/user bank (3), so the
    bank bits (b0-b1) are set rather than preserved.  The reverse switch (b2)
    is the voice's own setting and is kept.  ``wave_number`` is the planned
    target waveform number, 0..63.  The rest of the voice payload is untouched.
    Raises :class:`SamplePlanError` for a short payload or an out-of-range
    target.
    """
    if len(payload) < VOICE_WAVE_FIELD_LENGTH:
        raise SamplePlanError(
            f"voice payload is {len(payload)} bytes; "
            f"the wave bank/number need at least {VOICE_WAVE_FIELD_LENGTH}"
        )
    if not 0 <= wave_number <= 63:
        raise SamplePlanError(
            f"target waveform {wave_number} is outside the TG500 user range 0..63"
        )
    out = bytearray(payload)
    out[VOICE_WAVE_BANK_OFFSET] = (
        out[VOICE_WAVE_BANK_OFFSET] & ~VOICE_WAVE_BANK_MASK
    ) | VOICE_WAVE_USER_BANK
    out[VOICE_WAVE_NUMBER_OFFSET] = (wave_number >> 7) & 0x7F
    out[VOICE_WAVE_NUMBER_OFFSET + 1] = wave_number & 0x7F
    return bytes(out)


def _plan_int(raw: dict[str, object], key: str) -> int:
    """Read one required integer field from a sample-plan JSON object."""
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise SamplePlanError(f"sample plan field {key!r} must be an integer")
    return value


def _plan_str(raw: dict[str, object], key: str) -> str:
    """Read one required string field from a sample-plan JSON object."""
    value = raw.get(key)
    if not isinstance(value, str):
        raise SamplePlanError(f"sample plan field {key!r} must be a string")
    return value


def _plan_int_tuple(raw: dict[str, object], key: str) -> tuple[int, ...]:
    """Read one integer-list field from a sample-plan JSON object."""
    value = raw.get(key, [])
    if not isinstance(value, list) or any(
        isinstance(item, bool) or not isinstance(item, int) for item in value
    ):
        raise SamplePlanError(f"sample plan field {key!r} must be a list of integers")
    return tuple(value)


def _plan_waveform(raw: object) -> WaveformPlan:
    """Read one sample-plan waveform entry from its JSON object."""
    if not isinstance(raw, dict):
        raise SamplePlanError("sample plan waveform entry must be an object")
    return WaveformPlan(
        number=_plan_int(raw, "number"),
        name=_plan_str(raw, "name"),
        samples=_plan_int_tuple(raw, "samples"),
        low_key=_plan_int(raw, "low_key"),
        high_key=_plan_int(raw, "high_key"),
    )


def _plan_sample(raw: object) -> SampleEntry:
    """Read one sample-plan sample entry from its JSON object."""
    if not isinstance(raw, dict):
        raise SamplePlanError("sample plan sample entry must be an object")
    return SampleEntry(
        number=_plan_int(raw, "number"),
        waveform_number=_plan_int(raw, "waveform_number"),
        original_key=_plan_int(raw, "original_key"),
        low_key=_plan_int(raw, "low_key"),
        high_key=_plan_int(raw, "high_key"),
        frames=_plan_int(raw, "frames"),
        loop_start=_plan_int(raw, "loop_start"),
        loop_end=_plan_int(raw, "loop_end"),
    )


@dataclass
class Manifest:
    """The read model of source and target wave memory for one import."""

    waveforms: tuple[WaveformPlan, ...] = ()
    samples: tuple[SampleEntry, ...] = ()
    provenance: dict = field(default_factory=dict)
    panel_assignment: str = PANEL_ASSIGNMENT_UNKNOWN

    def to_json(self) -> str:
        """Write the manifest as a JSON document with its schema version."""
        document = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "waveforms": [
                {
                    "number": waveform.number,
                    "name": waveform.name,
                    "samples": list(waveform.samples),
                    "low_key": waveform.low_key,
                    "high_key": waveform.high_key,
                }
                for waveform in self.waveforms
            ],
            "samples": [
                {
                    "number": sample.number,
                    "waveform_number": sample.waveform_number,
                    "original_key": sample.original_key,
                    "low_key": sample.low_key,
                    "high_key": sample.high_key,
                    "frames": sample.frames,
                    "loop_start": sample.loop_start,
                    "loop_end": sample.loop_end,
                }
                for sample in self.samples
            ],
            "provenance": dict(self.provenance),
            "panel_assignment": self.panel_assignment,
        }
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def from_json(cls, text: str) -> Manifest:
        """Read a manifest document, refusing any other schema version."""
        try:
            document = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SamplePlanError(f"sample plan is not valid JSON: {exc}") from exc
        if not isinstance(document, dict):
            raise SamplePlanError("sample plan must be a JSON object")
        version = document.get("schema_version")
        if isinstance(version, bool) or version != MANIFEST_SCHEMA_VERSION:
            raise SamplePlanError(
                f"unsupported sample plan schema version {version!r}; "
                f"expected {MANIFEST_SCHEMA_VERSION}"
            )
        raw_waveforms = document.get("waveforms", [])
        if not isinstance(raw_waveforms, list):
            raise SamplePlanError("sample plan 'waveforms' must be a list")
        waveforms = tuple(_plan_waveform(raw) for raw in raw_waveforms)
        raw_samples = document.get("samples", [])
        if not isinstance(raw_samples, list):
            raise SamplePlanError("sample plan 'samples' must be a list")
        samples = tuple(_plan_sample(raw) for raw in raw_samples)
        raw_provenance = document.get("provenance") or {}
        if not isinstance(raw_provenance, dict):
            raise SamplePlanError("sample plan 'provenance' must be an object")
        panel_assignment = document.get("panel_assignment", PANEL_ASSIGNMENT_UNKNOWN)
        if not isinstance(panel_assignment, str):
            raise SamplePlanError("sample plan 'panel_assignment' must be a string")
        return cls(
            waveforms=waveforms,
            samples=samples,
            provenance=dict(raw_provenance),
            panel_assignment=panel_assignment,
        )


def _decode_keymap(number: int, frame: bytes) -> wvall.Keymap | None:
    """Decode one ``0040SA`` bulk frame into its keymap, or ``None``.

    A frame that is not a well-formed ``0040SA`` reply, or whose keymap does
    not address any key, reads as unmapped; callers turn that into an empty
    slot instead of an error.
    """
    if len(frame) < 58 or frame[6:16] != b"LM  0040SA":
        raise ValueError(f"sample {number}: not a 0040SA frame")
    payload = frame[32:-2]
    if len(payload) < wvall.KEYMAP_PAYLOAD_LENGTH:
        raise ValueError(f"sample {number}: keymap payload is too short")
    keymap = wvall.parse_keymap_payload(payload)
    mapped = any(
        (
            keymap.high_code & 0x7FFF,
            keymap.low_code & 0x7FFF,
            keymap.original_key,
            keymap.loop_mode,
        )
    )
    if not mapped:
        return None
    return keymap


def _inventory_slot(device: Any, client: sds.SdsClient, number: int) -> SampleSlot:
    """Read one slot's keymap and probe its SDS header, tolerating failure."""
    try:
        frame = device.read_bulk_frame("0040SA", 0, number)
        keymap = _decode_keymap(number, frame)
    except Exception:
        # One unreadable slot must not hide the rest of the inventory.
        return SampleSlot(number=number)
    if keymap is None:
        return SampleSlot(number=number)
    slot = SampleSlot(number=number, occupied=True, keymap=keymap)
    try:
        header = client.probe(number)
    except Exception:
        # A timed-out or refused probe leaves the sample data unknown.
        header = None
    if header is not None and header.frames > 0:
        slot = SampleSlot(
            number=number,
            occupied=True,
            rate=header.rate,
            frames=header.frames,
            loop_start=header.loop_start,
            loop_end=header.loop_end,
            loop_type=header.loop_type,
            keymap=keymap,
        )
    return slot


def inventory(
    device: Any,
    *,
    first: int = 0,
    last: int = 63,
    timeout: float = 0.45,
    channel: int = 0,
) -> list[SampleSlot]:
    """Read the target sample slots as a read-only inventory.

    One :class:`SampleSlot` per sample number in ``first..last``.  Each slot's
    ``0040SA`` keymap bulk frame is decoded with the Wave RAM window's "mapped"
    rule, and mapped slots are probed for their SDS header on ``channel``.  An
    unmapped slot, or one whose read or probe fails, comes back as an empty
    slot, so a single bad slot never aborts the inventory.  Nothing here writes
    to the device and its own timeout is restored afterwards.
    """
    if not hasattr(device, "read_bulk_frame"):
        raise TypeError("device has no read_bulk_frame")
    transport = getattr(device, "transport", None)
    if transport is None:
        raise TypeError("device has no transport")
    previous = getattr(device, "timeout", None)
    client = sds.SdsClient(transport, channel=channel, timeout=timeout, gap=0.0)
    slots: list[SampleSlot] = []
    try:
        if previous is not None:
            device.timeout = timeout
        for number in range(first, last + 1):
            slots.append(_inventory_slot(device, client, number))
    finally:
        if previous is not None:
            device.timeout = previous
    return slots


def select_free_slots(
    occupied: Iterable[int], *, count: int, limit: int = 64
) -> list[int]:
    """Return the first ``count`` free sample slot numbers in ascending order.

    Slot numbers start at zero and the unit appends, so the free slots after
    an occupied prefix come back in the order the import will write them.
    Planning only: nothing here writes to the device.  Raises
    :class:`SamplePlanError` when fewer than ``count`` slots are free within
    ``limit``.
    """
    occupied_set = set(occupied)
    free = [n for n in range(limit) if n not in occupied_set]
    chosen = free[:count]
    if len(chosen) < count:
        raise SamplePlanError(f"only {len(chosen)} free sample slot(s) available")
    return chosen


def free_slot_report(occupied: Iterable[int], *, count: int, limit: int = 64) -> str:
    """Report the free sample slots a new append of ``count`` would use.

    The report names the slots the next samples will append to and how many of
    the ``limit`` slots are still free.  Planning only: nothing here writes to
    the device.  Raises :class:`SamplePlanError` when there are not enough
    free slots.
    """
    chosen = select_free_slots(occupied, count=count, limit=limit)
    occupied_set = set(occupied)
    free = [n for n in range(limit) if n not in occupied_set]
    slots = ", ".join(str(n) for n in chosen)
    return (
        f"{count} new sample(s) will append to slots [{slots}]; "
        f"{len(free)} of {limit} slots free"
    )


def manifest_from_image(image: wvall.WaveImage, *, source: str = "") -> Manifest:
    """Build a source manifest from a decoded WVALL wave-memory image.

    One :class:`WaveformPlan` per waveform, covering its sample group, plus
    one :class:`SampleEntry` per sample of the group.  The group's key range
    is the lowest covered key and the highest covered key across its samples;
    a single-sample group that covers the keyboard simply uses the sample's
    own range.

    The panel-assignment state stays unknown: the TG500 ignores ``0040WV``,
    so waveform names and Enable/From/To assignments are confirmed by a panel
    step later, and only then move out of the unknown state.
    """
    waveforms: list[WaveformPlan] = []
    samples: list[SampleEntry] = []
    for wave in image.waveforms:
        waveforms.append(
            WaveformPlan(
                number=wave.index,
                name=wave.name,
                samples=tuple(sample.index for sample in wave.samples),
                low_key=min(sample.low_key for sample in wave.samples),
                high_key=max(sample.high_key for sample in wave.samples),
            )
        )
        for sample in wave.samples:
            samples.append(
                SampleEntry(
                    number=sample.index,
                    waveform_number=wave.index,
                    original_key=sample.original_key,
                    low_key=sample.low_key,
                    high_key=sample.high_key,
                    frames=sample.frames,
                    loop_start=sample.loop_start,
                    loop_end=sample.loop_end,
                )
            )
    return Manifest(
        waveforms=tuple(waveforms),
        samples=tuple(samples),
        provenance={"source": source},
        panel_assignment=PANEL_ASSIGNMENT_UNKNOWN,
    )


def source_waveform(image: wvall.WaveImage, wave_number: int) -> WaveformPlan:
    """Map a user-RAM wave number to its source waveform and sample group.

    The returned :class:`WaveformPlan` names the source waveform's sample
    numbers and key range, matching :func:`manifest_from_image`.  Planning
    only: nothing here writes to the device.  Raises
    :class:`SamplePlanError` when the source image has no such waveform.
    """
    for wave in image.waveforms:
        if wave.index == wave_number:
            return WaveformPlan(
                number=wave.index,
                name=wave.name,
                samples=tuple(sample.index for sample in wave.samples),
                low_key=min(sample.low_key for sample in wave.samples),
                high_key=max(sample.high_key for sample in wave.samples),
            )
    raise SamplePlanError(f"source has no waveform {wave_number}")


def voice_source_waveform(
    voice: VoiceWave, image: wvall.WaveImage
) -> WaveformPlan | None:
    """Map a voice's wave reference to its source waveform, if any.

    Preset and card waves (banks 0..2) need no internal samples, so they map
    to ``None``.  User-RAM waves (bank 3) map to :func:`source_waveform`,
    which raises :class:`SamplePlanError` when the source image has no such
    waveform.  Planning only: nothing here writes to the device.
    """
    if voice.bank != VOICE_WAVE_USER_BANK:
        return None
    return source_waveform(image, voice.number)


# Alias groups for the sample-phase plan.  Kept in sync in ``__post_init__``
# so callers and tests can use any of the documented spellings.
_SAMPLEPLAN_VOICE_ALIASES: tuple[str, ...] = (
    "voices",
    "voice_numbers",
    "voice_waves",
    "covered_voices",
    "voice_list",
    "selected_voices",
)
_SAMPLEPLAN_SAMPLE_ALIASES: tuple[str, ...] = (
    "samples",
    "source_samples",
    "sample_entries",
    "samples_to_send",
    "sample_list",
)
_SAMPLEPLAN_KEYMAP_ALIASES: tuple[str, ...] = (
    "keymaps",
    "keymap_steps",
    "keymap_entries",
    "keymap_list",
)
_SAMPLEPLAN_REMAP_ALIASES: tuple[str, ...] = (
    "remaps",
    "wave_remaps",
    "voice_wave_remaps",
    "wave_number_remaps",
    "voice_remaps",
    "remap_steps",
    "remap_list",
    "voice_wave_number_remaps",
)


@dataclass(frozen=True)
class SamplePlan:
    """The computed sample-phase plan for a set of voices.

    ``voices`` names the voices the plan covers; ``samples`` the source
    samples it will send, deduplicated; ``keymaps``/``keymap_steps`` the
    ``0040SA`` keymap steps; ``remaps`` the voice wave-number remaps; and
    ``policy`` is either ``"strict"`` (reuse only) or ``"append"`` (plan
    free sample slots).  Nothing here writes to a device.
    """

    voices: tuple[Any, ...] = ()
    voice_numbers: tuple[Any, ...] = ()
    voice_waves: tuple[Any, ...] = ()
    covered_voices: tuple[Any, ...] = ()
    voice_list: tuple[Any, ...] = ()
    selected_voices: tuple[Any, ...] = ()

    samples: tuple[Any, ...] = ()
    source_samples: tuple[Any, ...] = ()
    sample_entries: tuple[Any, ...] = ()
    samples_to_send: tuple[Any, ...] = ()
    sample_list: tuple[Any, ...] = ()

    keymaps: tuple[Any, ...] = ()
    keymap_steps: tuple[Any, ...] = ()
    keymap_entries: tuple[Any, ...] = ()
    keymap_list: tuple[Any, ...] = ()

    remaps: tuple[Any, ...] = ()
    wave_remaps: tuple[Any, ...] = ()
    voice_wave_remaps: tuple[Any, ...] = ()
    wave_number_remaps: tuple[Any, ...] = ()
    voice_remaps: tuple[Any, ...] = ()
    remap_steps: tuple[Any, ...] = ()
    remap_list: tuple[Any, ...] = ()
    voice_wave_number_remaps: tuple[Any, ...] = ()

    policy: str = "strict"
    strict: bool = True
    append: bool = False
    mode: str = "strict"

    def __post_init__(self) -> None:
        # Keep alias groups in sync so any documented spelling works.
        groups = (
            _SAMPLEPLAN_VOICE_ALIASES,
            _SAMPLEPLAN_SAMPLE_ALIASES,
            _SAMPLEPLAN_KEYMAP_ALIASES,
            _SAMPLEPLAN_REMAP_ALIASES,
        )
        for group in groups:
            value: tuple[Any, ...] = ()
            for name in group:
                candidate = getattr(self, name)
                if candidate:
                    value = candidate
                    break
            for name in group:
                object.__setattr__(self, name, value)

        # Resolve the strict/append policy from whichever spelling was given.
        if self.append or self.strict is False:
            policy = "append"
        elif self.policy in ("strict", "append"):
            policy = self.policy
        elif self.mode in ("strict", "append"):
            policy = self.mode
        else:
            policy = "strict"
        object.__setattr__(self, "policy", policy)
        object.__setattr__(self, "mode", policy)
        object.__setattr__(self, "strict", policy == "strict")
        object.__setattr__(self, "append", policy == "append")


@dataclass(frozen=True)
class PlannedSampleSend:
    """One source sample planned for an SDS send or a 0040SA keymap write."""

    source_number: int
    target_slot: int
    waveform_number: int


def _reusable_target_waveform(
    target_manifest: Manifest | None, waveform: WaveformPlan
) -> WaveformPlan | None:
    """Return the target waveform with the same name and sample group, if any."""
    if target_manifest is None:
        return None
    samples = tuple(waveform.samples)
    for target_wave in target_manifest.waveforms:
        if target_wave.name == waveform.name and tuple(target_wave.samples) == samples:
            return target_wave
    return None


def _allocate_waveform_samples(
    waveform: WaveformPlan,
    *,
    occupied: set[int],
    allocated: set[int],
    seen_samples: set[int],
    limit: int,
) -> list[PlannedSampleSend]:
    """Allocate free target slots for the samples of one appended waveform."""
    planned: list[PlannedSampleSend] = []
    for sample_number in waveform.samples:
        if sample_number in seen_samples:
            continue
        target_slot = select_free_slots(occupied | allocated, count=1, limit=limit)[0]
        allocated.add(target_slot)
        seen_samples.add(sample_number)
        planned.append(
            PlannedSampleSend(
                source_number=sample_number,
                target_slot=target_slot,
                waveform_number=waveform.number,
            )
        )
    return planned


# The flat keyword API is public: callers pass voices plus the source image,
# target manifest, occupied slots, limit and policy by name, so the six
# parameters stay instead of being bundled into an options object.
def plan_sample_voices(  # noqa: PLR0913
    voices: Iterable[Any],
    *,
    source: wvall.WaveImage,
    target_manifest: Manifest | None = None,
    occupied: Iterable[int] = (),
    limit: int = 64,
    policy: str = "strict",
) -> SamplePlan:
    """Plan sample sends, keymaps and wave remaps for a set of voices.

    Preset and card voices are skipped because they need no internal sample
    data.  User-RAM voices are resolved against ``source``; repeated references
    to the same source waveform and the same source sample are deduped.

    A source waveform is reusable when ``target_manifest`` contains a waveform
    with the same name and the same sample tuple.  Reuse records a wave remap
    but plans no sample or keymap sends.  In ``strict`` policy, a non-reusable
    user-RAM waveform is refused.  In ``append`` policy, free sample slots are
    allocated in ascending order (never overwriting occupied or already-planned
    slots).  Planning only: nothing here writes to a device.
    """
    if policy not in ("strict", "append"):
        raise SamplePlanError(f"unknown sample plan policy {policy!r}")
    voice_list = tuple(voices)
    occupied_set = set(occupied)
    planned_samples: list[PlannedSampleSend] = []
    planned_keymaps: list[PlannedSampleSend] = []
    remaps: list[tuple[int, int]] = []
    seen_samples: set[int] = set()
    seen_waveforms: set[int] = set()
    seen_remaps: set[tuple[int, int]] = set()
    allocated: set[int] = set()

    def _add_remap(source_wave: int, target_wave: int) -> None:
        remap = (source_wave, target_wave)
        if remap not in seen_remaps:
            seen_remaps.add(remap)
            remaps.append(remap)

    for voice in voice_list:
        bank = voice.bank
        number = voice.number
        if bank != VOICE_WAVE_USER_BANK:
            continue
        waveform = source_waveform(source, number)
        reused = _reusable_target_waveform(target_manifest, waveform)
        _add_remap(
            waveform.number,
            reused.number if reused is not None else waveform.number,
        )
        if reused is not None:
            seen_waveforms.add(waveform.number)
            continue
        if waveform.number in seen_waveforms:
            continue
        seen_waveforms.add(waveform.number)
        if policy == "strict":
            raise SamplePlanError(
                f"waveform {waveform.number} ({waveform.name!r}) has no reusable "
                "target manifest match and strict mode does not allocate slots"
            )
        planned = _allocate_waveform_samples(
            waveform,
            occupied=occupied_set,
            allocated=allocated,
            seen_samples=seen_samples,
            limit=limit,
        )
        planned_samples.extend(planned)
        planned_keymaps.extend(planned)

    return SamplePlan(
        voices=voice_list,
        samples=tuple(planned_samples),
        keymaps=tuple(planned_keymaps),
        remaps=tuple(remaps),
        policy=policy,
    )


# Same flat keyword API as the other planners: callers pass the image plus the
# waveform selection, target manifest, occupied slots, limit and policy by name.
def plan_waveform_samples(  # noqa: PLR0913
    source: wvall.WaveImage,
    *,
    waveforms: Iterable[int] | None = None,
    target_manifest: Manifest | None = None,
    occupied: Iterable[int] = (),
    limit: int = 64,
    policy: str = "append",
) -> SamplePlan:
    """Plan sample sends and keymaps for whole source waveforms.

    This is the no-voice entry point: an operator can select one or more
    user-RAM waveforms by number (``None`` selects every waveform) without
    importing a voice or performance record.  Waveforms are visited in source
    order, so the plan is deterministic.  Samples that repeat across selected
    waveforms are planned once.

    A waveform is reusable when ``target_manifest`` holds a waveform with the
    same name and sample tuple; it then contributes a wave-number remap but no
    send.  In ``strict`` policy a non-reusable waveform is refused.  In
    ``append`` policy every sample of a non-reusable waveform gets the next
    free target slot.  Planning only: nothing here writes to a device, and a
    waveform assignment still has to be completed on the panel.
    """
    if policy not in ("strict", "append"):
        raise SamplePlanError(f"unknown sample plan policy {policy!r}")
    available = {wave.index: wave for wave in source.waveforms}
    if waveforms is None:
        wave_list = list(source.waveforms)
    else:
        requested = list(dict.fromkeys(waveforms))
        missing = sorted(set(requested).difference(available))
        if missing:
            raise SamplePlanError(
                "source has no waveform(s) " + ", ".join(map(str, missing))
            )
        wave_list = [available[number] for number in requested]
    occupied_set = set(occupied)
    planned_samples: list[PlannedSampleSend] = []
    planned_keymaps: list[PlannedSampleSend] = []
    remaps: list[tuple[int, int]] = []
    seen_samples: set[int] = set()
    seen_remaps: set[tuple[int, int]] = set()
    allocated: set[int] = set()
    voices: list[VoiceWave] = []

    for wave in wave_list:
        waveform = source_waveform(source, wave.index)
        reused = _reusable_target_waveform(target_manifest, waveform)
        target_wave = reused.number if reused is not None else waveform.number
        remap = (waveform.number, target_wave)
        if remap not in seen_remaps:
            seen_remaps.add(remap)
            remaps.append(remap)
        if reused is not None:
            continue
        if policy == "strict":
            raise SamplePlanError(
                f"waveform {waveform.number} ({waveform.name!r}) has no reusable "
                "target manifest match and strict mode does not allocate slots"
            )
        planned = _allocate_waveform_samples(
            waveform,
            occupied=occupied_set,
            allocated=allocated,
            seen_samples=seen_samples,
            limit=limit,
        )
        planned_samples.extend(planned)
        planned_keymaps.extend(planned)
        voices.append(VoiceWave(bank=VOICE_WAVE_USER_BANK, number=waveform.number))

    return SamplePlan(
        voices=tuple(voices),
        samples=tuple(planned_samples),
        keymaps=tuple(planned_keymaps),
        remaps=tuple(remaps),
        policy=policy,
    )


def dense_wave_remaps(
    plan: SamplePlan, image: wvall.WaveImage, *, base: int = 0
) -> SamplePlan:
    """Map the plan's source waveforms to a dense target block.

    The panel assignment sequence always enables the **next** waveform
    number and the TG500 sets ``From`` to the next free sample.  The target
    waveform order must therefore follow the order in which the sample plan
    allocated the samples, not the source image's waveform order.  The first
    waveform that appears in ``plan.samples`` gets ``base``, the next
    ``base + 1`` and so on.  Waveforms with no sample sends (a reused target)
    follow in remap order.
    """
    order: list[int] = []
    for entry in plan.samples:
        source = int(getattr(entry, "waveform_number", -1))
        if source >= 0 and source not in order:
            order.append(source)
    for source, _target in plan.remaps:
        if source not in order:
            order.append(source)
    if not order:
        return plan
    known = {wave.index for wave in image.waveforms}
    missing = sorted(set(order).difference(known))
    if missing:
        raise SamplePlanError(
            "source has no waveform(s) " + ", ".join(map(str, missing))
        )
    if base < 0 or base + len(order) > 64:
        raise SamplePlanError(
            f"target waveform block {base}..{base + len(order) - 1} is outside "
            "the TG500 user range 0..63"
        )
    mapping = {source: base + position for position, source in enumerate(order)}
    return replace(
        plan,
        remaps=tuple((source, mapping[source]) for source, _target in plan.remaps),
    )


def _record_number(record: Any) -> int:
    """Return a record's manifest number, falling back to its index."""
    mn = getattr(record, "mn", None)
    return mn if mn is not None else record.index


def _voice_key(record: Any) -> tuple[str, int]:
    """Identify a voice record by its source bank and number."""
    return (getattr(record, "source_bank", None) or "", _record_number(record))


def _performance_voice_keys(record: Any) -> list[tuple[str, int]]:
    """Return the voice references an active performance record depends on."""
    profile = getattr(record, "source_profile", None) or bundle.PROFILE_TG500
    keys: list[tuple[str, int]] = []
    for reference in bundle.performance_references(record.raw, profile):
        if reference.active and reference.kind == dumps.VOICE:
            keys.append((reference.bank, reference.number))
    return keys


def _collect_voice_records(records: tuple[Any, ...]) -> list[Any]:
    """Collect voice records and referenced voices, deduped in first-seen order."""
    voices_by_key: dict[tuple[str, int], Any] = {}
    for record in records:
        if getattr(record, "kind", None) == dumps.VOICE:
            voices_by_key.setdefault(_voice_key(record), record)

    collected: list[Any] = []
    seen: set[tuple[str, int]] = set()

    def _add_voice(record: Any) -> None:
        key = _voice_key(record)
        if key in seen:
            return
        seen.add(key)
        collected.append(record)

    for record in records:
        kind = getattr(record, "kind", None)
        if kind == dumps.VOICE:
            _add_voice(record)
        elif kind == dumps.PERFORMANCE:
            for key in _performance_voice_keys(record):
                dependency = voices_by_key.get(key)
                if dependency is not None:
                    _add_voice(dependency)
    return collected


# Same flat keyword API as plan_sample_voices: callers pass records plus the
# source image, target manifest, occupied slots, limit and policy by name.
def plan_samples_for_records(  # noqa: PLR0913
    records: Iterable[Any],
    *,
    source_image: wvall.WaveImage,
    target_manifest: Manifest | None = None,
    occupied: Iterable[int] = (),
    limit: int = 64,
    policy: str = "strict",
) -> SamplePlan:
    """Plan sample sends/keymaps/remaps for voices in ``records``.

    Voice records are planned directly.  Performance records contribute any
    active voice references that resolve to a voice present in ``records``.
    Missing voice dependencies are ignored silently (record planning owns
    dependency resolution).  Collected voices are deduped by source identity,
    preserving first-seen order, then mapped to :class:`VoiceWave` values and
    planned with :func:`plan_sample_voices`.  Planning only: no device I/O.
    """
    collected = _collect_voice_records(tuple(records))
    waves = [parse_voice_wave(record.raw) for record in collected]
    return plan_sample_voices(
        waves,
        source=source_image,
        target_manifest=target_manifest,
        occupied=occupied,
        limit=limit,
        policy=policy,
    )
