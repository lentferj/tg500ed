# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

"""The two-phase sample/record executor.

The sample import runs in two phases: samples first (a backup, the sample
sends, the keymap writes and a verification), then the records.  This module
models the outcome of those phases: one :class:`PhaseResult` per step and an
:class:`ExecutionResult` that collects them, plus :func:`execute_sample_import`,
which drives a device adapter through the whole sequence.

The executor itself never sleeps, opens MIDI or assigns waveforms to keys:
panel assignment stays a separate, manual step, so
``panel_assignment_required`` is true unless the caller says a panel step
already confirmed it.  It never runs a Wave Initialize.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol, cast

from tg500 import messages, sampleconvert, sampleplan, sds, wvall

__all__ = [
    "PHASE_BACKUP",
    "PHASE_KEYMAPS",
    "PHASE_RECORDS",
    "PHASE_SAMPLES",
    "PHASE_VERIFY",
    "SAMPLE_RAM_BYTES",
    "STATUS_FAILED",
    "STATUS_OK",
    "STATUS_SKIPPED",
    "BridgeSampleExecutor",
    "ExecutionResult",
    "ExecutorDevice",
    "PhaseResult",
    "SampleExecError",
    "execute_sample_import",
    "keymaps_for_plan",
    "retarget_samples",
    "sample_ram_error",
    "samples_from_image",
]

#: The phase that backs up the target before anything is written.
PHASE_BACKUP: str = "backup"

#: The phase that sends the source samples.
PHASE_SAMPLES: str = "samples"

#: The phase that writes the ``0040SA`` keymaps.
PHASE_KEYMAPS: str = "keymaps"

#: The phase that verifies the target after the sample writes.
PHASE_VERIFY: str = "verify"

#: The phase that writes the voice and performance records.
PHASE_RECORDS: str = "records"

#: The TG500's maximum user wave memory with two SYEMB06 boards.
SAMPLE_RAM_BYTES: int = 1024 * 1024

#: The phase finished successfully.
STATUS_OK: str = "ok"

#: The phase failed.
STATUS_FAILED: str = "failed"

#: The phase was deliberately not run.
STATUS_SKIPPED: str = "skipped"


class SampleExecError(ValueError):
    """The executor input or the execution result is refused as incorrect."""


@dataclass(frozen=True)
class PhaseResult:
    """The outcome of one executor phase."""

    phase: str
    status: str
    detail: str = ""
    error: str = ""
    count: int = 0

    @property
    def ok(self) -> bool:
        """True when the phase finished successfully."""
        return self.status == STATUS_OK

    @property
    def failed(self) -> bool:
        """True when the phase failed."""
        return self.status == STATUS_FAILED

    @property
    def skipped(self) -> bool:
        """True when the phase was deliberately not run."""
        return self.status == STATUS_SKIPPED


@dataclass(frozen=True)
class ExecutionResult:
    """The outcomes of every executor phase, plus the run's side effects."""

    phases: tuple[PhaseResult, ...] = ()
    backup_dir: str = ""
    record_written: bool = False
    samples_sent: int = 0
    samples_remain: bool = False
    restored: bool = False
    panel_assignment_required: bool = True

    @property
    def ok(self) -> bool:
        """True only when at least one phase ran and none of them failed."""
        return bool(self.phases) and not any(phase.failed for phase in self.phases)

    @property
    def failed(self) -> bool:
        """True when any phase failed."""
        return any(phase.failed for phase in self.phases)

    def phase(self, name: str) -> PhaseResult | None:
        """Return the first phase named ``name``, or ``None``."""
        for phase in self.phases:
            if phase.phase == name:
                return phase
        return None

    @property
    def summary(self) -> str:
        """A one-line outcome: ``ok``, the first failure, or ``no phases``."""
        if self.ok:
            return "ok"
        if not self.phases:
            return "no phases"
        for phase in self.phases:
            if phase.failed:
                return f"{phase.phase}: {phase.error or phase.detail or 'failed'}"
        return "no phases"


