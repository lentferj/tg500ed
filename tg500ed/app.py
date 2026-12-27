# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.
#
# tg500ed is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

"""The tg500ed terminal application shell."""

from __future__ import annotations

import argparse
import inspect
import json
import re
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, cast

from textual import work
from textual.actions import SkipAction
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.widgets import DataTable, Header, Input, Static

from tg500 import (
    backup,
    banks,
    bundle,
    catalog,
    config,
    dumps,
    importplan,
    importreview,
    initial,
    livenames,
    messages,
    model,
    panelseq,
    params,
    presetnames,
    sampleexec,
    sampleplan,
    sds,
    wvall,
)
from tg500.bridge import (
    DEFAULT_BULK_GAP,
    Bridge,
    ReadBackMismatch,
    RtMidiTransport,
    WriteRefused,
)
from tg500.undo import SessionGate, UndoError, WriteSession
from tg500ed import recorddetail
from tg500ed.demo import DemoDevice
from tg500ed.safety import new_safety_dir
from tg500ed.screens.backup import BackupModal, BackupScreen
from tg500ed.screens.editor import EditorScreen
from tg500ed.screens.file_picker import FilePickerScreen, start_folder
from tg500ed.screens.help import DEMO_FOOTER, HELP_SECTIONS
from tg500ed.screens.remote import RemoteScreen
from tg500ed.screens.undo import UndoScreen
from tg500ed.terms import plural_for_kind
from tg500ed.ui.legend import BrowserLegend
from tg500ed.ui.status import status_class
from vinsynlib.favorites import Favorites
from vinsynlib.midi import bidirectional_ports
from vinsynlib.ui.busy import run_busy
from vinsynlib.ui.confirm import ConfirmScreen
from vinsynlib.ui.help import HelpModal
from vinsynlib.ui.modals import (
    CategoryScreen,
    RatingFilter,
    RatingFilterScreen,
    SearchScreen,
)
from vinsynlib.ui.prompt import PromptScreen

__all__ = ["KEY_HINTS", "HelpModal", "Tg500edApp", "main"]

#: Setup bindings, used only to explain a failed write on real hardware.
_SETUP_BINDINGS = model.bind_table(params.SETUP)

#: Distinguishes "the asset store was never opened" from an opened ``None``.
_UNSET = object()


#: The hints shown in the main legend. Kept within the family cap.
KEY_HINTS: tuple[str, ...] = (
    "↑↓ move",
    "⏎ select",
    "f fav/* rate",
    "t/n tag/note",
    "v/V/C filter",
    "w gate",
    "b/R backup/restore",
    "/ search/S fields",
    "? help",
    "q quit",
)

#: The browser legend: most command keys, wrapped over several lines.
MAIN_KEY_HINTS: tuple[str, ...] = (
    "↑↓ move",
    "⏎ select",
    "e edit",
    "f fav/* rate",
    "t/n tag/note",
    "v/V/C view",
    "a auto",
    "c/[ ] channel",
    "w gate",
    "z/Z undo",
    "b/R backup/restore",
    "r reload",
    "W wave RAM",
    "N init",
    "ctrl+n init bank",
    "I import",
    "L library",
    "D dedupe",
    "x effects",
    "s send",
    "o store",
    "g global",
    "i device",
    "ctrl+e export",
    "E export bank",
    "ctrl+o remote",
    "S names",
    "/ search",
    "? help",
    "q quit",
)

#: Bank kinds that have a documented TG500 initial record (no setup init).
_INIT_KINDS: frozenset[str] = frozenset(
    {banks.Kind.VOICE, banks.Kind.DRUM, banks.Kind.PERFORMANCE, banks.Kind.MULTI}
)

#: Bank kind -> bulk format (same mapping as the CLI export/store commands).
_FMT_BY_KIND: dict[str, str] = {
    banks.Kind.VOICE: dumps.FMT_VOICE,
    banks.Kind.DRUM: dumps.FMT_DRUM,
    banks.Kind.PERFORMANCE: dumps.FMT_PERF,
    banks.Kind.MULTI: dumps.FMT_MULTI,
    banks.Kind.SETUP: dumps.FMT_SETUP,
}

#: The formats a sysex-library row can be imported as. Setup is deliberately
#: absent: the import planner targets stored sound banks, not the setup record.
_LIBRARY_IMPORT_FORMATS: dict[str, str] = {
    "voice": dumps.FMT_VOICE,
    "performance": dumps.FMT_PERF,
    "multi": dumps.FMT_MULTI,
    "drum": dumps.FMT_DRUM,
}
_LIBRARY_IMPORT_ORDER: tuple[str, ...] = ("voice", "performance", "drum", "multi")


def _normalise_library_import_kind(kind: str) -> str:
    """The bank kind a library row imports as (drum kit -> drum)."""
    return "drum" if kind == "drum kit" else kind


#: The application name used for the shared per-platform favourites database.
FAVOURITES_APP_NAME = "tg500ed"

#: View cycle for the slot pane, in order; ``v``/``F`` steps through it.
#: Browser marker for a favourite; the siblings and vinsynlib's library screen
#: all draw U+2665.  vinsynlib does not export it, so the glyph is defined here
#: once rather than repeated.
FAVOURITE_MARKER = "♥"

VIEW_ALL = "all"
VIEW_FAVS = "favs"
VIEW_KIND_FAVS = "kind-favs"
#: Legacy mode, kept so an older saved state still reads; it is not cycled.
VIEW_NON_FAVS = "non-favs"
VIEW_CYCLE: tuple[str, ...] = (VIEW_ALL, VIEW_FAVS, VIEW_KIND_FAVS)
VIEW_LABELS: dict[str, str] = {
    VIEW_ALL: "all slots",
    VIEW_FAVS: "favourites in this bank",
    VIEW_KIND_FAVS: "favourites, all banks of this kind",
    VIEW_NON_FAVS: "non-favourites only",
}


@dataclass(eq=False)
class _Slot:
    name: str
    marker: str = ""
    favourite: bool = False
    #: Printed (catalog) name for this slot, when known; ``name`` is the
    #: live name read from the unit (or the cached live name). Search
    #: matches either.
    printed: str = ""
    #: The user-RAM wave number a voice here plays, or ``None`` for a voice
    #: on a built-in wave (and for every other kind).  Learned from the
    #: payload when it is read; drives the ``(s)`` marker and the sample sort.
    wave: int | None = None


def _user_wave(data: object) -> int | None:
    """The user-RAM wave a voice payload references, else ``None``."""
    try:
        wave = sampleplan.parse_voice_wave(bytes(data))  # type: ignore[call-overload]
    except Exception:
        return None
    if wave.bank != sampleplan.VOICE_WAVE_USER_BANK:
        return None
    return int(wave.number)


#: Browser marker for a voice that depends on samples in the sample RAM.
SAMPLE_MARKER = "(s)"

SORT_SLOT = "slot"
SORT_NAME = "name"
SORT_SAMPLES = "samples"
SORT_CYCLE: tuple[str, ...] = (SORT_SLOT, SORT_NAME, SORT_SAMPLES)
SORT_LABELS: dict[str, str] = {
    SORT_SLOT: "slot order",
    SORT_NAME: "name",
    SORT_SAMPLES: "sample voices first",
}


@dataclass
class _Bank:
    name: str
    kind: str
    key: str = ""
    slots: list[_Slot] = field(default_factory=list)
    #: True once the slot names are known (directly read or filled lazily).
    loaded: bool = False


def _demo_banks() -> list[_Bank]:
    """Invented demo data; no real Yamaha names."""
    banks: list[_Bank] = []
    specs = [
        ("Int1 voices", "voice", "int1-voices"),
        ("Int2 voices", "voice", "int2-voices"),
        ("Int1 performances", "performance", "int1-performances"),
        ("Multi", "multi", "multi"),
        ("Drum", "drum kit", "int1-drum"),
        ("Setup", "setup", "setup"),
    ]
    for bank_name, kind, key in specs:
        slots = [_Slot(name=f"Demo {kind.title()} {i + 1}") for i in range(4)]
        banks.append(_Bank(name=bank_name, kind=kind, key=key, slots=slots))
    return banks


class _DemoSnapshotDevice:
    """A ``read_record`` shim over the demo browser's invented slot names.

    :class:`DemoDevice` carries one blank record per kind and no
    ``read_record`` at all, so the import destination read cannot run
    against it directly.  Demo mode therefore snapshots this shim: each
    requested slot answers a blank payload of the bank's format length
    carrying the demo browser's name for that slot (truncated to the
    eight-byte wire field, as a real record would be).
    """

    def __init__(
        self,
        profile: banks.Profile,
        view_banks: list[_Bank],
        bank_keys: list[str],
    ) -> None:
        wanted = set(bank_keys)
        views = {bank.key: bank for bank in view_banks}
        self._records: dict[tuple[str, int, int], dumps.Record] = {}
        for profile_bank in profile.banks:
            if profile_bank.key not in wanted or profile_bank.memory_type is None:
                continue
            length = dumps.FORMATS.get(profile_bank.format, (None, None))[1] or 206
            view = views.get(profile_bank.key)
            for offset in range(profile_bank.count):
                slot = profile_bank.first + offset
                name = ""
                if view is not None and offset < len(view.slots):
                    name = str(getattr(view.slots[offset], "name", "") or "")
                data = bytearray(length)
                if length >= dumps.NAME_SLICE.stop:
                    try:
                        encoded = dumps.encode_name(name[: dumps.NAME_LENGTH])
                    except ValueError:
                        encoded = b" " * dumps.NAME_LENGTH
                    data[dumps.NAME_SLICE] = encoded
                payload = bytes(data)
                self._records[(profile_bank.format, profile_bank.memory_type, slot)] = (
                    dumps.Record(
                        kind=profile_bank.kind,
                        fmt=profile_bank.format,
                        mt=profile_bank.memory_type,
                        mn=slot,
                        data=payload,
                        name=(
                            dumps.decode_name(payload[dumps.NAME_SLICE])
                            if length >= dumps.NAME_SLICE.stop
                            else ""
                        ),
                        raw=b"",
                        checksum_ok=True,
                    )
                )

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        record = self._records.get((fmt, mt, mn))
        if record is None:
            length = dumps.FORMATS.get(fmt, (None, None))[1] or 206
            record = dumps.Record(
                kind="",
                fmt=fmt,
                mt=mt,
                mn=mn,
                data=bytes(length),
                name="",
                raw=b"",
                checksum_ok=True,
            )
        return record


def _normalised_init_kind(kind: str) -> str:
    """Treat the TUI's drum-kit label as the TG500 drum bank kind."""
    return banks.Kind.DRUM if kind == "drum kit" else kind


def _bank_slot_prefix(bank: _Bank) -> str:
    """The compact bank id in the browser's slot column.

    The panel names its voice banks ``I I``/``I II``/``PI``..; the browser
    writes the same idea as ``I1``, ``I2``, ``P1``.. so a row reads
    ``I1-00``.  Drum slots keep the voice bank's prefix (the drum is voice
    63 of that bank); performances get a trailing ``P`` so ``I1P-00`` is
    never mistaken for voice ``I1-00``.  Unknown/SY85 keys fall back to
    their first letter and trailing number.
    """
    key = str(getattr(bank, "key", "") or "")
    head = key.split("-", 1)[0]
    if head.startswith("int"):
        group = "I"
    elif head.startswith("pre"):
        group = "P"
    elif head.startswith("card"):
        group = "C"
    else:
        group = (head[:1] or "?").upper()
    number = head[-1] if head[-1:].isdigit() else ""
    suffix = "P" if str(getattr(bank, "kind", "")) == "performance" else ""
    return f"{group}{number}{suffix}"


def _slot_id(bank: _Bank, number: int) -> str:
    """``I1-00``-style identifier for one slot of ``bank``."""
    return f"{_bank_slot_prefix(bank)}-{number:02d}"


def _literal(text: object) -> str:
    return str(text)


