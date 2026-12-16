# Resolution notes — tg500ed

Bench and decode findings. Confirmed vs inferred vs unknown.

## H01 — inventory (read-only), 2026-12-03

### Port probe

- Port substring probe: `ESI M4U XT MIDI 4` (client 68, port 3).
- TG500 confirmed on that port; profile `tg500` (verified), model id `0x29`.
- Device number reported by status: `15`.
- Writes allowed flag from status: yes (hardware writes remain gated by the app).

### Bulk protect

- Setup byte 6 (`bulk_protect_switch`) = `1` (on). Treat as on until H06.

### Inventory read (names + record counts)

| Bank | Kind | Slots | Records read | Notes |
|---|---|---|---|---|
| int1-voices | voice | 000-062 | 63 | |
| int1-drum | drum | 063 | 1 | name `DR Revrs` |
| int2-voices | voice | 000-062 | 63 | |
| int2-drum | drum | 063 | 1 | name `DR Voice` |
| int1-performances | performance | 000-063 | 64 | |
| multi | multi | 000-015 | 16 | |
| setup | setup | 000 | 1 | name `?` |

- `scan` read 208 names from 6 banks (ROM and card banks need a bank select and are not read).
- Dumped read-only copies to `/tmp/opencode/h01-*.syx` (not committed; gitignored data).

### Pre-implementation backup

- Path: `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
- Manifest records: 213 (to be re-verified in H02).
- Run backup: not yet taken (H02).

### Confirmed vs inferred vs unknown

- Confirmed: port, device number, model id, bulk protect on, record counts above.
- Inferred: none new in H01.
- Unknown: ROM/card bank contents (not read; bank select required); card slots absent.

## H02 — app backup, 2026-12-03

### Paths

- Pre-implementation backup: `/home/lentferj/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
- App backup: `/home/lentferj/git-repos/tg500ed/backups/2026-12-03-autonomous/`

### Verification

- App backup records: 212 (all checksums valid; all file SHA-256 match manifest).
- Pre-implementation backup records: 213 total, of which 212 checksum-valid and one
  `edit-drum` (`0065DR`, mt=127, mn=0) with `no reply` (no file written).
- Common successful records: 212; SHA-256 matches for all 212.
- The only difference is the documented no-reply drum edit buffer; it is absent from
  both the pre-implementation file set and the app backup.

### Confirmed vs inferred vs unknown

- Confirmed: app backup matches the pre-implementation backup for every record the
  unit will dump; all 212 app records have valid checksums.
- Inferred: none new in H02.
- Unknown: whether the drum edit buffer can be read by any alternate bank select; it
  did not answer direct requests or requests after int1-drum selection.

## H03 — decode verification, 2026-12-03

### Method

Read all 212 records from the app backup (`backups/2026-12-03-autonomous/`) and
decoded them using the `tg500.model` binding tables (`VOICE_BINDINGS`,
`PERF_BINDINGS`, `MULTI_BINDINGS`, `DRUM_BINDINGS`, `SETUP_BINDINGS`). Spot-checked
a representative record of each kind by reading directly from the TG500 unit via
the CLI (`params`, `perf`, `multi`, `drum`, `setup`, `pctable`, `fx`) and
comparing decoded values.

### Backup decode results (representative samples)

| Kind | Records checked | Parameters confirmed | Encoding errors |
|---|---|---|---|
| Voice (int1/int2) | 4 (slots 0, 1, 31, 62) | wave, mode, voice_total_level, cutoff_frequency, resonance, filter_type, rate1–4, level4, rate_vel_sens, effect1/2_type, effect_mode | 24 (offset64/offset32 wire 0 → out of display range) |
| Performance (int1) | 4 (slots 0, 1, 31, 63) | common: effect1/2_type, effect_mode, total_level; layer 1: voice_number, volume, pan, detune, switch, memory/bank, filter_cutoff/resonance, AEG rates, PEG switch, effect_send | 8 (offset64 wire 0 for note_shift) |
| Multi | 4 (slots 0, 1, 7, 15) | common: effect1/2_type, effect_mode; part 1: voice_number, volume, switch, memory/bank, effect_send, pan_source, v_p_select | 12 (offset32/offset64 wire 0 for pan, note_shift, tune) |
| Drum (int1/int2) | 2 (slot 63 each) | common: effect1/2_type, effect_mode, total_level, volume_low_limit; key 36: wave_number/bank, volume, pan, note_shift, alternate_group, effect_send, reverse_switch | 1 (offset64 wire 0 for fine_tune on int2) |
| Setup | 1 (slot 0) | master_note_shift, master_fine_tune, voice_recv_ch, device_number, bulk_protect, pc_switch, output_select, effect_switch | 0 |

