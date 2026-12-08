# Sample-import hardware write tests

Date: 2026-12-08. Branch: `sample-import`. Unit: TG500, port
`ESI M4U XT:ESI M4U XT MIDI 4`, device number 15, channel 2. `BulkPr` was off.
No panel interaction was needed.

The operator's rule for this run: no data is worth a manual backup; the files
already exist. The tools' own safety backups were left in `/tmp/opencode` and
are not required for recovery.

## Results

### 1. SDS sample send — passed

- Built a synthetic 16-bit, 44,099 Hz, 100-word sample, SDS number 50.
- `tg500cli --allow-write --yes sample-bank-send /tmp/opencode/hw-sample50
  --first 50 --last 50`
- The TG500 appended it to the next free slot. `sample-bank-send` verified
  **1/1** by dump-back.
- `sample-info 48..51` afterwards:
  - 048 and 049 unchanged: 16-bit, 36,001 Hz, 50,160 frames;
  - 050 new: 16-bit, 44,099 Hz, 100 frames, loop 0–99 forward;
  - 051 still empty.

### 2. `0040SA` sample keymap — passed

- Built a keymap for sample 50: original key 60, low key 1, high key 127,
  pitch neutral, loop forward, volume 63.
- Sent the 58-byte `0040SA` bulk frame and read it back with
  `read_bulk_frame("0040SA", 0, 50)`.
- Read-back matched the editable fields. The top-key `0x8000` flag differs
  contextually and is ignored by `Keymap.matches`, as documented.

### 3. Voice initialise — passed

- Target: `int1-voices` slot 56, which was `Init Vce`.
- `tg500cli --allow-write --yes init int1-voices 56`
- Read-back: `Init Vce`, `0065VC`, 206 bytes, checksum clean, and the payload
  matched `initial.initial_record("voice", mt=0, mn=56)` byte-for-byte.
- The slot remains `Init Vce`; no user voice was replaced.

### 4. Performance write and undo — passed

- Target: `int1-performances` slot 63, old name `CO Fire`.
- Took a one-record safety copy, armed the shared `SessionGate`, and wrote an
  initial performance through `WriteSession`.
- Read-back: `InitPerf`, 256 bytes, checksum clean, data matched the initial
  record.
- `session.undo()` restored the old record; read-back was `CO Fire` and
  byte-identical to the pre-test data.

### 5. Real-unit executor and `sample-import` — passed

- First ran `tg500.sampleexec.BridgeSampleExecutor` directly with a synthetic
  100-word sample numbered 51. The executor wrote its `NO-BACKUP.txt` marker,
  sent the SDS sample, wrote the `0040SA` keymap and verified both by
  dump-back. The unit appended it to slot 051.
- Then ran the complete CLI path against the Ambient/Techno set:

  ```text
  tg500cli --allow-write --yes sample-import AMBTECNV.G01 \
      --waveform 25 --samples Samples --backup /tmp/opencode/sample-import-hw-20261208
  ```

- Output: `sample 047 -> slot 052`; backup, samples, keymaps and verify all
  `ok`; records `skipped` (no record plan).
- The sample header was renumbered from source 047 to appended slot 052, and
  the executor probed 052 rather than 047. `sample-info 47..54` afterwards:
  - 047 unchanged: 16-bit, 44,101 Hz, 300 frames, loop 3–286 forward;
  - 048 and 049 unchanged: 16-bit, 36,001 Hz, 50,160 frames;
  - 052 new and byte-identical in its header to source 047;
  - 050 and 051 still hold the earlier synthetic test samples.
- This exercises the inventory, free-slot plan, SDS renumbering, open-loop
  send, keymap write and post-batch dump-back verification in one command.

### 6. Records + samples in one transaction — passed

- Temporarily initialised `int1-performances` 63 (`CO Fire`) so the append
  plan had a free performance slot, then ran:

  ```text
  tg500cli --allow-write --yes sample-import AMBTECNV.G01 \
      --records AMBTECNV.G01 --to int1-performances \
      --source-bank perf1 --select 1 --append --samples Samples
  ```

- The plan resolved performance `Proxima` (perf1 001), its dependency voices
  `Callisto` (voice1 008, user waveform 11 / sample 31) and `TriPad`
  (voice1 010, preset wave), then:
  - sent sample 031 to appended slot 053;
  - wrote keymap 053;
  - verified the batch;
  - wrote voice 056, voice 061 and performance 063 **after** verification.
- Read-back: performance 063 `Proxima`; voices 056 `Callisto` and 061
  `TriPad`; voice 056 wave reference bank 3 / number 11; performance 063
  layers point at int1-voices 056 and 061. The sample keymap and data
  verified by dump-back.
- The original performance 063 `CO Fire` was restored from a saved record,
  and voices 056/061 were initialised back to `Init Vce`. Sample 053 remains
  appended (no per-sample delete).

### 7. Clean-state re-import after the waveform-order fix — passed

- Wave Initialize cleared every SDS sample and every `0040SA` keymap (all 64
  slots empty).  `Int1 voices` were already all `Init Vce`.
- Re-imported Ambient/Techno source voices `voice1` 000, 002 and 004 to
  `int1-voices` 000, 001 and 002.
- Read-back:
  - voice 000 `WormMelo`: byte-identical to source with wave `3/0`;
  - voice 001 `RoundPad`: byte-identical; preset wave `0/94`, no samples;
  - voice 002 `BlueWave`: byte-identical to source with wave `3/1`.
- Target samples 000–003 dump back exactly as source samples 030, 027, 028
  and 029, with matching keymaps (org/range/pitch/loop; the initial import
  used volume 63, later normalised to wire attenuation 0 = full volume).
- Target waveform order for the panel: W0 = sample 000 (`MelloOrc`), W1 =
  samples 001–003 (`Synth 10`).
- `backups/wave_state.json` advanced to `next_waveform: 2`.

## Not tested here

- Waveform names are panel-only; `0040WV` is ignored and the target waveform
  table is not readable over MIDI.
- `panel-assign` is the same switch sequence that was run on 2026-12-06 for
  W00-W25. It was not re-run in this branch because those assignments are
  already present; its dry-run sequence is unit-tested.
- Samples 50–53 are not assigned to a waveform, so a voice using one of them
  directly would need panel assignment before it can sound.
- No Wave Initialize was run; samples 0–49 were not touched.
- No full sample backup was taken; the adapter wrote a `NO-BACKUP.txt`
  marker, and the source files / SDS backup remain the recovery source.

## Current unit state

- Samples 50 and 51: synthetic executor test samples/keymaps present.
- Sample 52: copy of Ambient/Techno source sample 47 with its keymap.
- Sample 53: copy of Ambient/Techno source sample 31 with its keymap.
- Samples 0–49: unchanged.
- `int1-performances` 63: restored `CO Fire`.
- `int1-voices` 56 and 61: restored `Init Vce`.
- `int1-performances` 63: restored `CO Fire`.
- `BulkPr`: off.
