# Sample RAM, wave memory and SY85 disk images — TODO

Status: **sample path complete, panel-only steps remain** (2026-12-08). On
branch `sample-import` the `SY85WVALL` PCM decode, sample conversion, planning
and executor now exist as library APIs plus the `sample-import` CLI command
and a real-unit `BridgeSampleExecutor`. Waveform Enable/From/To is driven by
the proven `panel-assign` switch sequence; names remain panel-only.

## What is known

### Hardware

- The TG500 wave memory is expandable with **one or two SYEMB06 boards**
  (0.5 MB each → 1 MB). This unit has the 1 MB configuration.
- Wave memory is **non-volatile while the backup battery lives**: the manual
  says the long-life battery retains internal voice, performance, multi and
  wave memory when installed. A dead battery loses it.
- `UTILITY → Card → Save` saves internal voices and performances only; it does
  **not** include wave memory.
- Wave Edit exists only when SYEMB06 is installed: Waveform (assign, enable,
  name), Sample (map/key range/level/pitch/loop), Initialize, Sample Dump
  (receive/transmit), Card Load. Up to 64 samples and 64 waveforms.

### MIDI

- The TG500 supports the **MIDI Sample Dump Standard** and the SY99 sample
  bulk dump; both are accepted. Transmission is triggered by a dump request
  (`F0 7E cc 03 ss ss F7`) or by the panel’s Sample Dump.
- SDS gives: sample number, bit depth, sample period, length, loop
  start/end/type, and the data itself.
- SDS does **not** give waveform names, sample→waveform assignment, key
  ranges, levels, pitch or loop settings from the Wave Edit screens.
- There is no documented bulk dump for that wave-utility data. The six bulk
  types are voice, drum voice, performance, multi, setup and sample.
- Documented caveat: sample numbers above `$1f` are said to be handled as
  `$1f` for SDS/SY99 dumps. This must be measured on hardware; the user’s set
  uses numbers 0–47.

### The user’s sample sets

Supplied archives (filenames; kept outside this repository):

- SY85 disks are `.G01` files: ~600–730 KB `SY85ALL` containers, not floppy
  filesystem images and not directly loadable by the TG500.
- The “Ambient + Techno” archives also carry `Samples/sample00.syx …
  sample47.syx`: standard SDS, 16-bit, 22.05 kHz and 44.1 kHz, sample numbers
  0–47, ~499 KB total, plus a keymap/allocation chart.
- “Non-Volatile” vs “SIMM expansion” / “Unexpanded Volatile” are **SY85**
  memory variants. The TG500 only takes SYEMB06 (non-volatile); the SIMM and
  unexpanded variants do not describe TG500 hardware.
- The `.G01` images are what need decoding to understand what a sound set
  actually contains (voices + waves + sample allocation) and whether any of it
  is TG500-compatible.
- Container layout (from SYTG’s `GetG01Data` IL and verified on the supplied
  images): `SY85ALL` is a fixed-offset archive with 64 records of 168 bytes per
  bank, the name at record offset 49:
  - performances: `0x014a`, `0x814a`
  - voices: `0x2bea`, `0x55f0`, `0xabea`, `0xd5f0`
- A `.G01` can also be `SY85WVAL` (e.g. disk 2 of the ProPiano set): a
  wave/sample container, not decoded yet.
- `tg500cli g01-info FILE [--json]` reads the container and lists the bank
  names; `tg500/g01.py` is the reader. Performance records are 168 bytes;
  **voice records are 162 bytes** (the converter copies 162 bytes from either).
- **Voice and performance conversion is implemented**: `tg500cli g01-convert
  FILE --out DIR` writes `PFM1..2.syx` and `VCE1..4.syx` (voice record 63 is
  the drum kit and is skipped). The maps were taken from SYTG’s IL, then
  verified **byte-for-byte** against SYTG’s own conversion for all 64 records
  of both Factory performance banks and records 0–62 of all four voice banks.
