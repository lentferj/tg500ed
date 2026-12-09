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

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from tg500 import (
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


def plan_for_rows(
    app: Any, store: Any, rows: list[Any], *, ids: list[int] | None = None
) -> tuple[
    wavedevice.PlannedWaveSend,
    dict[str, int],
    list[sampleplan.SampleSlot],
    list[waveassets.StoredWaveSet],
]:
    """Plan sample/keymap/remap work for library rows with linked assets."""
    if ids is None:
        ids = resolve_record_ids(app, rows)
    sets = store.sets_for_records(ids)
    if not sets:
        raise wavedevice.WaveDeviceError("no linked wave assets")
    device = app.device
    timeout = float(getattr(app, "_import_timeout", 2.0) or 2.0)
    slots = sampleplan.inventory(device, timeout=timeout, channel=int(app.channel))
    occupied = {slot.number for slot in slots if slot.occupied}
    client = sds.SdsClient(device.transport, channel=int(app.channel), timeout=timeout)
    present = wavedevice.target_sample_digests(client, slots)
    state = wavedevice.DeviceWaveState.load(device_state_path(app))
    plan = wavedevice.plan_wave_send(
        sets, occupied=occupied, state=state, present=present
    )
    return plan, present, slots, sets


def _target_wave_for_source(plan: wavedevice.PlannedWaveSend, source_wave: int) -> int:
    return int(plan.remaps.get(source_wave, source_wave))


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
        if _sample_digest_for_entry(entry) in present_digests:
            continue
        if entry.target_slot in present_slots:
            raise wavedevice.WaveDeviceError(
                f"planned sample slot {entry.target_slot} is already occupied; "
                "refusing to overwrite an existing sample"
            )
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


def panel_rows(
    sets: list[waveassets.StoredWaveSet], plan: wavedevice.PlannedWaveSend
) -> tuple[tuple[int, str, int, int], ...]:
    """Panel-assignment rows (target wave, name, from slot, to slot).

    From/To are recomputed from *target* slots so the operator programs the
    slot range that actually holds the sample on the device.
    """
    rows: list[tuple[int, str, int, int]] = []
    for wave_set in sets:
        for waveform in wave_set.waveforms:
            target_wave = _target_wave_for_source(plan, waveform.number)
            target_slots = [
                entry.target_slot
                for entry in plan.samples
                if waveform.number in entry.source_waves
            ]
            if not target_slots:
                continue
            rows.append(
                (target_wave, waveform.name, min(target_slots), max(target_slots))
            )
    rows.sort(key=lambda row: row[0])
    return tuple(rows)


def panel_steps(
    rows: list[tuple[int, str, int, int]],
) -> list[tuple[int, tuple[str, ...]]]:
    """Build proven panel-assignment switch sequences from target rows.

    Each row is ``(target_wave, name, from_slot, to_slot)``.  The operator
    starts on ``W00 Assign (first block)``; each row's sequence advances by
    ``target_wave - previous_target`` presses of ``plus`` before assigning, so
    reused and newly allocated blocks that are not contiguous still land on
    the right waveform.  The extra taps are ``to_slot - from_slot``.
    """
    result: list[tuple[int, tuple[str, ...]]] = []
    previous = 0
    for target_wave, _name, from_slot, to_slot in rows:
        gap = int(target_wave) - previous
        if gap < 0:
            raise wavedevice.WaveDeviceError(
                f"panel rows are not in waveform order: {target_wave} after {previous}"
            )
        extra = max(0, to_slot - from_slot)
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


def remapped_payloads(rows: list[Any], remaps: dict[int, int]) -> dict[int, bytes]:
    """Remapped voice payloads for rows whose waveform reference changed.

    Keys are the row's positional index in ``rows``.  Position is the only
    key that is unambiguous when a selection mixes database rows (with an
    ``id``) and hand-off rows such as ``SourceRow`` (without one); the writer
    looks payloads up by the same position.
    """
    payloads: dict[int, bytes] = {}
    for index, row in enumerate(rows):
        if str(getattr(row, "kind", "")) != dumps.VOICE:
            continue
        original = bytes(getattr(row, "record", b""))
        remapped = wavedevice.remap_voice_payload(original, remaps)
        if remapped != original:
            payloads[index] = remapped
    return payloads


def send_selection(  # noqa: PLR0913
    app: Any,
    store: Any,
    rows: list[Any],
    *,
    verify: str = "full",
    cancel: Callable[[], bool] | None = None,
    on_status: Callable[[str], None] | None = None,
    ids: list[int] | None = None,
) -> LibraryWaveResult:
    """Send missing samples/keymaps and write remapped records for ``rows``.

    The device manifest is committed only after the record write succeeds.

    Optional callbacks:
    - ``cancel`` is called between phases; if it returns truthy the operation
      aborts with ``WaveDeviceError("cancelled")``.
    - ``on_status(text)`` is called at phase boundaries with a human-readable
      status string.
    - ``ids`` are pre-resolved library record IDs; when omitted they are
      resolved via ``resolve_record_ids``.
    """

    def _check_cancel() -> None:
        if cancel is not None and cancel():
            raise wavedevice.WaveDeviceError("cancelled")

    def _status(text: str) -> None:
        if on_status is not None:
            on_status(text)

    _status("reading the device inventory ...")
    plan, present, slots, sets = plan_for_rows(app, store, rows, ids=ids)
    _check_cancel()

    _status("hashing device samples ...")
    synthetic, samples, keymaps, reused = synthetic_plan(plan, present, slots)
    _check_cancel()

    timeout = float(getattr(app, "_import_timeout", 2.0) or 2.0)

    if plan.samples:
        fit = sampleexec.sample_ram_error(slots, synthetic, samples)
        if fit:
            raise wavedevice.WaveDeviceError(fit)

    payloads = remapped_payloads(rows, plan.remaps)

    def record_writer(_plan: object) -> None:
        from tg500ed.screens import library_send as _library_send

        _library_send._write_rows(app, rows, payloads=payloads)

    execution: sampleexec.ExecutionResult | None = None
    if samples or keymaps:
        _status(f"sending {len(samples)} sample(s) ...")
        _check_cancel()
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
        _check_cancel()
        record_writer(object())

    # The records are written; record the assignment even if the operator
    # pressed cancel during the final steps, so the next send can reuse it.
    _status("updating the device manifest ...")
    state = wavedevice.DeviceWaveState.load(device_state_path(app))
    wavedevice.commit_wave_state(state, plan)
    return LibraryWaveResult(
        plan=plan,
        execution=execution,
        remaps=dict(plan.remaps),
        panel=panel_rows(sets, plan),
        sent_samples=len(samples),
        reused_samples=reused,
    )
