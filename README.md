<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# tg500ed

A terminal browser, editor and librarian for the **Yamaha TG500** AWM tone
generator, with a best-effort **SY85** profile. It also imports SY85 sample
sets into the TG500's wave RAM, including the per-sample keymaps and the
proven panel-assignment sequence.

Sibling to rxved, p2ked, emorphed, kwsed, x5ded, nanosyned and ensqsqed; it
follows the family's conventions.

![The two-pane browser in demo mode](docs/screenshots/browser.png)

*The two-pane browser in demo mode: banks and slots on the left, the selected
record's details and the key hints below. No MIDI port is open.*

## What ships in v1

- `tg500ed` — a Textual browser/editor for voices, performances, multis, drum
  kits and setup, plus the sysex library (`L`) and the read-only Wave RAM
  window (`W`). Backup/restore, undo, write gate and a demo unit are built in.
- `tg500cli` — the command line: port probe, status, backup/restore,
  import/export/send/store, init, sysex library (`db-*`), SY85 `.G01`
  inspection and conversion (`g01-*`), SDS sample backup/import/send
  (`sample-*`), library wave assets (`library-assets`) and panel assignment
  (`panel-assign`).
- The sample pipeline: decode `SY85WVALL` PCM and keymaps, plan samples for a
  voice/performance, send them over SDS, write `0040SA` keymaps, verify, then
  rewrite the voices and records. The library stores the same assets in a
  content-addressed sidecar and sends only what the unit is missing.
- Safety: full backup before a record write, an armed `SessionGate`,
  read-back after every record write, bulk-protect restore in `finally`.
  ROM/preset banks and the SY85 profile are never written.
- Protocol facts and the verified/inferred/unknown record are in
  [docs/RESOLUTION_NOTES.md](docs/RESOLUTION_NOTES.md); sample findings are in
  [docs/SAMPLE-IMPORT-PLAN.md](docs/SAMPLE-IMPORT-PLAN.md) and
  [docs/SAMPLE-LIBRARY-PLAN.md](docs/SAMPLE-LIBRARY-PLAN.md). Recursive and
  archive library import (and clearing the library) are described in
  [docs/LIBRARY-IMPORT-AND-CLEAR.md](docs/LIBRARY-IMPORT-AND-CLEAR.md).

## Use at your own risk — back up first

tg500ed is provided **as is, with absolutely no warranty and no liability**
for data loss or **hardware damage**. You assume all risk. Full terms:
[DISCLAIMER.md](DISCLAIMER.md).

Before using it, **make a full, current backup of every internal record on
your instrument** — setup, voices, performances, multis, drum kits and edit
buffers — and keep it off the machine you are editing on. These tools write to
hardware; a mistake, a bug, or an untested path could overwrite or corrupt
data. Test on a spare unit or in demo mode **before** connecting irreplaceable
equipment.

No record write happens without a backup and an armed write gate
(`--allow-write` on the command line, `w` in the browser). Sample writes have
their own caveats: the TG500 appends samples rather than overwriting a chosen
slot, and the record backup does not cover wave RAM. Take
`tg500cli sample-backup DIR` first when you need a way back.

## TG500 and SY85

The **TG500 is the verified target**. Protocol claims are checked against
Yamaha's TG500 manuals or measured on the author's unit, and measured facts
carry their date in [docs/RESOLUTION_NOTES.md](docs/RESOLUTION_NOTES.md).

The **SY85 is best effort and unverified**. It shares the TG500's model ID
(`0x29`), but its setup bulk format is `0065SY` where the TG500's is
`0066SY`, and it carries sequencer, rhythm and sample data this tool does not
drive. The SY85 profile is **read-only**: writes stay disabled until a real
SY85 is on the bench. Nothing here claims a write has been tested on an SY85.

## Not in v1

- Sequencer/song editing. See [TODO.md](TODO.md) for the remaining work.

## Install and run

```sh
git clone https://github.com/lentferj/tg500ed.git
cd tg500ed
python3 -m venv .venv
source .venv/bin/activate
.venv/bin/pip install -e .
```

That installs two commands: `tg500ed` (browser) and `tg500cli` (command line).
A developer working against a local checkout of `vinsynlib` installs it with
`.venv/bin/pip install --no-deps -e ../vinsynlib`.

```sh
tg500ed --demo        # browser on invented names, no hardware
tg500ed --scan        # probe every MIDI port and remember the unit
tg500ed               # browser, using the configured port
tg500cli ports        # list the MIDI ports
tg500cli --help       # the command line
```