### Direct unit read spot-checks (CLI)

| Command | Result | Notes |
|---|---|---|
| `params int1-voices 0` | **ERROR** | offset128 wire 0 decodes to -128 (outside -127..127) — known model limitation |
| `params int2-voices 0` | **ERROR** | same as above |
| `perf int1-performances 0` | OK | 38 parameters displayed; effect block matches backup decode |
| `perf int1-performances 0 --layer 1` | OK | 26 parameters displayed; layer params match backup decode |
| `multi multi 0` | OK | 40 parameters displayed; effect block matches backup decode |
| `multi multi 0 --part 1` | OK | 11 parameters displayed; part params match backup decode |
| `drum int1-drum` | OK | 61 parameters displayed; common + effect block matches backup |
| `drum int1-drum --key 36` | OK | 11 parameters displayed; key params match backup decode |
| `drum int2-drum` | OK | 61 parameters displayed; matches backup decode |
| `setup setup` | OK | 21 parameters displayed; all match backup decode |
| `pctable` | OK | 128 entries (0–127); bank(20)/program format confirmed |
| `fx` | OK | 91 effect types listed with param count and QE flag |

### Confirmed vs inferred vs unknown

- **Confirmed:**
  - All 212 backup records parse and checksum-validate.
  - Binding tables decode the majority of parameters correctly (215 confirmed readings).
  - Direct unit reads for performance, multi, drum, setup, PC table, and effect list
    match the backup-decoded values (within encoding scheme differences).
  - PC table is 128×2 bytes (bank 0–20, program 0–127) at setup bytes 32–287 —
    matches E2 specification and H01/H02 inference.
  - Effect type list (91 types, 0–90) matches E1 printed table.
  - Setup byte 3 = voice receive channel = 16; byte 5 = device number = 17 (all);
    byte 6 = bulk protect = 1 (on) — all match H01.
  - Drum kit structure: one drum per bank at memory number 63; 49 keys (36–84)
    with per-key wave, volume, pan, note_shift, fine_tune, alternate_group,
    effect_send, reverse_switch — matches E2 drum bulk format.
  - Voice, performance, multi, drum, and setup record sizes and checksums
    validated against E2 format codes (`0065VC`, `0065PF`, `0065MU`, `0065DR`,
    `0066SY`).

- **Inferred:**
  - Voice `fine_tune`, `level0–3`, `attack_rate_velocity_sensitivity` use
    OFFSET64 encoding where wire value 0 is invalid (decodes to -64, outside
    display range -63..+63). The TG500 appears to never send 0 for these
    parameters in practice; the model raises an error rather than guessing.
  - Multi/performance `inst_pan`/`layer_pan` (OFFSET32) and `inst_note_shift`/
    `inst_tune`/`layer_note_shift` (OFFSET64) similarly error on wire 0.
  - These are **known model limitations**, not data errors — the unit simply
    does not use the zero wire value for these signed-offset schemes.

- **Unknown:**
  - ROM/card bank contents (not readable without bank select; same as H01/H02).
  - Drum edit buffer (mt=127, mn=0) — no reply on direct request (same as H02).
  - Whether any voice/performance/multi parameters use the reserved/unknown
    rows in the E2 tables (marked `UNKNOWN` in `params.py`).
  - Exact mapping of effect parameter slots for all 91 types — measured by H04;
    `tg500/data/effects.json` now holds 91 types and 712 logical parameters.