class ExecutorDevice(Protocol):
    """The device operations :func:`execute_sample_import` needs.

    Any object with these methods works, so a plain fake class needs no
    inheritance.  The executor itself never sleeps, opens MIDI or speaks to
    hardware: the adapter owns all of that.
    """

    def backup_samples(self, destination: Path) -> None:
        """Back the target up into ``destination``; the adapter owns it."""
        ...

    def send_sample(self, sample: sds.SdsSample) -> None:
        """Send one SDS sample to its target slot."""
        ...

    def send_keymap(self, number: int, payload: bytes) -> None:
        """Write the ``0040SA`` keymap ``payload`` for sample ``number``."""
        ...

    def verify_samples(self, samples: Sequence[sds.SdsSample]) -> Sequence[str]:
        """Return human-readable failures; empty means verified."""
        ...

    def verify_keymaps(self, items: Sequence[tuple[int, bytes]]) -> Sequence[str]:
        """Return human-readable failures; empty means verified."""
        ...


def _skipped_phases(*names: str) -> list[PhaseResult]:
    """Build one skipped phase per name, in order."""
    return [PhaseResult(name, STATUS_SKIPPED) for name in names]


def _attempt_restore(restore: Callable[[Path], None] | None, backup: Path) -> bool:
    """Run ``restore(backup)``; report success only if it returned cleanly."""
    if restore is None:
        return False
    try:
        restore(backup)
    except Exception:
        return False
    return True


def _validate_executor_input(
    plan: sampleplan.SamplePlan,
    samples: Mapping[int, sds.SdsSample] | None,
    keymaps: Mapping[int, bytes] | None,
    record_plan: Any | None,
    record_writer: Callable[[Any], None] | None,
) -> None:
    """Refuse an execution plan before any device call is made."""
    if plan.policy == "strict" and (plan.samples or plan.keymaps):
        raise SampleExecError("strict policy never writes wave memory")
    if record_plan is not None and record_writer is None:
        raise SampleExecError("a record plan needs a record writer")
    sample_map = samples or {}
    keymap_map = keymaps or {}
    for entry in plan.samples:
        if entry.source_number not in sample_map:
            raise SampleExecError(
                f"planned sample {entry.source_number} has no SDS sample"
            )
    for entry in plan.keymaps:
        if entry.source_number not in keymap_map:
            raise SampleExecError(
                f"planned keymap {entry.source_number} has no keymap payload"
            )


def _send_samples(
    device: ExecutorDevice,
    entries: Sequence[Any],
    samples: Mapping[int, sds.SdsSample],
) -> tuple[int, Exception | None]:
    """Send the planned samples in order, counting the ones actually sent."""
    sent = 0
    for entry in entries:
        try:
            device.send_sample(samples[entry.source_number])
        except Exception as exc:
            return sent, exc
        sent += 1
    return sent, None


def _send_keymaps(
    device: ExecutorDevice,
    entries: Sequence[Any],
    keymaps: Mapping[int, bytes],
) -> tuple[int, Exception | None]:
    """Write the planned keymaps in order, counting the ones actually sent."""
    sent = 0
    for entry in entries:
        try:
            device.send_keymap(entry.target_slot, keymaps[entry.source_number])
        except Exception as exc:
            return sent, exc
        sent += 1
    return sent, None


def _verify_batch(
    device: ExecutorDevice,
    samples: Sequence[sds.SdsSample],
    keymaps: Sequence[tuple[int, bytes]],
) -> list[str]:
    """Verify the whole batch and return every human-readable failure."""
    failures = list(device.verify_samples(samples))
    failures.extend(device.verify_keymaps(keymaps))
    return failures


