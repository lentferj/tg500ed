# Import dependencies

Status: implemented for library imports through `I` and for the library
screen's `i`. Both go through the reviewed import flow described below;
there is no flat send from the library screen.

## File sources

`tg500.importplan.Planner` resolves dependencies **inside one source**:

1. It reads each performance's four layer pointers
   (`bundle.performance_references`) and each multi's sixteen part pointers
   (`bundle.multi_references`), using the source's profile.
2. It looks the referenced record up by `(source_bank, source_number)`.
3. When found, it allocates a target slot (reusing an identical record already
   in the destination by sound digest when possible), resolves nested
   dependencies, and rewrites the parent's pointers to the allocated targets.
4. Dependencies are written before the parent; cycles are refused.
5. A preset/card reference is left alone. A missing internal reference is a
   warning (`… is not in the source; left as is`), not a refusal.

This includes cross-bank references in a `.G01`: the reader keeps all four
internal voice banks (`voice1`..`voice4`) and both performance banks
(`perf1`/`perf2`) in one `ImportSource`, each record with its own
`source_bank`. A `perf1` layer that points at `voice3` is found by
`(voice3, number)` even though it is a different bank. The target mapping is
`voice1`/`voice3` → `int1-voices`, `voice2`/`voice4` → `int2-voices`; slots are
allocated and the layer pointer is rewritten. Preset (`pre…`) and card
(`card…`) pointers are external and stay as they are.

## Library sources (`I` → Sysex library)

The library source groups rows by Yamaha kind and builds one `ImportSource`
per kind. It now pulls dependencies too:

1. **Provenance index.** Every importable library row that carries a
   `source_label` and `source_slot` is indexed by
   `(normalised bank key, source slot, kind)`.
   - `voice1`..`voice4`, `perf1`/`perf2` stay as they are (SY85 provenance).
   - TG500 bank names/keys (`Int1 voices`, `int1-voices`, …) are normalised
     to the profile bank key.
   - A row with no provenance is not indexed; its references fall back to the
     missing-reference warning.
2. **Root profile.** A row read from a `.G01`/`.G02` container is interpreted
   with the SY85 pointer encoding; other rows use TG500. This decides which
   bank keys the performance/multi pointers name.
3. **Dependency pull-in.** For each selected performance/multi root, the
   builder parses its active pointers and appends the matching library row as
   a hidden `SourceRecord` with `source_bank` and number set to the
   reference. Performance dependencies are followed recursively. The existing
   planner then allocates/reuses target slots, writes dependencies first and
   rewrites the parent pointers.
4. **Tie-break.** If several library rows carry the same provenance, prefer a
   row from the same `source_path` as the parent, then the newest row id.
5. **Missing references.** The plan warning remains, and for a library import
   a confirmation names the missing bank/number before the plan is shown.
   Confirming shows the plan (pointers will point at the target's existing
   slots); cancelling returns to the mapping or target chooser.

`SourceRecord.favourite` carries the library row's favourite flag, which the
mapping table's `F` filter uses. The mapping table's `non-ROM` column counts a
performance's active layers that address a non-ROM voice (`int…`/`voice…` or
`card…`), i.e. the dependencies an import can try to pull in; preset `pre…`
layers are ROM and are not counted.

## Performance pre-listen

The selective-import mapping table has two pre-listen keys for performances:

- **`l` — strict (default).** Resolve the layer dependencies with the same
  planner. A dependency may use a free target voice slot or an existing target
  record with the same sound digest. If neither exists, nothing is written and
  the status says how to use `L`.
- **`L` — overwrite.** If strict allocation cannot find a free slot, borrow a
  writable slot (preferring an `INIT`/blank name, then the highest slot),
  overwrite it for the audition, and restore the old record from the shared
  session's undo log afterwards. A crash still leaves the arm backup on disk.

Both paths:

1. require an armed gate (`w`),
2. write only the dependency voices, not stored performance slots,
3. rewrite the performance's pointers in memory,
4. load the rewritten performance into the performance edit buffer and verify
   the read-back,