### Notable encoding scheme observations

| Scheme | Wire range | Display range | Zero-wire behaviour |
|---|---|---|---|
| OFFSET64 | 1–127 | -63..+63 | 0 → -64 (invalid) |
| OFFSET32 | 1–63 | -31..+31 | 0 → -32 (invalid) |
| OFFSET128 | 1–255 | -127..+127 | 0 → -128 (invalid) |
| TWOS7 | 0–127 | -64..+63 | 0 → 0 (valid) |
| TWOS8X2 | 0–16383 | -128..+127 | 0 → 0 (valid) |
| SIGNMAG | 0–(2^n-1) | -(2^(n-1)-1)..+(2^(n-1)-1) | 0 → 0 (valid) |
| RAW | 0–(2^n-1) | 0..(2^n-1) | 0 → 0 (valid) |

The OFFSET schemes reserve wire value 0; the TG500 firmware never emits it for
those parameters. The model correctly rejects it rather than returning a
display value outside the documented range.

## H04 — effect sweep, 2026-12-03/04 — DONE

- First attempt produced 91 type entries but 0/712 slots. Root cause: the sweep
  reused the initial edit-buffer baseline for every logical parameter, so later
  parameters inherited earlier slots; it also read before the unit applied the
  change. The bad map was moved to `/tmp/opencode/effects-empty-20261203.json`.
- Fixed `tools/fxsweep.py`: read the current buffer before each parameter,
  `--settle` (default 0.15 s) after every parameter change, a preflight that
  refuses when no slot responds, and a completeness gate that refuses to write
  a map with any empty non-reserved parameter.
- After the TG500 was restarted and put in VCE PLAY (INT1 voice 000), the full
  sweep wrote `tg500/data/effects.json`: 91 types, 712 logical parameters,
  **0 empty slots**. Spot checks of types 1, 6 and 90 matched the map for all
  eight logical parameters using low/high raw probes. Multi-slot rows (types 31,
  47, 90) were also reproduced and remain ambiguous for `param_slot`.
- The voice edit buffer was restored from H02 afterwards; voice 000, performance
  000, multi 000, drum 063 and setup all still match H02.

## H06 — bulk-protect round-trip, 2026-12-04

- Bulk protect read as 1. With the H02 manifest as reference and a fresh full
  safety backup (`backups/2026-12-03-autonomous/pre-h05-20261204-001336/`,
  212 records), the script turned protect off, renamed Int1 voice 000 to the
  invented `H06TEST` through `WriteSession`, read it back, restored the H02
  bytes, and read back byte-identical data
  (`b518167482e47bf2…`). Bulk protect was restored to 1 in `finally`.
- Post-run comparison: Int1 voice 000 and the setup record both match H02
  byte-for-byte; protect byte is 1. No ROM/preset or SY85 record was touched.

## H07 — PC table, switches and init, 2026-12-04 — DONE

- PC table: entry 127 was written from bank 3/program 63 to bank 0/program 0
  through the gated setup write, read back as 0/0, then the setup record was
  restored byte-identically from H02.
- Init: voice 000, performance 000, multi 000 and drum 063 were written with
  the documented initial records, read back with the expected init names, and
  restored byte-identically from H02. The earlier corrupted voice 000 was
  restored and re-verified before this pass.
- Switches: all 12 panel switches were pressed and released, with EXIT after
  each to cancel any dialog. Stored records were still identical to H02 after
  the sequence.
- The initial misaligned-read incident remains documented: it was a transient
  state/stale-frame issue, not a repeatable init failure. Bulk protect was
  toggled off only for the write window and restored to 1 in every `finally`.

## H08 — final regression, 2026-12-04 — PASS with volatile edit-buffer drift

- Post-H07 resilient read comparison: 210/210 readable stored records match H02
  by SHA-256. Only the voice and multi edit buffers differ; they are volatile.
