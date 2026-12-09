# Sample-RAM imports: analysis and plan

Status: the analysis is **implemented in the library, a real-unit executor,
the CLI and the TUI import plan** as of 2026-12-08 on branch `sample-import`
(`tg500.wvall`, `tg500.sampleconvert`, `tg500.sampleplan`,
`tg500.sampleexec`). `tg500cli sample-import` ran end to end on the unit and
panel assignment remains manual.

## Bottom line

- A **voice/performance bank** import is automated, including
  performance→voice dependency rewriting.
- **Samples are a separate memory domain.** The record planner never writes
  wave RAM, and a voice bank does not carry its samples.
- Samples are now **planned and modelled in-library** (`tg500.sampleplan`),
  and a WVALL sample can be **converted to SDS** for every sample number
  (`tg500.sampleconvert`). Undecodable fields are refused.
- Sending a directory of SDS samples and the `0040SA` keymaps is automated in
  the CLI (`sample-bank-send`, `g01-keymap-send`), and `sample-import` runs
  both phases plus verification as one transaction. It is not yet part of the
  TUI bank import.
- A **whole `.G01` bundle including records and samples** is still **not one
  transaction**: the sample/keymap half is `sample-import`, the record half is
  `import`, and the record importer does not send samples. The embedded PCM
  can be converted for every sample number with an explicit `--period-ns`;
  the base is a 256-word address, not a 24-bit value.
- The target's waveform table **cannot be read back over MIDI**, so the tool
  cannot verify which waveform number holds which samples.
- Waveform Enable/From/To is driven by the proven `panel-assign` switch
  sequence. Waveform names remain panel-only: the TG500 ignores `0040WV`.
- A **single voice + its samples** is therefore only automatable when the
  required waveform/sample set is reusable on the target. A new user
  waveform still needs panel assignment and name, and only then a voice
  wave-number remap.
- A **performance → voices → samples** bundle is planned down to the
  voice→waveform→sample level (`plan_samples_for_records`). The sample and
  keymap half can be run with `sample-import`; the sample plan is still not
  wired into the record write itself.

## What exists today

### Implemented in this branch

- `tg500.wvall`: PCM word extraction (`pcm_words`, signed 16-bit big-endian
  mono from `+0x2000`) and `resolve_period_ns`, which requires an explicit
  `period_ns` for the device import. The record's bytes 1-2 are not a rate
  (byte 2 is the original key); bytes 4-5 are the playback pitch, which the
  keymap keeps when it stores embedded PCM at the 44.1 kHz base.
- `tg500.sampleconvert`: `to_sds_sample(...)` builds an `sds.SdsSample` from
  a WVALL image, a sample number and an explicit `period_ns`. Every sample
  number uses the same layout; the base is a 256-word address and the PCM is
  read relative to the image's lowest base. Undecodable fields are refused
  with `SampleConvertError`.
  `sample-import` uses it when no captured SDS directory is supplied.
- `tg500.sampleplan`:
  - `Manifest` (schema version 1, JSON round-trip, `panel_assignment`
    starting at `"unknown"`), `inventory`, `select_free_slots`,
    `free_slot_report`, `manifest_from_image`;
  - `parse_voice_wave` (bank at payload offset 119, 14-bit wave number at
    120-121), `source_waveform`, `voice_source_waveform`;
  - `SamplePlan`/`PlannedSampleSend`, `plan_sample_voices`,
    `plan_samples_for_records`, `plan_waveform_samples` (the no-voice CLI
    entry point);
  - a strict (reuse only) and an append (free slots) policy, sample and
    waveform deduplication, and wave-number remaps.
- `tg500.sampleexec`: the phase/result model (`PhaseResult`,
  `ExecutionResult`, `PHASE_*`, `STATUS_*`) and `execute_sample_import`,
  which drives an `ExecutorDevice` protocol. `BridgeSampleExecutor` is the
  real adapter over `tg500.bridge.Bridge`; the executor itself never runs
  Wave Initialize. `keymaps_for_plan`, `samples_from_image` and
  `retarget_samples` build and renumber the executor's inputs.
- UI: the import preview shows sample/keymap rows and a red "panel
  assignment required" row; the `W` Wave RAM window builds a source manifest
  and shows the free sample slots. The import plan now sends the prepared
  samples/keymaps before the records; `ctrl+s` runs both phases.
- `docs/SAMPLE-IMPORT-EXECUTOR.md` maps the executor phases onto real CLI
  commands and records the real-unit result.

### Records

- `tg500/importplan.py` resolves performance→voice and multi→voice/
  performance references, allocates or reuses target slots, rewrites the
  pointers, and writes dependencies first. `I` in the TUI uses the same
  planner; library sources pull provenance-matched dependencies.
- `0065VC` voice payload offsets `119` and `120–121` hold the wave memory
  bank and 14-bit wave number. A voice therefore names a **waveform**, not a
  sample.
- The planner does not inspect the wave bank/number of an imported voice.

### Samples

- `tg500/sds.py` implements SDS header/data/request, ACK/NAK/WAIT, 7-bit
  packing and 16-bit coding.