5. audition the phrase (auto-play is forced for this explicit pre-listen),
6. undo every temporary voice write and report how many were restored.

They do not store the performance; the edit buffer remains the previewed
performance. The unit must be in performance play for the audition to reflect
it. The library screen's own `l` remains the byte-level edit-buffer preview;
use `I` → Sysex library → performance → `l`/`L` for the dependency-aware
pre-listen.

## The library `i` send (reviewed import)

`i` no longer flat-sends. `Tg500LibraryScreen.action_send` hands the visible
rows (the current view after its filters, in id order) to
`Tg500edApp.request_library_import`, which:

1. refuses on the library screen before any screen opens when the library
   screen is not active, an import is already running, the write gate is not
   armed, or the session is demo / has no port; an empty or mixed-kind view
   is refused by the library screen itself;
2. builds the dependency-aware `ImportSource` with
   `_library_import_records`, the same builder the `I` library flow uses, and
   probes the selection for linked wave assets;
3. offers the compatible writable target bank and reads the destination bank
   first (names and payloads, via `tg500.importplan.snapshot(..., banks=...)`)
   before opening the mapping;
4. opens the two-pane `ImportSingleScreen` mapping; only assigned rows are
   imported;
5. opens the resolved `ImportPlanScreen` review (current/state columns and
   counts); `ctrl+s` there accepts the review only and writes nothing;
6. opens the named arm-then-fire `ImportFenceScreen` (`a` arms, `w` fires);
   only after the fence fires does anything write.

Performance/multi dependency pull-in and pointer rewriting are unchanged:
they still come from `_library_import_records` and `tg500.importplan.Planner`
(the historical note: pointer rewriting has always come from the planner).

`Tg500LibrarySender.send` now refuses outright; `send_planned` is the internal
transport the reviewed writer calls. A wave-linked plan is routed through
`librarywavesend.send_selection` after the fence with **every approved step**
— roots and pulled-in dependencies, mixed kinds, in plan order — as an
explicit row carrying its planned `target_bank`/`slot` and payload; see
"Wave execution" below. Only a plan with no linked wave set on any step
uses the plain record loop.

### Review states

`tg500.importreview.classify` assigns each step one state:

- `unassigned` — no destination slot; nothing may be written;
- `write` — the destination slot is empty;
- `overwrite` — the destination holds a name for which
  `holds_named_program` is true;
- `identical` — at review time, the final bytes equal the reviewed
  destination bytes. This is a comparison of bytes only: a differing name
  field with equal bytes is still `identical`. The review classification
  alone never skips a write at execution time: the fresh preflight below
  re-reads the target and decides the skip from those fresh bytes;
- `refused` — the caller already knows the record may not go into the slot.

The `INIT`-name rule (`INIT` or `INIT …`, bounded prefix) is
display/allocation-only: it decides between `write` and `overwrite` in the
review. The fence lists every destination regardless.

### Destination snapshot and backup completeness

A bank that was not read is never treated as free: `Destination.unread`
records it and `Planner._allocate` raises
`destination bank '...' was not read`.

`tg500.backup.backup_complete_targets` raises `BackupError` naming any
timeout-skipped target — a destination that cannot be read back must not be
overwritten. `backup_targets`/`backup_all` semantics are unchanged.
`librarywavesend.send_selection` preflights the record writes and takes its
one required backup with `backup_complete_targets` before the first sample
byte is sent.

Explicit drum banks: `snapshot(..., banks=[...])` may additionally name
`int1-drum`/`int2-drum`. Each is then read directly as its single
`FMT_DRUM` record at absolute slot 63 (memory types 0 and 3 respectively)
and lands in the destination under slot 63 — profile geometry
`first=63`/`count=1` — so a drum root plans into that read slot. An
explicit drum bank that is ROM, absent, read-only, or wrongly shaped
(format, first slot, count, memory type) is refused before anything is
read. The default snapshot sweep is unchanged and still does not read
drum banks (`tests/test_review_drum_snapshot.py`).

