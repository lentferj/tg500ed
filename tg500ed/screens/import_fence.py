# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Named import fence: list every destination, arm, then fire.

The rule, as the family's ``StoreScreen`` and rxved's ``LoadFenceScreen``
state it: opening sends nothing, arming sends nothing, firing is a
different key and only while armed, and any other key disarms, because
an arm that survives a stray key is aimed where nobody is looking.
Reading the list is the one exception: the scroll keys move through
the destinations without spending the arm, so a long list can be
checked after arming before ``w`` fires.

This screen only collects consent and dismisses ``True``/``False``.  It
opens no MIDI port, touches no device and writes no file: the caller
owns the wording and ordering of ``lines``, any backup, and the actual
write that follows a ``True`` answer.  A destination line that replaces
a named program is styled red when the caller passes the matching
``named`` flag; this screen does not guess that from the text, so the
caller (which knows whether the destination holds a named program)
stays the single owner of that rule.

Two calling forms are supported.  The original form passes ready-made
``lines`` (with optional aligned ``named`` flags and ``summary``).  The
structured form passes ``entries`` of :class:`FenceEntry` (optionally
grouped in a :class:`FenceSections`), plus any ``identical`` entries
that will be skipped, free-form ``notes`` lines and a ``backup_hint``;
the screen then renders the counts, the loss warning, one line per
entry, the identical section, the notes and -- once armed -- the exact
labels ``w`` will write.  Identical entries are never counted as
written.  In both forms a hint naming the keys stays pinned below the
scroll area, outside it, so it never scrolls out of sight.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical, VerticalScroll
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Static

from tg500ed.ui.legend import Legend

__all__ = ["FenceEntry", "FenceSections", "ImportFenceScreen"]

#: Keys that only scroll the destination list.  Unlike every other
#: stray key they neither are stopped nor disarm (see
#: :meth:`ImportFenceScreen.on_key`): they are let through to the
#: focused :class:`VerticalScroll` so a long list stays readable by
#: keyboard, armed or not.
_SCROLL_KEYS = frozenset({"up", "down", "pageup", "pagedown", "home", "end"})


@dataclass(frozen=True)
class FenceEntry:
    """One destination a structured fence will write (or skip).

    ``label`` names the destination slot, e.g. ``"I2-05"``.  ``old`` is
    the program name currently there (``""`` means unknown) and ``new``
    is the name that will replace it.  ``role`` is ``"selected"`` for a
    destination the caller chose and ``"dependency"`` for one pulled in
    by a dependency.  ``named`` marks a destination holding a named
    program that will be lost: that entry renders red and counts
    towards the loss warning.
    """

    label: str = ""
    old: str = ""
    new: str = ""
    role: Literal["selected", "dependency"] = "selected"
    named: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "label", "" if self.label is None else str(self.label))
        object.__setattr__(self, "old", "" if self.old is None else str(self.old))
        object.__setattr__(self, "new", "" if self.new is None else str(self.new))
        object.__setattr__(
            self, "role", "" if self.role is None else str(self.role)
        )
        object.__setattr__(self, "named", bool(self.named))

    @property
    def old_name(self) -> str:
        """Alias for :attr:`old`."""
        return self.old

    @property
    def new_name(self) -> str:
        """Alias for :attr:`new`."""
        return self.new


@dataclass(frozen=True)
class FenceSections:
    """The structured parts of a fence, as one bundle.

    ``entries`` are written, ``identical`` are skipped, ``notes`` are
    free-form lines (sample/keymap/panel summaries) shown after the
    entries, and ``backup_hint`` names the safety copy taken before the
    first write.  Passing a ``FenceSections`` to the screen is exactly
    equivalent to passing its fields as keyword arguments.
    """

    entries: Sequence[FenceEntry] = ()
    identical: Sequence[FenceEntry] = ()
    notes: Sequence[str] = ()
    backup_hint: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "entries", tuple(self.entries or ()))
        object.__setattr__(self, "identical", tuple(self.identical or ()))
        object.__setattr__(
            self, "notes", tuple(str(note) for note in (self.notes or ()))
        )
        object.__setattr__(
            self,
            "backup_hint",
            "" if self.backup_hint is None else str(self.backup_hint),
        )


