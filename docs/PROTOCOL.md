<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# TG500 protocol notes

This document is the protocol reference implemented by tg500ed. It states the
SysEx message layouts, the checksum rule, the bulk formats and record sizes, the
value encoding schemes, the effect-slot method, the preset-ROM access and the
TG500/SY85 differences, each with the citation it rests on.

It contains no Yamaha preset, voice or wave names and no ROM data.

## Sources and citations

- Yamaha *TG500 Owner's Manual* (E1): TOC and chapters — the play modes and bank
  model ("384 Presets and 192 User RAM Locations", TOC pp. 16–22), the effects
  chapters ("3-1: Effect 1" p. 176, "3-2: Effect Wet:Dry Balance" p. 177,
  "3-3: Effect Bypass" p. 178, "4-1: Bank" p. 233, "3-3: Bulk Dump" p. 231,
  "3-4: Program Change Table" p. 232, "1-2: Effect Bypass" p. 221).
- Yamaha *TG500 MIDI Data Format* (E2): §3.1 Parameter change, §3.1.1 TG500 Data
  parameter change, §3.1.2 Master Tuning parameter change, §4 Bulk dump, Table 1
  (MIDI parameter change), §5 Sample Dump, §6 Status FE (Active Sensing).
- Yamaha *SY85 Owner's Manual* (SY85E1) and *SY85 MIDI Data Format* (SY85E3): the
  shared model ID `0x29`, the SY85 setup bulk `0065SY`, and the E3 program-change
  and parameter-change tables (§1.2.1.5, §2.1).

## SysEx framing

Every tg500ed message is one SysEx frame from `F0` to `F7`, with Yamaha
manufacturer ID `0x43` and — where the parameter-change layout is used — Yamaha
model `0x29`. All data bytes are seven-bit (`0x00`–`0x7F`); a byte outside that
range is a structural error, not a value error.

## Message layouts

### Parameter change — E2 §3.1.1

    $F0,$43,$1n,$29,$gg,$ss,$pH,$pL,$vH,$vL,$F7

An eleven-byte parameter change. Byte 2 is the function nibble plus device
number (`1n`), byte 3 the model (`29`), byte 4 the group (`gg`, 0–15), byte 5 the
sub-group (`ss`), bytes 6–7 the parameter (`pH pL`, 14-bit, MS7 first) and bytes
8–9 the value (`vH vL`, 14-bit, MS7 first); byte 10 is `F7`.

### Master tuning parameter change — E2 §3.1.2

    $F0,$43,$1n,$04,$40,$vv,$F7

A seven-byte master-tuning frame; group `04`, sub-group `40`, value `vv`
(seven-bit).

### Switch remote — E2 Table 1(7)

    $F0,$43,$10,$29,$08,$00,$00,$switch,$00,$value,$F7

An eleven-byte frame that is a parameter change to group 8, sub-group 0, with
the switch number in the parameter field and the state in the value field. Only
the parameter-change range for the third byte is accepted. Switches `0x00`–`0x3F`
are off and `0x40`–`0x7F` are on; the tool sends `0x7F` for pressed and `0x00` for
released.

### Bulk request — E2 §4

    $F0,$43,$2n,$7A,"LM  ",$fmt,00*14,$mt,$mn,$F7

A bulk request carries no byte count, no data and no checksum; `$fmt` is the
six-character ASCII data-format name, `00*14` the fourteen reserved zero bytes,
`$mt` the memory type and `$mn` the memory number.

### Bulk dump — E2 §4

    $F0,$43,$0n,$7A,$cH,$cL,"LM  ",$fmt,00*14,$mt,$mn,$data...,$cs,$F7

A bulk dump adds the 14-bit count (`$cH $cL`) and the checksum (`$cs`) after the
data; the count is the byte count from the ASCII `L` of `"LM  "` through the last
data byte, encoded MS7 first.

## Checksum rule — E2 §4