### Fresh destination validation before any mutation

After the fence fires and before the wave sender, the sample phase or any
record write, `_fresh_destination_preflight` takes a complete targeted
backup (`backup_complete_targets`) covering **exactly every planned
`(bank, slot)` target** — full coverage of the plan's targets, not a
whole-bank sweep — parses every entry back from the backup directory
(checksum and format/memory-type/slot must match the expected target),
and requires the fresh entry set to equal the planned target set. A
failed, incomplete, malformed or out-of-range fresh read refuses the
whole import with nothing written, retaining the fresh backup on disk.

Where the reviewed snapshot holds a payload for a planned target, it must
equal the fresh bytes: any byte drift — including a same-name body
change — refuses the import (`destination changed since review …;
re-plan and review again`) with zero sample/record mutations. A target
with no reviewed payload has no baseline to drift from; the fresh read is
its baseline. The `identical` skip is decided only from the fresh
payload: a step whose planned bytes equal the fresh bytes is skipped
with zero dumps, while a step that was `identical` at review but has
since changed is refused, never skipped from stale reviewed bytes
(`tests/test_review_destination_freshness.py`).

### Writer

The writer skips steps that are `identical` against the **fresh**
preflight payload (no dump is sent for them), keeps the planner's
dependency order, and reports written/identical/failed/unattempted
counts. Cancelling at the fence returns to the review of the same plan;
cancelling at the review returns to the mapping or target chooser.

### Wave execution: every approved step, at its planned bank

When any step of a reviewed library plan carries a linked wave set, the
**whole approved plan** goes through the wave sender: `_library_wave_write`
builds one explicit row per step — roots and pulled-in dependencies,
mixed kinds, plan order — each with its planned `target_bank`/`slot` and
planned payload, and hands them to `Tg500LibrarySender.send_planned(...,
prefer_async_wave=False)`, i.e. the real `librarywavesend.send_selection`
and record writer. Dependencies therefore write before their parents at
their planned targets (an Int2 voice dependency writes Int2 slot 4 at
memory type 3, never Int1), parent pointers carry the planner's rewrite,
and each voice's user-wave reference is remapped per row by the sender.
Only assets linked to this plan's steps are sent: a subset import sends
only the approved steps' assets, never an unassigned root's set.
Explicitly annotated rows in `library_send` likewise write exactly at
their named bank/slot in order, with no fallback to the first writable
bank; malformed, ROM, absent, wrong-kind, duplicate or out-of-range
explicit destinations refuse before anything is sent. Unannotated rows
keep the legacy first-writable-bank behaviour
(`tests/test_review_wave_dependencies.py`,
`tests/test_review_explicit_targets.py`).

Source-linked asset identity is retained per step, not re-guessed at
execution: `_library_wave_plan_rows` resolves each step's original
library row by its exact `(source_bank, source_number)` key — identities
frozen at source construction/planning first, then the selected-rows
index for roots, then the exact-kind provenance index for dependencies —
never by name. The frozen `(library id, set digest)` pair stays aligned
with its row, and the write worker never re-opens the library database.
If a wave-linked plan has a step with no resolved library identity/id, or
a user-wave voice whose linked set digest did not resolve, the wave send
is refused before any mutation (`library wave send refused …; nothing
sent`) rather than silently dropping that step to the plain loop. The
plain loop is used only when **no** step of the approved plan resolves to
a linked wave set.

Library roots are `SourceRecord`s with `mn=None` (the row ordinal is
their `index`); sample-phase preparation uses that index, so a user-wave
root reaches plan review with an unresolved-wave warning instead of
failing on `int(None)`. A dependency with an explicit `mn=0` keeps that
value even though its ordinal index differs. Missing linked assets for
an `mn=None` root still refuse at execution, before any session write
(`tests/test_review_sampled_roots.py`).

