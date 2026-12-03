# Resolution notes — tg500ed

Bench and decode findings. Confirmed vs inferred vs unknown.

## H01 — inventory (read-only), 2026-12-03

### Port probe

- Port substring probe: `ESI M4U XT MIDI 4` (client 68, port 3).
- TG500 confirmed on that port; profile `tg500` (verified), model id `0x29`.
- Device number reported by status: `15`.
- Writes allowed flag from status: yes (hardware writes remain gated by the app).

### Bulk protect

- Setup byte 6 (`bulk_protect_switch`) = `1` (on). Treat as on until H06.

### Inventory read (names + record counts)

| Bank | Kind | Slots | Records read | Notes |
|---|---|---|---|---|
| int1-voices | voice | 000-062 | 63 | |
| int1-drum | drum | 063 | 1 | name `DR Revrs` |
| int2-voices | voice | 000-062 | 63 | |
| int2-drum | drum | 063 | 1 | name `DR Voice` |
| int1-performances | performance | 000-063 | 64 | |
| multi | multi | 000-015 | 16 | |
| setup | setup | 000 | 1 | name `?` |

- `scan` read 208 names from 6 banks (ROM and card banks need a bank select and are not read).
- Dumped read-only copies to `/tmp/opencode/h01-*.syx` (not committed; gitignored data).

### Pre-implementation backup

- Path: `~/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
- Manifest records: 213 (to be re-verified in H02).
- Run backup: not yet taken (H02).

### Confirmed vs inferred vs unknown

- Confirmed: port, device number, model id, bulk protect on, record counts above.
- Inferred: none new in H01.
- Unknown: ROM/card bank contents (not read; bank select required); card slots absent.

## H02 — app backup, 2026-12-03

### Paths

- Pre-implementation backup: `/home/lentferj/git-repos/tg500ed-backups/2026-12-03-pre-implementation/`
- App backup: `/home/lentferj/git-repos/tg500ed/backups/2026-12-03-autonomous/`

### Verification

- App backup records: 212 (all checksums valid; all file SHA-256 match manifest).
- Pre-implementation backup records: 213 total, of which 212 checksum-valid and one
  `edit-drum` (`0065DR`, mt=127, mn=0) with `no reply` (no file written).
- Common successful records: 212; SHA-256 matches for all 212.
- The only difference is the documented no-reply drum edit buffer; it is absent from
  both the pre-implementation file set and the app backup.

### Confirmed vs inferred vs unknown

- Confirmed: app backup matches the pre-implementation backup for every record the
  unit will dump; all 212 app records have valid checksums.
- Inferred: none new in H02.
- Unknown: whether the drum edit buffer can be read by any alternate bank select; it
  did not answer direct requests or requests after int1-drum selection.