def _samples_by_number(image: wvall.WaveImage) -> dict[int, wvall.Sample]:
    """Index every source sample by its WVALL sample number."""
    return {
        sample.index: sample
        for waveform in image.waveforms
        for sample in waveform.samples
    }


def keymaps_for_plan(
    image: wvall.WaveImage,
    plan: sampleplan.SamplePlan,
    *,
    volume: int = 0,
    loop_mode: int = wvall.LOOP_FORWARD,
    pitch_by_number: Mapping[int, int] | None = None,
) -> dict[int, bytes]:
    """Build the ``0040SA`` keymap payloads a plan's keymap steps need.

    The payload is keyed by the planned *source* number, exactly as
    :func:`execute_sample_import` looks it up.  The sample's own key range,
    original key and pitch come from the WVALL image; ``volume`` and
    ``loop_mode`` match the ``g01-keymap-send`` knobs.  Planning only: no
    frame is sent here.
    """
    by_number = _samples_by_number(image)
    payloads: dict[int, bytes] = {}
    pitch_codes = pitch_by_number or {}
    for entry in plan.keymaps:
        sample = by_number.get(entry.source_number)
        if sample is None:
            raise SampleExecError(
                f"planned keymap {entry.source_number} is not in the source image"
            )
        pitch_code = pitch_codes.get(entry.source_number)
        pitch = (
            wvall.PITCH_NEUTRAL
            if pitch_code is None
            else wvall.pitch_bytes(int(pitch_code))
        )
        payloads[entry.source_number] = wvall.keymap_payload(
            sample, volume=volume, loop_mode=loop_mode, pitch=pitch
        )
    return payloads


def retarget_samples(
    samples: Mapping[int, sds.SdsSample],
    plan: sampleplan.SamplePlan,
) -> dict[int, sds.SdsSample]:
    """Renumber planned SDS samples from their source to their target slot.

    The TG500 appends a received sample to the next free slot rather than
    honouring the header's requested number.  A planned target slot is only
    correct when it is that next free slot, so the dump header must carry the
    target number; the read-back check then probes the slot the sample landed
    in instead of the old source slot.
    """
    retargeted: dict[int, sds.SdsSample] = {}
    for entry in plan.samples:
        sample = samples.get(entry.source_number)
        if sample is None:
            raise SampleExecError(
                f"planned sample {entry.source_number} has no SDS sample"
            )
        if sample.header.number == entry.target_slot:
            retargeted[entry.source_number] = sample
            continue
        retargeted[entry.source_number] = sds.SdsSample(
            header=replace(sample.header, number=entry.target_slot),
            words=sample.words,
        )
    return retargeted


def samples_from_image(
    data: bytes,
    image: wvall.WaveImage,
    plan: sampleplan.SamplePlan,
    *,
    period_ns: int,
) -> dict[int, sds.SdsSample]:
    """Convert a plan's source samples from a WVALL image to target SDS.

    ``period_ns`` is explicit because the WVALL record's rate identity has no
    confirmed SDS period mapping.  Samples outside the verified layout and
    undecodable fields propagate :class:`sampleconvert.SampleConvertError`;
    nothing is guessed.  The returned dump headers carry the planned target
    slots, so the caller can stream them without a second renumbering step.
    """
    converted = {
        entry.source_number: sampleconvert.to_sds_sample(
            data, entry.source_number, period_ns=period_ns
        )
        for entry in plan.samples
    }
    return retarget_samples(converted, plan)