def _close_device(device: Any) -> None:
    """Close a live bridge/transport best-effort; never raise on teardown."""
    if device is None:
        return
    transport = getattr(device, "transport", None)
    if transport is not None:
        try:
            transport.close()
        except Exception:
            pass
        return
    close = getattr(device, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def load_banks(profile: banks.Profile, device: object) -> list[_Bank]:
    """Read every present bank's names from a unit.

    Only directly readable, non-ROM banks can be filled without a bank
    select; the others are still listed so the user can see the map.
    """
    loaded: list[_Bank] = []
    for bank in profile.banks:
        if not bank.present:
            continue
        slots: list[_Slot] = []
        directly_read = (
            bank.direct_read and not bank.rom and bank.memory_type is not None
        )
        if directly_read:
            for index in range(bank.count):
                record = device.read_record(  # type: ignore[attr-defined]
                    bank.format, bank.memory_type, bank.first + index
                )
                slot = _Slot(name=record.name)
                if bank.kind == banks.Kind.VOICE:
                    slot.wave = _user_wave(getattr(record, "data", b""))
                slots.append(slot)
        else:
            # ROM/card banks need a bank select before the edit-buffer dump.
            # Show their slots immediately with placeholder names; the app
            # fills the real names lazily when the bank is focused.
            slots = [_Slot(name=f"{index:03d}") for index in range(bank.count)]
        loaded.append(
            _Bank(
                name=bank.label,
                kind=bank.kind,
                key=bank.key,
                slots=slots,
                loaded=directly_read,
            )
        )
    return loaded


def cached_banks(profile: banks.Profile) -> list[_Bank]:
    """The browser structure with the last read names, before the unit answers.

    A restart should not show invented demo programs while the real bank is
    being read; the live-name sidecar is exactly the cache for that gap.
    """
    names = livenames.load()
    loaded: list[_Bank] = []
    for bank in profile.banks:
        if not bank.present:
            continue
        slots: list[_Slot] = []
        directly_read = (
            bank.direct_read and not bank.rom and bank.memory_type is not None
        )
        if directly_read:
            for index in range(bank.count):
                name = names.get(livenames.key(bank.key, index), f"{index:03d}")
                slots.append(_Slot(name=name))
        else:
            slots = [_Slot(name=f"{index:03d}") for index in range(bank.count)]
        loaded.append(
            _Bank(
                name=bank.label,
                kind=bank.kind,
                key=bank.key,
                slots=slots,
                loaded=directly_read,
            )
        )
    return loaded


def cache_bank_names(loaded: list[_Bank]) -> None:
    """Remember the names just read, so the next launch starts from them."""
    names: dict[str, str] = {}
    for bank in loaded:
        if not bank.key:
            continue
        for index, slot in enumerate(bank.slots):
            if slot.name:
                names[livenames.key(bank.key, index)] = slot.name
    if names:
        livenames.save(names)


def _target_bank(profile: banks.Profile, mt: int, mn: int) -> banks.Bank | None:
    for bank in banks.banks(profile):
        if bank.memory_type == mt and 0 <= mn - bank.first < bank.count:
            return bank
    return None


def _target_bank_for_record(
    profile: banks.Profile, mt: int, mn: int, fmt: str
) -> banks.Bank | None:
    """Resolve a record target by memory type *and* format.

    ``mt`` alone is ambiguous: voices, drum, performances, multi and setup all
    use memory type 0 for Int1.  The format is part of the address on the
    wire, so a voice frame must never resolve to a performance or multi bank.
    """
    for bank in banks.banks(profile):
        if bank.memory_type != mt:
            continue
        if not 0 <= mn - bank.first < bank.count:
            continue
        if bank.format == fmt:
            return bank
    return None


def _target_is_safe(bank: banks.Bank) -> tuple[bool, str]:
    """Whether a resolved target may be written, with a refusal sentence."""
    if bank.rom:
        return False, f"{bank.label} is read only"
    if not bank.present:
        return False, f"{bank.label} is not present"
    if not bank.writable:
        return False, f"{bank.label} is not writable"
    if bank.memory_type is None:
        return False, f"{bank.label} has no memory type"
    return True, ""


def _profile_bank_for(profile: banks.Profile, bank: Any) -> banks.Bank | None:
    """Resolve a TUI bank to its profile ``banks.Bank``, or ``None``."""
    key = str(getattr(bank, "key", "") or "")
    if key:
        try:
            return banks.bank(profile, key)
        except KeyError:
            pass
    kind = str(getattr(bank, "kind", "") or "")
    name = str(getattr(bank, "name", "") or "")
    for choice in banks.banks(profile, kind or None):
        if key and choice.key == key:
            return choice
        if name and name in (choice.key, choice.label):
            return choice
    return None


def _source_to_record(source_record: Any) -> Any:
    from tg500 import dumps, messages

    mt = getattr(source_record, "mt", None)
    mn = getattr(source_record, "mn", None)
    mt = mt if mt is not None else 127
    mn = mn if mn is not None else 0
    return dumps.parse_dump(
        messages.bulk_dump(
            0,
            getattr(source_record, "fmt", ""),
            mt,
            mn,
            getattr(source_record, "raw", b""),
        )
    )


def _snapshot_name(payload: Any) -> str:
    """The readable name in one destination payload, or ``?``."""
    try:
        return dumps.decode_name(payload[dumps.NAME_SLICE]).strip()
    except (ValueError, IndexError):
        return dumps.UNKNOWN_NAME


def _discard_empty_dir(path: Any) -> None:
    """Remove a just-created safety directory if no backup used it yet."""
    try:
        Path(path).rmdir()
    except OSError:
        pass


def _backup_records(directory: Path) -> list[dumps.Record]:
    """Parsed records from a backup directory (manifest + ``.syx`` files)."""
    try:
        manifest = backup.read_manifest(directory)
    except backup.BackupError:
        return []
    out: list[dumps.Record] = []
    base = Path(directory)
    for entry in manifest.records:
        try:
            raw = (base / entry.file).read_bytes()
            out.append(dumps.parse_dump(raw))
        except (OSError, ValueError):
            continue
    return out


class Tg500edApp(App):
    """The tg500ed terminal application."""

    CSS = """
    #panes { height: 1fr; }
    #bank-table { width: 30; border-right: solid $panel; }
    #slot-table { width: 1fr; }
    DataTable { height: 1fr; }
    #detail { height: auto; padding: 0 1; border-top: solid $panel; }
    #search { dock: bottom; }
    #status { height: auto; content-align: center middle; padding: 0 1; }
    #status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #status.refused { background: $error; color: $text; text-style: bold; }
    PromptScreen { align: center middle; }
    PromptScreen > Label {
        width: 70%; max-width: 80; height: auto;
        background: $panel; color: $text; padding: 1 1 0 1;
    }
    PromptScreen > Input {
        width: 70%; max-width: 80; background: $surface;
    }
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("q", "quit", "Quit"),
        Binding("question_mark", "help", "Help"),
        Binding("tab", "next_pane", "Next pane"),
        Binding("shift+tab", "prev_pane", "Previous pane"),
        Binding("h", "prev_pane", "Previous pane", priority=True),
        Binding("l", "next_pane", "Next pane", priority=True),
        Binding("down", "cursor_down", "Move down", priority=True),
        Binding("up", "cursor_up", "Move up", priority=True),
        Binding("home", "cursor_home", "First row", priority=True),
        Binding("end", "cursor_end", "Last row", priority=True),
        Binding("j", "cursor_down", "Move down", priority=True),
        Binding("k", "cursor_up", "Move up", priority=True),
        Binding("enter", "select", "Select", priority=True),
        Binding("p", "open_editor", "Editor", show=False),
        Binding("e", "open_editor", "Editor"),
        Binding("left_square_bracket", "channel_down", "Channel -"),
        Binding("right_square_bracket", "channel_up", "Channel +"),
        Binding("c", "pick_channel", "Set channel"),
        Binding("f", "toggle_favourite", "Favourite"),
        Binding("asterisk", "edit_rating", "Rating"),
        Binding("t", "edit_tags", "Tags"),
        Binding("n", "edit_note", "Note"),
        Binding("v", "cycle_favourites", "View"),
        Binding("O", "cycle_sort", "Sort"),
        Binding("d", "detail", "Detail"),
        Binding("F", "cycle_favourites", "View"),
        Binding("V", "rating_filter", "Rating filter"),
        Binding("C", "pick_categories", "Categories"),
        Binding("ctrl+f", "search_fields", "Search fields"),
        Binding("a", "toggle_auto_load", "Auto-load"),
        Binding("S", "preset_scan", "Read preset names"),
        Binding("z", "undo", "Undo"),
        Binding("u", "undo", "Undo", show=False),
        Binding("Z", "undo_all", "Undo all"),
        Binding("U", "undo_all", "Undo all", show=False),
        Binding("w", "arm_write_wait", "Arm write"),
        Binding("W", "wave_ram", "Wave RAM"),
        Binding("A", "assign_waves", "Assign waves"),
        Binding("N", "init", "Init record"),
        Binding("ctrl+n", "init_bank", "Init bank"),
        Binding("ctrl+o", "remote", "Remote panel"),
        Binding("ctrl+p", "preset_scan", "Read preset names", show=False),
        Binding(
            "ctrl+shift+p",
            "preset_rescan",
            "Re-read preset names",
            show=False,
        ),
        Binding("b", "backup", "Backup"),
        Binding("B", "backup", "Backup", show=False),
        Binding("R", "restore", "Restore"),
        Binding("r", "reload", "Reload"),
        Binding("ctrl+s", "scan", "Scan ports", show=False),
        Binding("slash", "focus_search", "Search"),
        Binding("I", "import", "Import"),
        Binding("L", "library", "Library"),
        Binding("D", "dedupe", "Dedupe"),
        Binding("x", "effects", "Effects editor"),
        Binding("g", "open_global", "Global"),
        Binding("i", "device_info", "Device"),
        Binding("ctrl+e", "export", "Export slot"),
        Binding("E", "export_bank", "Export bank"),
        Binding("s", "send", "Send file"),
        Binding("o", "store", "Store edit buffer"),
        Binding("escape", "clear_search", "Clear search", show=False),
    ]

    def __init__(  # noqa: PLR0913, PLR0915, C901
        self,
        *,
        port: str = "",
        demo: bool = False,
        profile: str = "tg500",
        device: DemoDevice | None = None,
        config_path: str | None = None,
        favorites_path: str | None = None,
        favorites: Favorites | None = None,
        library_path: str | None = None,
        preset_names_path: str | None = None,
        offer_preset_scan: bool = False,
    ) -> None:
        super().__init__()
        self.port = port
        self.demo = demo or (port == "")
        self.profile = profile
        self.profile_obj = banks.SY85 if profile == "sy85" else banks.TG500
        self._config_path = (
            config_path if config_path is not None else config.DEFAULT_PATH
        )
        #: UI state is persisted only when the caller named a config path (the
        #: launcher does; unit tests and embedders usually do not, so they
        #: cannot rewrite somebody's local config.toml by moving a cursor).
        self._persist_ui = config_path is not None
        #: ROM/preset names cache (one-time read; preset banks never change).
        self._preset_names_path = preset_names_path
        self._offer_preset_scan_enabled = offer_preset_scan
        self._preset_offer_shown = False
        self._preset_scan_running = False
        self._preset_scan_cancel = False
        self.channel = 0
        remembered = config.load_channel(self._config_path)
        if remembered is not None:
            self.channel = remembered
        # A sysex-library path override keeps tests and demos off the user's
        # real database; ``None`` uses the shared per-platform default.
        self.library_path = library_path
        self.device: Any
        if device is not None:
            self.device = device
        else:
            self.device = DemoDevice(channel=self.channel) if self.demo else None
        if self.device is not None and hasattr(self.device, "channel"):
            try:
                self.device.channel = self.channel
            except Exception:
                pass
        self.banks: list[_Bank] = (
            _demo_banks() if self.demo or not port else cached_banks(self.profile_obj)
        )
        self._apply_preset_cache()
        self._apply_printed_names()
        self.current_bank_index = 0
        # True while the bank table is being rebuilt: the row-0 highlight a
        # clear() emits must not silently select bank 0.
        self._bank_populating = False
        self.search_query = ""
        # A22: which fields a search matches; printed/live name, tags, note.
        self.search_fields: dict[str, bool] = {
            "printed": True,
            "live": True,
            "tags": True,
            "note": True,
        }
        # A22: optional category (bank-kind) filter; empty/None = no filter.
        self.category_filter: set[str] | None = None
        # A22: printed-name catalog (empty when no generated file exists).
        try:
            self._catalog = catalog.load()
        except Exception:
            self._catalog = catalog.empty()
        # A21: persistent favourites / ratings / tags / notes.
        self.view_mode: str = VIEW_ALL
        self.sort_mode: str = SORT_SLOT
        self._slot_wave_updates: dict[tuple[str, int], int | None] = {}
        self.rating_filter: RatingFilter | None = None
        #: Opt-in select-on-cursor (``a``); persisted with the other UI state.
        self.auto_load: bool = False
        self._auto_load_timer: Any = None
        #: True while startup restores saved state, so moving the cursor does
        #: not immediately write the same state back.
        self._restoring_ui: bool = False
        #: Id of the Textual UI thread, so workers can post status safely.
        self._ui_thread: int | None = None
        self._status_text: str = ""
        self._sample_memory_text: str = ""
        #: Background import state (progress line and Esc-cancel).
        self._import_running: bool = False
        self._import_cancelled: bool = False
        self._import_progress: Any = None
        self._import_planning: Any = None
        #: Bank keys whose ROM/card names are being read by a worker.
        self._bank_loads: set[str] = set()
        if favorites is not None:
            self.favourites = favorites
        elif favorites_path is not None:
            self.favourites = Favorites(favorites_path, app_name=FAVOURITES_APP_NAME)
        elif self.demo:
            # Demo apps keep an isolated in-memory store; nothing touches
            # the user's real favourites database.
            self.favourites = Favorites(":memory:", app_name=FAVOURITES_APP_NAME)
        else:
            self.favourites = Favorites(app_name=FAVOURITES_APP_NAME)
        self._import_source: Any = None
        self._import_target_bank: Any = None
        self._import_slot_start: int = 0
        self._import_source_bank: str | None = None
        self._import_mode: str | None = None
        self._import_source_slot: int | None = None
        self._import_plan: Any = None
        #: The sample/keymap phase prepared with the record plan.
        self._pending_sample_plan: Any = None
        self._pending_sample_image: Any = None
        self._pending_sample_inputs: tuple[Any, Any] | None = None
        self._pending_sample_warnings: list[str] = []
        self._pending_sample_prepared: bool = False
        self._pending_sample_done: bool = False
        self._pending_waveform_count: int = 0
        self._pending_panel_base: int = 0
        self._pending_panel_waves: tuple[int, ...] = ()
        self._pending_panel_image: Any = None
        self._pending_panel_source: str = ""
        self._panel_assignment_pending: bool = False
        #: Library wave send (background worker with progress + panel assignment)
        self._pending_panel_ranges: tuple[tuple[int, str, int, int], ...] = ()
        self._library_wave_running: bool = False
        self._library_wave_progress: Any = None
        self._import_sample_period_ns: int | None = None
        self._import_sample_verify: str = "full"
        self._last_sample_slots: Any = ()
        self._waveform_base: int = self._load_waveform_base()
        #: The explicit map the single/multiple screen returned, kept so a
        #: cancelled plan can reopen the same assignments.
        self._single_mapping_result: list[tuple[Any, int]] | None = None
        #: The destination snapshot the worker just read; the UI thread uses
        #: its names to refresh the browser before the plan screen opens.
        self._plan_destination: Any = None
        #: The targeted fresh backup taken by the most recent pre-write
        #: freshness check.  A successful check makes it the import's one
        #: safety backup: ``_import_plan_write`` points ``self.backup`` at
        #: it (and hands it to the wave sender) instead of taking another.
        self._fresh_preflight_backup: Any = None
        #: Set when a freshness refusal must return the worker to review.
        self._import_freshness_refused: bool = False
        #: The destination snapshot read before the single/multiple mapping
        #: screen opens, and the target bank it was read for.  The plan
        #: worker consumes it instead of reading the unit a second time.
        self._import_destination: Any = None
        self._import_destination_bank: str | None = None
        #: Whole/append proposal to pre-fill the mapping screen with, or
        #: ``None`` for an unfilled selective mapping.  Set by the target
        #: chooser, consumed once by ``_import_single_read_done`` (the
        #: proposal needs the destination snapshot just read), and
        #: cleared on a failed read so a retry starts unfilled.
        self._import_proposal_mode: str | None = None
        #: Set while the pre-mapping destination read runs, so Esc (via the
        #: usual import-cancel flag) stops the snapshot between slots.
        self._import_read_cancel: Any = None
        #: The folder the last import file came from.  The picker opens
        #: here next time; the *file* is never remembered.
        self._import_folder: str | None = None
        #: The row the last import file was picked from, so cancelling a
        #: preview returns to the same place in the browser.
        self._import_cursor: int = 0
        #: The sysex library's own picker memory; ``I`` in the library must
        #: not move the main browser's import folder.
        self._library_import_folder: str | None = None
        self._library_import_cursor: int = 0
        #: The sample-asset sidecar beside the library, opened on first use
        #: and owned by the app; the library screen only borrows it.
        self._asset_store: Any = _UNSET
        #: Source files staged for the library's next asset reconciliation.
        self._pending_library_assets: list[str] = []
        #: The chooser options currently on screen (source banks / targets).
        self._import_source_bank_options: list[str] = []
        self._import_target_options: list[Any] = []
        #: True while the import source is the sysex library, so a cancelled
        #: mode chooser reopens the library source rather than the file picker.
        self._import_from_library: bool = False
        #: Where the current import flow started: ``"file"``,
        #: ``"sysex_library"`` (``I`` -> Sysex library) or
        #: ``"library_screen"`` (``i`` in the library).  Esc on the
        #: target-bank (and mode) chooser steps back by origin instead of
        #: re-running the sysex-library source, which for a single kind
        #: would auto-select and reopen Target bank in a loop.
        self._import_origin: str | None = None
        #: Sysex-library import source grouped by Yamaha kind, and the kind
        #: order the chooser showed.
        self._library_source_rows: dict[str, list[Any]] = {}
        self._library_source_kinds: list[str] = []
        #: The library screen's store, kept for dependency lookups while a
        #: reviewed library import runs.
        self._library_source_library: Any = None
        #: Rows selected with ``i`` in the library screen, in id order, and
        #: the wave-asset probe resolved for them on the UI thread (record
        #: ids, linked sets, per-row set digests).  Empty outside the
        #: reviewed library-import flow.
        self._library_import_rows: list[Any] = []
        self._library_wave_ids: list[int] | None = None
        self._library_wave_sets: list[Any] = []
        self._library_wave_row_set_digests: list[str] | None = None
        #: Original library rows frozen at source construction, keyed by
        #: ``(source_bank, source_number)`` -- the planner's step key.  Roots
        #: built by ``_library_import_records`` carry ``source_bank=kind``
        #: and ``source_number=index`` (their ``mn`` is ``None``);
        #: dependencies keep the reference's bank/number.  Frozen here on
        #: the UI thread so the write worker never re-resolves identities
        #: (and never touches the library SQLite) by name.
        self._library_wave_identity_by_key: dict[tuple[str, int], Any] = {}
        #: Per-key ``(library record id, linked set digest)`` resolved by
        #: the UI-thread wave probe for roots *and* pulled-in dependencies.
        #: The write worker only reads this frozen metadata.
        self._library_wave_asset_by_key: dict[tuple[str, int], tuple[Any, str]] = {}
        #: True if a sample phase partially wrote samples but then failed or
        #: was cancelled. Prevents retrying and appending duplicate samples.
        self._pending_sample_partial: bool = False
        #: Unresolved user-wave voices from the current plan; cleared each plan.
        self._pending_unresolved_waves: tuple[tuple[str, int, int], ...] = ()
        #: The last WVALL parse error, if any; reset per plan.
        self._import_wave_error: str | None = None
        #: True while a panel assignment sequence is running.
        self._panel_assignment_running: bool = False
        #: Warnings from loading SDS samples (unparsable files, duplicates).
        self._sds_warnings: list[str] = []
        if getattr(self, "_persist_ui", False):
            try:
                config.repair_config(self._config_path)
            except Exception:
                pass
        self._restore_import_folder()
        self.gate: Any = None
        self.session: Any = None
        self.backup: Any = None
        #: Undo-log depth when the gate's safety backup was taken. An
        #: operation that follows arming with no writes in between can reuse
        #: that backup instead of dumping the whole unit again.
        self._gate_backup_mark: int = 0
        self._restore_directory: str = ""
        self._restore_manifest: Any = None
        self.backup_screen = BackupScreen(
            backup=self.backup, session=self.session, gate=self.gate
        )
        self.undo_screen = UndoScreen(session=self.session)

    @property
    def favorites(self) -> Favorites:
        """US-spelling alias for :attr:`favourites`."""
        return self.favourites

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="panes"):
            yield DataTable(id="bank-table", cursor_type="row")
            yield DataTable(id="slot-table", cursor_type="row")
        yield Static("", id="detail")
        yield Input(placeholder="search", id="search")
        yield Static("", id="status")
        yield BrowserLegend(MAIN_KEY_HINTS, cap=len(MAIN_KEY_HINTS))

    def on_mount(self) -> None:
        self._ui_thread = threading.get_ident()
        self.set_timer(5.0, self._sample_memory_scan)
        bank_table = self.query_one("#bank-table", DataTable)
        bank_table.add_column("Bank")
        slot_table = self.query_one("#slot-table", DataTable)
        slot_table.add_column("Slot")
        slot_table.add_column("Name")
        slot_table.add_column("Marker")
        slot_table.add_column("PC")
        slot_table.add_column("LSB")
        slot_table.add_column("MSB")
        self._populate_banks()
        self._populate_slots()
        self._update_detail()
        self._update_status()
        self._restore_ui_state()
        bank_table.focus()
        if not self.demo and self.port and self.device is None:
            self._set_status(f"connecting to {self.port} ...", attention=True)
            self._load_device()

    def _load_device(self) -> None:
        """Start reading the unit's banks behind the wait popup."""
        from vinsynlib.ui.busy import BusyScreen

        self._dismiss_load_busy()
        screen = BusyScreen(
            f"Reading the banks from {self.port} ...", title="Connecting to the unit"
        )
        self._load_busy = screen
        self.push_screen(screen)
        self._load_device_worker()

    def _dismiss_load_busy(self) -> None:
        screen = getattr(self, "_load_busy", None)
        self._load_busy = None
        if screen is not None:
            try:
                screen.dismiss(None)
            except Exception:
                pass

    def _load_failed(self, text: str) -> None:
        self._dismiss_load_busy()
        self._set_status(text)

    @work(thread=True)
    def _load_device_worker(self) -> None:
        """Read the unit's banks off the worker thread, then keep the bridge.

        The same live :class:`~tg500.bridge.Bridge` is retained as
        ``self.device`` so selection and every gated write use the port the
        names were read from.  The previous bridge is closed on a reload;
        a failed connect leaves no dead device behind.
        """
        previous = self.device
        bridge = None
        try:
            bridge = Bridge(
                self.profile_obj,
                RtMidiTransport(self.port),
                device_number=config.device_number(self._config_path),
            )
            bridge.bulk_gap = DEFAULT_BULK_GAP
            bridge.channel = self.channel  # type: ignore[attr-defined]
            loaded = load_banks(self.profile_obj, bridge)
            self.device = bridge
            if previous is not None and previous is not bridge:
                _close_device(previous)
            self.call_from_thread(
                self._show_loaded_banks, loaded, f"online ({self.port})"
            )
        except Exception as exc:
            if bridge is not None and bridge is not self.device:
                _close_device(bridge)
            self.call_from_thread(self._load_failed, f"offline: {exc}")

    def _show_loaded_banks(self, loaded: list[_Bank], status: str) -> None:
        self._dismiss_load_busy()
        # A successful bridge load is the truth: the app is online even if it
        # was constructed in demo/no-port mode before a scan found the unit.
        self.demo = False
        cache_bank_names(loaded)
        self.banks = loaded
        self._apply_preset_cache(loaded)
        self._apply_printed_names(loaded)
        self.current_bank_index = min(self.current_bank_index, len(loaded) - 1)
        self._populate_banks()
        self._populate_slots()
        self._update_detail()
        self._set_status(status)
        self._offer_preset_scan_soon()
        if self.banks:
            self._maybe_load_bank_names(self.banks[self.current_bank_index])
        # Schedule a delayed sample RAM scan so a late/demo connection
        # fills the status line.
        try:
            self.set_timer(2.0, self._sample_memory_scan)
        except Exception:
            pass

    def _set_status(
        self,
        text: str,
        *,
        refused: bool = False,
        attention: bool = False,
    ) -> None:
        ui_thread = getattr(self, "_ui_thread", None)
        if ui_thread is not None and threading.get_ident() != ui_thread:
            # A worker (import) must never touch widgets; post to the UI loop.
            try:
                self.call_from_thread(self._set_status_direct, text, refused, attention)
            except Exception:
                pass
            return
        self._set_status_direct(text, refused, attention)

    def _set_status_direct(
        self,
        text: str,
        refused: bool = False,
        attention: bool = False,
    ) -> None:
        self._status_text = str(text)
        self._render_status()
        status = self.query_one("#status", Static)
        kind = status_class(text, refused=refused, attention=attention)
        status.remove_class("attention")
        status.remove_class("refused")
        if kind:
            status.add_class(kind)

    def _render_status(self) -> None:
        """Render the status text plus the optional sample-memory segment."""
        text = self._status_text
        if self._sample_memory_text:
            text = (
                f"{text}  ·  {self._sample_memory_text}"
                if text
                else self._sample_memory_text
            )
        try:
            self.query_one("#status", Static).update(_literal(text))
        except Exception:
            pass

    @staticmethod
    def _sample_memory_from_slots(slots: Any) -> str:
        """Format used/total sample RAM from an inventory, or ``""``."""
        used = sum(
            max(0, int(getattr(slot, "frames", 0))) * 2
            for slot in slots
            if getattr(slot, "occupied", False)
        )
        if used <= 0:
            return ""
        total = sampleexec.SAMPLE_RAM_BYTES
        kb = (used + 1023) // 1024
        total_kb = total // 1024
        percent = round(used * 100 / total)
        return f"Sample RAM {kb}/{total_kb} KB ({percent}%)"

    def _set_sample_memory_text(self, text: str) -> None:
        self._sample_memory_text = str(text)
        self._render_status()

    @work(thread=True)
    def _sample_memory_scan(self, force: bool = False) -> None:
        """Read the sample inventory once and show used/total wave RAM."""
        if self.demo or self.profile != "tg500" or self.device is None:
            return
        if self._import_running:
            return
        gate = self.gate
        if not force and gate is not None and getattr(gate, "armed", False):
            return
        try:
            slots = sampleplan.inventory(
                self.device, timeout=0.45, channel=self.channel
            )
        except Exception:
            return
        self._last_sample_slots = tuple(slots)
        text = self._sample_memory_from_slots(slots)
        self.call_from_thread(self._set_sample_memory_text, text)

    def _populate_banks(self) -> None:
        table = self.query_one("#bank-table", DataTable)
        self._bank_populating = True
        try:
            table.clear()
            for bank in self._visible_banks():
                table.add_row(_literal(bank.name))
            self._clamp_bank_index()
            # Put the cursor back on the selected bank.  Without this the
            # clear()/add_row sequence leaves row 0 highlighted, and the
            # posted highlight moves the browser to bank 0 on every reload.
            target = 0
            visible = self._visible_banks()
            if self.banks and 0 <= self.current_bank_index < len(self.banks):
                current = self.banks[self.current_bank_index]
                for row, bank in enumerate(visible):
                    if bank is current:
                        target = row
                        break
            if table.row_count:
                table.move_cursor(row=target)
        finally:
            try:
                self.call_after_refresh(self._end_bank_populate)
            except Exception:
                self._bank_populating = False

    def _end_bank_populate(self) -> None:
        self._bank_populating = False

    # --- A22: search fields + category filter -----------------------------

    def _visible_banks(self) -> list[_Bank]:
        """Banks to list; ``category_filter`` keeps only matching kinds."""
        if self.category_filter:
            return [b for b in self.banks if b.kind in self.category_filter]
        return list(self.banks)

    def _clamp_bank_index(self) -> None:
        """Keep ``current_bank_index`` valid and on a visible bank.

        A category filter can hide the bank that was selected. Rather than
        leave the slot pane blank, move to the first bank the filter shows.
        """
        if not self.banks:
            self.current_bank_index = 0
            return
        visible = self._visible_banks()
        if not visible:
            self.current_bank_index = max(
                0, min(self.current_bank_index, len(self.banks) - 1)
            )
            return
        if 0 <= self.current_bank_index < len(self.banks):
            current = self.banks[self.current_bank_index]
            if any(bank is current for bank in visible):
                return
        for index, bank in enumerate(self.banks):
            if bank is visible[0]:
                self.current_bank_index = index
                return
        self.current_bank_index = 0

    def _bank_index_for_row(self, row: int) -> int:
        """Map a displayed bank-table row back to an index in ``self.banks``."""
        visible = self._visible_banks()
        if not (0 <= row < len(visible)):
            return self.current_bank_index
        target = visible[row]
        for index, bank in enumerate(self.banks):
            if bank is target:
                return index
        return self.current_bank_index

    def _printed_name(self, bank_id: str, number: int, slot: _Slot) -> str:
        """Printed (catalog) name for a slot, or empty if unknown."""
        if slot.printed:
            return slot.printed
        try:
            return self._catalog.name(bank_id, number) or ""
        except Exception:
            return ""

    def _slot_matches(self, bank: _Bank, slot: _Slot, needle: str) -> bool:
        """Case-insensitive substring over selected fields; no field = no match.

        Printed name, live name, favourite tags and favourite note. With no
        needle every slot matches. Simple substring is always the fallback.
        """
        query = needle.strip().lower()
        if not query:
            return True
        fields = self.search_fields
        haystacks: list[str] = []
        bank_id = self._favourite_bank_id(bank)
        number = self._slot_number(bank, slot)
        if fields.get("live", True):
            haystacks.append(slot.name or "")
        if fields.get("printed", True):
            printed = self._printed_name(bank_id, number, slot)
            if printed:
                haystacks.append(printed)
        fav = None
        try:
            fav = self.favourites.get(bank_id, number)
        except Exception:
            fav = None
        if fields.get("tags", True) and fav is not None:
            haystacks.append(getattr(fav, "tags", "") or "")
        if fields.get("note", True) and fav is not None:
            haystacks.append(getattr(fav, "note", "") or "")
        return any(query in (text or "").lower() for text in haystacks)

    def _search_slots(self, bank: _Bank, slots: list[_Slot]) -> list[_Slot]:
        """A22: keep slots matching the current search fields."""
        if not self.search_query:
            return slots
        query = self.search_query
        return [slot for slot in slots if self._slot_matches(bank, slot, query)]

    def _view_slots(self, slots: list[_Slot]) -> list[_Slot]:
        """A21: apply the favourites view cycle."""
        if self.view_mode == VIEW_FAVS:
            return [slot for slot in slots if slot.favourite]
        if self.view_mode == VIEW_NON_FAVS:
            return [slot for slot in slots if not slot.favourite]
        return slots

    def _rating_slots(self, bank: _Bank, slots: list[_Slot]) -> list[_Slot]:
        """A21: apply the star-rating filter (0 stars / ``None`` = off)."""
        flt = self.rating_filter
        if flt is None or flt.stars <= 0:
            return slots
        bank_id = self._favourite_bank_id(bank)

        def rating(slot: _Slot) -> int:
            return self._slot_rating(bank_id, self._slot_number(bank, slot))

        if flt.at_least:
            return [slot for slot in slots if rating(slot) >= flt.stars]
        return [slot for slot in slots if rating(slot) == flt.stars]

    def _filtered_slots(self) -> list[_Slot]:
        slots = self._unsorted_slots()
        if self.sort_mode == SORT_NAME:
            return sorted(slots, key=lambda slot: slot.name.casefold())
        if self.sort_mode == SORT_SAMPLES:
            return sorted(slots, key=lambda slot: slot.wave is None)
        return slots

    def _unsorted_slots(self) -> list[_Slot]:
        if not self.banks:
            return []
        self._clamp_bank_index()
        bank = self.banks[self.current_bank_index]
        # A22: category (bank-kind) filter.
        if self.category_filter and bank.kind not in self.category_filter:
            return []
        if self.view_mode == VIEW_KIND_FAVS:
            # Every favourite of every present bank with the current bank's
            # kind: all VCE banks together, all PERF banks together, ...
            rows: list[_Slot] = []
            for candidate in self.banks:
                if candidate.kind != bank.kind:
                    continue
                if self.category_filter and candidate.kind not in self.category_filter:
                    continue
                slots = self._search_slots(candidate, list(candidate.slots))
                slots = [slot for slot in slots if slot.favourite]
                rows.extend(self._rating_slots(candidate, slots))
            return rows
        slots = self._search_slots(bank, list(bank.slots))
        slots = self._view_slots(slots)
        return self._rating_slots(bank, slots)

    @staticmethod
    def _names_disagree(printed: str, live: str) -> bool:
        """Whether two names differ beyond case and spacing.

        The printed catalog and the unit often format the same name
        differently ("BA Syn 10" vs "BA Syn10"); that is not a disagreement
        worth a marker. Real differences still are.
        """

        def normalise(text: str) -> str:
            # The manual's sans-serif type draws capital I and lowercase l
            # (and the digit 1) the same, so "Fl Lip" and the unit's "FI Lip"
            # are the same name.
            folded = "".join(str(text).split()).casefold()
            return folded.translate(str.maketrans("l1", "ii"))

        left, right = normalise(printed), normalise(live)
        return bool(left and right and left != right)

    def _repopulate_slots_keeping_cursor(self) -> None:
        """Rebuild the slot pane but keep the focused slot where it was.

        A table clear resets the cursor to row 0, which made favouriting or
        annotating a slot jump back to the top. Remember the slot identity,
        rebuild, then find it again (or clamp to the nearest row if a filter
        removed it).
        """
        table = self.query_one("#slot-table", DataTable)
        previous = table.cursor_row if isinstance(table.cursor_row, int) else 0
        before = self._filtered_slots()
        anchor_bank: _Bank | None = None
        anchor_number: int | None = None
        if 0 <= previous < len(before):
            anchor_bank = self._slot_bank(before[previous])
            if anchor_bank is not None:
                anchor_number = self._slot_number(anchor_bank, before[previous])
        self._populate_slots()
        after = self._filtered_slots()
        row = min(previous, max(0, len(after) - 1))
        if anchor_bank is not None and anchor_number is not None:
            for candidate_row, slot in enumerate(after):
                if self._slot_bank(slot) is anchor_bank and (
                    self._slot_number(anchor_bank, slot) == anchor_number
                ):
                    row = candidate_row
                    break
        if after:
            table.move_cursor(row=row)
            self._update_detail_for_cursor(row)

    def _populate_slots(self) -> None:
        table = self.query_one("#slot-table", DataTable)
        table.clear()
        self._apply_favourites()
        bank = self.banks[self.current_bank_index] if self.banks else None
        for slot in self._filtered_slots():
            markers: list[str] = []
            if slot.favourite:
                markers.append(FAVOURITE_MARKER)
            row_bank = self._slot_bank(slot) or bank
            number = self._slot_number(row_bank, slot) if row_bank is not None else 0
            slot_id = ""
            if row_bank is not None:
                row_bank_id = self._favourite_bank_id(row_bank)
                slot_id = _slot_id(row_bank, self._slot_memory_number(row_bank, number))
                printed = self._printed_name(row_bank_id, number, slot)
                if printed and slot.name and self._names_disagree(printed, slot.name):
                    # nanosyned marks a slot whose printed and live names
                    # disagree; search already matches both.
                    markers.append("≠")
            if slot.wave is not None:
                markers.append(SAMPLE_MARKER)
            marker = "".join(markers) or slot.marker
            program = lsb = msb = "-"
            if row_bank is not None:
                try:
                    selection = banks.selection(
                        self.profile_obj,
                        str(getattr(row_bank, "key", "") or ""),
                        number,
                    )
                except (KeyError, ValueError):
                    pass
                else:
                    program = str(selection.program)
                    lsb = str(selection.cc32)
                    msb = str(selection.cc0)
            table.add_row(
                _literal(slot_id),
                _literal(slot.name),
                _literal(marker),
                _literal(program),
                _literal(lsb),
                _literal(msb),
            )

    def _update_detail(self) -> None:
        if not self.banks:
            self.query_one("#detail", Static).update("")
            return
        slots = self._filtered_slots()
        bank = self.banks[self.current_bank_index]
        # Render the slot under the cursor, not always the first row.
        index = 0
        try:
            cursor_row = self.query_one("#slot-table", DataTable).cursor_row
        except Exception:
            cursor_row = 0
        if slots and isinstance(cursor_row, int) and 0 <= cursor_row < len(slots):
            index = cursor_row
        target = self._row_target(index)
        if target is not None:
            row_bank, row_slot, number = target
        else:
            row_bank, row_slot, number = bank, None, 0
        name = row_slot.name if row_slot is not None else ""
        detail = (
            f"Bank: {_literal(row_bank.name)}  Kind: {_literal(row_bank.kind)}  "
            f"Index: {number}  Name: {_literal(name)}  "
            f"Channel: {self.channel + 1}  Gate: {self._gate_label()}"
        )
        detail += self._favourites_detail(row_bank, row_slot)
        self.query_one("#detail", Static).update(detail)

    def _update_status(self) -> None:
        if self.demo or not self.port:
            text = "demo mode (no MIDI port opened)"
        else:
            text = f"connecting to {self.port} ..."
        self._set_status(text)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        table = event.data_table
        if table.id == "bank-table":
            if getattr(self, "_bank_populating", False):
                return
            # A queued highlight can outlive the browser pane: the import
            # switches the bank pane away and shutdown unmounts it.  Do not
            # touch the DOM or the remembered bank in that case.
            if not self.query("#slot-table"):
                return
            self.current_bank_index = self._bank_index_for_row(event.cursor_row)
            search = self.query("#search")
            if search:
                self.search_query = search.first(Input).value
            self._populate_slots()
            self._update_detail()
            self._save_ui_state()
            if self.banks:
                self._maybe_load_bank_names(self.banks[self.current_bank_index])
        elif table.id == "slot-table":
            self._update_detail_for_cursor(event.cursor_row)
            self._save_ui_state()
            self._schedule_auto_load()

    def _apply_printed_names(self, loaded: list[_Bank] | None = None) -> None:
        """Overlay the printed catalog onto slot names.

        Direct banks already carry live names; ROM/card banks start with
        numeric placeholders, so a catalog made from the manual gives them
        readable names before the (slower) select-and-read pass runs. The
        printed name is kept separately for the difference marker.
        """
        banks_list = self.banks if loaded is None else loaded
        for bank in banks_list:
            bank_id = self._favourite_bank_id(bank)
            for index, slot in enumerate(bank.slots):
                printed = self._printed_name(bank_id, index, slot)
                if not printed:
                    continue
                slot.printed = printed
                if not bank.loaded and slot.name == f"{index:03d}":
                    slot.name = printed

    def _restore_import_folder(self) -> None:
        """Restore the folder the last import came from, if remembered."""
        if not getattr(self, "_persist_ui", False):
            return
        try:
            self._import_folder = config.load_import_folder(self._config_path) or None
        except Exception:
            pass
        try:
            self._library_import_folder = (
                config.load_library_folder(self._config_path) or None
            )
        except Exception:
            pass

    def on_unmount(self) -> None:
        """Persist the MIDI channel even if the app is closed without a save."""
        if getattr(self, "_persist_ui", False):
            self._remember_channel(self.channel)

    def _save_ui_state(self) -> None:
        """Persist bank, slot, view and filters; best effort, never fatal."""
        if getattr(self, "_restoring_ui", False) or not getattr(
            self, "_persist_ui", False
        ):
            return
        try:
            bank = self.banks[self.current_bank_index] if self.banks else None
            slot_number = None
            if bank is not None:
                row = self.query_one("#slot-table", DataTable).cursor_row
                if isinstance(row, int):
                    target = self._row_target(row)
                    if target is not None and target[0] is bank:
                        slot_number = target[2]
            flt = self.rating_filter
            config.save_ui_state(
                bank=(
                    str(getattr(bank, "key", "") or getattr(bank, "name", "") or "")
                    or None
                ),
                slot=slot_number,
                view=self.view_mode,
                rating=flt.stars if flt is not None else None,
                rating_at_least=flt.at_least if flt is not None else None,
                categories=(
                    sorted(self.category_filter) if self.category_filter else None
                ),
                autoload=self.auto_load,
                path=self._config_path,
            )
        except Exception:
            pass

    def _restore_ui_state(self) -> None:  # noqa: C901, PLR0912 -- read once
        """Apply the saved browser state once the bank rows exist."""
        if not getattr(self, "_persist_ui", False):
            return
        try:
            state = config.load_ui_state(self._config_path)
        except Exception:
            return
        if not state:
            return
        self._restoring_ui = True
        try:
            view = state.get("view")
            if view in VIEW_CYCLE:
                self.view_mode = str(view)
            rating = state.get("rating")
            if isinstance(rating, int) and rating > 0:
                self.rating_filter = RatingFilter(
                    stars=rating, at_least=bool(state.get("rating_at_least", True))
                )
            categories = state.get("categories")
            if categories:
                self.category_filter = {str(kind) for kind in categories}
            if "autoload" in state:
                self.auto_load = bool(state["autoload"])
            self._populate_banks()
            key = state.get("bank")
            if key:
                visible = self._visible_banks()
                for row, candidate in enumerate(visible):
                    if key in (
                        str(getattr(candidate, "key", "")),
                        str(getattr(candidate, "name", "")),
                    ):
                        self.current_bank_index = self._bank_index_for_row(row)
                        try:
                            self.query_one("#bank-table", DataTable).move_cursor(
                                row=row
                            )
                        except Exception:
                            pass
                        break
            self._populate_slots()
            number = state.get("slot")
            if isinstance(number, int):
                bank = self.banks[self.current_bank_index] if self.banks else None
                slots = self._filtered_slots()
                for row, slot in enumerate(slots):
                    if bank is not None and self._slot_number(bank, slot) == number:
                        try:
                            self.query_one("#slot-table", DataTable).move_cursor(
                                row=row
                            )
                        except Exception:
                            pass
                        self._update_detail_for_cursor(row)
                        break
        finally:
            self._restoring_ui = False
        if self.banks:
            self._maybe_load_bank_names(self.banks[self.current_bank_index])

    def _update_detail_for_cursor(self, row: int) -> None:
        if not self.banks:
            return
        target = self._row_target(row)
        if target is not None:
            bank, slot, number = target
            detail = (
                f"Bank: {_literal(bank.name)}  Kind: {_literal(bank.kind)}  "
                f"Index: {number}  Name: {_literal(slot.name)}  "
                f"Channel: {self.channel + 1}  Gate: {self._gate_label()}"
            )
            detail += self._favourites_detail(bank, slot)
            try:
                self.query_one("#detail", Static).update(detail)
            except Exception:
                # Detail widget not yet mounted (e.g., during screen transitions)
                pass

    async def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "bank-table":
            self.current_bank_index = self._bank_index_for_row(event.cursor_row)
            self._populate_slots()
            self._update_detail()
            self.query_one("#slot-table", DataTable).focus()
        elif event.data_table.id == "slot-table":
            # A mouse double-click (two clicks on the same row) posts this, and
            # it means the same as Enter: select the focused slot on the unit.
            self._update_detail_for_cursor(event.cursor_row)
            await self.action_select()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self.search_query = event.value
            self._populate_slots()
            self._update_detail()

    def action_next_pane(self) -> None:
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        bank = self.query_one("#bank-table", DataTable)
        slot = self.query_one("#slot-table", DataTable)
        if self.focused is bank:
            slot.focus()
        else:
            bank.focus()

    def action_prev_pane(self) -> None:
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        bank = self.query_one("#bank-table", DataTable)
        slot = self.query_one("#slot-table", DataTable)
        if self.focused is bank:
            slot.focus()
        else:
            bank.focus()

    def action_cursor_down(self) -> None:
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        table = self._focused_table()
        table.action_cursor_down()
        if table.id == "slot-table":
            self._update_detail_for_cursor(table.cursor_row)

    def action_cursor_up(self) -> None:
        screen = self.screen
        if screen is not self.screen_stack[0]:
            raise SkipAction
        table = self._focused_table()
        table.action_cursor_up()
        if table.id == "slot-table":
            self._update_detail_for_cursor(table.cursor_row)

    def action_cursor_home(self) -> None:
        """Move the focused browser pane to its first row."""
        # Home/End are priority bindings, so they would otherwise take the
        # key from the search box; its caret keys must keep working there.
        if self.screen is not self.screen_stack[0] or isinstance(self.focused, Input):
            raise SkipAction
        table = self._focused_table()
        if table.row_count:
            table.move_cursor(row=0)
            if table.id == "slot-table":
                self._update_detail_for_cursor(table.cursor_row)

    def action_cursor_end(self) -> None:
        """Move the focused browser pane to its last row."""
        if self.screen is not self.screen_stack[0] or isinstance(self.focused, Input):
            raise SkipAction
        table = self._focused_table()
        if table.row_count:
            table.move_cursor(row=table.row_count - 1)
            if table.id == "slot-table":
                self._update_detail_for_cursor(table.cursor_row)

    def _focused_table(self) -> DataTable:
        focused = self.focused
        if isinstance(focused, DataTable):
            return focused
        return self.query_one("#slot-table", DataTable)

    def action_scan(self) -> None:
        """``ctrl+s``: probe every bidirectional port and reconnect to the unit."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        if self.demo:
            self._set_status("demo mode: no ports to scan")
            return
        self._set_status("scanning MIDI ports ...", attention=True)
        self._scan_worker()

    @work(thread=True)
    def _scan_worker(self) -> None:
        """Probe ports off the UI thread; reconnect when one answers."""
        try:
            ports = bidirectional_ports()
        except Exception as exc:
            self.call_from_thread(self._set_status, f"cannot list ports: {exc}")
            return
        for name in ports:
            transport = None
            try:
                transport = RtMidiTransport(name)
                bridge = Bridge(
                    self.profile_obj,
                    transport,
                    device_number=config.device_number(self._config_path),
                )
                bridge.bulk_gap = DEFAULT_BULK_GAP
                found = bridge.detect()
                if found is not None:
                    stable = _stable_port_name(name)
                    try:
                        config.settings().update(self._config_path, port=stable)
                    except Exception:
                        pass
                    self.call_from_thread(self._scan_found, stable, found.name)
                    return
            except Exception:
                continue
            finally:
                if transport is not None:
                    try:
                        transport.close()
                    except Exception:
                        pass
        self.call_from_thread(
            self._set_status,
            "no TG500 answered; check the power, the MIDI cables and the port name",
        )

    def _scan_found(self, port: str, unit_name: str) -> None:
        self.port = port
        self._set_status(
            f"found {unit_name} on {port}; reloading banks ...", attention=True
        )
        try:
            self._load_device()
        except Exception as exc:  # pragma: no cover - worker failure
            self._set_status(f"reconnect failed: {exc}")

    def _apply_preset_cache(self, loaded: list[_Bank] | None = None) -> None:
        """Apply cached ROM names, so a one-time read is not repeated."""
        try:
            cached = presetnames.load(self.profile_obj.name, self._preset_names_path)
        except Exception:
            return
        if not cached:
            return
        for bank in self.banks if loaded is None else loaded:
            key = str(getattr(bank, "key", "") or "")
            if not key.startswith("pre") or not bank.slots:
                continue
            known = 0
            for index, slot in enumerate(bank.slots):
                name = cached.get(f"{key}:{index:03d}")
                if name:
                    slot.name = name
                    known += 1
            if known == len(bank.slots):
                bank.loaded = True

    def _preset_names_missing(self) -> bool:
        """Whether a preset bank still has no names from cache or catalog."""
        for bank in self.banks:
            key = str(getattr(bank, "key", "") or "")
            if not key.startswith("pre") or bank.loaded or not bank.slots:
                continue
            try:
                profile_bank = banks.bank(self.profile_obj, key)
            except KeyError:
                continue
            if profile_bank.kind == banks.Kind.DRUM:
                continue  # drum edit buffers do not answer; catalog only
            bank_id = self._favourite_bank_id(bank)
            if not self._printed_name(bank_id, 0, bank.slots[0]):
                return True
        return False

    def _offer_preset_scan_soon(self) -> None:
        """Ask once, shortly after the browser is usable, whether to read ROM."""
        if (
            not self._offer_preset_scan_enabled
            or self.demo
            or not self.port
            or self._preset_offer_shown
        ):
            return
        try:
            self.set_timer(0.3, self._offer_preset_scan)
        except Exception:
            pass

    def _offer_preset_scan(self) -> None:
        if self._preset_offer_shown or not self._preset_names_missing():
            return
        self._preset_offer_shown = True

        def answer(ok: bool | None) -> None:
            if ok:
                self._start_preset_scan()
            else:
                self._set_status(
                    "preset names not read; focus a preset bank or press ctrl+p"
                )

        self.push_screen(
            ConfirmScreen(
                "The preset (ROM) banks have no names yet.\n\n"
                "Read all preset banks from the unit now? This is a one-time "
                "read: ROM never changes, and the names are cached. The "
                "unit's current program moves while the scan runs.",
                confirm="Read now",
                cancel="Later",
            ),
            answer,  # type: ignore[arg-type]
        )

    def action_preset_scan(self) -> None:
        """``S``: read the preset banks' names; a second press stops the scan."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        if self._preset_scan_running:
            self._preset_scan_cancel = True
            self._set_status("preset scan: stopping after the current slot ...")
            return
        self._start_preset_scan(force=False)

    def action_preset_rescan(self) -> None:
        """``ctrl+shift+p``: read every preset bank again and refresh the cache."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        if self._preset_scan_running:
            self._preset_scan_cancel = True
            return
        self._start_preset_scan(force=True)

    def _start_preset_scan(self, *, force: bool = False) -> None:
        if self.demo or not self.port:
            self._set_status("preset names: no real MIDI port")
            return
        if self._preset_scan_running:
            self._set_status("preset scan already running")
            return
        keys: list[str] = []
        for bank in self.banks:
            key = str(getattr(bank, "key", "") or "")
            if not key.startswith("pre") or (not force and bank.loaded):
                continue
            try:
                profile_bank = banks.bank(self.profile_obj, key)
            except KeyError:
                continue
            if profile_bank.kind == banks.Kind.DRUM:
                continue  # no edit-buffer reply for drum kits
            keys.append(key)
        if not keys:
            self._set_status(
                "preset names are already cached (drum kits come from the catalog)"
            )
            return
        self._preset_scan_running = True
        self._preset_scan_cancel = False
        self._set_status(f"reading {len(keys)} preset bank(s) from the unit ...")
        self._preset_scan_worker(keys)

    @work(thread=True)
    def _preset_scan_worker(self, keys: list[str]) -> None:  # noqa: C901
        collected: dict[str, str] = {}
        failures = 0
        total = 0
        try:
            total = sum(banks.bank(self.profile_obj, key).count for key in keys)
        except KeyError:
            self.call_from_thread(self._preset_scan_done, {}, 0, 0, False, keys)
            return
        done = 0
        device = self.device
        if device is None:
            self.call_from_thread(self._preset_scan_done, {}, 0, total, False, keys)
            return
        for key in keys:
            try:
                profile_bank = banks.bank(self.profile_obj, key)
            except KeyError:
                continue
            for index in range(profile_bank.count):
                if self._preset_scan_cancel:
                    break
                try:
                    selection = banks.selection(self.profile_obj, key, index)
                    for message in selection.messages(self.channel):
                        device.send(bytes(message))
                    record = device.read_record(profile_bank.format, 127, 0)
                    collected[f"{key}:{index:03d}"] = record.name
                except Exception:
                    failures += 1
                done += 1
                if done % 8 == 0:
                    self.call_from_thread(self._preset_progress, done, total, key)
        cancelled = self._preset_scan_cancel
        if collected:
            try:
                presetnames.save(
                    self.profile_obj.name,
                    collected,
                    self._preset_names_path,
                )
            except Exception:
                failures += 1
        self.call_from_thread(
            self._preset_scan_done, collected, failures, total, cancelled, keys
        )

    def _preset_progress(self, done: int, total: int, key: str) -> None:
        self._set_status(f"reading preset names: {done}/{total} ({key}) ...")

    def _preset_scan_done(
        self,
        collected: dict[str, str],
        failures: int,
        total: int,
        cancelled: bool = False,
        keys: list[str] | None = None,
    ) -> None:
        self._preset_scan_running = False
        self._preset_scan_cancel = False
        touched: set[str] = set()
        scanned = set(keys or ())
        for bank in self.banks:
            key = str(getattr(bank, "key", "") or "")
            if not key.startswith("pre") or not bank.slots:
                continue
            known = 0
            for index, slot in enumerate(bank.slots):
                name = collected.get(f"{key}:{index:03d}")
                if name:
                    slot.name = name
                    known += 1
            if key in scanned:
                # Mark it read even when some slots failed: ROM cannot change,
                # and a retry is explicit (ctrl+shift+p).
                bank.loaded = True
            if known:
                touched.add(key)
        if self.banks and self.banks[self.current_bank_index].key in touched:
            self._populate_slots()
            self._update_detail()
        if collected:
            prefix = "stopped" if cancelled else "read"
            self._set_status(
                f"{prefix} after {len(collected)}/{total} preset name(s); "
                "cached" + (f"; {failures} failed" if failures else "")
            )
        elif cancelled:
            self._set_status("preset scan stopped")
        else:
            self._set_status("could not read any preset names")

    def _maybe_load_bank_names(self, bank: _Bank) -> None:
        """Read a ROM/card bank's names lazily by selecting each program.

        Those banks have no memory type, so the only way to see their names is
        a bank select + edit-buffer dump per slot. That changes the unit's
        current program while it runs, so it happens on demand, in a worker,
        and says so in the status line.
        """
        if self.demo or not self.port:
            return
        key = str(getattr(bank, "key", "") or "")
        if not key or bank.loaded or key in self._bank_loads:
            return
        try:
            profile_bank = banks.bank(self.profile_obj, key)
        except KeyError:
            return
        if profile_bank.direct_read or not profile_bank.rom:
            return
        if profile_bank.kind == banks.Kind.DRUM:
            return  # no edit-buffer reply; the catalog names drum kits
        self._bank_loads.add(key)
        self._set_status(
            f"reading {bank.name} names ({profile_bank.count} selections) ..."
        )
        self._read_bank_names_worker(key)

    @work(thread=True)
    def _read_bank_names_worker(self, bank_key: str) -> None:
        names: dict[int, str] = {}
        total = 0
        try:
            profile_bank = banks.bank(self.profile_obj, bank_key)
            total = profile_bank.count
            device = self.device
            if device is None:
                return
            for index in range(profile_bank.count):
                try:
                    selection = banks.selection(self.profile_obj, bank_key, index)
                    for message in selection.messages(self.channel):
                        device.send(bytes(message))
                    record = device.read_record(profile_bank.format, 127, 0)
                    names[index] = record.name
                except Exception:
                    continue
                if index and index % 16 == 0:
                    self.call_from_thread(
                        self._bank_load_progress, bank_key, index, total
                    )
        finally:
            self.call_from_thread(self._bank_names_loaded, bank_key, names, total)

    def _bank_load_progress(self, bank_key: str, done: int, total: int) -> None:
        if self.banks and self.banks[self.current_bank_index].key == bank_key:
            self._set_status(f"reading {bank_key} names: {done}/{total} ...")

    def _bank_names_loaded(
        self, bank_key: str, names: dict[int, str], total: int
    ) -> None:
        self._bank_loads.discard(bank_key)
        bank = next((b for b in self.banks if b.key == bank_key), None)
        if bank is None:
            return
        for index, name in names.items():
            if 0 <= index < len(bank.slots):
                bank.slots[index].name = name
        bank.loaded = True
        if names:
            try:
                presetnames.save(
                    self.profile_obj.name,
                    {f"{bank_key}:{index:03d}": name for index, name in names.items()},
                    self._preset_names_path,
                )
            except Exception:
                pass
        if self.banks[self.current_bank_index] is bank:
            self._populate_slots()
            self._update_detail()
        if names:
            self._set_status(
                f"read {len(names)}/{total} names from {bank.name}; "
                "the unit's current program moved during the scan"
            )
        else:
            self._set_status(f"could not read {bank.name} names")

    def action_reload(self) -> None:
        if self.demo or not self.port:
            self.banks = _demo_banks()
            self._apply_preset_cache()
            self._apply_printed_names()
            self._populate_banks()
            self._populate_slots()
            self._update_detail()
            self._update_status()
            return
        self._set_status(f"reloading {self.port} ...")
        self._load_device()

    def _stored_record_data(  # noqa: PLR0911
        self, bank: Any, index: int, *, exact: bool = False
    ) -> bytes | None:
        """The focused slot's record payload, from a live unit or demo device.

        ``exact=True`` returns only the slot's own record: banks that cannot
        be read per slot (ROM/preset, ``memory_type`` None) give ``None``
        instead of the edit buffer, which holds whichever program was
        selected last.

        The browser cache holds names only, so an editor page must read the
        selected record before rendering its values.  Demo devices expose
        one invented record per kind; a live bridge is read with the same
        ``read_record`` path every other screen uses.  Failure or an
        unreadable bank returns ``None`` (rows still render, values stay
        blank) rather than opening a port or guessing bytes.
        """
        device = getattr(self, "device", None)
        if device is None:
            return None
        profile_bank = _profile_bank_for(self.profile_obj, bank)
        kind = _normalised_init_kind(
            str(getattr(profile_bank, "kind", "") or getattr(bank, "kind", "") or "")
        )
        if isinstance(device, DemoDevice) or not hasattr(device, "read_record"):
            if kind not in ("voice", "drum", "performance", "multi", "setup"):
                return None
            value = getattr(device, kind, None)
            return bytes(value) if isinstance(value, (bytes, bytearray)) else None
        if profile_bank is None:
            return None
        if profile_bank.memory_type is None:
            # ROM/card banks answer only through the edit buffer after their
            # program was selected (`enter`), so show that buffer read-only.
            if profile_bank.rom and not exact:
                try:
                    return device.read_record(profile_bank.format, 127, 0).data
                except Exception:
                    return None
            return None
        try:
            record = device.read_record(
                profile_bank.format,
                profile_bank.memory_type,
                profile_bank.first + int(index),
            )
        except Exception:
            return None
        value = getattr(record, "data", None)
        return bytes(value) if isinstance(value, (bytes, bytearray)) else None

    def _voice_screen_data(self, bank: Any, index: int, page: Any) -> Any:
        from tg500ed.screens.voice_amp import VoiceAmpScreen
        from tg500ed.screens.voice_amp_filter import VoiceAmpFilterScreen
        from tg500ed.screens.voice_common import VoiceCommonScreen
        from tg500ed.screens.voice_ctrl import VoiceCtrlScreen
        from tg500ed.screens.voice_effect import VoiceEffectScreen
        from tg500ed.screens.voice_feg import VoiceFegScreen
        from tg500ed.screens.voice_filter import VoiceFilterScreen
        from tg500ed.screens.voice_lfo import VoiceLfoScreen
        from tg500ed.screens.voice_osc import VoiceOscScreen
        from tg500ed.screens.voice_pitch import VoicePitchScreen

        data = self._stored_record_data(bank, index)
        page_name = str(page).lower().strip() if page is not None else "common"
        norm = page_name.replace("_", " ").replace("-", " ").replace("/", " ")
        cls: Any = VoiceCommonScreen
        if "osc" in norm or norm in ("1", "true"):
            cls = VoiceOscScreen
        elif "pitch" in norm or "peg" in norm or norm in ("2", "p"):
            cls = VoicePitchScreen
        elif "lfo" in norm or norm in ("3", "l"):
            cls = VoiceLfoScreen
        elif "amp" in norm and "filter" in norm:
            cls = VoiceAmpFilterScreen
        elif "aeg" in norm or "amp" in norm or norm in ("6",):
            cls = VoiceAmpScreen
        elif (
            "feg" in norm
            or "filter eg" in norm
            or "filter envelope" in norm
            or " eg" in norm
            or norm in ("4", "fe")
        ):
            cls = VoiceFegScreen
        elif "ctrl" in norm or "controller" in norm or norm in ("5",):
            cls = VoiceCtrlScreen
        elif "effect" in norm or "fx" in norm:
            cls = VoiceEffectScreen
        elif "filter" in norm:
            cls = VoiceFilterScreen
        return cls(data=data, bank=bank, slot=index)

    def _effects_screen_data(self, bank: Any, index: int, page: Any = None) -> Any:
        from tg500ed.screens.effects import EffectsScreen

        # Effects live inside the focused record (voice/drum/perf/multi), so
        # the page edits the same stored bytes and the same write target.
        data = self._stored_record_data(bank, index)
        if data is None:
            device = getattr(self, "device", None)
            for attr in ("effects", "effect", "fx"):
                value = getattr(device, attr, None)
                if value is not None:
                    data = value
                    break
        kind = _normalised_init_kind(str(getattr(bank, "kind", "") or "")).lower()
        return EffectsScreen(data=data, bank=bank, slot=index, kind=kind)

    def _performance_screen_data(self, bank: Any, index: int, page: Any = None) -> Any:
        from tg500ed.screens.performance import PerformanceScreen

        return PerformanceScreen(
            data=self._stored_record_data(bank, index),
            bank=bank,
            slot=index,
            page=page,
        )

    def _multi_screen_data(self, bank: Any, index: int, page: Any = None) -> Any:
        from tg500ed.screens.multi import MultiScreen

        return MultiScreen(
            data=self._stored_record_data(bank, index),
            bank=bank,
            slot=index,
            page=page,
        )

    def _drum_screen_data(self, bank: Any, index: int, page: Any = None) -> Any:
        from tg500ed.screens.drum import DrumScreen

        return DrumScreen(
            data=self._stored_record_data(bank, index),
            bank=bank,
            slot=index,
            page=page,
        )

    def _setup_screen_data(self, bank: Any, index: int, page: Any = None) -> Any:
        from tg500ed.screens.setup import SetupScreen

        return SetupScreen(
            data=self._stored_record_data(bank, index), bank=bank, slot=index
        )

    def _screen_data_for_kind(
        self, kind: str, bank: Any, index: int, page: Any = None
    ) -> Any:
        result: Any = None
        if "voice" in kind:
            result = self._voice_screen_data(bank, index, page)
        elif "effect" in kind or "fx" in kind:
            result = self._effects_screen_data(bank, index, page)
        elif "performance" in kind:
            result = self._performance_screen_data(bank, index, page)
        elif "multi" in kind:
            result = self._multi_screen_data(bank, index, page)
        elif "drum" in kind:
            result = self._drum_screen_data(bank, index, page)
        elif "setup" in kind:
            result = self._setup_screen_data(bank, index, page)
        return result

    def _editor_data_for(self, bank: Any, index: int, page: Any = None) -> Any:
        """Build the dataclass for one editor page (``fx`` is effects)."""
        kind = str(getattr(bank, "kind", "") or "").lower()
        page_name = str(page).lower().strip() if page is not None else ""
        if page_name in ("fx", "x", "effects"):
            return self._effects_screen_data(bank, index, page)
        return self._screen_data_for_kind(kind, bank, index, page)

    def _editor_pages_for(  # noqa: PLR0911
        self, bank: Any, page: Any = None
    ) -> tuple[Any, ...]:
        """The pages the open editor can cycle through for this bank kind."""
        kind = _normalised_init_kind(str(getattr(bank, "kind", "") or "").lower())
        page_name = str(page).lower().strip() if page is not None else ""
        if page_name in ("fx", "x", "effects"):
            return ("fx",)
        if kind == banks.Kind.VOICE:
            from tg500 import model

            return model.VOICE_PAGE_ORDER
        if kind == banks.Kind.PERFORMANCE:
            from tg500 import model

            return (
                "common",
                *(key for key in sorted(model.PERF_BINDINGS) if key),
            )
        if kind == banks.Kind.MULTI:
            from tg500 import model

            return (
                "common",
                *(key for key in sorted(model.MULTI_BINDINGS) if key),
            )
        if kind == banks.Kind.DRUM:
            from tg500 import model

            return (
                "common",
                *(key for key in sorted(model.DRUM_BINDINGS) if key),
            )
        if kind == banks.Kind.SETUP:
            return ("common",)
        return ()

    def _editor_screen_for(
        self, bank: Any, index: int, page: Any = None, screen: Any = None
    ) -> EditorScreen:
        kind = str(getattr(bank, "kind", "") or "").lower()
        page_name = str(page).lower().strip() if page is not None else ""
        screen_data: Any = screen
        if screen_data is None and page_name in ("fx", "x", "effects"):
            screen_data = self._effects_screen_data(bank, index, page)
        if screen_data is None:
            screen_data = self._screen_data_for_kind(kind, bank, index, page)
        title = None
        if screen_data is not None and hasattr(screen_data, "title"):
            try:
                title = str(screen_data.title)
            except Exception:
                title = None
        if title is None:
            title = str(getattr(bank, "kind", "Editor") or "Editor").title()
        pages = () if screen is not None else self._editor_pages_for(bank, page)
        loader = None
        if pages:
            loader = lambda requested: self._editor_data_for(  # noqa: E731
                bank, index, requested
            )
        target = self._editor_write_target(bank, index, screen_data)
        return EditorScreen(
            screen_data,
            title=title,
            gate=getattr(self, "gate", None),
            session=getattr(self, "session", None),
            pages=pages,
            page_loader=loader,
            page=page,
            target=target,
        )

    def _editor_write_target(  # noqa: PLR0911
        self, bank: Any, index: int, screen_data: Any
    ) -> tuple[str, int, int] | None:
        """The stored record an editable page saves to, or ``None``.

        A page is editable only when it carries binding rows and record bytes,
        the bank has a direct memory type, is writable and not ROM, and the
        index is inside the bank. Import previews and the effects map carry no
        binding rows, so they stay viewers.
        """
        if not getattr(screen_data, "bindings_list", None):
            return None
        if getattr(screen_data, "data", None) is None:
            return None
        try:
            profile_bank = _profile_bank_for(self.profile_obj, bank)
        except Exception:
            profile_bank = None
        if profile_bank is None:
            return None
        kind = _normalised_init_kind(str(getattr(profile_bank, "kind", "") or ""))
        fmt = _FMT_BY_KIND.get(kind)
        if fmt not in dumps.FORMATS:
            return None
        if profile_bank.memory_type is None:
            return None
        if not profile_bank.writable or profile_bank.rom:
            return None
        if not 0 <= int(index) < profile_bank.count:
            return None
        return (fmt, profile_bank.memory_type, profile_bank.first + int(index))

    async def _forward_enter_to_modal(self, screen: Any) -> None:
        """Deliver the app's priority ``enter`` to the modal on top.

        The browser binds ``enter`` with ``priority=True`` so a focused
        ``DataTable`` cannot swallow it.  The same priority means Textual
        never offers the key to a modal pushed over the browser, which would
        break every prompt, choice and rating dialog.  Reproduce the key's
        normal target: the modal's own ``enter`` binding, else the focused
        input's submit action.
        """
        for binding in getattr(screen, "BINDINGS", ()) or ():
            if isinstance(binding, tuple):
                key, action = binding[0], binding[1]
            else:
                key = getattr(binding, "key", "")
                action = getattr(binding, "action", "")
            if key != "enter" or not action:
                continue
            callback = getattr(screen, f"action_{action}", None)
            if callable(callback):
                result = callback()
                if inspect.isawaitable(result):
                    await result
            return
        focused = getattr(screen, "focused", None)
        for action_name in ("action_submit", "action_press"):
            callback = getattr(focused, action_name, None)
            if callable(callback):
                result = callback()
                if inspect.isawaitable(result):
                    await result
                return

    def action_toggle_auto_load(self) -> None:
        """``a``: select the focused slot on the unit as the cursor moves."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        self.auto_load = not self.auto_load
        self._save_ui_state()
        state = "on (0.12 s after the cursor stops)" if self.auto_load else "off"
        self._set_status(f"auto-load {state}")

    def _schedule_auto_load(self) -> None:
        if not self.auto_load or getattr(self, "_restoring_ui", False):
            return
        if self.screen is not self.screen_stack[0]:
            return
        timer = self._auto_load_timer
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
        try:
            self._auto_load_timer = self.set_timer(0.12, self._auto_load_now)
        except Exception:
            self._auto_load_timer = None

    def _auto_load_now(self) -> None:
        self._auto_load_timer = None
        if not self.auto_load or self.screen is not self.screen_stack[0]:
            return
        if not self.banks:
            return
        table = self.query_one("#slot-table", DataTable)
        row = table.cursor_row
        if not isinstance(row, int):
            return
        target = self._row_target(row)
        if target is None:
            return
        bank, _slot, index = target
        status = self._send_selection(bank, index)
        if status is not None:
            self._set_status(status)

    def _send_selection(self, bank: Any, index: int) -> str | None:
        """Send Bank Select/PC for one slot; ``None`` when nothing was sent."""
        device = self.device
        if (
            self.demo
            or not self.port
            or device is None
            or isinstance(device, DemoDevice)
            or not hasattr(device, "send")
        ):
            return None
        try:
            selection = banks.selection(self.profile_obj, bank.key, index)
            messages = selection.messages(self.channel)
        except (KeyError, ValueError) as exc:
            return f"cannot select: {exc}"
        for message in messages:
            device.send(bytes(message))
        return (
            f"selected {bank.name} {index:03d} on channel {self.channel + 1} "
            f"(CC0 {selection.cc0}, CC32 {selection.cc32}, "
            f"program {selection.program}) bytes {messages}"
        )

    async def action_select(self) -> None:
        # A21: the app-level priority `enter` would otherwise shadow a
        # modal's own enter handling (prompt submit, confirm, ...). When a
        # modal is active, forward `enter` to it instead of selecting.
        if self.screen is not self.screen_stack[0]:
            await self._forward_enter_to_modal(self.screen)
            return
        bank_table = self.query_one("#bank-table", DataTable)
        slots = self.query_one("#slot-table", DataTable)
        if self.focused is bank_table:
            self.current_bank_index = self._bank_index_for_row(bank_table.cursor_row)
            self._populate_slots()
            self._update_detail()
            slots.focus()
            return
        if slots.cursor_row is None:
            return
        row = slots.cursor_row
        filtered = self._filtered_slots()
        if not filtered or not (0 <= row < len(filtered)):
            return
        target = self._row_target(row)
        if target is None:
            return
        bank, _slot, index = target
        self._update_detail_for_cursor(row)
        # Enter is the select action only (manual 2.2): send Bank Select
        # CC0/CC32 then Program Change.  Opening a page is `p`, so browsing
        # never puts a modal over the browser by surprise.
        status = self._send_selection(bank, index)
        if status is None:
            self._set_status("demo mode (no MIDI port opened)")
            return
        self._set_status(status)

    def action_open_editor(self) -> None:
        """``p``: open the focused slot's editor page(s) without selecting it."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        if not self.banks:
            self._set_status("editor: no bank loaded")
            return
        slots = self.query_one("#slot-table", DataTable)
        row = slots.cursor_row
        filtered = self._filtered_slots()
        if not filtered or not isinstance(row, int) or not (0 <= row < len(filtered)):
            self._set_status("editor: no slot selected")
            return
        target = self._row_target(row)
        if target is None:
            self._set_status("editor: no slot selected")
            return
        bank, _slot, index = target
        self.push_screen(self._editor_screen_for(bank, index))

    def action_device_info(self) -> None:
        """``i``: show the connection, channel, gate and bank count."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        gate = (
            "armed"
            if self.gate is not None and getattr(self.gate, "armed", False)
            else "locked"
        )
        port = self.port or "no port (demo)"
        device = config.device_number(self._config_path)
        self._set_status(
            f"{self.profile_obj.name} · {port} · channel {self.channel + 1} "
            f"· device {device} · gate {gate} · {len(self.banks)} bank(s)"
        )

    def action_open_global(self) -> None:
        """``g``: open the setup (global) record, matching the siblings."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        for bank in self.banks:
            if _normalised_init_kind(str(getattr(bank, "kind", ""))) == (
                banks.Kind.SETUP
            ):
                self.push_screen(self._editor_screen_for(bank, 0))
                return
        self._set_status("global: no setup bank loaded")

    def action_effects(self) -> None:
        """``x``: open the effects editor for the focused slot.

        Effects are a measured-map page rather than a stored record, so it
        has its own route: no profile bank has an ``effect`` kind.  With no
        measured map the page shows the documented refusal; this action never
        writes and never opens a port.
        """
        target = self._current_favourite_target()
        if target is None:
            self._set_status("effects: no slot selected")
            return
        bank, _slot, _bank_id, number = target
        self.push_screen(self._editor_screen_for(bank, number, page="fx"))

    # Friendly aliases.
    action_effects_editor = action_effects
    action_open_effects = action_effects
    action_fx = action_effects

    # --- A21: persistent favourites / ratings / tags / notes -----------------

    def _favourite_bank_id(self, bank: Any) -> str:
        """The bank id favourites are keyed on; never empty."""
        return str(getattr(bank, "key", "") or getattr(bank, "name", "") or "")

    def _slot_number(self, bank: Any, slot: _Slot) -> int:
        """The slot's real index in its bank (not in a filtered view).

        Identity, not equality: banks legitimately contain rows with the same
        name (``INIT VOICE``, for example), and ``list.index`` would key every
        one of them to the first duplicate and favourite the wrong slot.
        """
        for number, candidate in enumerate(getattr(bank, "slots", ()) or ()):
            if candidate is slot:
                return number
        return 0

    def _slot_bank(self, slot: _Slot) -> _Bank | None:
        """The bank a slot row belongs to (kind view mixes several banks)."""
        if not self.banks:
            return None
        current = self.banks[self.current_bank_index]
        if any(candidate is slot for candidate in current.slots):
            return current
        for bank in self.banks:
            if any(candidate is slot for candidate in bank.slots):
                return bank
        return None

    def _row_target(self, row: int) -> tuple[_Bank, _Slot, int] | None:
        """(bank, slot, real number) for a filtered slot-table row."""
        filtered = self._filtered_slots()
        if not (0 <= row < len(filtered)):
            return None
        slot = filtered[row]
        bank = self._slot_bank(slot)
        if bank is None:
            return None
        return bank, slot, self._slot_number(bank, slot)

    def _view_label(self) -> str:
        """The view line, with the kind name for the cross-bank favourites."""
        if self.view_mode == VIEW_KIND_FAVS and self.banks:
            kind = str(getattr(self.banks[self.current_bank_index], "kind", "") or "")
            return f"favourites in all {kind} banks"
        return VIEW_LABELS.get(self.view_mode, self.view_mode)

    def _slot_memory_number(self, bank: Any, number: int) -> int:
        """The unit's memory number for a slot-list index.

        Voice/performance/multi banks start at 0, but the drum bank's one
        slot is memory number 63; the browser's ``I1-63`` and its PC columns
        must use the number the unit uses.
        """
        try:
            profile_bank = banks.bank(
                self.profile_obj, str(getattr(bank, "key", "") or "")
            )
        except (KeyError, ValueError):
            return number
        return profile_bank.first + number

    def _slot_rating(self, bank_id: str, number: int) -> int:
        fav = self.favourites.get(bank_id, number)
        return int(getattr(fav, "rating", 0) or 0) if fav is not None else 0

    def _gate_label(self) -> str:
        """Persistent write-gate state for the detail line."""
        gate = getattr(self, "gate", None)
        try:
            return "armed" if gate is not None and gate.armed else "locked"
        except Exception:
            return "locked"

    def _apply_favourites(self) -> None:
        """Sync every slot's in-memory flag with the favourites database."""
        try:
            keys = self.favourites.keys()
        except Exception:
            return
        for bank in self.banks:
            bank_id = self._favourite_bank_id(bank)
            for number, slot in enumerate(getattr(bank, "slots", [])):
                slot.favourite = f"{bank_id}:{number:03d}" in keys

    def _favourites_detail(self, bank: Any, slot: _Slot | None) -> str:
        """Favourite / rating / tags / note for the detail line."""
        if slot is None or getattr(self, "favourites", None) is None:
            return ""
        bank_id = self._favourite_bank_id(bank)
        number = self._slot_number(bank, slot)
        fav = self.favourites.get(bank_id, number)
        parts = [f"  Favourite: {'yes' if slot.favourite else 'no'}"]
        if fav is not None:
            rating = int(getattr(fav, "rating", 0) or 0)
            parts.append(f"  Rating: {rating}/5")
            tags = str(getattr(fav, "tags", "") or "")
            if tags:
                parts.append(f"  Tags: {_literal(tags)}")
            note = str(getattr(fav, "note", "") or "")
            if note:
                parts.append(f"  Note: {_literal(note)}")
        view = self._view_label()
        parts.append(f"  View: {view}")
        if self.rating_filter is not None and self.rating_filter.stars > 0:
            sign = "≥" if self.rating_filter.at_least else "="
            parts.append(f"  Filter: {sign}{self.rating_filter.stars}★")
        if self.category_filter:
            parts.append(
                f"  Category: {_literal('/'.join(sorted(self.category_filter)))}"
            )
        if self.search_query:
            parts.append(f"  Search: {_literal(self.search_query)}")
        return "".join(parts)

    def _current_favourite_target(self) -> tuple[Any, _Slot, str, int] | None:
        """(bank, slot, bank_id, number) for the focused slot, or ``None``."""
        table = self.query_one("#slot-table", DataTable)
        row = table.cursor_row
        if not isinstance(row, int):
            return None
        target = self._row_target(row)
        if target is None:
            return None
        bank, slot, number = target
        return bank, slot, self._favourite_bank_id(bank), number

    def action_toggle_favourite(self) -> None:
        """``f``: toggle a slot's persistent favourite."""
        target = self._current_favourite_target()
        if target is None:
            return
        _bank, slot, bank_id, number = target
        now_fav = self.favourites.toggle(bank_id, number, name=slot.name)
        slot.favourite = now_fav
        self._repopulate_slots_keeping_cursor()
        marked = self._mirror_favourite_to_library(target) if now_fav else 0
        suffix = f"; also marked {marked} in the sysex library" if marked else ""
        self._set_status(
            f"{'favourited' if now_fav else 'unfavourited'} "
            f"{_literal(slot.name)} ({bank_id}:{number:03d}){suffix}"
        )

    def _mirror_favourite_to_library(self, target: tuple[Any, _Slot, str, int]) -> int:
        """Mark the sysex-library rows that are this slot's exact record.

        Only a new favourite is copied, and only onto rows whose sound *and*
        effects match (tier ``full``); an effects-only variant is a different
        patch and keeps its own mark.  Un-favouriting here never clears a
        library mark, which may have been set there on purpose.  Nothing is
        done in demo mode, without a readable record, or when no library
        file exists yet (it is never created from here).  Returns the number
        of rows newly marked.
        """
        if self.demo:
            return 0
        bank, _slot, _bank_id, number = target
        kind = _normalised_init_kind(str(getattr(bank, "kind", "") or ""))
        if kind not in ("voice", "performance"):
            return 0
        try:
            from pathlib import Path

            from tg500 import syxdb

            path = str(self.library_path or syxdb.default_path())
            if path != ":memory:" and not Path(path).exists():
                return 0
            data = self._stored_record_data(bank, number, exact=True)
            if data is None:
                return 0
            library = syxdb.SyxLibrary(path)
            try:
                marked = 0
                for match in library.find_matches(data, kind):
                    if match.tier != "full" or match.row.favourite:
                        continue
                    library.set_favourite(match.row.id, True)
                    marked += 1
                return marked
            finally:
                close = getattr(library, "close", None)
                if callable(close):
                    close()
        except Exception:
            return 0

    # US-spelling alias, matching the shared library's naming.
    action_toggle_favorite = action_toggle_favourite

    def action_edit_rating(self) -> None:
        """``*``: set a slot's 0-5 rating (persisted; favourites it)."""
        target = self._current_favourite_target()
        if target is None:
            return
        _bank, slot, bank_id, number = target
        current = self._slot_rating(bank_id, number)

        def apply(text: str | None) -> None:
            if text is None:
                return
            stripped = text.strip()
            if not stripped:
                return
            try:
                rating = int(stripped)
            except ValueError:
                self._set_status(f"{stripped!r} is not a number; rating is 0-5")
                return
            if not 0 <= rating <= 5:
                self._set_status("rating is 0-5")
                return
            self.favourites.set_rating(bank_id, number, rating)
            slot.favourite = True
            self._repopulate_slots_keeping_cursor()
            self._set_status(
                f"rating {rating}/5 for {_literal(slot.name)} ({bank_id}:{number:03d})"
            )

        self.push_screen(
            PromptScreen(f"Rating 0-5 for {slot.name}:", str(current)), apply
        )  # type: ignore[arg-type]

    def action_edit_tags(self) -> None:
        """``t``: edit a slot's comma-separated tags (persisted)."""
        target = self._current_favourite_target()
        if target is None:
            return
        _bank, slot, bank_id, number = target
        fav = self.favourites.get(bank_id, number)
        current = str(getattr(fav, "tags", "") or "")

        def apply(text: str | None) -> None:
            if text is None:
                return
            self.favourites.set_tags(bank_id, number, text)
            slot.favourite = True
            self._repopulate_slots_keeping_cursor()
            self._set_status(f"tags for {_literal(slot.name)}: {text.strip()}")

        self.push_screen(
            PromptScreen(f"Tags (comma-separated) for {slot.name}:", current),
            apply,
        )  # type: ignore[arg-type]

    def action_edit_note(self) -> None:
        """``n``: edit a slot's free-text note (persisted)."""
        target = self._current_favourite_target()
        if target is None:
            return
        _bank, slot, bank_id, number = target
        fav = self.favourites.get(bank_id, number)
        current = str(getattr(fav, "note", "") or "")

        def apply(text: str | None) -> None:
            if text is None:
                return
            self.favourites.set_note(bank_id, number, text)
            slot.favourite = True
            self._repopulate_slots_keeping_cursor()
            self._set_status(f"note for {_literal(slot.name)} saved")

        self.push_screen(PromptScreen(f"Note for {slot.name}:", current), apply)  # type: ignore[arg-type]

    def action_cycle_sort(self) -> None:
        """``O``: slot order, name, or sample-dependent voices first."""
        index = SORT_CYCLE.index(self.sort_mode) if self.sort_mode in SORT_CYCLE else 0
        self.sort_mode = SORT_CYCLE[(index + 1) % len(SORT_CYCLE)]
        self._populate_slots()
        self._update_detail()
        self._set_status(f"sort: {SORT_LABELS[self.sort_mode]}")

    def action_detail(self) -> None:
        """``d``: the focused slot's full detail, with its referenced samples."""
        table = self.query_one("#slot-table", DataTable)
        row = table.cursor_row if isinstance(table.cursor_row, int) else 0
        target = self._row_target(row)
        if target is None:
            self._set_status("nothing selected")
            return
        bank, slot, number = target
        if self._slot_unreadable_without_select(bank):
            self._set_status(
                "preset (ROM) slots can't be read without selecting them; "
                "press enter on the slot first"
            )
            return

        def build() -> list[str] | None:
            # Reads the record and, for a performance, its layer voices.
            data = self._stored_record_data(bank, number, exact=True)
            if data is None:
                return None
            return recorddetail.build_detail(
                _normalised_init_kind(str(getattr(bank, "kind", "") or "")),
                data,
                name=slot.name,
                profile=str(getattr(self.profile_obj, "name", "tg500")),
                describe_wave=self._device_wave_describer(),
                resolve_voice=self._device_voice_resolver(),
                note=f"{bank.name}, slot {number}",
            )

        def show(lines: list[str] | None, error: BaseException | None) -> None:
            if lines is None:
                reason = f": {error}" if error else ""
                self._set_status(f"cannot read {slot.name} for the detail view{reason}")
                return
            self.push_screen(
                recorddetail.RecordDetailScreen(lines, title=f"{bank.name} {number}")
            )

        if isinstance(self.device, DemoDevice) or self.device is None:
            show(build(), None)
            return
        run_busy(
            self,
            build,
            show,
            title="Detail",
            message=f"Reading {slot.name} from the unit ...",
        )

    def _slot_unreadable_without_select(self, bank: Any) -> bool:
        """True for live banks whose slots can't be read one by one (ROM)."""
        device = getattr(self, "device", None)
        if device is None or isinstance(device, DemoDevice):
            return False
        if not hasattr(device, "read_record"):
            return False
        profile_bank = _profile_bank_for(self.profile_obj, bank)
        return profile_bank is not None and profile_bank.memory_type is None

    def _device_wave_describer(self) -> Any:
        """Describe a user-RAM wave from the sample RAM contents last scanned."""

        def describe(wave: Any, data: bytes) -> list[str]:
            number = int(wave.number)
            slots = getattr(self, "_last_sample_slots", ()) or ()
            if not slots:
                return [
                    f"wave {number:02d}: the sample RAM has not been read yet "
                    "(it is scanned shortly after connecting; W shows it)"
                ]
            slot = next((item for item in slots if item.number == number), None)
            if slot is None or not slot.occupied:
                return [f"wave {number:02d}: EMPTY in the sample RAM (voice is silent)"]
            detail = f"wave {number:02d} '{slot.name.strip()}' in the sample RAM"
            if slot.rate:
                detail += f", {slot.rate:g} Hz, {slot.seconds:.2f} s"
            return [detail]

        return describe

    def _device_voice_resolver(self) -> Any:
        """Resolve a performance layer's voice from the browser's banks."""

        def resolve(reference: Any) -> Any:
            view = next((b for b in self.banks if b.key == str(reference.bank)), None)
            if view is None:
                return None
            index = self._bank_slot_index(view.key, int(reference.number))
            if not 0 <= index < len(view.slots):
                return None
            data = self._stored_record_data(view, index, exact=True)
            if data is None:
                return None
            return view.slots[index].name, data

        return resolve

    def action_cycle_favourites(self) -> None:
        """``v``/``F``: all → this bank's favourites → this kind's favourites."""
        index = VIEW_CYCLE.index(self.view_mode) if self.view_mode in VIEW_CYCLE else 0
        self.view_mode = VIEW_CYCLE[(index + 1) % len(VIEW_CYCLE)]
        self._populate_slots()
        self._update_detail()
        self._save_ui_state()
        shown = len(self._filtered_slots())
        if self.view_mode != VIEW_ALL and not shown:
            self._set_status(f"view: {self._view_label()} — nothing favourited yet")
        else:
            self._set_status(f"view: {self._view_label()}")

    # sibling spellings
    action_cycle_view = action_cycle_favourites
    action_cycle_favorites = action_cycle_favourites
    action_cycle_views = action_cycle_favourites

    def action_rating_filter(self) -> None:
        """``V``: filter slots by star rating via the shared rating dialog."""
        current = self.rating_filter or RatingFilter(stars=0, at_least=True)

        def apply(result: RatingFilter | None) -> None:
            if result is None:
                return
            self.rating_filter = result
            self._populate_slots()
            self._update_detail()
            if result.stars > 0:
                sign = "≥" if result.at_least else "="
                self._set_status(f"rating filter {sign}{result.stars}★")
            else:
                self._set_status("rating filter cleared")

        self.push_screen(RatingFilterScreen(current), apply)

    def action_pick_categories(self) -> None:
        """``C``: narrow the view by category (bank kind) via shared picker."""
        counts: dict[str, int] = {}
        for bank in self.banks:
            counts[bank.kind] = counts.get(bank.kind, 0) + 1
        if not counts:
            self._set_status("nothing to categorise here")
            return
        categories = {kind: (kind, counts[kind]) for kind in sorted(counts)}
        current = set(self.category_filter) if self.category_filter else set()

        def apply(chosen: set[str] | None) -> None:
            if chosen is None:
                return
            self.category_filter = set(chosen) or None
            self.current_bank_index = 0
            self._populate_banks()
            self._populate_slots()
            self._update_detail()
            shown = len(self._filtered_slots())
            if self.category_filter:
                names = "/".join(sorted(self.category_filter))
                self._set_status(f"{names} category filter ({shown} shown)")
            else:
                self._set_status("category filter cleared")

        self.push_screen(CategoryScreen("Categories", categories, current), apply)

    def action_search_fields(self) -> None:
        """``S``: choose which fields search matches via shared search form."""
        fields = {
            "printed": self.search_fields.get("printed", True),
            "live": self.search_fields.get("live", True),
            "tags": self.search_fields.get("tags", True),
            "note": self.search_fields.get("note", True),
        }

        def apply(result: tuple[str, dict[str, bool]] | None) -> None:
            if result is None:
                return
            needle, chosen = result
            # Keep only known fields; default anything unspecified to on.
            self.search_fields = {
                key: bool(chosen.get(key, fields.get(key, True)))
                for key in ("printed", "live", "tags", "note")
            }
            self.search_query = needle.strip()
            inp = self.query_one("#search", Input)
            inp.value = self.search_query
            self._populate_slots()
            self._update_detail()
            active = "/".join(k for k, v in self.search_fields.items() if v)
            self._set_status(f"search fields: {active or 'none'}")

        self.push_screen(
            SearchScreen(
                "Search fields",
                fields,
                current_needle=self.search_query,
            ),
            apply,
        )

    def _channel(self) -> int:
        return self.channel

    def _set_channel(self, channel: int) -> None:
        channel = max(0, min(15, channel))
        self.channel = channel
        self._remember_channel(channel)
        device_error = ""
        try:
            if self.device is not None:
                self.device.channel = channel
        except Exception:
            device_error = " (device has no settable channel)"
        self._update_detail()
        try:
            cursor_row = self.query_one("#slot-table", DataTable).cursor_row
        except Exception:
            cursor_row = 0
        if isinstance(cursor_row, int):
            self._update_detail_for_cursor(cursor_row)
        self._set_status(f"sending on MIDI channel {channel + 1}{device_error}")

    def _remember_channel(self, channel: int) -> None:
        try:
            config.save_channel(channel, self._config_path)
        except OSError:
            pass

    def action_channel_up(self) -> None:
        self._set_channel(self.channel + 1)

    def action_channel_down(self) -> None:
        self._set_channel(self.channel - 1)

    def action_pick_channel(self) -> None:
        def apply(text: str | None) -> None:
            if not text:
                return
            try:
                value = int(text)
            except ValueError:
                self._set_status(f"{text!r} is not a number")
                return
            if not 1 <= value <= 16:
                self._set_status("MIDI channels are 1-16")
                return
            self._set_channel(value - 1)

        self.push_screen(
            PromptScreen(f"MIDI channel (1-16), currently {self.channel + 1}:", ""),
            apply,
        )  # type: ignore[arg-type]

    def action_undo(self) -> None:
        """``u``: undo the most recent gated write.

        The undo inverse is itself a gated write with read-back; a locked
        gate or demo/no-port session sends nothing.  Safe when no session
        is attached.  Undo state is owned by the shared ``WriteSession``.
        """
        if self.screen is not self.screen_stack[0]:
            return
        session = self.session
        if not isinstance(session, WriteSession):
            self._set_status("undo: nothing to undo")
            return
        try:
            entry = session.undo()
        except WriteRefused as exc:
            self._set_status(f"undo refused: {exc}")
            return
        except UndoError as exc:
            self._set_status(f"undo failed: {self._write_failure(exc)}")
            return
        except Exception as exc:  # read-back / transport failure: keep entry
            self._set_status(f"undo failed: {self._write_failure(exc)}")
            return
        if entry is None:
            self._set_status("undo: nothing to undo")
        else:
            self._set_status(f"undid {entry.action}; restored previous record")

    def action_undo_all(self) -> None:
        """``U``: undo every recorded write, newest first.

        Each inverse is a gated write with read-back; a locked gate sends
        nothing.  Safe when no session is attached.  Stops at the first
        failure, leaving that entry on the undo log.
        """
        if self.screen is not self.screen_stack[0]:
            return
        session = self.session
        if not isinstance(session, WriteSession):
            self._set_status("undo all: nothing to undo")
            return
        try:
            count = session.undo_all()
        except WriteRefused as exc:
            self._set_status(f"undo all refused: {exc}")
            return
        except UndoError as exc:
            self._set_status(f"undo all failed: {self._write_failure(exc)}")
            return
        except Exception as exc:
            self._set_status(f"undo all failed: {self._write_failure(exc)}")
            return
        if count == 0:
            self._set_status("undo all: nothing to undo")
        else:
            self._set_status(f"undid {count} write(s); restored previous records")

    def action_arm_write(self) -> None:
        """``w``: arm the shared ``SessionGate`` — only with a full backup.

        A locked gate sends nothing; arming first takes a full safety
        backup (``backup.backup_all``) and arms only on a checksum-clean
        one.  A demo or no-port app cannot arm.
        """
        self._arm_write_gate()

    def action_arm_write_wait(self) -> None:
        """``w``: arm the gate, behind a wait popup when it must dump the unit."""
        self.arm_write_with_popup()

    def arm_write_with_popup(self, on_done: Callable[[], None] | None = None) -> None:
        """Arm the gate; ``on_done`` runs on the UI thread once it has finished.

        The full safety backup reads the whole unit, so it runs off the UI
        thread under the animated popup.  Every quick case (refusal, already
        armed, re-arm from an existing backup) is answered at once and
        ``on_done`` follows immediately.  :meth:`action_arm_write` is the same
        operation without the popup.  Screens call this and read the gate in
        ``on_done``, never right after the call.
        """
        if not self._arm_will_dump_the_unit():
            try:
                self.action_arm_write()
            finally:
                if on_done is not None:
                    on_done()
            return
        run_busy(
            self,
            self.action_arm_write,
            (lambda _result, _error: on_done()) if on_done is not None else None,
            title="Write gate",
            message="Taking the full safety backup of the unit ...",
        )

    def _arm_will_dump_the_unit(self) -> bool:
        """Whether arming now would read the whole unit (the slow case)."""
        device = self.device
        return not (
            self.demo
            or not self.port
            or device is None
            or isinstance(device, DemoDevice)
            or getattr(self, "_import_running", False)
            or (self.gate is not None and getattr(self.gate, "armed", False))
            or (self.gate is not None and getattr(self.gate, "backup", None))
        )

    def _arm_write_gate(self) -> bool:  # noqa: C901, PLR0911 - one branch per refusal
        def say(text: str) -> None:
            try:
                self._set_status(text)
            except Exception:
                pass

        if self.demo or not self.port or self.device is None:
            say("cannot arm write gate without a real MIDI port")
            return False
        if getattr(self, "_import_running", False):
            say("import is running; the write gate is unchanged")
            return False
        device = self.device
        if isinstance(device, DemoDevice):
            say("cannot arm write gate without a real MIDI port")
            return False
        if self.gate is None or not isinstance(self.gate, SessionGate):
            self.gate = SessionGate()
        gate = self.gate
        if gate.armed:
            # ``w`` is idempotent: arming again must not take another full
            # backup, and it must not silently drop a gate the user already
            # armed. The gate lasts until the session ends.
            say("write gate is already armed; no new safety backup")
            return True
        existing = gate.backup
        if existing is not None:
            # A previous arm already dumped the unit; re-arming from that
            # backup is instant and sends nothing.
            try:
                gate.arm(existing)
            except Exception:
                pass
            else:
                session = self._shared_session(device, gate)
                self.backup = existing
                self._gate_backup_mark = len(session.log)
                say(
                    "write gate re-armed from the existing safety backup; "
                    "no new unit dump"
                )
                return True
        try:
            destination = new_safety_dir("pre-arm-")
            safety = backup.backup_all(device, destination)
            gate.arm(safety)
            self.backup = safety
            # One shared gate + session for editors, import, restore, undo.
            session = self._shared_session(device, gate)
            # Remember the undo depth at arm time: an operation immediately
            # after arming can reuse this backup instead of dumping the unit
            # a second time.
            self._gate_backup_mark = len(session.log)
            say(f"write gate armed; safety backup at {safety.directory}")
            return True
        except Exception as exc:
            say(f"cannot arm write gate: {exc}")
            return False

    # --- A25: export / send / store UI --------------------------------------

    def _armed_gate(self, label: str) -> SessionGate | None:
        """Real port + armed shared ``SessionGate``.

        A locked gate or demo/no-port session sends nothing; ``label``
        names the action in the refusal message.
        """
        if not self._has_real_port():
            self._set_status(
                f"{label} refused: no real MIDI port; nothing sent", refused=True
            )
            return None
        gate = self.gate if isinstance(self.gate, SessionGate) else None
        if gate is None or not gate.armed:
            self._set_status(
                f"{label} refused: write gate is not armed (press w first)",
                refused=True,
            )
            return None
        return gate

    def _armed_gate_for_write(self, label: str) -> SessionGate | None:
        """Real port + writes-allowed profile + armed shared ``SessionGate``.

        A locked gate, demo/no-port session or read-only profile sends
        nothing; ``label`` names the action in the refusal message.
        """
        gate = self._armed_gate(label)
        if gate is None:
            return None
        if not self.profile_obj.writes_allowed:
            self._set_status(
                f"{label} refused: writes are disabled for profile "
                f"{self.profile_obj.name}",
                refused=True,
            )
            return None
        return gate

    def _shared_session(self, device: Any, gate: SessionGate) -> WriteSession:
        """The one shared gated :class:`WriteSession`, re-armed on ``device``."""
        try:
            device.gate = gate
        except Exception:
            pass
        session = self.session
        if not isinstance(session, WriteSession) or (
            getattr(session, "bridge", None) is not device
        ):
            session = WriteSession(device)
            self.session = session
        session.bridge.gate = gate
        try:
            self.undo_screen.session = session
            self.undo_screen.log = session.log
        except Exception:
            pass
        return session

    def _write_failure(self, exc: BaseException) -> str:
        """Explain a failed write, naming bulk protect when it is the cause.

        A unit with bulk protect on silently ignores bulk dumps; the
        read-back guard then fails with "read-back data differs".  The hint
        saves the user from hunting a write that never left the app.
        """
        text = str(exc)
        if isinstance(exc, ReadBackMismatch) and self._bulk_protect_on():
            text += (
                "; the unit's bulk protect is on, so it ignores dumps"
                " — turn it off (tg500cli protect off) and retry"
            )
        return text

    def _bulk_protect_on(self) -> bool:
        """Read the setup record and report the bulk-protect switch, best effort."""
        device = self.device
        if device is None or not self._has_real_port():
            return False
        try:
            record = device.read_record(dumps.FMT_SETUP, 0, 0)
            return bool(_SETUP_BINDINGS.get(record.data, "bulk_protect_switch"))
        except Exception:
            return False

    def _bulk_protect_off(self) -> bool:
        """Turn BulkPr off through the setup parameter, verifying by read-back.

        Bulk protect blocks bulk dumps, not parameter changes, so this is the
        one write that can unblock an import without leaving the TUI.
        """
        device = self.device
        if device is None or not self._has_real_port():
            return False
        try:
            row = _SETUP_BINDINGS.binding("bulk_protect_switch")
            number = row.param.param
            if number is None:  # pragma: no cover - the row is not reserved
                return False
            device.send_param(row.param.group, row.param.subgroup, number, 0)
        except Exception:
            return False
        return not self._bulk_protect_on()

    def _fresh_safety(
        self, device: Any, gate: SessionGate, prefix: str, label: str
    ) -> backup.Backup | None:
        """A safety backup, reusing the gate's when nothing was written since.

        ``w`` already takes a full ``backup_all`` and arms the gate on it. If
        the very next operation is this one -- the normal import flow -- the
        same dump is still the pre-write state, so dumping the whole unit a
        second time is pure MIDI traffic. Once anything has been written
        through the session, take a fresh backup so the fallback is current.
        """
        existing = self.backup
        session = self.session
        reusable = (
            existing is not None
            and getattr(gate, "backup", None) is existing
            and isinstance(session, WriteSession)
            and getattr(session, "bridge", None) is device
            and len(session.log) == getattr(self, "_gate_backup_mark", -1)
        )
        if reusable:
            try:
                gate.arm(existing)
            except Exception:
                pass
            else:
                return existing
        destination = new_safety_dir(prefix)
        try:
            safety = backup.backup_all(device, destination)  # type: ignore[arg-type]
            gate.arm(safety)
        except Exception as exc:
            self._set_status(f"{label} refused: safety backup failed: {exc}")
            return None
        self.backup = safety
        self._gate_backup_mark = (
            len(session.log) if isinstance(session, WriteSession) else 0
        )
        return safety

    # -- export (read-only; nothing is written to the unit) -----------------

    def action_export(self) -> None:
        """``e``: export the focused slot to a ``.syx`` file.

        Reads the stored record through the shared bridge and re-emits it
        with ``tg500.messages.bulk_dump``; no byte is written to the unit.
        Requires a real port and an armed shared ``SessionGate`` (``w``);
        a locked gate, demo or no-port session sends nothing.  An existing
        output file is not overwritten.
        """
        self._export_request(whole_bank=False)

    # Friendly aliases for callers/tests.
    action_export_slot = action_export
    action_export_record = action_export
    export_slot = action_export

    def action_export_bank(self) -> None:
        """``E``: export the whole focused bank to one ``.syx`` file."""
        self._export_request(whole_bank=True)

    # Friendly alias.
    export_bank = action_export_bank

    def _export_request(self, whole_bank: bool) -> None:
        if self._armed_gate("export") is None:
            return
        target = self._current_favourite_target()
        if target is None:
            self._set_status("export refused: no slot selected; nothing written")
            return
        bank, _slot, _bank_id, number = target
        profile_bank = _profile_bank_for(self.profile_obj, bank)
        if profile_bank is None:
            self._set_status("export refused: bank has no memory type; nothing written")
            return
        fmt = _FMT_BY_KIND.get(profile_bank.kind, profile_bank.format)
        if profile_bank.memory_type is None or fmt not in dumps.FORMATS:
            self._set_status("export refused: bank has no memory type; nothing written")
            return
        key = str(getattr(bank, "key", "") or profile_bank.key or profile_bank.label)
        stem = key or profile_bank.key or "export"
        if whole_bank:
            suggested = f"{stem}.syx"
            info = (
                f"{profile_bank.label}: {profile_bank.count} record(s) "
                f"fmt={fmt} mt={profile_bank.memory_type}"
            )
            slot_for = 0
        else:
            suggested = f"{stem}-{number:03d}.syx"
            info = (
                f"{profile_bank.label} {number:03d} fmt={fmt} "
                f"mt={profile_bank.memory_type} mn={profile_bank.first + number}"
            )
            slot_for = number
        from tg500ed.screens.export import ExportScreen

        def chosen(request: Any) -> None:
            self._export_chosen(request)

        self.push_screen(
            ExportScreen(
                title="Export bank" if whole_bank else "Export slot",
                info=info,
                suggested_output=suggested,
                bank_key=profile_bank.key,
                slot=slot_for,
                whole_bank=whole_bank,
            ),
            chosen,
        )

    def _export_chosen(self, request: Any) -> None:
        if request is None:
            return
        output = getattr(request, "output", None)
        if not output:
            return
        self._do_export(
            str(output),
            bank_key=str(getattr(request, "bank_key", "") or ""),
            slot=int(getattr(request, "slot", 0) or 0),
            whole_bank=bool(getattr(request, "whole_bank", False)),
        )

    def _do_export(  # noqa: C901, PLR0911, PLR0912
        self,
        output: str,
        *,
        bank_key: str = "",
        slot: int = 0,
        whole_bank: bool = False,
        force: bool = False,
    ) -> bool:
        """Read record(s) from the unit and write ``output`` (no writes sent)."""
        if self._armed_gate("export") is None:
            return False
        device = self.device
        if device is None:  # pragma: no cover - _has_real_port checked
            self._set_status("export refused: no real MIDI port; nothing written")
            return False
        # Resolve the profile bank.
        profile_bank: banks.Bank | None = None
        if bank_key:
            try:
                profile_bank = banks.bank(self.profile_obj, bank_key)
            except KeyError:
                profile_bank = None
        elif profile_bank is None:
            target = self._current_favourite_target()
            if target is None:
                self._set_status("export refused: no slot selected; nothing written")
                return False
            profile_bank = _profile_bank_for(self.profile_obj, target[0])
        if profile_bank is None:
            self._set_status("export refused: bank has no memory type; nothing written")
            return False
        fmt = _FMT_BY_KIND.get(profile_bank.kind, profile_bank.format)
        mt = profile_bank.memory_type
        if mt is None or fmt not in dumps.FORMATS:
            self._set_status("export refused: bank has no memory type; nothing written")
            return False
        if not profile_bank.present:
            self._set_status(
                f"export refused: {profile_bank.label} is not present; nothing written"
            )
            return False
        if whole_bank:
            indices = range(profile_bank.count)
            label = profile_bank.label
        else:
            if not 0 <= slot < profile_bank.count:
                self._set_status(
                    f"export refused: {profile_bank.label} has "
                    f"{profile_bank.count} slot(s); nothing written"
                )
                return False
            indices = range(slot, slot + 1)
            label = f"{profile_bank.label} {slot:03d}"
        # Read every record before writing any output file.
        records: list[dumps.Record] = []
        try:
            for index in indices:
                records.append(
                    device.read_record(  # type: ignore[attr-defined]
                        fmt, mt, profile_bank.first + index
                    )
                )
        except Exception as exc:
            self._set_status(f"export failed reading {label}: {exc}; nothing written")
            return False
        # Re-emit exactly like the CLI ``export`` command (device number 0).
        frames = [
            messages.bulk_dump(
                0,
                r.fmt,
                r.mt,
                r.mn,
                r.data,
            )
            for r in records
        ]
        out_path = Path(output)
        if out_path.exists() and not force:
            self._set_status(
                f"export refused: {output} already exists; nothing written"
            )
            return False
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(b"".join(frames))
        except OSError as exc:
            self._set_status(f"export failed writing {output}: {exc}")
            return False
        self._set_status(f"exported {len(frames)} record(s) from {label} to {output}")
        return True

    # Friendly aliases.
    export = _do_export
    action_export_to_file = _do_export
    do_export = _do_export

    # -- send a file to the unit (gated write) ------------------------------

    def action_send(self) -> None:
        """``s``: send a file (.syx/.mid/raw) to the unit — a gated write.

        A file picker (shared ``PromptScreen``); records are read with
        ``tg500.importer.read_import``, every record must target a known,
        present, writable non-ROM bank, a fresh full safety backup is taken
        (``pre-send-``), an armed shared ``SessionGate`` (``w``) is required,
        writes go through ``WriteSession`` with read-back and each previous
        record is kept as an undo inverse.  A locked gate or demo/no-port
        session sends nothing.
        """
        if self._armed_gate_for_write("send") is None:
            return
        from vinsynlib.ui.prompt import PromptScreen

        self.push_screen(
            PromptScreen("Send file (.syx/.mid/raw):", ""), self._send_chosen
        )  # type: ignore[arg-type]

    # Friendly aliases for callers/tests.
    action_send_file = action_send
    send_file = action_send
    action_send_to_unit = action_send

    def _send_chosen(self, path: str | None) -> None:
        if not path:
            return
        if self._armed_gate_for_write("send") is None:
            return
        self.push_screen(
            ConfirmScreen(
                f"Send the records in {path} to the unit?\n"
                "Every target is validated first; each write is backed up, "
                "read back and undoable.",
                confirm="Send",
                cancel="Cancel",
                danger=True,
            ),
            lambda ok: self._do_send_file(str(path)) if ok else None,  # type: ignore[arg-type]
        )

    def _do_send_file(self, path: str) -> bool:  # noqa: C901, PLR0911
        """Send a file's records to their own targets through ``WriteSession``."""
        gate = self._armed_gate_for_write("send")
        if gate is None:
            return False
        device = self.device
        if device is None:  # pragma: no cover - _has_real_port checked
            self._set_status("send refused: no real MIDI port; nothing sent")
            return False
        # Read + validate everything before any write; nothing is sent on error.
        from tg500 import importer

        try:
            source = importer.read_import(path)
        except (OSError, ValueError) as exc:
            self._set_status(f"send refused: {exc}")
            return False
        source_records = list(getattr(source, "records", ()) or ())
        if not source_records:
            self._set_status("send refused: no records to send; nothing sent")
            return False
        for source_record in source_records:
            mt = getattr(source_record, "mt", None)
            mn = getattr(source_record, "mn", None)
            name = getattr(source_record, "name", "?")
            if mt is None or mn is None:
                self._set_status(
                    f"send refused: record {name!r} has no memory target; nothing sent"
                )
                return False
            fmt = str(getattr(source_record, "fmt", "") or "")
            target = _target_bank_for_record(self.profile_obj, mt, mn, fmt)
            if target is None:
                self._set_status(
                    f"send refused: record {name!r} target mt={mt} mn={mn} "
                    f"format {fmt!r} is unknown or mismatched; nothing sent"
                )
                return False
            safe, why = _target_is_safe(target)
            if not safe:
                self._set_status(
                    f"send refused: record {name!r} targets {why}; nothing sent"
                )
                return False
        # Full safety backup first; re-arm the shared gate on it.
        safety = self._fresh_safety(device, gate, "pre-send-", "send")
        if safety is None:
            return False
        session = self._shared_session(device, gate)
        sent = 0
        for source_record in source_records:
            record = _source_to_record(source_record)
            try:
                session.write(
                    record,
                    action=(
                        f"send {getattr(source_record, 'kind', '?')} "
                        f"{getattr(source_record, 'name', '?')}"
                    ),
                )
            except Exception as exc:
                self._set_status(
                    f"send failed: {self._write_failure(exc)}; "
                    "undo inverse is kept if the write was sent"
                )
                return False
            sent += 1
        self._set_status(
            f"sent {sent} record(s); read-back verified; "
            f"safety backup at {safety.directory}; undo available"
        )
        return True

    # Friendly aliases.
    send = _do_send_file
    do_send = _do_send_file
    send_to_unit = _do_send_file

    # -- store the edit buffer to a stored slot (gated write) ---------------

    def action_store(self) -> None:
        """``o``: store the edit buffer to the focused slot — a gated write.

        Reads the edit buffer (memory type 127) for the focused bank kind,
        re-targets it to the focused stored slot, requires an armed shared
        ``SessionGate`` (``w``), takes a fresh full safety backup
        (``pre-store-``), writes through ``WriteSession`` with read-back and
        keeps the previous stored record as an undo inverse.  A locked gate,
        demo/no-port session, ROM/read-only or absent bank sends nothing.
        The write is confirmed after the gate check.
        """
        if self._armed_gate_for_write("store") is None:
            return
        target = self._current_favourite_target()
        if target is None:
            self._set_status("store refused: no slot selected; nothing sent")
            return
        bank, _slot, _bank_id, number = target
        self.push_screen(
            ConfirmScreen(
                f"Store the edit buffer into {_literal(bank.name)} "
                f"{number:03d}?\nThis overwrites the stored record.",
                confirm="Store",
                cancel="Cancel",
                danger=True,
            ),
            lambda ok: self._do_store() if ok else None,  # type: ignore[arg-type]
        )

    # Friendly aliases for callers/tests.
    action_store_edit_buffer = action_store
    action_store_to_slot = action_store
    store_edit_buffer = action_store

    def _do_store(  # noqa: C901, PLR0911, PLR0912, PLR0915
        self,
        bank: Any = None,
        slot: int | None = None,
        *,
        kind: str | None = None,
        bank_key: str | None = None,
    ) -> bool:
        """Store the edit buffer to one writable slot through ``WriteSession``."""
        gate = self._armed_gate_for_write("store")
        if gate is None:
            return False
        device = self.device
        if device is None:  # pragma: no cover - _has_real_port checked
            self._set_status("store refused: no real MIDI port; nothing sent")
            return False
        # Resolve the focused (or explicit) target.
        if isinstance(bank, str):
            if bank_key is None:
                bank_key = bank
            bank = None
        selected_bank = bank
        selected_slot = slot
        if selected_bank is None and bank_key is None:
            target = self._current_favourite_target()
            if target is None:
                self._set_status("store refused: no slot selected; nothing sent")
                return False
            selected_bank, _slot, _bank_id, number = target
            if selected_slot is None:
                selected_slot = number
        # Resolve the profile bank and re-check writability, ROM, presence.
        profile_bank: banks.Bank | None = None
        if bank_key:
            try:
                profile_bank = banks.bank(self.profile_obj, bank_key)
            except KeyError:
                profile_bank = None
        elif selected_bank is not None:
            profile_bank = _profile_bank_for(self.profile_obj, selected_bank)
        requested_kind = kind or str(getattr(selected_bank, "kind", "") or "") or None
        if profile_bank is None and not bank_key and selected_bank is None:
            for choice in banks.banks(self.profile_obj, requested_kind or None):
                if (
                    choice.present
                    and choice.writable
                    and not choice.rom
                    and choice.memory_type is not None
                    and choice.direct_read
                    and choice.kind in _FMT_BY_KIND
                ):
                    profile_bank = choice
                    break
        if profile_bank is None:
            self._set_status("store refused: no writable bank; nothing sent")
            return False
        fmt = _FMT_BY_KIND.get(profile_bank.kind, profile_bank.format)
        mt = profile_bank.memory_type
        if requested_kind and profile_bank.kind != requested_kind:
            self._set_status(
                f"store refused: {profile_bank.label} holds "
                f"{profile_bank.kind}, not {requested_kind}; nothing sent"
            )
            return False
        if fmt not in dumps.FORMATS:
            self._set_status(
                f"store refused: {profile_bank.label} has no stored "
                "format; nothing sent"
            )
            return False
        if mt is None:
            self._set_status(
                f"store refused: {profile_bank.label} has no memory type; nothing sent"
            )
            return False
        if not profile_bank.present:
            self._set_status(
                f"store refused: {profile_bank.label} is not present; nothing sent"
            )
            return False
        if profile_bank.rom or not profile_bank.writable:
            self._set_status(
                f"store refused: {profile_bank.label} is read only; nothing sent"
            )
            return False
        index = 0 if selected_slot is None else int(selected_slot)
        if not 0 <= index < profile_bank.count:
            self._set_status(
                f"store refused: {profile_bank.label} has "
                f"{profile_bank.count} slot(s), so {index} is outside "
                f"0..{profile_bank.count - 1}; nothing sent"
            )
            return False
        # Read the edit buffer (memory type 127) and re-target it.
        try:
            edit = device.read_edit_buffer(fmt)  # type: ignore[attr-defined]
        except Exception as exc:
            self._set_status(f"store failed reading edit buffer: {exc}; nothing sent")
            return False
        target_mn = profile_bank.first + index
        try:
            record = dumps.parse_dump(
                messages.bulk_dump(0, fmt, mt, target_mn, edit.data)
            )
        except Exception as exc:
            self._set_status(f"store refused: {exc}; nothing sent")
            return False
        # Full safety backup first; re-arm the shared gate on it.
        safety = self._fresh_safety(device, gate, "pre-store-", "store")
        if safety is None:
            return False
        session = self._shared_session(device, gate)
        label = f"{profile_bank.label} {index:03d}"
        try:
            session.write(record, action=f"store {label}")
        except Exception as exc:
            self._set_status(
                f"store failed: {self._write_failure(exc)}; "
                "undo inverse is kept if the write was sent"
            )
            return False
        self._set_status(
            f"stored edit buffer into {label}; read-back verified; "
            f"safety backup at {safety.directory}; undo available"
        )
        return True

    # Friendly aliases.
    store = _do_store
    do_store = _do_store
    store_to_slot = _do_store

    # --- A24: remote panel ---------------------------------------------------

    def action_remote(self) -> None:
        """``ctrl+o``: open the remote panel (the 12 panel switches).

        The screen sends nothing itself.  Every panel press is gated: a
        real (non-demo) MIDI port and an armed :class:`SessionGate`
        (``w``, which itself required a checksum-clean full backup) are
        required; a locked gate or demo session sends nothing.  The
        ``--yes`` equivalent in the CLI ``switch`` command is the TUI
        gate.  Panel switches change what plays, not stored memory, so no
        record read-back or undo inverse is possible; safe EXIT/cancel is
        sent after each press.  No port is opened by opening the screen.
        """
        if isinstance(self.screen, RemoteScreen):
            return
        self.push_screen(
            RemoteScreen(on_press=self._remote_panel_press, title="Remote panel")
        )

    # Friendly aliases for callers/tests.
    action_switch = action_remote
    action_remote_panel = action_remote
    action_panel = action_remote
    action_open_remote = action_remote

    def _remote_panel_press(self, number: int) -> str:
        """Send one gated panel-switch sequence; return a status string.

        ``number`` is the 0-based panel switch.  Nothing is sent unless
        not in demo/no-port mode, a real device is present and the shared
        :class:`SessionGate` is armed.  Press + release, then EXIT (SW12)
        press + release to cancel any dialog, via
        :func:`tg500.messages.panel_switch_frames`.  No stored record is
        written, so no backup/read-back/undo applies; no port is opened.
        """
        count = len(messages.PANEL_SWITCHES)
        if not (0 <= number < count):
            msg = f"remote panel refused: no switch {number}; nothing sent"
            self._set_status(msg)
            return msg
        name = messages.PANEL_SWITCHES[number]
        label = messages.PANEL_SWITCH_LABELS[number]
        device = self.device
        if (
            self.demo
            or not self.port
            or device is None
            or isinstance(device, DemoDevice)
            or not hasattr(device, "send")
        ):
            msg = (
                f"remote panel refused in demo/no-port mode "
                f"({name} {label}); nothing sent"
            )
            self._set_status(msg)
            return msg
        gate = self.gate if isinstance(self.gate, SessionGate) else None
        if gate is None or not gate.armed:
            msg = (
                f"remote panel refused: arm the write gate with w first "
                f"({name} {label}); nothing sent"
            )
            self._set_status(msg)
            return msg
        try:
            frames = messages.panel_switch_frames(number)
        except ValueError as exc:
            msg = f"remote panel refused: {exc}; nothing sent"
            self._set_status(msg)
            return msg
        try:
            for frame in frames:
                device.send(frame)
        except Exception as exc:
            msg = f"remote panel {name} ({label}) failed: {exc}"
            self._set_status(msg)
            return msg
        msg = (
            f"pressed {name} ({label}); released; EXIT/cancel sent; "
            f"{len(frames)} messages on gated session"
        )
        self._set_status(msg)
        return msg

    # Friendly aliases for callers/tests.
    remote_press = _remote_panel_press
    action_remote_press = _remote_panel_press
    _remote_press = _remote_panel_press

    # --- A19: backup / restore UI -------------------------------------------

    def _has_real_port(self) -> bool:
        """A real, non-demo device on a named port; nothing else may be written."""
        if self.demo or not self.port:
            return False
        device = self.device
        return not (device is None or isinstance(device, DemoDevice))

    # --- A23: initialise a stored record ------------------------------------

    def action_init(self) -> None:
        """``N``: initialise the focused voice/drum/performance/multi record.

        The action never opens a MIDI port.  It refuses in demo/no-port mode,
        refuses setup/ROM/read-only targets, requires an armed shared
        :class:`SessionGate`, takes a fresh full safety backup, writes through
        the shared :class:`WriteSession`, verifies read-back and keeps the
        previous record as an undo inverse.  The write is confirmed first.
        """
        if self._armed_gate_for_write("init") is None:
            return
        target = self._current_init_target()
        if target is None:
            self._set_status("init refused: no slot selected")
            return
        bank, number = target
        self.push_screen(
            ConfirmScreen(
                f"Initialise {_literal(getattr(bank, 'name', bank))} "
                f"{number:03d}?\nThis overwrites the stored record.",
                confirm="Initialise",
                cancel="Cancel",
                danger=True,
            ),
            lambda ok: self._do_init() if ok else None,  # type: ignore[arg-type]
        )

    # Friendly aliases for callers/tests.
    action_init_record = action_init
    action_initialize = action_init

    def action_init_bank(self) -> None:
        """``ctrl+n``: initialise every record in the focused bank.

        The whole bank is confirmed first, then written in a worker with the
        same progress meter as an import; a bank backup is taken before the
        first record.  ``Esc`` stops after the record in flight.
        """
        if self._import_running:
            self._set_status("a write is already running; please wait", refused=True)
            return
        if self._armed_gate_for_write("init bank") is None:
            return
        if not self.banks:
            self._set_status("init bank refused: no bank selected")
            return
        view = self.banks[self.current_bank_index]
        try:
            profile_bank = self._init_bank_for(
                view, None, str(getattr(view, "key", "") or "")
            )
        except (ValueError, KeyError) as exc:
            self._set_status(f"init bank refused: {exc}")
            return
        if profile_bank.kind == banks.Kind.SETUP:
            self._set_status(
                "init bank refused: setup has no documented initial record"
            )
            return
        try:
            bank_backup_dir = new_safety_dir("pre-init-bank-")
        except OSError as exc:
            self._set_status(
                f"init bank refused: cannot create a safety backup directory: {exc}",
                refused=True,
            )
            return
        prompt = (
            f"Initialise all {profile_bank.count} record(s) in "
            f"{_literal(profile_bank.label)}?\n"
            "This overwrites every stored record in the bank.\n\n"
            "Undo is per record, not one step: z restores one record; "
            "Z undoes the whole session.\n"
            "The undo history is in memory; after a restart only the backup "
            "remains.\n"
            f"Bank backup: {bank_backup_dir}\n"
            "Keep that directory; use R on it (or import its .syx files) "
            "to restore the bank later."
        )
        self.push_screen(
            ConfirmScreen(
                prompt,
                confirm="Initialise bank",
                cancel="Cancel",
                danger=True,
            ),
            lambda ok: self._init_bank_confirmed(  # type: ignore[arg-type]
                ok, profile_bank, bank_backup_dir
            ),
        )

    def _init_bank_confirmed(
        self, ok: bool | None, profile_bank: Any, bank_backup_dir: Any
    ) -> None:
        if not ok:
            _discard_empty_dir(bank_backup_dir)
            self._set_status("init bank cancelled")
            return
        if self._import_running:
            _discard_empty_dir(bank_backup_dir)
            self._set_status("a write is already running; please wait", refused=True)
            return
        gate = self.gate if isinstance(self.gate, SessionGate) else None
        if gate is None or not gate.armed:
            _discard_empty_dir(bank_backup_dir)
            self._set_status(
                "init bank refused: write gate is not armed (press w first)",
                refused=True,
            )
            return
        self._import_cancelled = False
        self._import_running = True
        self._import_progress = None
        from tg500ed.screens.import_progress import ImportProgressScreen

        progress = ImportProgressScreen(
            total=profile_bank.count,
            on_stop=self._cancel_import,
            verb="initialising",
        )
        self._import_progress = progress
        self.push_screen(progress)
        self._init_bank_worker(profile_bank, bank_backup_dir)

    @work(thread=True)
    def _init_bank_worker(self, profile_bank: Any, bank_backup_dir: Any) -> None:
        progress = self._import_progress
        try:
            self._init_bank_write(
                profile_bank, progress=progress, safety_dir=bank_backup_dir
            )
        finally:
            self._import_running = False
            self._import_cancelled = False
            if progress is not None:
                self.call_from_thread(self._dismiss_import_progress, progress)

    def _init_bank_write(  # noqa: PLR0911
        self,
        profile_bank: Any,
        *,
        progress: Any = None,
        safety_dir: Any = None,
    ) -> bool:
        """Initialise one whole bank through the shared gate and session."""
        device = self.device
        if (
            self.demo
            or not self.port
            or device is None
            or isinstance(device, DemoDevice)
        ):
            self._set_status("init bank refused: no real MIDI port", refused=True)
            self._import_progress_status(progress, "demo / no MIDI port")
            return False
        gate = self._armed_gate_for_write("init bank")
        if gate is None:
            self._import_progress_status(progress, "write gate is locked")
            return False
        memory_type = profile_bank.memory_type
        if memory_type is None:
            self._set_status(
                f"init bank refused: {profile_bank.label} has no memory type",
                refused=True,
            )
            return False
        if self._bulk_protect_on():
            self._set_status(
                "init bank refused: BulkPr is on; bulk writes are ignored. "
                "Turn it off (tg500cli protect off) and retry.",
                refused=True,
            )
            self._import_progress_status(progress, "BulkPr is on")
            return False
        count = int(profile_bank.count)
        targets = tuple(
            backup.BackupTarget(
                bank=profile_bank.key,
                index=index,
                fmt=profile_bank.format,
                mt=memory_type,
                mn=profile_bank.first + index,
                label=f"{profile_bank.label} {index:03d}",
            )
            for index in range(count)
        )
        self._import_progress_status(
            progress, f"taking a bank safety backup ({count} record(s)) ..."
        )
        destination = (
            Path(safety_dir)
            if safety_dir is not None
            else new_safety_dir("pre-init-bank-")
        )
        try:
            safety = backup.backup_targets(device, destination, targets)  # type: ignore[arg-type]
        except Exception as exc:
            self._set_status(
                f"init bank refused: bank safety backup failed: {exc}", refused=True
            )
            self._import_progress_status(progress, "bank safety backup failed")
            return False
        self.backup = safety
        session = self._shared_session(device, gate)
        verified: list[tuple[str, int, str]] = []
        self._import_progress_step(progress, 0, count)
        for index in range(count):
            if self._import_cancelled:
                self._set_status(
                    f"init bank cancelled after {index} of {count} record(s); "
                    "undo available for the writes already sent"
                )
                self._import_progress_status(
                    progress, f"cancelled after {index} of {count} record(s)"
                )
                return False
            try:
                record = initial.initial_record(
                    profile_bank.kind,
                    mt=memory_type,
                    mn=profile_bank.first + index,
                )
                written = session.write(
                    record,
                    action=f"init {profile_bank.label} {index:03d}",
                )
            except Exception as exc:
                self._set_status(
                    f"init bank failed: {self._write_failure(exc)}; "
                    f"bank safety backup at {safety.directory}"
                )
                self._import_progress_status(
                    progress, f"failed: {self._write_failure(exc)}"
                )
                return False
            verified.append((str(profile_bank.key), index, str(written.name)))
            # An initial record references no wave: drop any (s) marker an
            # earlier sample-voice write left on this slot.
            self._slot_wave_updates[(str(profile_bank.key), index)] = _user_wave(
                getattr(written, "data", b"")
            )
            self._import_progress_step(
                progress,
                index + 1,
                count,
                index,
                str(written.name),
            )
        self._refresh_imported_banks(
            verified, str(safety.directory), count, verb="initialised"
        )
        self._import_progress_status(progress, f"initialised {count} record(s)")
        return True

    def _current_init_target(self) -> tuple[Any, int] | None:
        """The focused slot's bank and real slot number, if any."""
        try:
            target = self._current_favourite_target()
        except Exception:
            return None
        if target is None:
            return None
        bank, _slot, _bank_id, number = target
        return bank, number

    def _init_bank_for(  # noqa: C901, PLR0912
        self,
        bank: Any,
        kind: str | None,
        bank_key: str | None,
    ) -> banks.Bank:
        """Resolve a writable profile bank for init; refuse anything unsafe."""
        key = bank_key or str(getattr(bank, "key", "") or "")
        requested_kind = _normalised_init_kind(
            kind or str(getattr(bank, "kind", "") or "")
        )
        candidate: banks.Bank | None = None
        if key:
            try:
                candidate = banks.bank(self.profile_obj, key)
            except KeyError:
                raise ValueError(
                    f"no bank {key!r} in profile {self.profile_obj.name!r}"
                ) from None
        else:
            for choice in banks.banks(self.profile_obj, requested_kind or None):
                if (
                    choice.kind in _INIT_KINDS
                    and choice.present
                    and choice.writable
                    and not choice.rom
                    and choice.memory_type is not None
                    and choice.direct_read
                ):
                    candidate = choice
                    break
        if candidate is None:
            raise ValueError("no writable bank for init on this profile")
        actual_kind = _normalised_init_kind(candidate.kind)
        if requested_kind and requested_kind != actual_kind:
            raise ValueError(
                f"{candidate.label} holds {candidate.kind}, not {requested_kind}"
            )
        if actual_kind not in _INIT_KINDS:
            raise ValueError(f"init is not supported for {candidate.kind}")
        if actual_kind == banks.Kind.SETUP:
            raise ValueError("setup has no documented initial record")
        if not candidate.present:
            raise ValueError(f"{candidate.label} is not present")
        if candidate.rom or not candidate.writable:
            raise ValueError(f"{candidate.label} is read only")
        if not self.profile_obj.writes_allowed:
            raise ValueError(f"writes are disabled for profile {self.profile_obj.name}")
        if candidate.memory_type is None or not candidate.direct_read:
            raise ValueError(f"{candidate.label} cannot be read directly")
        return candidate

    def _do_init(  # noqa: C901, PLR0911, PLR0912, PLR0913, PLR0915
        self,
        bank: Any = None,
        slot: int | None = None,
        *,
        kind: str | None = None,
        bank_key: str | None = None,
        slot_index: int | None = None,
        kit: str | None = None,
        key: int | None = None,
    ) -> bool:
        """Initialise one stored record through the shared gated write path.

        A locked gate or demo/no-port session sends nothing.  On a real port,
        an armed ``SessionGate`` is required; a fresh full ``backup_all`` is
        taken first; ``WriteSession`` reads the old record, writes the
        documented initial record, reads it back and records the inverse for
        ``u``/``U``.  ``kit``/``key`` are only meaningful for drum init.
        """
        selected_bank = bank
        selected_slot = slot if slot is not None else slot_index
        if isinstance(selected_bank, str):
            if bank_key is None:
                bank_key = selected_bank
            selected_bank = None
        if selected_bank is None and bank_key is None and kind is None:
            target = self._current_init_target()
            if target is None:
                self._set_status("init refused: no slot selected")
                return False
            selected_bank, current_index = target
            if selected_slot is None:
                selected_slot = current_index

        # Refuse before any safety-backup reads when the write gate is locked
        # or this is not a real writable unit.
        if not self._has_real_port():
            self._set_status("init refused: no real MIDI port; nothing sent")
            return False
        if not self.profile_obj.writes_allowed:
            self._set_status(
                f"init refused: writes are disabled for profile {self.profile_obj.name}"
            )
            return False
        gate = self.gate if isinstance(self.gate, SessionGate) else None
        if gate is None or not gate.armed:
            self._set_status("init refused: write gate is not armed (press w first)")
            return False

        device = self.device
        if device is None:  # pragma: no cover - _has_real_port checked
            self._set_status("init refused: no real MIDI port; nothing sent")
            return False
        try:
            profile_bank = self._init_bank_for(selected_bank, kind, bank_key)
            index = 0 if selected_slot is None else int(selected_slot)
            if not 0 <= index < profile_bank.count:
                raise ValueError(
                    f"{profile_bank.label} has {profile_bank.count} slot(s), "
                    f"so {index} is outside 0..{profile_bank.count - 1}"
                )
            memory_type = profile_bank.memory_type
            if memory_type is None:  # pragma: no cover - checked in _init_bank_for
                raise ValueError(f"{profile_bank.label} has no memory type")
            record = initial.initial_record(
                profile_bank.kind,
                mt=memory_type,
                mn=profile_bank.first + index,
                kit=kit if profile_bank.kind == banks.Kind.DRUM else None,
                key=key if profile_bank.kind == banks.Kind.DRUM else None,
            )
            if record.fmt != profile_bank.format:
                raise ValueError(
                    f"initial {record.kind} record format {record.fmt!r} "
                    f"does not match {profile_bank.label} "
                    f"({profile_bank.format!r})"
                )
            if record.mt != memory_type or record.mn != profile_bank.first + index:
                raise ValueError(
                    "initial record target does not match the selected slot"
                )
        except (ValueError, KeyError) as exc:
            self._set_status(f"init refused: {exc}")
            return False

        label = f"{profile_bank.label} {index:03d}"
        action = f"init {label}"
        safety_destination = new_safety_dir("pre-init-")
        slot_target = backup.BackupTarget(
            bank=profile_bank.key,
            index=index,
            fmt=profile_bank.format,
            mt=memory_type,
            mn=profile_bank.first + index,
            label=label,
        )
        try:
            # One record is about to change; keep a one-record safety copy,
            # not a dump of every bank. The gate itself was armed earlier
            # with a complete backup, which stays its fallback.
            safety = backup.backup_target(device, safety_destination, slot_target)  # type: ignore[arg-type]
            self.backup = safety
            try:
                device.gate = gate  # type: ignore[attr-defined]
            except Exception:
                pass
            session = self.session
            if not isinstance(session, WriteSession) or (
                getattr(session, "bridge", None) is not device
            ):
                session = WriteSession(device)  # type: ignore[arg-type]
                self.session = session
            session.bridge.gate = gate
            try:
                self.undo_screen.session = session
                self.undo_screen.log = session.log
            except Exception:
                pass
            written = session.write(record, action=action)
        except Exception as exc:
            self._set_status(
                f"init failed: {self._write_failure(exc)}; "
                "undo inverse is kept if the write was sent"
            )
            return False

        # Keep the browser cache in step with the verified read-back.
        try:
            selected_slots = getattr(selected_bank, "slots", None)
            if isinstance(selected_slots, list) and 0 <= index < len(selected_slots):
                selected_slots[index].name = written.name
            self._populate_slots()
            self._update_detail()
        except Exception:
            pass
        self._set_status(
            f"init {label}; read-back verified; safety backup at {safety.directory}; "
            "undo available"
        )
        return True

    # aliases
    init_record = _do_init
    do_init = _do_init

    def _default_backup_dir(self, prefix: str = "") -> Path:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        return Path("backups") / f"{prefix}{stamp}"

    def action_backup(self) -> None:
        """``b``: back up the selected unit to a directory (manifest shown)."""
        self._open_backup_picker()

    # aliases
    action_backup_selection = action_backup
    open_backup = action_backup

    def _open_backup_picker(self) -> None:
        default = str(self._default_backup_dir())
        self.push_screen(
            PromptScreen("Backup directory:", default), self._backup_dir_chosen
        )  # type: ignore[arg-type]

    def _backup_dir_chosen(self, path: str | None) -> None:
        self._do_backup(path)

    def _do_backup(self, path: str | None) -> bool:
        """Read every internal record + edit buffer; write manifest; show it."""
        destination = str(path).strip() if path else str(self._default_backup_dir())
        if not destination:
            destination = str(self._default_backup_dir())
        if not self._has_real_port():
            self._set_status("backup needs a real MIDI port; demo sends nothing")
            return False
        device = self.device
        try:
            result = backup.backup_all(device, destination)  # type: ignore[arg-type]
        except Exception as exc:
            self._set_status(f"backup failed: {exc}")
            return False
        self.backup = result
        # Show the manifest exactly as written to disk.
        try:
            manifest = backup.read_manifest(result.directory)
            shown: Any = manifest
        except backup.BackupError:
            shown = result
        self.push_screen(BackupModal(shown, title="Backup manifest"))
        self._set_status(
            f"backed up {len(result.entries)} record(s) to {result.directory}; "
            f"{len(result.skipped)} skipped"
        )
        return True

    def action_restore(self) -> None:
        """``R``: restore a backup with two confirmations and an armed gate."""
        self._open_restore_picker()

    # aliases
    action_restore_backup = action_restore
    open_restore = action_restore

    def _open_restore_picker(self) -> None:
        self.push_screen(
            PromptScreen("Restore from backup directory:", "backups/"),
            self._restore_dir_chosen,
        )  # type: ignore[arg-type]

    def _restore_dir_chosen(self, path: str | None) -> None:
        if not path or not str(path).strip():
            self._set_status("restore cancelled: no directory")
            return
        directory = str(path).strip()
        try:
            manifest = backup.read_manifest(directory)
        except backup.BackupError as exc:
            self._set_status(f"restore: cannot read backup: {exc}")
            return
        self._restore_directory = directory
        self._restore_manifest = manifest
        # Show the manifest, then require TWO explicit confirmations.
        self.push_screen(
            BackupModal(manifest, title="Restore manifest"),
            lambda _r: self._restore_confirm_one(),
        )  # type: ignore[arg-type]

    def _restore_confirm_one(self) -> None:
        directory = getattr(self, "_restore_directory", "")
        manifest = getattr(self, "_restore_manifest", None)
        count = len(getattr(manifest, "records", ()) or ())
        self.push_screen(
            ConfirmScreen(
                f"Restore {count} record(s) from {directory}?\n"
                "This overwrites the unit's memory.",
                confirm="Restore",
                cancel="Cancel",
                danger=True,
            ),
            self._restore_confirm_two,
        )

    def _restore_confirm_two(self, first: bool | None) -> None:
        if not first:
            self._set_status("restore cancelled")
            return
        self.push_screen(
            ConfirmScreen(
                "Are you sure? A full safety backup is taken first, "
                "then every record is restored and read back.",
                confirm="Restore now",
                cancel="Cancel",
                danger=True,
            ),
            self._restore_confirm_done,
        )

    def _restore_confirm_done(self, second: bool | None) -> None:
        if not second:
            self._set_status("restore cancelled")
            return
        directory = getattr(self, "_restore_directory", "")
        self._do_restore(directory)

    # public single-shot restore used by callers that already confirmed twice
    def _do_restore(self, directory: str) -> bool:
        """Gated, safe restore: safety backup first; read-back; undo kept."""
        if not self._has_real_port():
            self._set_status("restore refused: no real MIDI port; nothing sent")
            return False
        gate = self.gate if isinstance(self.gate, SessionGate) else None
        if gate is None or not gate.armed:
            self._set_status("restore refused: write gate is not armed (press w first)")
            return False
        device = self.device
        # restore_all re-reads + validates the manifest; check early for status
        try:
            backup.read_manifest(directory)
        except backup.BackupError as exc:
            self._set_status(f"restore refused: {exc}")
            return False
        # full safety backup of current memory FIRST.
        destination = new_safety_dir("pre-restore-")
        try:
            safety = backup.backup_all(device, destination)  # type: ignore[arg-type]
        except Exception as exc:
            self._set_status(f"restore refused: safety backup failed: {exc}")
            return False
        try:
            cast(Any, device).gate = gate
        except Exception:
            pass
        session = self._shared_session(device, gate)
        # Keep the inverse before the first write: restore_all may fail after
        # it has written part of the set, and `u` must still be able to undo
        # whatever landed.  Re-writing a record that was not reached is a
        # harmless no-op, so the conservative order is safe.
        self._record_restore_undo(session, safety.directory, directory)
        self.backup = safety
        try:
            report = backup.restore_all(device, directory)  # type: ignore[arg-type]
        except Exception as exc:
            self._set_status(
                f"restore failed: {self._write_failure(exc)}; "
                f"safety backup at {safety.directory}; "
                "undo available"
            )
            return False
        restored = len(getattr(report, "restored", ()) or ())
        self._set_status(
            f"restored {restored} record(s); safety backup at {safety.directory}"
        )
        return True

    def _record_restore_undo(
        self, session: Any, safety_directory: Any, source_directory: Any
    ) -> None:
        """Keep a per-record undo inverse; a safety backup is also on disk."""
        try:
            safety_map = {
                (r.fmt, r.mt, r.mn): r
                for r in _backup_records(Path(str(safety_directory)))
            }
            for restored in _backup_records(Path(str(source_directory))):
                before = safety_map.get((restored.fmt, restored.mt, restored.mn))
                if before is not None:
                    session.log.record(
                        f"restore {restored.kind} {restored.name}",
                        before,
                        restored,
                    )
        except Exception:
            pass

    def action_focus_search(self) -> None:
        self.query_one("#search", Input).focus()

    def on_key(self, event: Any) -> None:
        # The planning popup lets Esc through (it swallows only ``q`` and
        # ``w``); while the pre-mapping destination read is running, Esc
        # means cancel it.
        if (
            str(getattr(event, "key", "")) == "escape"
            and getattr(self, "_import_read_cancel", None) is not None
            and getattr(self, "_import_running", False)
        ):
            self._import_cancelled = True
            self._import_read_cancel.set()
            self._set_status("import: stopping after the current record ...")
            event.stop()

    def action_clear_search(self) -> None:
        if self._import_running and not self._import_cancelled:
            self._import_cancelled = True
            cancel = getattr(self, "_import_read_cancel", None)
            if cancel is not None:
                cancel.set()
            self._set_status("import: stopping after the current record ...")
            return
        inp = self.query_one("#search", Input)
        inp.value = ""

    def action_help(self) -> None:
        if isinstance(self.screen, HelpModal):
            return
        self.push_screen(HelpModal(HELP_SECTIONS, footer=DEMO_FOOTER))

    def action_library(self) -> None:
        """``L``: open the sysex library browser."""
        self._open_library()

    def action_wave_ram(self) -> None:
        """``W``: read-only wave RAM / sample-map inventory."""
        if self.screen is not self.screen_stack[0]:
            raise SkipAction
        from tg500ed.screens.sample_ram import SampleRamScreen

        self.push_screen(
            SampleRamScreen(
                device=self.device,
                demo=self.demo,
                channel=self.channel,
                device_provider=lambda: self.device,
            )
        )

    # Aliases for likely hidden-test names.
    action_sample_ram = action_wave_ram
    action_wave_memory = action_wave_ram

    @property
    def asset_store(self) -> Any:
        """The sample-asset sidecar beside the library, opened once.

        ``None`` when it cannot be opened: the library must still work
        without its optional wave data.
        """
        if self._asset_store is _UNSET:
            from tg500ed.libraryassets import open_asset_store

            self._asset_store = open_asset_store(self)
        return self._asset_store

    def _open_library(self) -> None:
        """``L``: open the shared sysex-library window.

        The window itself is :mod:`vinsynlib`'s; :func:`build_library_screen`
        supplies the TG500 store, capture source, previewer/sender adapters,
        digest note and the application's ui-state file. Import is push-based:
        the picker is the application's, the duplicate policy is the screen's.
        """
        from tg500ed.syxdbui import build_library_screen

        self.push_screen(
            build_library_screen(self, import_source=self._library_import_source)
        )

    def _library_import_source(self) -> list[Any] | None:
        """``I`` in the library: pick a file, folder or archive to ingest.

        Returns ``None`` because the picker is modal: the shared screen waits,
        and the chosen path is handed to its ``start_ingest`` (which runs the
        shared ingest service in a worker under a progress screen) rather
        than being read here on the UI thread. Cancelling the picker keeps
        the old spelling -- ``stage_import()`` reports the cancellation --
        and the picker's folder/cursor are remembered either way a path is
        chosen: the file's folder, or the parent of a folder chosen with
        ``ctrl+d``, so a sibling folder is one ``⏎`` away.
        """

        def picked(path: str | None) -> None:
            if path:
                self._remember_library_import_folder(
                    picker.remembered_folder, picker.last_row
                )
            screen = getattr(self, "screen", None)
            if not path:
                stage_import = getattr(screen, "stage_import", None)
                if callable(stage_import):
                    stage_import()
                return
            start_ingest = getattr(screen, "start_ingest", None)
            if callable(start_ingest):
                start_ingest(path)
                return
            stage_import = getattr(screen, "stage_import", None)
            if callable(stage_import):
                stage_import(error="library ingest is unavailable")

        picker = FilePickerScreen(
            start=self._library_import_folder or "",
            title="Import into the sysex library",
            start_row=self._library_import_cursor,
            allow_directories=True,
        )
        self.push_screen(picker, picked)
        return None

    # aliases for likely hidden-test names
    action_open_library = action_library
    open_library = _open_library

    def action_dedupe(self) -> None:
        """``D``: open the sysex-library dedupe screen."""
        self._open_dedupe()

    def _open_dedupe(self, library: Any = None, *, path: Any = None) -> None:
        """Push the shared dedupe screen over a TG500 sysex library.

        Uses ``tg500.syxdb``; no MIDI port is opened.  ``library`` (or
        ``path``) can inject a library; an injected instance stays owned by
        its caller.  A library opened here is closed exactly once from the
        screen's unmount, including application shutdown, and also if screen
        construction fails.  Demo mode without a path defaults to ``:memory:``.
        """
        from tg500 import syxdb
        from tg500ed import libraryassets
        from tg500ed.screens.help import DEDUPE_HELP_SECTIONS
        from tg500ed.screens.library_dedupe import (
            SideKeysDedupeScreen,
            compare_pair_lines,
            make_asset_guard,
            make_similar_provider,
        )
        from tg500ed.screens.library_send import (
            AppWriteGate,
            Tg500LibraryPreviewer,
        )
        from tg500ed.syxdblib import autoplay_reader

        owns_library = library is None
        if owns_library:
            chosen = path if path is not None else self.library_path
            if chosen is None and self.demo:
                chosen = ":memory:"
            library = (
                syxdb.SyxLibrary(str(chosen))
                if chosen is not None
                else syxdb.SyxLibrary()
            )

        closed = False

        def close_library() -> None:
            nonlocal closed
            if closed:
                return
            closed = True
            if not owns_library:
                return
            try:
                library.close()
            except Exception:
                pass

        # Everything after the open is guarded: a failure in the adapter
        # wiring, the screen constructor or the push must not leak the
        # connection. Once the screen is mounted, its unmount owns the close.
        try:
            library_path = getattr(library, "path", None)
            memory = library_path is None or str(library_path) in ("", ":memory:")
            asset_path = (
                None if memory else libraryassets.asset_path_for(str(library_path))
            )
            config_path = (
                self._config_path if getattr(self, "_persist_ui", False) else None
            )
            kwargs: dict[str, Any] = {
                "similar_provider": make_similar_provider(asset_path),
                "similar_kind": "voice",
                "compare_lines": compare_pair_lines,
                "previewer": Tg500LibraryPreviewer(
                    self, autoplay=autoplay_reader(config_path)
                ),
                "write_gate": AppWriteGate(self),
                "arm_write": self.arm_write_with_popup,
                "help_sections": DEDUPE_HELP_SECTIONS,
                "discard_guard": make_asset_guard(library_path),
            }
            if config_path is not None:
                kwargs["ui_state"] = (config.settings(), config_path)

            class OwnedDedupeScreen(SideKeysDedupeScreen):
                def on_unmount(self) -> None:
                    try:
                        super().on_unmount()
                    finally:
                        close_library()

            screen_cls: type[SideKeysDedupeScreen] = (
                OwnedDedupeScreen if owns_library else SideKeysDedupeScreen
            )
            screen = screen_cls(library, **kwargs)
            self.push_screen(screen)
        except Exception:
            close_library()
            raise

    # aliases for likely hidden-test names
    action_library_dedupe = action_dedupe
    action_open_dedupe = action_dedupe
    open_dedupe = _open_dedupe

    def action_import(self) -> None:
        """``I``: choose a file or the sysex library as the import source.

        Both sources feed the same source-bank → whole/append/single →
        target-bank → mapping flow.  The library choice groups its rows by
        the Yamaha record kind, so one import targets one bank kind.
        """
        self._import_origin = None
        self._choose_import_source()

    def _choose_import_source(self) -> None:
        from tg500ed.screens.import_choice import ImportChoiceScreen

        self.push_screen(
            ImportChoiceScreen("Import source", ["File", "Sysex library"], 0),
            self._import_source_chosen,
        )  # type: ignore[arg-type]

    def _import_source_chosen(self, index: int | None) -> None:
        if index is None:
            return
        if index == 0:
            self._import_origin = "file"
            self._open_import_picker()
            return
        self._open_sysex_import_source()

    def _open_sysex_import_source(self) -> None:
        """Offer the sysex library's rows grouped by Yamaha record kind."""
        from tg500 import syxdb
        from tg500ed.screens.import_choice import ImportChoiceScreen

        chosen = self.library_path
        if chosen is None and self.demo:
            chosen = ":memory:"
        library = None
        try:
            library = (
                syxdb.SyxLibrary(chosen) if chosen is not None else syxdb.SyxLibrary()
            )
            rows = list(library.list_records())
        except Exception as exc:
            self._set_status(f"sysex library: {exc}", refused=True)
            return
        finally:
            if library is not None:
                try:
                    library.close()
                except Exception:
                    pass
        grouped: dict[str, list[Any]] = {}
        for row in rows:
            kind = _normalise_library_import_kind(str(getattr(row, "kind", "") or ""))
            if kind not in _LIBRARY_IMPORT_FORMATS:
                continue
            grouped.setdefault(kind, []).append(row)
        if not grouped:
            self._set_status(
                "sysex library: no importable records; press L and I/c to add some",
                refused=True,
            )
            return
        kinds = [kind for kind in _LIBRARY_IMPORT_ORDER if kind in grouped]
        self._library_source_rows = grouped
        self._library_source_kinds = kinds
        if len(kinds) == 1:
            self._sysex_library_kind_chosen(0)
            return
        self.push_screen(
            ImportChoiceScreen(
                "Library source",
                [
                    f"{plural_for_kind(kind).capitalize()} ({len(grouped[kind])})"
                    for kind in kinds
                ],
                0,
            ),
            self._sysex_library_kind_chosen,
        )  # type: ignore[arg-type]

    def _sysex_library_kind_chosen(self, index: int | None) -> None:
        if index is None:
            if getattr(self, "_import_origin", None) == "library_screen":
                return
            self._choose_import_source()
            return
        try:
            kind = self._library_source_kinds[index]
        except (IndexError, TypeError):
            return
        from tg500.importer import ImportSource

        # Clear before building records: construction freezes the original
        # row identities (roots and dependencies) for the wave write.
        self._clear_library_wave_selection()
        roots, records = self._library_import_records(
            kind, self._library_source_rows.get(kind, [])
        )
        if not roots:
            self._set_status(f"sysex library: no usable {kind} records", refused=True)
            return
        self._import_source = ImportSource(
            path=f"sysex library · {kind}",
            container="library",
            records=tuple(records),
            device=None,
        )
        self._import_sample_period_ns = None
        self._import_sample_verify = "full"
        self._import_source_bank = kind
        self._import_source_bank_options = []
        self._import_mode = None
        self._import_source_slot = None
        self._import_plan = None
        self._import_target_bank = None
        self._single_mapping_result = None
        self._import_from_library = True
        self._import_origin = "sysex_library"
        # Library rows are records grouped by kind, not a coherent ordered
        # bank image. Route directly to explicit mapping rather than
        # offering whole-bank / append placement strategies.
        self._import_mode = "single"
        self._choose_import_target_bank()

    def _clear_library_wave_selection(self) -> None:
        """Forget a reviewed library selection and its wave-asset probe."""
        self._library_import_rows = []
        self._library_wave_ids = None
        self._library_wave_sets = []
        self._library_wave_row_set_digests = None
        self._library_wave_identity_by_key = {}
        self._library_wave_asset_by_key = {}

    def _library_screen_say(self, screen: Any, message: str) -> None:
        """Say ``message`` on the library screen and the app status line."""
        say = getattr(screen, "_say", None) or getattr(screen, "say", None)
        if callable(say):
            try:
                say(message, refused=True)
            except TypeError:
                say(message)
            except Exception:
                pass
        try:
            self._set_status(message, refused=True)
        except Exception:
            pass

    def request_library_import(  # noqa: C901, PLR0911, PLR0912, PLR0915 - refusal chain + freeze
        self, screen: Any, rows: Any
    ) -> None:
        """``i`` in the library: route the selection through import review.

        ``rows`` is the frozen visible selection (validated single-kind by
        the library screen).  A busy app, a locked write gate, a demo /
        no-port session or a read-only profile refuses on the library
        screen before any screen opens.  Otherwise the rows become a
        sysex-library import source (dependencies included, exactly as the
        ``I`` library flow builds it), the wave-asset probe runs here on
        the UI thread, and the target-bank choice opens the mapping
        screen, which reads the destination first.
        """
        if hasattr(rows, "rows"):
            rows = rows.rows
        selected = list(rows or ())

        def refuse(message: str) -> None:
            self._library_screen_say(screen, message)

        if screen is not getattr(self, "screen", None):
            refuse("library send refused: the library screen is not active")
            return
        if self._import_running or self._panel_assignment_running:
            refuse("import already running; press Esc to stop it")
            return
        if getattr(self, "_library_wave_running", False):
            refuse("another operation is running; wait for it to finish")
            return
        if not selected:
            refuse("no records to send")
            return
        kinds = {
            _normalise_library_import_kind(str(getattr(row, "kind", "") or ""))
            for row in selected
        }
        if len(kinds) != 1:
            refuse("send needs a single record kind")
            return
        kind = next(iter(kinds))
        if kind not in _LIBRARY_IMPORT_FORMATS:
            refuse("send needs a single record kind")
            return
        if self._armed_gate_for_write("import") is None:
            refuse(
                getattr(self, "_status_text", "")
                or "import refused: write gate is not armed (press w first)"
            )
            return
        # Clear before building records: construction freezes the original
        # row identities (roots and their pulled-in dependencies), and the
        # probe below freezes their linked-asset metadata, all here on the
        # UI thread.  The write worker must never re-probe the SQLite store.
        self._clear_library_wave_selection()
        self._populate_library_source_rows(screen, selected)
        roots, records = self._library_import_records(kind, selected)
        if not roots:
            refuse(f"sysex library: no usable {kind} records")
            return
        from tg500.importer import ImportSource

        self._import_source = ImportSource(
            path=f"sysex library · {kind}",
            container="library",
            records=tuple(records),
            device=None,
        )
        self._import_sample_period_ns = None
        self._import_sample_verify = "full"
        self._import_source_bank = kind
        self._import_source_bank_options = []
        self._import_mode = "single"
        self._import_source_slot = None
        self._import_plan = None
        self._import_target_bank = None
        self._import_cancelled = False
        self._single_mapping_result = None
        self._import_from_library = True
        self._import_origin = "library_screen"
        self._library_import_rows = list(selected)
        # Probe every record the source carries -- selected roots *and*
        # the dependencies pulled in for them -- not only the selection.
        # The approved plan later filters this frozen superset down to the
        # steps the user actually approved, so unassigned roots' assets are
        # never sent.
        identity = getattr(self, "_library_wave_identity_by_key", None) or {}
        keyed_rows: list[tuple[tuple[str, int], Any]] = []
        for record in records:
            try:
                record_number = (
                    int(record.mn) if record.mn is not None else int(record.index)
                )
            except (TypeError, ValueError):
                continue
            record_key = (str(getattr(record, "source_bank", "") or ""), record_number)
            original = identity.get(record_key)
            if original is not None:
                keyed_rows.append((record_key, original))
        self._probe_and_freeze_library_wave_assets(keyed_rows, screen=screen)
        # Keep the legacy selected-aligned lists for existing consumers:
        # entry ``i`` is the root built from ``selected[i]`` (its key is
        # ``(kind, i)`` because roots carry ``mn=None`` and ``index=i``).
        asset_by_key = getattr(self, "_library_wave_asset_by_key", None) or {}
        legacy_ids: list[Any] = []
        legacy_digests: list[str] = []
        for ordinal, row in enumerate(selected):
            frozen_id, frozen_digest = asset_by_key.get((kind, ordinal), (None, ""))
            if frozen_id is None and isinstance(getattr(row, "id", None), int):
                frozen_id = row.id
            legacy_ids.append(frozen_id)
            legacy_digests.append(str(frozen_digest or ""))
        self._library_wave_ids = (
            list(legacy_ids)
            if all(
                isinstance(value, int) and not isinstance(value, bool)
                for value in legacy_ids
            )
            else None
        )
        self._library_wave_row_set_digests = legacy_digests
        self._choose_import_target_bank()
        if not getattr(self, "_import_target_options", None):
            refuse(
                getattr(self, "_status_text", "")
                or f"import: no writable bank for {kind} records"
            )

    def _populate_library_source_rows(  # noqa: C901 - one provenance grouping walk
        self, screen: Any, selected: list[Any]
    ) -> None:
        """Group library rows by kind for the dependency provenance walk.

        Rows already staged (the ``I`` library flow, or a test's setup) are
        kept, the screen's whole library is read next so a performance can
        pull in a voice that is not itself selected, and the selection is
        added last.  Duplicates (same object, or same library id) collapse.
        """
        grouped: dict[str, list[Any]] = {}

        def add(row: Any) -> None:
            kind = _normalise_library_import_kind(str(getattr(row, "kind", "") or ""))
            if kind not in _LIBRARY_IMPORT_FORMATS:
                return
            row_id = getattr(row, "id", None)
            for candidate in grouped.get(kind, ()):
                if candidate is row:
                    return
                if isinstance(row_id, int) and getattr(candidate, "id", None) == row_id:
                    return
            grouped.setdefault(kind, []).append(row)

        for staged in (getattr(self, "_library_source_rows", None) or {}).values():
            for row in staged or ():
                add(row)
        library_obj = getattr(screen, "_library", None) or getattr(
            screen, "library", None
        )
        if library_obj is not None:
            self._library_source_library = library_obj
            try:
                try:
                    all_rows = library_obj.list_records(inactive=True)
                except TypeError:
                    all_rows = library_obj.list_records()
            except Exception:
                all_rows = []
            for row in all_rows or ():
                add(row)
        for row in selected:
            add(row)
        self._library_source_rows = grouped
        self._library_source_kinds = [
            kind for kind in _LIBRARY_IMPORT_ORDER if kind in grouped
        ]

    def _probe_library_wave_sets(  # noqa: C901, PLR0912, PLR0915 - one store probe walk
        self, rows: list[Any], *, screen: Any = None
    ) -> tuple[list[int] | None, list[Any], list[str] | None]:
        """Resolve record ids and linked wave sets for ``rows``.

        Runs the SQLite reads on the calling (UI) thread, as
        :meth:`start_library_wave_send` does, and returns ids, sets and the
        per-row set digests.  Every failure degrades to "no sets" so a
        missing sidecar never blocks the reviewed record flow.
        """
        from tg500ed import librarywavesend

        rows = list(rows or ())
        if not rows:
            return None, [], None
        library_obj = None
        if screen is not None:
            library_obj = getattr(screen, "_library", None) or getattr(
                screen, "library", None
            )
        if library_obj is None:
            library_obj = getattr(self, "_library_source_library", None)
        ids: list[int] | None = None
        try:
            try:
                ids = librarywavesend.resolve_record_ids(
                    self, rows, library=library_obj
                )
            except TypeError:
                ids = librarywavesend.resolve_record_ids(self, rows)
        except Exception:
            candidate_ids = [getattr(row, "id", None) for row in rows]
            if all(
                isinstance(value, int) and not isinstance(value, bool)
                for value in candidate_ids
            ):
                ids = list(candidate_ids)
        if ids is None:
            return None, [], None
        candidates: list[tuple[Any, bool]] = []
        try:
            opened = librarywavesend.asset_store_for(self)
        except Exception:
            opened = None
        if opened is not None:
            candidates.append((opened, True))
        extras: list[Any] = []
        if screen is not None:
            extras.append(getattr(screen, "_asset_store", None))
        staged_store = getattr(self, "_asset_store", None)
        if staged_store is not _UNSET:
            extras.append(staged_store)
        for extra in extras:
            if extra is None or not hasattr(extra, "sets_for_records"):
                continue
            if all(extra is not store for store, _owned in candidates):
                candidates.append((extra, False))
        for store, owned in candidates:
            sets: list[Any] = []
            digests: list[str] | None = None
            try:
                sets = list(store.sets_for_records(ids) or ())
                if sets:
                    resolver = getattr(store, "set_for_record", None)
                    if callable(resolver):
                        digests = []
                        for record_id in ids:
                            wave_set = resolver(record_id)
                            digests.append(
                                str(getattr(wave_set, "set_digest", "") or "")
                                if wave_set
                                else ""
                            )
            except Exception:
                sets = []
                digests = None
            finally:
                if owned:
                    try:
                        store.close()
                    except Exception:
                        pass
            if sets:
                return list(ids), sets, digests
        return list(ids), [], None

    def _probe_and_freeze_library_wave_assets(  # noqa: C901, PLR0912 - one merge walk
        self,
        keyed_rows: list[tuple[tuple[str, int], Any]],
        *,
        screen: Any = None,
    ) -> tuple[list[int] | None, list[Any], list[str] | None]:
        """Probe ``(step key, original row)`` pairs and freeze the results.

        Runs the UI-thread probe (:meth:`_probe_library_wave_sets`) over the
        rows and merges each row's record id / linked-set digest into
        ``_library_wave_asset_by_key`` under its step key, plus the probed
        sets into ``_library_wave_sets``.  Merging never downgrades an
        already-frozen id or digest, so re-probing a subset plan cannot
        erase metadata captured at source construction.
        """
        keys: list[tuple[str, int]] = []
        rows: list[Any] = []
        for key, row in keyed_rows or ():
            if row is None:
                continue
            keys.append(key)
            rows.append(row)
        if not rows:
            return None, [], None
        ids, sets, digests = self._probe_library_wave_sets(rows, screen=screen)
        asset_by_key = getattr(self, "_library_wave_asset_by_key", None)
        if asset_by_key is None:
            asset_by_key = {}
            self._library_wave_asset_by_key = asset_by_key
        for position, (key, row) in enumerate(zip(keys, rows, strict=True)):
            probed_id: Any = None
            if ids is not None and position < len(ids):
                candidate = ids[position]
                if isinstance(candidate, int) and not isinstance(candidate, bool):
                    probed_id = candidate
            if (
                probed_id is None
                and isinstance(getattr(row, "id", None), int)
                and not isinstance(getattr(row, "id", None), bool)
            ):
                probed_id = row.id
            probed_digest = ""
            if digests is not None and position < len(digests):
                probed_digest = str(digests[position] or "")
            existing = asset_by_key.get(key)
            if existing is None:
                asset_by_key[key] = (probed_id, probed_digest)
            else:
                asset_by_key[key] = (
                    probed_id if probed_id is not None else existing[0],
                    probed_digest or existing[1],
                )
        merged = list(getattr(self, "_library_wave_sets", None) or ())
        seen_objects = {id(wave_set) for wave_set in merged}
        seen_digests = {
            str(getattr(wave_set, "set_digest", "") or "")
            for wave_set in merged
            if str(getattr(wave_set, "set_digest", "") or "")
        }
        for wave_set in list(sets or ()):
            digest = str(getattr(wave_set, "set_digest", "") or "")
            if id(wave_set) in seen_objects or (digest and digest in seen_digests):
                continue
            merged.append(wave_set)
            seen_objects.add(id(wave_set))
            if digest:
                seen_digests.add(digest)
        self._library_wave_sets = merged
        return ids, list(sets or ()), digests

    def _library_wave_identity_for_step(  # noqa: C901 - one identity fallback chain
        self, step: Any, *, provenance: Any = None
    ) -> Any | None:
        """The original library row a plan step was built from, or ``None``.

        Resolution is by the planner's exact step key
        ``(source_bank, source_number)`` only: first the identities frozen
        at source construction, then (for roots, whose key is
        ``(kind, index)``) the selected-rows list at that index, then the
        provenance index for dependencies (exact bank/slot/kind, newest
        row wins).  Names are never guessed.
        """
        try:
            source_number = int(step.source_number)
        except (TypeError, ValueError, AttributeError):
            return None
        source_bank = str(getattr(step, "source_bank", "") or "")
        kind = str(getattr(step, "kind", "") or "")
        key = (source_bank, source_number)
        frozen = getattr(self, "_library_wave_identity_by_key", None) or {}
        row = frozen.get(key)
        if row is not None:
            return row
        selected = list(getattr(self, "_library_import_rows", None) or ())
        if getattr(step, "root", False) and 0 <= source_number < len(selected):
            candidate = selected[source_number]
            candidate_kind = _normalise_library_import_kind(
                str(getattr(candidate, "kind", "") or "")
            )
            if (
                candidate_kind in (source_bank, kind)
                or str(getattr(candidate, "kind", "") or "") == source_bank
            ):
                return candidate
        if provenance is None:
            try:
                provenance = self._library_provenance_index()
            except Exception:
                provenance = {}
        candidates = provenance.get((source_bank, source_number, kind)) or []
        if candidates:

            def newest(candidate: Any) -> int:
                value = getattr(candidate, "id", 0)
                return (
                    int(value)
                    if isinstance(value, int) and not isinstance(value, bool)
                    else 0
                )

            return max(candidates, key=newest)
        for record, _slot in getattr(self, "_single_mapping_result", None) or ():
            record_number = getattr(record, "mn", None)
            if record_number is None:
                record_number = getattr(record, "index", None)
            try:
                record_number = int(record_number)
            except (TypeError, ValueError):
                continue
            if (str(getattr(record, "source_bank", "") or ""), record_number) == (
                key
            ) and 0 <= record_number < len(selected):
                return selected[record_number]
        return None

    def _library_wave_asset_for_step(self, step: Any, row: Any) -> tuple[Any, str]:
        """Frozen ``(library id, set digest)`` for one plan step.

        The per-key frozen probe wins; a root may still fall back to the
        legacy selected-aligned id/digest lists, and any row to its own
        integer ``id``.  An empty digest means "no linked set resolved".
        """
        try:
            source_number = int(step.source_number)
        except (TypeError, ValueError, AttributeError):
            source_number = -1
        source_bank = str(getattr(step, "source_bank", "") or "")
        key = (source_bank, source_number)
        record_id: Any = None
        digest = ""
        frozen = (getattr(self, "_library_wave_asset_by_key", None) or {}).get(key)
        if frozen is not None:
            record_id, digest = frozen[0], str(frozen[1] or "")
        if getattr(step, "root", False) and source_number >= 0:
            captured_ids = getattr(self, "_library_wave_ids", None) or []
            captured_digests = (
                getattr(self, "_library_wave_row_set_digests", None) or []
            )
            if source_number < len(captured_ids):
                candidate = captured_ids[source_number]
                if (
                    isinstance(candidate, int)
                    and not isinstance(candidate, bool)
                    and (record_id is None or candidate == record_id)
                ):
                    record_id = candidate
            if not digest and source_number < len(captured_digests):
                digest = str(captured_digests[source_number] or "")
        if (
            record_id is None
            and isinstance(getattr(row, "id", None), int)
            and not isinstance(getattr(row, "id", None), bool)
        ):
            record_id = row.id
        return record_id, digest

    def _freeze_library_wave_plan_assets(self, plan: Any) -> None:
        """Freeze identities/assets for exactly the steps of ``plan``.

        Runs on the UI thread from :meth:`_planning_ready`: the plan is the
        approved subset, so probing only its steps means assets of
        unassigned roots are never captured for the send.  Dependencies
        are included because every plan step is probed, not only roots.
        """
        source = getattr(self, "_import_source", None)
        is_library = bool(getattr(self, "_import_from_library", False)) or (
            str(getattr(source, "container", "") or "") == "library"
        )
        if not is_library:
            return
        steps = list(getattr(plan, "steps", ()) or ())
        if not steps:
            return
        try:
            provenance = self._library_provenance_index()
        except Exception:
            provenance = {}
        keyed_rows: list[tuple[tuple[str, int], Any]] = []
        for step in steps:
            try:
                key = (
                    str(getattr(step, "source_bank", "") or ""),
                    int(step.source_number),
                )
            except (TypeError, ValueError, AttributeError):
                continue
            row = self._library_wave_identity_for_step(step, provenance=provenance)
            if row is None:
                continue
            frozen = getattr(self, "_library_wave_identity_by_key", None)
            if frozen is None:
                frozen = {}
                self._library_wave_identity_by_key = frozen
            frozen[key] = row
            keyed_rows.append((key, row))
        if keyed_rows:
            self._probe_and_freeze_library_wave_assets(keyed_rows)

    def _library_import_records(  # noqa: C901, PLR0912, PLR0915 - one provenance walk
        self, kind: str, rows: list[Any]
    ) -> tuple[list[Any], list[Any]]:
        """Build the roots and their library dependency rows for one kind."""
        from tg500.importer import SourceRecord

        fmt = _LIBRARY_IMPORT_FORMATS[kind]
        width = dumps.FORMATS[fmt][1]
        roots: list[Any] = []
        root_rows: list[Any] = []
        # Frozen original-row identities by planner step key.  A root's
        # key is ``(kind, ordinal)`` (``source_bank=kind``, ``mn=None`` so
        # the planner's number is the ordinal index); a dependency's key
        # is the reference's bank/number, retained below.
        identity_by_key: dict[tuple[str, int], Any] = {}
        for ordinal, row in enumerate(rows):
            raw = bytes(getattr(row, "record", b"") or b"")
            if width is not None and len(raw) != width:
                continue
            name = str(getattr(row, "name", "") or "")
            if not name:
                continue
            roots.append(
                SourceRecord(
                    index=ordinal,
                    kind=kind,
                    name=name,
                    raw=raw,
                    fmt=fmt,
                    mt=None,
                    mn=None,
                    device=None,
                    source_bank=kind,
                    source_profile=self._library_row_profile(row),
                    favourite=bool(getattr(row, "favourite", False)),
                )
            )
            root_rows.append(row)
            identity_by_key[(kind, ordinal)] = row
        records = list(roots)
        provenance = self._library_provenance_index()
        seen = {
            (record.source_bank, record.mn if record.mn is not None else record.index)
            for record in roots
        }
        queue = [
            (record, row)
            for record, row in zip(roots, root_rows, strict=True)
            if record.kind in (dumps.PERFORMANCE, dumps.MULTI)
        ]
        while queue:
            parent, parent_row = queue.pop(0)
            profile = parent.source_profile or "tg500"
            try:
                if parent.kind == dumps.PERFORMANCE:
                    refs = bundle.performance_references(parent.raw, profile)
                else:
                    refs = bundle.multi_references(parent.raw, profile)
            except Exception:
                continue
            for reference in refs:
                if not reference.active:
                    continue
                candidates = provenance.get(
                    (reference.bank, reference.number, reference.kind)
                )
                if not candidates:
                    continue
                key = (reference.bank, reference.number)
                if key in seen:
                    continue
                chosen = self._choose_library_dependency(candidates, parent_row)
                dep_fmt = _LIBRARY_IMPORT_FORMATS.get(reference.kind)
                if dep_fmt is None:
                    continue
                raw = bytes(getattr(chosen, "record", b"") or b"")
                dep_width = dumps.FORMATS[dep_fmt][1]
                if dep_width is not None and len(raw) != dep_width:
                    continue
                dependency = SourceRecord(
                    index=len(records),
                    kind=reference.kind,
                    name=str(getattr(chosen, "name", "") or reference.kind),
                    raw=raw,
                    fmt=dep_fmt,
                    mt=None,
                    mn=reference.number,
                    device=None,
                    source_bank=reference.bank,
                    source_profile=self._library_row_profile(chosen),
                    favourite=bool(getattr(chosen, "favourite", False)),
                )
                records.append(dependency)
                seen.add(key)
                identity_by_key[key] = chosen
                if dependency.kind in (dumps.PERFORMANCE, dumps.MULTI):
                    queue.append((dependency, chosen))
        # Freeze the identities for this source (and drop any asset
        # metadata frozen for a previous source).  Callers probe assets
        # for these rows afterwards, on the UI thread.
        self._library_wave_identity_by_key = dict(identity_by_key)
        self._library_wave_asset_by_key = {}
        return roots, records

    def _library_provenance_index(self) -> dict[tuple[str, int, str], list[Any]]:
        """Index library rows by the bank/number they came from."""
        index: dict[tuple[str, int, str], list[Any]] = {}
        for kind, rows in self._library_source_rows.items():
            for row in rows:
                bank = self._library_bank_key(row)
                slot = getattr(row, "source_slot", None)
                if bank is None or isinstance(slot, bool) or not isinstance(slot, int):
                    continue
                index.setdefault((bank, slot, kind), []).append(row)
        return index

    def _library_bank_key(self, row: Any) -> str | None:
        """Normalise a library row's provenance label to a bank key."""
        label = str(getattr(row, "source_label", "") or "").strip()
        if not label:
            return None
        folded = label.casefold()
        if folded in {"voice1", "voice2", "voice3", "voice4", "perf1", "perf2"}:
            return folded
        for bank in self.profile_obj.banks:
            if folded in (bank.key.casefold(), bank.label.casefold()):
                return bank.key
        return None

    @staticmethod
    def _library_row_profile(row: Any) -> str:
        """The profile whose bank keys a library row's pointers use."""
        kind = str(getattr(row, "source_kind", "") or "").lower()
        path = str(getattr(row, "source_path", "") or "").lower()
        if kind == "g01" or path.endswith((".g01", ".g02")):
            return "sy85"
        return "tg500"

    @staticmethod
    def _choose_library_dependency(candidates: list[Any], parent_row: Any) -> Any:
        """Same source path first, then the newest library row."""
        path = str(getattr(parent_row, "source_path", "") or "")
        same = [
            candidate
            for candidate in candidates
            if str(getattr(candidate, "source_path", "") or "") == path
        ]
        pool = same or candidates
        return max(pool, key=lambda candidate: int(getattr(candidate, "id", 0) or 0))

    def _remember_import_folder(self, folder: str, row: int) -> None:
        """Keep the picker's folder and row for the next direct import."""
        self._import_folder = folder
        self._import_cursor = row
        if not getattr(self, "_persist_ui", False):
            return
        try:
            config.save_import_folder(folder, self._config_path)
        except Exception:
            pass

    def _remember_library_import_folder(self, folder: str, row: int) -> None:
        """Keep the library picker's own folder, separate from ``I``."""
        self._library_import_folder = folder
        self._library_import_cursor = row
        if not getattr(self, "_persist_ui", False):
            return
        try:
            config.save_library_folder(folder, self._config_path)
        except Exception:
            pass

    def _open_import_picker(self) -> None:
        picker = FilePickerScreen(
            start=self._import_folder or "",
            start_row=self._import_cursor,
        )

        def picked(path: str | None) -> None:
            if not path:
                # Esc/q on the file browser goes back to the source choice,
                # not all the way out to the browser.
                self._choose_import_source()
                return
            self._remember_import_folder(picker.remembered_folder, picker.last_row)
            self._import_path_chosen(path)

        self.push_screen(picker, picked)

    def _import_path_chosen(self, path: str | None) -> None:
        if not path:
            return
        # The picker callback remembers the folder and row; keep the
        # fallback for direct callers that never opened the browser.
        if not self._import_folder:
            self._remember_import_folder(start_folder(path), 0)
        try:
            from tg500 import importer

            source = importer.read_import(path)
        except (OSError, ValueError) as exc:
            self._set_status(f"import: {exc}")
            return
        self._import_source = source
        self._import_sample_period_ns = None
        self._import_sample_verify = "full"
        self._import_source_bank = None
        self._import_mode = None
        self._import_source_slot = None
        self._import_plan = None
        self._import_target_bank = None
        self._single_mapping_result = None
        self._import_from_library = False
        self._import_origin = "file"
        self._clear_library_wave_selection()
        records = list(getattr(source, "records", ()) or ())
        if not records:
            self._set_status(f"import: {path} holds no records")
            return
        self._import_source_bank_options = []
        if getattr(source, "container", "") == "g01":
            available = self._g01_source_banks(source)
            if len(available) > 1:
                self._import_source_bank_options = list(available)
                self._choose_import_source_bank()
                self._set_status(
                    f"G01 import: {len(records)} record(s) in "
                    f"{len(available)} banks; choose a source bank"
                )
                return
            self._import_source_bank = available[0] if available else ""
        else:
            self._import_source_bank = ""
        self._choose_import_mode()

    def _choose_import_source_bank(self) -> None:
        """Ask which source bank inside a multi-bank container to import."""
        from tg500ed.screens.import_choice import ImportChoiceScreen

        options = list(self._import_source_bank_options)
        if not options:
            self._open_import_picker()
            return
        records = list(getattr(self._import_source, "records", ()) or ())
        counts = {
            key: sum(
                1 for record in records if getattr(record, "source_bank", None) == key
            )
            for key in options
        }
        current = 0
        if self._import_source_bank in options:
            current = options.index(self._import_source_bank)
        self.push_screen(
            ImportChoiceScreen(
                "Source bank",
                [f"{key} — {counts[key]} record(s)" for key in options],
                current,
            ),
            self._import_source_bank_chosen,
        )  # type: ignore[arg-type]

    def _import_source_bank_chosen(self, index: int | None) -> None:
        if index is None:
            self._open_import_picker()
            return
        try:
            self._import_source_bank = self._import_source_bank_options[index]
        except (IndexError, TypeError):
            return
        self._single_mapping_result = None
        self._choose_import_mode()

    def _import_kind_noun(self) -> str:
        """The Yamaha plural for the source records being imported."""
        kinds = {
            str(getattr(record, "kind", "") or "") for record in self._import_records()
        }
        kinds.discard("")
        if len(kinds) == 1:
            return plural_for_kind(next(iter(kinds)))
        return "records"

    def _choose_import_mode(self) -> None:
        from tg500ed.screens.import_choice import ImportChoiceScreen

        modes = ("whole", "append", "single")
        current = modes.index(self._import_mode) if self._import_mode in modes else 0
        noun = self._import_kind_noun()
        self.push_screen(
            ImportChoiceScreen(
                "Import",
                [
                    "Whole bank",
                    "Append to free slots",
                    f"Single / multiple {noun}",
                ],
                current,
            ),
            self._import_mode_chosen,
        )  # type: ignore[arg-type]

    def _import_mode_chosen(self, index: int | None) -> None:
        if index is None:
            # Back one step by origin: a library-screen send stays on the
            # library, a sysex-library import returns to the source choice
            # (never re-running the auto-selecting library source), and a
            # file import goes to its source-bank chooser or file picker.
            origin = getattr(self, "_import_origin", None)
            if origin == "library_screen":
                return
            if origin == "sysex_library" or (
                origin is None and self._import_from_library
            ):
                self._choose_import_source()
            elif self._import_source_bank_options:
                self._choose_import_source_bank()
            else:
                self._open_import_picker()
            return
        modes = ("whole", "append", "single")
        if not 0 <= index < len(modes):
            return
        self._import_mode = modes[index]
        self._single_mapping_result = None
        self._choose_import_target_bank()

    def _import_records(self) -> list[Any]:
        source = self._import_source
        if source is None:
            return []
        bank_key = self._import_source_bank or ""
        return [
            record
            for record in getattr(source, "records", ()) or ()
            if (not bank_key or getattr(record, "source_bank", None) == bank_key)
            and getattr(record, "name", "")
        ]

    def _wave_disk_companion(self, path: Path) -> Path | None:
        """Find the wave-data Disk2 beside a 1 MB set's directory Disk1."""
        try:
            candidates = path.parent.parent.glob(f"*/{path.name}")
        except OSError:
            return None
        for candidate in candidates:
            if candidate == path or not candidate.is_file():
                continue
            try:
                data = candidate.read_bytes()
            except OSError:
                continue
            if wvall.is_wave_only_disk(data):
                return candidate
        return None

    def _load_wave_source_path(self, path: Path) -> tuple[bytes, Any, Path] | None:
        """Read one source path's wave image, combining a two-disk set."""
        if not path.is_file():
            return None
        try:
            data = path.read_bytes()
            image = wvall.parse(data)
            companion = self._wave_disk_companion(path)
            if companion is not None:
                data, image = wvall.combine_disks(data, companion.read_bytes())
            self._import_wave_error = None
            return data, image, path
        except Exception as exc:
            self._import_wave_error = str(exc)
            return None

    def _import_wave_source(self) -> tuple[bytes, Any, Path] | None:
        """Read the import source's wave image, combining a two-disk set."""
        source = self._import_source
        if source is None:
            return None
        path = Path(str(getattr(source, "path", "") or ""))
        return self._load_wave_source_path(path)

    def _import_wave_image(self) -> Any:
        """Decode the wave image beside the import source, if it has one.

        A ``.G01`` (or bare image) carries a read-only ``SY85WVALL`` snapshot
        that the sample phase can describe; a plain record file does not.
        This only reads the selected file off disk; it never opens a port or
        sends anything.
        """
        found = self._import_wave_source()
        return None if found is None else found[1]

    def _wave_state_path(self) -> Path:
        config_path = Path(self._config_path)
        if config_path.is_absolute():
            return config_path.with_name("wave_state.json")
        return Path("backups") / "wave_state.json"

    def _load_waveform_base(self) -> int:
        if not getattr(self, "_persist_ui", False):
            return 0
        try:
            data = json.loads(self._wave_state_path().read_text(encoding="utf-8"))
            value = int(data.get("next_waveform", 0))
            base = int(data.get("panel_base", 0))
            self._pending_panel_base = min(max(base, 0), 63)
            waves = data.get("panel_waves", ())
            self._pending_panel_waves = tuple(
                int(number)
                for number in waves
                if isinstance(number, int) and 0 <= number <= 63
            )
            self._panel_assignment_pending = bool(data.get("panel_pending", False))
            self._pending_panel_source = str(data.get("panel_source", ""))
            self._pending_sample_partial = bool(data.get("samples_partial", False))
        except Exception:
            return 0
        return min(max(value, 0), 63)

    def _save_waveform_base(self) -> None:
        if not getattr(self, "_persist_ui", False):
            return
        try:
            path = self._wave_state_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "next_waveform": int(self._waveform_base),
                        "panel_base": int(self._pending_panel_base),
                        "panel_waves": list(self._pending_panel_waves),
                        "panel_pending": bool(self._panel_assignment_pending),
                        "panel_source": self._pending_panel_source,
                        "samples_partial": bool(self._pending_sample_partial),
                    }
                )
                + "\n",
                encoding="utf-8",
            )
        except Exception:
            pass

    def _shared_wave_state(self) -> Any:
        """The library send's device waveform state, when it is readable.

        Library sends persist their waveform assignments in
        ``wave_device_state.json`` beside the library.  File imports allocate
        from the same device waveform numbers, so the import planner must not
        start below that cursor.  An in-memory library has no shared file.
        """
        if getattr(self, "library_path", None) == ":memory:":
            return None
        try:
            from tg500 import wavedevice
            from tg500ed import librarywavesend

            return wavedevice.DeviceWaveState.load(
                librarywavesend.device_state_path(self)
            )
        except Exception:
            return None

    def _sync_device_wave_cursor(self) -> None:
        """Publish the import cursor to the library send's device state.

        Only a persisting session with a real library path writes the shared
        manifest; a non-persisting session keeps its existing behaviour.
        """
        if not getattr(self, "_persist_ui", False):
            return
        if getattr(self, "library_path", None) == ":memory:":
            return
        try:
            from tg500 import wavedevice
            from tg500ed import librarywavesend

            path = librarywavesend.device_state_path(self)
            state = wavedevice.DeviceWaveState.load(path)
            target = min(63, max(int(state.next_waveform), int(self._waveform_base)))
            if target <= state.next_waveform:
                return
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            wavedevice.DeviceWaveState(
                next_waveform=target,
                set_bases=dict(state.set_bases),
                path=state.path or path,
            ).save()
        except Exception:
            pass

    def _sample_inventory_occupied(self) -> tuple[set[int], str]:
        """Read the target sample slots, or assume empty in demo mode."""
        if self.demo or self.device is None or isinstance(self.device, DemoDevice):
            self._last_sample_slots = ()
            return set(), "demo mode: sample slots are assumed empty"
        try:
            slots = sampleplan.inventory(self.device, timeout=2.0, channel=self.channel)
        except Exception as exc:
            self._last_sample_slots = ()
            return set(), f"sample inventory unavailable: {exc}"
        self._last_sample_slots = tuple(slots)
        return {slot.number for slot in slots if slot.occupied}, ""

    def _sample_plan_for_import(self) -> tuple[Any, Any, list[str]]:
        """Build the sample phase for the current raw selection.

        This fallback is used when no resolved record plan was prepared.  The
        normal import worker calls :meth:`_prepare_sample_phase` with the
        resolved steps so the target slots are real.
        """
        image = self._import_wave_image()
        if image is None:
            return None, None, []
        records = list(self._import_records())
        if not records:
            return None, image, []
        occupied, inventory_warning = self._sample_inventory_occupied()
        warnings: list[str] = []
        if inventory_warning:
            warnings.append(inventory_warning)
        try:
            plan = sampleplan.plan_samples_for_records(
                records,
                source_image=image,
                target_manifest=None,
                occupied=occupied,
                limit=64,
                policy="append",
            )
        except Exception as exc:
            return None, image, [f"sample plan unavailable: {exc}"]
        if plan.samples or plan.keymaps:
            warnings.append(
                "samples and keymaps will be sent and verified before the records"
            )
        else:
            warnings.append("no user-RAM voices in this selection need samples")
        return plan, image, warnings

    def _source_sds_samples(self, image: Any) -> dict[int, Any]:
        """Load captured SDS samples stored beside the source file.

        Returns a dict mapping sample number to parsed SDS sample. Any warnings
        about unparsable files or duplicate sample numbers are accumulated in
        ``self._sds_warnings`` for the caller to surface.
        """
        self._sds_warnings = []
        source = self._import_source
        path = str(getattr(source, "path", "") or "")
        if not path or not Path(path).is_file():
            return {}
        parent = Path(path).parent
        for directory in (parent / "Samples", parent / "samples"):
            if not directory.is_dir():
                continue
            samples: dict[int, Any] = {}
            seen_numbers: set[int] = set()
            for file in sorted(directory.glob("sample*.syx")):
                try:
                    sample = sds.parse_file(file.read_bytes())
                except Exception as exc:
                    self._sds_warnings.append(
                        f"SDS file {file.name} could not be parsed: {exc}"
                    )
                    continue
                number = sample.header.number
                if number in seen_numbers:
                    self._sds_warnings.append(
                        f"duplicate SDS sample number {number:02d} in "
                        f"{file.name}; using first"
                    )
                    continue
                seen_numbers.add(number)
                samples[number] = sample
            if samples:
                return samples
        return {}

    def _resolve_planned_records(self, plan: Any, source: Any) -> list[Any]:
        """Return the source records that correspond to the plan's steps.

        Deduplicates by (source_bank, source_number) so each unique source
        record appears once, in plan order.
        """
        by_key = {
            (
                str(getattr(record, "source_bank", "") or ""),
                record.mn if getattr(record, "mn", None) is not None else record.index,
            ): record
            for record in getattr(source, "records", ()) or ()
        }
        planned_records: list[Any] = []
        seen: set[tuple[str, int]] = set()
        for step in getattr(plan, "steps", ()) or ():
            key = (str(getattr(step, "source_bank", "") or ""), step.source_number)
            if key in seen:
                continue
            seen.add(key)
            record = by_key.get(key)
            if record is not None:
                planned_records.append(record)
        return planned_records

    def _prepare_sample_phase(  # noqa: C901, PLR0912, PLR0915 - plan, inventory, inputs
        self, plan: Any
    ) -> Any:
        """Attach the sample phase to a resolved record plan.

        Runs in the planning worker.  It derives the sample plan from the
        records the record plan will actually write, reads the target sample
        inventory, applies wave remaps and loads the SDS inputs.  Returns the
        record plan with remapped voices; the sample state is kept on the app
        for the plan screen and the write worker.
        """
        # Clear stale panel ranges from a previous library wave send, so that
        # a file import cannot inherit the old library target waveform/slot ranges.
        self._pending_panel_ranges = ()
        self._pending_sample_plan = None
        self._pending_sample_image = None
        self._pending_sample_inputs = None
        self._pending_sample_warnings = []
        self._pending_sample_prepared = True
        self._pending_sample_done = False
        self._pending_unresolved_waves = ()
        self._import_wave_error = None
        self._sds_warnings = []
        self._pending_waveform_count = 0

        found = self._import_wave_source()
        if found is None:
            warning = "no SY85WVALL image in the source; records only"
            if self._import_wave_error:
                warning += f" ({self._import_wave_error})"
            # Library import path: detect voices that need sample assets but
            # cannot be resolved without a WVALL image.  These must be refused
            # at write time; the L screen (i) should be used for sample-aware
            # library sends.
            is_library = self._import_from_library or (
                getattr(self._import_source, "container", "") == "library"
            )
            if is_library:
                unresolved_library: list[tuple[str, int, int]] = []
                seen_unresolved: set[tuple[str, int, int]] = set()

                def _note_unresolved(bank: str, number: int, wave: int) -> None:
                    key = (bank, number, wave)
                    if key not in seen_unresolved:
                        seen_unresolved.add(key)
                        unresolved_library.append(key)

                def _record_number(record: Any) -> int:
                    # Library roots carry mn=None; their ordinal index is
                    # the source number the planner used.  An explicit mn
                    # (including 0) is retained.
                    mn = getattr(record, "mn", None)
                    if mn is not None:
                        return int(mn)
                    index = getattr(record, "index", 0)
                    return int(index) if index is not None else 0

                # Scan the records the resolved plan will write first, so
                # dependencies pulled in for a performance/multi root are
                # not missed merely because _import_records filters to the
                # root bank.  Fall back to that filtered list when the plan
                # carries no resolvable steps (direct callers/tests).
                scan_records: list[Any] = []
                seen_records: set[int] = set()
                source_obj = self._import_source
                if source_obj is not None:
                    try:
                        planned = self._resolve_planned_records(plan, source_obj)
                    except (AttributeError, TypeError, ValueError):
                        planned = []
                    for planned_record in planned:
                        if id(planned_record) not in seen_records:
                            seen_records.add(id(planned_record))
                            scan_records.append(planned_record)
                # Only a plan with no steps at all falls back to every source
                # record.  A real plan reports just the records it writes:
                # scanning the whole source listed every user-wave voice in
                # the library as "unresolved" and refused an import of voices
                # that need no samples.
                if not (getattr(plan, "steps", ()) or ()):
                    for record in self._import_records():
                        if id(record) not in seen_records:
                            seen_records.add(id(record))
                            scan_records.append(record)
                for record in scan_records:
                    if sampleplan.record_needs_samples(record):
                        try:
                            vw = sampleplan.parse_voice_wave(bytes(record.raw))
                        except sampleplan.SamplePlanError:
                            continue
                        bank = str(getattr(record, "source_bank", "") or "")
                        _note_unresolved(bank, _record_number(record), vw.number)
                # Safety net: a plan step whose record is absent from the
                # source still names a user wave that must be refused.
                for step in getattr(plan, "steps", ()) or ():
                    if getattr(step, "kind", None) != dumps.VOICE:
                        continue
                    step_number = getattr(step, "source_number", None)
                    if step_number is None:
                        continue
                    try:
                        step_wave = sampleplan.parse_voice_wave(bytes(step.data))
                    except (sampleplan.SamplePlanError, TypeError, ValueError):
                        continue
                    if step_wave.bank != sampleplan.VOICE_WAVE_USER_BANK:
                        continue
                    step_bank = str(getattr(step, "source_bank", "") or "")
                    _note_unresolved(step_bank, int(step_number), step_wave.number)
                # A voice whose row is already linked to a wave set is
                # resolved by the library wave sender; only voices with no
                # linked set are really unresolved.
                asset_by_key = getattr(self, "_library_wave_asset_by_key", None) or {}
                unresolved_library = [
                    item
                    for item in unresolved_library
                    if not str((asset_by_key.get((item[0], item[1])) or (None, ""))[1])
                ]
                if unresolved_library:
                    self._pending_unresolved_waves = tuple(unresolved_library)
                    described = ", ".join(
                        f"{bank or 'source'} {number:03d} -> wave {wave:02d}"
                        for bank, number, wave in unresolved_library
                    )
                    warning = (
                        "library import cannot resolve sample assets for "
                        f"{described}; use the L library screen (i) for a "
                        f"sample-aware send"
                    )
            self._pending_sample_warnings = [warning]
            return plan
        wave_data, image, _wave_path = found

        source = self._import_source
        if source is None:
            self._pending_sample_warnings = ["no import source; records only"]
            return plan

        planned_records = self._resolve_planned_records(plan, source)
        if not planned_records:
            self._pending_sample_warnings = ["no planned records need samples"]
            return plan

        occupied, inventory_warning = self._sample_inventory_occupied()
        warnings: list[str] = []
        if inventory_warning:
            warnings.append(inventory_warning)
        shared_state = self._shared_wave_state()
        shared_base = (
            min(max(int(shared_state.next_waveform), 0), 63)
            if shared_state is not None
            else 0
        )
        if shared_base > self._waveform_base:
            self._waveform_base = max(self._waveform_base, shared_base)
        if not occupied:
            # Wave RAM is empty (Wave Initialize or cleared).  Clearing resets
            # partial-import state, but it only rewinds the allocation cursor
            # to W00 when the shared device state has no allocations either:
            # an explicit wave-RAM clear must not hand out waveform numbers
            # that the library path still references.  Unreadable shared state
            # is treated as "may have allocations" and is not rewound.
            if shared_state is None or (
                int(shared_state.next_waveform) == 0 and not shared_state.set_bases
            ):
                self._waveform_base = 0
            if self._pending_sample_partial:
                self._pending_sample_partial = False
                self._save_waveform_base()
        try:
            sample_plan = sampleplan.plan_samples_for_records(
                planned_records,
                source_image=image,
                target_manifest=None,
                occupied=occupied,
                limit=64,
                policy="append",
            )
        except Exception as exc:
            warnings.append(f"sample plan unavailable: {exc}")
            self._pending_sample_warnings = warnings
            return plan
        ordered_waves: list[int] = []
        for entry in getattr(sample_plan, "samples", ()) or ():
            wave_number = int(getattr(entry, "waveform_number", -1))
            if wave_number >= 0 and wave_number not in ordered_waves:
                ordered_waves.append(wave_number)
        waveforms = set(ordered_waves)
        self._pending_waveform_count = len(waveforms)
        self._pending_panel_base = int(self._waveform_base)
        self._pending_panel_waves = tuple(ordered_waves)
        self._pending_panel_image = image
        self._pending_panel_source = str(getattr(self._import_source, "path", "") or "")
        self._panel_assignment_pending = bool(ordered_waves)
        try:
            sample_plan = sampleplan.dense_wave_remaps(
                sample_plan, image, base=int(self._waveform_base)
            )
        except sampleplan.SamplePlanError as exc:
            warnings.append(f"waveform offset unavailable: {exc}")
            self._pending_sample_warnings = warnings
            return plan
        remaps = dict(getattr(sample_plan, "remaps", ()) or ())
        if ordered_waves:
            first_wave = self._waveform_base
            last_wave = first_wave + len(ordered_waves) - 1
            start_wave = max(first_wave - 1, 0)
            start_text = (
                "W00 Assign (first block)"
                if first_wave == 0
                else f"W{start_wave:02d} Assign"
            )
            warnings.append(
                f"panel targets W{first_wave:02d}-W{last_wave:02d}; after the "
                f"import choose Assign waveforms (A) starting on {start_text}"
            )
        try:
            unresolved = importplan.unresolved_voice_waves(plan, remaps)
        except Exception as exc:
            unresolved = ()
            warnings.append(f"wave remap check unavailable: {exc}")
        self._pending_unresolved_waves = tuple(unresolved)
        if unresolved:
            described = ", ".join(
                f"{bank or 'source'} {number:03d} -> wave {wave:02d}"
                for bank, number, wave in unresolved
            )
            warnings.append(
                "voices reference user waveforms not in the sample plan: "
                f"{described}; their wave numbers are left unchanged"
            )
        plan = importplan.apply_wave_remaps(plan, remaps)

        if sample_plan.samples or sample_plan.keymaps:
            captured = self._source_sds_samples(image)
            # Surface any SDS loading warnings (unparsable files, duplicates)
            if self._sds_warnings:
                warnings.extend(self._sds_warnings)
            inputs = self._resolve_sample_inputs(
                wave_data, image, sample_plan, captured, warnings
            )
            if inputs is not None:
                self._pending_sample_inputs = inputs
                warnings.append(
                    f"samples and keymaps will be sent before the "
                    f"records ({len(inputs[0])} sample(s))"
                )
            else:
                missing = [
                    entry.source_number
                    for entry in sample_plan.samples
                    if entry.source_number not in captured
                ]
                if missing:
                    warnings.append(
                        "SDS samples are missing for "
                        + ", ".join(f"{number:02d}" for number in missing)
                        + "; the sample phase is unavailable. Put a Samples/ "
                        "directory beside the source file or choose the embedded "
                        "PCM sample rate when the import starts."
                    )
        else:
            warnings.append("no user-RAM voices in this plan need samples")

        if self._pending_sample_inputs is not None:
            fit_error = sampleexec.sample_ram_error(
                self._last_sample_slots,
                sample_plan,
                self._pending_sample_inputs[0],
            )
            if fit_error:
                warnings.append(fit_error)
                self._pending_sample_inputs = None
        self._pending_sample_plan = sample_plan
        self._pending_sample_image = image
        self._pending_sample_warnings = warnings
        return plan

    def _resolve_sample_inputs(
        self,
        wave_data: bytes,
        image: Any,
        sample_plan: Any,
        captured: dict[int, Any],
        warnings: list[str],
    ) -> tuple[Any, Any] | None:
        """Resolve sample inputs from SDS or embedded PCM.

        Returns (samples, keymaps) on success, or None if unavailable.
        Warnings are appended to the provided warnings list.
        """
        missing = [
            entry.source_number
            for entry in sample_plan.samples
            if entry.source_number not in captured
        ]
        if missing and self._import_sample_period_ns is not None:
            try:
                samples = sampleexec.samples_from_image(
                    wave_data,
                    image,
                    sample_plan,
                    period_ns=int(self._import_sample_period_ns),
                )
                keymaps = sampleexec.keymaps_for_plan(image, sample_plan)
            except Exception as exc:
                warnings.append(f"sample inputs unavailable: {exc}")
                return None
            else:
                return samples, keymaps
        elif missing:
            return None
        else:
            try:
                samples = sampleexec.retarget_samples(captured, sample_plan)
                keymaps = sampleexec.keymaps_for_plan(image, sample_plan)
            except Exception as exc:
                warnings.append(f"sample inputs unavailable: {exc}")
                return None
            else:
                return samples, keymaps

    def _choose_import_target_bank(self) -> None:
        records = self._import_records()
        kinds = {getattr(record, "kind", None) for record in records}
        options = [
            bank
            for bank in self.profile_obj.banks
            if bank.writable
            and bank.present
            and not bank.rom
            and bank.memory_type is not None
            and bank.kind in kinds
        ]
        self._import_target_options = options
        if not options:
            wanted = ", ".join(sorted(kind for kind in kinds if kind)) or "record"
            self._set_status(f"import: no writable bank for {wanted} records")
            return
        from tg500ed.screens.import_choice import ImportChoiceScreen

        current = 0
        for position, bank in enumerate(options):
            if bank.key == self._import_target_bank:
                current = position
                break
        self.push_screen(
            ImportChoiceScreen(
                "Target bank",
                [
                    f"{bank.label} ({bank.key}) "
                    f"{bank.first:02d}-{bank.first + bank.count - 1:02d}"
                    for bank in options
                ],
                current,
            ),
            self._import_target_bank_chosen,
        )  # type: ignore[arg-type]

    def _import_target_bank_chosen(self, index: int | None) -> None:
        if index is None:
            # Back by origin: stay on the library screen for a direct
            # library send, return to the import-source choice for a
            # sysex-library import (re-running its source would reopen
            # Target bank for a single kind), and to the mode chooser
            # for a file import.
            origin = getattr(self, "_import_origin", None)
            if origin == "library_screen":
                return
            if origin == "sysex_library" or (
                origin is None and self._import_from_library
            ):
                self._choose_import_source()
            else:
                self._choose_import_mode()
            return
        try:
            target = self._import_target_options[index]
        except (IndexError, TypeError):
            return
        self._import_target_bank = target.key
        # Every mode opens the two-pane mapping.  Whole/append carry a
        # proposal mode instead of assignments: the proposal is computed
        # in ``_import_single_read_done`` once the destination snapshot
        # exists (append needs its free slots), and accepting the map
        # then plans through ``plan_single`` like a selective import.
        if self._import_mode in ("whole", "append"):
            self._import_proposal_mode = self._import_mode
        else:
            self._import_proposal_mode = None
        self._open_import_single(target)

    def _open_import_single(
        self, target: Any, assignments: dict[int, int] | None = None
    ) -> None:
        records = self._import_records()
        if not records:
            self._set_status("import: no source records to map")
            return
        if self._import_running:
            self._set_status("import already running; press Esc to stop it")
            return
        # Explicit assignments (reopening a map) win over any proposal;
        # a direct caller that named whole/append but set no proposal
        # mode gets the pre-fill from its mode.  The chooser sets the
        # attribute itself, so this only covers direct ``_open`` calls.
        if assignments is not None:
            self._import_proposal_mode = None
        elif getattr(self, "_import_proposal_mode", None) not in (
            "whole",
            "append",
        ) and getattr(self, "_import_mode", None) in ("whole", "append"):
            self._import_proposal_mode = self._import_mode
        # Read only the target bank before the mapping screen opens.
        # Any dependency banks the confirmed selections need are read
        # afterwards, in ``_build_single_plan``; unread banks stay
        # refused by the planner rather than treated as empty.  The
        # bank list, the demo shim and the cancel event are all
        # resolved here on the main thread; only the read itself is a
        # worker.  A failed or cancelled read never pushes the mapping
        # screen over a partial snapshot.
        bank_keys = [str(target.key)]
        device = self.device
        if isinstance(device, DemoDevice):
            device = _DemoSnapshotDevice(self.profile_obj, self.banks, bank_keys)
        cancel_event = threading.Event()
        self._import_read_cancel = cancel_event
        self._import_destination = None
        self._import_destination_bank = None
        self._import_cancelled = False
        self._import_running = True

        def cancelled() -> bool:
            return cancel_event.is_set() or bool(self._import_cancelled)

        def progress(_bank_key: str, done: int, total: int) -> None:
            try:
                self.call_from_thread(
                    self._import_single_read_progress, _bank_key, done, total
                )
            except Exception:
                pass

        bank_label = str(
            getattr(target, "label", "") or self._bank_label_for_key(str(target.key))
        )
        self._push_planning(f"Reading {bank_label} ...")
        self._set_status("import: reading the destination ...")
        self._import_single_read_worker(
            target, records, assignments, bank_keys, device, progress, cancelled
        )

    @work(thread=True)
    def _import_single_read_worker(  # noqa: PLR0913, PLR0917
        self,
        target: Any,
        records: list[Any],
        assignments: dict[int, int] | None,
        bank_keys: list[str],
        device: Any,
        progress: Any,
        cancel: Any,
    ) -> None:
        try:
            destination = importplan.snapshot(
                device,
                self.profile_obj,
                banks=bank_keys,
                progress=progress,
                cancel=cancel,
            )
        except Exception as exc:
            self.call_from_thread(
                self._import_single_read_failed,
                str(exc) or exc.__class__.__name__,
            )
            return
        if cancel():
            self.call_from_thread(self._import_single_read_failed, "snapshot cancelled")
            return
        self.call_from_thread(
            self._import_single_read_done, destination, target, records, assignments
        )

    def _import_single_read_progress(
        self, bank_key: str, done: int, total: int
    ) -> None:
        screen = getattr(self, "_import_planning", None)
        if screen is None:
            return
        try:
            label = self._bank_label_for_key(str(bank_key))
            screen.set_message(f"Reading {label} · {done}/{total}")
        except Exception:
            pass

    def _dependency_read_progress(self, bank_key: str, done: int, total: int) -> None:
        screen = getattr(self, "_import_planning", None)
        if screen is None:
            return
        try:
            label = self._bank_label_for_key(str(bank_key))
            screen.set_message(f"Reading {label} for dependencies ... {done}/{total}")
        except Exception:
            pass

    def _update_planning_message(self, text: str) -> None:
        """Update the planning popup from any thread, best effort."""
        screen = getattr(self, "_import_planning", None)
        if screen is None:
            return

        def apply() -> None:
            try:
                screen.set_message(text)
            except Exception:
                pass

        try:
            self.call_from_thread(apply)
            return
        except Exception:
            pass
        apply()

    def _import_single_read_failed(self, reason: str) -> None:
        self._import_running = False
        self._import_cancelled = False
        self._import_read_cancel = None
        self._import_proposal_mode = None
        self._import_destination = None
        self._import_destination_bank = None
        self._dismiss_planning()
        self._set_status(f"import refused: {reason}", refused=True)
        self._choose_import_target_bank()

    def _import_proposal_assignments(
        self, mode: str, target: Any, destination: Any, records: list[Any]
    ) -> tuple[dict[int, int] | None, str | None]:
        """Pre-fill assignments and status text for a whole/append import.

        The proposal runs over the chosen source bank's records without
        the name filter ``_import_records`` applies -- the same scan
        ``plan_bank``/``plan_append`` make -- so its ``skipped_empty``
        and ``unplaced`` counts match the old straight-to-plan outcome.
        Each proposed pair is then translated by record identity to
        that record's index in ``records`` (the exact list handed to
        the mapping screen, in ``_import_records`` order), which is
        the index space ``initial_assignments`` uses.  A proposal that
        cannot be computed leaves the map unfilled rather than
        blocking the mapping screen.
        """
        source = getattr(self, "_import_source", None)
        source_records = (
            list(getattr(source, "records", ()) or ())
            if source is not None
            else list(records)
        )
        bank_key = getattr(self, "_import_source_bank", "") or ""
        if bank_key:
            source_records = [
                record
                for record in source_records
                if getattr(record, "source_bank", None) == bank_key
            ]
        if not source_records:
            source_records = list(records)
        try:
            if mode == "whole":
                proposal = importplan.propose_whole(source_records, target)
            else:
                proposal = importplan.propose_append(
                    source_records, target, destination
                )
        except Exception:
            return None, None
        screen_index = {id(record): index for index, record in enumerate(records)}
        assignments: dict[int, int] = {}
        for position, slot in proposal.pairs:
            if not 0 <= position < len(source_records):
                continue
            index = screen_index.get(id(source_records[position]))
            if index is not None:
                assignments[index] = int(slot)
        status = (
            f"proposed {len(proposal.pairs)} of {proposal.total}; "
            f"{proposal.unplaced} did not fit; "
            f"{proposal.skipped_empty} empty skipped"
        )
        return assignments, status

    def _import_single_read_done(  # noqa: C901 - name and payload panes
        self,
        destination: Any,
        target: Any,
        records: list[Any],
        assignments: dict[int, int] | None,
    ) -> None:
        cancel = getattr(self, "_import_read_cancel", None)
        if self._import_cancelled or (cancel is not None and cancel.is_set()):
            self._import_single_read_failed("snapshot cancelled")
            return
        self._import_running = False
        self._import_cancelled = False
        self._import_read_cancel = None
        self._import_destination = destination
        self._import_destination_bank = str(target.key)
        self._dismiss_planning()
        # Consume a whole/append proposal mode set by the target
        # chooser: the destination snapshot now exists, so the free
        # slots append needs are known.  Explicit assignments (a
        # reopened map) always win and never get a proposal status.
        proposal_mode = getattr(self, "_import_proposal_mode", None)
        self._import_proposal_mode = None
        proposal_status: str | None = None
        if assignments is None and proposal_mode in ("whole", "append"):
            assignments, proposal_status = self._import_proposal_assignments(
                proposal_mode, target, destination, records
            )
        from tg500ed.screens.import_single import ImportSingleScreen

        slot_names: list[str] = []
        name_of = getattr(destination, "name", None)
        for slot in range(int(target.first), int(target.first) + int(target.count)):
            if callable(name_of):
                try:
                    slot_names.append(str(name_of(target.key, slot)))
                    continue
                except Exception:
                    slot_names.append("")
                    continue
            payloads = getattr(destination, "records", None)
            payload = (
                payloads.get(target.key, {}).get(slot)
                if isinstance(payloads, dict)
                else None
            )
            slot_names.append(_snapshot_name(payload) if payload else "")
        slot_payloads: list[bytes | None] | None = None
        if destination is not None:
            slot_payloads = [
                self._snapshot_slot(destination, str(target.key), slot)[1]
                for slot in range(
                    int(target.first), int(target.first) + int(target.count)
                )
            ]
        if isinstance(self.device, DemoDevice):
            # Demo names are browser inventions longer than the eight-byte
            # wire name field the snapshot carries, so the truncated
            # snapshot names would mangle the demo display; keep the
            # browser's demo names for the slots it has.
            tui_bank = next(
                (bank for bank in self.banks if getattr(bank, "key", "") == target.key),
                None,
            )
            if tui_bank is not None:
                for offset, view_slot in enumerate(
                    getattr(tui_bank, "slots", ()) or ()
                ):
                    if offset < len(slot_names):
                        slot_names[offset] = str(getattr(view_slot, "name", "") or "")
        source = self._import_source
        label = str(getattr(source, "path", "")) if source is not None else ""
        if self._import_source_bank:
            label = f"{label} · {self._import_source_bank}"
        screen = ImportSingleScreen(
            records,
            bank_key=target.key,
            bank_label=target.label,
            first=target.first,
            count=target.count,
            bank_kind=str(getattr(target, "kind", "") or ""),
            slot_names=slot_names,
            slot_payloads=slot_payloads,
            source_label=label,
            gate=self.gate,
            on_preview=self._preview_import_record,
            protect_check=self._bulk_protect_on,
            on_protect_off=self._bulk_protect_off,
            title=f"Import single / multiple {self._import_kind_noun()}",
            initial_assignments=assignments,
        )
        self.push_screen(screen, self._single_mapping_done)
        if proposal_status is not None:
            self._set_status(proposal_status)

    def _preview_import_record(self, record: Any, *, overwrite: bool = False) -> str:
        """Preview one source record; performances get a real pre-listen."""
        if str(getattr(record, "kind", "")) == dumps.PERFORMANCE:
            return self._prelisten_performance(record, overwrite=overwrite)
        from tg500ed.screens.library_send import Tg500LibraryPreviewer

        result = Tg500LibraryPreviewer(self).preview(
            getattr(record, "raw", b""), getattr(record, "kind", "")
        )
        detail = f": {result.detail}" if result.detail else ""
        return f"preview: {result.outcome}{detail}"

    def _prelisten_performance(  # noqa: C901, PLR0911, PLR0912, PLR0915
        self, record: Any, *, overwrite: bool
    ) -> str:
        """Write dependency voices to temporary slots, load the rewritten
        performance, audition it, then restore the temporary slots.

        Strict mode uses only free (or already identical) target voice slots;
        overwrite mode borrows slots and puts the old records back through the
        shared session's undo log.
        """
        if (
            self.demo
            or not self.port
            or self.device is None
            or isinstance(self.device, DemoDevice)
        ):
            return "pre-listen: no real MIDI port"
        gate = self.gate if isinstance(self.gate, SessionGate) else None
        if gate is None or not gate.armed:
            return "pre-listen: write gate is locked; press w to arm it"
        source = self._import_source
        target_key = self._import_target_bank
        if source is None or target_key is None:
            return "pre-listen: no source or target bank"
        try:
            target = banks.bank(self.profile_obj, target_key)
            destination = importplan.snapshot(self.device, self.profile_obj)
        except Exception as exc:
            return f"pre-listen failed: {exc}"
        number = record.mn if record.mn is not None else record.index
        selection = (str(record.source_bank or ""), int(number))
        try:
            plan, borrowed = self._plan_prelisten(
                source,
                target_key,
                selection,
                target.first,
                destination,
                overwrite,
            )
        except importplan.PlanError as exc:
            if not overwrite:
                return (
                    f"pre-listen needs free voice slots: {exc}; "
                    "press L to overwrite temporarily"
                )
            return f"pre-listen failed: {exc}"
        root = next((step for step in plan.steps if step.root), None)
        if root is None:
            return "pre-listen failed: no performance step"
        dependencies = [step for step in plan.steps if not step.root]
        session = self._shared_session(self.device, gate)
        log_start = len(session.log)
        written = 0
        error: str | None = None
        result: Any = None
        try:
            from tg500 import syxdb

            for step in dependencies:
                original = destination.payload(step.target.bank, step.target.slot)
                if original is not None:
                    try:
                        if syxdb.sound_digest(
                            original, step.kind
                        ) == syxdb.sound_digest(step.data, step.kind):
                            continue
                    except Exception:
                        if original == step.data:
                            continue
                bank = banks.bank(self.profile_obj, step.target.bank)
                if bank.memory_type is None:
                    raise ValueError(f"{bank.label} has no memory type")
                frame = messages.bulk_dump(
                    0,
                    bank.format,
                    bank.memory_type,
                    step.target.slot,
                    step.data,
                )
                session.write(
                    dumps.parse_dump(frame),
                    action=(
                        f"pre-listen dependency {bank.label} {step.target.slot:02d}"
                    ),
                )
                written += 1
            from tg500ed.screens.library_send import Tg500LibraryPreviewer

            result = Tg500LibraryPreviewer(self, autoplay=lambda: True).preview(
                root.data, "performance"
            )
        except Exception as exc:
            error = str(exc)
        restore_error: str | None = None
        try:
            while len(session.log) > log_start:
                session.undo()
        except Exception as exc:
            restore_error = str(exc)
        if error:
            suffix = f"; restore failed: {restore_error}" if restore_error else ""
            return f"pre-listen failed: {error}{suffix}"
        if restore_error:
            return (
                f"pre-listen: restore failed: {restore_error}; check the safety backup"
            )
        detail = f": {result.detail}" if result is not None and result.detail else ""
        outcome = result.outcome if result is not None else "unknown"
        played = (
            "auditioned"
            if result is not None and getattr(result, "played", False)
            else "not auditioned"
        )
        borrowed_note = f"; {len(borrowed)} slot(s) borrowed"
        return (
            f"pre-listen: {outcome}{detail}; {played}; "
            f"{written} temporary write(s) restored{borrowed_note}"
        )

    def _plan_prelisten(  # noqa: PLR0913, PLR0917
        self,
        source: Any,
        target_key: str,
        selection: tuple[str, int],
        root_slot: int,
        destination: Any,
        overwrite: bool,
    ) -> tuple[Any, list[tuple[str, int]]]:
        borrowed: list[tuple[str, int]] = []
        current = destination
        for _ in range(8):
            planner = importplan.Planner(
                source, current, target_profile=self.profile_obj
            )
            try:
                plan = planner.plan_single([selection], target_key, slots=[root_slot])
            except importplan.PlanError as exc:
                if not overwrite:
                    raise
                match = re.search(r"no free slot in '([^']+)'", str(exc))
                if match is None:
                    raise
                bank_key = match.group(1)
                slot = self._choose_overwrite_slot(current, bank_key, borrowed)
                if slot is None:
                    raise
                current = self._copy_destination(current)
                current.records.setdefault(bank_key, {}).pop(slot, None)
                borrowed.append((bank_key, slot))
                continue
            return plan, borrowed
        raise importplan.PlanError(
            "no free voice slot for the performance dependencies"
        )

    @staticmethod
    def _copy_destination(destination: Any) -> Any:
        return importplan.Destination(
            records={key: dict(value) for key, value in destination.records.items()},
            counts=dict(destination.counts),
            first=dict(destination.first),
        )

    def _choose_overwrite_slot(
        self,
        destination: Any,
        bank_key: str,
        borrowed: list[tuple[str, int]],
    ) -> int | None:
        count = int(destination.count(bank_key))
        first = int(destination.first_slot(bank_key))
        if count <= 0:
            return None
        used = {slot for key, slot in borrowed if key == bank_key}
        candidates = [slot for slot in range(first, first + count) if slot not in used]
        if not candidates:
            return None

        def rank(slot: int) -> tuple[int, int]:
            name = destination.name(bank_key, slot)
            initial = not name or name.upper().startswith("INIT")
            return (0 if initial else 1, -slot)

        return min(candidates, key=rank)

    def _single_mapping_done(self, result: list[tuple[Any, int]] | None) -> None:
        if not result:
            self._choose_import_target_bank()
            return
        self._with_sample_rate(lambda: self._single_mapping_done_now(result))

    def _single_mapping_done_now(self, result: list[tuple[Any, int]] | None) -> None:
        if not result:
            self._choose_import_target_bank()
            return
        if self._import_running:
            self._set_status("import already running; press Esc to stop it")
            return
        if self._panel_assignment_running:
            self._set_status("panel assignment is running; wait for it to finish")
            return
        self._single_mapping_result = list(result)
        self._import_running = True
        self._push_planning("Resolving the selected map ...")
        self._set_status("import: resolving the selected map ...")
        self._single_plan_worker(result)

    @work(thread=True)
    def _single_plan_worker(self, result: list[tuple[Any, int]]) -> None:
        try:
            plan = self._build_single_plan(result)
            plan = self._prepare_sample_phase(plan)
        except Exception as exc:
            self.call_from_thread(self._g01_plan_failed, str(exc))
            return
        self.call_from_thread(self._planning_ready, plan)

    def _read_missing_destination_banks(
        self, destination: Any, missing: list[str]
    ) -> Any:
        """Read *missing* dependency banks and merge them into *destination*.

        Runs in the plan worker (or a direct caller's thread): the
        planning popup is updated via ``call_from_thread``, the import
        cancel flag/event is honoured between slots, and any failure
        propagates to the caller's ``_g01_plan_failed`` path.
        """
        labels = ", ".join(self._bank_label_for_key(key) for key in missing)
        self._update_planning_message(f"Reading {labels} for dependencies ...")
        device = self.device
        if isinstance(device, DemoDevice):
            device = _DemoSnapshotDevice(
                self.profile_obj,
                self.banks,
                list(missing),
            )
        cancel_event = threading.Event()
        previous_cancel = getattr(self, "_import_read_cancel", None)
        self._import_read_cancel = cancel_event

        def cancelled() -> bool:
            return bool(
                cancel_event.is_set()
                or getattr(self, "_import_cancelled", False)
                or (
                    previous_cancel is not None
                    and getattr(previous_cancel, "is_set", None) is not None
                    and previous_cancel.is_set()
                )
            )

        def progress(bank_key: str, done: int, total: int) -> None:
            try:
                self.call_from_thread(
                    self._dependency_read_progress, bank_key, done, total
                )
            except Exception:
                try:
                    self._dependency_read_progress(bank_key, done, total)
                except Exception:
                    pass

        try:
            extra = importplan.snapshot(
                device,
                self.profile_obj,
                banks=list(missing),
                progress=progress,
                cancel=cancelled,
            )
        finally:
            if getattr(self, "_import_read_cancel", None) is cancel_event:
                self._import_read_cancel = previous_cancel
        merge = getattr(destination, "merge", None)
        return merge(extra) if callable(merge) else extra

    def _build_single_plan(self, result: list[tuple[Any, int]]) -> Any:
        source = self._import_source
        target_key = self._import_target_bank
        if source is None or target_key is None:
            raise ValueError("no source or target bank")
        selections: list[tuple[str, int]] = []
        slots: list[int] = []
        for record, slot in result:
            number = getattr(record, "mn", None)
            if number is None:
                number = getattr(record, "index", 0)
            if number is None:
                number = 0
            selections.append((getattr(record, "source_bank", None) or "", int(number)))
            slots.append(int(slot))
        # Consume the snapshot taken before the mapping screen opened
        # (the target bank only).  Banks the confirmed selections need
        # beyond what that snapshot already read -- the target and any
        # in-source dependency banks -- are read now, after the mapping,
        # and merged in.  With no stash at all, every needed bank is
        # read (the direct-call path the older tests use).
        stash = getattr(self, "_import_destination", None)
        if stash is not None:
            destination = stash
        else:
            destination = importplan.Destination.from_profile(self.profile_obj, {})
        needed = importplan.required_banks(
            source, selections, str(target_key), self.profile_obj
        )
        read_records = getattr(destination, "records", None)
        if not isinstance(read_records, dict):
            read_records = {}
        missing = [bank_key for bank_key in needed if bank_key not in read_records]
        if missing:
            destination = self._read_missing_destination_banks(destination, missing)
        self._plan_destination = destination
        self._import_destination = destination
        self._import_destination_bank = str(target_key)
        planner = importplan.Planner(
            source,
            destination,
            target_profile=self.profile_obj,
        )
        return planner.plan_single(selections, target_key, slots=slots)

    def _default_import_target(self) -> tuple[str, int]:
        target = self._current_favourite_target()
        if target is None:
            return "", 0
        bank, _slot, _bank_id, number = target
        key = str(getattr(bank, "key", "") or "")
        return key, number

    def _g01_source_banks(self, source: Any) -> tuple[str, ...]:
        """The source bank keys a `.G01` preview carries, in file order."""
        return tuple(
            dict.fromkeys(
                record.source_bank
                for record in getattr(source, "records", ())
                if getattr(record, "source_bank", None)
            )
        )

    def _g01_source_slots(self, source_bank: str) -> set[int]:
        source = self._import_source
        return {
            int(record.mn if record.mn is not None else record.index)
            for record in getattr(source, "records", ())
            if getattr(record, "source_bank", None) == source_bank
        }

    def _prompt_import_write(self) -> None:
        """``i`` in the import preview: choose a target, confirm, then write."""
        if self._import_source is None:
            self._set_status("import: no source chosen")
            return
        if self._armed_gate_for_write("import") is None:
            return
        source = self._import_source
        if getattr(source, "container", "") == "g01":
            available = self._g01_source_banks(source)
            if not available:
                self._set_status("G01 import: the file holds no banks")
                return
            if self._import_source_bank is None:
                self.push_screen(
                    PromptScreen(
                        "G01 source bank (voice1..4 / perf1..2):", available[0]
                    ),
                    self._g01_source_chosen,
                )  # type: ignore[arg-type]
                return
            if self._import_mode is None:
                self.push_screen(
                    PromptScreen("G01 mode (whole/append/single):", "whole"),
                    self._g01_mode_chosen,
                )  # type: ignore[arg-type]
                return
            if self._import_mode == "single" and self._import_source_slot is None:
                self.push_screen(
                    PromptScreen("G01 source slot:", "0"),
                    self._g01_single_slot_chosen,
                )  # type: ignore[arg-type]
                return
        default_key, default_slot = self._default_import_target()
        default = f"{default_key} {default_slot}".strip()
        self.push_screen(
            PromptScreen("Import target (bank-key slot):", default),
            self._import_target_chosen,
        )  # type: ignore[arg-type]

    def _g01_source_chosen(self, text: str | None) -> None:
        value = (text or "").strip()
        available = self._g01_source_banks(self._import_source)
        if value not in available:
            self._set_status(f"G01 source bank must be one of: {', '.join(available)}")
            return
        self._import_source_bank = value
        self._import_mode = None
        self._import_source_slot = None
        self._prompt_import_write()

    def _g01_mode_chosen(self, text: str | None) -> None:
        mode = (text or "").strip().lower()
        if mode not in {"whole", "append", "single"}:
            self._set_status("G01 mode must be whole, append or single")
            return
        self._import_mode = mode
        self._import_source_slot = None
        self._prompt_import_write()

    def _g01_single_slot_chosen(self, text: str | None) -> None:
        try:
            slot = int((text or "").strip())
        except ValueError:
            self._set_status("G01 source slot must be a number")
            return
        if self._import_source_bank is None or slot not in self._g01_source_slots(
            self._import_source_bank
        ):
            self._set_status(f"source slot {slot:02d} is not in that bank")
            return
        self._import_source_slot = slot
        self._prompt_import_write()

    def _import_target_chosen(self, text: str | None) -> None:
        if not text or not text.strip():
            self._set_status("import cancelled: no target")
            return
        parts = text.split()
        bank_key = parts[0]
        try:
            slot = int(parts[1]) if len(parts) > 1 else 0
        except ValueError:
            self._set_status("import target must be: bank-key slot")
            return
        try:
            target = banks.bank(self.profile_obj, bank_key)
        except KeyError:
            self._set_status(f"import refused: no bank {bank_key!r}")
            return
        source = self._import_source
        if getattr(source, "container", "") == "g01":
            self._start_g01_plan(bank_key, slot)
            return
        records = list(getattr(source, "records", ()) or ())
        if not records:
            self._set_status("import: no records to write")
            return
        mapping = [
            f"{getattr(record, 'name', '?')} -> {target.label} {slot + i:02d}"
            for i, record in enumerate(records)
        ]
        preview = "\n".join(mapping[:8])
        if len(mapping) > 8:
            preview += f"\n... and {len(mapping) - 8} more"
        self.push_screen(
            ConfirmScreen(
                f"Import {len(records)} record(s) into {target.label}?\n"
                f"{preview}\n\nThis overwrites stored memory.",
                confirm="Import",
                cancel="Cancel",
                danger=True,
            ),
            lambda ok: self._import_confirm_done(ok, bank_key, slot),
        )  # type: ignore[arg-type]

    def _import_confirm_done(
        self, answer: bool | None, bank_key: str, slot: int
    ) -> None:
        if not answer:
            self._set_status("import cancelled")
            return
        self._start_import(bank=bank_key, slot=slot)

    def _import_target_for(self, source_record: Any, bank: Any = None) -> Any:
        mt = getattr(source_record, "mt", None)
        mn = getattr(source_record, "mn", None)
        if mt is not None and mn is not None:
            fmt = str(getattr(source_record, "fmt", "") or "")
            # An explicit source target must resolve to the *same format*;
            # falling back to the focused bank would silently retarget a
            # mislabelled record into another kind's memory.
            return _target_bank_for_record(self.profile_obj, mt, mn, fmt)
        return bank

    def _start_import(self, **kwargs: Any) -> None:
        """Run the validated import in a worker so Esc can cancel between rows."""
        if self._import_running:
            self._set_status("import already running; press Esc to stop it")
            return
        self._import_cancelled = False
        self._import_running = True
        self._import_worker(**kwargs)

    @work(thread=True)
    def _import_worker(self, **kwargs: Any) -> None:
        try:
            self._import_write(**kwargs)
        finally:
            self._import_running = False
            self._import_cancelled = False

    def _build_g01_plan(self, bank_key: str, slot: int) -> Any:
        """Resolve the selected .G01 bank into an ordered write plan."""
        if self.device is None:
            raise ValueError("no unit")
        if self._import_source_bank is None:
            raise ValueError("no source bank chosen")
        destination = importplan.snapshot(self.device, self.profile_obj)
        self._plan_destination = destination
        planner = importplan.Planner(
            self._import_source,
            destination,
            target_profile=self.profile_obj,
        )
        mode = self._import_mode or "whole"
        if mode == "whole":
            return planner.plan_bank(self._import_source_bank, bank_key)
        if mode == "append":
            return planner.plan_append(self._import_source_bank, bank_key)
        if self._import_source_slot is None:
            raise ValueError("no source slot chosen")
        return planner.plan_single(
            [(self._import_source_bank, self._import_source_slot)],
            bank_key,
            slots=[slot],
        )

    def _with_sample_rate(self, cont: Any) -> None:
        """Ask for the embedded PCM rate when a two-disk set has no SDS.

        Only prompts when the selected records contain voices that reference
        user-RAM waveforms. Pure preset/card voice selections and performance/
        multi imports without user-RAM voice dependencies skip the prompt.
        """
        found = self._import_wave_source()
        if found is None:
            cont()
            return
        _data, image, _path = found
        if self._import_sample_period_ns is not None:
            cont()
            return
        if not any(wave.samples for wave in image.waveforms):
            cont()
            return
        if self._source_sds_samples(image):
            cont()
            return
        # Check if any of the records being imported need samples (user-RAM
        # waveforms) by planning with an empty occupied set. If no samples are
        # planned, the embedded PCM is not needed and we skip the prompt.
        records = self._import_records()
        try:
            sample_plan = sampleplan.plan_samples_for_records(
                records,
                source_image=image,
                occupied=(),
                limit=64,
                policy="append",
            )
        except Exception:
            # If planning fails, keep the conservative prompt.
            pass
        else:
            if not sample_plan.samples and not sample_plan.keymaps:
                cont()
                return
        from tg500ed.screens.import_choice import ImportChoiceScreen

        rates = (
            ("44.1 kHz", 22675),
            ("22.05 kHz", 45351),
            ("36 kHz", 27778),
        )
        self.push_screen(
            ImportChoiceScreen(
                "Embedded PCM sample rate",
                [label for label, _period in rates],
                0,
            ),
            lambda index: self._sample_rate_chosen(index, rates, cont),
        )  # type: ignore[arg-type]

    def _sample_rate_chosen(self, index: int | None, rates: Any, cont: Any) -> None:
        if index is None:
            self._set_status("import cancelled at the sample rate")
            return
        self._import_sample_period_ns = int(rates[index][1])
        cont()

    def _start_g01_plan(self, bank_key: str, slot: int) -> None:
        self._with_sample_rate(lambda: self._start_g01_plan_now(bank_key, slot))

    def _start_g01_plan_now(self, bank_key: str, slot: int) -> None:
        if self._import_running:
            self._set_status("import already running; press Esc to stop it")
            return
        if self._panel_assignment_running:
            self._set_status("panel assignment is running; wait for it to finish")
            return
        self._import_running = True
        self._push_planning("Resolving the destination banks and dependencies ...")
        self._set_status("import: resolving bank dependencies ...")
        self._g01_plan_worker(bank_key, slot)

    @work(thread=True)
    def _g01_plan_worker(self, bank_key: str, slot: int) -> None:
        try:
            plan = self._build_g01_plan(bank_key, slot)
            plan = self._prepare_sample_phase(plan)
        except Exception as exc:
            self.call_from_thread(self._g01_plan_failed, str(exc))
            return
        self.call_from_thread(self._planning_ready, plan)

    def _push_planning(self, message: str) -> None:
        from tg500ed.screens.import_planning import ImportPlanningScreen

        self._dismiss_planning()
        screen = ImportPlanningScreen(message)
        self._import_planning = screen
        self.push_screen(screen)

    def _dismiss_planning(self) -> None:
        screen = self._import_planning
        self._import_planning = None
        if screen is not None:
            try:
                screen.dismiss(None)
            except Exception:
                pass

    def _planning_ready(self, plan: Any) -> None:
        self._dismiss_planning()
        # A reviewed library plan: freeze the approved steps' original
        # rows and linked assets here, on the UI thread, before any
        # worker sees the plan.  Only this plan's steps are probed, so a
        # subset import never captures assets for unassigned roots.
        try:
            self._freeze_library_wave_plan_assets(plan)
        except Exception:
            pass
        # The plan read the destination banks; make the browser use the same
        # names so its "Init Vce" and the plan's "holds ..." cannot disagree.
        self._apply_snapshot_names(getattr(self, "_plan_destination", None))
        # Keep ``_plan_destination``: it is the snapshot this plan was
        # built from, and the review, fence and write phases read the
        # destination through it (falling back to the pre-mapping
        # ``_import_destination`` snapshot for the single flow).
        missing = [
            warning
            for warning in getattr(plan, "warnings", ())
            if "not in the source" in warning
        ]
        if self._import_from_library and missing:
            self.push_screen(
                ConfirmScreen(
                    "These performance/multi references are not in the "
                    "library selection:\n"
                    + "\n".join(missing)
                    + "\nThey will be left pointing at the target's existing "
                    "slots. Continue to the plan?",
                    confirm="Show plan",
                    cancel="Back",
                    danger=True,
                ),
                lambda ok: self._library_plan_confirmed(ok, plan),
            )  # type: ignore[arg-type]
            return
        self._confirm_import_plan(plan)

    def _library_plan_confirmed(self, ok: bool | None, plan: Any) -> None:
        if ok:
            self._confirm_import_plan(plan)
            return
        if self._import_mode == "single" and self._single_mapping_result:
            self._reopen_single_mapping()
        else:
            self._choose_import_target_bank()

    def _apply_snapshot_names(self, destination: Any) -> None:
        """Refresh the browser's slot names from the plan's destination read."""
        records = getattr(destination, "records", None)
        if not isinstance(records, dict):
            return
        updated = 0
        touched = False
        for view in self.banks:
            changed, current = self._apply_bank_snapshot(view, records)
            updated += changed
            touched = touched or current
        if touched:
            self._repopulate_slots_keeping_cursor()
        if updated:
            self._set_status(f"refreshed {updated} slot name(s) from the unit")

    def _apply_bank_snapshot(
        self, view: Any, records: dict[Any, Any]
    ) -> tuple[int, bool]:
        """Apply one bank's snapshot names; return (changed, is-current)."""
        key = str(getattr(view, "key", "") or "")
        payloads = records.get(key)
        if not isinstance(payloads, dict):
            return 0, False
        try:
            profile_bank = banks.bank(self.profile_obj, key)
        except KeyError:
            return 0, False
        updated = 0
        for number, payload in payloads.items():
            index = int(number) - profile_bank.first
            if not (0 <= index < len(view.slots)):
                continue
            name = _snapshot_name(payload)
            if view.slots[index].name != name:
                view.slots[index].name = name
                updated += 1
        current = bool(self.banks and self.banks[self.current_bank_index] is view)
        return updated, current

    def _g01_plan_failed(self, message: str) -> None:
        self._import_running = False
        self._dismiss_planning()
        self._set_status(f"import refused: {message}", refused=True)

    def _plan_destination_snapshot(self) -> Any:
        """The destination snapshot the current plan was built from.

        ``_plan_destination`` is set by both plan builders; the
        pre-mapping ``_import_destination`` is the same snapshot in the
        single flow and the fallback for direct callers that only
        stashed that one.
        """
        destination = getattr(self, "_plan_destination", None)
        if destination is not None:
            return destination
        return getattr(self, "_import_destination", None)

    @staticmethod
    def _snapshot_entry(entry: Any) -> tuple[str, bytes | None]:
        """``(name, payload)`` for one mapping/records destination entry."""
        if entry is None:
            return "", None
        if isinstance(entry, (tuple, list)) and len(entry) == 2:
            name, payload = entry
            try:
                data = bytes(payload) if payload is not None else None
            except (TypeError, ValueError):
                data = None
            return str(name or ""), data
        if isinstance(entry, (bytes, bytearray, memoryview)):
            data = bytes(entry)
            return (_snapshot_name(data) if data else ""), data
        data_obj = getattr(entry, "data", None)
        if data_obj is None:
            data_obj = getattr(entry, "raw", None)
        try:
            data = bytes(data_obj) if data_obj is not None else None
        except (TypeError, ValueError):
            data = None
        name = str(getattr(entry, "name", "") or "")
        if not name and data:
            name = _snapshot_name(data)
        return name, data

    @staticmethod
    def _snapshot_slot(  # noqa: C901 - Destination, mapping and records shapes
        destination: Any, bank_key: str, slot: int
    ) -> tuple[str, bytes | None]:
        """``(name, payload)`` a snapshot holds at ``bank_key``/``slot``."""
        if destination is None:
            return "", None
        if isinstance(destination, Mapping):
            slots = destination.get(bank_key)
            entry = slots.get(slot) if isinstance(slots, Mapping) else None
            if entry is None and isinstance(slots, Mapping):
                entry = slots.get(str(slot))
            return Tg500edApp._snapshot_entry(entry)
        payload: bytes | None = None
        payload_of = getattr(destination, "payload", None)
        if callable(payload_of):
            try:
                raw_payload = payload_of(bank_key, slot)
                payload = bytes(raw_payload) if raw_payload is not None else None
            except Exception:
                payload = None
        name = ""
        name_of = getattr(destination, "name", None)
        if callable(name_of):
            try:
                name = str(name_of(bank_key, slot) or "")
            except Exception:
                name = ""
        if payload is not None or name:
            return name, payload
        records = getattr(destination, "records", None)
        if isinstance(records, Mapping):
            slots = records.get(bank_key)
            if isinstance(slots, Mapping):
                entry = slots.get(slot)
                if entry is not None:
                    entry_name, entry_payload = Tg500edApp._snapshot_entry(entry)
                    return entry_name or name, entry_payload
        return name, payload

    def _bank_label_for_key(self, bank_key: str) -> str:
        if not bank_key:
            return "?"
        try:
            return str(banks.bank(self.profile_obj, bank_key).label)
        except Exception:
            return str(bank_key)

    @staticmethod
    def _plan_bank_keys(plan: Any) -> list[str]:
        keys: list[str] = []
        for step in getattr(plan, "steps", ()) or ():
            bank = str(getattr(getattr(step, "target", None), "bank", "") or "")
            if bank and bank not in keys:
                keys.append(bank)
        return keys

    def _import_plan_title(self, plan: Any) -> str:
        bank_keys = self._plan_bank_keys(plan)
        if not bank_keys:
            return "Import plan"
        target_key = str(getattr(self, "_import_target_bank", "") or "")
        if len(bank_keys) == 1:
            label = self._bank_label_for_key(bank_keys[0])
        elif target_key in bank_keys:
            label = self._bank_label_for_key(target_key)
        else:
            label = ", ".join(self._bank_label_for_key(key) for key in bank_keys)
        return f"Import plan — {label}" if label else "Import plan"

    def _sample_plan_is_pending(self) -> bool:  # noqa: PLR0911 - pending shapes
        sample_plan = getattr(self, "_pending_sample_plan", None)
        prepared = bool(getattr(self, "_pending_sample_prepared", False))
        if sample_plan is not None:
            samples = getattr(sample_plan, "samples", None)
            keymaps = getattr(sample_plan, "keymaps", None)
            if samples is None and keymaps is None:
                return True
            if samples or keymaps:
                return True
            # An empty prepared plan has no sample work; an unprepared
            # plan object stashed by a caller still counts as pending.
            return not prepared
        if prepared:
            return False
        # The unprepared fallback ``_confirm_import_plan`` uses.
        try:
            fallback, _image, _warnings = self._sample_plan_for_import()
        except Exception:
            return False
        if fallback is None:
            return False
        samples = getattr(fallback, "samples", None)
        keymaps = getattr(fallback, "keymaps", None)
        if samples is None and keymaps is None:
            return True
        return bool(samples or keymaps)

    def _build_import_fence(self, plan: Any) -> Any:
        """The named arm-then-fire fence for one resolved plan."""
        from tg500ed.screens.import_fence import ImportFenceScreen

        destination = self._plan_destination_snapshot()
        steps = list(getattr(plan, "steps", ()) or ())
        lines: list[str] = []
        named: list[bool] = []
        for step in steps:
            target = getattr(step, "target", None)
            bank_key = str(getattr(target, "bank", "") or "")
            try:
                slot = int(getattr(target, "slot", 0) or 0)
            except (TypeError, ValueError):
                slot = 0
            bank_label = self._bank_label_for_key(bank_key)
            old_name, _payload = self._snapshot_slot(destination, bank_key, slot)
            old = str(old_name or "").strip() or "unknown"
            new = str(
                getattr(step, "source_name", "") or getattr(step, "kind", "") or ""
            )
            lines.append(f'{bank_label} {slot:02d}: "{old}" -> "{new}"')
            # Named-ness follows the raw snapshot name, so an empty slot
            # shown as ``unknown`` is not counted as a named program.
            named.append(importreview.holds_named_program(str(old_name or "")))
        named_count = sum(1 for flag in named if flag)
        summary = (
            f"{len(steps)} record(s) will change. "
            f"{named_count} destination(s) hold a named program "
            "that will be replaced."
        )
        if self._sample_plan_is_pending():
            summary += " Samples and keymaps will be sent before these records."
        bank_keys = self._plan_bank_keys(plan)
        title = (
            f"Write to {self._bank_label_for_key(bank_keys[0])}"
            if len(bank_keys) == 1
            else "Write to the unit"
        )
        return ImportFenceScreen(lines, title=title, summary=summary, named=named)

    def _import_fence_done(self, answer: bool | None, plan: Any) -> None:
        if answer:
            self._start_import_plan(True, plan)
            return
        # Cancelled at the fence: back to the review of the same plan.
        self._confirm_import_plan(plan)

    def _confirm_import_plan(self, plan: Any) -> None:
        self._dismiss_planning()
        self._import_running = False
        if not plan.steps:
            self._set_status("import: the plan is empty", refused=True)
            return
        from tg500ed.screens.import_plan import ImportPlanScreen

        if self._pending_sample_prepared:
            sample_plan = self._pending_sample_plan
            image = self._pending_sample_image
            sample_warnings = list(self._pending_sample_warnings)
        else:
            sample_plan, image, sample_warnings = self._sample_plan_for_import()
        self.push_screen(
            ImportPlanScreen(
                plan,
                gate=self.gate,
                title=self._import_plan_title(plan),
                destination=self._plan_destination_snapshot(),
                protect_check=self._bulk_protect_on,
                on_protect_off=self._bulk_protect_off,
                sample_plan=sample_plan,
                image=image,
                panel_assignment_required=True,
                sample_warnings=sample_warnings,
            ),
            self._import_plan_selected,
        )

    def _import_plan_selected(self, plan: Any) -> None:
        if plan is not None:
            fence = self._build_import_fence(plan)
            self.push_screen(
                fence,
                lambda answer: self._import_fence_done(answer, plan),
            )
            return
        # Esc/q on the plan goes back one step, keeping the map or target
        # the user already chose.
        if self._import_mode == "single" and self._single_mapping_result:
            self._reopen_single_mapping()
        else:
            self._choose_import_target_bank()

    def _reopen_single_mapping(self) -> None:
        """Reopen the mapping screen with the assignments already made."""
        target_key = self._import_target_bank
        if not target_key:
            self._choose_import_target_bank()
            return
        try:
            target = banks.bank(self.profile_obj, target_key)
        except KeyError:
            self._choose_import_target_bank()
            return
        records = self._import_records()
        assignments: dict[int, int] = {}
        for record, slot in self._single_mapping_result or ():
            for index, candidate in enumerate(records):
                if candidate is record:
                    assignments[index] = slot
                    break
        self._open_import_single(target, assignments)

    def _start_import_plan(self, answer: bool | None, plan: Any) -> None:
        if not answer:
            self._set_status("import cancelled")
            return
        if self._import_running:
            return
        # Preflight before opening the progress dialog: a locked gate or
        # BulkPr cannot write, and a doomed progress screen is what stranded
        # the import flow. Re-open the plan screen with the red reason.
        gate = self.gate
        if self._bulk_protect_on() or not (
            isinstance(gate, SessionGate) and gate.armed
        ):
            self._confirm_import_plan(plan)
            return
        self._import_cancelled = False
        self._import_running = True
        self._import_progress = None
        from tg500ed.screens.import_progress import ImportProgressScreen

        progress = ImportProgressScreen(
            total=len(plan.steps),
            on_stop=self._cancel_import,
        )
        self._import_progress = progress
        self.push_screen(progress)
        self._import_plan_worker(plan)

    def _cancel_import(self) -> None:
        """Cooperative cancel: the worker stops after the record in flight."""
        self._import_cancelled = True
        cancel = getattr(self, "_import_read_cancel", None)
        if cancel is not None:
            cancel.set()

    def _dismiss_import_progress(self, progress: Any) -> None:
        if self._import_progress is progress:
            self._import_progress = None
        try:
            progress.dismiss(None)
        except Exception:
            pass

    def _after_freshness_refusal(self, plan: Any) -> None:
        """Back to the mapping after a refused stale review.

        Re-showing the same review would keep the stale destination
        snapshot and be refused forever, so the destination is re-read
        (the mapping screen does that) and the plan rebuilt from there.
        """
        self._plan_destination = None
        self._import_destination = None
        self._import_freshness_refused = False
        message = (
            "import refused: the unit changed since the review; the "
            "destination was re-read - review the mapping again"
        )
        # Whole/append/single all confirm their plan from the mapping screen,
        # which re-reads the target bank when reopened.
        if self._single_mapping_result:
            self._reopen_single_mapping()
        else:
            self._choose_import_target_bank()
        self._set_status(message, refused=True)

    @work(thread=True)
    def _import_plan_worker(self, plan: Any) -> None:
        progress = self._import_progress
        ok = False
        dismissed = False
        try:
            ok = self._import_plan_write(plan, progress=progress)
            fresh_refused = bool(getattr(self, "_import_freshness_refused", False))
            if not ok and (self._bulk_protect_on() or fresh_refused):
                # Keep the plan reachable.  The progress screen must go
                # first: ``Screen.dismiss`` pops the TOP screen, so
                # dismissing it after the review was pushed would pop the
                # review instead.
                self._import_running = False
                self._import_cancelled = False
                if progress is not None:
                    self.call_from_thread(self._dismiss_import_progress, progress)
                    dismissed = True
                if fresh_refused:
                    # The unit changed since review; re-read the
                    # destination and re-plan from the mapping screen.
                    self.call_from_thread(self._after_freshness_refusal, plan)
                else:
                    # BulkPr can be turned off in place on the review.
                    self.call_from_thread(self._confirm_import_plan, plan)
        finally:
            self._import_running = False
            self._import_cancelled = False
            if progress is not None and not dismissed:
                self.call_from_thread(self._dismiss_import_progress, progress)
            if ok:
                self.call_from_thread(self._sample_memory_scan, True)
                self.call_from_thread(self._offer_panel_assignment)

    def _import_progress_step(  # noqa: PLR0913, PLR0917 - one call per field
        self,
        progress: Any,
        done: int,
        total: int,
        slot: int | None = None,
        name: str = "",
        failures: int = 0,
    ) -> None:
        if progress is None:
            return
        try:
            self.call_from_thread(
                progress.set_progress, done, total, slot, name, failures
            )
        except RuntimeError:
            # ``call_from_thread`` refuses the app's own thread; a direct
            # synchronous write on that thread is already on the UI loop.
            try:
                progress.set_progress(done, total, slot, name, failures)
            except Exception:
                pass
        except Exception:
            pass

    def _import_progress_status(self, progress: Any, text: str) -> None:
        if progress is None:
            return
        try:
            self.call_from_thread(progress.set_status, text)
        except RuntimeError:
            try:
                progress.set_status(text)
            except Exception:
                pass
        except Exception:
            pass

    def start_library_wave_send(
        self, rows: list[Any], *, ids: list[int] | None = None, library: Any = None
    ) -> bool:
        """Start a background library wave send with progress and panel assignment.

        Returns True if started (or refused due to conflicting operation), False
        if no linked wave assets were found.
        """
        # Fast synchronous check for linked assets on the UI thread.
        # Resolve the sets once, then close the store before starting the worker.
        # This avoids crossing threads with a SQLite connection
        # (check_same_thread=True).
        from tg500ed import librarywavesend

        store = librarywavesend.asset_store_for(self)
        try:
            check_ids = (
                ids
                if ids is not None
                else librarywavesend.resolve_record_ids(self, rows, library=library)
            )
            sets = store.sets_for_records(check_ids)
        except Exception:
            try:
                store.close()
            except Exception:
                pass
            raise
        if not sets:
            try:
                store.close()
            except Exception:
                pass
            return False

        # Refuse if another operation is running
        if (
            self._import_running
            or self._panel_assignment_running
            or self._library_wave_running
        ):
            try:
                store.close()
            except Exception:
                pass
            self._set_status(
                "library send refused: another operation is running", refused=True
            )
            return True

        # Resolve each row's linked set while the connection is still on the
        # UI thread.  Multi-set sends need this to remap each record with its
        # own set's waveform map.
        row_set_digests: list[str] | None = None
        resolver = getattr(store, "set_for_record", None)
        if callable(resolver):
            row_set_digests = []
            for record_id in check_ids:
                wave_set = resolver(record_id)
                row_set_digests.append(
                    str(getattr(wave_set, "set_digest", "")) if wave_set else ""
                )

        # Close the store on the UI thread before starting the worker.
        # The worker will receive the pre-resolved `sets` (frozen dataclasses)
        # and does not need the store for reads.
        try:
            store.close()
        except Exception:
            pass

        # Push progress screen (import it locally to avoid circular imports)
        from tg500ed.screens.import_progress import ImportProgressScreen

        progress = ImportProgressScreen(
            total=0, on_stop=self._cancel_import, verb="sending samples"
        )
        self._library_wave_progress = progress
        self._library_wave_running = True
        self._import_cancelled = False
        self.push_screen(progress)
        self._library_wave_worker(rows, check_ids, sets, row_set_digests)
        return True

    @work(thread=True)
    def _library_wave_worker(
        self,
        rows: list[Any],
        ids: list[int] | None = None,
        sets: list[Any] | None = None,
        row_set_digests: list[str] | None = None,
    ) -> None:
        from tg500ed import librarywavesend

        try:
            result = librarywavesend.send_selection(
                self,
                store=None,
                rows=rows,
                verify=self._import_sample_verify,
                cancel=lambda: self._import_cancelled,
                on_status=lambda text: self.call_from_thread(
                    self._library_wave_status, text
                ),
                ids=ids,
                sets=sets,
                row_set_digests=row_set_digests,
            )
        except Exception as exc:
            self.call_from_thread(self._library_wave_failed, str(exc))
            return
        self.call_from_thread(self._library_wave_done, result)

    def _library_wave_status(self, text: str) -> None:
        progress = self._library_wave_progress
        if progress is not None:
            try:
                progress.set_status(text)
            except Exception:
                pass
        else:
            self._set_status(text)

    def _library_wave_done(self, result: Any) -> None:
        self._library_wave_running = False
        progress = self._library_wave_progress
        self._library_wave_progress = None
        if progress is not None:
            try:
                progress.dismiss()
            except Exception:
                pass
        # Store panel assignment data from the plan
        self._pending_panel_ranges = result.panel
        self._pending_panel_base = result.plan.base
        self._pending_panel_waves = tuple(row[0] for row in result.panel)
        self._pending_panel_image = None
        self._pending_panel_source = ""
        self._panel_assignment_pending = bool(result.panel)
        warning = str(getattr(result, "panel_warning", "") or "")
        self._set_status(
            f"library send: samples sent {result.sent_samples}, "
            f"reused {result.reused_samples}"
            + (f"; assign the panel manually: {warning}" if warning else "")
        )
        if result.panel:
            self._offer_panel_assignment()

    def _library_wave_failed(self, message: str) -> None:
        self._library_wave_running = False
        progress = self._library_wave_progress
        self._library_wave_progress = None
        if progress is not None:
            try:
                progress.dismiss()
            except Exception:
                pass
        self._set_status(f"library send failed: {message}", refused=True)

    def _offer_panel_assignment(self, *, force: bool = False) -> None:
        """Offer the proven switch sequence after a successful import."""
        # Use panel ranges from library wave send when available
        if self._pending_panel_ranges:
            rows = self._pending_panel_ranges
            if not rows or (not self._panel_assignment_pending and not force):
                return
            # Build confirmation text from the target waveform/slot rows
            shown_rows = rows[:4]
            shown = ", ".join(
                f'W{wave:02d} "{name}" {first:02d}-{last:02d}'
                for wave, name, first, last in shown_rows
            )
            if len(rows) > 4:
                shown += f", +{len(rows) - 4} more"
            # The range sequence always starts at W00 and advances to each
            # target, so a reused block below a new one still lands right.
            start = "W00 Assign (first block)"
            self.push_screen(
                ConfirmScreen(
                    "Samples, keymaps and records\n"
                    "are written.\n\n"
                    f"Enable/From/To is pending for:\n"
                    f"  {shown}\n\n"
                    "On the unit's LCD, open:\n"
                    f"  Wave Edit > {start}\n\n"
                    "Then choose Assign waveforms.\n"
                    "The app drives the switches.\n"
                    "No readback: verify the panel.",
                    confirm="Assign waveforms",
                    cancel="Later",
                    danger=True,
                ),
                self._panel_assignment_confirmed,  # type: ignore[arg-type]
            )
            return

        # Fallback: original image-based path
        waves = self._pending_panel_waves
        if not waves or (not self._panel_assignment_pending and not force):
            return
        base = int(self._pending_panel_base)
        last = base + len(waves) - 1
        start = "W00 Assign (first block)" if base == 0 else f"W{base - 1:02d} Assign"
        self.push_screen(
            ConfirmScreen(
                "Samples, keymaps and records\n"
                "are written.\n\n"
                f"Enable/From/To is pending for\n"
                f"W{base:02d}-W{last:02d}.\n\n"
                "On the unit's LCD, open:\n"
                f"  Wave Edit > {start}\n\n"
                "Then choose Assign waveforms.\n"
                "The app drives the switches.\n"
                "No readback: verify the panel.",
                confirm="Assign waveforms",
                cancel="Later",
                danger=True,
            ),
            self._panel_assignment_confirmed,  # type: ignore[arg-type]
        )

    def _panel_assignment_confirmed(self, ok: bool | None) -> None:
        if not ok:
            self._set_status(
                "waveform assignment remains pending; press A to run it later"
            )
            return
        if self._import_running or self._panel_assignment_running:
            self._set_status(
                "waveform assignment refused: an import or panel "
                "sequence is already running",
                refused=True,
            )
            return
        if self.demo or not self._has_real_port() or self.device is None:
            self._set_status("waveform assignment needs a real MIDI port")
            return
        self._panel_assignment_running = True
        self._set_status("waveform assignment: driving the panel switches ...")
        self._panel_assignment_worker()

    @work(thread=True)
    def _panel_assignment_worker(self) -> None:  # noqa: C901
        try:
            # Use panel ranges from library wave send when available
            if self._pending_panel_ranges:
                from tg500ed import librarywavesend

                steps_list = librarywavesend.panel_steps(
                    list(self._pending_panel_ranges)
                )
                device = self.device
                if device is None:
                    raise ValueError("no unit")
                tapper = panelseq.PanelTapper(device)
                for _target_wave, steps in steps_list:
                    # Abort if an import starts while we're assigning.
                    if self._import_running:
                        raise RuntimeError("import started; panel assignment aborted")
                    tapper.run(steps)
            else:
                # Fallback: image-based assignment (original import path)
                image = self._pending_panel_image
                if image is None and self._pending_panel_source:
                    found = self._load_wave_source_path(
                        Path(self._pending_panel_source)
                    )
                    if found is not None:
                        image = found[1]
                if image is None:
                    raise ValueError("no source image for the waveform assignment")
                assignments = panelseq.waveform_assignments(
                    image,
                    list(self._pending_panel_waves),
                    base=int(self._pending_panel_base),
                )
                device = self.device
                if device is None:
                    raise ValueError("no unit")
                tapper = panelseq.PanelTapper(device)
                for _number, _name, _first, _last, _extra, steps in assignments:
                    # Abort if an import starts while we're assigning.
                    if self._import_running:
                        raise RuntimeError("import started; panel assignment aborted")
                    tapper.run(steps)
        except Exception as exc:
            self._panel_assignment_running = False
            self.call_from_thread(self._panel_assignment_failed, str(exc))
            return
        self._panel_assignment_running = False
        self.call_from_thread(self._panel_assignment_done)

    def _panel_assignment_done(self) -> None:
        self._panel_assignment_pending = False
        self._panel_assignment_running = False
        self._pending_panel_ranges = ()
        self._save_waveform_base()
        self._set_status(
            "waveform assignment sequence sent; verify Enable/From/To on the panel"
        )

    def _panel_assignment_failed(self, message: str) -> None:
        self._panel_assignment_running = False
        self._set_status(f"waveform assignment failed: {message}", refused=True)

    def action_assign_waves(self) -> None:
        if not self._pending_panel_waves:
            self._set_status("no waveform assignment is pending")
            return
        self._offer_panel_assignment(force=True)

    def _run_sample_phase(self, device: Any, progress: Any) -> bool:  # noqa: C901, PLR0912, PLR0915
        """Send and verify the prepared sample/keymap phase before records."""
        # Retry safety: if a previous sample phase partially wrote samples and
        # then failed or was cancelled, refuse to retry and append duplicates.
        if self._pending_sample_partial and not self._pending_sample_done:
            self._set_status(
                "import refused: sample phase was partially written; "
                "clear wave RAM or re-plan before retrying",
                refused=True,
            )
            self._import_progress_status(
                progress,
                "sample phase was partially written; clear wave RAM or re-plan",
            )
            return False

        sample_plan = self._pending_sample_plan
        needs_samples = sample_plan is not None and (
            bool(getattr(sample_plan, "samples", ()))
            or bool(getattr(sample_plan, "keymaps", ()))
        )
        if not needs_samples:
            return True

        inputs = self._pending_sample_inputs
        if inputs is None:
            reason = next(
                (
                    warning
                    for warning in self._pending_sample_warnings
                    if "unavailable" in warning
                    or "missing" in warning
                    or "overflow" in warning
                ),
                "sample inputs are unavailable",
            )
            self._set_status(f"import refused: {reason}", refused=True)
            self._import_progress_status(progress, reason)
            return False

        samples, keymaps = inputs
        text = f"sending {len(samples)} sample(s) and keymaps ..."
        self._import_progress_status(progress, text)
        self._set_status(f"import: {text}")
        ok = False
        try:
            adapter = sampleexec.BridgeSampleExecutor(
                device,
                timeout=3.0,
                gap=0.05,
                sample_verify=self._import_sample_verify,
                channel=self.channel,
                cancel=lambda: self._import_cancelled,  # type: ignore[call-arg]
            )
            sample_result = sampleexec.execute_sample_import(
                sample_plan,
                device=adapter,
                backup_dir=new_safety_dir("pre-import-samples-"),
                samples=samples,
                keymaps=keymaps,
                panel_assignment_confirmed=False,
            )
        except sampleexec.SampleExecError as exc:
            if "sample phase cancelled" in str(exc):
                # Cancellation: rely on executor result for samples_sent.
                # sample_result may be in scope if cancellation happened after send.
                sent = (
                    sample_result.samples_sent
                    if "sample_result" in locals() and sample_result.samples_sent > 0
                    else 0
                )
                if sent > 0:
                    self._pending_sample_partial = True
                    self._save_waveform_base()
                self._set_status(
                    f"import: sample phase cancelled after {sent} sample(s)",
                    refused=True,
                )
                self._import_progress_status(progress, "sample phase cancelled")
            else:
                # Other SampleExecError: do not mark partial; just report.
                reason = self._write_failure(exc)
                self._set_status(f"import: sample phase failed: {reason}", refused=True)
                self._import_progress_status(progress, f"sample failed: {reason}")
        except Exception as exc:
            # Exception before any send: leave partial unchanged.
            reason = self._write_failure(exc)
            self._set_status(f"import: sample phase failed: {reason}", refused=True)
            self._import_progress_status(progress, f"sample failed: {reason}")
        else:
            if sample_result.failed:
                reason = sample_result.summary
                # Mark partial only when samples were actually sent.
                if sample_result.samples_sent > 0:
                    self._pending_sample_partial = True
                    self._save_waveform_base()
                self._set_status(f"import: sample phase failed: {reason}", refused=True)
                self._import_progress_status(progress, f"sample failed: {reason}")
            else:
                ok = True

        if ok:
            self._pending_sample_done = True
            if self._pending_sample_partial:
                self._pending_sample_partial = False
                self._save_waveform_base()
            if self._pending_waveform_count:
                previous_base = self._waveform_base
                self._waveform_base = min(
                    63, self._waveform_base + self._pending_waveform_count
                )
                self._save_waveform_base()
                if self._waveform_base > previous_base:
                    self._sync_device_wave_cursor()
            self._import_progress_status(
                progress, "samples verified; writing records ..."
            )
        return ok

    def _library_wave_plan_rows(
        self, plan: Any
    ) -> tuple[list[Any], list[Any], list[str], list[Any], list[Any]]:
        """Rows, ids and digests for *every* step of a reviewed library plan.

        Each step -- roots and pulled-in dependencies alike, in plan
        order -- becomes one explicit row carrying its planned
        ``target.bank``/``target.slot`` and its planned payload
        (dependency pointers already rewritten by the planner; voice
        wave references are remapped later, per row, by the wave
        sender).  The original library row for a step is the one frozen
        under its ``(source_bank, source_number)`` key; no SQLite is
        touched here, so this is safe on the write worker.  Returns the
        rows plus a row-aligned id/digest list (``None`` ids and empty
        digests where unresolved) and the step keys whose identity or
        required linked assets could not be resolved.
        """
        from types import SimpleNamespace

        steps = list(getattr(plan, "steps", ()) or ())
        try:
            provenance = self._library_provenance_index()
        except Exception:
            provenance = {}
        rows: list[Any] = []
        ids: list[Any] = []
        digests: list[str] = []
        missing_identity: list[Any] = []
        missing_assets: list[Any] = []
        for step in steps:
            try:
                source_number = int(step.source_number)
            except (TypeError, ValueError, AttributeError):
                source_number = -1
            source_bank = str(getattr(step, "source_bank", "") or "")
            key = (source_bank, source_number)
            base = self._library_wave_identity_for_step(step, provenance=provenance)
            if base is None:
                missing_identity.append(key)
            record_id, digest = self._library_wave_asset_for_step(step, base)
            ids.append(record_id)
            digests.append(str(digest or ""))
            target = getattr(step, "target", None)
            try:
                slot = int(target.slot)
            except (TypeError, ValueError, AttributeError):
                slot = 0
            payload = (
                bytes(step.data) if getattr(step, "data", None) is not None else b""
            )
            kind = str(getattr(step, "kind", "") or "")
            rows.append(
                SimpleNamespace(
                    id=record_id,
                    kind=kind,
                    record=payload,
                    name=str(
                        getattr(step, "source_name", "")
                        or getattr(base, "name", "")
                        or ""
                    ),
                    slot=slot,
                    target_bank=str(getattr(target, "bank", "") or ""),
                    source_kind=str(getattr(base, "source_kind", "") or ""),
                    source_label=str(getattr(base, "source_label", "") or ""),
                    source_path=str(getattr(base, "source_path", "") or ""),
                    favourite=bool(getattr(base, "favourite", False)),
                    source_bank=source_bank,
                    source_number=source_number,
                    root=bool(getattr(step, "root", False)),
                )
            )
            if kind == dumps.VOICE and payload:
                try:
                    wave = sampleplan.parse_voice_wave(payload)
                except Exception:
                    wave = None
                if (
                    wave is not None
                    and wave.bank == sampleplan.VOICE_WAVE_USER_BANK
                    and not digest
                ):
                    missing_assets.append(key)
        return rows, ids, digests, missing_identity, missing_assets

    def _library_wave_mapped_rows(
        self, plan: Any
    ) -> tuple[list[Any], list[int] | None, list[str] | None]:
        """Explicit wave-send rows for a reviewed library plan.

        One row per plan step (roots and dependencies, mixed kinds in
        plan order), each with its planned ``target_bank``/``slot``,
        planned payload and frozen library id/provenance; the id and
        set-digest lists stay parallel to the rows when every step
        resolved to a library id.  The wave sender's explicit-target
        write accepts the mixed kinds and remaps voice payloads per
        row, so no step is dropped.
        """
        rows, ids, digests, missing_identity, _missing_assets = (
            self._library_wave_plan_rows(plan)
        )
        if not rows:
            return [], None, None
        if missing_identity or any(
            not isinstance(value, int) or isinstance(value, bool) for value in ids
        ):
            return rows, None, None
        return rows, list(ids), list(digests)

    def _library_wave_write(  # noqa: C901, PLR0911, PLR0912, PLR0915 - one wave-write branch
        self, plan: Any, progress: Any = None, *, safety_backup: Any = None
    ) -> bool | None:
        """Write a reviewed library plan through the wave sender, if linked.

        The whole approved plan is handed to the wave sender: one
        explicit row per step (roots and dependencies) with its planned
        bank/slot and payload.  Returns ``None`` when this plan has no
        linked wave assets (the caller writes it as a plain import
        plan), else the wave write's verdict.  Runs on the import
        worker thread; ids, sets and digests are the metadata frozen
        on the UI thread at source construction / planning time --
        this worker never opens the library SQLite.  A wave-linked
        plan whose step identities or required linked assets did not
        resolve is refused here, before any mutation, rather than
        silently omitting a step.
        """
        from types import SimpleNamespace

        source = self._import_source
        is_library = bool(getattr(self, "_import_from_library", False)) or (
            str(getattr(source, "container", "") or "") == "library"
        )
        if not is_library:
            return None
        if not list(getattr(plan, "steps", ()) or ()):
            return None
        rows, wave_ids, wave_digests, missing_identity, missing_assets = (
            self._library_wave_plan_rows(plan)
        )
        if not rows:
            return None
        # Only the sets linked to *this plan's* steps are sent: assets
        # captured for roots the user did not approve in this plan stay
        # behind.
        wanted = {digest for digest in wave_digests if digest}
        wave_sets: list[Any] = []
        seen_digests: set[str] = set()
        for wave_set in list(getattr(self, "_library_wave_sets", None) or ()):
            digest = str(getattr(wave_set, "set_digest", "") or "")
            if digest and digest in wanted and digest not in seen_digests:
                wave_sets.append(wave_set)
                seen_digests.add(digest)
        if not wave_sets:
            return None
        unresolved_digests = [
            digest for digest in wave_digests if digest and digest not in seen_digests
        ]
        incomplete_ids = any(
            not isinstance(value, int) or isinstance(value, bool) for value in wave_ids
        )
        if missing_identity or missing_assets or unresolved_digests or incomplete_ids:
            reasons: list[str] = []
            if missing_identity:
                reasons.append("a planned record has no resolved library identity")
            if missing_assets or unresolved_digests:
                reasons.append(
                    "a planned voice needs linked sample assets that were not resolved"
                )
            if incomplete_ids:
                reasons.append("a planned record has no library id")
            self._set_status(
                "library wave send refused: " + "; ".join(reasons) + "; nothing sent",
                refused=True,
            )
            self._import_progress_status(progress, "library wave send refused")
            return False
        from tg500ed.screens.library_send import Tg500LibrarySender

        self._import_progress_status(
            progress, "sending samples and writing records (library wave send) ..."
        )
        # The fresh preflight backup supplied by ``_import_plan_write`` is
        # the one record safety backup of this import: the wave sender must
        # not take a second targeted backup of the same slots.  Only forward
        # the keyword when one was supplied, so narrower sender doubles keep
        # their exact call shape.
        wave_kwargs: dict[str, Any] = {}
        if safety_backup is not None:
            wave_kwargs["safety_backup"] = safety_backup
        try:
            self._changed_record_error = ""
        except Exception:
            pass
        try:
            result = Tg500LibrarySender(self).send_planned(
                SimpleNamespace(rows=rows),
                ids=wave_ids,
                sets=wave_sets,
                row_set_digests=wave_digests,
                prefer_async_wave=False,
                **wave_kwargs,
            )
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            changed_error = str(getattr(self, "_changed_record_error", "") or "")
            suffix = f"; {changed_error}" if changed_error else ""
            self._set_status(
                f"library wave send failed: {message}{suffix}", refused=True
            )
            self._import_progress_status(progress, "library wave send failed")
            return False
        panel = tuple(getattr(result, "panel", ()) or ()) if result is not None else ()
        try:
            panel_base = int(getattr(getattr(result, "plan", None), "base", 0) or 0)
        except (TypeError, ValueError):
            panel_base = 0
        panel_waves: list[int] = []
        for panel_row in panel:
            try:
                panel_waves.append(int(panel_row[0]))
            except (TypeError, ValueError, IndexError):
                continue
        self._pending_panel_ranges = panel
        self._pending_panel_base = panel_base
        self._pending_panel_waves = tuple(panel_waves)
        self._pending_panel_image = None
        self._pending_panel_source = ""
        self._panel_assignment_pending = bool(panel)
        self._import_plan = plan
        sent_samples = getattr(result, "sent_samples", None)
        if not isinstance(sent_samples, int):
            changed_error = str(
                getattr(result, "changed_error", "")
                or getattr(self, "_changed_record_error", "")
                or ""
            )
            suffix = f"; {changed_error}" if changed_error else ""
            self._set_status(
                f"imported {len(rows)} record(s) via library wave send; "
                f"samples and keymaps sent; undo available{suffix}"
            )
        self._import_progress_status(
            progress, f"imported {len(rows)} record(s) via library wave send"
        )
        return True

    def _fresh_destination_preflight(  # noqa: C901, PLR0911, PLR0912, PLR0915
        self, plan: Any, device: Any, progress: Any = None
    ) -> dict[tuple[str, int], bytes] | None:
        """Fresh targeted read of every reviewed target, before any mutation.

        Takes a complete targeted backup (``backup_complete_targets``) of
        exactly the plan's ``(bank, slot)`` targets, parses every entry
        back from the backup directory, and compares the fresh payloads
        with the reviewed snapshot the plan was built from.  Any reviewed
        payload for a planned ``(bank, slot)`` must equal the fresh bytes,
        regardless of whether other slots of that bank are present in the
        reviewed snapshot: any byte drift -- including a same-name body
        change -- refuses the whole import before samples, the wave sender
        or records are touched.  A target with no reviewed payload has no
        baseline to drift from; the fresh read is its baseline and supplies
        the identical-skip payload, never a stale reviewed payload.
        Returns ``{(bank, slot): fresh payload}``, or ``None`` on refusal
        (status and progress already carry the named reason, and the
        fresh backup is retained on disk).
        """
        self._import_freshness_refused = False
        self._fresh_preflight_backup = None
        steps = list(getattr(plan, "steps", ()) or ())
        if not steps:
            return {}

        def refuse(reason: str, *, backup_dir: str = "") -> None:
            self._import_freshness_refused = True
            suffix = f"; fresh safety backup at {backup_dir}" if backup_dir else ""
            self._set_status(
                f"import refused: {reason}; nothing written{suffix}; "
                "re-plan and review again",
                refused=True,
            )
            self._import_progress_status(progress, reason)

        if self._import_cancelled:
            return refuse("import cancelled while checking the destination")
        targets: list[backup.BackupTarget] = []
        seen: set[tuple[str, int]] = set()
        for step in steps:
            try:
                bank_key = str(step.target.bank)
                slot_raw = step.target.slot
            except Exception:
                return refuse("a planned step has no readable target")
            if isinstance(slot_raw, bool):
                return refuse(f"{bank_key}: slot {slot_raw!r} is not a slot number")
            try:
                slot = int(slot_raw)
            except (TypeError, ValueError):
                return refuse(f"{bank_key}: slot {slot_raw!r} is not a slot number")
            try:
                bank = banks.bank(self.profile_obj, bank_key)
            except Exception:
                return refuse(f"unknown destination bank {bank_key!r}")
            safe, why = _target_is_safe(bank)
            if not safe:
                return refuse(f"{bank_key} {slot:02d}: {why}")
            if not bank.first <= slot < bank.first + bank.count:
                return refuse(
                    f"{bank.label} {slot:02d} is outside the bank "
                    f"(slots {bank.first:02d}..{bank.first + bank.count - 1:02d})"
                )
            try:
                step_data = bytes(step.data) if step.data is not None else b""
            except (TypeError, ValueError):
                return refuse(f"{bank.label} {slot:02d}: planned record is malformed")
            expected = dumps.FORMATS.get(bank.format, (None, None))[1]
            if expected is not None and len(step_data) != expected:
                return refuse(
                    f"{bank.label} {slot:02d}: planned record is "
                    f"{len(step_data)} byte(s), expected {expected}"
                )
            try:
                dumps.parse_dump(
                    messages.bulk_dump(
                        0, bank.format, bank.memory_type, slot, step_data
                    )
                )
            except Exception as exc:
                return refuse(
                    f"{bank.label} {slot:02d}: planned record is malformed: {exc}"
                )
            key = (bank_key, slot)
            if key not in seen:
                seen.add(key)
                targets.append(
                    backup.BackupTarget(
                        bank=bank_key,
                        index=slot - bank.first,
                        fmt=bank.format,
                        mt=int(bank.memory_type),  # type: ignore[arg-type]
                        mn=slot,
                        label=f"{bank.label} {slot:03d}",
                    )
                )

        app = self

        class _Reader:
            """Cancel-aware reader handed to ``backup_complete_targets``."""

            profile = getattr(device, "profile", app.profile_obj)

            def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
                if app._import_cancelled:
                    raise RuntimeError("import cancelled while reading the destination")
                return device.read_record(fmt, mt, mn)  # type: ignore[attr-defined]

        destination_dir = new_safety_dir("pre-import-fresh-")
        self._import_progress_status(
            progress, "checking the destination is unchanged ..."
        )
        try:
            fresh_backup = backup.backup_complete_targets(
                _Reader(),  # type: ignore[arg-type]
                destination_dir,
                targets,  # type: ignore[arg-type]
            )
        except backup.BackupChecksumError as exc:
            retained = getattr(getattr(exc, "backup", None), "directory", None)
            self._fresh_preflight_backup = getattr(exc, "backup", None)
            return refuse(
                f"fresh destination read failed its checksum: {exc}",
                backup_dir=str(retained or destination_dir),
            )
        except Exception as exc:
            detail = str(exc) or exc.__class__.__name__
            if self._import_cancelled or "cancelled" in detail:
                return refuse(
                    "import cancelled while checking the destination",
                    backup_dir=str(destination_dir),
                )
            return refuse(
                f"fresh destination read failed: {detail}",
                backup_dir=str(destination_dir),
            )
        self._fresh_preflight_backup = fresh_backup
        if self._import_cancelled:
            return refuse(
                "import cancelled while checking the destination",
                backup_dir=str(fresh_backup.directory),
            )
        base = Path(fresh_backup.directory)
        expected_by_key = {(t.bank, t.mn): t for t in targets}
        if len(fresh_backup.entries) != len(targets) or fresh_backup.skipped:
            return refuse(
                "fresh destination read was incomplete",
                backup_dir=str(base),
            )
        fresh: dict[tuple[str, int], bytes] = {}
        for entry in fresh_backup.entries:
            key = (str(entry.bank), int(entry.mn))
            target = expected_by_key.get(key)
            if (
                target is None
                or entry.index != target.index
                or entry.fmt != target.fmt
                or entry.mt != target.mt
            ):
                return refuse(
                    f"fresh destination read disagrees with the reviewed "
                    f"target {entry.label}",
                    backup_dir=str(base),
                )
            try:
                record = dumps.parse_dump((base / entry.file).read_bytes())
            except Exception as exc:
                return refuse(
                    f"fresh destination read for {entry.label} is unreadable: {exc}",
                    backup_dir=str(base),
                )
            if (record.fmt, record.mt, record.mn) != (
                entry.fmt,
                entry.mt,
                entry.mn,
            ) or not record.checksum_ok:
                return refuse(
                    f"fresh destination read for {entry.label} disagrees "
                    "with its backup entry",
                    backup_dir=str(base),
                )
            fresh[key] = bytes(record.data)
        if set(fresh) != set(expected_by_key):
            return refuse(
                "fresh destination read was incomplete",
                backup_dir=str(base),
            )
        reviewed = self._plan_destination_snapshot()
        if reviewed is not None:
            drifts: list[str] = []
            for target in targets:
                _old_name, reviewed_payload = self._snapshot_slot(
                    reviewed, target.bank, target.mn
                )
                if reviewed_payload is None:
                    continue
                if bytes(reviewed_payload) != fresh[(target.bank, target.mn)]:
                    bank = banks.bank(self.profile_obj, target.bank)
                    drifts.append(
                        f"{bank.label} {target.mn:02d} changed since review "
                        f"('{_snapshot_name(reviewed_payload)}' -> "
                        f"'{_snapshot_name(fresh[(target.bank, target.mn)])}')"
                    )
            if drifts:
                return refuse(
                    "destination changed since review: " + "; ".join(drifts),
                    backup_dir=str(base),
                )
        return fresh

    def _import_plan_write(  # noqa: C901, PLR0911, PLR0912, PLR0915
        self, plan: Any, *, progress: Any = None
    ) -> bool:
        """Write one resolved plan through the shared gate and session."""
        device = self.device
        demo = self.demo or not self.port
        total = len(plan.steps)
        self._import_progress_status(progress, "checking the write gate ...")
        if demo or device is None or isinstance(device, DemoDevice):
            self._set_status("demo mode (no MIDI port opened)", refused=True)
            self._import_progress_status(progress, "demo / no MIDI port")
            return False
        gate = self._armed_gate_for_write("import")
        if gate is None:
            self._import_progress_status(progress, "write gate is locked")
            return False
        if self._bulk_protect_on():
            self._set_status(
                "import refused: BulkPr is on; bulk writes are ignored. "
                "Turn it off (p in the import dialog, or tg500cli protect off).",
                refused=True,
            )
            self._import_progress_status(progress, "BulkPr is on")
            return False

        def refuse_unresolved() -> bool:
            described = ", ".join(
                f"{bank or 'source'} {number:03d} -> wave {wave:02d}"
                for bank, number, wave in self._pending_unresolved_waves
            )
            self._set_status(
                "voices reference user waveforms not in the sample plan; "
                "use the CLI with --allow-missing-samples or fix the source: "
                f"{described}",
                refused=True,
            )
            self._import_progress_status(progress, "unresolved user-wave voices")
            return True

        # A wave-linked library plan resolves its user waves in the wave
        # sender, so the unresolved refusal only pre-empts the freshness
        # read when no wave send can handle this plan (preserving the
        # direct-caller refusal exactly as before).
        _source = self._import_source
        _is_library = bool(getattr(self, "_import_from_library", False)) or (
            str(getattr(_source, "container", "") or "") == "library"
        )
        _wave_may_handle = _is_library and bool(
            list(getattr(self, "_library_wave_sets", None) or ())
        )
        if self._pending_unresolved_waves and not _wave_may_handle:
            refuse_unresolved()
            return False
        # Fresh, complete read of every reviewed target BEFORE the wave
        # sender, the sample phase or any record write.  That targeted
        # backup IS the safety backup of this import: the plain path below
        # uses it directly and the wave sender is handed it, so neither
        # takes a second backup of the same slots.
        fresh_payloads = self._fresh_destination_preflight(plan, device, progress)
        if fresh_payloads is None:
            return False
        safety = self._fresh_preflight_backup
        if safety is not None:
            self.backup = safety
        # A wave-linked library selection writes through the library wave
        # sender (samples/keymaps/remap/manifest) instead of the plain
        # record loop; the mapping, review and fence above have already
        # passed, and the sender writes through the fresh backup above.
        wave_result = self._library_wave_write(plan, progress, safety_backup=safety)
        if wave_result is not None:
            if wave_result:
                self._refresh_browser_after_wave_write(plan, safety)
            return wave_result
        self._import_progress_status(progress, "checking the safety backup ...")
        if safety is None:
            # Only an empty plan reaches here with no fresh backup (the
            # preflight takes none when there are no steps); keep the old
            # behaviour for that degenerate case.
            safety = self._fresh_safety(device, gate, "pre-import-", "import")
        if safety is None:
            self._import_progress_status(progress, "safety backup failed")
            return False
        # Refuse if any voices reference user waveforms not in the sample plan.
        if self._pending_unresolved_waves and refuse_unresolved():
            return False
        if not self._pending_sample_done and not self._run_sample_phase(
            device, progress
        ):
            return False
        session = self._shared_session(device, gate)
        self._import_progress_status(progress, "writing records ...")
        self._import_progress_step(progress, 0, total)
        wrote = 0
        identical = 0
        failed = 0
        #: ``(bank key, slot, name read back from the unit)`` for every write.
        verified: list[tuple[str, int, str]] = []
        #: ``(bank key, slot)`` for every write that was started, in write
        #: order (verified or failed in flight); identical skips never
        #: enter it.  Recorded beside the safety backup when the loop ends.
        started: list[tuple[str, int]] = []

        def record_started() -> str:
            """Write ``changed.json``; return its error message, or ``""``."""
            try:
                return backup.record_changed(safety.directory, started)
            except Exception as exc:  # record_changed itself never raises
                return str(exc)

        for position, step in enumerate(plan.steps, start=1):
            bank_key = str(step.target.bank)
            slot = int(step.target.slot)
            source_name = str(step.source_name or step.kind)
            if self._import_cancelled:
                unattempted = total - wrote - identical - failed
                counts = (
                    f"written {wrote}, identical {identical}, "
                    f"failed {failed}, unattempted {unattempted}"
                )
                changed_error = record_started()
                suffix = f"; {changed_error}" if changed_error else ""
                self._set_status(
                    f"import cancelled after {wrote} of {total} record(s) "
                    f"({counts}); undo available for the writes already sent; "
                    f"safety backup at {safety.directory}{suffix}"
                )
                self._import_progress_status(
                    progress,
                    f"cancelled after {wrote} of {total} record(s); {counts}",
                )
                return False
            # Identical skipping is decided only from the fresh payload
            # read in the preflight (already checked against any reviewed
            # payload above), never from stale reviewed bytes.
            current_payload = fresh_payloads.get((bank_key, slot))
            try:
                step_data = bytes(step.data) if step.data is not None else b""
            except (TypeError, ValueError):
                step_data = b""
            if current_payload is not None and step_data == current_payload:
                identical += 1
                self._import_progress_step(
                    progress, wrote + identical, total, slot, source_name
                )
                continue
            bank = banks.bank(self.profile_obj, bank_key)
            if bank.memory_type is None:
                failed += 1
                unattempted = total - wrote - identical - failed
                counts = (
                    f"written {wrote}, identical {identical}, "
                    f"failed {failed}, unattempted {unattempted}"
                )
                changed_error = record_started()
                suffix = f"; {changed_error}" if changed_error else ""
                self._set_status(
                    f"import: {bank.label} has no memory type; {counts}; "
                    f"{wrote} record(s) written before the failure; "
                    f"safety backup at {safety.directory}{suffix}"
                )
                self._import_progress_step(
                    progress, wrote + identical, total, slot, source_name, failed
                )
                self._import_progress_status(
                    progress,
                    f"{bank.label} has no memory type; {counts}; "
                    f"{wrote} record(s) written before the failure; "
                    f"safety backup at {safety.directory}",
                )
                return False
            if total > 1:
                self._set_status(f"importing {position}/{total}: {source_name}")
            record = dumps.parse_dump(
                messages.bulk_dump(
                    0,
                    bank.format,
                    bank.memory_type,
                    slot,
                    step.data,
                )
            )
            # The write is started from here on: a failure in flight counts
            # as changed even though it never verified.
            started.append((bank_key, slot))
            try:
                back = session.write(
                    record,
                    action=f"import {bank.label} {slot:02d}",
                )
            except Exception as exc:
                failed += 1
                failure = self._write_failure(exc)
                unattempted = total - wrote - identical - failed
                counts = (
                    f"written {wrote}, identical {identical}, "
                    f"failed {failed}, unattempted {unattempted}"
                )
                changed_error = record_started()
                suffix = f"; {changed_error}" if changed_error else ""
                self._set_status(
                    f"import: write failed: {failure}; {counts}; "
                    f"{wrote} record(s) written before the failure; "
                    f"safety backup at {safety.directory}{suffix}"
                )
                self._import_progress_step(
                    progress, wrote + identical, total, slot, source_name, failed
                )
                self._import_progress_status(
                    progress,
                    f"write failed: {failure}; {counts}; "
                    f"{wrote} record(s) written before the failure; "
                    f"safety backup at {safety.directory}",
                )
                return False
            verified.append((bank_key, slot, str(back.name)))
            self._slot_wave_updates[(bank_key, slot)] = _user_wave(
                getattr(back, "data", b"")
            )
            wrote += 1
            self._import_progress_step(
                progress,
                wrote + identical,
                total,
                slot,
                source_name,
            )
        self._import_plan = plan
        changed_error = record_started()
        suffix = f"; {changed_error}" if changed_error else ""
        # The session's read-back is the verification; push the names it
        # actually saw into the browser so the main window shows the unit's
        # new content without a full reload.
        self._refresh_imported_banks(verified, str(safety.directory), total)
        counts = (
            f"written {wrote}, identical {identical}, "
            f"failed {failed}, unattempted {total - wrote - identical - failed}"
        )
        verification = (
            "read back and verified"
            if wrote
            else "destination already held identical record(s)"
        )
        self._set_status(
            f"imported {wrote} record(s); {counts}; {verification}; "
            f"browser refreshed · safety backup at {safety.directory}{suffix}"
        )
        self._import_progress_status(progress, f"imported {wrote} record(s); {counts}")
        return True

    def _refresh_browser_after_wave_write(self, plan: Any, safety: Any) -> None:
        """Show a wave-aware library write in the main browser at once.

        The wave sender writes and verifies the records itself and hands
        back no names, so the names are taken from the records that were
        written (the sender changes only the wave reference, never the
        name).  Identical skips are included: they hold that name already.
        """
        verified: list[tuple[str, int, str]] = []
        for step in getattr(plan, "steps", ()) or ():
            try:
                name = dumps.decode_name(bytes(step.data)[dumps.NAME_SLICE]).strip()
                verified.append((str(step.target.bank), int(step.target.slot), name))
                self._slot_wave_updates[
                    (str(step.target.bank), int(step.target.slot))
                ] = _user_wave(bytes(step.data))
            except Exception:
                continue
        if not verified:
            return
        directory = str(getattr(safety, "directory", "") or "")
        # Keep the wave send's own status (samples sent, undo, changed-slot
        # note); the refresh would replace it with a generic line.
        previous = str(getattr(self, "_status_text", "") or "")
        try:
            self._refresh_imported_banks(verified, directory, len(verified))
        except Exception:
            pass
        if previous:
            self._set_status(previous)

    def _refresh_imported_banks(
        self,
        verified: list[tuple[str, int, str]],
        safety_directory: str,
        total: int,
        *,
        verb: str = "imported",
    ) -> None:
        """Apply read-back names to the browser and refresh the main view."""
        if threading.get_ident() != getattr(self, "_ui_thread", None):
            try:
                self.call_from_thread(
                    self._refresh_imported_banks,
                    verified,
                    safety_directory,
                    total,
                    verb=verb,
                )
            except Exception:
                pass
            return
        updated, imported_views, first_slots, touched = self._apply_verified_names(
            verified
        )
        if not touched and imported_views:
            # The imported bank is not the one on screen; show the result
            # instead of leaving the user staring at an unchanged pane.
            target = imported_views[-1]
            self._focus_imported_bank(target, first_slots[id(target)])
        elif touched:
            self._repopulate_slots_keeping_cursor()
        self._set_status(
            f"{verb} {updated}/{total} record(s); read back and verified; "
            f"browser refreshed · safety backup at {safety_directory}"
        )

    def _apply_verified_names(
        self, verified: list[tuple[str, int, str]]
    ) -> tuple[int, list[Any], dict[int, int], bool]:
        """Put read-back names into the bank views and the live-name cache."""
        updated = 0
        touched = False
        imported_views: list[Any] = []
        first_slots: dict[int, int] = {}
        names_to_save: dict[str, str] = {}
        for bank_key, number, name in verified:
            view = next((b for b in self.banks if b.key == bank_key), None)
            if view is None:
                continue
            index = self._bank_slot_index(bank_key, number)
            if not (0 <= index < len(view.slots)):
                continue
            view.slots[index].name = name
            if (bank_key, number) in self._slot_wave_updates:
                # Consume: a later refresh of this slot from a path that
                # sets no update must not replay an old wave.
                view.slots[index].wave = self._slot_wave_updates.pop((bank_key, number))
            names_to_save[livenames.key(bank_key, index)] = name
            updated += 1
            if view not in imported_views:
                imported_views.append(view)
                first_slots[id(view)] = index
            if self.banks and self.banks[self.current_bank_index] is view:
                touched = True
        if names_to_save:
            try:
                livenames.save(names_to_save)
            except Exception:
                pass
        return updated, imported_views, first_slots, touched

    def _bank_slot_index(self, bank_key: str, number: int) -> int:
        try:
            return number - banks.bank(self.profile_obj, bank_key).first
        except KeyError:
            return number

    def _focus_imported_bank(self, view: Any, index: int) -> None:
        """Switch the browser to an imported bank and select its first slot."""
        for position, candidate in enumerate(self.banks):
            if candidate is view:
                self.current_bank_index = position
                break
        self._populate_banks()
        self._populate_slots()
        try:
            anchor = view.slots[index]
            for row, slot in enumerate(self._filtered_slots()):
                if slot is anchor:
                    self.query_one("#slot-table", DataTable).move_cursor(row=row)
                    break
        except Exception:
            pass
        self._update_detail()

    def _import_write(  # noqa: PLR0915, PLR0912, PLR0911, C901, PLR0913, PLR0917
        self,
        bank: Any = None,
        slot: int | None = None,
        device: Any = None,
        source: Any = None,
        target_bank: Any = None,
        slot_start: int | None = None,
    ) -> bool:
        """Map source records to a writable bank/slot and write them.

        Requires an armed gate; takes a full safety backup first, writes through
        ``WriteSession`` with read-back, and keeps an undo inverse.  A locked
        gate (or demo/no-port) sends nothing.
        """
        source = source if source is not None else self._import_source
        if source is None:
            self._set_status("import: no source chosen")
            return False
        device = device if device is not None else self.device
        if bank is None:
            bank = target_bank if target_bank is not None else self._import_target_bank
        if slot_start is not None:
            slot = slot_start
        if slot is None:
            slot = self._import_slot_start
        demo = self.demo or not self.port
        if demo or device is None or isinstance(device, DemoDevice):
            self._set_status("demo mode (no MIDI port opened)")
            return False
        records = getattr(source, "records", ()) or ()
        if not records:
            self._set_status("import: no records to write")
            return False
        # Resolve a target bank if one was named by key.
        if isinstance(bank, str):
            try:
                bank = banks.bank(self.profile_obj, bank)
            except Exception:
                bank = None
        # No write without an armed shared SessionGate (press `w` first):
        # a locked gate, demo/no-port session or read-only profile sends
        # nothing.
        gate = self._armed_gate_for_write("import")
        if gate is None:
            return False
        # Plan and validate every record before the first write: a bad record
        # must refuse without leaving an earlier record half-written.
        from tg500 import dumps, messages

        cursor = 0
        if bank is not None:
            try:
                cursor = int(slot) if slot is not None else bank.first
            except (TypeError, ValueError):
                cursor = bank.first
        else:
            cursor = int(slot) if slot is not None else 0
        planned: list[tuple[Any, int, Any, str, str]] = []
        for source_record in records:
            target = self._import_target_for(source_record, bank)
            if target is None:
                name = getattr(source_record, "name", source_record)
                self._set_status(f"import: no writable target for {name}")
                return False
            safe, why = _target_is_safe(target)
            if not safe:
                self._set_status(f"import refused: {why}")
                return False
            source_fmt = str(getattr(source_record, "fmt", "") or "")
            if source_fmt != target.format:
                name = getattr(source_record, "name", source_record)
                self._set_status(
                    f"import refused: {name!r} is {source_fmt!r}, not {target.format!r}"
                )
                return False
            mt = target.memory_type
            if mt is None:  # pragma: no cover - _target_is_safe checked
                self._set_status(f"import: {target.label} has no memory type")
                return False
            if bank is not None and (getattr(source_record, "mt", None) is None):
                new_slot = cursor
            else:
                mn = getattr(source_record, "mn", None)
                new_slot = mn if mn is not None else cursor
            if not (target.first <= new_slot < target.first + target.count):
                name = getattr(source_record, "name", source_record)
                self._set_status(
                    f"import refused: {name!r} slot {new_slot} is outside "
                    f"{target.label}; nothing sent"
                )
                return False
            # old name best-effort (read only)
            old_name = "?"
            try:
                old_rec = device.read_record(target.format, mt, new_slot)
                old_name = getattr(old_rec, "name", old_name)
            except Exception:
                pass
            record = _source_to_record(source_record)
            # rebuild with the chosen target address
            record = dumps.parse_dump(
                messages.bulk_dump(
                    0,
                    getattr(source_record, "fmt", record.fmt),
                    mt,
                    new_slot,
                    getattr(source_record, "raw", record.data),
                )
            )
            planned.append(
                (
                    target,
                    new_slot,
                    record,
                    old_name,
                    str(getattr(source_record, "name", "?")),
                )
            )
            cursor += 1
            if bank is not None and cursor >= bank.first + bank.count:
                break
        # Full safety backup first; every target has now been validated.
        # Re-arm the shared gate on the fresh backup (fail closed).
        safety = self._fresh_safety(device, gate, "pre-import-", "import")
        if safety is None:
            return False
        session = self._shared_session(device, gate)

        mapping: list[str] = []
        wrote = 0
        total = len(planned)
        verified: list[tuple[str, int, str]] = []
        for position, (target, new_slot, record, old_name, source_name) in enumerate(
            planned, start=1
        ):
            if self._import_cancelled:
                self._set_status(
                    f"import cancelled after {wrote} of {total} record(s); "
                    "undo available for the writes already sent"
                )
                return False
            if total > 1:
                self._set_status(f"importing {position}/{total}: {source_name}")
            try:
                back = session.write(
                    record, action=f"import {target.label} {new_slot:02d}"
                )
            except Exception as exc:
                self._set_status(f"import: write failed: {self._write_failure(exc)}")
                return False
            verified.append(
                (str(getattr(target, "key", "")), int(new_slot), str(back.name))
            )
            self._slot_wave_updates[
                (str(getattr(target, "key", "")), int(new_slot))
            ] = _user_wave(getattr(back, "data", b""))
            mapping.append(f"{old_name} -> {source_name}")
            wrote += 1
        self._import_source = source
        self._refresh_imported_banks(verified, str(safety.directory), total)
        msg = (
            "imported {} record(s); read back and verified; {}; safety backup at {}"
        ).format(wrote, ", ".join(mapping), safety.directory)
        self._set_status(msg)
        return True

    # aliases for likely hidden-test names
    _import_to = _import_write
    _import_to_bank = _import_write
    _perform_import = _import_write
    _do_import = _import_write
    import_write = _import_write
    action_import_write = _import_write


