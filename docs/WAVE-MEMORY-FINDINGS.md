# TG500 / SY85 wave-memory and SysEx findings

Status: 2026-12-06. This is the working reference for the SY85 `.G01` wave
memory, the TG500 sample/waveform bulk formats, and the hardware behaviours
found while importing the Ambient/Techno set.

Related: `docs/SAMPLE-RAM-TODO.md` (task list), `docs/reference/` (manual
excerpts).

## 1. Source material

- Set: `SY85 - Ambient + Techno for 512KB Non-Volatile`
  - `.G01`: `AMBTECNV.G01` (outer `SY85ALL`)
  - Samples: `Samples/sample00.syx` … `sample47.syx` (SDS, 16-bit)
  - Chart: `Sample_Allocation_Chart.gif` (human summary only)
- The `.G01` embeds a complete **`SY85WVALL`** image at outer offset
  `0x14000`, size `0x80000` (512 KB).
- Extracted inner image: `/tmp/opencode/sds-test/AMBTECNV.wvall`.

## 2. Outer `.G01` (`SY85ALL`)

Fixed-stride records, 64 per bank. Performance record 168 bytes, voice
record 162 bytes; the name is eight bytes at record offset `0x31`.

| Bank | Offset |
| --- | --- |
| `perf1` | `0x014A` |
| `perf2` | `0x814A` |
| `voice1` | `0x2BEA` |
| `voice2` | `0x55F0` |
| `voice3` | `0xABEA` |
| `voice4` | `0xD5F0` |

The embedded WVALL starts at a variable offset (usually `0x14000` or
`0x1A000`). `tg500/g01.py` reads the voice/performance banks;
`tg500/wvall.py` reads the embedded wave image.

## 3. `SY85WVALL` layout

All offsets are from the `SY85WVALL` signature.

| Offset | Contents |
| --- | --- |
| `+0x20` | 64 waveform names, 8 bytes each |
| `+0x220` | 64 sample-present flags (one byte each) |
| `+0x260` | 64 × 16-bit BE waveform-table offsets (128 bytes) |
| `+0x2E0` | 48 × 30-byte sample records (contiguous) |
| `+0x2000` | PCM, 16-bit signed **big-endian**, mono |

The waveform-table value is a **runtime address**. The sample directory's
runtime address is `0xA904`, so:

```text
sample_record_offset = table_value - 0xA904
```

The next non-zero table entry (or the end of the sample directory) gives the
number of sample records assigned to that waveform. On the Ambient/Techno
image this yields 26 used waveforms and 48 samples, exactly matching the
chart.

### 3.1 Sample record (30 bytes)

Start: `+0x2E0 + 30 * sample_number`.

| Offset | Meaning |
| --- | --- |
| 0 | flags (`0x17`, `0x1B`, `0xAA`, …) |
| 1 | sample-kind marker (`0x55` or `0x00`) |
| 2 | original key (plain MIDI note) |
| 3 | `0x00` |
| 4–5 | 16-bit pitch code (relative to the 44.1 kHz base) |
| 6–7 | PCM base in frames, BE16 with an implied zero low byte |
| 8–10 | loop start, **HML** 24-bit, absolute (base-relative after subtract) |
| 11–13 | loop end, **MLH** 24-bit |
| 14–16 | sample end, **HML** 24-bit |
| 17 | `0x00` |
| 18 | `0x00` (loop/normal flag) |
| 19 | `0x01` |
| 20 | `0x3F` = 63 — likely **attenuation** (source volume 64) |
| 21–23 | `0x00` |
| 24 | `0x28` = 40 — fixed suffix field; not the TG500 pitch offset |
| 25–26 | `0x3F 0x3F` |
| 27 | `0xFF` |
| 28–29 | per-sample trailer/checksum |

Confirmed by PCM comparison: every sample, 0–47, matches the captured SDS
file after the base decode fix. The record layout is the same for all sample
numbers.

Uncertainties: bytes 20 and 24 are the best candidates for the source
volume/attenuation and a fixed pitch/key field, but the 30-byte record is not
documented. The TG500 sender uses the confirmed panel value, not the raw
suffix.

### 3.2 Key ranges

The waveform table groups consecutive samples. The key ranges are implicit:

- first sample of a multi-sample waveform: low = `C#-2` (MIDI 1);
- each later sample: low = its own original key;
- each sample's high = one semitone below the next sample's original key;
- last sample: high = `G8` (MIDI 127);
- a single-sample waveform covers `C#-2`..`G8`.