## Browser basics

The browser has two panes: banks on the left, slots on the right. `tab`/`h`/`l`
switch panes; `↑↓` move; `enter` selects the focused slot on the unit
(bank-select + program change). `e` or `p` opens the editor. `w` arms the
write gate with a fresh full backup; `z`/`Z` undo one/all gated writes; `b`/`R`
back up or restore.

`I` imports a file, `L` opens the sysex library, `D` deduplicates it, `W` opens
the read-only Wave RAM window, and `?` opens the key map. `c` captures the
focused slot into the library. The status line always reports the gate state,
the current MIDI channel and what the last operation did.

Demo mode is the safe way to learn the UI: it opens no MIDI port and uses
invented names.

## Records: import, export and the sysex library

The record layer handles the four Yamaha bulk kinds — voice, drum,
performance and multi — plus setup and the edit buffers. Imports are planned
before anything is sent:

- `I` in the browser picks a file. The planner resolves performance→voice and
  multi→voice/performance dependencies, allocates or reuses destination slots,
  rewrites the pointers and writes dependencies first. The plan screen shows
  every step (`current` and `state` per step, plus a counts line) and the
  safety backup location; `ctrl+s` opens the named fence, and only `a` then
  `w` there writes through the armed gate and `WriteSession`, with read-back.
  Steps whose final bytes already match the destination (`identical`) are
  skipped.
- `tg500cli import FILE --to BANK` is the CLI equivalent; `--plan` prints the
  steps without a unit.
- `tg500cli export`, `send` and `store` handle file export, gated whole-file
  sending and storing the edit buffer. `dump`/`read` and `backup`/`restore`
  cover raw records and the full internal memory.
- `init`, `params`, `set-*`, `drum`, `multi`, `perf`, `setup`, `fx` and
  `pctable` read or change documented fields. A write always takes a safety
  backup first.

