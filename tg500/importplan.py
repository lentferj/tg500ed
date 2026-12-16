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

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from tg500 import banks, bundle, dumps, sampleplan, syxdb
from tg500.importer import ImportSource, SourceRecord

__all__ = [
    "Destination",
    "ImportPlan",
    "PlanError",
    "Planner",
    "Proposal",
    "Step",
    "Target",
    "apply_wave_remaps",
    "propose_append",
    "propose_whole",
    "required_banks",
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


@dataclass(frozen=True)
class Proposal:
    """A pure proposed mapping of source records into one destination bank.

    ``pairs`` holds ``(record index, absolute slot)`` for each placed
    record, where the record index is the record's position in the sequence
    handed to :func:`propose_whole` or :func:`propose_append`.  Every other
    record is counted exactly once: empty-named records of the bank's kind
    in ``skipped_empty``, and all remaining records (wrong kind, or no slot
    left) in ``unplaced``.  Hence ``len(pairs) + skipped_empty + unplaced``
    always equals ``total``.
    """

    pairs: tuple[tuple[int, int], ...]
    skipped_empty: int
    unplaced: int
    total: int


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
    unread: frozenset[str] = frozenset()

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
        if bank in self.unread:
            return False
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
        if bank in self.unread:
            return []
        start = self.first_slot(bank)
        return [
            slot
            for slot in range(start, start + self.count(bank))
            if self.is_free(bank, slot)
        ]

    def find(self, bank: str, kind: str, digest: str) -> int | None:
        if bank in self.unread:
            return None
        for slot, payload in self.records.get(bank, {}).items():
            try:
                if syxdb.sound_digest(payload, kind) == digest:
                    return slot
            except (ValueError, IndexError):
                continue
        return None

    def set(self, bank: str, slot: int, payload: bytes) -> None:
        self.records.setdefault(bank, {})[slot] = payload
        if bank in self.unread:
            self.unread = self.unread - {bank}

    def merge(self, other: Destination) -> Destination:
        """Return a new destination combining this snapshot with *other*.

        A bank counts as already read in this destination when it is
        present in :attr:`records`.  For such a bank this destination's
        ``records``, ``counts`` and ``first`` entries win and the other
        destination only fills a ``counts``/``first`` entry this
        destination does not have at all.  For every other bank the other
        destination wins, so a restricted snapshot can be completed with
        banks read later without disturbing the banks already read.  The
        merged ``unread`` is both snapshots' unread banks minus every bank
        present in the merged ``records``.  Neither operand is modified,
        and the merged per-bank slot dicts are copies.
        """
        records: dict[str, dict[int, bytes]] = {
            bank: dict(slots) for bank, slots in self.records.items()
        }
        for bank, slots in other.records.items():
            if bank not in self.records:
                records[bank] = dict(slots)
        counts = dict(self.counts)
        for bank, count in other.counts.items():
            if bank not in self.records or bank not in counts:
                counts[bank] = count
        first = dict(self.first)
        for bank, slot in other.first.items():
            if bank not in self.records or bank not in first:
                first[bank] = slot
        unread = (self.unread | other.unread) - frozenset(records)
        return Destination(records=records, counts=counts, first=first, unread=unread)


def _is_explicit_drum_bank(bank: banks.Bank) -> bool:
    """True when *bank* may be read as one explicit drum record.

    A TG500 drum voice is the single record at absolute slot 63 of a voice
    memory type.  Only a profile bank already shaped that way -- drum kind
    and format, writable, present, non-ROM, a memory type, ``first=63`` and
    ``count=1`` -- is eligible, and then only when named explicitly.
    """
    return (
        bank.kind == dumps.DRUM
        and bank.format == dumps.FMT_DRUM
        and not bank.rom
        and bank.present
        and bank.writable
        and bank.memory_type is not None
        and bank.first == 63
        and bank.count == 1
    )


def _preferred_bank(source_bank: str, kind: str, profile: banks.Profile) -> str:
    """The destination bank :class:`Planner` prefers for a source bank."""
    preferred = _PREFERRED.get(source_bank)
    if preferred is not None:
        return preferred
    if source_bank in {bank.key for bank in profile.banks}:
        return source_bank
    if kind == _VOICE:
        return "int1-voices"
    if kind == _PERFORMANCE:
        return "int1-performances"
    return "multi"


def _is_snapshot_readable(bank: banks.Bank, *, is_target: bool) -> bool:
    """True when :func:`snapshot` can read *bank*.

    Voice, performance and multi banks must be writable, present, non-ROM
    and carry a memory type, exactly as in :func:`snapshot`'s default
    sweep.  A drum bank is readable only as one explicit record and is
    allowed here only when it is the target bank itself.
    """
    if bank.kind == dumps.DRUM:
        return is_target and _is_explicit_drum_bank(bank)
    return (
        not bank.rom
        and bank.present
        and bank.writable
        and bank.memory_type is not None
        and bank.kind in (_VOICE, _PERFORMANCE, _MULTI)
    )


def _record_number(record: SourceRecord) -> int:
    """A source record's number: ``mn`` when present, else its index."""
    return record.mn if record.mn is not None else record.index


def _records_by_key(
    records: Sequence[SourceRecord],
) -> dict[tuple[str, int], SourceRecord]:
    """Index records by ``(source_bank, number)``, first record winning."""
    by_key: dict[tuple[str, int], SourceRecord] = {}
    for record in records:
        key = (record.source_bank or "", _record_number(record))
        by_key.setdefault(key, record)
    return by_key


def _record_references(record: SourceRecord) -> tuple[bundle.Reference, ...]:
    """A performance's layers or a multi's parts; empty for other kinds."""
    if record.kind == _PERFORMANCE:
        return bundle.performance_references(
            record.raw, record.source_profile or bundle.PROFILE_TG500
        )
    if record.kind == _MULTI:
        return bundle.multi_references(
            record.raw, record.source_profile or bundle.PROFILE_TG500
        )
    return ()


def snapshot(
    device: object,
    profile: banks.Profile,
    *,
    banks: Sequence[str] | None = None,
    progress: Callable[[str, int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Destination:
    """Read writable sound banks so a plan knows what is free.

    With ``banks=None`` every legacy eligible bank is read, as before:
    writable, present, non-ROM voice/performance/multi banks with a memory
    type.  Drum banks are not swept by default, so the default call shape,
    records and ``unread`` are unchanged.

    With ``banks`` given, only those banks are read, in the order given;
    every other legacy eligible bank is recorded in ``Destination.unread``
    so the planner never treats it as empty.  A drum bank may additionally
    be named explicitly (see :func:`_is_explicit_drum_bank`): its single
    ``FMT_DRUM`` record is read with the profile's format and memory type
    at absolute slot 63, and lands in ``records`` under slot 63 with
    ``first=63``/``count=1`` from the profile.  Drum banks stay outside
    the legacy ``unread`` set, preserving the restricted shape for
    non-drum requests.  An unknown or unreadable bank key raises
    :class:`PlanError` naming the key, before anything is read.
    ``counts`` and ``first`` still cover every bank of the profile.

    ``progress(bank_key, done, total)`` is called *after* each successful
    slot read: ``done`` is the cumulative number of slots read so far across
    all banks being read (starting at 1) and ``total`` is the total number
    of slots to read, stable for the whole call.  ``cancel`` is checked
    before each slot read; when it returns true, no further slot is read and
    :class:`PlanError` ("snapshot cancelled") is raised.

    A dependency that already exists is reused; a whole-bank import may
    overwrite a named slot deliberately.  A read failure is not swallowed:
    treating an unread bank as empty would let the planner overwrite it, so
    any error from ``read_record`` propagates unchanged.
    """
    eligible = [
        bank
        for bank in profile.banks
        if not bank.rom
        and bank.present
        and bank.writable
        and bank.memory_type is not None
        and bank.kind in (dumps.VOICE, dumps.PERFORMANCE, dumps.MULTI)
    ]
    explicit_by_key = {bank.key: bank for bank in eligible}
    explicit_by_key.update(
        {
            bank.key: bank
            for bank in profile.banks
            if _is_explicit_drum_bank(bank)
        }
    )
    if banks is None:
        to_read = eligible
        unread: frozenset[str] = frozenset()
    else:
        known = {bank.key for bank in profile.banks}
        to_read = []
        seen: set[str] = set()
        for key in banks:
            if key in seen:
                continue
            seen.add(key)
            if key not in known:
                raise PlanError(f"unknown destination bank {key!r}")
            candidate = explicit_by_key.get(key)
            if candidate is None:
                raise PlanError(f"destination bank {key!r} is not readable")
            to_read.append(candidate)
        unread = frozenset(bank.key for bank in eligible if bank.key not in seen)
    total = sum(bank.count for bank in to_read)
    done = 0
    records: dict[str, dict[int, bytes]] = {}
    for bank in to_read:
        slots: dict[int, bytes] = {}
        for index in range(bank.count):
            if cancel is not None and cancel():
                raise PlanError("snapshot cancelled")
            record = device.read_record(  # type: ignore[attr-defined]
                bank.format, bank.memory_type, bank.first + index
            )
            slots[bank.first + index] = record.data
            done += 1
            if progress is not None:
                progress(bank.key, done, total)
        records[bank.key] = slots
    destination = Destination.from_profile(profile, records)
    destination.unread = unread
    return destination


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
        self._by_key = _records_by_key(source.records)
        self._targets: dict[tuple[str, int], Target] = {}
        self._roots: set[tuple[str, int]] = set()
        self._used: set[tuple[str, int]] = set()
        self._skipped: list[str] = []
        self._warnings: list[str] = []
        self._resolving: set[tuple[str, int]] = set()

    @staticmethod
    def _number(record: SourceRecord) -> int:
        return _record_number(record)

    def _key(self, record: SourceRecord) -> tuple[str, int]:
        return (record.source_bank or "", self._number(record))

    def _bank_kind(self, bank: str) -> str:
        try:
            return banks.bank(self.target_profile, bank).kind
        except KeyError:
            raise PlanError(f"destination has no bank {bank!r}") from None

    def _preferred(self, source_bank: str, kind: str) -> str:
        return _preferred_bank(source_bank, kind, self.target_profile)

    def _allocate(self, record: SourceRecord, *, preferred_slot: int | None) -> Target:
        key = self._key(record)
        existing = self._targets.get(key)
        if existing is not None:
            return existing
        bank = self._preferred(record.source_bank or "", record.kind)
        if bank in self.destination.unread:
            raise PlanError(f"destination bank {bank!r} was not read")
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
            for reference in _record_references(record):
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
            seen: set[int] = set()
            for target in targets:
                if target.slot in seen:
                    raise PlanError(
                        f"{bank.label} slot {target.slot} is targeted more than once"
                    )
                seen.add(target.slot)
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


def propose_whole(records: Sequence[SourceRecord], bank: banks.Bank) -> Proposal:
    """Propose keeping every record's slot in *bank*, as ``plan_bank`` does.

    Empty-named records of the bank's kind are counted in
    ``skipped_empty``; records of another kind are counted in
    ``unplaced`` and never raise.  A record's preferred slot is
    ``bank.first + number`` (``mn`` when present, else ``index``); when
    that is outside the bank a running cursor starting at ``bank.first``
    supplies the slot instead, and once the cursor has reached the end of
    the bank the record is ``unplaced``.  After each placement the cursor
    becomes ``slot + 1``, exactly as in :meth:`Planner.plan_bank`.
    """
    pairs: list[tuple[int, int]] = []
    skipped_empty = 0
    unplaced = 0
    cursor = bank.first
    end = bank.first + bank.count
    used: set[int] = set()
    for position, record in enumerate(records):
        if record.kind != bank.kind:
            unplaced += 1
            continue
        if not record.name:
            skipped_empty += 1
            continue
        slot = bank.first + _record_number(record)
        if not bank.first <= slot < end or slot in used:
            slot = cursor
            while slot in used:
                slot += 1
        if slot >= end:
            unplaced += 1
            continue
        pairs.append((position, slot))
        used.add(slot)
        cursor = slot + 1
    return Proposal(tuple(pairs), skipped_empty, unplaced, len(records))


def propose_append(
    records: Sequence[SourceRecord], bank: banks.Bank, destination: Destination
) -> Proposal:
    """Propose appending *records* into *bank*'s free slots, in order.

    Mirrors :meth:`Planner.plan_append`: named records of the bank's kind
    take ``destination.free_slots(bank.key)`` in order and any remainder
    is ``unplaced``.  Empty-named records of the bank's kind are counted
    in ``skipped_empty``; records of another kind are counted in
    ``unplaced`` and never raise.
    """
    free = destination.free_slots(bank.key)
    pairs: list[tuple[int, int]] = []
    skipped_empty = 0
    unplaced = 0
    for position, record in enumerate(records):
        if record.kind != bank.kind:
            unplaced += 1
            continue
        if not record.name:
            skipped_empty += 1
            continue
        if len(pairs) >= len(free):
            unplaced += 1
            continue
        pairs.append((position, free[len(pairs)]))
    return Proposal(tuple(pairs), skipped_empty, unplaced, len(records))


class _RequiredBankCollector:
    """Depth-first collector behind :func:`required_banks`."""

    def __init__(
        self, source: ImportSource, target_bank: str, profile: banks.Profile
    ) -> None:
        self._by_key = _records_by_key(source.records)
        self._target_bank = target_bank
        self._profile = profile
        self._profile_banks = {bank.key: bank for bank in profile.banks}
        self._result: list[str] = []
        self._considered: set[str] = set()
        self._visited: set[tuple[str, int]] = set()

    def collect(self, selections: Sequence[tuple[str, int]]) -> tuple[str, ...]:
        self._consider(self._target_bank)
        for selection in selections:
            record = self._by_key.get(selection)
            if record is not None:
                self._visit(record)
        return tuple(self._result)

    def _consider(self, key: str) -> None:
        if key in self._considered:
            return
        self._considered.add(key)
        bank_obj = self._profile_banks.get(key)
        if bank_obj is not None and _is_snapshot_readable(
            bank_obj, is_target=key == self._target_bank
        ):
            self._result.append(key)

    def _visit(self, record: SourceRecord) -> None:
        key = (record.source_bank or "", _record_number(record))
        if key in self._visited:
            return
        self._visited.add(key)
        for reference in _record_references(record):
            if not reference.active:
                continue
            dependency = self._by_key.get((reference.bank, reference.number))
            if dependency is None:
                continue
            self._consider(
                _preferred_bank(
                    dependency.source_bank or "", dependency.kind, self._profile
                )
            )
            self._visit(dependency)


def required_banks(
    source: ImportSource,
    selections: Sequence[tuple[str, int]],
    target_bank: str,
    profile: banks.Profile,
) -> tuple[str, ...]:
    """Destination banks a plan of *selections* needs to have read.

    The target bank comes first, followed (depth-first, in reference
    order, cycle-safe) by the preferred destination bank of each
    in-source dependency that a selected performance or multi record
    actively references, recursively.  Preferred banks use the same
    :func:`_preferred_bank` logic as :class:`Planner`, and dependencies
    are looked up by the planner's ``(source_bank, number)`` key, with
    ``number`` being ``mn`` when present else ``index``.  Only banks that
    exist in *profile* and are readable by :func:`snapshot` are returned
    (see :func:`_is_snapshot_readable`); drum banks are included only
    when they are the target bank.  Selections missing from the source
    contribute nothing.  No device is needed.
    """
    return _RequiredBankCollector(source, target_bank, profile).collect(selections)