Samples that share an original key are legal on real disks (4 waveforms in the
70-disk corpus: Steeldrm, Johnson "BASS", Pipe Organ, Sax Mid).  The rule then
leaves the *earlier* sample of the tie an empty range (`low` one above `high`),
and that sample is called **shadowed**: the disk carries it but no key selects
it.  This is the rule applied literally; which of the two samples the SY85
really plays has **not** been measured.  A waveform whose directory entry cannot
be read at all is left out of a lenient parse (`wvall.parse(strict=False)`)
instead of failing the disk.  The 30-byte sample record holds no explicit
low/high key: across the 387 samples of the corpus' multi-sample waveforms no
byte matches the implicit limits except the original key (byte 2).

The sample record's pitch code gives a shift from the 44.1 kHz base; the keymap
code is `0x200A` minus the shift, so any shift that keeps it inside 16 bits is
encodable.  OCEAN-1's "DEEP SEA" is 5592 units (about 5.6 octaves) down.  Whether
the TG500 plays such a keymap correctly is a hardware question, not a format one.

This reproduces every row of the allocation chart. `tg500cli g01-waves
FILE --panel` prints the exact values.

## 4. TG500 SysEx

### 4.1 Bulk frame

```text
F0 43 0n 7A cH cL "LM  " fmt 00*14 mt mn data... cs F7
```

- `cH cL`: 14-bit count of bytes from the `L` of `"LM  "` through the last
  data byte.
- `fmt`: six ASCII characters, e.g. `0040SA`, `0040WV`, `0065VC`.
- `cs`: seven-bit two's complement checksum of the covered bytes.
- Dump request: `F0 43 2n 7A "LM  " fmt 00*14 mt mn F7` (no count/data/cs).

### 4.2 `0040SA` sample bulk — confirmed

The TG500 dump response is 58 bytes: the SY99 Table 9-2 frame **without the
leading `$00` at offset 32**. Payload offsets (0 = first byte after `mn`):

| Offset | Field |
| --- | --- |
| 0–7 | sample name (ignored by the TG500) |
| 8–11 | high key code: high byte MSB/low, low byte MSB/low |
| 12 | original key, plain MIDI 0..127 |
| 13–16 | pitch code: high/low bytes, each 7-bit MSB/low |
| 17 | loop mode (`0x02` = forward loop normal) |
| 18–19 | volume, as **attenuation**: `00 00` = panel 127, `00 7F` = panel 0 |
| 20–23 | low key code, same split as the high key |

Key code:

```text
code(key) = round((key - 1) * 256 / 3)
```

Stored as two bytes (`high = code >> 8`, `low = code & 0xFF`), each split into
a 7-bit MSB and low 7 bits. Examples:

```text
C#-2 (1)  -> 0x0000 -> 00 00 00 00
B3   (71) -> 0x1755 -> 00 17 00 55
C4   (72) -> 0x17AB -> 00 17 01 2B
G8   (127)-> 0xAA00 -> 01 2A 00 00   (0x8000 top flag)
```

The `0x8000` top-key flag is contextual: an assigned waveform may dump it as
`0xAA00`, an unassigned one as `0x2A00`. Compare the low 15 bits.

Pitch display: `panel_pitch = 8202 - wire_code` (`0x200A` = Pitch 0, the old
stub `0x1428` = +3042).

Volume display: `panel_volume = 127 - wire_attenuation`.

Confirmed on hardware:

- `ORIKEY` is writable; 48 → dump 48.
- The name field is ignored.
- All 48 keymaps written and dumped back exactly.
- Sample 0 panel check: Org `C2`, Low `C#-2`, High `B3`.
- Samples 32 and 47 are addressable; the `$1f` note does not block existing
  samples.
- Bulk protect must be off. The panel parameter is **`BulkPr`** under
  `UTL MIDI Filter` (`3-2: Filter`), not a top-level "Bulk Protect".
- **BulkPr blocks imports.** On 2026-12-07 a whole-bank voice import ran with
  `BulkPr` on and nothing landed. The TUI plan/mapping screens now show
  `BulkPr` in red and `p` turns it off in place; a write refuses while it is
  on and reopens the plan. Bulk parameter changes still work with `BulkPr`
  on; only bulk dumps are blocked.