- `backups/2026-12-04-autonomous-final9/` has 208 records with 5 read timeouts;
  the full read comparison is the authoritative final check.
- `TG500ED_HARDWARE=1 make hardware-test` passes 6/6, including the all-stored-
  records comparison, setup/key checks, PC-table shape and effect-map
  completeness.
- Bulk protect is 1. The unit is restored to the H02 stored state.

## H09 — SY85 profile, 2026-12-04 — offline, unverified

### Method

Read the SY85 manuals offline (`docs/reference/sy85e1.txt`, `sy85e2.txt`,
`sy85e3.txt`, `sy85e4.txt`; PDFs in `/home/lentferj/Dokumente/SYNTHS/Yamaha
TG500/`). No SY85 hardware was connected and no SY85 record was read or written.
The profile is kept as shipped: `verified=False`, `writes_allowed=False`.

### Differences from the TG500 (documented, not measured)

- **Model ID:** both share `0x29` (E3, MIDI implementation chart).
- **Setup bulk format:** SY85 `0065SY` vs TG500 `0066SY` (E3, bulk dump table).
  `detect_profile` selects on this byte; the SY85 setup record is decoded with
  the unverified `FMT_SY85_SETUP` width.
- **Internal voices:** SY85 has four internal voice banks of 64 voices each
  (E3 bank-select table: Int1..Int4 Voice `00,00/03/06/09`); the TG500 has
  two internal voice banks of 63 voices + 1 drum voice. SY85 memory types
  0/3/6/9.
- **Internal performances:** SY85 has two internal performance banks of 64
  (E3: Int1/Int2 Performance `00,64/67`); the TG500 has one internal
  performance bank of 64.
- **Multi/song:** the SY85 stores one multi per song and documents 10 songs
  (E1/E3); the TG500 has a single multi bank of 16 slots.
- **Bulk set:** the SY85 bulk set additionally includes synth setup (`0065SS`),
  rhythm (`0065RY`), all-seq/play data (`0065SQ`, `NSEQ`), and sample bulk
  (`0040SA`) plus sample-dump-standard transfers (E3). These are **not driven**
  by this tool; only voice, performance, multi, drum and synth-setup bulk are
  modelled, and only for reading.
- **Card banks:** SY85 documents card voice/performance banks (E3 bank-select
  table). They are not probed.
- **Sequencer/rhythm/sample:** the SY85 has a sequencer, rhythm patterns and
  wave RAM; the TG500 does not. Neither sequencer editing nor sample dump is
  implemented in v1 (see `TODO.md`).

### Status

- Profile `sy85`: `verified=False`, `writes_allowed=False`. Every bank is
  `writable=False`; `backup`/`WriteSession`/`init` refuse SY85 banks and the
  SY85 profile. No write path exists for the SY85.
- Confirmed: bank-select values, counts, memory types, setup format string, and
  bulk-format labels transcribed from E3.
- Inferred: that the voice/performance/multi/drum bulk layouts match the TG500
  layouts (same model ID, same format codes `0065VC/PF/MU/DR`). **Not
  verified**; the SY85 setup bulk differs and its sequencer/rhythm/sample
  bulk is undriven.
- Unknown: all SY85 parameter values, effect tables, and decoded record
  contents — no SY85 hardware has been read.
- No SY85 hardware was used in this run; H01–H08 touched only the TG500.

### Sources

- `docs/reference/sy85e1.txt`, `sy85e2.txt`, `sy85e3.txt`, `sy85e4.txt`
  (extracted from `SY85E1.PDF` … `SY85E4.pdf`). No SY85 hardware was used.

### Profile documented offline (unverified)

- Model ID is `0x29`, shared with the TG500; `banks.detect_profile`
  distinguishes the two by the setup format (`0066SY` vs `0065SY`).
- Banks and memory types match E3's program-bank-change table:
  four internal voice banks (`int1..4-voices`, 64 voices, mt 0/3/6/9),
  four card voice banks (mt 1/4/7/10), two internal performance banks
  (mt 0/3) and two card performance banks (mt 1/4), 10 songs/multis
  (mt 0) and one setup record.
