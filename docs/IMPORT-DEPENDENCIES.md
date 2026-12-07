# Import dependencies: current behaviour and plan

Status: **report only** for the library performance/multi gap. Nothing in the
plan below is implemented yet.

## What is handled today

### File sources

`tg500.importplan.Planner` resolves dependencies **inside one source**:

1. It reads each performance's four layer pointers
   (`bundle.performance_references`) and each multi's sixteen part pointers
   (`bundle.multi_references`), using the source's profile.
2. It looks the referenced record up in the source by
   `(source_bank, source_number)`.
3. When found, it allocates a target slot (reusing an identical record already
   in the destination by sound digest when possible), resolves nested
   dependencies, and rewrites the parent's pointers to the allocated targets.
4. Dependencies are written before the parent; cycles are refused.
5. A preset/card reference is left alone. A missing internal reference is a
   warning (`… is not in the source; left as is`), not a refusal.

This works when the source container carries the referenced records with the
bank keys those pointers use: a `.G01` bank with its voices and performances,
or a raw/TG500 batch whose voices and performances are both present. A source
that only carries performances gets the warning path and is written with its
old pointers.

### Library sources (`I` → Sysex library)

The library source groups rows by Yamaha kind and builds one `ImportSource`
per kind. Rows get `source_bank = "voice" | "performance" | …`, not the bank
key a performance pointer names (`int1-voices`, `pre1-voices`, `voice3`, …).

Consequences:

- The planner cannot match a performance's pointer to a library row.
- It therefore takes the **missing internal reference** path: a warning and
  the performance is written with its existing pointers.
- Referenced voices are **not** copied and pointers are **not** rewritten.
- The same applies to multis and to whole/append/single library imports.
- The library's `i` send (`Tg500LibrarySender`) also writes the selected
  performance/multi as-is; it does not resolve dependencies.

The plan screen shows the warnings, but the import still succeeds. On a
target whose referenced slots are empty or hold another voice, the imported
performance will point at the wrong sound.

## Plan for dependency-aware library import (not implemented)

### 1. Provenance index

When a library kind is chosen, build an index of the selected library rows by
the original bank/number they came from:

- `SyxRecord.source_label` (bank key or bank name), `source_slot`, `kind`,
  `source_path`, `source_kind`.
- Normalize labels to profile bank keys (`Int1 voices` → `int1-voices`,
  `voice3` → `voice3` for SY85 sources, etc.).
- Key: `(source_bank, source_number, kind)`.

For rows captured live from the unit, `source_label`/`source_slot` already
name the bank and slot. For rows imported from files, the provenance is the
container bank and slot.

### 2. Pull referenced records into the import source

When the user imports **performances** (and later **multis**):

1. Parse each selected row's active pointers with the TG500 profile.
2. Ignore references to preset/card banks that are not writable on the target
   (leave them as-is, as today).
3. For each internal reference, look it up in the provenance index.
4. If found, add that row to the `ImportSource` with
   `source_bank = reference.bank` and a number matching
   `reference.number`, plus `source_profile = "tg500"`. Mark it as a
   dependency in the plan, not a user-selected root.
5. The existing planner then allocates/reuses target slots, rewrites the
   parent pointers, and orders the dependency first.

Ambiguity rule: prefer a row from the same `source_path`/container; then the
most recent row; otherwise ask the user which one to use.

### 3. Missing dependencies

If an internal reference has no library row:

- keep the current warning, and
- add a confirmation that names the missing bank/number and says the
  performance will point at whatever is already in that target slot, or
- offer to cancel. Do not silently import it as a correct bundle.

### 4. The library `i` send

Keep it as the direct, flat send the user asked for. Because it has no
planner, it should **warn** when a selected performance/multi has active
internal references and no matching target digest, rather than pretending the
bundle is complete. Users who need dependency rewriting use `I` → Sysex
library.

### 5. Tests to add with the implementation

- Library with a performance plus the referenced voice: import the
  performance; assert the voice is a dependency step, written first, and the
  rewritten pointer names the allocated target.
- Same performance, voice absent: assert the warning and the confirmation
  path.
- Two library rows with the same provenance: assert the tie-break rule.
- Multi with voice and performance parts: same checks.
- Library `i` send of a performance with a missing internal dependency:
  assert the warning.
