# Sample RAM, wave memory and SY85 disk images — TODO

Status: **parked** (2026-12-05). The TG500 side is understood well enough to
plan; the blocker is the SY85 `.G01` disk images. Until those can be read, the
sample path is not worth implementing beyond protocol scaffolding.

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

Location:
`/home/lentferj/Dokumente/SYNTHS/Yamaha TG500/Patches/`

- SY85 disks are `.G01` files: ~720 KB floppy-disk images (SY85 disk format),
  not directly loadable by the TG500.
- The “Ambient + Techno” archives also carry `Samples/sample00.syx …
  sample47.syx`: standard SDS, 16-bit, 22.05 kHz and 44.1 kHz, sample numbers
  0–47, ~499 KB total, plus a keymap/allocation chart.
- “Non-Volatile” vs “SIMM expansion” / “Unexpanded Volatile” are **SY85**
  memory variants. The TG500 only takes SYEMB06 (non-volatile); the SIMM and
  unexpanded variants do not describe TG500 hardware.
- The `.G01` images are what need decoding to understand what a sound set
  actually contains (voices + waves + sample allocation) and whether any of it
  is TG500-compatible.

## Planned phases

0. **SY85 `.G01` disk-image reader** (the blocker)
   - Identify the container/format, list its records, extract voice banks and
     wave/sample payloads, and document what is inside.
   - Decide whether the TG500 can accept the wave payloads as-is, via SDS, or
     not at all.
1. **SDS core** (`tg500/sds.py`)
   - Frame codec: dump request, header, data packets, ACK/NAK/WAIT/CANCEL,
     XOR checksum, 7-bit packing.
   - Unit tests against the captured `Samples/*.syx` files (no hardware).
2. **`sample-info`** (read-only)
   - Dump-request each sample number, keep the header, cancel the data stream;
     table of occupied slots, bits, rate, length, loop.
   - Answer the `$1f` clamp question on hardware.
   - TUI page later; CLI first.
3. **`sample-backup DIR`**
   - Full SDS dump per sample to `.syx`, plus a manifest (number, header
     fields, SHA-256). Read-only against the unit.
4. **`sample-send FILE…`**
   - SDS send with ACK/WAIT/NAK and retransmit; refuse without an explicit
     flag; require the unit to be in Sample Receive; take/point at a backup
     first; dump back to verify.
   - Never run automatically on connect.
5. **Assignments and names**
   - Since MIDI cannot dump Wave Edit data, keep a local annotation sidecar
     (waveform names, sample key maps, notes) supplied by the user or parsed
     from a set’s allocation chart.
6. **Library/set integration**
   - Import a sample set (SDS folder + metadata), show it in the library, and
     batch-send as one operation with a progress line and cancel.

## Safety rules for the implementation

- Sample receive overwrites wave RAM: explicit opt-in, never automatic.
- Bulk protect does not guard SDS; the write gate rules for bulk dumps do not
  apply. Treat sample sends as destructive and verify by dumping back.
- Keep the original `.syx` files untouched; write only new backups.
- Wave assignments cannot be restored by MIDI, so a sample backup without the
  annotation sidecar is incomplete by design; say so in the UI.

## Open questions

- Does TG500 clamp SDS sample numbers ≥ 32 to 31, or accept 0–47/0–63?
- Which sample rates/bit depths does it accept and how does it resample?
- What exactly is in a `.G01` image (voice banks, wave data, both)? Is the wave
  encoding SY85-specific or shared with TG500 AWM?
- How do waveform names/assignments relate to sample numbers on the unit, and
  can they be read by any undocumented message?
- Memory accounting: 1 MB / 64 samples – how much does a `sampleNN.syx`
  actually consume after TG500 conversion?

## References

- TG500 Owner’s Manual: wave memory/battery (pp. 17, 20), Wave Edit and Sample
  Dump (pp. 237–248), Card Save (p. 235), specifications (p. 311).
- TG500 MIDI Data Format: bulk dumps (§4) and sample dump (§5), including SDS
  frame layouts and the `$1f` note.
- Captured samples: `Samples/sample*.syx` in the Ambient + Techno archives.