- **Late/queued replies.** A busy unit can answer an earlier request after
  the next one is sent, shifting every read by one. `Bridge` now flushes the
  rtmidi input queue and waits for the matching frame instead of raising on
  the first wrong one; the import read-back no longer reports a landed write
  as a failure because it read a stale frame.

### 4.3 `0040WV` waveform bulk — ignored by the TG500

**Service-manual scope (2026-12-07).** The manual's "SY99" compatibility
phrase refers to the **SY99 Sample Bulk Dump**, not the SY99 waveform bulk.
Section 5, *Sample Dump*, says the TG500 uses the Sample Dump Standard and
the **SY99 Sample Bulk Dump**, that both can be received, and that both are
transmitted successively when `Sample Dump` is executed. The MIDI message
list names only:

- `F0 43 0n 7A Sample bulk (SY99) (LM  0040SA)`;
- Sample Dump Standard (`F0 7E cc 01` header, `02` data packet, `03` request).

It does **not** list a waveform bulk. The manual's caveat that sample numbers
above `$1f` are handled as `$1f` applies to those sample formats; on hardware,
`0040SA` addressed samples 32 and 47 independently, so the caveat does not
block existing higher-numbered samples.

The SY99 Table 9-1 payload is the eight-byte waveform name plus `WVFROM` and
`WVTO`. The SY85 OS ROM contains the format name and a dispatcher, so an
undocumented waveform bulk exists on the SY85.

On the TG500, `0040WV` dump requests are ignored. Writes produce a generic
"Bulk received" message but **do not** change the waveform name or From/To.
Tested:

- 10-byte SY99 payload;
- 50-byte record with the name at offset 0;
- 50-byte record with the name at offset 32;
- memory types `00`, `01`, `02`, `03`, `04`, `7F`;
- waveform 63 and the current edit buffer.

No waveform changed. The 26 waveform `Enable`/`From`/`To` rows therefore need
the panel (or a future TG500 OS handler).

### 4.4 Voice and performance bulk

- `0065VC` voice payload: 206 bytes. Observed fields:
  - `117`: voice total level (0..127);
  - `118`: effect send (0..127);
  - `119`: wave memory bank (`0` pre1, `1` pre2, `2` card, `3` int/user RAM);
  - `120–121`: wave number, 14-bit.
- `0065PF` performance payload: 256 bytes. Observed layer blocks at
  payload offsets `84`, `127`, `170`, `213`:
  - `+0`: layer memory bank bits (0=Int1, 1=Int2, 2/3=card) and memory bit;
  - `+2`: low bit = layer switch; high bit = voice-number high bit;
  - `+3`: layer voice number (0..62);
  - `+4`: layer volume (0..127);
  - `+5`: detune/MC bits;
  - `+6`: note shift (0x40 = 0);
  - `+7`: pan (0x20 = centre);
  - `+8`: send1..4/out1,2 bits (low nibble sends, high bits outputs);
  - `+9`: effect send (0..127);
  - `+12..15`: note/velocity limits.
  The `params.py` table's printed bit positions differ from the observed
  compact payload; the live performance report uses the observed layout.

## 5. Panel, hardware and firmware quirks

### 5.1 Hardware

- **IC101, 32 KB**: H8/532 internal mask ROM. Reset vector `0x000180`; the
  stub sets `BR=0xFF`, writes ports `0x88`/`0x89`, then `pjmp 0x0F00E8`,
  outside the 32 KB image. This is a boot/monitor ROM.
- **IC114, 27C040 512 KB**: the actual TG500 OS, socketed. A **v1.20** image
  is available (`V.1.20 - IC114 066A (XK845A00) 27C040 Eprom 4M.bin`,
  SHA-256 `ed3a1445…a770ac2f`). It maps at `0x080000`; the IC101 boot stub
  jumps to the far-jump dispatch table at `0x0F00E8`, whose first entry
  returns to the reset routine at `0x080000`. See 5.4 for the `0040WV`
  question. **This unit runs v1.20** (confirmed on the panel, 2026-12-07);
  most units in the wild may be v1.10. The v1.10 IC114 image is still not
  available.
- **SY85 IC8 512 KB**: the SY85 OS ROM. It disassembles as H8/500 at `0x0`
  and contains a 10-byte bulk-format table at `0x70474` including `0040WV`;
  a dispatcher at `0x4660` compares the received name. The TG500's
  corresponding OS is the missing IC114.
