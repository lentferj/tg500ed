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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from tg500 import sampleplan, sds

__all__ = [
    "PHASE_BACKUP",
    "PHASE_KEYMAPS",
    "PHASE_RECORDS",
    "PHASE_SAMPLES",
    "PHASE_VERIFY",
    "STATUS_FAILED",
    "STATUS_OK",
    "STATUS_SKIPPED",
    "ExecutionResult",
    "ExecutorDevice",
    "PhaseResult",
    "SampleExecError",
    "execute_sample_import",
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