- `tg500/wvall.py` decodes the embedded `SY85WVALL`:
  - 64 waveform names,
  - 64 sample-present flags,
  - waveform table (which sample group belongs to which waveform),
  - 48 sample records (original key, key range, base, loop, frames).
  It extracts the PCM words on request (`pcm_words`) but not its rate.
- CLI:
  - `sample-info` probes SDS headers (numbers, bits, rate, frames, loop),
  - `sample-backup DIR` dumps occupied samples to `.syx` + manifest,
  - `sample-bank-send DIR` sends SDS files in number order, appending to the
    next free slot, verifying after the batch,
  - `sample-send` sends one SDS sample with a pre-send backup and dump-back
    verification,
  - `g01-waves FILE` prints the WVALL waveform/sample/key-range worksheet,
  - `g01-keymap-send FILE` sends the 48 `0040SA` keymaps from the WVALL and
    verifies them.
- The TUI `W` window is read-only: it reads `0040SA` keymaps and SDS headers
  and displays the WVALL worksheet. It writes nothing.

### Hardware behaviours that constrain the design

- Sample receive **appends**; it does not overwrite a requested sample
  number. After Wave Initialize, sending 0,1,2,… makes the slots line up.
- Open-loop SDS is accepted (no panel confirmation needed).
- Pacing matters: 0.05 s between packets; verify after the batch, not
  between samples (a dump request interrupts the receive).
- BulkPr blocks bulk dumps (voices/performances); it does not change the fact
  that `0040WV` is ignored. Whether BulkPr affects SDS should be measured
  before an automated run.
- `0040SA` carries per-sample key/original key/pitch/loop/volume. The name
  field is ignored by the TG500.
- `0040WV` (waveform name/From/To) is ignored on this unit; the target's
  waveform names and assignments are not readable or writable over MIDI.
  `panel-assign` drives the proven Enable/From/To sequence; names are manual.
- There is no documented bulk for the sample→waveform assignment; the
  Ambient/Techno set required panel Enable/From/To and panel names.

## The three cases

### 1. Whole bank including samples

A "voice bank" and a "wave bank" are different things. What can be automated:

- records: the existing planner/import;
- sample **PCM**: `sample-bank-send` from SDS files;
- sample **keymaps**: `g01-keymap-send` from a WVALL.

What cannot be automated today:

- sending records and samples in one command (`sample-import` covers samples
  and keymaps; `import` covers records);
- waveform names (`0040WV` ignored; Enable/From/To has `panel-assign`);
- verifying the target's waveform table (no readback);
- tying the three stages into one transaction.

So a `.G01` "whole set" import is a **multi-step workflow**, not one command:
records → samples from SDS → keymaps → `panel-assign` → panel names.

### 2. Single voice + its samples

The voice only stores a wave bank/number. To resolve its samples:

1. read the voice's wave bank (0/1/2/3) and wave number;
2. a preset/card wave (bank 0/1/2) needs no internal samples; a user-RAM wave
   (bank 3) maps to a source WVALL waveform and its sample group;
3. the group's samples are PCM via SDS and `0040SA` keymaps;
4. the target's waveform table is not readable, so the tool cannot prove
   that the target wave number holds that group unless it keeps a manifest
   or the user provides the chart;
5. if the waveform is new, the panel assignment/name is required, and the
   voice's wave number must be remapped after that assignment.

`tg500.sampleplan` implements steps 1–5 as a read-only plan
(`parse_voice_wave`, `voice_source_waveform`, `plan_sample_voices`).
`importplan.apply_wave_remaps` applies the planned target wave number to the
voice payload, and `importplan.unresolved_voice_waves` refuses a record plan
that references a user waveform the sample plan does not cover. The combined
`sample-import --records` path uses both.

### 3. Performance → voices → samples

The record plan already resolves the performance's layers to voice records
and rewrites the layer pointers. The level below it is produced by
`tg500.sampleplan.plan_samples_for_records`, deduplicated across the
performance. `sample-import --records` runs it on the *resolved* record steps,
so a performance pulls in exactly its dependency voices.

A faithful performance bundle therefore has three levels:

```text
performance
  └─ layers → voices (planner: done)
       └─ wave number → waveform → samples (sent before the records)
```

The combined command writes the bundle in one transaction and only writes the
voices/performance after the sample/keymap verification passes. The panel
assignment of a new waveform is still a manual step.

## Implementation status by phase

A-D exist as library code with unit tests; E sends the sample phase from the
import plan;
F has unit tests plus a real-unit `sample-import` run. The CLI writes the
sample/keymap phases as one transaction, but the sample phase is still not
wired into the record write.

### Phase A — read-only inventory and manifest

Status: **Done** — library plus read-only UI.

1. Probe SDS slots (`sample-info`) and read `0040SA` keymaps.
2. Read the source WVALL waveform table/names/key ranges.
3. Maintain a **local wave-assignment manifest** (wave number, name, sample
   numbers, Enable/From/To) because the target cannot be read back. The
   Ambient/Techno worksheet can seed it; a panel step updates it.