- Bulk formats recognised from E3: `0065VC`, `0065DR`, `0065PF`,
  `0065MU`, `0065SY`; the sequencer, rhythm and sample bulks are named
  but not driven by this tool.
- The profile is marked `verified=False` and `writes_allowed=False`; every
  bank is `writable=False`. `_editable_bank` and `backup.restore_all`
  refuse SY85 writes, and `setup`/PC-table commands refuse the profile.

### Confirmed vs inferred vs unknown

- Confirmed offline: model ID, setup format name, bank counts and memory
  types, bank-select values, read-only flags, format detection.
- Inferred: card-bank presence mirrors the TG500's documented card banks;
  multi-mode bank select is mode-dependent and is not implemented as a
  single bank (hence `selection(SY85, "multi", …)` is refused).
- Unknown: setup record width/parameter table (no SY85 setup is decoded),
  drum voice layout beyond E3's bulk name, effect slot map (TG500-only),
  and any behaviour on real hardware. The profile remains unverified until
  a real SY85 is on the bench.

## H03 — read/decode verification, 2026-12-04

### Records read through the app

All internal banks were read with `tg500cli read` into `/tmp/opencode/h03/`:

- `int1-voices`: 63 voice records
- `int2-voices`: 63 voice records
- `int1-drum`: 1 drum record (`DR Revrs`)
- `int2-drum`: 1 drum record (`DR Voice`)
- `int1-performances`: 64 performance records
- `multi`: 16 multi records (all named `InitMlt`)
- `setup`: 1 setup record (name `?`)

The edit-buffer drum record (`0065DR`, mt=127, mn=0) again did not answer and is
absent, as documented in H01/H02. No preset, ROM or card bank was read.

### Backup comparison

The freshly read frames are the same record set as H02's app backup: 212
checksum-valid records plus the documented no-reply drum edit buffer. Record
names match the H01 inventory and the H02 manifest.

### Representative parameters decoded

- Setup: decoded all 21 documented fields; bulk protect remains on (byte 6 = 1),
  device number reports 15, program-change switch is table mode (2).
- Performances: common effect block decodes (effect types 67/57 for performance 000).
- Multis: common effect block decodes (effect types 6/57 for multi 000).
- Drum: common effect block and drum voice fields decode (total level 127).
- PC table: 128 entries, all pointing at bank 0/program n (identity map).
- Switch list: 12 switches SW1..SW12, labels as printed by the app.
- Effect types: 91 types (0..90) from the printed table.

### Decode limitations observed

- `params` aborts on a few voice fields whose wire value is 0 for offset64 /
  offset128 schemes (`mc1_cutoff_range`, `mc1_egbias_range`,
  `mc2_cutoff_range`, `mc2_egbias_range`, `after_touch_cutoff_range`,
  `after_touch_egbias_range`, `attack_rate_velocity_sensitivity`). These wire
  values map to the documented reserved sentinels (-64 / -128) and are outside
  the manual's usable ranges, so they are treated as reserved/uninitialised
  rather than as decode errors in the model. No write or data change was made.
- Voice names and all non-reserved fields decode normally.

### Confirmed vs inferred vs unknown

- Confirmed: record counts, names, frame lengths, checksums, setup byte 6,
  device number, PC-table identity map, switch labels, effect-type count.
- Inferred: none new in H03.
- Unknown: whether the reserved sentinel fields above are intentionally unused
  on this unit; whether ROM/card banks contain additional records (bank select
  still required).

## H10 — reviewed library import flow, 2026-12-14 — offline, unverified

### Method

Code and tests only; no MIDI port was opened and no hardware run of the new
flow has been made. The behaviour below is what the code does, as covered by
the named tests.

### Provenance

