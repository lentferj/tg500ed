<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# No warranty, and back up first

tg500ed is provided **as is, with absolutely no warranty and no liability**
for data loss or **hardware damage**. You assume all risk. The full terms
are the GNU General Public License, version 2 or later; see `COPYING` and
`LICENSE`.

**Back up your instrument before this program writes anything.** A write
to the TG500's memory replaces a voice, performance, multi, drum kit or
setup that somebody made. Before the first write, take a full backup of
every internal record -- setup, Int1 and Int2 voices, Int1 performances,
multis, drum kits and the edit buffers -- and keep it somewhere that is
not the machine you are editing on. The backup is a set of files, not a
feeling: check that every record in it has a valid checksum and that you
can read it back.

The program is built to enforce the same rule: **no write without a full
backup**. The write gate is locked by default (`--allow-write` on the
command line, `w` in the browser), every write will name what it replaces,
and every write will be followed by a read-back and recorded for undo. If
the backup cannot be taken, nothing is written. If a read-back does not
match, the write is reported as a failure, not as a success. The write
path follows exactly this rule in the shipped code: a full backup is taken
first, the `SessionGate` is armed, the record is written through
`WriteSession`, and it is read back and compared; bulk protect is restored
in `finally`. ROM and preset banks and the SY85 are never written.
**Test on a spare unit first** if you have one. Do not point a new version
of this software at irreplaceable work until you have seen it read, write
and restore a record you do not mind losing.

# What this project knows, and how well

The protocol is transcribed from Yamaha's published manuals:

- *TG500 Owner's Manual* -- bank model, play modes, panel operations,
  effect types and the factory-reset procedure.
- *TG500 MIDI Data Format* -- the wire specification: frames, checksums,
  bulk formats and the parameter tables.
- *SY85 Owner's Manual* and *SY85 MIDI Data Format* -- the SY85 profile.
  The SY85 shares the TG500's model ID (`0x29`) but has a different setup
  bulk format (`0065SY` instead of `0066SY`) and extra sequencer, rhythm
  and sample data this tool does not drive.

The TG500 is the verified target. The SY85 profile is **best effort and
unverified**: it is read-only, and SY85 writes stay disabled until a real
SY85 is on the bench.

Anything not in the manuals is measured on the author's own instrument and
recorded as a measurement, with the date and the port. A fact that is
neither documented nor measured is marked unknown rather than guessed.

# Yamaha's content is not redistributed here

No voice, performance, multi, drum-kit, wave or preset name from the
instrument appears in this repository. The name catalogue is generated at
runtime from the user's own unit or backup and is gitignored; the tests,
fixtures and demo data use invented names.

# Factory reset is the last resort

If the unit is left in a state you cannot restore, the TG500 Owner's Manual
documents a factory reset that returns it to its shipped contents. **That
erases everything you have stored, including work that was never backed
up.** It is the last resort, not the first: restore from a backup first,
and use the factory reset only when a backup does not exist or cannot be
made to load. The procedure is in the manual; this program does not send
it.

# The write gate and the SY85

The write gate is a family invariant, not a preference. It cannot be
disabled by configuration, and the SY85 profile cannot write at all in this
release. A refusal is not a bug; it is the fence.

# AI assistance

tg500ed was built by its human author, **Jan Lentfer**, with AI support.
The ideas, the project direction and the hardware work are human; AI
assisted with writing the code, transcribing the manuals into parameter
tables, and drafting the documentation. Every protocol claim is marked
with what it rests on -- a manual page, a bench measurement, or an
inference -- so a wrong one can be found and corrected rather than
believed.