- The TG500 service manual's MIDI section lists only the documented bulk
  types; the test program has no wave-RAM/waveform write test. Tests 18–20
  only read/write communication RAM and SRAM with fixed patterns.
- The TG500 does **not** transmit Wave Edit edits. A MIDI capture during a
  panel waveform assignment stayed empty.

### 5.2 Panel switch remote

Switch-remote parameter change:
`F0 43 10 29 08 00 00 ss 00 vv F7`, `ss` = 0..11:

| # | Label | # | Label |
| --- | --- | --- | --- |
| 0 | PLAY/MODE | 6 | PAGE |
| 1 | EDIT/COMPARE | 7 | MEMORY |
| 2 | STORE/COPY | 8 | -1/NO |
| 3 | UTILITY/SELECT | 9 | +1/YES |
| 4 | cursor left | 10 | ENTER |
| 5 | cursor right | 11 | EXIT |

A tap is press (`0x7F`), 60 ms, release (`0x00`), 120 ms.

Wave Edit navigation used:

```text
exit:3                  -> UTL 5:Wave
enter                   -> UTL WAVE
plus                    -> next waveform
edit                    -> Wave Edit
enter                   -> subpage menu
page plus enter         -> 1-2: Enable
plus                    -> on
page minus enter        -> 1-1: Assign
right plus:N            -> To = From + N
```

The TG500 auto-selects `From` as the next free sample when a new waveform is
enabled. Only `To` needs raising by `N = last_sample - first_sample` (2 for
three-sample waves, 0 for one-sample waves). Scripts and notes:
`/home/lentferj/Dokumente/SYNTHS/Yamaha TG500/Panel Automation/`.

### 5.3 Waveform names

The names remain `InitWave` except W01 (`Synth 2`). There is no MIDI name
path on the tested **v1.10** unit: `0040WV` is ignored and `0040SA`'s name
field is ignored. Automating the panel `1-3: Name` page would require
thousands of `+1`/`-1` taps; it is cosmetic and left as a TODO.

### 5.4 v1.20 IC114 firmware (2026-12-07)

The v1.20 image is the first TG500 OS image available. It is H8/500 code and
disassembles correctly with the patched Ghidra processor
(`H8:BE:32:H8539F`) at base `0x080000`:

- `0x080000`: reset/init (`ldc.w 0x700,SR`, `DP=4`, `TP=0`, `SP=0xFF7E`,
  `BR=0xFF`, port setup).
- `0x0F00E8`: far-jump dispatch table (`pjmp @0x080000`, then entries into
  `0x08xxxx`/`0x0Cxxxx`). This is the target of the IC101 boot stub.
- `0x0F372E`: a 296-entry, 8-byte name table (`C3sin_1k` … `BellWv2`,
  including `Horn`, `Piano`, `SynBs1`…`SynBs10`, `DigiVox1`…`5`, `Pad 1`…`5`,
  `EpWv1`…`6`). It is probably the factory voice/wave name list, but its
  mapping to wave numbers is not yet verified.
- `0x0FD440`: a table of 13-byte bulk message templates:
  `"LM  " + 6-byte format + 3 unknown bytes`. It includes `0040WV` at
  `0x0FD4A8` with the tail `7A 00 32`; the `0x0032` is a plausible 50-byte
  payload length, matching the 50-byte record tried earlier. The tail's
  meaning is not confirmed.
- `0x0DEDCA`: a 6-byte message table (4-byte string pointer + 2-byte code).
  Entry 46 is `"Waveform Bulk received"`; entry 58 is
  `"Over Waveform number !"`. The Waveform Assign screen at `0x0DD57F`
  displays message 46 when a flag at RAM `4:0xBEB8` equals `0xFF`.
- `0x0CCC59` / message ID `0x2E` is that string; the Assign/Enable/Name
  screens are at `0x0DD57F`, `0x0DD676`, `0x0DD72A`.

**Caveat:** the presence of the format name and the success message does not
prove the v1.20 MIDI receive path is wired. A clean hardware probe on the
v1.20 unit (2026-12-07, input flushed, `mt` 0–4/`0x7f`, `mn` 0/1) got **no
`0040WV` dump reply**, while `0040SA` answered immediately. No receive parser
that reads the `0040WV` payload was identified in the disassembly either. The
table and messages may be dead code inherited from the SY85 lineage. Treat
`0040WV` as **absent/unverified even on v1.20**; do not make a TUI feature
depend on it. A write test on a sacrificial waveform is still the only way to
settle whether a write-only path exists.