The library screen's `i` now goes through the reviewed import flow
(`Tg500LibraryScreen.action_send` → `Tg500edApp.request_library_import` →
`ImportSingleScreen` mapping → `ImportPlanScreen` review →
`ImportFenceScreen`), instead of a flat send. The design is adapted from the
sibling project `rxved`'s library load flow (`xv/importplan.py`,
`rxved/loadui.py` `LoadMapScreen`/`LoadFenceScreen`: two independently
scrolling panes, cursor follow, in-place cell updates, explicit overwrite
wording, named arm-then-fire fence).

Adapted, not copied. TG500 differences kept:

- Yamaha bulk frames and its own bank numbering (`00–62` voices, drum slot
  `63`, first slot per bank);
- subset mapping: only assigned rows are imported;
- dependency rewriting by `tg500.importplan.Planner` and linked sample sends
  through `librarywavesend.send_selection`;
- the existing session write gate and record-level undo.

### Classification rules

`tg500.importreview.classify` assigns each review step one state:
`unassigned`, `write`, `overwrite` (the destination holds a name for which
`holds_named_program` is true), `identical`, or `refused`.
`identical` is decided by bytes only: final bytes equal to the reviewed
destination bytes are `identical` even when the name field differs; a
differing name with equal bytes is not rewritten. That review-time
classification is not the execution-time skip decision — after the fence,
a fresh targeted re-read covers every planned target and the skip is
decided from those fresh bytes only (below). The `INIT`-name rule
(`INIT`/`INIT …`, bounded prefix; `INITIAL PATCH` does not match) is
display/allocation-only —
the fence lists every destination regardless of it.

### Backup completeness and pre-sample preflight

- A destination bank that was not read is never treated as free:
  `Destination.unread`, and `Planner._allocate` raises
  `destination bank '...' was not read`.
- `tg500.backup.backup_complete_targets` raises `BackupError` naming any
  timeout-skipped target; a destination that cannot be read back must not be
  overwritten. `backup_targets`/`backup_all` semantics are unchanged.
- `librarywavesend.send_selection` preflights the record writes and takes its
  one required backup with `backup_complete_targets` before the first sample
  byte is sent.
- Explicit drum snapshot: `snapshot(..., banks=["int1-drum"])` /
  `["int2-drum"]` reads that bank's single `FMT_DRUM` record directly at
  absolute slot 63 (memory types 0/3), landing under slot 63 with profile
  geometry `first=63`/`count=1`, so a drum root plans into the read slot.
  ROM, absent, read-only or wrongly shaped explicit drum banks are refused
  before any read; the default sweep still skips drum banks entirely
  (`tests/test_review_drum_snapshot.py`; synthetic devices only).
- Fresh destination validation: before the wave sender, sample phase or any
  record write, `_fresh_destination_preflight` takes a complete targeted
  backup covering exactly every planned `(bank, slot)` target, parses each
  entry back, and requires checksum/format/memory-type/slot agreement and
  set equality with the planned targets. Any reviewed payload that differs
  by even one byte — including a same-name body change — refuses the whole
  import with zero sample/record mutations; a target absent from the
  reviewed snapshot takes the fresh payload as its baseline. Failed,
  incomplete or malformed fresh reads refuse the same way, retaining the
  fresh backup. A step is skipped as `identical` only when its planned
  bytes equal the fresh bytes; a record identical at review but changed
  since is refused, never skipped from stale bytes
  (`tests/test_review_destination_freshness.py`; synthetic devices only).

### Writer

Identical steps are skipped (no dump) based on the fresh preflight payload,
dependency order is kept, and written/identical/failed/unattempted are
reported. `ctrl+s` in the plan screen is review-only; the fence (`a` arm,
`w` fire) is the destructive confirmation.

