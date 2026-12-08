<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors -->

# Key map

Generated from `Tg500edApp.BINDINGS`. Later screens add their own bindings;
this file mirrors the application shell, not every modal.

| Key | Action | Description |
|---|---|---|
| q | quit | Quit |
| ? | help | Help |
| Tab | next_pane | Next pane |
| Shift+Tab | prev_pane | Previous pane |
| h | prev_pane | Previous pane |
| l | next_pane | Next pane |
| Down | cursor_down | Move down |
| Up | cursor_up | Move up |
| j | cursor_down | Move down |
| k | cursor_up | Move up |
| Enter | select | Select on the unit (Bank Select + PC) |
| Double-click | select | Select the clicked slot (same as Enter) |
| p | open_editor | Open the focused slot's editor |
| e | open_editor | Open the focused slot's editor (family key) |
| g | open_global | Open the setup/global record |
| i | device_info | Device info (port, channel, gate) |
| [ | channel_down | Channel - |
| ] | channel_up | Channel + |
| c | pick_channel | Set channel |
| f | toggle_favourite | Favourite |
| * | edit_rating | Rating |
| t | edit_tags | Tags |
| n | edit_note | Note |
| v | cycle_favourites | View |
| F | cycle_favourites | View |
| V | rating_filter | Rating filter |
| C | pick_categories | Categories |
| Ctrl+F | search_fields | Search fields |
| S | preset_scan | Read preset bank names (second press stops) |
| Ctrl+P | preset_scan | Read preset bank names (alias of `S`) |
| Ctrl+Shift+P | preset_rescan | Re-read preset names |
| a | toggle_auto_load | Auto-load (select on cursor; persisted) |
| z | undo | Undo (family key; `u` also works) |
| Z | undo_all | Undo all (family key; `U` also works) |
| w | arm_write | Arm write |
| W | wave_ram | Wave RAM / sample map (read-only; source manifest, free slots) |
| A | assign_waves | Drive the pending waveform Enable/From/To sequence |
| N | init | Init record |
| Ctrl+N | init_bank | Init every record in the focused bank |
| Ctrl+O | remote | Remote panel |
| b | backup | Backup (`B` also works) |
| R | restore | Restore |
| r | reload | Reload banks / live names |
| Ctrl+S | scan | Scan MIDI ports and reconnect |
| / | focus_search | Search |
| I | import | Source chooser (file / sysex library) → whole / append / single mapping |
| L | library | Library |
| D | dedupe | Dedupe |
| x | effects | Effects editor |
| Ctrl+E | export | Export slot |
| E | export_bank | Export bank |
| s | send | Send file |
| o | store | Store edit buffer |
| Esc | clear_search | Clear search |

Favouriting or annotating a slot keeps the cursor on that slot. The browser
restores bank, slot, view, rating and category filters from
`config.toml` on launch (the launcher always names the path). The marker
column shows `♥` for a favourite and `≠` when the printed catalog name differs
from the live name read from the unit (case and spacing are ignored).

`v`/`F` cycles three views: all slots in the current bank → favourites in the
current bank → favourites in every bank of the current kind (all voice banks,
all performance banks, and so on). The `Slot` column (`I1-00`, `P1-04`, …)
tells the banks apart in the combined view.

The sysex library (`L`) has its own legend: `I` adds a file to the **library**
(not the unit), `c` captures the edit buffer, `i` sends the visible selection
to the machine's first writable stored bank, `l` previews only the edit buffer,
`a`/`p` auto-preview/auto-play, `v` view, `s` sort, `/` search, `f` favourite,
`*`/`t`/`n` rating/tags/note, `V` rating filter, `w` gate, `D` dedupe, `E`
erase, `esc`/`q` close. Arm the gate with `w` before `i`; auto-play auditions
after a verified preview. An empty library names the two ways to add the first
record.

Automatic safety copies (arming, import, init, send, store, restore, library
send) are written under `backups/safety/`, not `/tmp`, so they survive a
reboot. A whole-bank init (`Ctrl+N`) is not a single undo step: `z` restores
one record and `Z` drains the whole session log. The confirmation shows the
exact bank backup directory; restore it with `R` on that directory, or import
its `.syx` files manually.

Inside the editor / import preview, `[` and `]` step editor pages (voice osc/pitch/LFO/…,
performance layer, multi part, drum key) and `Esc`/`q` close. Other pushed
screens use their own bindings (`RemoteScreen`, `DedupeModal`, `BackupModal`,
library). `I` first chooses the source: a file or the sysex library. The library source
groups its rows by Yamaha kind (voices, performances, …), then both sources use
the same source-bank → whole/append/single → target-bank → mapping flow. In the
mapping table `F` cycles the source rows all → favourites → non-favourites
(library rows carry their favourite flag; a file source reports that it has
none). `l` pre-listens a performance strictly (free/identical voice slots
only); `L` allows borrowing and restoring voice slots when the target bank is
full. For performances, the `non-ROM` column counts the active layers that
address a non-ROM voice (internal or card); preset layers are ROM and are not
counted. The import preview adds `i` to map and write the parsed records;
`Esc`/`q` in the import flow steps back one screen (mapping → target bank →
mode → source bank/file picker → File/Sysex source) without redoing the earlier
choices; a running import reports `n/m` progress and `Esc` stops it between
records (writes already sent stay undoable). Library performance/multi imports
now pull their referenced voices from the library by provenance and rewrite
the pointers; the flat `i` send does not rewrite them and warns instead. See
`docs/IMPORT-DEPENDENCIES.md` for the rules and remaining limits.

Samples and keymaps are sent before records. `v` cycles sample verification (full/headers/off). `(s)` marks user-RAM voices. `W` stays read-only: it reads `0040SA`
keymaps and SDS headers, shows the `SY85WVALL` worksheet, builds a source
manifest from the `.G01`/`SY85WVALL` chosen with `o`, and lists the free
sample slots. It writes nothing. The import preview (`I` → plan) shows a
read-only sample/keymap table (sample number, frames, target slot,
waveform, role) and a red "panel assignment required" row while waveform
Enable/From/To and names are unconfirmed. The import write (`ctrl+s`/`i` in
the preview) still writes records only: it never sends samples or keymaps
and does not assign waveforms; Enable/From/To and names stay panel-only.

Stored-record editors (voice, performance, multi, drum, setup) are editable
when the slot is a writable internal record: `+`/`-` change the focused
parameter, `Enter` saves the whole record through the armed gate (fresh
backup, `WriteSession` read-back, undo inverse), `r` reverts unsaved changes,
`u` undoes the last save, `n` renames the record (8 characters, saved with the
rest), and `w` arms the gate. The effects page edits the
current effect type's measured parameters when the map knows them, and lists
the measured types (or refuses) otherwise.

The voice editor pages follow the printed manual's Voice Edit structure
(`[`/`]`): `common` (2-1 Level), `osc` (3-1 Oscillator), `aeg` (3-2),
`filter` (3-3, including the FEG levels/rates), `peg` (3-4), `lfo` (3-5),
`ctrl` (3-6 Controller) and `effect` (3-7 mode/types/levels/send). Each page
lists only its own parameters; together they cover all 129 voice bindings,
which a test asserts. `x` still opens the measured-parameter effects map.
