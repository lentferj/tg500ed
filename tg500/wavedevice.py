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
        source_wave_sets: Every ``(set_digest, source_wave)`` that references
            this sample.  Source wave numbers are only unique inside one set;
            this field is authoritative when sets reuse numbers.  It is empty
            on hand-built plans.
        reused: True when this entry reuses a device slot already holding the
            same PCM digest (``target_slot == present_map[pcm_digest]``).  Fresh
            allocations are False.  Default False keeps hand-built plans working.
    """

    sample: Any
    target_slot: int
    source_waves: tuple[int, ...]
    source_wave_sets: tuple[tuple[str, int], ...] = ()
    reused: bool = False


@dataclass(frozen=True)
class PlannedWaveSend:
    """The complete device-side plan for one import operation.

    Attributes:
        samples: All samples to send, each with its target slot and source wave.
        keymaps: Tuples of (target_slot, 24-byte keymap payload) for every
            source sample that needs a keymap, using either a present slot
            or a newly allocated target slot.
        remaps: Union of every set's source waveform number to target waveform
            number.  It is only unambiguous for a single set; use
            :meth:`remap_for_set` (or ``remaps_by_set``) when several sets
            share source wave numbers.
        panel: Rows for the panel assignment step: (target_wave, name, from, to)
            where from/to are the first/last source sample numbers in that wave.
        base: The first new waveform base assigned in this plan (or 0 if none).
        set_digests: The set digests in the order they were assigned bases.
        set_assignments: ``(set_digest, base, waveform_count)`` for every set
            that received a base, in input order.  Commit uses these directly
            instead of re-deriving bases from the (independently ordered)
            panel rows.
        remaps_by_set: Mapping from set digest to that set's own source
            waveform number -> target waveform number map.  This is the
            authoritative map when a selection contains several sets.
    """

    samples: tuple[PlannedWaveSample, ...]
    keymaps: tuple[tuple[int, bytes], ...]
    remaps: dict[int, int]
    panel: tuple[tuple[int, str, int, int], ...]
    base: int
    set_digests: tuple[str, ...]
    set_assignments: tuple[tuple[str, int, int], ...] = ()
    remaps_by_set: dict[str, dict[int, int]] = field(default_factory=dict)

    def remap_for_set(self, set_digest: str) -> dict[int, int]:
        """The waveform remap belonging to one set.

        Hand-built plans (and older callers) may not carry per-set maps; for
        those the global ``remaps`` is returned.  When per-set maps are
        present, a set that contributed no waveforms has an empty map rather
        than another set's map.
        """
        if self.remaps_by_set:
            return self.remaps_by_set.get(set_digest, {})
        return self.remaps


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


@dataclass(frozen=True)
class _CollectedSample:
    """One device sample identity: PCM plus the keymap it must carry."""

    sample: Any
    pcm_digest: str
    keymap_digest: str | None
    keymap_payload: bytes | None
    source_waves: tuple[int, ...]
    source_wave_sets: tuple[tuple[str, int], ...]
    set_digest: str
    source_number: int


def _collect_samples_and_keymaps(
    sets: Sequence[Any],
) -> list[_CollectedSample]:
    """Collect one entry per (PCM, keymap) device identity.

    Two source samples with identical PCM but different keymaps need separate
    device slots, because one slot has one keymap.  Samples with identical PCM
    *and* keymap still share a slot.  ``source_wave_sets`` keeps every
    ``(set_digest, source_wave)`` association, which matters when two sets
    reuse the same waveform numbers.
    """
    collected: list[_CollectedSample] = []
    index_by_identity: dict[tuple[str, str | None], int] = {}
    wave_lists: list[list[int]] = []
    wave_set_lists: list[list[tuple[str, int]]] = []

    for wave_set in sets:
        set_digest = getattr(wave_set, "set_digest", "")
        samples_by_number = {
            getattr(sample, "number", 0): sample
            for sample in getattr(wave_set, "samples", ())
        }
        keymaps = getattr(wave_set, "keymaps", {}) or {}

        for waveform in getattr(wave_set, "waveforms", ()):
            source_wave = getattr(waveform, "number", 0)
            for number in getattr(waveform, "samples", ()):
                sample = samples_by_number.get(number)
                if sample is None:
                    continue
                pcm_digest = _sample_digest(sample)
                keymap = keymaps.get(number)
                payload = None if keymap is None else bytes(keymap.payload)
                keymap_digest = None if payload is None else _keymap_digest(payload)
                identity = (pcm_digest, keymap_digest)
                position = index_by_identity.get(identity)
                if position is None:
                    position = len(collected)
                    index_by_identity[identity] = position
                    collected.append(
                        _CollectedSample(
                            sample=sample,
                            pcm_digest=pcm_digest,
                            keymap_digest=keymap_digest,
                            keymap_payload=payload,
                            source_waves=(),
                            source_wave_sets=(),
                            set_digest=set_digest,
                            source_number=number,
                        )
                    )
                    wave_lists.append([])
                    wave_set_lists.append([])
                pair = (set_digest, source_wave)
                if pair not in wave_set_lists[position]:
                    wave_set_lists[position].append(pair)
                if source_wave not in wave_lists[position]:
                    wave_lists[position].append(source_wave)

    return [
        _CollectedSample(
            sample=entry.sample,
            pcm_digest=entry.pcm_digest,
            keymap_digest=entry.keymap_digest,
            keymap_payload=entry.keymap_payload,
            source_waves=tuple(wave_lists[index]),
            source_wave_sets=tuple(wave_set_lists[index]),
            set_digest=entry.set_digest,
            source_number=entry.source_number,
        )
        for index, entry in enumerate(collected)
    ]


def _allocate_slots(  # noqa: C901
    entries: list[_CollectedSample],
    present_map: Mapping[str, int],
    occupied_set: set[int],
    present_keymaps: Mapping[str, Any] | None = None,
) -> list[int]:
    """Return one target slot per collected identity, in entry order.

    A present slot is reused only when the PCM digest has a single required
    keymap in this plan.  When two keymaps are needed, both get fresh slots so
    writing one keymap cannot change the other sample's playback.

    If ``present_keymaps`` is provided, a present slot is reused only when the
    required keymap is compatible with the device slot's keymap:
    - required None and present None -> compatible
    - both present and ``present_keymap.matches(required_keymap)`` -> compatible
    - anything else -> allocate a fresh slot
    """
    identity_count: dict[str, int] = {}
    for entry in entries:
        identity_count[entry.pcm_digest] = identity_count.get(entry.pcm_digest, 0) + 1

    # Parse required keymaps for entries that have a keymap payload
    required_keymaps: dict[int, Any] = {}
    if present_keymaps is not None:
        for index, entry in enumerate(entries):
            if entry.keymap_payload is not None:
                try:
                    from tg500 import wvall
                except Exception as exc:  # pragma: no cover - fallback for testing
                    raise WaveDeviceError(
                        f"wvall.parse_keymap_payload not available: {exc}"
                    ) from exc
                try:
                    required_keymaps[index] = wvall.parse_keymap_payload(
                        entry.keymap_payload
                    )
                except wvall.WvallError as exc:
                    raise WaveDeviceError(f"malformed keymap payload: {exc}") from exc

    slots: list[int] = [-1] * len(entries)
    pending: list[int] = []
    reused: set[str] = set()
    for index, entry in enumerate(entries):
        digest = entry.pcm_digest
        if (
            identity_count[digest] == 1
            and digest in present_map
            and digest not in reused
        ):
            # Check keymap compatibility if present_keymaps is provided
            if present_keymaps is not None:
                present_keymap = present_keymaps.get(digest)
                required_keymap = required_keymaps.get(index)
                if not _keymaps_compatible(present_keymap, required_keymap):
                    pending.append(index)
                    continue
            slots[index] = present_map[digest]
            reused.add(digest)
        else:
            pending.append(index)

    free_slots = sampleplan.select_free_slots(
        occupied_set, count=len(pending), limit=64
    )
    for index, target_slot in zip(pending, free_slots, strict=True):
        slots[index] = target_slot
    return slots


def _keymaps_compatible(
    present_keymap: Any | None, required_keymap: Any | None
) -> bool:
    """Check if a present keymap is compatible with a required keymap."""
    if required_keymap is None and present_keymap is None:
        return True
    if required_keymap is not None and present_keymap is not None:
        return present_keymap.matches(required_keymap)
    return False


def _build_planned_samples(
    entries: list[_CollectedSample],
    slots: list[int],
    present_map: Mapping[str, int] | None = None,
) -> list[PlannedWaveSample]:
    """Build PlannedWaveSample entries for every identity.

    An entry is marked ``reused=True`` exactly when its assigned slot is the
    present-map slot for its PCM digest
    (``slots[i] == present_map.get(entry.pcm_digest)``).  Fresh allocations
    are ``reused=False``.  When ``present_map`` is None or empty, all entries
    are fresh (default False).
    """
    present = dict(present_map) if present_map else {}
    return [
        PlannedWaveSample(
            sample=entry.sample,
            target_slot=slots[index],
            source_waves=entry.source_waves,
            source_wave_sets=entry.source_wave_sets,
            reused=(present.get(entry.pcm_digest) == slots[index]),
        )
        for index, entry in enumerate(entries)
    ]


def _build_planned_keymaps(
    entries: list[_CollectedSample],
    slots: list[int],
) -> list[tuple[int, bytes]]:
    """Build one keymap write per identity that has a keymap."""
    planned: list[tuple[int, bytes]] = []
    for index, entry in enumerate(entries):
        if entry.keymap_payload is None:
            continue
        planned.append((slots[index], entry.keymap_payload))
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
) -> tuple[
    dict[int, int],
    dict[str, dict[int, int]],
    list[tuple[int, str, int, int]],
]:
    """Build the legacy union remaps, per-set remaps and panel rows.

    Source waveform numbers are only unique inside one set.  ``remaps_by_set``
    keeps each set's own mapping; the returned union is retained for backward
    compatibility and later sets overwrite earlier ones on a collision.
    """
    remaps: dict[int, int] = {}
    remaps_by_set: dict[str, dict[int, int]] = {}
    panel_rows: list[tuple[int, str, int, int]] = []

    for wave_set, base in zip(sets, bases_in_order, strict=True):
        set_digest = getattr(wave_set, "set_digest", "")
        set_remaps: dict[int, int] = {}
        for position, waveform in enumerate(getattr(wave_set, "waveforms", ())):
            source_wave = getattr(waveform, "number", 0)
            target_wave = base + position
            set_remaps[source_wave] = target_wave
            remaps[source_wave] = target_wave
            name = getattr(waveform, "name", f"Wave{source_wave}")
            from_sample = getattr(waveform, "from_sample", 0)
            to_sample = getattr(waveform, "to_sample", 0)
            panel_rows.append((target_wave, name, from_sample, to_sample))
        remaps_by_set[set_digest] = set_remaps

    return remaps, remaps_by_set, panel_rows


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
    present_keymaps: Mapping[str, Any] | None = None,
) -> PlannedWaveSend:
    """Plan the complete sample/keymap/remap/panel send for the given sets.

    Args:
        sets: Sequence of StoredWaveSet objects (or duck types) to send.
        occupied: Currently occupied sample slot numbers on the device.
        state: The persistent DeviceWaveState (next_waveform, set_bases).
        present: Mapping from sample digest to device slot number (from
            target_sample_digests).  Samples whose digest is in this map
            are already on the device and will be reused.
        present_keymaps: Optional mapping from sample digest to the keymap
            currently on the device (from inventory slots).  When provided,
            a present slot is reused only if its keymap is compatible with
            the required keymap.

    Returns:
        A PlannedWaveSend with all samples, keymaps, remaps, panel rows,
        the first new base, and the ordered set digests.

    Raises:
        WaveDeviceError: If more than 63 waveforms would be used, or if a
            keymap payload is malformed.
    """
    occupied_set = set(occupied)
    present_map = dict(present)

    entries = _collect_samples_and_keymaps(sets)
    slots = _allocate_slots(entries, present_map, occupied_set, present_keymaps)
    planned_samples = _build_planned_samples(entries, slots, present_map)
    planned_keymaps = _build_planned_keymaps(entries, slots)
    (
        set_bases,
        bases_in_order,
        set_digests_in_order,
        first_new_base,
        sets_with_waves,
    ) = _assign_bases(sets, state)
    remaps, remaps_by_set, panel_rows = _build_remaps_and_panel(
        sets_with_waves, bases_in_order
    )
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
        remaps_by_set=remaps_by_set,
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
