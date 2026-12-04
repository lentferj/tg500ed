<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# TG500 protocol notes

This document summarises the wire protocol as implemented by tg500ed. Values
are transcribed from Yamaha's *TG500 Owner's Manual* (E1) and *TG500 MIDI
Data Format* (E2), plus the measured bench facts in
`docs/RESOLUTION_NOTES.md`. It contains no Yamaha preset, voice or wave
names and no ROM data.

## Sources

- `docs/reference/tg500e1.txt`, `docs/reference/tg500e2.txt`
- PDFs under `/home/lentferj/Dokumente/SYNTHS/Yamaha TG500/`
- Code modules: `tg500/messages.py`, `tg500/dumps.py`, `tg500/banks.py`,
  `tg500/model.py`, `tg500/params.py`, `tg500/backup.py`

## SysEx framing

Every message starts with `F0 43` (Yamaha) and ends with `F7`. The third byte
is the function nibble plus the device number nibble.

- Parameter change: `F0 43 1n ... F7`
- Master tune: group `0x04`, sub-group `0x40`
- Switch remote: device byte `0x10`, group `0x08`, sub-group `0x00`
- Bulk dump: `F0 43 0n 7A ... F7`
- Bulk request: `F0 43 2n 7A ... F7`

Model ID `0x29` is used by parameter changes and is shared with the SY85.

## Bulk dump layout

A bulk dump frame is:

```
F0 43 0n 7A cH cL "LM  " fmt 00*14 mt mn data... cs F7
```

- `cH cL`: 14-bit count of bytes from the ASCII `L` of `"LM  "` through the
  last data byte.
- `fmt`: six-character ASCII data-format name.
- 14 reserved zero bytes follow the format name.
- `mt`: memory type; `mn`: memory number.
- `cs`: checksum.

A bulk request omits count, data and checksum:

```
F0 43 2n 7A "LM  " fmt 00*14 mt mn F7
```

## Checksum rule

The checksum is the seventh-bit two's complement of the sum of every byte it
covers, so that the covered bytes plus the checksum are a multiple of 128.

## Bulk formats

| Format | Kind | Data length |
|---|---|---|
| `0000DV` | normal voice | 206 bytes |
| `0000DD` | drum voice | 675 bytes |
| `0000DP` | performance | 256 bytes |
| `0000DM` | multi | 254 bytes |
| `0066SY` | TG500 setup | 288 bytes |
| `0065SY` | SY85 setup | unverified (no fixed length) |

The eight-byte name field sits at data bytes 73..80 and is seven-bit ASCII
(`0x20..0x7F`), space padded.

## Bank table

Banks are listed by `tg500cli banks`. Internal banks are writable; preset and
card banks are ROM or absent. Each 64-slot memory bank holds 63 voices plus
one drum voice at memory number 63. Memory type 127 is the edit buffer; the
drum edit buffer (`0065DR`) does not answer a bulk request on the bench.

## Encoding schemes

Parameter values use the schemes in `tg500/model.py`:

- `offset64`: wire = value + 64, range -63..63
- `offset128`: wire = value + 128, range -127..127
- `offset32`: wire = value + 32, range -31..31
- `twos7`: seven-bit two's complement, range -63..63
- `twos8x2`: eight-bit two's complement, range -128..127
- `signmag`: sign-magnitude, range depends on width
- `raw`: unsigned value

Reserved and unknown rows carry no value and are never bound.

## Parameter tables

Parameter tables are transcribed from E2 into `tg500/params.py` in protocol
order. Bindings are derived in `tg500/model.py` without guessing schemes
from names. Reserved fields are marked and are not editable.

## Backup and restore

A backup is a directory with one `.syx` file per record plus `manifest.json`.
The manifest records bank, slot, format, memory type, memory number, length,
SHA-256 and checksum verdict. Restore validates the whole manifest and every
file before writing, refuses ROM/absent/read-only/unknown banks, checks the
write gate, and reads each record back.

## SY85 differences

The SY85 shares model ID `0x29` but uses setup format `0065SY` instead of
`0066SY`. It also carries sequencer, rhythm and sample data that this tool
does not drive. The SY85 profile is read-only and unverified; no SY85
hardware writes are performed.

## Confirmed vs inferred vs unknown

See `docs/RESOLUTION_NOTES.md` for the bench findings, including confirmed
port, device number 15, bulk protect on, record counts, and the unverified
SY85 status.
