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
| O | cycle_sort | Sort (slot order, name, sample voices first) |
| d | detail | Detail (parameters and referenced samples) |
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
| w | arm_write_wait | Arm write |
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
| Home / Pos1 | cursor_home | First row of the focused bank or slot list |
| End | cursor_end | Last row of the focused bank or slot list |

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
(not the unit), `c` captures the edit buffer, `i` opens the reviewed import
below for the visible rows, `l` previews only the edit buffer,
`a`/`p` auto-preview/auto-play, `v` view, `s` sort, `/` search, `f` favourite,
`*`/`t`/`n` rating/tags/note, `V` rating filter, `w` gate, `D` dedupe, `E`
erase, `H` hide (restore in the hidden view that ends the `v` cycle),
`esc`/`q` close. Arm the gate with `w` before `i`; a locked gate or a
demo/no-real-port session refuses before any screen opens. Auto-play auditions
after a verified preview. An empty library names the two ways to add the first
record.

Automatic safety copies (arming, import, init, send, store, restore, library
send) are written under `backups/safety/`, not `/tmp`, so they survive a
reboot. A whole-bank init (`Ctrl+N`) is not a single undo step: `z` restores
one record and `Z` drains the whole session log. The confirmation shows the
exact bank backup directory; restore it with `R` on that directory, or import
its `.syx` files manually.

`?` is contextual: in the library window it explains the library's keys, in the
dedupe screen it explains dedupe (exact duplicates, similar sounds, hiding,
auditioning); everywhere else it is the general key map.

The dedupe screen (`D`) lists exact duplicate groups: `k`/`enter` keep the best
and discard the rest, `m` merges one row into the survivor, `d` discards one
row, `H` hides one row instead (reversible), `r` reloads and `esc`/`q` closes.
`l` previews the highlighted voice (it loads into the unit's edit buffer, like
the library window); that needs the write gate, so `w` arms it here. `a`
turns on auto-preview (the voice under the cursor, or the focused side of a
pair, loads after a short pause) and `p` toggles the audition after a verified
load. Both toggles are the library window's own saved settings, so a choice in
one window is the other's too. A refused preview (a locked gate above all) is
shown in red on the status line and as a toast, and a refused auto-preview
turns itself off rather than repeating the warning on every move.
`s` switches to **similar sounds**: voices on the same waveform that differ only
slightly, scored out of 100 (a ranking, not a probability) and scanned in the
background. It is review only — `enter` compares the pair parameter by
parameter. `/` narrows the list by voice name (regex, either voice of a pair;
`esc` clears it before leaving the view). `←`/`→` (or `tab`) jump between the first and second voice of the
pair, marked `▶`: `l` previews that voice and `H` hides it, so a pair can be
auditioned side by side. `1`/`2` hide the first or second voice directly, `r`
rescans, and `s`/`esc` return to the exact view (and stop a running scan). User-RAM waves are compared
by their sample content, and voices whose wave cannot be verified are counted
and left out.

Inside the editor / import preview, `[` and `]` step editor pages (voice osc/pitch/LFO/…,
performance layer, multi part, drum key) and `Esc`/`q` close. Other pushed
screens use their own bindings (`RemoteScreen`, `DedupeScreen`, `BackupModal`,
library). `I` first chooses the source: a file or the sysex library. The library source
groups its rows by Yamaha kind (voices, performances, …), then both sources use
the same source-bank → whole/append/single → target-bank → mapping flow. In the
mapping screen (`ImportSingleScreen`) there are two panes: left `#source-table`
(`#`, name, target, state, non-ROM) and right `#slot-table` (`#`, current
program) showing every destination slot. `tab`/`shift+tab` switch pane focus;
moving the source cursor follows its assigned destination slot without changing
assignments. `space` assigns the highlighted source row to the lowest unused
blank/INIT slot; digits then `enter` type a slot number; `enter` in the
destination pane assigns the highlighted slot to the highlighted source row
(refused if held by another row); `u` unassigns; `A` assigns all; `U` clears;
`F` cycles the source rows all → favourites → non-favourites (library rows
carry their favourite flag; a file source reports that it has none); `l`
previews a performance strictly (free/identical voice slots only); `L`
pre-listens (overwrite — allows borrowing and restoring voice slots when the
target bank is full); `w` arms the write gate; `p` turns BulkPr off; `ctrl+s`
opens the plan review (it does not write); `esc`/`q` goes back. Only assigned
rows are imported.

State words: `unassigned` (dim), `write` (blank/INIT-named destination),
`overwrite` (bold red — destination holds a named program), `identical` (dim —
final bytes equal the destination's), `refused` (red, reason in the status
line). A mapped destination `#` is bold, bold-red when it destroys a named
program. The status line names the highlighted row's target:
`will overwrite slot 05: "Old" -> "New"` or `writes into empty slot 07`. A slot
named `INIT`/`INIT …` counts as empty for display only; the fence still lists
every destination.

For performances, the `non-ROM` column counts the active layers that
address a non-ROM voice (internal or card); preset layers are ROM and are not
counted. The import preview adds `i` to open the mapping;
`Esc`/`q` in the import flow steps back one screen (mapping → target bank →
mode → source bank/file picker → File/Sysex source) without redoing the earlier
choices; a running import reports `n/m` progress and `Esc` stops it between
records (writes already sent stay undoable). The plan review
(`ImportPlanScreen`) shows `current` and `state` per step plus a counts line
(`N writes · M named overwrites · K identical (skipped) · D dependency
records`) and a review-aware prompt; there `w` arms the gate, `p` turns BulkPr
off, `v` cycles sample verification, `ctrl+s` opens the fence, `esc`/`q` goes
back. The fence (`ImportFenceScreen`) lists every destination with the name it
replaces: `a` arms, `w` writes (only while armed), `esc`/`q` cancel, and any
other key disarms; opening or arming sends nothing. The writer skips
`identical` steps, keeps dependency order, and reports
written/identical/failed/unattempted counts; record-level undo and the safety
backup are kept. Library performance/multi imports now pull their referenced
voices from the library by provenance and rewrite the pointers;
dependency-aware imports and linked sample/wave sends keep working, with
preflight that validates the record writes and takes the required backup
before the first sample byte. See `docs/IMPORT-DEPENDENCIES.md` for the rules
and remaining limits.

Samples and keymaps are sent before records. `v` cycles sample verification (full/headers/off). `(s)` marks user-RAM voices. `W` stays read-only: it reads `0040SA`
keymaps and SDS headers, shows the `SY85WVALL` worksheet, builds a source
manifest from the `.G01`/`SY85WVALL` chosen with `o`, and lists the free
sample slots. It writes nothing. The import preview (`I` → plan) shows a
read-only sample/keymap table (sample number, frames, target slot,
waveform, role) and a red "panel assignment required" row while waveform
Enable/From/To and names are unconfirmed. The plan's `ctrl+s` only opens the
fence; Enable/From/To and names stay panel-only.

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