- Hardware check: five banks picked at random from the corpus (two
  performance, three voice) were converted and written whole. Every record
  read back identically: 64/64 and 64/64 performances, 63/63, 63/63 and 63/63
  voices. The full pre-test backup was restored (212 records) and verified
  190/190 in the three touched banks; bulk protect ended on.
- Two TG500 behaviours had to be handled. It silently drops performance bulk
  dumps sent back-to-back, so `Bridge.send` now waits out a bulk frame’s wire
  time plus 50 ms for real connections. It also clears bit 4 in four per-part
  performance bytes (payload offsets 85, 128, 171, 214); the converter clears
  those bits so a write read-back compares equal.
- **`.G01` is now an importer source**: `tg500.importer.read_import` recognises
  `SY85ALL`/`SY85SYNALL`, converts each bank to TG500 payloads, and keeps the
  source bank key and profile for dependency resolution. `tg500cli import FILE
  --to BANK --source-bank voice1|perf1 [--select N,...] [--append] [--plan]`
  writes a whole bank, selected records, or appends to free slots.
- **Dependencies are resolved**: a performance pulls in its active layer
  voices; a multi pulls in its active performances/voices. The planner
  allocates or reuses destination slots, rewrites every internal pointer, and
  writes voices before performances before multis. Preset/card references
  that are not in the source are left alone (they may already exist on the
  target); a missing internal dependency is an error.
- **Duplicate masks are reference-aware**: performance fingerprints ignore
  the four layer bank/voice-number pointers, and multi fingerprints ignore
  the sixteen part pointers; switches and v/p select stay significant.
  `tg500cli db-reindex` recomputes existing library digests after a mask
  change. This is the option-1 model: the shared library stays template-level,
  while the import planner is dependency-aware.
- **Hardware check of the dependency rewrite**: `FACT_SET.G01` performance
  `CO Dream` was planned with an empty destination, then written through the
  gated session. It pulled in `AP Grand` (Int1 voice 008) and `SP Space`
  (Int2 voice 001), wrote the performance to Int1 performance 000, and all
  three records read back with **0 differing bytes**. The performance's
  pointers read back as `int1-voices 008` / `int2-voices 001`. The 212-record
  backup was restored and the three slots verified byte-identically; protect
  back on.
- **The TUI uses the same planner**: pressing `i` on a `.G01` preview now
  asks for the source bank and mode (`whole`/`append`/`single`), resolves the
  plan in a worker, shows the dependency/root steps for confirmation, then
  writes voices before performances/multis through the shared `WriteSession`.
- `.G01` sources provide voices and performances only (no multis, no songs).
  `SY85WVAL` decoding remains.
- Corpus check on `SY85_Sound_Disks.zip` (84 containers): 74 `SY85ALL`,
  3 `SY85SYNALL` (same offsets, 64 KB), 3 `SY85SEQ` (songs, out of scope),
  4 `SY85WVALL` (waves). Zero parse errors; full banks decode 64/64 names.
