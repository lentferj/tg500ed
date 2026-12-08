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

## Not tested here

- The real-unit **end-to-end** sample executor is still fake-device only
  (`tg500.sampleexec`); this run exercised the command mapping pieces above,
  not a single executor call.
- Waveform names and Enable/From/To are panel-only; `0040WV` is ignored and
  the target waveform table is not readable over MIDI.
- Sample 50 is not assigned to a waveform, so a voice using it would need the
  panel assignment before it can sound.
- No Wave Initialize was run; samples 0–49 were not touched.
- No full sample backup was taken; the synthetic sample 50 remains in wave
  RAM.

## Current unit state

- Sample 50: synthetic test sample/keymap present.
- `int1-voices` 56: `Init Vce`.
- `int1-performances` 63: restored `CO Fire`.
- `BulkPr`: off.