## 6. Hardware results / current state

### 6.1 2026-12-07: firmware-check reset and restoration

The firmware-version/start procedure cleared the **wave RAM** (samples,
keymaps, waveform assignments and names) but **not** the voice/performance
RAM: Int1 voice 0 `AP Brite`, Int2 voice 0 `SC Hool` and Int1 performance 0
`CO Aster` were still present. Recovery:

- `sample-bank-send` from the archived Ambient/Techno `Samples/`: **48/48
  verified**;
- `g01-keymap-send ... --volume 0`: **48/48 verified**;
- panel re-assignment W00–W25: W00 `From 00 To 02` and W25 `From 47 To 47`
  confirmed, so the 48 samples are consumed in the worksheet order;
- the reset also cleared the waveform names to `InitWave`; they remain
  panel-only.

Bulk protect was turned off for the writes and **turned back on** afterwards.
The unit is v1.20; a clean `0040WV` dump probe still gets no reply (5.4).

### 6.2 Long-term state

- Samples 000–047 loaded and verified byte-for-byte.
- Waveforms W00–W25 enabled and assigned in order:
  `W00 00-02`, `W01 03-05`, … `W09 27-29`, `W10 30` … `W18 38`,
  `W19 39-41`, `W20 42` … `W25 47`.
- All 48 per-sample keymaps written and verified via `0040SA` dump-back.
- 105 voices and 64 performances imported from the source `perf2` bank.
- The voice/performance dependency report is at
  `/home/lentferj/Dokumente/SYNTHS/Yamaha TG500/Ambient-Techno-Dependencies.txt`:
  44 RAM voices, 82 ROM voices; 9 RAM-only performances, 36 mixed, 19
  ROM-only.
- The source sample attenuation is 63 (panel Volume 64). Because TG500 sample
  playback is quieter than the ROM waves, the working setup uses **panel
  Volume 127** (wire attenuation 0) for parity. This is a deliberate
  hardware compensation, not the source level.
- Waveform names: after the 2026-12-07 reset all 26 read `InitWave`; the
  panel `1-3: Name` page is still the only route. W01 was `Synth 2` before
  the reset.
- Bulk protect was **off** during the writes. Turn `BulkPr` back **on** after
  testing.

## 7. Tooling

- `tg500/wvall.py`: WVALL parser, keymap model, `0040SA` payload codec.
- `tg500/bridge.py`: `read_bulk_frame()` for raw 58-byte `0040SA` replies.
- `tg500ed/cli.py`:
  - `g01-waves FILE [--json|--panel]` — waveform/keymap worksheet.
  - `g01-keymap-send FILE [--first N --last N] [--volume N] [--dry-run]`
    — send `0040SA` keymaps and verify by dump-back.
- `tg500ed` TUI: `W` opens a read-only **Wave RAM** window with the live
  64-slot `0040SA` map, one-per-tick SDS probes (frames/rate/bits/seconds),
  and an optional `.G01`/`SY85WVALL` worksheet for the waveform names and
  From/To plan. It never writes, and it labels the waveform half as
  worksheet-only because the unit has no `0040WV` read-back.
- `--volume` is **wire attenuation**, not panel volume:
  `0` = panel 127, `63` = panel 64 (source), `127` = panel 0.
- Tests: `tests/test_wvall.py`.

## 8. Open questions / next steps

1. Waveform naming on the panel (all 26; cosmetic).
2. v1.20 IC114 analyzed (5.4): it contains the `0040WV` template and a
   "Waveform Bulk received" message, but no confirmed receive parser. The
   target v1.10 unit still ignores `0040WV`. Only a hardware test on a v1.20
   unit can settle whether 1.20 actually accepts the 50-byte payload.
3. Source field 20 (`0x3F`) and 24 (`0x28`) in the 30-byte record: volume and
   pitch/key semantics are inferred, not fully documented.
4. Sample 30's record field 5–6 (`0x200A`) differs from the original-key
   pattern of the other samples; the TG500 sender uses the neutral `0x200A`
   for all, which is in tune.
5. Performance-layer volume/send routing can mask a sample-volume change;
   BelStrng L2 is volume 74 / Send3 only, while its ROM layer is 127 / Send1.
6. TG500 sample playback is quieter than the ROM waves; decide whether the
   set should use the source attenuation 63 or the parity boost 0.
