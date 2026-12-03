<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# Tools

This directory holds the project's reverse-engineering and screenshot
helpers, not part of the installed package.

`fxsweep.py` (T15/T16) measures the TG500's effect slot map from a real unit:
it selects each effect type in an edit buffer, changes one logical parameter
at a time, and diffs the dump to find which of the twelve two-byte slots
moved. It writes `tg500/data/effects.json`, which is gitignored because it is
measured hardware data. It never runs from `make check`; it refuses to start
without an explicit `--port` and `--arm-writes`, and it changes only the edit
buffer.

`extract_catalog.py` (T21) and `capture_screenshots.py` (T44) follow.