class BridgeSampleExecutor:
    """A real-unit :class:`ExecutorDevice` over a :class:`tg500.bridge.Bridge`.

    The adapter owns the SDS client, the open-loop pacing, the ``0040SA``
    keymap frames and the post-batch dump-back checks.  The executor still owns
    the phase order and the result model.

    ``backup_samples`` writes a ``NO-BACKUP.txt`` marker instead of dumping
    wave RAM: the operator for this run explicitly declined a sample backup
    because the source files already exist.  Set ``take_backup=True`` in a
    future adapter that implements a full manifest backup.
    """

    def __init__(  # noqa: PLR0913 - adapter tuning seams
        self,
        bridge: Any,
        *,
        channel: int = 0,
        timeout: float = 2.0,
        gap: float = 0.05,
        keymap_settle: float = 0.2,
        take_backup: bool = False,
        sample_verify: str = "full",
        cancel: Callable[[], bool] | None = None,
    ) -> None:
        self._bridge = bridge
        self._client = sds.SdsClient(bridge.transport, channel=channel, timeout=timeout)
        self._channel = channel
        self._gap = float(gap)
        self._keymap_settle = float(keymap_settle)
        self._take_backup = bool(take_backup)
        self._cancel = cancel
        if sample_verify not in ("full", "headers", "off"):
            raise SampleExecError(f"unknown sample verification mode {sample_verify!r}")
        self._sample_verify = sample_verify
        try:
            bridge.timeout = float(timeout)
        except Exception:
            pass

    def _check_cancel(self) -> None:
        """Raise when the caller's cancel callback asks to stop between steps."""
        if self._cancel is not None and self._cancel():
            raise SampleExecError("sample phase cancelled")

    def backup_samples(self, destination: Path) -> None:
        path = Path(destination)
        path.mkdir(parents=True, exist_ok=True)
        if self._take_backup:
            raise SampleExecError(
                "full sample backup is not implemented by this adapter; "
                "use tg500cli sample-backup first"
            )
        (path / "NO-BACKUP.txt").write_text(
            "sample backup declined by the operator; source files already exist\n",
            encoding="utf-8",
        )

    def send_sample(self, sample: sds.SdsSample) -> None:
        self._check_cancel()
        self._client.upload_open_loop(sample, gap=self._gap, channel=self._channel)

    def send_keymap(self, number: int, payload: bytes) -> None:
        self._check_cancel()
        frame = messages.bulk_dump(
            self._bridge.device_number, "0040SA", 0, number, payload
        )
        self._bridge.send(frame)
        if self._keymap_settle:
            import time

            time.sleep(self._keymap_settle)

    def verify_samples(self, samples: Sequence[sds.SdsSample]) -> Sequence[str]:
        if self._sample_verify == "off":
            self._check_cancel()
            return []
        failures: list[str] = []
        for sample in samples:
            self._check_cancel()
            number = sample.header.number
            try:
                header = self._client.probe(number)
            except Exception as exc:
                failures.append(f"sample {number:03d}: {exc}")
                continue
            if header is None or header.frames == 0:
                failures.append(f"sample {number:03d}: not dumpable")
                continue
            expected = sample.header
            if (
                header.frames,
                header.bits,
                header.period_ns,
                header.loop_start,
                header.loop_end,
                header.loop_type,
            ) != (
                expected.frames,
                expected.bits,
                expected.period_ns,
                expected.loop_start,
                expected.loop_end,
                expected.loop_type,
            ):
                failures.append(f"sample {number:03d}: header read-back differs")
                continue
            if self._sample_verify == "headers":
                continue
            try:
                got = self._client.download(number, header=header)
            except Exception as exc:
                failures.append(f"sample {number:03d}: {exc}")
                continue
            if not got.matches(sample):
                failures.append(f"sample {number:03d}: read-back differs")
        return failures

    def verify_keymaps(self, items: Sequence[tuple[int, bytes]]) -> Sequence[str]:
        failures: list[str] = []
        for number, payload in items:
            self._check_cancel()
            try:
                frame = self._bridge.read_bulk_frame("0040SA", 0, number)
            except Exception as exc:
                failures.append(f"keymap {number:03d}: {exc}")
                continue
            if len(frame) < 56:
                failures.append(f"keymap {number:03d}: short reply")
                continue
            got = wvall.parse_keymap_payload(frame[32:56])
            want = wvall.parse_keymap_payload(payload)
            if not got.matches(want):
                failures.append(f"keymap {number:03d}: read-back differs")
        return failures


