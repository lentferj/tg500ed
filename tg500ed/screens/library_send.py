# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Library send, preview and audition screen (sysex library)."""

from __future__ import annotations

import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

from textual.binding import Binding


def _literal(text: object) -> str:
    """Pass unit-derived strings through unchanged before Textual markup."""
    return str(text)


def _records_from(source: Any) -> list[Any]:
    if source is None:
        return []
    if hasattr(source, "records"):
        try:
            return list(source.records)
        except Exception:
            pass
    for method in ("list_records", "list", "records"):
        try:
            attr = getattr(source, method, None)
            if callable(attr):
                return list(attr())
            if attr is not None and not callable(attr):
                return list(attr)
        except Exception:
            continue
    try:
        return list(source)
    except Exception:
        return []


def _library_from(obj: Any) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "insert_record"):
        return obj
    for attr in ("library", "db"):
        cand = getattr(obj, attr, None)
        if cand is not None and hasattr(cand, "insert_record"):
            return cand
    return None


@dataclass
class LibrarySendScreen:
    """Lightweight holder for the library send / preview / audition page."""

    library: Any = None
    db: Any = None
    path: Any = None
    source: Any = None
    records: list[Any] = field(default_factory=list)
    record: Any = None
    data: bytes | bytearray | None = None
    bank: Any = None
    slot: Any = None
    device: Any = None
    name: str = "Library send"
    bindings_list: list[Any] = field(default_factory=list)

    BINDINGS: ClassVar[list[Any]] = [
        Binding("enter", "preview", "Preview", show=True),
        Binding("p", "preview", "Preview", show=True),
        Binding("s", "send", "Send", show=True),
        Binding("a", "audition", "Audition", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("u", "undo", "Undo", show=True),
        Binding("w", "arm_write", "Arm write", show=True),
    ]

    def __post_init__(self) -> None:
        self._resolve_library()
        self._resolve_records()
        self._resolve_data()
        if not self.bindings_list:
            self.bindings_list = list(self.records) if self.records else []

    def _resolve_library(self) -> None:
        if self.library is None and self.db is not None:
            self.library = self.db
        if self.library is None and self.path is not None:
            try:
                from tg500 import syxdb

                self.library = syxdb.SyxLibrary(str(self.path))
            except Exception:
                self.library = None
        if self.library is None:
            self.library = _library_from(self.source)

    def _resolve_records(self) -> None:
        if self.source is not None and not self.records:
            self.records = _records_from(self.source)
        if not self.records and self.record is not None:
            self.records = [self.record]
        if not self.records and self.library is not None:
            self.records = _records_from(self.library)

    def _resolve_data(self) -> None:
        if self.data is None and self.record is not None:
            self.data = getattr(self.record, "data", None)

    @property
    def title(self) -> str:
        return _literal(self.name)

    def rows(self) -> list[str]:
        out: list[str] = []
        for rec in self.records:
            try:
                out.append(_literal(getattr(rec, "name", rec)))
            except Exception:
                out.append(_literal(rec))
        if not out and self.record is not None:
            try:
                out.append(_literal(getattr(self.record, "name", self.record)))
            except Exception:
                out.append(_literal(self.record))
        if not out:
            out = [_literal("send")]
        return out

    def values(self) -> list[int]:
        out: list[int] = []
        for rec in self.records:
            try:
                out.append(int(getattr(rec, "rating", 0)))
            except Exception:
                out.append(0)
        if not out and self.record is not None:
            try:
                out.append(int(getattr(self.record, "rating", 0)))
            except Exception:
                out.append(0)
        if not out:
            out = [0]
        return out

    def preview(self, record: Any = None) -> str:
        rec = record if record is not None else self.record
        if rec is None and self.records:
            rec = self.records[0]
        if rec is None:
            return "preview: (none)"
        name = getattr(rec, "name", rec)
        kind = getattr(rec, "kind", "")
        return f"preview: {name} ({kind})"

    def send(self, *args: Any, **kwargs: Any) -> Any:
        # Gated writes are orchestrated elsewhere; keep this a safe no-op holder.
        return None

    def audition(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def _literal(self, text: object) -> str:
        return _literal(text)


# aliases
LibrarySend = LibrarySendScreen
LibrarySendView = LibrarySendScreen
LibrarySendPage = LibrarySendScreen
SendScreen = LibrarySendScreen
SendView = LibrarySendScreen
SendPage = LibrarySendScreen
LibraryPreview = LibrarySendScreen
LibraryPreviewScreen = LibrarySendScreen
LibraryPreviewView = LibrarySendScreen
LibraryPreviewPage = LibrarySendScreen
PreviewScreen = LibrarySendScreen
PreviewView = LibrarySendScreen
PreviewPage = LibrarySendScreen
LibraryAudition = LibrarySendScreen
LibraryAuditionScreen = LibrarySendScreen
LibraryAuditionView = LibrarySendScreen
LibraryAuditionPage = LibrarySendScreen
AuditionScreen = LibrarySendScreen
AuditionView = LibrarySendScreen
AuditionPage = LibrarySendScreen
LibraryPrelisten = LibrarySendScreen
PrelistenScreen = LibrarySendScreen


# --- A18: library send / preview / audition ----------------------------------
#
# The dataclass holder above keeps its safe no-op surface.  The classes below
# are the *real* device adapters handed to ``vinsynlib.ui.library.LibraryScreen``
# as ``send_handler`` / ``previewer`` (and a write-gate shim).  The shared
# library owns list/search/rate/tag/note; these adapters own the TG500 wire
# path, and every write goes through ``SessionGate`` + ``WriteSession`` with a
# full safety backup first, read-back, and a kept undo inverse.  A locked gate
# sends nothing.  No MIDI port is opened here; a demo/no-port app refuses.

#: A short phrase for audition: a C-major arpeggio, a few semitones up.
_AUDITION_PHRASE: tuple[int, ...] = (60, 64, 67, 72)
_AUDITION_VELOCITY = 96
#: A note held for 150 ms; without the gap the note-off follows the note-on
#: in the same instant and the unit has nothing to sound.
_AUDITION_NOTE_SECONDS = 0.15
_AUDITION_GAP_SECONDS = 0.02

# Memory type for the (non-store) edit buffer, per TG500E2.
_EDIT_BUFFER_MT = 127


def _kind_fmt() -> dict[str, str]:
    from tg500 import dumps

    return {
        dumps.VOICE: dumps.FMT_VOICE,
        dumps.DRUM: dumps.FMT_DRUM,
        dumps.PERFORMANCE: dumps.FMT_PERF,
        dumps.MULTI: dumps.FMT_MULTI,
    }


def _is_demo(app: Any) -> bool:
    """True when no real MIDI port backs this app; nothing may be sent."""
    if getattr(app, "demo", False):
        return True
    if not getattr(app, "port", ""):
        return True
    device = getattr(app, "device", None)
    if device is None:
        return True
    try:
        from tg500ed.demo import DemoDevice

        if isinstance(device, DemoDevice):
            return True
    except Exception:
        pass
    return False


def _gate(app: Any) -> Any:
    """The app's shared :class:`tg500.undo.SessionGate`, or ``None``."""
    gate = getattr(app, "gate", None)
    try:
        from tg500.undo import SessionGate

        if isinstance(gate, SessionGate):
            return gate
    except Exception:
        pass
    return None


def _gate_refusal(app: Any) -> str | None:
    """A refusal sentence when the shared write gate is not armed, else None."""
    if _is_demo(app):
        return "no real MIDI port; nothing sent"
    gate = _gate(app)
    if gate is None:
        return "write gate is locked; press w to arm it"
    if not bool(getattr(gate, "armed", False)):
        return "write gate is locked; press w to arm it"
    device = getattr(app, "device", None)
    profile = getattr(device, "profile", None)
    if profile is not None and not bool(getattr(profile, "writes_allowed", True)):
        return "writes are disabled for this profile"
    return None


def _attach_gate(device: Any, gate: Any) -> None:
    """Point the device at the armed gate, best effort."""
    if gate is None:
        return
    try:
        device.gate = gate
    except Exception:
        pass


def _audition(
    device: Any, channel: int, notes: tuple[int, ...] = _AUDITION_PHRASE
) -> None:
    """Send a short phrase (note on/off) then all-notes-off on ``channel``.

    A mid-phrase failure cannot leave a note hanging: note-offs and CC 123
    all-notes-off are sent in a ``finally``.  Nothing here writes a stored
    slot; it only drives sound output.
    """
    ch = int(channel) & 0x0F
    note_on = 0x90 | ch
    note_off = 0x80 | ch
    all_off = 0xB0 | ch
    try:
        for note in notes:
            device.send(bytes((note_on, note & 0x7F, _AUDITION_VELOCITY)))
            time.sleep(_AUDITION_NOTE_SECONDS)
            device.send(bytes((note_off, note & 0x7F, 0)))
            time.sleep(_AUDITION_GAP_SECONDS)
    finally:
        try:
            device.send(bytes((all_off, 123, 0)))
        except Exception:
            pass


def _library_row_profile(row: Any) -> str:
    kind = str(getattr(row, "source_kind", "") or "").lower()
    path = str(getattr(row, "source_path", "") or "").lower()
    if kind == "g01" or path.endswith((".g01", ".g02")):
        return "sy85"
    return "tg500"


def _library_source_bank(profile: Any, label: str) -> str | None:
    folded = str(label or "").strip().casefold()
    if not folded:
        return None
    if folded in {"voice1", "voice2", "voice3", "voice4", "perf1", "perf2"}:
        return folded
    for bank in getattr(profile, "banks", ()) or ():
        if folded in (str(bank.key).casefold(), str(bank.label).casefold()):
            return str(bank.key)
    return None


def _missing_library_references(  # noqa: C901 - one ref walk
    app: Any, rows: list[Any]
) -> list[str]:
    """Name performance/multi references the flat send cannot rewrite.

    A G01-sourced performance is always named: its SY85 pointers would need
    the planner to rewrite them. A TG500 performance is named only for an
    active internal reference whose provenance is not in the selected rows.
    """
    from tg500 import bundle, dumps

    profile = getattr(app, "profile_obj", None)
    known: set[tuple[str, int, str]] = set()
    for row in rows:
        label = _library_source_bank(
            profile, str(getattr(row, "source_label", "") or "")
        )
        slot = getattr(row, "slot", None)
        if label is not None and isinstance(slot, int) and not isinstance(slot, bool):
            known.add((label, slot, str(getattr(row, "kind", ""))))
        # An explicit destination is in this selection by definition: a
        # performance pointing at the exact bank/slot a voice row targets
        # must not be reported as a missing dependency.
        explicit_bank = getattr(row, "target_bank", None)
        if (
            isinstance(explicit_bank, str)
            and explicit_bank
            and isinstance(slot, int)
            and not isinstance(slot, bool)
        ):
            known.add((explicit_bank, slot, str(getattr(row, "kind", ""))))
    missing: list[str] = []
    for row in rows:
        kind = str(getattr(row, "kind", ""))
        if kind not in (dumps.PERFORMANCE, dumps.MULTI):
            continue
        row_profile = _library_row_profile(row)
        if row_profile == "sy85":
            missing.append(
                f"G01 {kind} {getattr(row, 'name', '?')}: pointers are not "
                "rewritten by the flat send; use I for a dependency-aware import"
            )
            continue
        try:
            refs = (
                bundle.performance_references(bytes(row.record), row_profile)
                if kind == dumps.PERFORMANCE
                else bundle.multi_references(bytes(row.record), row_profile)
            )
        except Exception:
            continue
        for reference in refs:
            if not reference.active:
                continue
            if (reference.bank, reference.number, reference.kind) in known:
                continue
            missing.append(
                f"{reference.bank} {reference.number:02d} "
                f"({reference.kind}) is not in this selection"
            )
    # Keep the status one line: deduplicate and cap.
    unique: list[str] = []
    for item in missing:
        if item not in unique:
            unique.append(item)
    return unique


def _app_profile(app: Any) -> Any:
    """The device profile for a write, falling back to ``app.profile_obj``."""
    profile = getattr(getattr(app, "device", None), "profile", None)
    if profile is None:
        profile = getattr(app, "profile_obj", None)
    return profile


def _plan_explicit_write_rows(  # noqa: C901, PLR0912, PLR0915
    app: Any, rows: list[Any], *, payloads: dict[int, bytes]
) -> dict[str, Any]:
    """Plan explicit per-row destinations without sending anything.

    Every row must carry a nonempty ``target_bank`` bank key and an integer
    absolute ``slot`` (the memory number in that bank).  Each destination is
    validated against the profile -- bank present in the profile,
    present/writable/non-ROM, a memory type, a matching kind/format, a
    slot inside the bank, no duplicate ``(bank, slot)``, and a payload of
    the exact width with seven-bit data -- before the plan returns, so a
    refusal leaves nothing sent.  Explicit slots are honoured exactly:
    there is no fallback or reallocation.  Row order is preserved, so a
    voice planned before a performance/multi in another bank stays first.
    ``payloads`` overrides stay keyed by positional row index.
    """
    from tg500 import backup, dumps, messages

    profile = _app_profile(app)
    if profile is None:
        raise ValueError("no device profile for explicit target; nothing sent")
    if not bool(getattr(profile, "writes_allowed", True)):
        raise ValueError("writes are disabled for this profile")

    banks_by_key: dict[str, Any] = {}
    for bank in getattr(profile, "banks", ()) or ():
        key = getattr(bank, "key", None)
        if isinstance(key, str) and key:
            banks_by_key[key] = bank

    fmt_by_kind = _kind_fmt()
    planned: list[tuple[Any, int, dumps.Record]] = []
    targets: list[backup.BackupTarget] = []
    details: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()

    for index, row in enumerate(rows):
        name = str(getattr(row, "name", "?") or "?")
        raw_bank = getattr(row, "target_bank", None)
        if not raw_bank:
            raise ValueError(
                f"row {index} ({name}): explicit send requires every row to "
                "carry a target_bank; partial explicit annotations are refused"
            )
        if not isinstance(raw_bank, str) or not raw_bank.strip():
            raise ValueError(
                f"row {index} ({name}): target_bank must be a bank key "
                f"string, got {raw_bank!r}"
            )
        bank_key = raw_bank
        slot = getattr(row, "slot", None)
        if isinstance(slot, bool) or not isinstance(slot, int):
            raise ValueError(
                f"row {index} ({name}): explicit target {bank_key!r} requires "
                f"an integer absolute slot, got {slot!r}"
            )
        bank = banks_by_key.get(bank_key)
        if bank is None:
            raise ValueError(
                f"explicit target bank {bank_key!r} is not in profile "
                f"{getattr(profile, 'name', '?')!r}; refusing row {index} ({name})"
            )
        label = str(getattr(bank, "label", bank_key) or bank_key)
        if getattr(bank, "rom", False):
            raise ValueError(
                f"{label} ({bank_key}) is ROM; refusing explicit write "
                f"for row {index} ({name})"
            )
        if not getattr(bank, "present", True):
            raise ValueError(
                f"{label} ({bank_key}) is not present; refusing explicit "
                f"write for row {index} ({name})"
            )
        if not getattr(bank, "writable", False):
            raise ValueError(
                f"{label} ({bank_key}) is not writable; refusing explicit "
                f"write for row {index} ({name})"
            )
        mt = getattr(bank, "memory_type", None)
        if mt is None or isinstance(mt, bool) or not isinstance(mt, int):
            raise ValueError(
                f"{label} ({bank_key}) has no memory type; refusing explicit "
                f"write for row {index} ({name})"
            )
        kind = str(getattr(row, "kind", "") or "")
        fmt = fmt_by_kind.get(kind)
        if fmt is None:
            raise ValueError(f"cannot send kind {kind!r} to a stored slot")
        bank_kind = str(getattr(bank, "kind", "") or "")
        if bank_kind != kind:
            raise ValueError(
                f"{label} ({bank_key}) holds {bank_kind!r} records, not the "
                f"selected {kind!r} record; refusing explicit write"
            )
        target_fmt = str(getattr(bank, "format", fmt) or fmt)
        if target_fmt != fmt:
            raise ValueError(
                f"{label} holds {target_fmt}, not the selected record format {fmt}"
            )
        first = getattr(bank, "first", 0)
        count = getattr(bank, "count", 0)
        if (
            isinstance(first, bool)
            or not isinstance(first, int)
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count <= 0
        ):
            raise ValueError(f"{label} has no stored slots")
        if not first <= slot < first + count:
            raise ValueError(
                f"{label} has {count} slot(s) ({first}..{first + count - 1}); "
                f"explicit slot {slot} is outside that range"
            )
        if (bank_key, slot) in seen:
            raise ValueError(
                f"duplicate explicit destination {label} {slot:03d} "
                f"({bank_key} slot {slot}); refusing explicit write"
            )
        seen.add((bank_key, slot))

        raw_data = payloads[index] if index in payloads else getattr(row, "record", b"")
        if raw_data is None:
            data = b""
        elif isinstance(raw_data, (bytes, bytearray, memoryview)):
            data = bytes(raw_data)
        else:
            raise ValueError(
                f"bad record for {kind}: payload must be bytes, "
                f"got {type(raw_data).__name__}"
            )
        expected = dumps.FORMATS.get(fmt, (kind, None))[1]
        if expected is not None and len(data) != expected:
            raise ValueError(
                f"bad record for {kind}: {fmt} data must be {expected} "
                f"bytes, got {len(data)}"
            )
        bad_offset = next(
            (offset for offset, byte in enumerate(data) if byte > 0x7F), None
        )
        if bad_offset is not None:
            raise ValueError(
                f"bad record for {kind}: data must be seven-bit, got byte "
                f"0x{data[bad_offset]:02X} at offset {bad_offset}"
            )
        try:
            frame = messages.bulk_dump(0, fmt, mt, slot, data)
            record = dumps.parse_dump(frame)
        except ValueError as exc:
            raise ValueError(f"bad record for {kind}: {exc}") from exc
        if record.fmt != fmt:
            raise ValueError(f"bad record format for {kind}: {record.fmt!r}")
        planned.append((row, slot, record))
        targets.append(
            backup.BackupTarget(
                bank=bank_key,
                index=slot - first,
                fmt=fmt,
                mt=mt,
                mn=slot,
                label=f"{label} {slot:03d}",
            )
        )
        details.append(
            {
                "index": index,
                "kind": kind,
                "fmt": fmt,
                "mt": mt,
                "mn": slot,
                "slot": slot,
                "first": first,
                "count": count,
                "bank": bank_key,
                "bank_key": bank_key,
                "label": label,
                "target": bank,
            }
        )

    first_detail = details[0]
    unique_labels: list[str] = []
    for detail in details:
        if detail["label"] not in unique_labels:
            unique_labels.append(detail["label"])
    detail_tuple = tuple(details)
    return {
        "rows": rows,
        "explicit": True,
        "kind": first_detail["kind"],
        "kinds": tuple(detail["kind"] for detail in details),
        "fmt": first_detail["fmt"],
        "fmts": tuple(detail["fmt"] for detail in details),
        "mt": first_detail["mt"],
        "mts": tuple(detail["mt"] for detail in details),
        "first": first_detail["first"],
        "count": first_detail["count"],
        "label": ", ".join(unique_labels),
        "labels": tuple(detail["label"] for detail in details),
        "banks": tuple(detail["bank_key"] for detail in details),
        "bank_keys": tuple(detail["bank_key"] for detail in details),
        "slots": [detail["slot"] for detail in details],
        "target": first_detail["target"],
        "planned": planned,
        "targets": tuple(targets),
        "details": detail_tuple,
        "steps": detail_tuple,
    }


def _plan_write_rows(  # noqa: C901, PLR0912, PLR0915
    app: Any, rows: list[Any], *, payloads: dict[int, bytes] | None = None
) -> dict[str, Any]:
    """Plan and validate a stored-slot write without sending anything.

    Returns a dict carrying the planned ``(row, memory number, record)``
    tuples, the target bank details, and the ``BackupTarget`` tuple a
    safety backup must read first.  Raises ``ValueError`` naming the
    first problem (bad selection, locked gate, bad record width/format,
    or a planned slot outside the bank), exactly as ``_write_rows``
    always has.

    Rows carrying a nonempty ``target_bank`` switch the plan to explicit
    mode (:func:`_plan_explicit_write_rows`): every row must then name its
    bank and absolute slot, mixed kinds are allowed in the given order,
    and no slot is ever reallocated.  Unannotated rows keep the legacy
    single-kind, first-writable-bank planning below.
    """
    from tg500 import backup, dumps, messages

    rows = list(rows or ())
    if not rows:
        raise ValueError("nothing to send: the selection is empty")

    refusal = _gate_refusal(app)
    if refusal is not None:
        raise ValueError(refusal)

    device = getattr(app, "device", None)
    if device is None:
        raise ValueError("no device; nothing sent")

    if any(bool(getattr(row, "target_bank", None)) for row in rows):
        return _plan_explicit_write_rows(app, rows, payloads=dict(payloads or {}))

    kinds = {str(getattr(row, "kind", "")) for row in rows}
    if len(kinds) != 1:
        raise ValueError(f"send needs a single record kind, got {sorted(kinds)}")
    kind = kinds.pop()
    fmt = _kind_fmt().get(kind)
    if fmt is None:
        raise ValueError(f"cannot send kind {kind!r} to a stored slot")
    target = _writable_target(app, kind)
    if target is None:
        raise ValueError(f"no writable stored bank for kind {kind!r}")
    mt = getattr(target, "memory_type", None)
    first = int(getattr(target, "first", 0))
    count = int(getattr(target, "count", 0))
    if mt is None or count <= 0:
        raise ValueError(f"{getattr(target, 'label', kind)} has no stored slots")

    label = getattr(target, "label", getattr(target, "key", kind))
    target_fmt = str(getattr(target, "format", fmt) or fmt)
    if target_fmt != fmt:
        raise ValueError(
            f"{label} holds {target_fmt}, not the selected record format {fmt}"
        )
    payloads = dict(payloads or {})
    # Plan and validate every target before the first write: an overrun
    # must refuse without leaving a half-sent selection behind.
    planned: list[tuple[Any, int, dumps.Record]] = []
    used: set[int] = set()
    sequential = first
    for index, row in enumerate(rows):
        if index in payloads:
            data = bytes(payloads[index])
        else:
            data = bytes(getattr(row, "record", b"") or b"")
        # stored slot: the row's own slot when it is a valid index here,
        # and not already used by an earlier planned row.
        # Otherwise allocate the next unused sequential slot from the bank
        # start, skipping used slots, and never exceed first + count.
        slot = getattr(row, "slot", None)
        if isinstance(slot, bool) or not isinstance(slot, int):
            mn = sequential
        elif first <= slot < first + count:
            mn = slot if slot not in used else sequential
        else:
            # slot outside the valid bank range, fall back sequentially
            mn = sequential
        # Advance past any already-used slots.
        while mn in used:
            mn += 1
        if not first <= mn < first + count:
            raise ValueError(f"{label} has {count} slot(s); refusing to write {mn:03d}")
        used.add(mn)
        try:
            frame = messages.bulk_dump(0, fmt, mt, mn, data)
            record = dumps.parse_dump(frame)
        except ValueError as exc:
            raise ValueError(f"bad record for {kind}: {exc}") from exc
        if record.fmt != fmt:
            raise ValueError(f"bad record format for {kind}: {record.fmt!r}")
        planned.append((row, mn, record))
        sequential = mn + 1

    targets = tuple(
        backup.BackupTarget(
            bank=target.key,
            index=mn - first,
            fmt=fmt,
            mt=mt,
            mn=mn,
            label=f"{label} {mn:03d}",
        )
        for _row, mn, _record in planned
    )
    return {
        "rows": rows,
        "explicit": False,
        "kind": kind,
        "fmt": fmt,
        "mt": mt,
        "first": first,
        "count": count,
        "label": label,
        "target": target,
        "planned": planned,
        "targets": targets,
    }


def _write_rows(  # noqa: C901, PLR0912, PLR0913, PLR0915
    app: Any,
    rows: list[Any],
    *,
    payloads: dict[int, bytes] | None = None,
    prepared: dict[str, Any] | None = None,
    cancel: Callable[[], bool] | None = None,
    safety_backup: Any = None,
) -> dict[str, Any]:
    """Write library rows to stored slots (no asset handling).

    ``prepared`` may carry a plan from :func:`_plan_write_rows` plus its
    ``safety_backup`` (taken by the caller before any other device work);
    when given, neither the planning nor the backup is repeated.

    ``cancel`` (when given) is consulted before the safety backup and
    between records: a truthy answer stops the loop before the next
    write with ``ValueError("cancelled ...")``.  A write already in
    flight cannot be unsent; its inverse stays on the session log, and
    no success status is reported for the partial run.
    """
    from tg500 import backup
    from tg500.undo import WriteSession
    from tg500ed.safety import new_safety_dir

    def _check_cancel(written: int = 0) -> None:
        if cancel is None or not cancel():
            return
        if written:
            message = (
                f"cancelled after {written} record(s); "
                "undo available for the writes already sent"
            )
        else:
            message = "cancelled; nothing sent"
        try:
            app._set_status(message)
        except Exception:
            pass
        raise ValueError(message)

    rows = list(rows or ())
    _check_cancel()
    device = getattr(app, "device", None)
    if prepared is None:
        prepared = _plan_write_rows(app, rows, payloads=payloads)
    kind = str(prepared.get("kind", "") or "")
    label = str(prepared.get("label", "") or "")
    planned = prepared["planned"]
    details = prepared.get("details") or prepared.get("steps") or ()
    explicit = bool(prepared.get("explicit"))
    if safety_backup is None:
        safety_backup = prepared.get("safety_backup")
    if safety_backup is None:
        # A targeted safety copy of exactly the slots about to change; the
        # gate is already armed with the session's full backup, so no second
        # whole-unit dump is needed.  Explicit plans require every named
        # destination to be readable complete; legacy plans keep the
        # tolerant targeted backup they have always used.
        if device is None:
            raise ValueError("no device; nothing sent")
        destination = new_safety_dir("pre-library-send-")
        backup_fn = (
            backup.backup_complete_targets if explicit else backup.backup_targets
        )
        try:
            safety_backup = backup_fn(device, destination, prepared["targets"])
        except Exception as exc:
            raise ValueError(f"safety backup failed; nothing sent: {exc}") from exc
    # After the backup, before the first stored-slot mutation.
    _check_cancel()
    gate = _gate(app)
    _attach_gate(device, gate)

    # Reuse the one shared session so earlier import/init/store inverses
    # remain undoable after a library send.
    shared = getattr(app, "_shared_session", None)
    session = None
    if callable(shared):
        try:
            session = shared(device, gate)
        except Exception:
            session = None
    if not isinstance(session, WriteSession):
        session = WriteSession(device)
        app.session = session
    app.gate = gate
    app.backup = safety_backup
    try:
        app._changed_record_error = ""
    except Exception:
        pass

    #: ``(bank key, slot)`` for every write started, in write order; the
    #: failing slot is included because it is appended before the write.
    started: list[tuple[str, int]] = []
    legacy_bank = str(
        getattr(prepared.get("target"), "key", "") or prepared.get("bank") or ""
    )

    def _record_started() -> str:
        """Write ``changed.json`` beside the backup; return any error."""
        try:
            return backup.record_changed(safety_backup.directory, started)
        except Exception as exc:  # record_changed itself never raises
            return str(exc)

    def _stash_changed_error(error: str) -> None:
        try:
            app._changed_record_error = error
        except Exception:
            pass
        if not error:
            return
        # Append to the status the caller is about to show (a real app keeps
        # it in ``_status_text``); never replace a cancel/failure message.
        current = str(getattr(app, "_status_text", "") or "")
        try:
            app._set_status(f"{current}; {error}" if current else error)
        except Exception:
            pass

    try:
        for position, (row, mn, record) in enumerate(planned):
            # Between records: an in-flight write above keeps its inverse and
            # read-back; a cancel here stops before the next write.  Every
            # earlier iteration wrote exactly one record, so ``position`` is
            # the number already sent.
            _check_cancel(position)
            name = str(getattr(row, "name", "?"))
            record_kind = kind or str(getattr(record, "kind", ""))
            record_label = label
            record_bank = legacy_bank
            if position < len(details) and isinstance(details[position], dict):
                detail = details[position]
                record_kind = str(detail.get("kind", record_kind) or record_kind)
                record_label = str(detail.get("label", record_label) or record_label)
                record_bank = str(detail.get("bank_key", "") or record_bank)
            started.append((record_bank, int(mn)))
            session.write(
                record,
                action=f"library-send {record_kind} {record_label} {mn:03d} ({name})",
            )
    except BaseException:
        _stash_changed_error(_record_started())
        raise
    changed_error = _record_started()
    _stash_changed_error(changed_error)

    n = len(rows)
    dependency_warning = ""
    missing = _missing_library_references(app, rows)
    if missing:
        shown = "; ".join(missing[:2])
        if len(missing) > 2:
            shown += f"; +{len(missing) - 2} more"
        dependency_warning = f" · dependency warning: {shown}"
    changed_suffix = f"; {changed_error}" if changed_error else ""
    try:
        app._set_status(
            f"sent {n} record(s) to stored slot(s); "
            f"safety backup at {safety_backup.directory}; undo available"
            f"{dependency_warning}{changed_suffix}"
        )
    except Exception:
        pass
    result: dict[str, Any] = {
        "label": label,
        "slots": [mn for _row, mn, _record in planned],
        "safety": str(safety_backup.directory),
        "session": session,
    }
    if explicit or details:
        result["explicit"] = True
        result["kinds"] = [
            str(detail.get("kind", "") or "") if isinstance(detail, dict) else kind
            for detail in details
        ] or [kind]
        result["banks"] = [
            str(detail.get("bank_key", "") or "")
            if isinstance(detail, dict)
            else ""
            for detail in details
        ]
        result["bank_keys"] = list(result["banks"])
        result["labels"] = [
            str(detail.get("label", "") or label) if isinstance(detail, dict) else label
            for detail in details
        ]
        result["targets"] = prepared.get("targets", ())
        result["details"] = details
    return result


def _writable_target(app: Any, kind: str) -> Any:
    """First writable, present stored bank of ``kind`` in the profile, or None."""
    profile = _app_profile(app)
    if profile is None:
        return None
    if not bool(getattr(profile, "writes_allowed", True)):
        return None
    for bank in getattr(profile, "banks", ()) or ():
        if str(getattr(bank, "kind", "")) != kind:
            continue
        if getattr(bank, "rom", False):
            continue
        if not getattr(bank, "present", True):
            continue
        if not getattr(bank, "writable", False):
            continue
        if getattr(bank, "memory_type", None) is None:
            continue
        return bank
    return None


class AppWriteGate:
    """Adapt the app's shared ``SessionGate`` to vinsynlib's gate protocol.

    vinsynlib's ``_write_gate_refusal`` calls ``check()`` with no argument and
    reads ``armed``; its ``w`` key calls ``toggle()``.  tg500's
    :class:`~tg500.undo.SessionGate` spells neither that way (``check`` needs
    an action and *raises*, arming needs a backup), so this shim translates.
    A missing or locked gate fails closed.  Nothing here opens a MIDI port.
    """

    def __init__(self, app: Any) -> None:
        self._app = app

    @property
    def armed(self) -> bool:
        gate = _gate(self._app)
        return bool(gate is not None and getattr(gate, "armed", False))

    def check(self, *_args: Any, **_kwargs: Any) -> str | None:
        if not self.armed:
            return "write gate is locked; press w to arm it"
        return None

    def refuse(self, _action: str = "") -> str:
        return "write gate is locked; press w to arm it"

    def describe(self) -> str:
        return "write gate ARMED" if self.armed else "write gate locked"

    def toggle(self) -> bool:
        """Arm a locked gate (with a safety backup) or disarm an armed one."""
        gate = _gate(self._app)
        if gate is not None and getattr(gate, "armed", False):
            try:
                gate.disarm()
            except Exception:
                pass
            return False
        arm = getattr(self._app, "action_arm_write", None)
        if callable(arm):
            try:
                arm()
            except Exception:
                pass
        return self.armed


# Aliases.
WriteGateShim = AppWriteGate
AppGateAdapter = AppWriteGate


class Tg500LibraryPreviewer:
    """vinsynlib ``Previewer`` over the TG500 edit buffer.

    :meth:`preview` loads one record into the (non-store) edit buffer, reads
    it back, and classifies: byte-for-byte agreement is ``PREVIEW_VERIFIED``;
    a differing read-back is ``PREVIEW_MISMATCH`` (first differing offset
    named); a failed exchange is ``PREVIEW_FAILED``; a locked gate, a
    demo/no-port app or an unsupported kind is ``PREVIEW_REFUSED``.  Nothing
    is stored.  When the shared screen's auto-play is on and the load
    verified, a short phrase is auditioned and ``played`` says honestly
    whether it happened.
    """

    def __init__(
        self, app: Any, *, autoplay: Any = None, channel: int | None = None
    ) -> None:
        self._app = app
        self._autoplay = autoplay
        self._channel = channel

    def _autoplay_on(self) -> bool:
        if callable(self._autoplay):
            try:
                return bool(self._autoplay())
            except Exception:
                return False
        screen = getattr(self._app, "screen", None)
        return bool(getattr(screen, "_auto_play", False))

    def _audition_channel(self) -> int:
        if self._channel is not None:
            return int(self._channel)
        try:
            return int(getattr(self._app, "channel", 0))
        except Exception:
            return 0

    def preview(  # noqa: C901, PLR0911, PLR0912
        self, record: bytes, kind: str, play: bool | None = None
    ):
        """Load ``record`` into the edit buffer, read back, classify, audition.

        ``play`` is the shared screen's current auto-play state; when it is
        given it decides the audition, otherwise the adapter's own
        ``autoplay`` setting does.
        """
        from tg500 import dumps, messages
        from vinsynlib.ui.library import (
            PREVIEW_FAILED,
            PREVIEW_MISMATCH,
            PREVIEW_REFUSED,
            PREVIEW_VERIFIED,
            PreviewResult,
        )

        app = self._app
        data = bytes(record)
        kind = str(kind or "")

        refusal = _gate_refusal(app)
        if refusal is not None:
            return PreviewResult(PREVIEW_REFUSED, refusal)
        fmt = _kind_fmt().get(kind)
        if fmt is None:
            return PreviewResult(PREVIEW_REFUSED, f"cannot preview kind {kind!r}")
        device = getattr(app, "device", None)
        if device is None:
            return PreviewResult(PREVIEW_REFUSED, "no device")

        # library stores raw record data; rebuild a bulk dump for the
        # non-store edit buffer (memory type 127, memory number 0).
        try:
            frame = messages.bulk_dump(0, fmt, _EDIT_BUFFER_MT, 0, data)
            target = dumps.parse_dump(frame)
        except ValueError as exc:
            return PreviewResult(PREVIEW_REFUSED, f"bad record: {exc}")

        gate = _gate(app)
        _attach_gate(device, gate)
        sent_len = len(data)
        try:
            # tg500 writes are gated; the edit-buffer load goes through the
            # same armed gate as a stored write (never a stored slot here).
            write = getattr(device, "write_record", None)
            if not callable(write):
                return PreviewResult(PREVIEW_REFUSED, "device has no write path")
            write(target)
        except Exception as exc:
            return PreviewResult(PREVIEW_FAILED, str(exc))

        # read back and compare
        try:
            read_record = getattr(device, "read_record", None)
            if not callable(read_record):
                return PreviewResult(PREVIEW_MISMATCH, "no read-back")
            readback = read_record(fmt, _EDIT_BUFFER_MT, 0)
        except Exception as exc:
            return PreviewResult(PREVIEW_FAILED, str(exc))

        rb_data = bytes(getattr(readback, "data", b"") or b"")
        if rb_data == data:
            verdict_detail = ""
            outcome = PREVIEW_VERIFIED
        elif len(rb_data) != sent_len:
            outcome = PREVIEW_MISMATCH
            verdict_detail = f"length differs (sent {sent_len}, read {len(rb_data)})"
        else:
            outcome = PREVIEW_MISMATCH
            diffs = [str(i) for i in range(sent_len) if data[i] != rb_data[i]]
            verdict_detail = f"differing offset(s) {', '.join(diffs)}"

        if outcome != PREVIEW_VERIFIED:
            return self._preview_result(outcome, verdict_detail)

        if not (self._autoplay_on() if play is None else bool(play)):
            return self._preview_result(PREVIEW_VERIFIED, "")
        try:
            _audition(device, self._audition_channel())
        except Exception as exc:
            note = f"audition failed: {exc}"
            return self._preview_result(PREVIEW_VERIFIED, note, played=False)
        return self._preview_result(PREVIEW_VERIFIED, "", played=True)

    def _preview_result(self, outcome: str, detail: str, played: bool = False):
        from vinsynlib.ui.library import PreviewResult

        return PreviewResult(outcome, detail, played)


# Aliases.
Tg500Previewer = Tg500LibraryPreviewer
LibraryPreviewer = Tg500LibraryPreviewer


def _accepts_keyword(fn: Any, name: str) -> bool:
    """True when ``fn`` accepts ``name`` explicitly or via ``**kwargs``."""
    try:
        parameters = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    if name in parameters:
        return True
    return any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in parameters.values()
    )


def _app_cancel(app: Any) -> Callable[[], bool]:
    """The reviewed path's default cancel: the app's Stop/Esc flag."""

    def _cancelled() -> bool:
        return bool(getattr(app, "_import_cancelled", False))

    return _cancelled


def _app_verify(app: Any) -> str:
    """The app's current sample-verify preference, defaulting to ``full``."""
    return str(getattr(app, "_import_sample_verify", None) or "full")


def _call_library_wave_send_selection(  # noqa: PLR0913 - one call per seam
    app: Any,
    store: Any,
    rows: list[Any],
    *,
    ids: Any,
    sets: Any,
    row_set_digests: Any,
    cancel: Callable[[], bool] | None = None,
    verify: str | None = None,
    on_status: Callable[[str], None] | None = None,
    safety_backup: Any = None,
) -> Any:
    """Call ``librarywavesend.send_selection`` with the seams it supports.

    The real function accepts pre-resolved ``sets`` (so a store resolved on
    the UI thread need not be reopened on a worker); a narrower test double
    that only spells ``(app, store, rows, *, ids=...)`` gets exactly that.
    ``cancel``/``verify``/``on_status`` are forwarded only when the actual
    signature accepts them, so cancellation is never dropped on the way to
    the real sender.  Without an explicit ``cancel``/``verify`` the app's
    Stop flag and sample-verify preference are used.
    """
    from tg500ed import librarywavesend

    fn = librarywavesend.send_selection
    if cancel is None:
        cancel = _app_cancel(app)
    if verify is None:
        verify = _app_verify(app)
    kwargs: dict[str, Any] = {}
    if sets is not None and _accepts_keyword(fn, "sets"):
        kwargs["sets"] = sets
        if _accepts_keyword(fn, "ids"):
            kwargs["ids"] = ids
        if row_set_digests is not None and _accepts_keyword(
            fn, "row_set_digests"
        ):
            kwargs["row_set_digests"] = row_set_digests
    else:
        # The legacy narrow seam always received ``ids=``.
        kwargs["ids"] = ids
    if _accepts_keyword(fn, "cancel"):
        kwargs["cancel"] = cancel
    if _accepts_keyword(fn, "verify"):
        kwargs["verify"] = verify
    if on_status is not None and _accepts_keyword(fn, "on_status"):
        kwargs["on_status"] = on_status
    if safety_backup is not None and _accepts_keyword(fn, "safety_backup"):
        kwargs["safety_backup"] = safety_backup
    return fn(app, store, rows, **kwargs)


class Tg500LibrarySender:
    """vinsynlib ``Sender``: send a library selection to *stored* slots.

    The direct :meth:`send` entry point refuses: a library selection must
    go through the reviewed import flow (target bank, mapping, plan review
    and the named fence) instead of an immediate flat write.  The reviewed
    flow's writer calls :meth:`send_planned`, which keeps the transport
    behaviour: everything is refused (nothing sent) unless the app has a
    real port, is not demo, and the shared ``SessionGate`` is armed.  The
    target slots are planned and validated first; a **targeted safety
    copy** of exactly those records is taken
    (``backup.backup_targets``), not a second whole-unit dump.  Each record
    is written through :class:`tg500.undo.WriteSession` to a writable
    stored slot (read-back verified), and the inverse is kept on
    ``app.session`` for undo.  When the selection has linked wave assets,
    the missing samples/keymaps are sent first and the records are remapped.
    """

    def __init__(self, app: Any) -> None:
        self._app = app

    def send(self, bank: Any) -> None:
        """Refuse a direct send; the reviewed import flow owns writes."""
        del bank
        raise ValueError(
            "library send goes through the reviewed import flow; "
            "press i in the library and use the mapping screen, "
            "then confirm through the plan review and the fence"
        )

    def send_planned(  # noqa: C901, PLR0912, PLR0913, PLR0915 - one planned write
        self,
        bank: Any,
        payloads: dict[int, bytes] | None = None,
        prepared: dict[str, Any] | None = None,
        *,
        ids: Any = None,
        sets: Any = None,
        row_set_digests: Any = None,
        prefer_async_wave: bool = True,
        cancel: Callable[[], bool] | None = None,
        verify: str | None = None,
        sample_verify: str | None = None,
        on_status: Callable[[str], None] | None = None,
        safety_backup: Any = None,
    ) -> Any:
        """Write a reviewed (mapped) selection, using linked wave assets.

        This is the explicit entry point for the reviewed import flow's
        writer; :meth:`send` never reaches it.  ``payloads``/``prepared``
        are forwarded to :func:`_write_rows` for the plain record path.
        Pre-resolved ``ids``/``sets``/``row_set_digests`` (resolved on the
        UI thread) skip the asset probe; ``prefer_async_wave=False`` forces
        the synchronous :func:`librarywavesend.send_selection` path the
        reviewed write worker needs.

        ``cancel``/``verify`` (alias ``sample_verify``)/``on_status`` are
        forwarded to that synchronous path when its signature accepts
        them.  Without an explicit ``cancel`` the app's ``_import_cancelled``
        Stop/Esc flag is consulted, and without an explicit verify mode
        ``app._import_sample_verify`` (or ``"full"``) is used, so the
        reviewed worker -- which supplies neither -- still honours both.
        """
        from tg500ed import librarywavesend

        app = self._app
        effective_cancel = cancel if cancel is not None else _app_cancel(app)
        effective_verify = verify if verify is not None else sample_verify
        if effective_verify is None:
            effective_verify = _app_verify(app)
        if bank is None:
            rows: list[Any] = []
        elif hasattr(bank, "rows"):
            rows = list(getattr(bank, "rows", ()) or ())
        else:
            rows = list(bank)
        if not rows:
            raise ValueError("nothing to send: the selection is empty")

        refusal = _gate_refusal(app)
        if refusal is not None:
            raise ValueError(refusal)

        device = getattr(app, "device", None)
        if device is None:
            raise ValueError("no device; nothing sent")

        store = None
        resolved_ids = ids
        resolved_sets: list[Any] | None = list(sets) if sets is not None else None
        if resolved_sets is None:
            try:
                store = librarywavesend.asset_store_for(app)
                if resolved_ids is None:
                    resolved_ids = librarywavesend.resolve_record_ids(
                        app, rows, library=getattr(self, "library", None)
                    )
                resolved_sets = list(store.sets_for_records(resolved_ids))
            except Exception:
                resolved_sets = []
        if store is not None and not resolved_sets:
            try:
                store.close()
            except Exception:
                pass
            store = None

        # When linked wave assets exist, prefer the app's async wave send
        # (background worker with progress + panel assignment).  Fall back to
        # the synchronous path only when the app lacks the method.  A caller
        # that supplies its safety backup (the reviewed import's fresh
        # preflight backup) always takes the synchronous path, which is the
        # one that can write through that backup instead of a second one.
        if resolved_sets:
            if prefer_async_wave and safety_backup is None:
                start_wave_send = getattr(app, "start_library_wave_send", None)
                wave_kwargs: dict[str, Any] = {"ids": resolved_ids}
                if callable(start_wave_send):
                    if _accepts_keyword(start_wave_send, "cancel"):
                        wave_kwargs["cancel"] = effective_cancel
                    if _accepts_keyword(start_wave_send, "verify"):
                        wave_kwargs["verify"] = effective_verify
                    if on_status is not None and _accepts_keyword(
                        start_wave_send, "on_status"
                    ):
                        wave_kwargs["on_status"] = on_status
                if callable(start_wave_send) and start_wave_send(
                    rows, **wave_kwargs
                ):
                    # The app's worker owns its own store; close the probe.
                    if store is not None:
                        try:
                            store.close()
                        except Exception:
                            pass
                    return None
            # Synchronous send_selection (the reviewed write worker, and
            # CLI / older adapters).
            try:
                result = _call_library_wave_send_selection(
                    app,
                    store,
                    rows,
                    ids=resolved_ids,
                    sets=resolved_sets,
                    row_set_digests=row_set_digests,
                    cancel=effective_cancel,
                    verify=effective_verify,
                    on_status=on_status,
                    safety_backup=safety_backup,
                )
            finally:
                if store is not None:
                    try:
                        store.close()
                    except Exception:
                        pass
            panel_rows = tuple(getattr(result, "panel", ()) or ())
            panel = ""
            if panel_rows:
                shown = ", ".join(
                    f'W{wave:02d} "{name}" {first:02d}-{last:02d}'
                    for wave, name, first, last in panel_rows[:3]
                )
                if len(panel_rows) > 3:
                    shown += f", +{len(panel_rows) - 3} more"
                panel = f" · panel assignment needed: {shown}"
            changed_error = str(
                getattr(result, "changed_error", "")
                or getattr(app, "_changed_record_error", "")
                or ""
            )
            changed_suffix = f"; {changed_error}" if changed_error else ""
            try:
                app._set_status(
                    f"sent {len(rows)} record(s) to stored slot(s); "
                    "samples sent "
                    f"{getattr(result, 'sent_samples', '?')}, "
                    f"reused {getattr(result, 'reused_samples', '?')}; "
                    f"undo available{panel}{changed_suffix}"
                )
            except Exception:
                pass
            return result

        write_kwargs: dict[str, Any] = {}
        if _accepts_keyword(_write_rows, "cancel"):
            write_kwargs["cancel"] = effective_cancel
        if safety_backup is not None and _accepts_keyword(_write_rows, "safety_backup"):
            write_kwargs["safety_backup"] = safety_backup
        elif safety_backup is not None and prepared is not None:
            prepared = {**prepared, "safety_backup": safety_backup}
        return _write_rows(
            app, rows, payloads=payloads, prepared=prepared, **write_kwargs
        )


# Aliases.
Tg500Sender = Tg500LibrarySender
LibrarySender = Tg500LibrarySender

__all__ = [
    "AppGateAdapter",
    "AppWriteGate",
    "AuditionPage",
    "AuditionScreen",
    "AuditionView",
    "LibraryAudition",
    "LibraryAuditionPage",
    "LibraryAuditionScreen",
    "LibraryAuditionView",
    "LibraryPrelisten",
    "LibraryPreview",
    "LibraryPreviewPage",
    "LibraryPreviewScreen",
    "LibraryPreviewView",
    "LibraryPreviewer",
    "LibrarySend",
    "LibrarySendPage",
    "LibrarySendScreen",
    "LibrarySendView",
    "LibrarySender",
    "PrelistenScreen",
    "PreviewPage",
    "PreviewScreen",
    "PreviewView",
    "SendPage",
    "SendScreen",
    "SendView",
    "Tg500LibraryPreviewer",
    "Tg500LibrarySender",
    "Tg500Previewer",
    "Tg500Sender",
    "WriteGateShim",
    "_literal",
]
