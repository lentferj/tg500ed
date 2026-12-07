# Sample-RAM imports: analysis and plan

Status: **analysis only** (2026-12-07). Nothing in this document is
implemented by the record importer yet.

## Bottom line

- A **voice/performance bank** import is automated, including
  performance→voice dependency rewriting.
- **Samples are a separate memory domain.** The record planner never writes
  wave RAM, and a voice bank does not carry its samples.
- Sending a directory of SDS samples and the `0040SA` keymaps is automated in
  the CLI (`sample-bank-send`, `g01-keymap-send`), but it is not part of the
  TUI bank import and it is not a single transaction.
- A **whole `.G01` bundle including samples** is **not** fully automated:
  - the embedded `SY85WVALL` PCM is decoded for the waveform/keymap
    worksheet but is not converted to SDS and sent;
  - waveform names and the Enable/From/To assignment are panel-only: the
    TG500 ignores `0040WV`;
  - the target's waveform table cannot be read back over MIDI, so the tool
    cannot verify which waveform number holds which samples.
- A **single voice + its samples** is therefore only automatable when the
  required waveform/sample set already exists on the target and the voice's
  wave number is known to match it. A new user waveform needs panel
  assignment/name and then a voice wave-number remap.
- A **performance → voices → samples** bundle is handled only down to the
  voice records. The third level (voice → user waveform → samples) is not
  handled.

## What exists today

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
  It does **not** extract PCM.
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
- There is no documented bulk for the sample→waveform assignment; the
  Ambient/Techno set required panel Enable/From/To and panel names.

## The three cases

### 1. Whole bank including samples

A "voice bank" and a "wave bank" are different things. What can be automated:

- records: the existing planner/import;
- sample **PCM**: `sample-bank-send` from SDS files;
- sample **keymaps**: `g01-keymap-send` from a WVALL.

What cannot be automated today:

- extracting PCM from an embedded `SY85WVALL` (no WVALL→SDS converter);
- waveform names and Enable/From/To (`0040WV` ignored);
- verifying the target's waveform table (no readback);
- tying the three stages into one transaction.

So a `.G01` "whole set" import is a **multi-step workflow**, not one command:
records → samples from SDS → keymaps → panel waveform assignment/names.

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

Today the planner does none of steps 1–5; it writes the voice with its
source wave number. If the target lacks the waveform, the voice points at
nothing useful.

### 3. Performance → voices → samples

The record plan already resolves the performance's layers to voice records
and rewrites the layer pointers. For each imported voice it would then need
the voice→waveform→sample plan above, deduplicated across the performance.

A faithful performance bundle therefore has three levels:

```text
performance
  └─ layers → voices (planner: done)
       └─ wave number → waveform → samples (not done)
```

Without level three, the performance imports correctly but its voices may
reference a user waveform that is absent, unassigned or at a different wave
number.

## Proposed plan (not implemented)

### Phase A — read-only inventory and manifest

1. Probe SDS slots (`sample-info`) and read `0040SA` keymaps.
2. Read the source WVALL waveform table/names/key ranges.
3. Maintain a **local wave-assignment manifest** (wave number, name, sample
   numbers, Enable/From/To) because the target cannot be read back. The
   Ambient/Techno worksheet can seed it; a panel step updates it.
4. Report free sample slots and the source's sample/keymap set.

### Phase B — WVALL PCM extraction

1. Extract each sample's PCM from the WVALL at `+0x2000` using its base and
   frames; decode the rate identity and loop fields.
2. Convert to SDS (16-bit, rate, loop start/end/type) and compare against the
   known `Samples/*.syx` for the Ambient/Techno set.
3. Treat samples 32+ whose loop/end layout is uncertain as "verify against a
   known SDS file or refuse" rather than guessing.

### Phase C — sample dependency planner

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

1. Take a **sample backup** (`sample-backup`) before any wave-RAM write; the
   record gate/backup does not cover wave RAM.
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

- Extend the import plan with a sample section: sample number, rate/frames,
  keymap, target slot, waveform name/number, and a red “panel assignment
  required” row.
- Reuse the `W` window as the source worksheet.
- Strict mode: reuse existing samples/waveforms only; no wave-RAM write.
- Sample mode: append free slots; never promise overwrite.
- Show the sample backup path and the exact panel steps.

### Phase F — tests and hardware validation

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
- **WVALL samples 32+** have an uncertain loop/end layout; they must be
  validated against SDS files, not guessed.
- **`0040SA` name is ignored** and `0040WV` is ignored; names remain
  panel-only.
- **Preset/card voices** may need no samples; card banks may be absent.
- **Performance/multi dependencies** are only as good as the voice→wave
  manifest; a missing user waveform is not detectable from the record alone.

## Relationship to the record importer

The record importer remains the first phase. This plan adds a second,
wave-RAM-aware phase behind the same UI. Until Phase A–D exist, the honest
status is:

- records: dependency-aware;
- samples: separate CLI automation;
- full bundle: not automated.
