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

"""Send library records together with their linked wave assets.

This module plans the device-side sample/keymap/remap work for a library
selection that carries ``tg500.waveassets`` sets.  Missing samples are
identified by full PCM hash (never by the manifest alone), retargeted to free
slots, and sent through :mod:`tg500.sampleexec`.  Keymaps are always written.
Voice payloads are remapped to the planned waveform numbers before the record
write.  The device manifest is updated only after the records were written.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, is_dataclass, replace
from pathlib import Path
from typing import Any

from tg500 import (
    backup,
    dumps,
    panelseq,
    sampleexec,
    sampleplan,
    sds,
    syxdb,
    waveassets,
    wavedevice,
)
from tg500ed import safety

__all__ = [
    "LibraryWaveResult",
    "asset_store_for",
    "device_state_path",
    "panel_rows",
    "panel_steps",
    "plan_for_rows",
    "remapped_payloads",
    "resolve_record_ids",
    "send_selection",
    "synthetic_plan",
]


@dataclass(frozen=True)
class LibraryWaveResult:
    """Outcome of a library send that included linked wave assets."""

    plan: wavedevice.PlannedWaveSend
    execution: sampleexec.ExecutionResult | None
    remaps: dict[int, int]
    panel: tuple[tuple[int, str, int, int], ...]
    sent_samples: int
    reused_samples: int
    #: Why automatic panel assignment was not offered, when it was not.
    panel_warning: str = ""
    #: Why the changed-slot record was not written beside the safety
    #: backup, when that happened (the send itself still succeeded).
    changed_error: str = ""


def device_state_path(app: Any) -> str:
    """The device waveform-manifest path beside the library's asset sidecar."""
    library_path = getattr(app, "library_path", None)
    try:
        from tg500ed.libraryassets import asset_path_for

        sidecar = Path(asset_path_for(library_path))
        return str(sidecar.with_name("wave_device_state.json"))
    except Exception:
        pass
    if library_path and library_path != ":memory:":
        return str(Path(library_path).with_name("wave_device_state.json"))
    return str(Path(syxdb.Bound.data_dir()) / "wave_device_state.json")


def _asset_path_for_library(library_path: str | None) -> str:
    if library_path == ":memory:":
        return ":memory:"
    if library_path:
        return str(Path(library_path).with_name("wave_assets.sqlite"))
    return str(Path(syxdb.Bound.data_dir()) / "wave_assets.sqlite")


def asset_store_for(app: Any) -> waveassets.WaveAssetStore:
    """Open the library's asset store (caller closes it)."""
    try:
        from tg500ed.libraryassets import open_asset_store

        store = open_asset_store(app)
        if store is not None:
            return store
    except ImportError:
        pass
    library_path = getattr(app, "library_path", None)
    return waveassets.WaveAssetStore(_asset_path_for_library(library_path))


def resolve_record_ids(
    app: Any, rows: list[Any], *, library: Any | None = None
) -> list[int]:
    """Resolve library record IDs from rows.

    Rows from the shared library screen (``SourceRow``) do not carry the
    database ``id``.  This function resolves them by full record digest
    against ``library`` when the caller has it (the live screen always does,
    including an in-memory demo library), otherwise against the library at
    ``app.library_path`` (or the default when None).

    Raises ``ValueError`` if any row cannot be resolved.
    """
    lib = library
    opened = False
    if lib is None:
        library_path = getattr(app, "library_path", None)
        lib = (
            syxdb.SyxLibrary(library_path)
            if library_path is not None
            else syxdb.SyxLibrary()
        )
        opened = True
    try:
        # Build digest -> id index
        index: dict[str, int] = {}
        for record in lib.list_records(inactive=True):
            digest = syxdb.full_digest(record.record)
            index[digest] = record.id
        # Resolve each row
        ids: list[int] = []
        for row in rows:
            row_id = getattr(row, "id", None)
            if isinstance(row_id, int):
                ids.append(row_id)
                continue
            record_bytes = bytes(getattr(row, "record", b"") or b"")
            if not record_bytes:
                raise ValueError(
                    f"library row not found: {getattr(row, 'name', 'unknown')}"
                )
            digest = syxdb.full_digest(record_bytes)
            if digest not in index:
                raise ValueError(
                    f"library row not found: {getattr(row, 'name', 'unknown')}"
                )
            ids.append(index[digest])
        return ids
    finally:
        if opened:
            try:
                lib.close()
            except Exception:
                pass


