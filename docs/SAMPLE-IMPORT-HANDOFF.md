# Sample-import handoff

Date: 2026-12-08. Branch: `sample-import`. Base: `master` untouched.
Status: **the sample/keymap and record path is one transaction, tested and
exercised on the unit; only the panel assignment/name steps remain manual.**

## What was finished

### Library

- `tg500.sampleplan.plan_waveform_samples` — the no-voice entry point.  Select
  whole WVALL waveforms, allocate append slots, dedupe samples, and record
  waveform remaps.  Strict reuse and append policies are both covered.
- `tg500.sampleexec.BridgeSampleExecutor` — the real `ExecutorDevice` over
  `tg500.bridge.Bridge`:
  - open-loop SDS sends with `--gap` pacing;
  - `0040SA` keymap writes with a settle delay;
  - post-batch sample dump-back and keymap dump-back verification;
  - `NO-BACKUP.txt` marker unless a future adapter implements a real backup.
- Executor input helpers:
  - `keymaps_for_plan` builds `0040SA` payloads from the WVALL key ranges at
    full volume (wire attenuation 0);
  - `retarget_samples` renumbers captured SDS headers to the planned target
    slots, which is required because the TG500 appends to the next free slot;
  - `samples_from_image` converts embedded WVALL PCM when no SDS directory is
    supplied.
- Record integration:
  - `tg500.importplan.apply_wave_remaps` rewrites user-bank wave references in
    planned voice payloads;
  - `importplan.unresolved_voice_waves` refuses a record plan that references
    a user waveform the sample plan does not cover;
  - the sample plan is derived from the *resolved* record steps, so a
    performance pulls in exactly its dependency voices.

### TUI

The import plan screen no longer says "review-only".  The planning worker now:

- derives the sample plan from the resolved record steps;
- reads the target sample inventory so target slots start after occupied ones;
- loads `Samples/sampleNN.syx` beside the source file;
- applies wave remaps to the record plan;
- shows the sample/keymap rows and why the phase is unavailable, if it is.

On `ctrl+s` the write worker sends and verifies the samples/keymaps through
`BridgeSampleExecutor`, then writes the records through the existing gated
`WriteSession`.  A failed sample phase aborts before any record is written.
The sample phase is not repeated if only the record phase is retried.

The plan screen's `v` key cycles the sample verification level:

- `full` — dump every sample back and compare header and PCM (default);
- `headers` — probe each slot and compare frames/rate/loop/header only; much
  faster and catches a missing or prematurely interrupted transfer;
- `off` — skip the sample probe entirely; keymaps are still dump-back checked.

The CLI equivalent is `--sample-verify full|headers|off`.

After a successful import with user waveforms, the app offers the panel
assignment directly: position the unit on the printed start screen and confirm.
It drives the same proven switch sequence as `panel-assign`; `A` repeats the
offer later.  No CLI is required for this step.

### Two-disk 1 MB sets

Some sets ship as `Disk1/*.G01` (SY85ALL voices, with an embedded SY85WVALL
directory and the first PCM part) and `Disk2/*.G01` (a wave-only SY85WVALL
file with the remaining PCM).  The decoder now:

- reads the 1 MB sample-record layout (three-byte frame base and sparse sample
  slots such as 20–29);
- infers the waveform-directory bias instead of assuming the 512 KB `0xA904`;
- concatenates Disk2's PCM at its compact `0x400` start.

The CLI auto-detects the same-named disk under a sibling `Disk*` directory,
or takes `--wave-disk2 FILE`.  The TUI does the same and asks for the embedded
PCM rate when there is no `Samples/` directory.

### Multiple import runs

A clean wave RAM is not enough by itself: each source set starts its waveform
numbers at zero, so a second run would overwrite the first one's waveform
references.

- The TUI keeps a `next_waveform` counter in `wave_state.json` under
  `backups/` (or beside an absolute `config.toml`).  It resets to 0 when the
  sample inventory is empty, and
  advances by the number of sampled waveforms after a successful sample
  phase.  The import plan warning names the target range and the exact
  `panel-assign` command, e.g.
  `W26-W51; run tg500cli panel-assign FILE --waveform-offset 26 starting on
  W25 Assign`.
- The CLI has the same explicit knob: `sample-import --waveform-offset N`
  and `panel-assign --waveform-offset N`.  The referenced waveforms are placed
  in a **dense** block starting at `N` in the order the sample plan allocated
  the samples, because the panel sequence always enables consecutive waveform
  numbers and sets `From` to the next free sample.

This is the intended clean-start flow:

1. Wave Initialize / clear the Int1 voice bank on the panel.
2. Import the first source normally (`waveform base 0`).
3. Run the printed `panel-assign` command on the panel.
4. Import the next source; the stored counter makes its voices point at the
   next free waveform block.
5. Repeat; waveform names remain the only manual panel step.

### CLI

```text
tg500cli sample-import IMAGE [--waveform N ...] [--samples DIR] [--period-ns N]
                             [--volume 0..127] [--backup DIR] [--gap 0.05]
                             [--timeout 2.0] [--plan]
                             --allow-write --yes

tg500cli sample-import IMAGE --records FILE --to BANK
                             [--source-bank BANK] [--select N,...] [--append]
                             [--allow-missing-samples] [--safety DIR]
                             [--samples DIR] [--plan]
                             --allow-write --yes
```

- `--plan` is fully offline: it prints source sample → target slot and exits
  without opening the unit.
- Without `--samples`, embedded PCM is converted using the explicit
  `--period-ns`; the record's pitch offset is relative to the 44.1 kHz base.
- With `--samples DIR`, captured `sampleNN.syx` files are used; every sample
  number also converts from the embedded image.