### Cooperative Stop at safe boundaries

Stop/Esc sets `_import_cancelled`; it is cooperative and takes effect
only at safe boundaries — it does not interrupt a sample or record
transfer already in flight. It is checked before the fresh destination
read and before each targeted read, before any device traffic/inventory
in the wave sender, between sender phases, after the safety backup and
again before the sample executor, inside the executor before each
sample/keymap send, once more in the record writer before stored-record
writes, between records in `_write_rows`, and before each step of the
plain plan loop. A Stop during the sample phase sends no further samples
and no records and commits no device manifest; a Stop after the first
record leaves that record written and undoable (its inverse stays in the
session log) and sends no further records.
`tests/test_review_wave_cancel.py` covers these boundaries against a
synthetic SDS transport; `tests/test_review_destination_freshness.py`
covers cancellation during the fresh sweep.

## Remaining limits

- Rows without provenance (for example a raw `.syx` import into the library)
  cannot be matched to a performance pointer; the missing-reference path is
  used.
- Ambiguous provenance is resolved deterministically (same path, newest), not
  by prompting.
- `_library_wave_write` returns `None` — and the plan is written by the plain
  record loop — only when no step of the approved plan resolves to a linked
  wave set. Once a plan is wave-linked, every step goes through the wave
  sender as an explicit row; an unresolved step identity or linked asset
  refuses the whole send before anything is sent, never a silent
  dependency fallback.
- The reviewed library flow has not had a hardware run. The corrected
  wave-execution, fresh-validation, cancellation and drum-snapshot
  behaviours above are evidenced by synthetic tests only (fake memory/SDS
  devices and patched inventory/executor seams; no real MIDI port), so
  on-unit behaviour is unverified.

## Tests

- `tests/test_library_dependencies.py`: cross-bank G01 voice pull-in, plan
  rewrite, missing-reference plan warning and confirmation.
- `tests/test_library_keys.py`: the library `i` key hands the visible rows to
  `request_library_import`.
- `tests/test_app_library_send.py`: planned-send transport and its dependency
  warning.
- `tests/test_app_import.py`: library source grouping and the source `F`
  filter.
- `tests/test_importreview.py`: review-state classification, including the
  byte-only `identical` rule and the bounded `INIT` prefix.
- `tests/test_importplan.py`: a destination bank that was not read is never
  treated as free.
- `tests/test_backup.py`: `backup_complete_targets` refuses and names a
  timed-out target.
- `tests/test_app_import_write.py`: the writer skips `identical` steps and
  reports written/identical/failed/unattempted counts.
- `tests/test_import_fence.py`, `tests/test_app_import_fence.py`: the named
  arm-then-fire fence.
- `tests/test_review_wave_dependencies.py`: every approved mixed-kind step
  (linked voice dependency before its performance, Int2 targets) reaches the
  real wave sender at its planned bank/slot; subset assets only; unresolved
  dependency asset refuses before mutation.
- `tests/test_review_explicit_targets.py`: explicit bank/slot rows write
  exactly there in order; malformed/ROM/wrong-kind/duplicate/out-of-range
  destinations refuse with nothing sent; unannotated rows keep legacy routing.
- `tests/test_review_sampled_roots.py`: library roots with `mn=None` reach
  review without raising; explicit dependency `mn=0` retained; missing linked
  assets still refuse at execution.
- `tests/test_review_destination_freshness.py`: fresh targeted re-read of
  every planned target; drift (including same-name body change) refuses
  before samples/records; fresh-verified `identical` skip with zero dumps;
  failed/malformed reads and cancellation during the sweep refuse.
- `tests/test_review_wave_cancel.py`: cooperative Stop at safe boundaries on
  the synchronous wave path — before send, during samples, between records;
  already-written records keep their undo inverse, no manifest committed.
- `tests/test_review_drum_snapshot.py`: explicit drum banks read directly at
  absolute slot 63; default sweep still skips drums; unreadable drum banks
  refused before any read.