def sample_ram_error(
    occupied_slots: Sequence[Any],
    plan: sampleplan.SamplePlan,
    samples: Mapping[int, sds.SdsSample],
) -> str:
    """Return a sample-RAM overflow message, or ``""`` when the plan fits.

    The TG500 stores 16-bit words, so a sample consumes ``frames * 2`` bytes.
    ``occupied_slots`` is the pre-import inventory; ``samples`` is keyed by
    the plan's source number, exactly as the executor receives it.  An
    occupied slot with no known frame count makes the used memory unknown,
    which is reported instead of counted as zero.
    """
    used = 0
    for index, slot in enumerate(occupied_slots):
        if not getattr(slot, "occupied", False):
            continue
        frames = int(getattr(slot, "frames", 0))
        if frames <= 0:
            number = int(getattr(slot, "number", index))
            return (
                f"sample RAM usage is unknown for sample {number:02d}; "
                "cannot check capacity"
            )
        used += frames * 2
    planned = 0
    for entry in plan.samples:
        sample = samples.get(entry.source_number)
        if sample is None:
            continue
        planned += max(0, int(sample.header.frames)) * 2
    if used + planned <= SAMPLE_RAM_BYTES:
        return ""
    return (
        f"sample RAM would overflow: {used // 1024} KB used + "
        f"{planned // 1024} KB planned exceeds {SAMPLE_RAM_BYTES // 1024} KB; "
        "free samples or run Wave Initialize first"
    )


