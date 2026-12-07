# Import dependencies

Status: implemented for library imports through `I`. The library's flat `i`
send stays flat and warns instead of rewriting.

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

## The library `i` send

`Tg500LibrarySender` remains a flat send: it writes the visible selection to
the target slots and does **not** rewrite performance/multi pointers. It now
appends a dependency warning when:

- a selected row is G01-sourced (its SY85 pointers need the planner), or
- a TG500 performance/multi has an active internal reference whose
  provenance is not in the selection.

Use `I` → Sysex library for pointer rewriting.

## Remaining limits

- Rows without provenance (for example a raw `.syx` import into the library)
  cannot be matched to a performance pointer; the missing-reference path is
  used.
- Ambiguous provenance is resolved deterministically (same path, newest), not
  by prompting.
- The flat `i` send warns but does not fix pointers.

## Tests

- `tests/test_library_dependencies.py`: cross-bank G01 voice pull-in, plan
  rewrite, missing-reference plan warning and confirmation.
- `tests/test_app_library_send.py`: flat-send dependency warning.
- `tests/test_app_import.py`: library source grouping and the source `F`
  filter.
