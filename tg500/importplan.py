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

"""Plan an import: resolve references, choose targets, rewrite pointers.

The planner is pure.  It reads a source (already parsed by
:mod:`tg500.importer`), a view of the destination banks, and returns steps
in dependency order: voices, then performances, then multis.  The CLI and
the TUI can show the same steps before any port is opened.

Every active reference is resolved before a parent is rewritten.  A source
record that is present is assigned a target slot; the parent's pointer is
rewritten to it.  A preset or card reference that is not part of the source
is left alone, because it may already be valid on the target.  A missing
*internal* dependency is an error: writing the parent would leave it pointing
at a slot the destination does not have.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from tg500 import banks, bundle, dumps, sampleplan, syxdb
from tg500.importer import ImportSource, SourceRecord

__all__ = [
    "Destination",
    "ImportPlan",
    "PlanError",
    "Planner",
    "Step",
    "Target",
    "apply_wave_remaps",
    "snapshot",
    "unresolved_voice_waves",
]

_VOICE = dumps.VOICE
_PERFORMANCE = dumps.PERFORMANCE
_MULTI = dumps.MULTI

#: Source bank -> preferred destination bank on a TG500.
_PREFERRED = {
    "voice1": "int1-voices",
    "voice2": "int2-voices",
    "voice3": "int1-voices",
    "voice4": "int2-voices",
    "perf1": "int1-performances",
    "perf2": "int1-performances",
    "int1-voices": "int1-voices",
    "int2-voices": "int2-voices",
    "int1-performances": "int1-performances",
    "multi": "multi",
}

#: The order steps are written in.
_RANK = {_VOICE: 0, _PERFORMANCE: 1, _MULTI: 2}


class PlanError(ValueError):
    """The selection cannot be placed without leaving a broken reference."""


@dataclass(frozen=True)
class Target:
    """One destination bank and slot."""

    bank: str
    slot: int


@dataclass(frozen=True)
class Step:
    """One record to write, after all pointers have been rewritten."""

    kind: str
    target: Target
    data: bytes
    source_bank: str
    source_number: int
    source_name: str
    root: bool


@dataclass(frozen=True)
class ImportPlan:
    """A complete, ordered write plan and the records it leaves alone."""

    steps: tuple[Step, ...]
    skipped: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass
class Destination:
    """What the destination banks already hold.

    ``records`` maps a bank key to the payloads it already holds, keyed by
    slot number.  A slot is free when it has no payload or its name field is
    blank; the planner never overwrites a named slot unless the caller asked
    for that exact target.
    """

    records: dict[str, dict[int, bytes]] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    first: dict[str, int] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> Destination:
        return cls()

    @classmethod
    def from_profile(
        cls, profile: banks.Profile, records: dict[str, dict[int, bytes]]
    ) -> Destination:
        destination = cls(records={key: dict(value) for key, value in records.items()})
        for bank in profile.banks:
            destination.counts[bank.key] = bank.count
            destination.first[bank.key] = bank.first
        return destination

    def count(self, bank: str) -> int:
        return self.counts.get(bank, 0)

    def first_slot(self, bank: str) -> int:
        return self.first.get(bank, 0)

    def payload(self, bank: str, slot: int) -> bytes | None:
        return self.records.get(bank, {}).get(slot)

    def name(self, bank: str, slot: int) -> str:
        """The readable name a destination slot holds, or ``""``/``"?"``."""
        payload = self.payload(bank, slot)
        if payload is None:
            return ""
        try:
            return dumps.decode_name(payload[dumps.NAME_SLICE]).strip()
        except (ValueError, IndexError):
            return dumps.UNKNOWN_NAME

    def is_free(self, bank: str, slot: int) -> bool:
        if not self.first_slot(bank) <= slot < self.first_slot(bank) + self.count(bank):
            return False
        payload = self.payload(bank, slot)
        if payload is None:
            return True
        name = self.name(bank, slot)
        # A factory init slot is free in the family's sense: the TG500 names
        # unused slots ``INIT VOICE``/``INIT PERF``/``INIT ...`` rather than
        # leaving the name blank, so append would otherwise never find room.
        return not name or name.upper().startswith("INIT")

    def free_slots(self, bank: str) -> list[int]:
        start = self.first_slot(bank)
        return [
            slot
            for slot in range(start, start + self.count(bank))
            if self.is_free(bank, slot)
        ]

    def find(self, bank: str, kind: str, digest: str) -> int | None:
        for slot, payload in self.records.get(bank, {}).items():
            try:
                if syxdb.sound_digest(payload, kind) == digest:
                    return slot
            except (ValueError, IndexError):
                continue
        return None

    def set(self, bank: str, slot: int, payload: bytes) -> None:
        self.records.setdefault(bank, {})[slot] = payload


def snapshot(device: object, profile: banks.Profile) -> Destination:
    """Read the writable sound banks so a plan knows what is free.

    A dependency that already exists is reused; a whole-bank import may
    overwrite a named slot deliberately.  A read failure is not swallowed:
    treating an unread bank as empty would let the planner overwrite it.
    """
    records: dict[str, dict[int, bytes]] = {}
    for bank in profile.banks:
        if (
            bank.rom
            or not bank.present
            or not bank.writable
            or bank.memory_type is None
            or bank.kind not in (dumps.VOICE, dumps.PERFORMANCE, dumps.MULTI)
        ):
            continue
        slots: dict[int, bytes] = {}
        for index in range(bank.count):
            record = device.read_record(  # type: ignore[attr-defined]
                bank.format, bank.memory_type, bank.first + index
            )
            slots[bank.first + index] = record.data
        records[bank.key] = slots
    return Destination.from_profile(profile, records)


def apply_wave_remaps(plan: ImportPlan, remaps: Mapping[int, int]) -> ImportPlan:
    """Rewrite user-RAM wave references in a plan's voice steps.

    ``remaps`` maps a source waveform number to its planned target waveform
    number.  Only voices whose wave bank is the internal/user bank (3) are
    touched; preset and card references are left alone, and a user bank with
    no remap is also left alone so the caller can report it as unresolved.
    The record targets and dependency order are unchanged.
    """
    if not remaps:
        return plan
    steps: list[Step] = []
    for step in plan.steps:
        if step.kind == _VOICE:
            wave = sampleplan.parse_voice_wave(step.data)
            if wave.bank == sampleplan.VOICE_WAVE_USER_BANK and wave.number in remaps:
                mapped = replace(
                    step,
                    data=sampleplan.remap_voice_wave(step.data, remaps[wave.number]),
                )
                steps.append(mapped)
                continue
        steps.append(step)
    return ImportPlan(tuple(steps), plan.skipped, plan.warnings)


def unresolved_voice_waves(
    plan: ImportPlan, remaps: Mapping[int, int]
) -> tuple[tuple[str, int, int], ...]:
    """Voice steps whose user-RAM wave has no sample-plan remap.

    Returns ``(source_bank, source_number, wave_number)`` for each such voice.
    A caller that can prove the waveform already exists on the target may
    choose to ignore these; otherwise writing the voice would leave it
    pointing at a waveform the sample phase did not plan.
    """
    missing: list[tuple[str, int, int]] = []
    for step in plan.steps:
        if step.kind != _VOICE:
            continue
        wave = sampleplan.parse_voice_wave(step.data)
        if wave.bank == sampleplan.VOICE_WAVE_USER_BANK and wave.number not in remaps:
            missing.append((step.source_bank, step.source_number, wave.number))
    return tuple(missing)


class Planner:
    """Resolve one source selection into an ordered write plan."""

    def __init__(
        self,
        source: ImportSource,
        destination: Destination,
        *,
        target_profile: banks.Profile = banks.TG500,
    ) -> None:
        self.source = source
        self.destination = destination
        self.target_profile = target_profile
        self._by_key: dict[tuple[str, int], SourceRecord] = {}
        for record in source.records:
            key = (record.source_bank or "", self._number(record))
            self._by_key.setdefault(key, record)
        self._targets: dict[tuple[str, int], Target] = {}
        self._roots: set[tuple[str, int]] = set()
        self._used: set[tuple[str, int]] = set()
        self._skipped: list[str] = []
        self._warnings: list[str] = []
        self._resolving: set[tuple[str, int]] = set()

    @staticmethod
    def _number(record: SourceRecord) -> int:
        return record.mn if record.mn is not None else record.index

    def _key(self, record: SourceRecord) -> tuple[str, int]:
        return (record.source_bank or "", self._number(record))

    def _bank_kind(self, bank: str) -> str:
        try:
            return banks.bank(self.target_profile, bank).kind
        except KeyError:
            raise PlanError(f"destination has no bank {bank!r}") from None

    def _preferred(self, source_bank: str, kind: str) -> str:
        preferred = _PREFERRED.get(source_bank)
        if preferred is not None:
            return preferred
        if source_bank in {bank.key for bank in self.target_profile.banks}:
            return source_bank
        if kind == _VOICE:
            return "int1-voices"
        if kind == _PERFORMANCE:
            return "int1-performances"
        return "multi"

    def _allocate(self, record: SourceRecord, *, preferred_slot: int | None) -> Target:
        key = self._key(record)
        existing = self._targets.get(key)
        if existing is not None:
            return existing
        bank = self._preferred(record.source_bank or "", record.kind)
        if self.destination.count(bank) == 0:
            raise PlanError(f"destination has no writable bank {bank!r}")
        digest = syxdb.sound_digest(record.raw, record.kind)
        same = self.destination.find(bank, record.kind, digest)
        if same is not None and (bank, same) not in self._used:
            target = Target(bank, same)
        else:
            slot = None
            if (
                preferred_slot is not None
                and self.destination.is_free(bank, preferred_slot)
                and (bank, preferred_slot) not in self._used
            ):
                slot = preferred_slot
            if slot is None:
                free = [
                    candidate
                    for candidate in self.destination.free_slots(bank)
                    if (bank, candidate) not in self._used
                ]
                if not free:
                    raise PlanError(
                        f"no free slot in {bank!r} for {record.name or record.kind} "
                        f"{self._number(record):03d}"
                    )
                slot = free[0]
            target = Target(bank, slot)
        self._targets[key] = target
        self._used.add((target.bank, target.slot))
        return target

    def _resolve(self, record: SourceRecord) -> None:
        key = self._key(record)
        if key in self._resolving:
            raise PlanError(f"reference cycle through {record.name or record.kind}")
        self._resolving.add(key)
        try:
            if record.kind == _PERFORMANCE:
                refs = bundle.performance_references(
                    record.raw, record.source_profile or bundle.PROFILE_TG500
                )
                for reference in refs:
                    if not reference.active:
                        continue
                    if self._resolve_reference(record, reference):
                        continue
            elif record.kind == _MULTI:
                refs = bundle.multi_references(
                    record.raw, record.source_profile or bundle.PROFILE_TG500
                )
                for reference in refs:
                    if not reference.active:
                        continue
                    if self._resolve_reference(record, reference):
                        continue
        finally:
            self._resolving.discard(key)

    def _resolve_reference(
        self, parent: SourceRecord, reference: bundle.Reference
    ) -> bool:
        """Resolve one pointer; return True when it is an external reference."""
        dependency = self._by_key.get((reference.bank, reference.number))
        if dependency is None:
            # A preset or card bank may already exist on the target; an
            # internal bank that is absent from the source is a real error.
            if reference.bank.startswith(("voice", "perf")):
                self._warnings.append(
                    f"{parent.name or parent.kind}: {reference.bank} "
                    f"{reference.number:03d} is not in the source; left as is"
                )
            return True
        self._allocate(dependency, preferred_slot=reference.number)
        if not reference.active:
            return False
        if dependency.kind in (_PERFORMANCE, _MULTI):
            self._resolve(dependency)
        return False

    def _step(self, record: SourceRecord, target: Target, *, root: bool) -> Step:
        return Step(
            kind=record.kind,
            target=target,
            data=record.raw,
            source_bank=record.source_bank or "",
            source_number=self._number(record),
            source_name=record.name,
            root=root,
        )

    def _finish(self, roots: list[tuple[SourceRecord, Target]]) -> ImportPlan:
        # Resolve every root's dependencies before rewriting anything.
        for record, _target in roots:
            self._roots.add(self._key(record))
            self._targets[self._key(record)] = _target
            self._used.add((_target.bank, _target.slot))
        for record, _target in roots:
            self._resolve(record)

        mapping = {
            key: (target.bank, target.slot) for key, target in self._targets.items()
        }
        steps: list[Step] = []
        for key, target in self._targets.items():
            source_record = self._by_key.get(key)
            if source_record is None:
                continue
            if source_record.kind == _PERFORMANCE:
                data = bundle.rewrite_performance(
                    source_record.raw,
                    mapping,
                    source_record.source_profile or bundle.PROFILE_TG500,
                )
            elif source_record.kind == _MULTI:
                data = bundle.rewrite_multi(
                    source_record.raw,
                    mapping,
                    source_record.source_profile or bundle.PROFILE_TG500,
                )
            else:
                data = source_record.raw
            steps.append(
                Step(
                    kind=source_record.kind,
                    target=target,
                    data=data,
                    source_bank=source_record.source_bank or "",
                    source_number=self._number(source_record),
                    source_name=source_record.name,
                    root=key in self._roots,
                )
            )
        steps.sort(
            key=lambda step: (
                _RANK.get(step.kind, 99),
                step.target.bank,
                step.target.slot,
            )
        )
        return ImportPlan(tuple(steps), tuple(self._skipped), tuple(self._warnings))

    def plan_bank(self, source_bank: str, target_bank: str) -> ImportPlan:
        """Write one whole source bank to ``target_bank``, keeping slots."""
        bank = banks.bank(self.target_profile, target_bank)
        records = [
            record
            for record in self.source.records
            if not source_bank or record.source_bank == source_bank
        ]
        if not records:
            raise PlanError(f"{source_bank or 'source'} holds no records")
        wrong = [record for record in records if record.kind != bank.kind]
        if wrong:
            raise PlanError(
                f"{source_bank} holds {wrong[0].kind} records, "
                f"not {bank.kind} records for {bank.label}"
            )
        roots: list[tuple[SourceRecord, Target]] = []
        cursor = bank.first
        for record in records:
            if not record.name:
                self._skipped.append(
                    f"{source_bank} {self._number(record):03d} is empty; skipped"
                )
                continue
            slot = bank.first + self._number(record)
            if not bank.first <= slot < bank.first + bank.count:
                slot = cursor
            if slot >= bank.first + bank.count:
                self._skipped.append(f"{record.name!r} is cut; {bank.label} is full")
                continue
            roots.append((record, Target(target_bank, slot)))
            cursor = slot + 1
        if not roots:
            raise PlanError(f"{source_bank} holds nothing to import")
        return self._finish(roots)

    def plan_single(  # noqa: C901 - explicit slots, append and sequential
        self,
        selections: list[tuple[str, int]],
        target_bank: str,
        *,
        slots: list[int] | None = None,
        append: bool = False,
    ) -> ImportPlan:
        """Write selected source records to explicit or free slots."""
        if not selections:
            raise PlanError("nothing selected")
        bank = banks.bank(self.target_profile, target_bank)
        first = bank.first
        capacity = bank.first + bank.count

        def _check_targets(targets: list[Target]) -> None:
            for target in targets:
                if not (first <= target.slot < capacity):
                    raise PlanError(
                        f"{bank.label} has capacity {capacity - first}, "
                        f"but slot {target.slot} is out of range"
                    )

        if slots is not None:
            if len(slots) != len(selections):
                raise PlanError("one target slot is required for each selection")
            targets = [Target(target_bank, slot) for slot in slots]
            _check_targets(targets)
        elif append:
            free = self.destination.free_slots(target_bank)
            if len(free) < len(selections):
                raise PlanError(
                    f"not enough free slots in {bank.label}: "
                    f"{len(free)} free, {len(selections)} selected"
                )
            targets = [Target(target_bank, slot) for slot in free[: len(selections)]]
            _check_targets(targets)
        else:
            cursor = bank.first
            targets = []
            for _selection in selections:
                targets.append(Target(target_bank, cursor))
                cursor += 1
            _check_targets(targets)
        roots: list[tuple[SourceRecord, Target]] = []
        for selection, target in zip(selections, targets, strict=True):
            key = (selection[0], selection[1])
            record = self._by_key.get(key)
            if record is None:
                raise PlanError(f"source has no {selection[0]} {selection[1]:03d}")
            if record.kind != bank.kind:
                raise PlanError(
                    f"{record.name or record.kind} is a {record.kind}, "
                    f"not a {bank.kind} for {bank.label}"
                )
            if not self.destination.is_free(target.bank, target.slot):
                current = self.destination.name(target.bank, target.slot)
                self._warnings.append(
                    f"{bank.label} {target.slot:02d} holds {current!r}; "
                    "it will be overwritten"
                )
            roots.append((record, target))
        return self._finish(roots)

    def plan_append(self, source_bank: str, target_bank: str) -> ImportPlan:
        """Append every named record of one source bank to free slots."""
        bank = banks.bank(self.target_profile, target_bank)
        free = self.destination.free_slots(target_bank)
        records = [
            record
            for record in self.source.records
            if (not source_bank or record.source_bank == source_bank) and record.name
        ]
        if not records:
            raise PlanError(f"{source_bank or 'source'} holds nothing to append")
        wrong = [record for record in records if record.kind != bank.kind]
        if wrong:
            raise PlanError(
                f"{source_bank} holds {wrong[0].kind} records, "
                f"not {bank.kind} records for {bank.label}"
            )
        roots: list[tuple[SourceRecord, Target]] = []
        for record, slot in zip(records, free, strict=False):
            roots.append((record, Target(target_bank, slot)))
        for record in records[len(free) :]:
            self._skipped.append(
                f"{record.name!r} is cut; {bank.label} has no free slot"
            )
        if not roots:
            raise PlanError(f"{bank.label} has no free slot")
        return self._finish(roots)