The sysex library (`L`) stores records with search, ratings, tags, notes,
favourites, dedupe, hide and erase. `D` (the dedupe screen) also has `s` for
**similar sounds**: voices on the same waveform that differ only slightly,
ranked for review (never merged or erased automatically). `l` previews a
voice there (`a` auto-previews as you move), and `←`/`→` jump between the two
voices of a pair. Rows whose records have linked wave assets are
marked `(s)`. Its import, capture, asset-detail and sample-aware send flows are
described under [TUI: the sysex library and its sample assets](#tui-the-sysex-library-and-its-sample-assets).
Library import also accepts a whole directory (`ctrl+d` in the picker) or a
supported archive (zip/gz/xz/tar; RAR is reported unsupported). Recursive
and archive scans stage only known import suffixes (`.syx`/`.sysex`/`.mid`/
`.midi`/`.g01`/`.g02`/`.bin`, plus archive-detected files), an explicitly
picked single file is still content-detected, and sample support files
(`Samples/`, `sampleNN.syx`, wave-only `.G01` companions) are quietly
skipped. The CLI form is `tg500cli db-import FILE` (recursive by default,
`--no-recursive` to stay at the top level, exit code 1 on partial success),
and `C` clears the library — assets before records, after a verified
backup — behind three confirmations ending in the exact phrase
`CLEAR LIBRARY` — see
[docs/LIBRARY-IMPORT-AND-CLEAR.md](docs/LIBRARY-IMPORT-AND-CLEAR.md).

A library row can also be used as an **import source** (`I` → “Sysex
library”). That path plans records, not wave assets; a selected voice that
references a user waveform is refused there rather than written with a
missing sample. Use the library screen's send path (`L` → `i`) when the
selection needs its samples: `i` freezes the visible rows, offers the
compatible writable target bank(s), reads the destination bank first (names
and payloads), then opens the mapping, the plan review and the named
arm-then-fire fence — and only then writes. A locked write gate or a
demo/no-real-port session refuses before any screen opens. Only assigned
rows are imported.

## Samples and wave RAM

The TG500 has two related but separate stores:

- **Program records** (voices, performances, multis, drums, setup) live in the
  internal banks and are the layer the record importer writes.
- **Wave RAM** holds up to 64 sample slots (1 MB in the standard
  two-SYEMB06 configuration) plus 64 user waveforms. A voice stores only a
  wave-memory bank and waveform number; it does not carry the sample data.

Each sample slot has a `0040SA` keymap: original key, low/high key, pitch,
loop mode and volume. The keymap's eight-byte name field is ignored by the
TG500. The **waveform table** (Enable/From/To and the waveform names) has no
MIDI read-back; `0040WV` requests are ignored. Names and assignment are
therefore panel-only, and the tool never claims to have read the table.

![The read-only Wave RAM window](docs/screenshots/wave-ram.png)

*The Wave RAM window (`W`) shows the live sample slots, the source worksheet
and the free-slot report. It never writes; the waveform half stays a
worksheet.*

### Where sample data comes from

- An SY85 `.G01`/`.G02` with an embedded `SY85WVALL` directory and PCM. Some
  1 MB sets ship as a directory `Disk1` plus a wave-only `Disk2`; the tool
  auto-detects the same-named companion beside `Disk1`, or accepts
  `--wave-disk2 FILE`.
- A sibling `Samples/` (or `samples/`) directory of `sampleNN.syx` SDS files.
  Their headers are authoritative for rate, length, loop and bit depth.
- Plain SDS `.syx` files, sent with `sample-send` or `sample-bank-send`.

The WVALL decoder handles the 512 KB and 1 MB layouts, absolute SIMM/volatile
bases (read relative to the image's lowest base) and the sample record's
256-word base. The Ambient/Techno corpus matches all 48 of its SDS files after
that decode. A last sample that runs past the shipped image is refused rather
than truncated.

### Rate and pitch: what the record really stores

The 30-byte sample record has no rate field. Bytes 1–2 are not a rate: byte 2
is the original key. Bytes 4–5 are the playback pitch code, the same value the
`0040SA` keymap carries (`0x200A` is Pitch 0).

The record's code is `key_code(original_key) + 125 + D`, where `D` is the
downward pitch shift from the **44.1 kHz wave-memory base**. `D = 0` is
44.1 kHz; `D = 994` is 22.05 kHz. The keymap pitch is `0x200A - D`; the
keymap's original-key field already supplies the key code.

The capture policy is:

1. A captured `Samples/` directory wins: use the SDS header's `period_ns` and a
   neutral keymap pitch.
2. Otherwise store embedded PCM at the 44.1 kHz base and write `0x200A - D`
   into the keymap.
3. An explicit `--period-ns` overrides the base and uses a neutral pitch for a
   caller who knows the source rate.

Library capture follows rules 1–3 automatically and records the provenance
(`sds`, `explicit` or `embedded-base`) with each sample. The device
`sample-import` command still requires `--period-ns` when it converts embedded
PCM without `--samples`; it does not guess a rate.

**Still owed:** a hardware A/B check that an embedded sample played at 44.1 kHz
with `0x200A - D` sounds identical to the same sample sent at its SDS period
with a neutral pitch. Until then the base+pitch path is a documented
inference, not a hardware pass.

### How a sample plan is built

```text
performance / multi
  └─ layers / parts → voices
       └─ wave bank + waveform number
            └─ sample group: PCM (SDS) + 0040SA keymaps
                 └─ target sample slots + waveform block
                      (panel Enable/From/To, names manual)
```

For a voice or performance selection:

1. Resolve the performance/multi layers to voices.
2. A preset or card voice (wave bank 0/1/2) needs no internal samples. A user
   voice (bank 3) names a waveform, which maps to its sample group in the
   source WVALL.
3. Collect the required samples and their `0040SA` keymaps, deduplicating
   across all voices. The device identity is **(PCM digest, keymap payload)**:
   identical PCM with different keymaps gets separate slots, because one slot
   has one keymap.
4. Reuse a device slot only when its PCM **and** keymap are compatible;
   otherwise allocate the next free slot. The planner reports the used and
   planned sample RAM and refuses an overflow before sending.
5. Build the keymaps, renumber the SDS headers to the planned target slots,
   and remap each voice's wave number to its planned waveform. A voice whose
   user waveform is not covered by the sample plan is refused unless the
   caller explicitly allows missing samples.
6. Write samples, then keymaps, verify them, and only then write the records.
   A failed sample phase aborts before any record write. If a later record
   write fails, the already-appended samples remain.

Library sends add one more rule: every occupied device slot is hashed and the
manifest is not trusted for reuse. Only samples whose full PCM digest and
keymap are missing are sent; keymaps are rewritten for every planned sample.

### Sending samples: the transaction and its limits

The TG500 accepts open-loop SDS and **appends** a received sample to the next
free slot; it does not overwrite the sample number in the header. The tool
therefore retargets each SDS header to the planned slot and verifies the batch
after it has been sent (a dump request would interrupt an in-flight receive).
Pacing defaults to 0.05 s between packets.

Verification levels are `full` (dump every sample back and compare PCM),
`headers` (compare length/rate/loop/header only) and `off` (skip the sample
probe; keymaps are still dump-back checked). The TUI plan screen cycles these
with `v`; the CLI uses `--sample-verify`.

The executor never runs Wave Initialize. A wave-RAM backup is a separate
operation (`sample-backup`); the combined import adapter writes a
`NO-BACKUP.txt` marker because the source files usually already exist. Use
`sample-backup` when a real dump is required.

`sample-import --records FILE --to BANK` is the one-transaction form:
backup → samples → keymaps → verify → records. It has been exercised on the
unit. Without `--records` it stops after the samples and keymaps. `--plan` is
fully offline.

### TUI: importing samples from a file

1. Press `I` in the browser and choose **File**. Pick the `.G01`/`.G02`,
   `.syx` or raw record file. If the container has several source banks,
   choose the bank, then the mode (whole bank, append, or single) and the
   destination bank. A single import asks for the target slot mapping.
2. The import plan screen lists every record step and, when the source has an
   embedded `SY85WVALL` or a sibling `Samples/`, the sample and keymap rows.
   The red panel row says whether Enable/From/To is still required.
3. If the source has no `Samples/` directory, the app asks for the embedded
   PCM rate (44.1 kHz, 22.05 kHz or 36 kHz) before planning. With captured
   `sampleNN.syx` headers there is no prompt; the headers win.
4. On the plan screen, `v` cycles sample verification (`full`, `headers`,
   `off`), `w` arms the write gate, and `ctrl+s` opens the named fence
   (`a` arms, `w` writes). `p` turns BulkPr off when it blocks bulk writes;
   `esc`/`q` cancels. The sample and keymap phase runs first — preflight
   validates the record writes and takes the required backup before the
   first sample byte; records are written only after it verifies.
5. After a successful import with user waveforms, the app offers the panel
   assignment. Position the unit on the printed start screen and confirm; the
   app drives the switches. Choose **Later** to keep the assignment pending,
   and press `A` in the browser to offer it again.

A source that cannot supply its samples (for example a library row imported
through `I` → **Sysex library**) is refused before writing a voice with a
missing user waveform. Use the library send path below instead.

### TUI: the sysex library and its sample assets

1. Press `L`. `I` imports a file into the library; `c` captures the focused
   slot. A library import captures wave assets automatically when the source
   has a `.G01`/`.G02`, a sibling `Samples/` or an embedded `SY85WVALL` tag,
   and links them to the imported rows. Linked rows show `(s)`. A voice that
   plays a user-RAM wave but has no samples linked shows `(s!)`: `d` or `A` on
   it says why (for example that its source disk's samples could not be
   captured), and the library announces such a failure once per file. A voice
   with the reverse switch on is recognised the same as any other (the wave
   bank is bits 0-1 of its byte, the reverse switch bit 2).
2. `A` opens the asset detail for the selected row: source, set digest,
   sample/keymap/waveform counts, ranges and pitches. `B` backs up the
   library, the `wave_assets.sqlite` sidecar and the device manifest.
3. Select one or more rows, arm with `w`, and press `i`. It no longer sends
   straight away: the visible rows are frozen, you choose among the
   compatible writable target bank(s), the destination bank is read first
   (names and payloads), and then the mapping screen, plan review and named
   fence follow — writes happen only after the fence. A locked gate or a demo/no-real-port
   session refuses before any screen opens. The mapping is two panes (source
   rows; every destination slot with its current program): only assigned
   rows are imported, and the state words (`unassigned`, `write`,
   `overwrite`, `identical`, `refused`) say what each assignment will do.
   When the selection has linked assets, the send hashes every occupied
   sample slot, reuses only compatible PCM+keymap slots, uploads the missing
   samples, rewrites keymaps, remaps the records and writes them; its
   preflight validates the record writes and takes the required backup
   before the first sample byte. The progress screen stays attached and Esc
   cancels cooperatively, and the writer reports
   written/identical/failed/unattempted counts.
4. After the records are written, the same panel-assignment prompt appears as
   after a file import. `A` repeats it later.
5. `f`, `*`, `t`, `n`, `V` and `D`/`E` manage favourites, ratings, tags,
   notes, duplicate removal and erase. `/` searches, `s` sorts and `v` changes
   the view (all → favourites → non-favourites → **hidden**). `H` hides the
   highlighted row without erasing it (in the hidden view it restores the row);
   an import never brings a hidden sound back.

The library-as-import-source path (`I` → **Sysex library**) plans records
only; it does not resolve the sidecar. Use `L` → `i` for a sample-aware send.

### TUI: the Wave RAM window

`W` opens a **read-only** inventory. `o` chooses a `.G01`/`SY85WVALL` source
for the waveform worksheet, `s` focuses the sample table, `w` focuses the
waveform table, and `r` reloads the live unit. It shows the `0040SA` fields,
SDS headers, free sample slots and the source worksheet; it never writes.
The waveform half is explicitly a worksheet because the TG500 has no table
read-back.

### CLI equivalents

```sh
# Read the unit's sample inventory (SDS headers + 0040SA keymaps)
tg500cli sample-info

# Dump every occupied sample to SDS files + manifest
tg500cli sample-backup wave-backup/

# Send captured SDS files in slot order
tg500cli sample-bank-send Samples/ --allow-write --yes

# Send one SDS sample with a pre-send backup and dump-back verify
# (unit in Wave Edit > Sample Dump > Receive)
tg500cli sample-send sample00.syx --allow-write --yes

# Plan a WVALL import without touching the unit
tg500cli sample-import set.G01 --period-ns 22675 --plan

# Send selected waveforms, using captured SDS headers when present
tg500cli sample-import set.G01 --waveform 25 --samples Samples/ \
    --allow-write --yes

# Send samples/keymaps and then the records in one transaction
tg500cli sample-import set.G01 --period-ns 22675 \
    --records set.G01 --to int1-voices --allow-write --yes
```

`sample-import` accepts `--waveform-offset N` to place the referenced
waveforms in a dense block starting at `N`; this is how repeated imports avoid
overwriting the previous set's waveform numbers. `--volume` sets the keymap
attenuation (`0` is full volume), `--gap`/`--timeout` tune the link, and
`--allow-missing-samples` is the explicit escape hatch for writing records
whose user waveform is not in the sample plan.

### Panel assignment: why it is a separate step

The waveform table is not readable or writable over MIDI, so a new or cleared
unit cannot be programmed by a bulk dump. `panel-assign` drives the twelve
remote switches with the sequence proven on the unit: leave the current screen,
open Utility → Wave Edit, enable the waveform, and raise `To` by
`samples - 1`. The unit sets `From` itself to the next free sample when a
waveform is enabled, so only `To` is driven.

That gives the sequence two hard preconditions:

- The panel must be on the Assign screen immediately before the first waveform
  to assign (W00 for the first block, or W(N-1) when using
  `--waveform-offset N`).
- The target ranges must be **fresh, contiguous and ascending**. A reused
  sample slot, a gap, an overlap, or two waveforms sharing one sample slot
  cannot be expressed by this sequence; the tool refuses automatic assignment
  and tells you to assign that waveform manually.

```sh
# Dry-run: print the switch taps, send nothing
tg500cli panel-assign set.G01 --dry-run

# Drive Enable/From/To for the set's waveforms
tg500cli panel-assign set.G01 --allow-write --yes

# Place the block at a later waveform number
tg500cli panel-assign set.G01 --waveform-offset 26 --allow-write --yes
```

In the browser, the same sequence is offered in a confirmation after a
sample-aware import or library send. Confirm **Assign waveforms** to drive it,
or choose **Later** and press `A` in the browser to offer it again. The prompt
names the start point: `W00 Assign (first block)` for the first block, or
`W(N-1) Assign` when the plan starts at waveform `N`. The TUI and CLI use the
same switch sequence and the same preconditions; neither can verify the
result.

Waveform **names** remain manual on the panel; there is no bulk message for
them, and the tool cannot verify the result. Confirm Enable, From/To and the
name on the unit's display after the switches stop.

### Library sample assets

The sysex library stores records, not wave memory. A `wave_assets.sqlite`
sidecar beside the library fills that gap:

- Samples, keymaps and whole wave sets are content-addressed, so identical
  bytes are stored once even across sets.
- A set records the source waveform worksheet, the sample data, the keymaps and
  links to the library rows that came from the same source. Linked rows show
  `(s)` and `A` opens the detail.
- Importing a `.G01`/`.G02` (or a file with a sibling `Samples/` directory or
  an embedded `SY85WVALL` tag) captures and links its assets. `db-import`
  captures by default; `--no-samples` skips that.
- A library send (`L` → `i`) goes through target choice, destination read,
  mapping, plan review and the fence before writing; it hashes every
  occupied sample slot, reuses only a compatible PCM+keymap, sends the
  missing ones, rewrites keymaps, remaps the records, writes them through
  the gate, and then offers the panel sequence. The status line reports
  samples sent and reused.
- `wave_device_state.json` beside the sidecar caches the waveform bases that
  were assigned. It is a cache, not the authority for sample reuse. A library
  backup includes the library, the sidecar and this manifest.

```sh
tg500cli library-assets capture set.G01 --db library.db
tg500cli library-assets stats --db library.db
tg500cli library-assets sets --db library.db
tg500cli library-assets backup --db library.db backup/
```

The CLI `db-send` still writes records only; the sample-aware send is the TUI
library path (`L` → `i`). There is no library restore command.

### What is verified, and what is still owed

Verified on the author's TG500:

- SDS sample send, keymap write and dump-back verification for a synthetic
  sample and for waveform 25 of the Ambient/Techno set.
- A combined sample+record run on the Proxima performance, including the
  voice and performance pointer rewrite.
- The Ambient/Techno 48-sample corpus matches its SDS files locally; the
  non-volatile Mega-DX7 and ProPiano sets capture and plan locally.

Still owed or deliberately unsupported:

- The base+pitch A/B check described above.
- A full bank send across SDS slots 48–63. Individual append tests did land
  and verify in slots 51–53; slots 0–47 have the broader evidence.
- A full Mega-DX7 round trip on the unit.
- The SIMM/volatile variants keep absolute bases; a last sample that runs past
  the shipped Disk2 is refused rather than padded.
- No per-sample delete. Rolling back wave RAM means Wave Initialize followed
  by a re-send, or append-only cleanup by the operator.
- No library restore command.
- Waveform names and the final panel result are panel-only; no read-back.

## Screenshots and help

The browser and Wave RAM shots above are captured from the demo unit; the
names are invented and the content is demo data, never a real instrument.

![The help and key-map screen](docs/screenshots/help.png)

*The help and key-map screen (`?`): every binding at a glance.*

Regenerate all shots with `tools/capture_screenshots.py`; `tg500ed --demo` is
the screen source (no hardware, no port). PNG output needs the optional
`cairosvg`; otherwise the tool writes SVGs.

## Preset banks and the printed catalog

Preset banks are ROM: the unit has no memory type to read, so the only way to
see their names is to select each program and read the edit buffer. The
browser does that lazily when a preset bank is focused — it reports the
progress and notes that **the unit's current program moves during the scan**;
nothing is written.

If you prefer instant names without touching the unit, download the TG500
manual from Yamaha's downloads library
(<https://usa.yamaha.com/audio/music-audio-production/downloads/>) and build
the printed catalog from it:

```sh
python tools/catalog_from_manual.py /path/to/TG500E1.pdf
```

The script uses `pdftotext` (poppler-utils) or accepts an already extracted
`.txt` file, reads the manual's voice and performance lists, and writes
`tg500/data/catalog.json` (gitignored). Printed names appear immediately for
preset banks; names read from the unit still win, and a disagreement is marked
`≠` in the browser. Factory internal-bank names are skipped by default because
your internal memory has probably changed; pass `--include-internal` to add
them.

## Configuration

`config.toml` is a local, gitignored settings cache. `tg500ed --scan` probes
every bidirectional MIDI port, remembers the one that answers, and strips
ALSA's client:port number so the remembered name survives a renumber. The tool
matches a MIDI port by name substring, never by ALSA client number. With no
remembered port, `tg500ed` starts in demo mode; `tg500cli ports` lists what the
host has.

## Licence

GPL-2.0-or-later. The full licence text is in [COPYING](COPYING); the
project's notices and third-party references are in [LICENSE](LICENSE).

## Third-party references

The protocol is transcribed from Yamaha's *TG500 Owner's Manual*, *TG500 MIDI
Data Format*, *SY85 Owner's Manual* and *SY85 MIDI Data Format*. None of those
documents is redistributed here, and no voice, wave or preset name from the
instruments is committed.

tg500ed is an independent project. It is not endorsed by, sponsored by,
affiliated with or supported by Yamaha Corporation. "Yamaha", "TG500" and
"SY85" are trademarks of Yamaha Corporation, used only to say which instrument
this program talks to.

No code or data from the brosilio/tg500 project is used. See
[DISCLAIMER.md](DISCLAIMER.md) for what is verified and what is not.

## AI assistance

tg500ed was built by its human author, **Jan Lentfer**, with AI support. The
ideas, the project direction and the hardware work are human; AI assisted with
writing the code, transcribing the manuals into parameter tables and drafting
the documentation.