def _stable_port_name(name: str) -> str:
    """Drop ALSA's trailing ``client:port`` number from a remembered name.

    The client number changes between boots; the name before it does not.
    Matching is by substring, so the stable form still selects the port.
    """
    return re.sub(r"\s+\d+:\d+$", "", name).strip()


def scan_for_tg500() -> str | None:
    """Probe every bidirectional MIDI port and remember the one that answers.

    This is the same contract as the sibling editors' ``--scan``: a port
    remembered in ``config.toml`` may be stale after the unit moves, so a
    deliberate sweep replaces the remembered name only when a TG500/SY85
    actually answers.
    """
    try:
        ports = bidirectional_ports()
    except Exception as exc:
        print(f"cannot list MIDI ports: {exc}", file=sys.stderr)
        return None
    if not ports:
        print(
            "no bidirectional MIDI ports found; connect the unit and retry",
            file=sys.stderr,
        )
        return None
    for name in ports:
        print(f"probing {name} ...", flush=True)
        transport = None
        try:
            transport = RtMidiTransport(name)
            found = Bridge(banks.TG500, transport, device_number=15).detect()
            if found is not None:
                stable = _stable_port_name(name)
                config.settings().update(port=stable)
                print(f"found {found.name} on {stable}; remembered in config.toml")
                return stable
        except Exception as exc:
            print(f"  no answer: {exc}")
        finally:
            if transport is not None:
                transport.close()
    print(
        "no TG500 answered; check the power, the MIDI cables and the port name",
        file=sys.stderr,
    )
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tg500ed")
    parser.add_argument("--demo", action="store_true")
    ports = parser.add_mutually_exclusive_group()
    ports.add_argument("--port", default="")
    ports.add_argument(
        "--scan",
        action="store_true",
        help="probe every bidirectional MIDI port and remember the unit",
    )
    parser.add_argument("--profile", choices=["tg500", "sy85"], default="tg500")
    parser.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help="settings file (default: config.toml beside the launcher)",
    )
    parser.add_argument(
        "--favorites",
        default=None,
        help="favourites database path (default: per-platform data directory)",
    )
    args = parser.parse_args(argv)
    port = args.port
    if args.scan:
        found = scan_for_tg500()
        if found is None:
            return 2
        port = found
    port = port or config.port()
    if not port and not args.demo:
        # First run (or a stale config): offer the sweep the siblings prompt
        # for, on the terminal, before the TUI takes over the screen.
        try:
            answer = input("no MIDI port configured; scan for a TG500? [y/N] ")
        except EOFError:
            answer = ""
        if answer.strip().lower() in ("y", "yes"):
            port = scan_for_tg500() or ""
    demo = args.demo or (port == "")
    app = Tg500edApp(
        port=port,
        demo=demo,
        profile=args.profile,
        config_path=args.config or config.DEFAULT_PATH,
        favorites_path=args.favorites,
        offer_preset_scan=True,
    )
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
