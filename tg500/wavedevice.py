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
# WARRANTY; without even the implied warranty of MERCHANTABILITY OR FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""Device-side planner for library sample assets.

This module computes the full sample/keymap/remap plan for sending one or more
StoredWaveSet objects to a TG500, given the current device state and a map of
digests already present on the device.  It does not perform any I/O; it only
plans.  The execution layer (sampleexec, bridge, CLI) owns the actual sends.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tg500 import sampleplan

__all__ = [
    "DeviceWaveState",
    "PlannedWaveSample",
    "PlannedWaveSend",
    "WaveDeviceError",
    "commit_wave_state",
    "plan_wave_send",
    "remap_voice_payload",
    "target_sample_digests",
]


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class WaveDeviceError(ValueError):
    """A device wave planning operation cannot proceed."""


# ---------------------------------------------------------------------------
# Device state persisted between sends
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DeviceWaveState:
    """The persistent device-side waveform assignment state.

    This is stored as a JSON file so that subsequent imports can reuse the
    same waveform bases and continue allocating densely.
    """

    next_waveform: int = 0
    set_bases: dict[str, int] = field(default_factory=dict)
    path: str = ""

    @classmethod
    def load(cls, path: str | Path) -> DeviceWaveState:
        """Load state from a JSON file, or return a fresh state if missing."""
        path = Path(path)
        if not path.is_file():
            return cls(path=str(path))
        try:
            text = path.read_text(encoding="utf-8")
            if not text.strip():
                return cls(path=str(path))
            data = json.loads(text)
        except (OSError, json.JSONDecodeError) as exc:
            msg = f"cannot read device wave state from {path}: {exc}"
            raise WaveDeviceError(msg) from exc
        next_waveform = int(data.get("next_waveform", 0))
        set_bases = {str(k): int(v) for k, v in data.get("set_bases", {}).items()}
        return cls(next_waveform=next_waveform, set_bases=set_bases, path=str(path))

    def save(self) -> None:
        """Write state to the JSON file at ``self.path``."""
        if not self.path:
            raise WaveDeviceError("DeviceWaveState has no path; cannot save")
        data = {"next_waveform": self.next_waveform, "set_bases": self.set_bases}
        Path(self.path).write_text(json.dumps(data, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Plan data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlannedWaveSample:
    """One source sample planned for an SDS send to a target slot.

    Attributes:
        sample: The StoredSample (or duck type) to send.
        target_slot: The device sample slot number (0..63) it will occupy.
        source_waves: Every source waveform that references this sample.
            Identical PCM can serve several waveforms; they share one device
            slot, so each waveform still needs its own panel assignment.
    """

    sample: Any
    target_slot: int
    source_waves: tuple[int, ...]


@dataclass(frozen=True)
class PlannedWaveSend:
    """The complete device-side plan for one import operation.

    Attributes:
        samples: All samples to send, each with its target slot and source wave.
        keymaps: Tuples of (target_slot, 24-byte keymap payload) for every
            source sample that needs a keymap, using either a present slot
            or a newly allocated target slot.
        remaps: Mapping from source waveform number to target waveform number.
        panel: Rows for the panel assignment step: (target_wave, name, from, to)
            where from/to are the first/last source sample numbers in that wave.
        base: The first new waveform base assigned in this plan (or 0 if none).
        set_digests: The set digests in the order they were assigned bases.
        set_assignments: ``(set_digest, base, waveform_count)`` for every set
            that received a base, in input order.  Commit uses these directly
            instead of re-deriving bases from the (independently ordered)
            panel rows.
    """

    samples: tuple[PlannedWaveSample, ...]
    keymaps: tuple[tuple[int, bytes], ...]
    remaps: dict[int, int]
    panel: tuple[tuple[int, str, int, int], ...]
    base: int
    set_digests: tuple[str, ...]
    set_assignments: tuple[tuple[str, int, int], ...] = ()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _waveform_count(wave_set: Any) -> int:
    """Return the number of waveforms in a StoredWaveSet."""
    return len(getattr(wave_set, "waveforms", ()))


def _sample_digest(sample: Any) -> str:
    """Compute the sample digest, importing waveassets lazily.

    Accepts either a StoredSample (with to_sds()) or an SdsSample directly.
    """
    try:
        from tg500.waveassets import sample_digest as _sample_digest
    except Exception as exc:  # pragma: no cover - fallback for testing
        raise WaveDeviceError(f"waveassets.sample_digest not available: {exc}") from exc
    # StoredSample has to_sds(), SdsSample does not
    if hasattr(sample, "to_sds"):
        return _sample_digest(sample.to_sds())
    return _sample_digest(sample)


def _keymap_digest(payload: bytes) -> str:
    """Compute the keymap digest, importing waveassets lazily."""
    try:
        from tg500.waveassets import keymap_digest as _keymap_digest
    except Exception as exc:  # pragma: no cover - fallback for testing
        raise WaveDeviceError(f"waveassets.keymap_digest not available: {exc}") from exc
    return _keymap_digest(payload)


def _collect_samples_and_keymaps(
    sets: Sequence[Any],
) -> tuple[
    list[tuple[Any, tuple[int, ...], int]],
    dict[int, tuple[int, bytes]],
    dict[int, str],
]:
    """Collect all samples and keymaps from sets, deduplicated by digest.

    A sample digest is collected once even when several waveforms use the
    same PCM; the ``source_waves`` tuple keeps every waveform association so
    the panel step still assigns each of them.

    Returns:
        all_samples: List of (sample, source_waves, source_number) in
            first-seen order.
        all_keymaps: Dict mapping source_number -> (source_wave, payload).
        number_digests: Map from every collected sample number to its digest,
            including numbers that share PCM with an earlier sample.
    """
    all_samples: list[tuple[Any, tuple[int, ...], int]] = []
    by_digest: dict[str, int] = {}
    wave_lists: list[list[int]] = []
    all_keymaps: dict[int, tuple[int, bytes]] = {}
    number_digests: dict[int, str] = {}
    seen_keymap_digests: set[str] = set()

    for wave_set in sets:
        for waveform in getattr(wave_set, "waveforms", ()):
            source_wave = getattr(waveform, "number", 0)
            waveform_sample_numbers = set(getattr(waveform, "samples", ()))

            for sample in getattr(wave_set, "samples", ()):
                if getattr(sample, "number", None) not in waveform_sample_numbers:
                    continue
                digest = _sample_digest(sample)
                number_digests[getattr(sample, "number", 0)] = digest
                position = by_digest.get(digest)
                if position is None:
                    position = len(all_samples)
                    by_digest[digest] = position
                    src_num = getattr(sample, "number", 0)
                    all_samples.append((sample, (), src_num))
                    wave_lists.append([])
                waves = wave_lists[position]
                if source_wave not in waves:
                    waves.append(source_wave)

            for source_number, keymap in getattr(wave_set, "keymaps", {}).items():
                if source_number not in waveform_sample_numbers:
                    continue
                kdigest = _keymap_digest(keymap.payload)
                if kdigest not in seen_keymap_digests:
                    seen_keymap_digests.add(kdigest)
                    all_keymaps[source_number] = (source_wave, keymap.payload)

    resolved = [
        (sample, tuple(waves), source_number)
        for (sample, _waves, source_number), waves in zip(
            all_samples, wave_lists, strict=True
        )
    ]
    return resolved, all_keymaps, number_digests


def _allocate_slots(
    all_samples: list[tuple[Any, tuple[int, ...], int]],
    present_map: Mapping[str, int],
    occupied_set: set[int],
) -> tuple[dict[str, int], list[tuple[Any, tuple[int, ...], int]]]:
    """Determine target slots for all samples.

    Returns:
        sample_to_slot: Mapping from sample digest to target slot.
        missing_samples: List of (sample, source_waves,
            source_number) for missing samples.
    """
    sample_to_slot: dict[str, int] = {}
    missing_samples: list[tuple[Any, tuple[int, ...], int]] = []

    for sample, source_waves, source_number in all_samples:
        digest = _sample_digest(sample)
        if digest in present_map:
            sample_to_slot[digest] = present_map[digest]
        else:
            missing_samples.append((sample, source_waves, source_number))

    free_slots = sampleplan.select_free_slots(
        occupied_set, count=len(missing_samples), limit=64
    )
    for (sample, _, _), target_slot in zip(missing_samples, free_slots, strict=True):
        digest = _sample_digest(sample)
        sample_to_slot[digest] = target_slot

    return sample_to_slot, missing_samples


def _build_planned_samples(
    all_samples: list[tuple[Any, tuple[int, ...], int]],
    sample_to_slot: Mapping[str, int],
) -> list[PlannedWaveSample]:
    """Build PlannedWaveSample entries for all samples."""
    planned: list[PlannedWaveSample] = []
    for sample, source_waves, _ in all_samples:
        digest = _sample_digest(sample)
        planned.append(
            PlannedWaveSample(
                sample=sample,
                target_slot=sample_to_slot[digest],
                source_waves=source_waves,
            )
        )
    return planned


def _build_planned_keymaps(
    all_keymaps: Mapping[int, tuple[int, bytes]],
    number_digests: Mapping[int, str],
    sample_to_slot: Mapping[str, int],
) -> list[tuple[int, bytes]]:
    """Build keymap entries for every source sample that has a keymap.

    Identical PCM can arrive under two source numbers that now share one
    target slot; the first keymap wins so the slot is never written twice.
    """
    planned: list[tuple[int, bytes]] = []
    seen_slots: set[int] = set()

    for source_number, (_source_wave, payload) in all_keymaps.items():
        digest = number_digests.get(source_number)
        if digest is None:
            continue
        target_slot = sample_to_slot[digest]
        if target_slot in seen_slots:
            continue
        seen_slots.add(target_slot)
        planned.append((target_slot, payload))

    return planned


def _assign_bases(
    sets: Sequence[Any],
    state: DeviceWaveState,
) -> tuple[dict[str, int], list[int], list[str], int, list[Any]]:
    """Assign waveform bases for each set.

    Returns:
        set_bases: Mapping from set_digest to base.
        bases_in_order: List of bases in set order (only for sets with waveforms).
        set_digests_in_order: List of set digests in order (all sets).
        first_new_base: First newly allocated base (or 0).
        sets_with_waves: List of sets that have waveforms (>0).
    """
    set_bases: dict[str, int] = {}
    bases_in_order: list[int] = []
    set_digests_in_order: list[str] = []
    sets_with_waves: list[Any] = []
    next_wave = state.next_waveform

    for wave_set in sets:
        set_digest = getattr(wave_set, "set_digest", "")
        if not set_digest:
            continue
        set_digests_in_order.append(set_digest)
        wave_count = _waveform_count(wave_set)
        if wave_count == 0:
            continue

        sets_with_waves.append(wave_set)

        if set_digest in state.set_bases:
            base = state.set_bases[set_digest]
            if base + wave_count > 64:
                raise WaveDeviceError(
                    f"set {set_digest[:8]}... base {base} with {wave_count} "
                    f"waveforms exceeds 64"
                )
        else:
            base = next_wave
            if base + wave_count > 64:
                raise WaveDeviceError(
                    f"cannot allocate {wave_count} waveforms at base {base}: "
                    f"would exceed 64 (next_waveform={next_wave})"
                )
            next_wave = base + wave_count

        set_bases[set_digest] = base
        bases_in_order.append(base)

    first_new_base = 0
    for wave_set, base in zip(sets_with_waves, bases_in_order, strict=True):
        if getattr(wave_set, "set_digest", "") not in state.set_bases:
            first_new_base = base
            break

    return (
        set_bases,
        bases_in_order,
        set_digests_in_order,
        first_new_base,
        sets_with_waves,
    )


def _build_remaps_and_panel(
    sets: Sequence[Any],
    bases_in_order: Sequence[int],
) -> tuple[dict[int, int], list[tuple[int, str, int, int]]]:
    """Build remaps dict and panel rows."""
    remaps: dict[int, int] = {}
    panel_rows: list[tuple[int, str, int, int]] = []

    for wave_set, base in zip(sets, bases_in_order, strict=True):
        for position, waveform in enumerate(getattr(wave_set, "waveforms", ())):
            source_wave = getattr(waveform, "number", 0)
            target_wave = base + position
            remaps[source_wave] = target_wave
            name = getattr(waveform, "name", f"Wave{source_wave}")
            from_sample = getattr(waveform, "from_sample", 0)
            to_sample = getattr(waveform, "to_sample", 0)
            panel_rows.append((target_wave, name, from_sample, to_sample))

    return remaps, panel_rows


# ---------------------------------------------------------------------------
# Target sample digest map (full PCM hash)
# ---------------------------------------------------------------------------


def target_sample_digests(client: Any, slots: Sequence[Any]) -> dict[str, int]:
    """Return a map of sample digest -> slot for every occupied slot with frames>0.

    This downloads the full PCM for each slot and computes the content digest
    using waveassets.sample_digest.  It must be used instead of trusting a
    manifest, because the device is the source of truth.

    Args:
        client: An object with a ``download(slot_number) -> SdsSample`` method.
        slots: A sequence of slot objects with ``number``, ``occupied``,
            and ``frames`` attributes (like sampleplan.SampleSlot).

    Returns:
        A dict mapping digest string to the slot number where that sample lives.
    """
    result: dict[str, int] = {}
    for slot in slots:
        number = getattr(slot, "number", None)
        occupied = getattr(slot, "occupied", False)
        frames = getattr(slot, "frames", 0)
        if number is None or not occupied or frames <= 0:
            continue
        try:
            sample = client.download(number)
        except Exception as exc:
            raise WaveDeviceError(f"failed to download sample {number}: {exc}") from exc
        digest = _sample_digest(sample)
        result[digest] = number
    return result


# ---------------------------------------------------------------------------
# Main planning function
# ---------------------------------------------------------------------------


def plan_wave_send(
    sets: Sequence[Any],
    *,
    occupied: Iterable[int],
    state: DeviceWaveState,
    present: Mapping[str, int],
) -> PlannedWaveSend:
    """Plan the complete sample/keymap/remap/panel send for the given sets.

    Args:
        sets: Sequence of StoredWaveSet objects (or duck types) to send.
        occupied: Currently occupied sample slot numbers on the device.
        state: The persistent DeviceWaveState (next_waveform, set_bases).
        present: Mapping from sample digest to device slot number (from
            target_sample_digests).  Samples whose digest is in this map
            are already on the device and will be reused.

    Returns:
        A PlannedWaveSend with all samples, keymaps, remaps, panel rows,
        the first new base, and the ordered set digests.

    Raises:
        WaveDeviceError: If more than 63 waveforms would be used.
    """
    occupied_set = set(occupied)
    present_map = dict(present)

    all_samples, all_keymaps, number_digests = _collect_samples_and_keymaps(sets)
    sample_to_slot, _missing_samples = _allocate_slots(
        all_samples, present_map, occupied_set
    )
    planned_samples = _build_planned_samples(all_samples, sample_to_slot)
    planned_keymaps = _build_planned_keymaps(
        all_keymaps, number_digests, sample_to_slot
    )
    (
        set_bases,
        bases_in_order,
        set_digests_in_order,
        first_new_base,
        sets_with_waves,
    ) = _assign_bases(sets, state)
    remaps, panel_rows = _build_remaps_and_panel(sets_with_waves, bases_in_order)
    set_assignments = tuple(
        (
            getattr(ws, "set_digest", ""),
            set_bases[getattr(ws, "set_digest", "")],
            _waveform_count(ws),
        )
        for ws in sets_with_waves
    )

    return PlannedWaveSend(
        samples=tuple(planned_samples),
        keymaps=tuple(planned_keymaps),
        remaps=remaps,
        panel=tuple(panel_rows),
        base=first_new_base,
        set_digests=tuple(set_digests_in_order),
        set_assignments=set_assignments,
    )


# ---------------------------------------------------------------------------
# Voice payload remapping
# ---------------------------------------------------------------------------


def remap_voice_payload(payload: bytes, remaps: Mapping[int, int]) -> bytes:
    """Remap a voice payload's wave reference using the provided remaps.

    Uses sampleplan.parse_voice_wave and sampleplan.remap_voice_wave.
    Leaves non-user-bank or unmapped payloads unchanged.

    Args:
        payload: The 206-byte voice payload (0065VC data area).
        remaps: Mapping from source waveform number to target waveform number.

    Returns:
        The remapped payload, or the original if no remap applies.
    """
    try:
        voice_wave = sampleplan.parse_voice_wave(payload)
    except sampleplan.SamplePlanError:
        return payload
    if voice_wave.bank != sampleplan.VOICE_WAVE_USER_BANK:
        return payload
    target = remaps.get(voice_wave.number)
    if target is None:
        return payload
    try:
        return sampleplan.remap_voice_wave(payload, target)
    except sampleplan.SamplePlanError:
        return payload


# ---------------------------------------------------------------------------
# State commit
# ---------------------------------------------------------------------------


def _assignments_from_panel(
    plan: PlannedWaveSend,
) -> tuple[tuple[str, int, int], ...]:
    """Derive set assignments from panel rows for a hand-built plan.

    The planner records assignments directly; this fallback exists only for
    callers that construct a :class:`PlannedWaveSend` without them.  Panel
    rows are grouped into contiguous ascending runs in ``set_digests`` order.
    """
    rows = list(plan.panel)
    if not rows:
        return ()
    assignments: list[tuple[str, int, int]] = []
    row_index = 0
    for set_digest in plan.set_digests:
        if row_index >= len(rows):
            break
        base = rows[row_index][0]
        count = 0
        while row_index < len(rows) and rows[row_index][0] == base + count:
            count += 1
            row_index += 1
        assignments.append((set_digest, base, count))
    if row_index != len(rows):
        raise WaveDeviceError(
            "panel rows do not match the planned sets; cannot commit wave state"
        )
    return tuple(assignments)


def commit_wave_state(state: DeviceWaveState, plan: PlannedWaveSend) -> DeviceWaveState:
    """Update DeviceWaveState with the plan's assignments and return a new state.

    Updates set_bases for each planned set to its assigned base, and advances
    next_waveform to cover every assigned block.  Saves the state and returns
    the new frozen instance.

    Args:
        state: The current DeviceWaveState.
        plan: The PlannedWaveSend that was executed.

    Returns:
        A new DeviceWaveState with updated fields.
    """
    assignments = plan.set_assignments or _assignments_from_panel(plan)
    new_set_bases = dict(state.set_bases)
    new_next_waveform = state.next_waveform

    for set_digest, base, wave_count in assignments:
        new_set_bases[set_digest] = base
        new_next_waveform = max(new_next_waveform, base + wave_count)

    new_state = DeviceWaveState(
        next_waveform=new_next_waveform,
        set_bases=new_set_bases,
        path=state.path,
    )
    if new_state.path:
        new_state.save()
    return new_state
