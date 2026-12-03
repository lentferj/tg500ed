<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# tg500ed

A terminal browser, editor and librarian for the **Yamaha TG500** AWM tone
generator, with a best-effort **SY85** profile.

Sibling to rxved, p2ked, emorphed, kwsed, x5ded, nanosyned and ensqsqed; it
follows the family's conventions.

**This repository is at the skeleton stage.** The licence, packaging,
configuration template, the demo device and the application shell exist:
`tg500ed --demo` opens a two-pane browser on invented names, and
`tg500cli ports` lists the MIDI ports it can see. The protocol layer, the
editors and the library are not implemented yet, so nothing can read from or
write to an instrument. The feature list below is the target, not a
description of shipped behaviour. `docs/IMPLEMENTATION-PROMPT.md` is the plan.

## ⚠️ Use at your own risk — back up first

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
the measured facts are labelled with their date.

The **SY85 is best effort and unverified**. It shares the TG500's model ID
(`0x29`), but its setup bulk format is `0065SY` where the TG500's is
`0066SY`, and it carries sequencer, rhythm and sample data that this tool
does not drive. The SY85 profile is therefore **read-only**: SY85 writes
stay disabled until a real SY85 is on the bench. Nothing in this
repository should be read as a claim that a write has been tested on an
SY85.

## Not in v1

- Sample dump and wave editing.
- Sample import and export.
- Sequencer editing.

They are recorded in [TODO.md](TODO.md). The TG500 sample-dump
documentation is read for the protocol notes, but no code is written for
it in v1.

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
tg500ed               # the browser, using the configured port
tg500cli ports        # list the MIDI ports
tg500cli --help       # the command line
```

Only `tg500cli ports` and the demo browser are implemented so far. Every
other CLI verb reports that it is not implemented in this card and exits 2.
The TUI does not read or write an instrument yet.

## Configuration

`config.toml` ships with an empty `port` and `device_number = 16`. The
tool matches a MIDI port by name substring, never by ALSA client number,
because client numbers change between boots and between interfaces. The
bench port for this project is `ESI M4U XT MIDI 4`; another machine will
name its port differently, so leave `port` empty and let the tool list
what is present.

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