The bulk dump checksum is the seventh-bit two's complement of the sum of the
bytes it covers, so that the covered bytes plus the checksum are a multiple of
128; the implementation computes `(-sum) mod 128`. Bulk requests carry no
checksum.

## Bulk formats and record sizes — E2 §4

| Format | Kind | Data bytes | Frame bytes |
|---|---|---|---|
| `0065VC` | Normal voice | 206 | 240 |
| `0065DR` | Drum voice | 675 | 709 |
| `0065PF` | Performance | 256 | 290 |
| `0065MU` | Multi | 254 | 288 |
| `0066SY` | Synthesizer setup (TG500) | 288 | 322 |

The eight-character name field is at data bytes 73–80 (bulk number 73): seven-bit
ASCII (`0x20`–`0x7F`), space padded, at most eight characters.

## Value encoding schemes

`tg500/model.py` selects a scheme from the parameter-table row, never from the
parameter name. The numeric schemes are:

- `offset64`: stored as `value + 64` in one seven-bit byte; display range −63…+63;
  wire value 0 is reserved.
- `offset128`: two-byte offset; display range −127…+127.
- `offset32`: two-byte offset; display range −31…+31.
- `twos7`: seven-bit two's complement; display range −63…+63; zero is valid.
- `twos8x2`: two eight-bit two's complement; display range −128…+127; zero is
  valid.
- `signmag`: sign-magnitude field (nibble or five-bit).
- `raw`: plain unsigned value.

Reserved and unknown rows carry no value and are never bound.

## Effect slot method

The physical effect block is E2's twelve two-byte slots (24 bytes) that hold the
eight logical effect parameters; E2 marks the logical-to-physical order "Not in
order". The mapping is measured per type by `tools/fxsweep.py` through the edit
buffer and parameter change, and lives in the committed
`tg500/data/effects.json` with measurement provenance (date, port, profile,
device number, tool). It is one unit's measurement; re-run H04 if another unit
or firmware differs.
`fxsweep` settles after every change, preflights a known parameter, and refuses
to write a map with an empty non-reserved slot. H04 measured 91 types and 712
logical parameters with no empty slots.

Most parameters occupy one slot. 139 parameters across 64 types occupy two
adjacent slots and encode a 16-bit big-endian raw value: high byte in the first
slot, low byte in the second (for example type 17 P1, L delay: 400 = 1,144).
`EffectMap.param_slots`/`encode_slots` handle both forms; `param_slot` still
refuses a multi-slot row for callers that require exactly one slot. A missing
map, type, logical row or empty slot list is refused rather than guessed.

## Preset ROM access

Preset banks are ROM; they are read by selecting the bank and dumping the edit
buffer (memory type 127), never by a direct bulk request.

## TG500 and SY85 differences

The TG500 and SY85 share model ID `0x29`. The TG500 setup bulk is `0066SY`; the
SY85 setup bulk is `0065SY`. The profiles also differ in bank layout and in the
extra SY85 bulk data (sequencer, rhythm, samples) that tg500ed does not drive; the
SY85 profile is read-only and unverified.

## Bank and parameter tables

The bank map (internal and preset banks, memory numbers, play modes) follows
Yamaha's *TG500 Owner's Manual* (E1, "384 Presets and 192 User RAM Locations",
TOC pp. 16–22) and the program-change tables (E1 TOC, "3-4: Program Change
Table" p. 232); the parameter tables follow E2 §3.1 and the SY85 E3 parameter
tables. Rows the manuals mark reserved or unclear are never bound.

## Backup and restore

A backup is one `.syx` stream of frames plus `manifest.json` recording kind,
format, memory type, memory number, payload length, raw-frame SHA-256 and checksum
verdict; restore validates the manifest, checks the write gate and reads every
record back.

## Confirmed vs inferred vs unknown

See `docs/RESOLUTION_NOTES.md` for the bench findings, and `docs/STATUS.md` for
the current handoff.