def execute_sample_import(  # noqa: PLR0913 - the contract fixes this keyword API.
    plan: sampleplan.SamplePlan,
    *,
    device: Any,
    backup_dir: str | Path,
    samples: Mapping[int, sds.SdsSample] | None = None,
    keymaps: Mapping[int, bytes] | None = None,
    record_plan: Any | None = None,
    record_writer: Callable[[Any], None] | None = None,
    restore: Callable[[Path], None] | None = None,
    panel_assignment_confirmed: bool = False,
) -> ExecutionResult:
    """Run the two-phase sample/record import against a fake or real adapter.

    The phases run in order: a backup into ``backup_dir``, the sample sends,
    the keymap writes, one verification of the whole batch, then the records.
    ``samples`` maps a planned source number to its :class:`sds.SdsSample`;
    ``keymaps`` maps a planned source number to its ``0040SA`` payload.  A
    ``strict`` plan that would write wave memory, a record plan without a
    record writer, or an unmatched plan entry is refused with
    :class:`SampleExecError` before any device call.

    ``device`` only needs the :class:`ExecutorDevice` methods:
    ``backup_samples(destination)``, ``send_sample(sample)``,
    ``send_keymap(number, payload)``, ``verify_samples(samples)`` and
    ``verify_keymaps(items)``.  The verification methods return
    human-readable failure strings, and an empty sequence means verified.
    The executor never sleeps, opens MIDI, touches hardware or runs a Wave
    Initialize; the adapter owns all of that.

    On a failure the executor appends skipped phases for the steps it did not
    reach, and calls ``restore(backup_dir)`` when given one, reporting
    ``restored`` only if it returns cleanly and ``samples_remain`` otherwise.
    Panel assignment is never performed here: ``panel_assignment_required``
    is ``not panel_assignment_confirmed``.
    """
    _validate_executor_input(plan, samples, keymaps, record_plan, record_writer)

    sample_map = samples or {}
    keymap_map = keymaps or {}
    planned_samples = [sample_map[entry.source_number] for entry in plan.samples]
    planned_keymaps = [
        (entry.target_slot, keymap_map[entry.source_number]) for entry in plan.keymaps
    ]

    backup = Path(backup_dir)
    backup_text = str(backup)
    panel_required = not panel_assignment_confirmed
    phases: list[PhaseResult] = []

    try:
        device.backup_samples(backup)
    except Exception as exc:
        phases.append(PhaseResult(PHASE_BACKUP, STATUS_FAILED, error=str(exc)))
        phases.extend(
            _skipped_phases(PHASE_SAMPLES, PHASE_KEYMAPS, PHASE_VERIFY, PHASE_RECORDS)
        )
        return ExecutionResult(
            phases=tuple(phases),
            backup_dir=backup_text,
            panel_assignment_required=panel_required,
        )
    phases.append(PhaseResult(PHASE_BACKUP, STATUS_OK))

    sent, error = _send_samples(device, plan.samples, sample_map)
    if error is not None:
        phases.append(
            PhaseResult(PHASE_SAMPLES, STATUS_FAILED, error=str(error), count=sent)
        )
        phases.extend(_skipped_phases(PHASE_KEYMAPS, PHASE_VERIFY, PHASE_RECORDS))
        restored = _attempt_restore(restore, backup)
        return ExecutionResult(
            phases=tuple(phases),
            backup_dir=backup_text,
            samples_sent=sent,
            samples_remain=not restored,
            restored=restored,
            panel_assignment_required=panel_required,
        )
    phases.append(PhaseResult(PHASE_SAMPLES, STATUS_OK, count=sent))

    sent_keymaps, error = _send_keymaps(device, plan.keymaps, keymap_map)
    if error is not None:
        phases.append(
            PhaseResult(
                PHASE_KEYMAPS, STATUS_FAILED, error=str(error), count=sent_keymaps
            )
        )
        phases.extend(_skipped_phases(PHASE_VERIFY, PHASE_RECORDS))
        restored = _attempt_restore(restore, backup)
        return ExecutionResult(
            phases=tuple(phases),
            backup_dir=backup_text,
            samples_sent=sent,
            samples_remain=not restored,
            restored=restored,
            panel_assignment_required=panel_required,
        )
    phases.append(PhaseResult(PHASE_KEYMAPS, STATUS_OK, count=sent_keymaps))

    if planned_samples or planned_keymaps:
        failures = _verify_batch(device, planned_samples, planned_keymaps)
        if failures:
            phases.append(
                PhaseResult(PHASE_VERIFY, STATUS_FAILED, error="; ".join(failures))
            )
            phases.extend(_skipped_phases(PHASE_RECORDS))
            restored = _attempt_restore(restore, backup)
            return ExecutionResult(
                phases=tuple(phases),
                backup_dir=backup_text,
                samples_sent=sent,
                samples_remain=not restored,
                restored=restored,
                panel_assignment_required=panel_required,
            )
        phases.append(PhaseResult(PHASE_VERIFY, STATUS_OK))
    else:
        phases.append(
            PhaseResult(PHASE_VERIFY, STATUS_SKIPPED, detail="no samples or keymaps")
        )

    record_written = False
    if record_plan is None:
        phases.append(
            PhaseResult(PHASE_RECORDS, STATUS_SKIPPED, detail="no record plan")
        )
    else:
        writer = cast(Callable[[Any], None], record_writer)
        try:
            writer(record_plan)
        except Exception as exc:
            phases.append(PhaseResult(PHASE_RECORDS, STATUS_FAILED, error=str(exc)))
            restored = _attempt_restore(restore, backup)
            return ExecutionResult(
                phases=tuple(phases),
                backup_dir=backup_text,
                samples_sent=sent,
                samples_remain=not restored,
                restored=restored,
                panel_assignment_required=panel_required,
            )
        phases.append(PhaseResult(PHASE_RECORDS, STATUS_OK))
        record_written = True

    return ExecutionResult(
        phases=tuple(phases),
        backup_dir=backup_text,
        record_written=record_written,
        samples_sent=sent,
        samples_remain=False,
        restored=False,
        panel_assignment_required=panel_required,
    )