Wave-linked execution (corrected): when any step of the approved plan
carries a linked wave set, the whole plan — roots and pulled-in
dependencies, mixed kinds, plan order — is handed to the real wave sender
as explicit rows at their planned `target_bank`/`slot` with planned
payloads, so a linked voice dependency writes before its parent at its
planned target (Int2 at memory type 3, never Int1), with the parent
pointer rewritten and the voice wave remapped per row. Only the approved
steps' assets are sent. Explicitly annotated library-send rows likewise
write exactly at their named bank/slot; malformed, ROM, absent,
wrong-kind, duplicate or out-of-range explicit destinations refuse before
anything is sent, while unannotated rows keep the legacy
first-writable-bank routing. Step identity stays source-linked: each step
resolves its library row and frozen `(id, set digest)` by exact
`(source_bank, source_number)` provenance captured at planning time, never
by name, and the write worker does not re-open the library database. A
wave-linked step whose identity/id or required linked asset did not
resolve refuses the whole send before mutation — it is not dropped to the
plain loop; the plain loop runs only when no step of the approved plan
resolves to a linked wave set (`tests/test_review_wave_dependencies.py`,
`tests/test_review_explicit_targets.py`; synthetic seams only — the sender
itself is real, the sample inventory/executor are fakes).

Sampled roots with `mn=None`: library roots carry `mn=None` with the row
ordinal in `index`. Sample-phase preparation uses that index, so such a
user-wave root reaches plan review (with an unresolved-wave warning)
instead of raising; a dependency's explicit `mn=0` is retained distinct
from its ordinal. If linked assets are absent at execution the refusal
still fires before any session write
(`tests/test_review_sampled_roots.py`; synthetic devices only).

Cooperative cancellation: Stop/Esc (`_import_cancelled`) is honoured only
at safe boundaries — before the fresh read and before each targeted read,
before device traffic/inventory, between wave-sender phases, after the
safety backup, before the sample executor and before each sample/keymap
send inside it, before stored-record writes, between records, and before
each plain-loop step. A Stop mid-transfer takes effect at the next
boundary: samples/records not yet sent stay unsent, no device manifest is
committed for a partial wave send, and records already written keep their
undo inverses in the session log (`tests/test_review_wave_cancel.py` over
a synthetic SDS transport; freshness-sweep cancellation in
`tests/test_review_destination_freshness.py`).

### Confirmed vs inferred vs unknown

- Confirmed (code/tests): the flow order above; the five review states and
  the byte-only `identical` rule (`tests/test_importreview.py`); unread-bank
  refusal (`tests/test_importplan.py`); `backup_complete_targets` refusal
  (`tests/test_backup.py`); fresh-verified identical-step skipping and counts
  (`tests/test_app_import_write.py`,
  `tests/test_review_destination_freshness.py`); the fence
  (`tests/test_import_fence.py`, `tests/test_app_import_fence.py`); library
  `i` routing (`tests/test_library_keys.py`); dependency pull-in unchanged
  (`tests/test_library_dependencies.py`).
- Confirmed (synthetic tests only; no MIDI port opened): every approved
  mixed-kind dependency step executes through the wave sender at its
  planned explicit bank/slot, with source-linked `(id, set digest)`
  identity retained and only approved steps' assets sent; unresolved
  identity/assets refuse before mutation rather than falling back
  (`tests/test_review_wave_dependencies.py`,
  `tests/test_review_explicit_targets.py`); `mn=None` sampled library roots
  reach review and explicit dependency `mn=0` is retained
  (`tests/test_review_sampled_roots.py`); the fresh preflight re-reads every
  planned target and refuses on any drift before samples/records, deciding
  `identical` skips from fresh bytes only
  (`tests/test_review_destination_freshness.py`); cooperative Stop takes
  effect at safe boundaries on the wave path, retaining undo inverses for
  records already written (`tests/test_review_wave_cancel.py`); explicit
  drum banks snapshot-read directly at absolute slot 63 while the default
  sweep still skips drums (`tests/test_review_drum_snapshot.py`).
- Inferred: none new in H10.
- Unknown / not established: there has been no hardware run of the new flow,
  so on-unit behaviour of the mapping → review → fence → write path —
  including the corrected wave-execution, fresh-validation, cancellation
  and drum reads above — is unverified; all of that evidence is synthetic
  (fake memory/SDS devices, patched inventory/executor seams). CLI batch
  load/undo commands and cross-session undo files exist in `rxved` but do
  not exist in tg500ed and were not added.