4. Report free sample slots and the source's sample/keymap set.

### Phase B — WVALL PCM extraction

Status: **Done** for every sample number with an explicit sample rate. No
CLI subcommand needed for conversion; the corpus comparison test is
`tests/test_sampleconvert_corpus.py`.

1. Extract each sample's PCM from the WVALL at `+0x2000` using its base and
   frames; decode the rate identity and loop fields.
2. Convert to SDS (16-bit, rate, loop start/end/type) and compare against the
   known `Samples/*.syx` for the Ambient/Techno set.
3. Compare every sample against a known SDS file; the Ambient corpus matches
   48/48 after the base decode fix.

### Phase C — sample dependency planner

Status: **Done** — implemented in `tg500.sampleplan` (strict and append
policies, dedupe, remaps), exposed by `plan_waveform_samples`, and wired into
the `sample-import --records` path.

For a selected voice or performance plan:

1. Collect the planned voices and read their wave bank/number.
2. Preset/card waves: no internal samples.
3. User waves: map the source wave number to the source WVALL waveform and
   its samples.
4. Match to the manifest/target: reuse an existing waveform/sample set when
   the manifest says it is there; otherwise allocate free sample slots
   (append order) and plan the SDS + keymap steps.
5. Deduplicate samples/keymaps across all voices.
6. Decide the voice wave numbers: reuse the existing number or remap after a
   new assignment. Record the remap for the voice writes.

### Phase D — two-phase executor

Status: **Done for the sample/keymap/record transaction** —
`BridgeSampleExecutor` and `tg500cli sample-import --records` run backup →
samples → keymaps → verify → records on hardware. Only the panel assignment
and names are outside it. The exact real-unit command mapping is in
`docs/SAMPLE-IMPORT-EXECUTOR.md`.

1. Run a **sample backup** (`sample-backup`) before any wave-RAM write when a
   dump is wanted; the record gate/backup does not cover wave RAM. The
   current adapter writes a `NO-BACKUP.txt` marker because the operator had
   the source files already.
2. Send the planned samples (SDS, 0.05 pacing), then the planned `0040SA`
   keymaps; verify both after the batch.
3. Only after sample/keymap verification, write the record plan (voices,
   performances) with the final wave numbers and existing pointer rewriting.
4. If the record phase fails, the samples remain (append semantics); report
   them as unused or restore the full sample backup. If the sample phase
   fails, do not start the record phase.
5. Require the panel waveform Enable/From/To and names as an explicit,
   reported step; mark the import **incomplete** until the manifest confirms
   them.

### Phase E — UI

Status: **Partial** — sample rows, the panel warning and the free-slot
display are part of the write path: the import plan sends the prepared
samples and keymaps before it writes the records.

- Extend the import plan with a sample section: sample number, rate/frames,
  keymap, target slot, waveform name/number, and a red “panel assignment
  required” row.
- Reuse the `W` window as the source worksheet.
- Strict mode: reuse existing samples/waveforms only; no wave-RAM write.
- Sample mode: append free slots; never promise overwrite.
- Show the sample backup path and the exact panel steps.

### Phase F — tests and hardware validation

Status: **Partial** — unit tests exist and the no-panel `sample-import`
path has run on hardware. The record-plus-sample transaction and the panel
steps remain open.

1. Unit tests: WVALL PCM extraction against the known SDS files; key-range
   mapping; dependency planner deduplication and remaps.
2. Hardware, small set first: one voice + one sample + keymap; verify SDS,
   keymap, panel assignment, and the voice's wave number. Then a
   performance and a multi-sample waveform.
3. Measure BulkPr/SDS interaction, free-slot detection, and failure
   recovery.
4. Corpus tests: WVALL-only `.G01` files versus the SDS sets.

## Risks and open questions

- **No target waveform readback.** `0040WV` is ignored, so the tool cannot
  know the target's waveform names/assignments. A local manifest or a user
  chart is mandatory; otherwise a “correct” voice import cannot be verified.
- **Wave-RAM rollback is all-or-nothing.** Samples append and cannot be
  deleted individually; recovery means Wave Initialize plus re-sending the
  whole set, or restoring everything from a sample backup.
- **Sample slots are finite (64).** A whole-set plan must check free slots
  and the order; the unit appends.
- **WVALL bases are 256-word addresses.** The old 24-bit decode was wrong;
  the SIMM/volatile variants keep absolute addresses and are read relative
  to the image's lowest base.
- **`0040SA` name is ignored** and `0040WV` is ignored; names remain
  panel-only.
- **Preset/card voices** may need no samples; card banks may be absent.
- **Performance/multi dependencies** are only as good as the voice→wave
  manifest; a missing user waveform is not detectable from the record alone.

## Relationship to the record importer

The record importer remains the first phase. The second, wave-RAM-aware phase
is now planned and converted in-library and reviewed read-only in the same UI,
but its sample and keymap writes are not part of the record write. The honest
status is:

- records: dependency-aware;
- samples: planned, converted and sent before the records;
- full bundle: one transaction with `sample-import --records`; panel
  waveform assignment/names remain the only manual phase.