def _clamped_app_waveform_base(app: Any) -> int:
    """The app's import cursor, clamped to the device's 64 waveform blocks."""
    try:
        value = int(getattr(app, "_waveform_base", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return min(max(value, 0), 63)


def _share_waveform_cursor(app: Any, next_waveform: int) -> int:
    """Raise the app's import cursor to the committed device cursor.

    File imports and library sends allocate the same device waveform numbers,
    so both paths must advance one monotonic cursor.  The app cursor is
    clamped to 63 and persisted through ``_save_waveform_base`` when the app
    provides it.
    """
    current = _clamped_app_waveform_base(app)
    try:
        target = min(63, max(current, int(next_waveform)))
    except (TypeError, ValueError):
        return current
    try:
        app._waveform_base = target
    except Exception:
        return current
    save = getattr(app, "_save_waveform_base", None)
    if callable(save):
        try:
            save()
        except Exception:
            pass
    return target


def _apply_legacy_bases(
    state: wavedevice.DeviceWaveState,
    resolved_sets: Sequence[Any],
    legacy_bases: Mapping[str, tuple[str, int]] | None,
) -> wavedevice.DeviceWaveState:
    """Seed subset bases from a legacy full-set base, where that is safe.

    ``legacy_bases`` maps a per-wave subset digest to ``(source_digest,
    position)``: the digest of the original full set and the waveform's
    index in that set's ``waveforms``.  When the loaded state already has a
    base for the source digest, the subset candidate is ``old_base +
    position`` -- the block the full-set send placed that waveform in.  The
    candidate is adopted only when it fits in the 64 waveform blocks and
    does not overlap another assignment in this plan (an existing base for
    a planned set, or a legacy candidate already adopted here); otherwise
    the subset allocates normally.  With no usable hint the state is
    returned unchanged, so ordinary new sends are unaffected.
    """
    if not legacy_bases:
        return state
    planned_blocks: list[tuple[str, int, int]] = []
    wave_counts: dict[str, int] = {}
    for wave_set in resolved_sets:
        digest = str(getattr(wave_set, "set_digest", "") or "")
        if not digest:
            continue
        count = len(getattr(wave_set, "waveforms", ()) or ())
        wave_counts[digest] = count
        if count and digest in state.set_bases:
            base = int(state.set_bases[digest])
            planned_blocks.append((digest, base, base + count))
    new_bases = dict(state.set_bases)
    for wave_set in resolved_sets:
        digest = str(getattr(wave_set, "set_digest", "") or "")
        if not digest or digest in new_bases:
            continue
        hint = legacy_bases.get(digest)
        if hint is None:
            continue
        count = wave_counts.get(digest, 0)
        candidate = _legacy_candidate_base(state, digest, hint, count, planned_blocks)
        if candidate is None:
            continue
        new_bases[digest] = candidate
        planned_blocks.append((digest, candidate, candidate + count))
    if new_bases == state.set_bases:
        return state
    return replace(state, set_bases=new_bases)


def _legacy_candidate_base(
    state: wavedevice.DeviceWaveState,
    digest: str,
    hint: tuple[str, int],
    count: int,
    planned_blocks: Sequence[tuple[str, int, int]],
) -> int | None:
    """The reusable base for one subset, or None to allocate normally."""
    try:
        source_digest, position = hint
        candidate = int(state.set_bases[str(source_digest)]) + int(position)
    except (KeyError, TypeError, ValueError):
        return None
    if count <= 0 or candidate < 0 or candidate + count > 64:
        return None
    if any(
        other != digest and candidate < end and start < candidate + count
        for other, start, end in planned_blocks
    ):
        return None
    return candidate


def plan_for_rows(  # noqa: PLR0913
    app: Any,
    store: Any | None,
    rows: list[Any],
    *,
    ids: list[int] | None = None,
    sets: Sequence[Any] | None = None,
    legacy_bases: Mapping[str, tuple[str, int]] | None = None,
) -> tuple[
    wavedevice.PlannedWaveSend,
    dict[str, int],
    list[sampleplan.SampleSlot],
    list[Any],
]:
    """Plan sample/keymap/remap work for library rows with linked assets.

    If ``sets`` is provided, it is used directly and ``store`` is not read.
    Otherwise ``store`` must be a valid WaveAssetStore and ``sets`` will be
    resolved via ``store.sets_for_records(ids)``.

    ``legacy_bases`` optionally maps a subset digest to ``(original source
    set digest, waveform position)``; see :func:`_apply_legacy_bases`.
    """
    if ids is None:
        ids = resolve_record_ids(app, rows)
    resolved_sets: list[Any]
    if sets is None:
        if store is None:
            raise ValueError("plan_for_rows requires either store or pre-resolved sets")
        resolved_sets = list(store.sets_for_records(ids))
    else:
        resolved_sets = list(sets)
    if not resolved_sets:
        raise wavedevice.WaveDeviceError("no linked wave assets")
    device = app.device
    timeout = float(getattr(app, "_import_timeout", 2.0) or 2.0)
    slots = sampleplan.inventory(device, timeout=timeout, channel=int(app.channel))
    occupied = {slot.number for slot in slots if slot.occupied}
    client = sds.SdsClient(device.transport, channel=int(app.channel), timeout=timeout)
    present = wavedevice.target_sample_digests(client, slots)
    # Build present_keymaps from inventory slots: digest -> slot's keymap
    # present maps digest -> slot_number; find the slot and get its keymap
    present_keymaps: dict[str, Any] = {}
    for digest, slot_number in present.items():
        for slot in slots:
            if slot.number == slot_number:
                keymap = getattr(slot, "keymap", None)
                if keymap is not None:
                    present_keymaps[digest] = keymap
                break
    state = wavedevice.DeviceWaveState.load(device_state_path(app))
    # The file-import path keeps its cursor in the app (wave_state.json), the
    # library path keeps its own here.  Both allocate the same device
    # waveforms, so plan from the higher cursor and never hand out a block
    # that the other path already assigned.
    app_base = _clamped_app_waveform_base(app)
    if state.next_waveform < app_base:
        state = replace(state, next_waveform=app_base)
    state = _apply_legacy_bases(state, resolved_sets, legacy_bases)
    plan = wavedevice.plan_wave_send(
        resolved_sets,
        occupied=occupied,
        state=state,
        present=present,
        present_keymaps=present_keymaps,
    )
    return plan, present, slots, resolved_sets


def _selected_wave_assets(
    rows: Sequence[Any],
    sets: Sequence[Any],
    row_set_digests: Sequence[str] | None,
    store: Any | None,
    ids: Sequence[int],
) -> tuple[list[Any], list[str], dict[str, tuple[str, int]]]:
    """Reduce linked sets to the waveforms actually referenced by voices.

    A voice names one waveform, not an entire WVALL set. Each waveform keeps
    its complete sample/keymap group, while unrelated waveforms are omitted.
    Subset digests are stable per source-set/waveform pair so a later voice
    using another waveform from the same source cannot alias or overwrite it.

    A non-voice row never selects its linked set: a performance whose voice
    dependency is also in the selection contributes no set and no remap
    (the dependency voice carries the narrowed subset), and an old root
    link on a performance therefore cannot pull in a whole 64-wave set.
    A voice row whose wave reference cannot be parsed keeps the legacy
    full-set selection so record preflight still reports its own error.

    Returns the selected sets, one remap digest per row (``""`` for rows
    contributing no set), and legacy base hints mapping each subset digest
    to ``(original source set digest, waveform position in the original
    set)`` for :func:`plan_for_rows`.
    """
    source_by_digest = {
        str(getattr(wave_set, "set_digest", "")): wave_set for wave_set in sets
    }
    source_digests = _row_source_digests(
        rows, sets, row_set_digests, store, ids
    )
    selected: dict[str, Any] = {}
    remap_digests: list[str] = []
    legacy_bases: dict[str, tuple[str, int]] = {}
    for row, source_digest in zip(rows, source_digests, strict=True):
        wave_set = source_by_digest.get(source_digest)
        if wave_set is None:
            remap_digests.append("")
            continue
        reference = _voice_wave_reference(row)
        if reference is None:
            if str(getattr(row, "kind", "") or "") != dumps.VOICE:
                remap_digests.append("")
                continue
            selected[source_digest] = wave_set
            remap_digests.append(source_digest)
            continue
        if reference.bank != sampleplan.VOICE_WAVE_USER_BANK:
            remap_digests.append("")
            continue
        subset, subset_digest = _waveform_subset(wave_set, source_digest, reference)
        selected.setdefault(subset_digest, subset)
        position = next(
            (
                index
                for index, item in enumerate(getattr(wave_set, "waveforms", ()))
                if int(getattr(item, "number", -1)) == reference.number
            ),
            0,
        )
        legacy_bases[subset_digest] = (source_digest, position)
        remap_digests.append(subset_digest)
    if not selected:
        raise wavedevice.WaveDeviceError(
            "no selected records require linked wave assets"
        )
    return list(selected.values()), remap_digests, legacy_bases


def _row_source_digests(
    rows: Sequence[Any],
    sets: Sequence[Any],
    row_set_digests: Sequence[str] | None,
    store: Any | None,
    ids: Sequence[int],
) -> list[str]:
    if row_set_digests is not None:
        if len(row_set_digests) != len(rows):
            raise wavedevice.WaveDeviceError(
                f"expected one linked set per record ({len(rows)}), "
                f"got {len(row_set_digests)}"
            )
        return [str(value or "") for value in row_set_digests]
    resolver = getattr(store, "set_for_record", None) if store is not None else None
    if callable(resolver):
        return [
            str(getattr(resolver(record_id), "set_digest", "") or "")
            for record_id in ids
        ]
    if len(sets) == 1:
        digest = str(getattr(sets[0], "set_digest", "") or "")
        return [digest] * len(rows)
    return [""] * len(rows)


def _voice_wave_reference(row: Any) -> sampleplan.VoiceWave | None:
    """Return a voice's wave reference; None preserves composite/invalid paths."""
    if str(getattr(row, "kind", "") or "") != dumps.VOICE:
        return None
    try:
        return sampleplan.parse_voice_wave(bytes(row.record))
    except (AttributeError, TypeError, sampleplan.SamplePlanError):
        # Record preflight remains responsible for malformed payload errors.
        return None


def _waveform_subset(
    wave_set: Any, source_digest: str, reference: sampleplan.VoiceWave
) -> tuple[Any, str]:
    """Build a stable one-wave asset set, retaining all samples in its map."""
    waveform = next(
        (
            item
            for item in getattr(wave_set, "waveforms", ())
            if int(getattr(item, "number", -1)) == reference.number
        ),
        None,
    )
    if waveform is None:
        raise wavedevice.WaveDeviceError(
            f"linked set {source_digest[:8]} has no waveform "
            f"{reference.number:02d}"
        )
    waveform_samples = set(getattr(waveform, "samples", ()))
    samples = tuple(
        sample
        for sample in getattr(wave_set, "samples", ())
        if getattr(sample, "number", None) in waveform_samples
    )
    found_numbers = {getattr(sample, "number", None) for sample in samples}
    missing = sorted(waveform_samples - found_numbers)
    if missing:
        raise wavedevice.WaveDeviceError(
            f"waveform {reference.number:02d} is missing linked sample "
            f"data for {', '.join(map(str, missing))}"
        )
    subset_digest = "wave-" + hashlib.sha256(
        f"{source_digest}\0{reference.number}".encode()
    ).hexdigest()
    keymaps = getattr(wave_set, "keymaps", {}) or {}
    subset_values = {
        "set_digest": subset_digest,
        "samples": samples,
        "keymaps": {
            number: value
            for number, value in keymaps.items()
            if number in waveform_samples
        },
        "waveforms": (waveform,),
    }
    if is_dataclass(wave_set):
        subset = replace(wave_set, **subset_values)
    else:
        subset = copy.copy(wave_set)
        for name, value in subset_values.items():
            setattr(subset, name, value)
    return subset, subset_digest


def _target_wave_for_source(
    plan: wavedevice.PlannedWaveSend,
    source_wave: int,
    set_digest: str | None = None,
) -> int:
    remaps = plan.remaps if set_digest is None else plan.remap_for_set(set_digest)
    return int(remaps.get(source_wave, source_wave))


def _sample_digest_for_entry(entry: wavedevice.PlannedWaveSample) -> str:
    """The full PCM digest used by the planner, or a stored digest fallback.

    The planner hashes the sample's PCM (``to_sds``), never the manifest
    digest, so the send list must use the same hash or an already-present
    sample can be mistaken for a missing one.
    """
    sample = entry.sample
    if hasattr(sample, "to_sds"):
        return waveassets.sample_digest(sample.to_sds())
    digest = getattr(sample, "digest", "")
    return digest if isinstance(digest, str) else ""


def synthetic_plan(
    plan: wavedevice.PlannedWaveSend,
    present: dict[str, int],
    slots: list[sampleplan.SampleSlot],
) -> tuple[sampleplan.SamplePlan, dict[int, sds.SdsSample], dict[int, bytes], int]:
    """Build a sampleexec-compatible plan from a wavedevice plan.

    Missing samples (by full PCM hash) are sent; keymaps are always written.
    """
    del slots  # capacity is checked by the caller from the real inventory
    present_digests = set(present)
    present_slots = set(present.values())
    missing: list[wavedevice.PlannedWaveSample] = []
    for entry in plan.samples:
        if entry.target_slot in present_slots:
            # The planner assigns target slots after confirming compatible
            # digest/keymap, so the entry can be reused (skipped).  As a defensive
            # guard, verify the digest matches; if it does not, something went
            # wrong in planning and we refuse to overwrite an existing slot.
            if _sample_digest_for_entry(entry) not in present_digests:
                raise wavedevice.WaveDeviceError(
                    f"planned sample slot {entry.target_slot} is already occupied; "
                    "refusing to overwrite an existing sample"
                )
            continue
        missing.append(entry)
    sample_sends = [
        sampleplan.PlannedSampleSend(
            source_number=entry.target_slot,
            target_slot=entry.target_slot,
            waveform_number=_target_wave_for_source(
                plan, entry.source_waves[0] if entry.source_waves else 0
            ),
        )
        for entry in missing
    ]
    samples = {
        entry.target_slot: sds.SdsSample(
            header=replace(entry.sample.to_sds().header, number=entry.target_slot),
            words=entry.sample.to_sds().words,
        )
        for entry in missing
    }
    keymap_sends = [
        sampleplan.PlannedSampleSend(
            source_number=target_slot,
            target_slot=target_slot,
            waveform_number=0,
        )
        for target_slot, _payload in plan.keymaps
    ]
    keymaps = {target_slot: bytes(payload) for target_slot, payload in plan.keymaps}
    planned = sampleplan.SamplePlan(
        samples=tuple(sample_sends),
        keymaps=tuple(keymap_sends),
        remaps=tuple(plan.remaps.items()),
        policy="append",
    )
    reused = len(plan.samples) - len(missing)
    return planned, samples, keymaps, reused


def _validate_panel_rows(  # noqa: C901
    sets: Sequence[Any], plan: wavedevice.PlannedWaveSend
) -> list[tuple[int, str, int, int]]:
    """Validate and build panel-assignment rows.

    Ensures each waveform's target slots are contiguous and in source order,
    the range length matches the sample count, and ranges across waveforms
    follow the unit's automatic cursor exactly.

    - If ANY planned entry matched by a waveform has ``reused=True``, refuse
      automatic assignment (the unit never drives an absolute From for reused
      slots).
    - For all-fresh plans, the first row may start at any slot (that is the
      next free slot), and every later row must start at ``previous_to + 1``.
      A gap, overlap, or duplicate/shared single slot must refuse.

    Raises WaveDeviceError with a message telling the operator to assign
    manually if validation fails.
    """
    # First pass: check for any reused entries across all waveforms in the plan
    for wave_set in sets:
        for waveform in wave_set.waveforms:
            matched_entries = [
                entry
                for entry in plan.samples
                if (wave_set.set_digest, waveform.number) in entry.source_wave_sets
                or (
                    not entry.source_wave_sets and waveform.number in entry.source_waves
                )
            ]
            if any(entry.reused for entry in matched_entries):
                raise wavedevice.WaveDeviceError(
                    f"waveform {waveform.name} references a reused device slot; "
                    "From cannot be guaranteed; assign the panel manually"
                )

    rows: list[tuple[int, str, int, int]] = []
    previous_to = -1
    for wave_set in sets:
        for waveform in wave_set.waveforms:
            target_wave = _target_wave_for_source(
                plan, waveform.number, wave_set.set_digest
            )
            target_slots = [
                entry.target_slot
                for entry in plan.samples
                if (wave_set.set_digest, waveform.number) in entry.source_wave_sets
                or (
                    not entry.source_wave_sets and waveform.number in entry.source_waves
                )
            ]
            if not target_slots:
                continue

            # Validate contiguous ascending slots matching source order
            expected_count = len(waveform.samples)
            if len(target_slots) != expected_count:
                raise wavedevice.WaveDeviceError(
                    f"waveform {waveform.name} (target {target_wave}) has "
                    f"{len(target_slots)} target slots but {expected_count} samples; "
                    "cannot program panel range automatically"
                )
            # Check contiguous: max - min + 1 == count
            min_slot = min(target_slots)
            max_slot = max(target_slots)
            if max_slot - min_slot + 1 != expected_count:
                raise wavedevice.WaveDeviceError(
                    f"waveform {waveform.name} (target {target_wave}) target slots "
                    f"{target_slots} are not contiguous; "
                    "cannot program panel range automatically"
                )
            # Check slot order matches source order (ascending)
            if target_slots != sorted(target_slots):
                raise wavedevice.WaveDeviceError(
                    f"waveform {waveform.name} (target {target_wave}) target slots "
                    f"{target_slots} are not in ascending order; "
                    "cannot program panel range automatically"
                )

            from_slot = min_slot
            to_slot = max_slot

            # Validate range length matches sample count (extra = samples - 1)
            if to_slot - from_slot != expected_count - 1:
                raise wavedevice.WaveDeviceError(
                    f"waveform {waveform.name} (target {target_wave}) range "
                    f"{from_slot}-{to_slot} length {to_slot - from_slot + 1} "
                    f"does not match sample count {expected_count}; "
                    "cannot program panel range automatically"
                )

            # Across waveforms: ascending non-overlapping ranges following
            # the unit's automatic cursor exactly.
            # First waveform may start at any slot (the next free slot).
            # Every subsequent waveform must start exactly at previous_to + 1.
            # Shared single slots (from_slot == to_slot == previous_to) are NOT
            # allowed for all-fresh plans because the unit's cursor advances.
            if previous_to >= 0 and from_slot != previous_to + 1:
                raise wavedevice.WaveDeviceError(
                    f"waveform {waveform.name} (target {target_wave}) range "
                    f"{from_slot}-{to_slot} does not start at the next free slot "
                    f"{previous_to + 1}; ranges must be contiguous with no gaps; "
                    "assign the panel manually"
                )

            rows.append((target_wave, waveform.name, from_slot, to_slot))
            previous_to = to_slot

    rows.sort(key=lambda row: row[0])
    return rows


def panel_rows(
    sets: Sequence[Any], plan: wavedevice.PlannedWaveSend
) -> tuple[tuple[int, str, int, int], ...]:
    """Panel-assignment rows (target wave, name, from slot, to slot).

    From/To are recomputed from *target* slots so the operator programs the
    slot range that actually holds the sample on the device.

    Validates that each waveform's target slots are contiguous ascending and
    the range length equals the sample count. Also validates that ranges
    across waveforms are ascending and non-overlapping. Raises
    WaveDeviceError with a message telling the operator to assign manually
    if validation fails.
    """
    validated = _validate_panel_rows(sets, plan)
    return tuple(validated)


def panel_steps(
    rows: list[tuple[int, str, int, int]],
) -> list[tuple[int, tuple[str, ...]]]:
    """Build proven panel-assignment switch sequences from validated target rows.

    Each row is ``(target_wave, name, from_slot, to_slot)`` where the ranges
    have been validated by ``panel_rows`` to be contiguous, ascending, and
    non-overlapping, with ``to_slot - from_slot == sample_count - 1``.

    The operator starts on ``W00 Assign (first block)``; each row's sequence
    advances by ``target_wave - previous_target`` presses of ``plus`` before
    assigning, so reused and newly allocated blocks that are not contiguous
    still land on the right waveform.  The extra taps are
    ``to_slot - from_slot`` (which equals ``sample_count - 1`` for valid rows).

    Raises WaveDeviceError if any row has ``from_slot > to_slot`` (inverted
    range) or if target waveforms are not in ascending order.
    """
    result: list[tuple[int, tuple[str, ...]]] = []
    previous = 0
    for target_wave, _name, from_slot, to_slot in rows:
        gap = int(target_wave) - previous
        if gap < 0:
            raise wavedevice.WaveDeviceError(
                f"panel rows are not in waveform order: {target_wave} after {previous}"
            )
        if from_slot > to_slot:
            raise wavedevice.WaveDeviceError(
                f"panel row for waveform {target_wave} has inverted range "
                f"{from_slot}-{to_slot}; from_slot must be <= to_slot"
            )
        extra = to_slot - from_slot
        steps = list(panelseq.assignment_steps(extra, advance=False))
        if gap:
            # ``assignment_steps(advance=False)`` opens with a fixed
            # ``exit, exit, exit, enter`` prefix and then edits the current
            # waveform.  The advance taps belong directly after that first
            # ``enter``, exactly where the single ``plus`` sits when
            # ``advance=True``.
            insert_at = steps.index("enter") + 1
            steps[insert_at:insert_at] = ["plus"] * gap
        result.append((target_wave, tuple(steps)))
        previous = int(target_wave)
    return result


def remapped_payloads(
    rows: list[Any],
    remaps: Mapping[int, int] | Sequence[Mapping[int, int]],
) -> dict[int, bytes]:
    """Remapped voice payloads for rows whose waveform reference changed.

    Keys are the row's positional index in ``rows``.  Position is the only
    key that is unambiguous when a selection mixes database rows (with an
    ``id``) and hand-off rows such as ``SourceRow`` (without one); the writer
    looks payloads up by the same position.

    ``remaps`` is either one mapping applied to every row (the legacy,
    single-set form) or a sequence parallel to ``rows`` with each row's own
    set mapping.  The latter keeps equal source wave numbers from different
    sets apart.
    """
    if isinstance(remaps, Mapping):
        row_remaps: Sequence[Mapping[int, int]] = [remaps] * len(rows)
    else:
        row_remaps = remaps
        if len(row_remaps) != len(rows):
            raise ValueError(
                f"expected one remap per row ({len(rows)}), got {len(row_remaps)}"
            )
    payloads: dict[int, bytes] = {}
    for index, row in enumerate(rows):
        if str(getattr(row, "kind", "")) != dumps.VOICE:
            continue
        original = bytes(getattr(row, "record", b""))
        remapped = wavedevice.remap_voice_payload(original, row_remaps[index])
        if remapped != original:
            payloads[index] = remapped
    return payloads


def _remaps_for_rows(  # noqa: PLR0913, PLR0917
    store: Any | None,
    plan: wavedevice.PlannedWaveSend,
    ids: Sequence[int],
    row_count: int,
    sets: Sequence[Any] | None = None,
    row_set_digests: Sequence[str] | None = None,
) -> dict[int, int] | list[dict[int, int]]:
    """Per-row waveform remaps, resolved through each row's linked set.

    A plan without per-set maps keeps the legacy global mapping.  Otherwise
    every row uses the map of the set linked to its record, so equal source
    wave numbers in different sets cannot overwrite each other, and an
    unlinked row gets no remap at all -- never another set's map.

    If ``sets`` is provided (pre-resolved), it is used to build a set_digest
    -> remap mapping instead of querying the store.  ``row_set_digests`` is
    the authoritative per-row set link when the store connection is no longer
    available (the TUI resolves it on the UI thread).
    """
    if not plan.remaps_by_set:
        return plan.remaps
    if row_set_digests is not None:
        if len(row_set_digests) != row_count:
            raise ValueError(
                f"expected one set digest per row ({row_count}), "
                f"got {len(row_set_digests)}"
            )
        return [plan.remap_for_set(digest) for digest in row_set_digests]
    # Build a set_digest -> remap mapping from pre-resolved sets if available
    if sets is not None:
        set_digest_to_remap = {
            wave_set.set_digest: plan.remap_for_set(wave_set.set_digest)
            for wave_set in sets
        }
        # We still need to know which set each row belongs to.
        # If store is available, use it. Otherwise, we can't link records to
        # sets, so no row gets a remap (an unlinked row never inherits one).
        resolver = getattr(store, "set_for_record", None) if store is not None else None
        if not callable(resolver):
            return [{} for _ in range(row_count)]
        from_sets: list[dict[int, int]] = []
        for index in range(row_count):
            record_id = ids[index] if index < len(ids) else None
            wave_set = resolver(record_id) if record_id is not None else None
            set_digest = getattr(wave_set, "set_digest", "") if wave_set else ""
            from_sets.append(set_digest_to_remap.get(set_digest, {}))
        return from_sets
    # No pre-resolved sets: use the store directly.
    resolver = getattr(store, "set_for_record", None)
    if not callable(resolver):
        return [{} for _ in range(row_count)]
    per_row: list[dict[int, int]] = []
    for index in range(row_count):
        record_id = ids[index] if index < len(ids) else None
        wave_set = resolver(record_id) if record_id is not None else None
        set_digest = getattr(wave_set, "set_digest", "") if wave_set else ""
        per_row.append(plan.remap_for_set(set_digest))
    return per_row


def _writer_supports_prepared(writer: Callable[..., Any]) -> bool:
    """True when ``writer`` accepts a ``prepared=`` plan (the real writer)."""
    try:
        parameters = inspect.signature(writer).parameters
    except (TypeError, ValueError):
        return False
    return "prepared" in parameters


def _writer_supports_cancel(writer: Callable[..., Any]) -> bool:
    """True when ``writer`` accepts ``cancel=`` (explicitly or via ``**kw``).

    Narrow test doubles that spell only ``payloads=`` get exactly that;
    the real ``_write_rows`` gets the caller's cancel so its record loop
    can stop between records.
    """
    try:
        parameters = inspect.signature(writer).parameters
    except (TypeError, ValueError):
        return False
    if "cancel" in parameters:
        return True
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )


def _record_preflight(
    app: Any,
    rows: list[Any],
    payloads: dict[int, bytes],
    *,
    safety_backup: Any = None,
) -> dict[str, Any] | None:
    """Validate the record writes and take their one safety backup.

    Runs the record writer's own planning half (payload width/kind/format,
    planned slot inside the bank, no slot used twice) and then a single
    targeted backup with ``backup_complete_targets``, so a destination
    slot that cannot be read refuses the whole send.  Returns the plan
    plus the backup for ``_write_rows(prepared=...)`` to write through,
    or ``None`` when the installed writer has no ``prepared`` support
    (a test double replacing the whole writer); that path keeps its
    previous behaviour.  Any refusal raises ``WaveDeviceError`` before
    a single sample or record byte is sent.
    """
    from tg500ed.screens import library_send as _library_send

    if not _writer_supports_prepared(_library_send._write_rows):
        return None
    planner = getattr(_library_send, "_plan_write_rows", None)
    if planner is None:
        return None
    try:
        prepared = planner(app, rows, payloads=payloads)
    except ValueError as exc:
        raise wavedevice.WaveDeviceError(str(exc)) from exc
    if safety_backup is None:
        # No backup was supplied by the caller (the reviewed import hands
        # in its fresh preflight backup): take the one targeted backup of
        # exactly the slots about to change, as before.
        try:
            safety_backup = backup.backup_complete_targets(
                app.device,
                safety.new_safety_dir("pre-library-send-"),
                prepared["targets"],
            )
        except Exception as exc:
            raise wavedevice.WaveDeviceError(
                f"safety backup failed; nothing sent: {exc}"
            ) from exc
    return {**prepared, "safety_backup": safety_backup}


def send_selection(  # noqa: C901, PLR0913, PLR0915
    app: Any,
    store: Any | None,
    rows: list[Any],
    *,
    verify: str = "full",
    cancel: Callable[[], bool] | None = None,
    on_status: Callable[[str], None] | None = None,
    ids: list[int] | None = None,
    sets: Sequence[Any] | None = None,
    row_set_digests: Sequence[str] | None = None,
    safety_backup: Any = None,
) -> LibraryWaveResult:
    """Send missing samples/keymaps and write remapped records for ``rows``.

    The device manifest is committed only after the record write succeeds.

    Optional callbacks:
    - ``cancel`` is called between phases, after the safety backup, before
      the sample executor and between records; if it returns truthy the
      operation aborts with ``WaveDeviceError("cancelled")`` (or a failed
      execution naming the cancellation) and no manifest is committed.
      Writes already sent keep their undo inverses.
    - ``on_status(text)`` is called at phase boundaries with a human-readable
      status string.
    - ``ids`` are pre-resolved library record IDs; when omitted they are
      resolved via ``resolve_record_ids``.
    - ``sets`` are pre-resolved wave asset sets; when provided, ``store`` is
      not used for reading and may be ``None``.
    """

    def _check_cancel() -> None:
        if cancel is not None and cancel():
            raise wavedevice.WaveDeviceError("cancelled")

    def _status(text: str) -> None:
        if on_status is not None:
            on_status(text)

    try:
        app._changed_record_error = ""
    except Exception:
        pass
    # Before any device traffic at all: a Stop pressed before the send
    # starts must not even inventory the unit.
    _check_cancel()
    _status("reading the device inventory ...")
    resolved_ids = ids if ids is not None else resolve_record_ids(app, rows)
    if sets is None:
        if store is None:
            raise ValueError("plan_for_rows requires either store or pre-resolved sets")
        source_sets = list(store.sets_for_records(resolved_ids))
    else:
        source_sets = list(sets)
    sets, row_set_digests, legacy_bases = _selected_wave_assets(
        rows, source_sets, row_set_digests, store, resolved_ids
    )
    plan, present, slots, resolved_sets = plan_for_rows(
        app, store, rows, ids=resolved_ids, sets=sets, legacy_bases=legacy_bases
    )
    _check_cancel()

    _status("hashing device samples ...")
    synthetic, samples, keymaps, reused = synthetic_plan(plan, present, slots)
    _check_cancel()

    timeout = float(getattr(app, "_import_timeout", 2.0) or 2.0)

    if plan.samples:
        fit = sampleexec.sample_ram_error(slots, synthetic, samples)
        if fit:
            raise wavedevice.WaveDeviceError(fit)

    payloads = remapped_payloads(
        rows,
        _remaps_for_rows(
            store,
            plan,
            resolved_ids,
            len(rows),
            resolved_sets,
            row_set_digests,
        ),
    )

    prepared: dict[str, Any] | None = None

    def record_writer(_plan: object) -> None:
        from tg500ed.screens import library_send as _library_send

        # Last boundary before stored-record writes: a cancel that landed
        # during the sample/verify phases still stops the records here,
        # even when the executor itself took no notice.
        _check_cancel()
        writer = _library_send._write_rows
        writer_kwargs: dict[str, Any] = {}
        if _writer_supports_cancel(writer):
            writer_kwargs["cancel"] = cancel
        if prepared is not None and _writer_supports_prepared(writer):
            writer(app, rows, payloads=payloads, prepared=prepared, **writer_kwargs)
        else:
            writer(app, rows, payloads=payloads, **writer_kwargs)

    # Preflight: validate every record write and take its one targeted
    # safety backup before the first sample/keymap byte is sent, so a bad
    # record or an unreadable destination refuses with nothing sent
    # instead of failing after sample RAM has changed.  The records are
    # still written at the same point in sample execution, through the
    # shared plan above.
    _check_cancel()
    _status("checking records and taking a safety backup ...")
    prepared = _record_preflight(app, rows, payloads, safety_backup=safety_backup)
    # After the safety backup, before the first sample/keymap mutation.
    # The executor checks again before each sample/keymap send, and
    # ``record_writer``/``_write_rows`` check between records, so a Stop
    # now sent nothing and a Stop mid-send only stops at the next unit
    # of work, with the writes already sent kept undoable.
    _check_cancel()

    execution: sampleexec.ExecutionResult | None = None
    if samples or keymaps:
        _status(f"sending {len(samples)} sample(s) ...")
        backup_dir = safety.new_safety_dir("pre-library-waves-")
        adapter = sampleexec.BridgeSampleExecutor(
            app.device,
            channel=int(app.channel),
            timeout=timeout,
            gap=0.05,
            sample_verify=verify,
            take_backup=False,
            cancel=cancel,
        )
        # Before the executor's backup/sample phases mutate anything.
        _check_cancel()
        execution = sampleexec.execute_sample_import(
            synthetic,
            device=adapter,
            backup_dir=backup_dir,
            samples=samples,
            keymaps=keymaps,
            record_plan=object(),
            record_writer=record_writer,
            panel_assignment_confirmed=False,
        )
        if execution.failed:
            raise wavedevice.WaveDeviceError(execution.summary)
    else:
        _status("writing records ...")
        record_writer(object())

    # Every sample and record is written (a cancelled partial run raised
    # above, before this point); record the assignment even if the
    # operator pressed cancel during these final steps, so the next
    # send can reuse it.  No manifest commit happens for a partial run.
    _status("updating the device manifest ...")
    state = wavedevice.DeviceWaveState.load(device_state_path(app))
    committed = wavedevice.commit_wave_state(state, plan)
    # Keep the import cursor in step with the committed device cursor.
    _share_waveform_cursor(app, committed.next_waveform)
    panel: tuple[tuple[int, str, int, int], ...] = ()
    panel_warning = ""
    try:
        panel = panel_rows(resolved_sets, plan)
    except wavedevice.WaveDeviceError as exc:
        # Records and samples are already written; an unprogrammable panel
        # range only means the operator must assign it by hand.
        panel_warning = str(exc)
    return LibraryWaveResult(
        plan=plan,
        execution=execution,
        remaps=dict(plan.remaps),
        panel=panel,
        sent_samples=len(samples),
        reused_samples=reused,
        panel_warning=panel_warning,
        changed_error=str(getattr(app, "_changed_record_error", "") or ""),
    )
