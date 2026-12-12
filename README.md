<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# tg500ed

A terminal browser, editor and librarian for the **Yamaha TG500** AWM tone
generator, with a best-effort **SY85** profile.

Sibling to rxved, p2ked, emorphed, kwsed, x5ded, nanosyned and ensqsqed; it
follows the family's conventions.

![The two-pane browser in demo mode](docs/screenshots/browser.png)

*The two-pane browser in demo mode: banks and slots on the left, the selected
record's details and the key hints below. No MIDI port is open.*

## What ships in v1

- `tg500ed` — a Textual two-pane browser/editor for voices, performances,
  multis, drum kits and setup, with library browsing, backup/restore/undo and
  a demo mode on invented names (`--demo`, no hardware, no port).
- `tg500cli` — the command line: port probe, status, backup/restore, import/
  export/send/store, init, sysex library (`db-*`), SY85 `.G01` inspection,
  conversion and direct import (`g01-info`, `g01-convert`, `import
  --source-bank`), sample import/export/send (`sample-import`, `sample-send`,
  `sample-backup`, `sample-info`), wave-asset capture (`library-assets`),
  panel assignment (`panel-assign`), render/spec/JSON.
- Sample workflow: capture SY85 WVALL images (with optional SDS headers),
  store per-sample keymaps, send missing samples and keymaps to wave RAM,
  remap voices, update the device waveform manifest, drive the proven panel
  assignment sequence (`panel-assign`).
- Safety: full backup before any write, an armed `SessionGate`, write plus
  read-back, bulk-protect restore in `finally`. ROM/preset banks and the
  SY85 are never written.
- Protocol notes and confirmed-vs-inferred-vs-unknown record in
  `docs/RESOLUTION_NOTES.md`.

## Use at your own risk — back up first

tg500ed is provided **as is, with absolutely no warranty and no
liability** for data loss or **hardware damage**. You assume all risk.
Full terms: [DISCLAIMER.md](DISCLAIMER.md).

Before you use this software, **make a full, current backup of every
internal record on your instrument** — setup, voices, performances,
multis, drum kits and edit buffers — and keep it off the machine you are
editing on. These tools can write to hardware; a mistake, a bug, or
untested output could overwrite or corrupt data. Test on a spare unit or
in demo mode **before** connecting irreplaceable equipment.

No write is performed without a full backup first, and no write is
performed unless the write gate is armed (`--allow-write` on the command
line, `w` in the browser).

## TG500 and SY85

The **TG500 is the verified target**. Every protocol claim is checked
against Yamaha's TG500 manuals or measured on the author's own unit, and
the measured facts are labelled with their date in
`docs/RESOLUTION_NOTES.md`.

The **SY85 is best effort and unverified**. It shares the TG500's model ID
(`0x29`), but its setup bulk format is `0065SY` where the TG500's is
`0066SY`, and it carries sequencer, rhythm and sample data that this tool
does not drive. The SY85 profile is therefore **read-only**: SY85 writes
stay disabled until a real SY85 is on the bench. Nothing in this
repository should be read as a claim that a write has been tested on an
SY85.

## Not in v1

- Sequencer editing.

They are recorded in [TODO.md](TODO.md).

## Install and run

```sh
git clone https://github.com/lentferj/tg500ed.git
cd tg500ed
python3 -m venv .venv
source .venv/bin/activate
.venv/bin/pip install -e .
```

That installs two commands: `tg500ed`, the terminal browser, and
`tg500cli`, the command line. A developer working against a local checkout
of `vinsynlib` installs it with
`.venv/bin/pip install --no-deps -e ../vinsynlib`.

```sh
tg500ed --demo        # the browser on invented names, no hardware
tg500ed --scan        # probe every MIDI port and remember the unit
tg500ed               # the browser, using the configured port
tg500cli ports        # list the MIDI ports
tg500cli --help       # the command line
```

## Key workflows

### Sample import & wave RAM

```sh
# Import a SY85 .G01 with embedded WVALL + optional SDS headers
tg500cli sample-import --allow-write --yes file.G01

# Import records + samples together (library-aware)
tg500cli sample-import --allow-write --yes --records file.G01

# Send a directory of SDS .syx samples in slot order
tg500cli sample-bank-send --allow-write --yes samples/

# Inspect wave RAM inventory
tg500cli sample-info
```

### Library asset capture & send

```sh
# Capture a .G01's wave assets and link library rows
tg500cli library-assets capture --db library.db file.G01

# List captured wave sets
tg500cli library-assets sets --db library.db

# Send library records with linked wave assets (TUI: L → i)
tg500cli db-send --allow-write --yes --db library.db 1 2 3
```

### Panel assignment

```sh
# Drive the proven Wave Edit Enable/From/To sequence
tg500cli panel-assign --allow-write --yes
```

### Library management

```sh
# Import records into the library
tg500cli db-import file.syx --db library.db

# Send library records to the unit
tg500cli db-send --allow-write --yes --db library.db 1 2 3

# Backup the library + sidecars
tg500cli library-assets backup --db library.db backup/
```

## Screenshots and help

The browser screenshot above is captured from the demo unit; the names are
invented and the content is demo data, never a real instrument.

![The help and key-map screen](docs/screenshots/help.png)

*The help and key-map screen (`?`): every binding at a glance.*

Regenerate both with `tools/capture_screenshots.py`; `tg500ed --demo` is the
screen source (no hardware, no port). PNG output needs the optional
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
ALSA's client:port number so the remembered name survives a renumber. The
tool matches a MIDI port by name substring, never by ALSA client number.
With no remembered port, `tg500ed` starts in demo mode; `tg500cli ports`
lists what the host has.

## Licence

GPL-2.0-or-later. The full licence text is in [COPYING](COPYING); the
project's notices and third-party references are in [LICENSE](LICENSE).

## Third-party references

The protocol is transcribed from Yamaha's *TG500 Owner's Manual*, *TG500
MIDI Data Format*, *SY85 Owner's Manual* and *SY85 MIDI Data Format*.
None of those documents is redistributed here, and no voice, wave or
preset name from the instruments is committed.

tg500ed is an independent project. It is not endorsed by, sponsored by,
affiliated with or supported by Yamaha Corporation. "Yamaha", "TG500" and
"SY85" are trademarks of Yamaha Corporation, used only to say which
instrument this program talks to.

No code or data from the brosilio/tg500 project is used. See
[DISCLAIMER.md](DISCLAIMER.md) for what is verified and what is not.

## AI assistance

tg500ed was built by its human author, **Jan Lentfer**, with AI support.
The ideas, the project direction and the hardware work are human; AI
assisted with writing the code, transcribing the manuals into parameter
tables and drafting the documentation.