def _format_entry(entry: FenceEntry) -> str:
    """The one-line rendering of an entry: ``LABEL: "old" -> "new"``."""
    old = entry.old or "unknown"
    new = entry.new or "unknown"
    line = f'{entry.label}: "{old}" -> "{new}"'
    if entry.role == "dependency":
        line += " (dependency)"
    return line


class ImportFenceScreen(ModalScreen[bool]):
    """Consent fence naming every destination an import will change.

    Legacy form: ``lines`` are ready-made destination lines, one per
    destination, e.g. ``Int2 voices 05: "Old Name" -> "New Name"``; the
    caller owns their wording and ordering.  ``summary`` is an optional
    first paragraph (e.g. ``3 record(s) will change. ...``).  ``named``
    is aligned with ``lines``: ``True`` marks a line whose destination
    holds a named program that will be replaced, and that line is
    styled red.  The default (``None``) styles no line.  A shorter
    ``named`` sequence is padded with ``False`` and a longer one is
    truncated, so a mismatch can never crash the fence.

    Structured form: pass ``entries`` (a :class:`FenceEntry` sequence)
    instead of relying on ``lines`` wording.  The body then renders
    the title, ``N record(s) will be written``, a bold red (or dim, when
    zero) ``M of N hold a program that will be lost`` line where ``M``
    counts the entries flagged ``named``, one
    ``LABEL: "old" -> "new"`` line per entry (named entries red,
    dependencies suffixed `` (dependency)``), a dim
    ``K identical, skipped`` section listing the ``identical`` labels,
    the ``notes`` lines, any ``backup_hint``, and -- while armed --
    ``Armed: w writes exactly <labels>; the backup is taken first.``
    (with ``backup_hint`` supplying the backup clause when given).
    Identical entries are not counted as written.  The same fields may
    be bundled as ``sections=FenceSections(...)``.  In this form
    ``_lines``/``_named`` still hold the rendered entry lines and
    flags, so callers inspecting them see the same shape as legacy.

    Keys: ``escape``/``q`` cancel (``dismiss(False)``); ``a`` arms;
    ``w`` fires (``dismiss(True)``) only while armed, otherwise it
    says ``not armed — press a first`` and does not dismiss.  The
    scroll keys (``up``/``down``/``pageup``/``pagedown``/``home``/
    ``end``) scroll the list and never disarm.  Every other key,
    ``enter`` included and ``a`` pressed while already armed, is
    stopped and disarms when armed: an arm must not survive a stray
    key.  A hint line below the scroll area always names the keys.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "cancel", "Cancel"),
        Binding("q", "cancel", "Cancel"),
        Binding("a", "arm", "Arm", show=False),
        # Deliberately not Enter, and deliberately not next to "a": the
        # fire key should not be the one a finger is already on.
        Binding("w", "fire", "Write", show=False),
    ]

    CSS = """
    ImportFenceScreen { align: center middle; }
    #import-fence {
        width: 96; max-width: 95%; height: 90%; max-height: 92%;
        padding: 1 2; border: thick $error; background: $surface;
    }
    #import-fence-title { height: auto; text-style: bold; }
    #import-fence-summary { height: auto; }
    #import-fence-scroll { height: 1fr; }
    .import-fence-line { width: 100%; height: auto; }
    .import-fence-line.named { color: red; }
    .import-fence-count { width: 100%; height: auto; }
    .import-fence-lost { width: 100%; height: auto; }
    .import-fence-identical { width: 100%; height: auto; }
    .import-fence-identical-line { width: 100%; height: auto; }
    .import-fence-note { width: 100%; height: auto; }
    .import-fence-backup-hint { width: 100%; height: auto; }
    .import-fence-armed { width: 100%; height: auto; }
    #import-fence-hint { height: auto; color: $text-muted; }
    #import-fence-hint.armed { color: $warning; text-style: bold; }
    #import-fence-status { height: auto; color: $warning; padding-top: 1; }
    """

    def __init__(  # noqa: PLR0913, C901, PLR0912 - legacy + structured forms
        self,
        lines: Sequence[str] | Sequence[FenceEntry] | FenceSections | None = None,
        *,
        title: str = "Write to the unit",
        summary: str = "",
        named: Sequence[bool] | None = None,
        entries: Sequence[FenceEntry] | None = None,
        identical: Sequence[FenceEntry] = (),
        notes: Sequence[str] = (),
        backup_hint: str = "",
        sections: FenceSections | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        # A bundled sections object may arrive positionally, and a bare
        # sequence of entries may stand in for `lines`.
        if isinstance(lines, FenceSections):
            sections = lines
            lines = None
        raw_lines: tuple[Any, ...] = ()
        if lines is not None:
            raw_lines = tuple(lines)
        if entries is None and raw_lines and all(
            isinstance(item, FenceEntry) for item in raw_lines
        ):
            entries = tuple(raw_lines)  # type: ignore[assignment]
            raw_lines = ()
        if sections is not None:
            if entries is None:
                entries = sections.entries
            if not identical:
                identical = sections.identical
            if not notes:
                notes = sections.notes
            if not backup_hint:
                backup_hint = sections.backup_hint
        self._title = str(title)
        self._summary = str(summary)
        self._identical_entries: tuple[FenceEntry, ...] = tuple(identical or ())
        self._notes: tuple[str, ...] = tuple(
            str(note) for note in (notes or ())
        )
        self._backup_hint = "" if backup_hint is None else str(backup_hint)
        self._armed = False
        if entries is not None:
            self._entries: tuple[FenceEntry, ...] | None = tuple(entries)
            self._sections: FenceSections | None = FenceSections(
                entries=self._entries,
                identical=self._identical_entries,
                notes=self._notes,
                backup_hint=self._backup_hint,
            )
            flags: tuple[bool, ...] | None = None
            if named is not None:
                flags = tuple(bool(flag) for flag in named)
            self._named = tuple(
                bool(entry.named)
                or (flags[index] if flags and index < len(flags) else False)
                for index, entry in enumerate(self._entries)
            )
            self._lines = tuple(_format_entry(entry) for entry in self._entries)
        else:
            self._entries = None
            self._sections = None
            self._lines = tuple(str(line) for line in raw_lines)
            if named is None:
                self._named = (False,) * len(self._lines)
            else:
                named_flags = tuple(bool(flag) for flag in named)
                self._named = (named_flags + (False,) * len(self._lines))[
                    : len(self._lines)
                ]

    @property
    def armed(self) -> bool:
        """Whether the fence is currently armed (``a`` pressed, not yet fired)."""
        return self._armed

    @property
    def entries(self) -> tuple[FenceEntry, ...]:
        """The structured entries being written (empty in legacy form)."""
        return self._entries or ()

    @property
    def identical(self) -> tuple[FenceEntry, ...]:
        """The structured entries that are identical and skipped."""
        return self._identical_entries

    @property
    def notes(self) -> tuple[str, ...]:
        """The free-form note lines shown after the destinations."""
        return self._notes

    @property
    def backup_hint(self) -> str:
        """The backup wording shown with the fence (``""`` when none)."""
        return self._backup_hint

    @property
    def sections(self) -> FenceSections | None:
        """The bundled structured sections, or ``None`` in legacy form."""
        return self._sections

    # --- layout ---------------------------------------------------------

    def _written_count(self) -> int:
        return len(self._entries) if self._entries is not None else len(self._lines)

    def _hint_text(self) -> str:
        if self._armed:
            return (
                f"ARMED — w writes {self._written_count()} record(s); "
                "any other key disarms · esc/q cancel"
            )
        return "press a to arm, then w to write · ↑↓ scroll · esc/q cancel"

    def _armed_text(self) -> str:
        labels = ", ".join(entry.label for entry in (self._entries or ()))
        tail = self._backup_hint or "the backup is taken first"
        if not tail.endswith("."):
            tail += "."
        return f"Armed: w writes exactly {labels}; {tail}"

    def compose(self) -> ComposeResult:
        with Vertical(id="import-fence"):
            yield Static(self._title, id="import-fence-title", markup=False)
            if self._summary:
                yield Static(
                    self._summary, id="import-fence-summary", markup=False
                )
            with VerticalScroll(id="import-fence-scroll"):
                if self._entries is not None:
                    yield from self._compose_entries()
                else:
                    yield from self._compose_lines()
                yield from self._compose_notes()
            # Below (outside) the scroll area, so the keys stay visible
            # however long the destination list is.
            yield Static(
                Text(self._hint_text()),
                id="import-fence-hint",
                classes="import-fence-hint",
                markup=False,
            )
            yield Static("", id="import-fence-status", markup=False)
            yield Legend(
                ("a arm", "w write", "↑↓ scroll", "esc cancel", "q cancel"),
                cap=10,
            )

    def _compose_lines(self) -> ComposeResult:
        for line, is_named in zip(self._lines, self._named, strict=False):
            if is_named:
                styled = Text(line, style="red")
                if line:
                    styled.stylize("red", 0, len(line))
                yield Static(
                    styled,
                    classes="import-fence-line named",
                    markup=False,
                )
            else:
                yield Static(
                    Text(line),
                    classes="import-fence-line",
                    markup=False,
                )

    def _compose_entries(self) -> ComposeResult:
        count = len(self._entries or ())
        lost = sum(1 for flag in self._named if flag)
        yield Static(
            Text(f"{count} record(s) will be written"),
            id="import-fence-count",
            classes="import-fence-count",
            markup=False,
        )
        lost_line = f"{lost} of {count} hold a program that will be lost"
        yield Static(
            Text(lost_line, style="bold red" if lost else "dim"),
            id="import-fence-lost",
            classes="import-fence-lost",
            markup=False,
        )
        for entry, line, is_named in zip(
            self._entries or (), self._lines, self._named, strict=False
        ):
            classes = "import-fence-line"
            if is_named:
                classes += " named"
            if entry.role == "dependency":
                classes += " dependency"
            if is_named:
                styled = Text(line, style="red")
                if line:
                    styled.stylize("red", 0, len(line))
                yield Static(styled, classes=classes, markup=False)
            else:
                yield Static(Text(line), classes=classes, markup=False)
        if self._identical_entries:
            yield Static(
                Text(
                    f"{len(self._identical_entries)} identical, skipped",
                    style="dim",
                ),
                id="import-fence-identical",
                classes="import-fence-identical",
                markup=False,
            )
            for entry in self._identical_entries:
                label_line = entry.label
                if entry.role == "dependency":
                    label_line += " (dependency)"
                yield Static(
                    Text(label_line, style="dim"),
                    classes="import-fence-identical-line",
                    markup=False,
                )
        yield Static(
            "",
            id="import-fence-armed",
            classes="import-fence-armed",
            markup=False,
        )

    def _compose_notes(self) -> ComposeResult:
        for note in self._notes:
            yield Static(
                Text(note),
                classes="import-fence-note",
                markup=False,
            )
        if self._backup_hint:
            yield Static(
                Text(self._backup_hint),
                id="import-fence-backup-hint",
                classes="import-fence-backup-hint",
                markup=False,
            )

    def on_mount(self) -> None:
        self.query_one("#import-fence-scroll", VerticalScroll).focus()

    # --- status ---------------------------------------------------------

    def _say(self, message: str) -> None:
        self.query_one("#import-fence-status", Static).update(Text(message))

    def _refresh_dynamic(self) -> None:
        """Re-render the pinned hint and the armed line (if any)."""
        hint = self.query_one("#import-fence-hint", Static)
        hint.update(Text(self._hint_text()))
        if self._armed:
            hint.add_class("armed")
        else:
            hint.remove_class("armed")
        if self._entries is not None:
            armed_widget = self.query_one("#import-fence-armed", Static)
            if self._armed:
                armed_widget.update(Text(self._armed_text(), style="bold"))
            else:
                armed_widget.update(Text(""))

    def _disarm(self) -> None:
        self._armed = False
        self._say("disarmed — press a to arm")
        self._refresh_dynamic()

    # --- keys -----------------------------------------------------------

    def on_key(self, event: Key) -> None:
        # This screen owns every key: an arm must not survive a stray
        # keystroke.  The bound keys (escape/q cancel, a arms, w fires)
        # are left to their bindings; anything else -- enter included,
        # and "a" pressed while already armed -- stops here and
        # disarms.  Scroll keys are the exception to both stopping and
        # disarming: reading a long list must not spend the arm, so
        # they are let through to the focused VerticalScroll.
        if event.key in ("escape", "q", "w"):
            return
        if event.key == "a" and not self._armed:
            return
        if event.key in _SCROLL_KEYS:
            return
        event.stop()
        if self._armed:
            self._disarm()

    # --- actions --------------------------------------------------------

    def action_cancel(self) -> None:
        self.dismiss(False)

    def action_arm(self) -> None:
        self._armed = True
        self._say("armed — press w to write")
        self._refresh_dynamic()

    def action_fire(self) -> None:
        # The guard lives here as well as in `on_key`: a fire key that
        # reaches its action unarmed is a refusal, never a dismissal.
        if not self._armed:
            self._say("not armed — press a first")
            return
        self.dismiss(True)