- Wine route for a SYTG reference conversion was tried: SYTG starts under
  Wine Mono but crashes in Krypton Toolkit on
  `System.Drawing.SystemFonts.MenuFont` ("Style Regular isn't supported by
  font Microsoft Sans Serif") before any window appears. Installing native
  .NET Framework 4.8 via winetricks was attempted but its download was too
  slow to finish. A reference conversion from a Windows machine remains the
  easiest oracle.

### Tooling found

- **SYTG** (`Sy85G0X_To_SysEx.exe`, freeware by “SoundWerx”, from the
  YamahaMusicians SY85 forum) converts `.G01` files to SysEx for the SY85 and
  TG500, including batch conversion and a playback/browser UI. Its author
  states explicitly that **sample data inside the `.G01` is not part of the
  conversion**; sets that depend on their samples need the separate SDS files.
  SYTG is therefore:
  - useful today for converting a `.G01`'s voices/performances to SysEx that
    `tg500cli send` can already load (under Windows, or Wine if it runs);
  - a useful **oracle** when implementing a native G01 reader: its output can
    be compared against a decoder byte-for-byte.
- **SYTG internals** (the supplied `SYTG1032.rar` is a .NET WinForms app with
  its PDB): the PDB names the conversion map directly —
  `GetG01Data`, `ProcessDiskImageVoices`, `ProcessDiskImagePerformances`,
  `Performance_Start_Ofs`, `voiceBytes_Header1..4`,
  `performanceBytes_Header/Header2`, `ConvertDataToSysex` and
  `Calculate_Checksum`. That confirms a native `.G01` reader is feasible and
  where to look; decompiling those methods (ILSpy/dnSpy) or running SYTG once
  to produce reference SysEx would supply the exact offsets.
- **SY85-Sysex-to-Midnam** (`github.com/Schmitty2005/SY85-Sysex-to-Midnam`):
  a small Python parser for SY85 *synth bulk* SysEx. It documents the block
  layout we need for comparing SYTG output: format id at bytes `10:16`
  (`0065VC` voice, `0065PF` performance), 8-character name at `105:113`, and
  the order 4 × 64 voices then 2 × 64 performances. Useful as a cross-check
  and as a starting point for a `.syx`-side reader; it does not read `.G01`.
- **HxCFloppyEmulator**: checked the source; it has no SY85/Yamaha loader and
  the `.G01` is not a floppy filesystem image (`SY85ALL` archive), so it does
  not solve this. It would only help if a genuine floppy image were involved.

## Sample-import branch implementation (2026-12-08)

- PCM: `tg500.wvall.pcm_words` extracts signed 16-bit big-endian words at
  `+0x2000` using the sample base/frames and refuses out-of-range ranges/odd
  bases.
- Rate: `resolve_period_ns` never guesses; the device import still requires an
  explicit SDS `period_ns` (1..0x1FFFFF). The 30-byte record's bytes 1-2 are
  not a rate (byte 2 is the original key); bytes 4-5 are the playback pitch.
  The library stores embedded PCM at the 44.1 kHz base and writes the pitch
  offset into the keymap, so it needs no rate prompt.
- Conversion: `tg500.sampleconvert.to_sds_sample` builds an `sds.SdsSample`
  (header fields, loop carried through, `sds.build_file`/`parse_file`
  round-trip tested). Every sample number converts; the base is a 256-word
  address and undecodable fields raise `SampleConvertError`. `sample-import` uses it when no captured SDS
  directory is supplied; `sample-bank-send` still consumes existing files.
- Inventory/manifest: `tg500.sampleplan` provides `Manifest` (schema v1,
  JSON), `inventory` (SDS headers + `0040SA`, tolerant), `manifest_from_image`,
  free-slot selection/report, `parse_voice_wave` (bank offset 119, 14-bit wave
  number at 120-121), `source_waveform`/`voice_source_waveform`, and
  `plan_sample_voices`/`plan_samples_for_records`/`plan_waveform_samples`
  (strict reuse vs append; dedupe; wave-number remaps). Two-disk 1 MB sets
  are combined by `wvall.combine_disks`.
- Executor: `tg500.sampleexec.execute_sample_import` models backup → samples →
  keymaps → batch verify → records with `PhaseResult`/`ExecutionResult`.
  `BridgeSampleExecutor` drives a real `Bridge` with open-loop SDS, `0040SA`
  keymaps and dump-back verification; it never runs Wave Initialize.
  `tg500cli sample-import IMAGE --waveform N --samples DIR` plans free slots,
  renumbers the SDS headers and runs the executor; `--plan` is offline.
  `sample-import --records FILE --to BANK` derives the sample plan from the
  resolved record steps, applies `importplan.apply_wave_remaps`, and writes
  the voices/performance only after sample/keymap verification. Real-unit
  results: source sample 47 appended to slot 52; performance `Proxima` plus
  its voices and sample 31 appended to slot 53
  (`docs/SAMPLE-IMPORT-HARDWARE.md`).
- UI: the import preview shows sample/keymap rows plus a red panel-assignment
  row; the `W` window builds a manifest from a loaded `.G01`/`SY85WVALL` and
  shows free sample slots. The import plan sends the prepared samples and
  keymaps, verifies them, then writes the records.
- Tests: `tests/test_wvall.py`, `test_sampleconvert.py`,
  `test_sampleconvert_corpus.py`, `test_sampleplan.py`, `test_sampleexec.py`,
  `test_import_plan_samples.py`, `test_sample_ram_manifest.py`,
  `test_app_import_samples.py`.

## Workflow that works today

1. Convert the `.G01` with SYTG (Windows, or Wine if the GUI runs) to SysEx
   for the TG500. Use the split output (`*_FULL_1.syx`, `*_FULL_2.syx`) or the
   per-voice files. SYTG does not remap performance→voice references, so some
   performances may need a different VCE bank.
2. Load that SysEx with `tg500cli send` (bulk gate, fresh backup, read-back).
3. Send the set's `Samples/*.syx` via SDS. `tg500cli sample-import IMAGE
   --samples Samples --waveform N --allow-write --yes` does the samples, the
   keymaps and the batch verification in one command; `sample-bank-send` is
   the lower-level batch sender.
4. Send the per-sample keymaps with `tg500cli g01-keymap-send FILE` (all 48
   were verified on hardware). The 26 `Enable`/`From`/`To` assignments were
   done with the panel switch automation. The only remaining task is the
   cosmetic waveform **names**: the TG500 ignores the SY99-style `0040WV`
   names, so they need the panel `1-3: Name` sequence. The worksheet lists
   the target names.
5. Back up: bulk backup + SDS sample dumps + the chart/notes.

SYTG’s documentation also states explicitly that it does **not** convert
samples or songs, and that a TG500 receives only PFM1/VCE1/VCE2 from a plain
SY85 sysex; its split mode rewrites the headers to target the second TG500
banks.

## Planned phases

0. **SY85 `.G01` reader**
   - done: `SY85ALL` bank offsets, per-bank record strides, names, `SY85WVAL`
     recognition, CLI inspector and tests.
   - done: voice record → TG500 bulk payload mapping, verified against SYTG
     and on hardware; `g01-convert` writes loadable voice banks.
   - next: performance record → TG500 performance payloads (same approach,
     SYTG’s `ProcessDiskImagePerformances` is the reference).
   - done: embedded `SY85WVALL` waveform/keymap decode
     (`tg500.cli g01-waves`); the Ambient/Techno chart is reproduced exactly,
     including sample ranges and Org/Low/High.
   - `SY85WVAL` decoding remains for sets that only ship the disk image (the
     Ambient/Techno sets also provide the same samples as SDS).
   - done (library): `SY85WVALL` PCM extraction and `to_sds_sample` SDS
     conversion now exist for every sample number; the base is a 256-word
     address and the rate/pitch policy is in the library plan.
1. **SDS core** (`tg500/sds.py`)
   - done: dump request, header, data packets, ACK/NAK/WAIT/CANCEL, XOR
     checksum, 7-bit packing, 16-bit word coding.
   - done: all 48 captured `Samples/*.syx` files parse and rebuild
     byte-for-byte.
2. **`sample-info`** (read-only)
   - done: probes each sample number, keeps the header, cancels the stream;
     table of number, bits, rate, frames, seconds, loop.
   - Hardware: samples 000/001 are 16-bit 36.0 kHz, 50,160 words; sample 002
     is 16-bit 44.1 kHz, 373,248 words. Numbers 003–063 were empty.
3. **`sample-backup DIR`**
   - done: full SDS dump per sample to `.syx` plus a manifest (number, header
     fields, word count, SHA-256).
   - Hardware: samples 000, 001 and 002 backed up; a second dump of sample 000
     matched the first byte-for-byte.
   - Download handshake measured: after the header the TG500 answers
     `ACK(p)+WAIT(p)` with data packet `p`; one final ACK closes the dump.
4. **`sample-send FILE…`**
   - implemented: header + packets with ACK/WAIT/NAK, retransmit, pre-send
     SDS backup, dump-back verification.
   - `--wait-request` listens for the unit's Sample Receive dump request;
     `--confirm` presses the documented `+1/YES` switch first.
   - **Hardware upload verified**: sample 003 was received with the panel's
     `+1/YES`; the header and all 100 declared words read back exactly. The
     final SDS packet carries 20 words of fill beyond `frames`, so the
     verifier compares only the declared frames. Samples 000–002 remained
     intact and sample 000 still matched its backup byte-for-byte.
   - **Open-loop SDS is accepted**: an unsolicited header + packets with no
     handshake is received automatically, with no Sample Receive screen and
     no panel confirmation. This is how the Sector101 C6 tutorial sends
     samples. `sample-bank-send` streams a directory in number order and
     appends each sample to the next free slot.
   - **Verify after the batch, not between samples**: a dump request while
     the unit is still writing interrupts the receive. The first batch lost
     sample 000 and aborted on a handshake frame because it probed after each
     send. The batch sender now sends everything, waits, then verifies.
   - **Pacing matters**: `0.01` between packets corrupted the tails of long
     samples; `0.05` transferred a 14,160-word sample exactly. The default is
     now `0.05`.
   - **Full set verified**: after Wave Initialize, all 48 Ambient/Techno
     samples were sent and all 48 read back exactly, including 032–047. The
     `$1f` limit does not block dumping samples that already exist.
   - The TG500 **appends** a received sample rather than overwriting the
     requested number. After Wave Initialize, sending 0,1,2,… makes the slots
     line up with the sample numbers.
   - Never run automatically on connect.
5. **Remote panel navigation** (idea, not implemented)
   - The TG500 exposes only 12 switch-remote keys (`SW1`..`SW12`): mode
     keys, cursor, PAGE, ENTER/EXIT, −1/NO and +1/YES. The numeric keypad is
     not remote-controllable and there is no documented LCD read message, so
     this cannot be a full eosed/k2kremote-style screen-driven flow.
   - Explore a safe, deterministic panel state machine for the Wave Edit
     path using cursor/PAGE/ENTER and the sample-dump request as the success
     signal. `sample-send --confirm` already presses `+1/YES` after the user
     reaches the Sample Receive confirmation; a later `sample-receive` could
     guide the rest. Never send STORE/COPY, and never press ENTER on a screen
     whose state is unknown.
6. **Assignments and names**
   - done: `g01-keymap-send` writes the 48 per-sample Org/Low/High, pitch,
     loop and volume from the WVALL via `0040SA`; all 48 verified on hardware.
   - done: `g01-waves --panel` generates the 26 waveform names and From/To
     ranges.
   - done: the panel switch automation assigned `Enable`/`From`/`To` for
     W00-W25. The sequence is now integrated as `tg500cli panel-assign`;
     `--dry-run` prints the taps.
     Re-run on 2026-12-07 after the firmware-check reset; W00 `00–02` and
     W25 `47–47` confirmed.
   - **todo: waveform names.** Current state: after the 2026-12-07 reset all
     26 display "InitWave" (the earlier W01 "Synth 2" was lost). The TG500
     does not answer `0040WV` reads on v1.10 or v1.20, so this is panel-only.
     Add a name-only sequencer on the `1-3: Name` page: compute the shortest
     `+1`/`-1` path for each character from the current name, test on W02
     ("Synth 3"), then batch W00-W25. The character entry is slow (roughly
     10-20 minutes of switch taps) and purely cosmetic; the sound is complete
     without it. Target names are in the WVALL worksheet.
    - **branch code (2026-12-08)**: `tg500.sampleplan` only plans keymaps and
      wave-number remaps; it cannot read or write `0040WV`, so the
      Enable/From/To confirmation and the names remain manual.
7. **Library/set integration**
   - Import a sample set (SDS folder + metadata), show it in the library, and
     batch-send as one operation with a progress line and cancel.
   - partially done: the TUI import plan sends the sample/keymap phase from
     a sibling `Samples/` directory; a full library-managed sample set is
     planned in `docs/SAMPLE-LIBRARY-PLAN.md`.
8. **Firmware / undocumented bulk**
   - done: IC101 is the H8/532 mask-ROM boot image; the TG500 OS is the
     socketed IC114 27C040, which is not in the public archive.
   - done: the SY85 IC8 OS ROM has a `0040WV` waveform-bulk dispatcher; the
     TG500 ignores `0040WV` dump and write requests.
   - done: the TG500 accepts the SY99 `0040SA` sample bulk; all 48 per-sample
     keymaps were written and verified.
   - done: the v1.20 IC114 dump was analyzed; it contains the `0040WV`
     template and a "Waveform Bulk received" message, but no confirmed
     receive parser. **This unit is v1.20**, and a clean dump probe still
     gets no reply; most units in the wild may be v1.10. Keep the panel
     worksheet as the supported route on both versions.

## Safety rules for the implementation

- Sample receive overwrites wave RAM: explicit opt-in, never automatic.
- Bulk protect does not guard SDS; the write gate rules for bulk dumps do not
  apply. Treat sample sends as destructive and verify by dumping back.
- Keep the original `.syx` files untouched; write only new backups.
- Wave assignments cannot be restored by MIDI, so a sample backup without the
  annotation sidecar is incomplete by design; say so in the UI.
- The record UI write never sends samples or keymaps. `sample-import` writes
  wave RAM only when both `--allow-write` and `--yes` are passed; `--plan`
  never opens the unit, and no path runs Wave Initialize.

## Embedded `SY85WVALL` in a `.G01`

A `SY85ALL` `.G01` can embed a complete `SY85WVALL` wave-memory image at a
variable offset (the Ambient/Techno set has one at `0x14000`, exactly 512 KB).
The image contains:

- 64 waveform names at `+0x20`, eight bytes each;
- 64 sample-present flags at `+0x220`;
- 64 big-endian waveform-table entries at `+0x260` (128 bytes);
- 30-byte sample records at `+0x2E0`;
- the sample PCM, confirmed as **16-bit signed big-endian**, starting at
  `+0x2000` (sample 000 at `0x2000`, 001 at `0x2C00`, 030 at `0x12800`, …).

The waveform table entries are *runtime* addresses. The sample directory's
runtime address is `0xA904`, so the file offset is `value - 0xA904`; the next
non-zero entry (or the end of the directory) gives the number of samples in
that waveform. The sample record's byte 2 is the plain MIDI **original key**.
The base/loop/end fields use the SY85 `HML`/`MLH` 24-bit order. The base is a
16-bit word address with an implied zero low byte (256-word blocks); samples
32 and later only looked different because the old decode read `raw[8]` as the
base's low byte.

The key ranges are implicit in the sample order, exactly as the allocation
chart shows:

- a multi-sample waveform starts its first sample at `C#-2`, starts each
  later sample at its own original key, ends each sample one semitone below
  the next sample's original key, and ends the last sample at `G8`;
- a single-sample waveform covers the whole keyboard (`C#-2`..`G8`).

`tg500cli g01-waves FILE [--json|--panel]` implements this decoder. On the
Ambient/Techno `.G01` it produces 26 waveforms and 48 samples and matches
**every** Org/Low/High row of the chart, so the chart no longer needs to be
transcribed by hand. `--panel` prints the exact Wave Edit worksheet:
waveform, sample range, and each sample's Org/Low/High note.

The TG500's `0040SA` receive path is the **SY99 Sample Bulk Dump**, and it
does carry the editable per-sample fields. The TG500 dump response is 58
bytes: SY99 Table 9-2 with the leading `$00` at offset 32 omitted. Payload
offsets (0 = `SAMPLEnn`):

```text
 0..7   sample name (ignored by the TG500)
 8..11  high key code, high byte MSB/low, low byte MSB/low
12      original key, plain MIDI note
13..16  pitch code (neutral stub: 00 14 00 28)
17      loop mode (02 = forward loop, normal)
18..19  volume (00 40 = 64)
20..23  low key code, high byte MSB/low, low byte MSB/low
```

The key codes are `round((key - 1) * 256/3)`, split into two 7-bit
MSB/low pairs. `G8` additionally carries the contextual `0x8000` top flag;
read-back comparison must mask it. The name field is ignored. Bulk protect
must be off; the panel parameter is `BulkPr` under `UTL MIDI Filter`
(`3-2: Filter`).

`tg500cli g01-keymap-send FILE [--dry-run] [--first N --last N]` builds and
sends the 48 per-sample keymaps from the WVALL, then dumps each one back and
compares the editable fields. Hardware run on 2026-12-06: **all 48 verified**.
Sample 0 was also checked on the panel: Org C2, Low C#-2, High B3, exactly
the chart.

`0040WV` **writes** are also ignored by the TG500: waveform 0 stayed
`InitWave` with `From --- To --`. The 26 waveform names and From/To ranges
therefore still have to be entered on the panel; `g01-waves FILE --panel`
generates the exact values. The per-sample keymap work, the larger part, is
automated.

## Firmware analysis (2026-12-06)

The TG500 has two relevant program devices:

- **IC101, 32 KB**: the H8/532's internal mask ROM. Its reset vector at
  `0x000000` points to `0x000180`; that stub sets `BR=0xFF`, writes ports
  `0x88`/`0x89`, and `pjmp`s to `0x0F00E8`, which is outside the 32 KB image.
  This is a boot/monitor image, not the main OS.
- **IC114, 27C040 512 KB EPROM**: the actual TG500 OS, socketed. A **v1.20**
  dump is now available (`V.1.20 - IC114 066A (XK845A00) 27C040 Eprom 4M.bin`,
  SHA-256 `ed3a1445…a770ac2f`). It maps at `0x080000`; the IC101 boot stub
  jumps through the far-jump table at `0x0F00E8` to the reset routine at
  `0x080000`. **This unit is v1.20**; most units in the wild may be v1.10.
  The **v1.10** IC114 image is still missing.

Consequences:

- The public IC101 image cannot reveal the bulk-format table or a hidden
  waveform handler; the code it jumps to is missing.
- The SY85 `IC8` 512 KB OS ROM **does** contain a 10-byte bulk-format table at
  `0x70474`: `0065VC`, `0065DR`, `0065PF`, `0065MU`, `0065SY`, `0065SS`,
  `0065RY`, `0065SQ`, **`0040WV`**, `0040SA`, `NSEQ`, `NSEQ1`. A dispatcher at
  `0x4660` compares a received name against this table. So the SY85 supports
  an undocumented **waveform bulk (`0040WV`)**.
- The TG500 ignores `0040WV` dump requests. Tested read-only with device 0
  and 15, memory type 0, and memory numbers 0, 1, 2, 3, 4, 5, 15, 31, 47 and
  63; also tried `0065WV`, `0040WF`, `0040WA`, `0040WM`, `0040WX`, `0040W0`
  and `0040W1`. No reply, while `0040SA` answers immediately. A real
  `0040WV` **write** (waveform 0, name `Synth 1`, From 0, To 2) was also
  ignored: the panel still showed `InitWave` with `From --- To --`.
- On the **v1.20** unit (2026-12-07), a clean probe with the MIDI input
  flushed, `mt` 0–4/`0x7f` and `mn` 0/1, also got **no `0040WV` reply**;
  `0040SA` answered immediately. So the v1.20 MIDI path is not proven either.
- To decide whether the TG500 OS has a mode-gated or differently named
  waveform handler, **the v1.20 IC114 was dumped and analyzed** (2026-12-07).
  It contains an `0040WV` entry in a 13-byte template table at `0x0FD440`
  (tail `7A 00 32`, a plausible 50-byte payload), and a
  `"Waveform Bulk received"` message (ID 46) used by the Waveform Assign
  screen. No receive parser that reads the payload was identified, and a
  clean hardware probe on v1.20 also got no dump reply. Treat `0040WV` as
  absent/unverified on both versions; the panel route remains the confirmed
  path. A write-only test on a sacrificial waveform is still open. See
  `docs/WAVE-MEMORY-FINDINGS.md` §5.4.

**2026-12-07 restoration:** the firmware-check/start procedure cleared the
wave RAM on the v1.20 unit (samples, keymaps, waveform assignments and
names) but **not** the voice/performance RAM. Recovered with
`sample-bank-send` (48/48 verified), `g01-keymap-send --volume 0` (48/48
verified), and the panel batch W00–W25 (W00 `00–02`, W25 `47–47` confirmed).
Bulk protect was turned back on. Details in
`docs/WAVE-MEMORY-FINDINGS.md` §6.1.

The SY85 `IC8` image is the OS ROM, not just wave data: it disassembles
cleanly as H8/500 at `0x000000`, and its format table/dispatcher are code and
data for the bulk parser. The 512 KB image can therefore be used as a
cross-reference for the TG500 IC114 dump once it is available.

## TG500 waveform constraints (Sector101 tutorial)

- 64 sample slots and 64 user waveforms; every user waveform belongs to
  **Engine B**.
- A sample can belong to only **one** waveform.
- Samples assigned to one waveform must be **consecutively numbered**.
- Waveform enable/name and From/To remain panel-only on **both v1.10 and
  v1.20**: neither answers a `0040WV` dump, and the v1.20 image contains the
  format name and a success message but no verified receive path. The
  Service Manual's "SY99" compatibility is the **SY99 Sample Bulk Dump**
  (`0040SA`); its message list has no waveform bulk. The per-sample key
  range, volume, pitch and loop are writable with `0040SA`
  (`g01-keymap-send`).
- There is **no single-sample delete**; the only erase is Wave Initialize
  (all memory, or the specified type/sample if the panel offers it).
- The SY99 sample bulk dump carries the per-sample fields but not the
  waveform From/To grouping.

## G01 set-capacity plan

A full SY85 `SY85ALL` is 4×64 voices + 2×64 performances; the TG500 is
2×63 voices + 1×64 performances. A set planner should:

- show source banks, target capacity, free/overwritten slots and sample
  dependencies before writing;
- let the user choose a voice pair (`1–2` or `3–4`) and one performance bank;
- import only the voices actually referenced by the selected performances,
  not all four voice banks;
- offer `--fit` to select the largest playable subset, and name every
  overwritten slot and every missing/external wave;
- save a manifest/plan so the user can switch between halves;
- generate a Wave Edit worksheet from the allocation chart.

## Open questions

- Does the TG500 clamp SDS sample numbers ≥ 32 to 31? Answered on 2026-12-06:
  SDS accepted 0–47, and `0040SA` addressed samples 32 and 47 independently.
- Which sample rates/bit depths does it accept and how does it resample?
- Can the TG500 load the waveform From/To grouping via a differently framed
  `0040WV`? On v1.10 and v1.20: no dump reply (hardware). The v1.20 image
  contains the format template and a success message, but the receive path
  is unverified; a 50-byte payload is the candidate. The 48 per-sample
  keymaps already work via `0040SA`; only the 26 waveform rows remain
  panel-only.
- Memory accounting: 1 MB / 64 samples – how much does a `sampleNN.syx`
  actually consume after TG500 conversion?

## References

- TG500 Owner’s Manual: wave memory/battery (pp. 17, 20), Wave Edit and Sample
  Dump (pp. 237–248), Card Save (p. 235), specifications (p. 311).
- TG500 MIDI Data Format: bulk dumps (§4) and sample dump (§5), including SDS
  frame layouts and the `$1f` note.
- Captured samples: `Samples/sample*.syx` in the Ambient + Techno archives.