- The command inventories the unit, plans free slots, renumbers the SDS
  headers, runs the executor and reports every phase.
- `--volume` defaults to 0 (full volume; wire attenuation 0); 127 is silence.
- `--records` is optional: without it the command stops after the samples and
  keymaps; with it, records are written only after verification passes.
- `--waveform` order is preserved when building the dense target waveform
  block.
- TUI cancellation is cooperative: it does not interrupt an in-flight SDS
  upload. It stops after the current sample/keymap or before the record phase.
- It never runs Wave Initialize.

### Tests

- `tests/test_sampleplan.py`: waveform selection, append allocation, strict
  reuse, dedupe, missing waveform.
- `tests/test_sampleexec.py`: keymap building, SDS retargeting, adapter backup
  marker and keymap verification.
- `tests/test_importplan.py`: voice wave remap application and unresolved
  user-wave detection.
- `tests/test_cli_sample_import.py`: offline plan, full orchestrated run with a
  renumbered slot, image conversion, missing source sample, missing
  `--period-ns`, write-gate refusal, volume validation, and a combined
  record+sample run that writes the voice/perf only after verification.
- `tests/test_panelseq.py`: the proven assignment sequence, dry-run output and
  remote-switch frames.

Gate: **1906 passed, 35 skipped**, `make check` green.

## Real-unit results

Unit: TG500, port `ESI M4U XT:ESI M4U XT MIDI 4`, device number 15,
`BulkPr` off.

1. Synthetic sample 51 sent through `BridgeSampleExecutor`; appended to slot
   051, keymap written, both verified by dump-back.
2. Full CLI run on waveform 25 of the Ambient/Techno set:

   ```text
   tg500cli --allow-write --yes sample-import AMBTECNV.G01 \
       --waveform 25 --samples Samples --backup /tmp/opencode/sample-import-hw-20261208
   ```

   Source sample 047 was renumbered to target slot 052; backup, samples,
   keymaps and verify all succeeded. `sample-info` confirms slot 052 matches
   source 047 (16-bit, 44,101 Hz, 300 frames, loop 3–286).
3. Combined record + sample run on performance `Proxima`:
   - sample 031 appended to slot 053 and keymap 053 verified;
   - voice 056 (`Callisto`, wave 11) and voice 061 (`TriPad`) written;
   - performance 063 (`Proxima`) written and its layers pointed at 056/061;
   - original `CO Fire` performance and `Init Vce` voices restored afterwards.

Samples 0–49 were untouched.  No Wave Initialize was run.  Details:
`docs/SAMPLE-IMPORT-HARDWARE.md`.

## Remaining work

### Panel steps

- Waveform Enable/From/To assignment is integrated as
  `tg500cli panel-assign FILE`; it reproduces the sequence proven on the unit.
  The panel must start on the Assign screen immediately before the first
  waveform, and there is no readback.
- Waveform names remain manual.  `0040WV` is ignored by the TG500 and the
  target waveform table is not readable over MIDI.
- Because samples 50–53 are test samples that are not assigned to a waveform,
  a voice using them cannot sound until the panel assignment is done.

### Product gaps that are not panel work

- **SIMM/volatile variants keep absolute bases.** They are read relative to
  the image's lowest base; a last sample that runs past the shipped Disk2 is
  refused rather than truncated. The non-volatile variants fit and convert.
- **No per-sample delete.**  Wave RAM rollback is all-or-nothing: Wave
  Initialize followed by re-send, or append-only cleanup by the operator.
- **No real sample backup** in the adapter.  The marker is deliberate for this
  run because the source files already exist; use `tg500cli sample-backup`
  when a wave-RAM dump is wanted.

## Library sample assets

The `sample-library` branch stores sample data beside sysexdb and sends only
what the unit is missing. The design and its gaps are in
`docs/SAMPLE-LIBRARY-PLAN.md`.

- A `wave_assets.sqlite` sidecar sits beside the library; samples, keymaps and
  whole wave sets are content-addressed, so identical bytes are stored once.
- Importing a `.G01`/`.G02` (or a file with a sibling `Samples/` directory or
  an embedded `SY85WVALL` tag) into the library captures and links its set.
  Linked rows show `(s)` and the `A` key opens the sample/waveform detail.
- `i` sends the selection; a wave-aware send hashes every occupied sample slot,
  uploads only the missing samples, rewrites keymaps, remaps voice wave
  numbers, writes the records, then offers the panel sequence. The status
  line reports samples sent and reused.
- CLI: `tg500cli library-assets capture FILE [--period-ns N] [--samples DIR]`,
  `library-assets stats`, `library-assets sets`, and
  `library-assets backup DIR` (library + sidecar + device state).
  `db-import` captures assets by default; `--no-samples` skips it.
  In the library window, `B` takes the same backup into `backups/safety/`.
- The device manifest is `wave_device_state.json` beside the sidecar. It is a
  cache for waveform bases, never the authority for sample reuse.

Embedded PCM is stored at the wave memory's 44.1 kHz base period and the
record's pitch offset is written into the keymap; a sibling `Samples/`
directory's SDS headers still win, and `--period-ns` overrides the base. The base+pitch path
still owes one hardware A/B check. There is no library restore command, and
`db-send` still writes records without samples.

## Review checklist

- Re-run `make check` (green at the recorded count above).
- Review the real-unit state in `docs/SAMPLE-IMPORT-HARDWARE.md`.
- The record+sample transaction and wave remap are implemented; review the
  combined CLI path and its real-unit result.
- The panel worksheet for the current set is generated by
  `tg500cli g01-waves FILE --panel`.
