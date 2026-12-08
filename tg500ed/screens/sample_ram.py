# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026  tg500ed contributors
#
# This file is part of tg500ed.

"""Read-only Wave RAM / sample-map window (``W``).

The window gathers what the TG500 can actually report:

* the editable per-sample fields from ``0040SA`` (original/low/high key,
  pitch, loop, volume);
* the SDS dump header, which adds presence, length, rate and bit depth;
* the source ``SY85WVALL`` worksheet when the user picks a ``.G01`` or
  waveform image, for the waveform names and From/To plan.

The TG500 has no MIDI read-back for the waveform table: ``0040WV`` requests
are ignored on both v1.10 and v1.20.  The waveform half is therefore labelled
as a worksheet, never presented as a live unit reading.  Nothing here writes
to the unit or opens a port by itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Static

from tg500 import dumps, sampleexec, sampleplan, sds, wvall
from tg500ed.demo import DemoDevice
from tg500ed.screens.file_picker import FilePickerScreen
from tg500ed.ui.legend import Legend
from tg500ed.ui.status import status_class

__all__ = [
    "SAMPLE_TABLE_ID",
    "WAVE_TABLE_ID",
    "SampleRamRow",
    "SampleRamScreen",
    "WaveRow",
    "decode_sample_frame",
    "free_slots_text",
    "occupied_sample_numbers",
    "read_sample_rows",
    "wave_ram_total_text",
    "wave_rows",
]

SAMPLE_TABLE_ID = "wave-ram-samples"
WAVE_TABLE_ID = "wave-ram-waves"

#: The panel displays pitch as ``8202 - wire_code`` (``0x200A`` is Pitch 0).
PITCH_ZERO = 0x200A
#: The panel displays volume as ``127 - wire_attenuation``.
VOLUME_FULL = 127
#: Loop mode 2 is the ordinary forward loop; 0 is off.
LOOP_FORWARD = 0x02


@dataclass
class SampleRamRow:
    """One ``0040SA`` sample slot, optionally enriched by an SDS probe."""

    number: int
    name: str = ""
    original_key: int = 0
    low_key: int = 0
    high_key: int = 0
    pitch_wire: int = PITCH_ZERO
    loop_mode: int = 0
    volume_wire: int = VOLUME_FULL
    mapped: bool = False
    frames: int | None = None
    rate: float | None = None
    bits: int | None = None
    seconds: float | None = None
    sds_number: int | None = None
    error: str = ""

    @property
    def state(self) -> str:
        """One short word for the state column."""
        if self.error:
            return "?"
        if self.frames:
            return "ok" if self.mapped else "sds"
        return "map" if self.mapped else "empty"

    @property
    def panel_pitch(self) -> int:
        return PITCH_ZERO - self.pitch_wire

    @property
    def panel_volume(self) -> int:
        return VOLUME_FULL - self.volume_wire

    @property
    def loop_text(self) -> str:
        if self.loop_mode == 0:
            return "off"
        if self.loop_mode == LOOP_FORWARD:
            return "fwd"
        return f"0x{self.loop_mode:02X}"


@dataclass(frozen=True)
class WaveRow:
    """One waveform from the source worksheet (not a unit reading)."""

    number: int
    name: str
    samples: tuple[int, ...] = ()
    state: str = "unused"

    @property
    def first(self) -> int | None:
        return self.samples[0] if self.samples else None

    @property
    def last(self) -> int | None:
        return self.samples[-1] if self.samples else None

    @property
    def samples_text(self) -> str:
        if not self.samples:
            return "-"
        if len(self.samples) == 1:
            return f"{self.samples[0]:02d}"
        return f"{self.samples[0]:02d}-{self.samples[-1]:02d}"


# --- pure decoding -----------------------------------------------------------


def key_from_code(code: int) -> int:
    """Decode the TG500/SY85 16-bit key code back to a MIDI note."""
    value = code & 0x7FFF
    return max(0, min(127, round(value * 3 / 256) + 1))


def pitch_from_bytes(raw: bytes) -> int:
    """Decode the four 7-bit pitch bytes to the 16-bit wire code."""
    if len(raw) < 4:
        return PITCH_ZERO
    high = (raw[0] << 7) | raw[1]
    low = (raw[2] << 7) | raw[3]
    return (high << 8) | low


def decode_sample_frame(number: int, frame: bytes) -> SampleRamRow:
    """Decode one complete ``0040SA`` reply frame into one row."""
    expected = b"LM  0040SA"
    if len(frame) < 58 or frame[6:16] != expected:
        raise ValueError(f"sample {number}: not a 0040SA frame")
    payload = frame[32:-2]
    if len(payload) < 24:
        raise ValueError(f"sample {number}: keymap payload is too short")
    keymap = wvall.parse_keymap_payload(payload)
    raw_name = payload[:8]
    try:
        name = raw_name.decode("ascii", "replace").rstrip()
    except Exception:
        name = ""
    mapped = any(
        (
            keymap.high_code & 0x7FFF,
            keymap.low_code & 0x7FFF,
            keymap.original_key,
            keymap.loop_mode,
        )
    )
    return SampleRamRow(
        number=number,
        name=name,
        original_key=keymap.original_key,
        low_key=key_from_code(keymap.low_code),
        high_key=key_from_code(keymap.high_code),
        pitch_wire=pitch_from_bytes(keymap.pitch),
        loop_mode=keymap.loop_mode,
        volume_wire=keymap.volume,
        mapped=bool(mapped),
    )


def read_sample_rows(
    device: Any,
    *,
    first: int = 0,
    last: int = 63,
    timeout: float = 0.45,
) -> list[SampleRamRow]:
    """Read ``0040SA`` for every slot in ``first..last``.

    A failed read becomes a row with ``error`` set, so one bad slot does not
    hide the rest.  The device's own timeout is restored afterwards.
    """
    if not hasattr(device, "read_bulk_frame"):
        raise TypeError("device has no read_bulk_frame")
    previous = getattr(device, "timeout", None)
    rows: list[SampleRamRow] = []
    try:
        if previous is not None:
            device.timeout = timeout
        for number in range(first, last + 1):
            try:
                frame = device.read_bulk_frame("0040SA", 0, number)
                rows.append(decode_sample_frame(number, frame))
            except Exception as exc:
                rows.append(SampleRamRow(number=number, error=str(exc)))
    finally:
        if previous is not None:
            device.timeout = previous
    return rows


def wave_rows(image: wvall.WaveImage | None) -> list[WaveRow]:
    """Turn a decoded source image into 64 worksheet rows."""
    if image is None:
        return []
    by_index = {wave.index: wave for wave in image.waveforms}
    rows: list[WaveRow] = []
    for number in range(64):
        wave = by_index.get(number)
        name = (
            wave.name
            if wave is not None
            else (image.names[number] if number < len(image.names) else "")
        )
        if wave is None:
            rows.append(WaveRow(number=number, name=name or "InitWave", state="unused"))
            continue
        sample_numbers = tuple(sample.index for sample in wave.samples)
        rows.append(
            WaveRow(
                number=number,
                name=name or "InitWave",
                samples=sample_numbers,
                state="worksheet",
            )
        )
    return rows


def occupied_sample_numbers(rows: Iterable[SampleRamRow]) -> set[int]:
    """Return the sample numbers that are mapped or carry SDS sample data."""
    return {row.number for row in rows if row.mapped or row.frames}


def free_slots_text(occupied: Iterable[int], *, limit: int = 64) -> str:
    """Describe the target's free sample slots in ascending order."""
    occupied_set = set(occupied)
    free = [number for number in range(limit) if number not in occupied_set]
    if not free:
        return f"free sample slots: none ({limit} of {limit} in use)"
    slots = ", ".join(str(number) for number in free)
    return f"free sample slots: {len(free)} of {limit} ({slots})"


def wave_ram_total_text(*, total_bytes: int = sampleexec.SAMPLE_RAM_BYTES) -> str:
    """Return the human-readable Wave RAM total (e.g. ``1024 KB wave RAM``)."""
    return f"{total_bytes // 1024} KB wave RAM"


def _setup_bulk_protect(device: Any) -> bool | None:
    """Read the setup record's BulkPr switch, or ``None`` when unavailable."""
    try:
        from tg500ed.app import _SETUP_BINDINGS

        record = device.read_record(dumps.FMT_SETUP, 0, 0)
        return bool(_SETUP_BINDINGS.get(record.data, "bulk_protect_switch"))
    except Exception:
        return None


# --- the screen --------------------------------------------------------------


class SampleRamScreen(ModalScreen[None]):
    """Read-only sample/wave RAM inventory.

    ``device`` is the application's bridge (or a stand-in with
    ``read_bulk_frame``).  Sampling is done off the UI thread; the table
    fills with the keymaps first, then with the SDS lengths and rates.
    """

    BINDINGS: ClassVar[list[Binding | tuple[str, str] | tuple[str, str, str]]] = [
        Binding("escape", "close", "Close", show=True),
        Binding("q", "close", "Close", show=True),
        Binding("backspace", "close", "Back", show=True),
        Binding("r", "reload", "Reload", show=True),
        Binding("o", "open_source", "Source", show=True),
        Binding("s", "focus_samples", "Samples", show=True),
        Binding("w", "focus_waves", "Waves", show=True),
    ]

    CSS = """
    SampleRamScreen { align: center middle; }
    #wave-ram-dialog {
        width: 124; height: 90%; max-height: 92%;
        border: thick $accent; background: $surface; padding: 1 2;
    }
    #wave-ram-title { height: auto; text-style: bold; }
    #wave-ram-summary { height: auto; color: $text-muted; padding: 0 0 1 0; }
    #wave-ram-tables { height: 1fr; }
    #wave-ram-samples { width: 66; height: 1fr; }
    #wave-ram-waves { width: 1fr; height: 1fr; }
    #wave-ram-detail {
        height: 3; padding: 0 1; border-top: solid $panel;
    }
    #wave-ram-status { height: auto; padding: 0 1; }
    #wave-ram-status.attention {
        background: $warning; color: #101010; text-style: bold;
    }
    #wave-ram-status.refused {
        background: $error; color: $text; text-style: bold;
    }
    """

    def __init__(  # noqa: PLR0913 - the read/probe seams are all optional
        self,
        *,
        device: Any = None,
        demo: bool = False,
        channel: int = 0,
        source_path: str | None = None,
        sds_timeout: float = 0.8,
        read_timeout: float = 0.45,
        device_provider: Callable[[], Any] | None = None,
    ) -> None:
        super().__init__()
        self._device = device
        self._device_provider = device_provider
        self._demo = bool(demo)
        self._channel = int(channel)
        self._source_path = source_path
        self._sds_timeout = float(sds_timeout)
        self._read_timeout = float(read_timeout)
        self._rows: list[SampleRamRow] = []
        self._wave_rows: list[WaveRow] = []
        self._image: wvall.WaveImage | None = None
        self._manifest: sampleplan.Manifest | None = None
        self._bulk_protect: bool | None = None
        self._closed = False
        self._sds_timer: Any = None
        self._wait_timer: Any = None
        self._load_worker: Any = None
        self._load_generation = 0
        self._probe_index = 0
        self._client: sds.SdsClient | None = None

    @property
    def manifest(self) -> sampleplan.Manifest | None:
        """The source manifest built from the loaded worksheet, if any."""
        return self._manifest

    # --- layout ---------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Vertical(id="wave-ram-dialog"):
            yield Static("Wave RAM / sample map", id="wave-ram-title")
            yield Static("", id="wave-ram-summary", markup=False)
            with Horizontal(id="wave-ram-tables"):
                yield DataTable(
                    id=SAMPLE_TABLE_ID,
                    cursor_type="row",
                    zebra_stripes=True,
                )
                yield DataTable(
                    id=WAVE_TABLE_ID,
                    cursor_type="row",
                    zebra_stripes=True,
                )
            yield Static("", id="wave-ram-detail", markup=False)
            yield Static("", id="wave-ram-status", markup=False)
            yield Legend(
                (
                    "↑↓ move",
                    "r reload",
                    "o source",
                    "s samples",
                    "w waves",
                    "esc close",
                ),
                cap=10,
            )

    def on_mount(self) -> None:
        samples = self.query_one(f"#{SAMPLE_TABLE_ID}", DataTable)
        for column in (
            "#",
            "St",
            "Org",
            "Low",
            "High",
            "Pitch",
            "Loop",
            "Vol",
            "Frames",
            "Rate",
        ):
            samples.add_column(column)
        waves = self.query_one(f"#{WAVE_TABLE_ID}", DataTable)
        for column in ("#", "Name", "Samples", "From", "To", "State"):
            waves.add_column(column)
        self._render_summary()
        self._render_waves()
        samples.focus()
        if self._source_path:
            self._load_source(self._source_path)
        self._start_load()

    def on_unmount(self) -> None:
        self._closed = True
        self._stop_probe()
        self._stop_wait()
        self._stop_load_worker()

    # --- live reads -----------------------------------------------------

    def _stop_probe(self) -> None:
        timer = self._sds_timer
        self._sds_timer = None
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass

    def _stop_load_worker(self) -> None:
        worker = self._load_worker
        self._load_worker = None
        if worker is not None:
            try:
                worker.cancel()
            except Exception:
                pass

    def _current_device(self) -> Any:
        """The bridge to use, asking the application if it connected later."""
        device = self._device
        if device is None and self._device_provider is not None:
            try:
                device = self._device_provider()
            except Exception:
                device = None
        return device

    @staticmethod
    def _readable(device: Any) -> bool:
        return (
            device is not None
            and not isinstance(device, DemoDevice)
            and hasattr(device, "read_bulk_frame")
        )

    def _stop_wait(self) -> None:
        timer = self._wait_timer
        self._wait_timer = None
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass

    def _wait_for_device(self) -> None:
        """Retry until the application's startup connection succeeds."""
        if self._closed:
            self._stop_wait()
            return
        device = self._current_device()
        if self._readable(device):
            self._device = device
            self._demo = False
            self._stop_wait()
            self._start_load()

    def _start_load(self) -> None:
        """Read the keymaps, then hand the SDS probes to a UI-thread timer.

        The 64 ``0040SA`` keymap reads run in a worker so the UI stays
        responsive.  The MIDI transport stays on the UI thread for the SDS
        probe: python-rtmidi is not safe to drive from a worker while Textual
        also runs, and a probe is short enough that one per timer tick keeps
        the window responsive without blocking for the whole scan.
        """
        self._stop_probe()
        self._stop_wait()
        self._stop_load_worker()
        self._rows = []
        self._bulk_protect = None
        self._render_samples()
        self._render_summary()
        device = self._current_device()
        if self._readable(device):
            self._device = device
            # A real bridge wins over a stale demo flag: the app may have
            # started in demo mode and connected after the window opened.
            self._demo = False
        elif isinstance(device, DemoDevice):
            self._set_status("demo device: no sample RAM to read")
            return
        elif self._demo:
            self._set_status("demo mode: no sample RAM to read")
            return
        elif device is None:
            self._set_status("waiting for the device connection ...")
            self._wait_timer = self.set_interval(0.5, self._wait_for_device)
            return
        else:
            self._set_status(f"device {type(device).__name__} has no sample-map reader")
            return
        self._load_generation += 1
        generation = self._load_generation
        self._set_status("reading 0040SA sample keymaps ...")
        self._load_worker = self._load_keymaps(device, generation)

    @work(thread=True, exclusive=True)
    def _load_keymaps(self, device: Any, generation: int) -> None:
        try:
            rows = read_sample_rows(device, timeout=self._read_timeout)
        except Exception as exc:
            if not self._closed and generation == self._load_generation:
                self.app.call_from_thread(self._on_rows_error, str(exc), generation)
            return
        if not self._closed and generation == self._load_generation:
            self.app.call_from_thread(self._on_rows_loaded, rows, device, generation)

    def _on_rows_error(self, message: str, generation: int) -> None:
        if self._closed or generation != self._load_generation:
            return
        self._set_status(f"sample map: {message}")

    def _on_rows_loaded(
        self, rows: list[SampleRamRow], device: Any, generation: int
    ) -> None:
        if self._closed or generation != self._load_generation:
            return
        self._rows = rows
        self._render_samples()
        self._render_summary()
        self._show_sample_detail(0)
        transport = getattr(device, "transport", None)
        if transport is None:
            self._bulk_protect = _setup_bulk_protect(device)
            self._render_summary()
            self._set_status("sample map read; SDS transport unavailable")
            return
        self._client = sds.SdsClient(
            transport,
            channel=self._channel,
            timeout=self._sds_timeout,
            gap=0.0,
        )
        self._probe_index = 0
        self._set_status(f"probing SDS headers ... 0/{len(self._rows)}")
        self._sds_timer = self.set_interval(0.02, self._probe_next)

    def _probe_next(self) -> None:
        """Probe one sample header per timer tick."""
        if self._closed or not self._rows or self._client is None:
            self._stop_probe()
            return
        if self._probe_index >= len(self._rows):
            self._stop_probe()
            self._bulk_protect = _setup_bulk_protect(self._device)
            self._render_samples()
            self._render_summary()
            self._set_status("ready")
            return
        row = self._rows[self._probe_index]
        try:
            header = self._client.probe(row.number)
        except Exception:
            header = None
        if header is not None and header.frames:
            row.frames = int(header.frames)
            row.rate = float(header.rate)
            row.bits = int(header.bits)
            row.seconds = float(header.seconds)
            row.sds_number = int(header.number)
        self._probe_index += 1
        if self._probe_index % 8 == 0 or self._probe_index == len(self._rows):
            self._render_samples()
            self._render_summary()
            self._set_status(
                f"probing SDS headers ... {self._probe_index}/{len(self._rows)}"
            )

    # --- drawing --------------------------------------------------------

    def _set_status(self, text: str) -> None:
        try:
            status = self.query_one("#wave-ram-status", Static)
            status.update(text)
            kind = status_class(text)
            status.remove_class("attention")
            status.remove_class("refused")
            if kind:
                status.add_class(kind)
        except Exception:
            pass

    def _render_summary(self) -> None:
        rows = self._rows
        mapped = sum(1 for row in rows if row.mapped)
        dumpable = sum(1 for row in rows if row.frames)
        seconds = sum(row.seconds or 0.0 for row in rows)
        occupied = occupied_sample_numbers(rows)
        used_kb = sum(max(0, row.frames or 0) * 2 for row in rows) / 1024
        total_kb = sampleexec.SAMPLE_RAM_BYTES // 1024
        used_pct = (used_kb / total_kb * 100) if total_kb else 0.0
        protect = (
            "unknown"
            if self._bulk_protect is None
            else ("on" if self._bulk_protect else "off")
        )
        live = (
            f"live: {len(occupied)}/64 slots used, {mapped} mapped, "
            f"{dumpable} SDS-dumpable, {used_kb:.0f}/{total_kb} KB ({used_pct:.0f}%); "
            f"{seconds:.2f} s total"
            if rows
            else "live: sample slots not read yet"
        )
        lines = [
            "64 sample slots · 64 user waveforms · "
            f"{wave_ram_total_text()} (2x SYEMB06)",
            live,
            (
                f"bulk protect: {protect} · 0040WV read-back: no · "
                "waveform names/From/To: panel-only"
            ),
        ]
        if self._image is None:
            lines.append("source: not loaded (press o to choose a .G01 / SY85WVALL)")
        else:
            source = self._source_path or "(source)"
            lines.append(
                f"source: {source} · {len(self._image.waveforms)} waveform(s), "
                f"{self._image.used_sample_count} sample flag(s) — worksheet, "
                "not read from the unit"
            )
        if self._manifest is None:
            lines.append(
                "manifest: not built (press o to choose a .G01 / SY85WVALL source)"
            )
        else:
            lines.append(
                f"manifest: {len(self._manifest.waveforms)} waveform(s), "
                f"{len(self._manifest.samples)} sample(s); panel assignment "
                f"{self._manifest.panel_assignment}"
            )
        try:
            self.query_one("#wave-ram-summary", Static).update("\n".join(lines))
        except Exception:
            pass

    def _render_samples(self) -> None:
        try:
            table = self.query_one(f"#{SAMPLE_TABLE_ID}", DataTable)
        except Exception:
            return
        previous = table.cursor_row
        table.clear()
        for row in self._rows:
            table.add_row(
                f"{row.number:02d}",
                row.state,
                wvall.note_name(row.original_key)
                if 0 <= row.original_key <= 127
                else "?",
                wvall.note_name(row.low_key),
                wvall.note_name(row.high_key),
                str(row.panel_pitch),
                row.loop_text,
                str(row.panel_volume),
                str(row.frames) if row.frames else "-",
                f"{row.rate:.0f}" if row.rate else "-",
            )
        if isinstance(previous, int) and self._rows:
            try:
                table.move_cursor(row=min(previous, len(self._rows) - 1))
            except Exception:
                pass

    def _render_waves(self) -> None:
        try:
            table = self.query_one(f"#{WAVE_TABLE_ID}", DataTable)
            samples = self.query_one(f"#{SAMPLE_TABLE_ID}", DataTable)
        except Exception:
            return
        table.clear()
        has_rows = bool(self._wave_rows)
        table.display = has_rows
        samples.styles.width = 66 if has_rows else "1fr"
        for row in self._wave_rows:
            table.add_row(
                f"{row.number:02d}",
                row.name,
                row.samples_text,
                f"{row.first:02d}" if row.first is not None else "-",
                f"{row.last:02d}" if row.last is not None else "-",
                row.state,
            )

    def _show_sample_detail(self, index: int) -> None:
        if not (0 <= index < len(self._rows)):
            return
        row = self._rows[index]
        if row.error:
            text = f"S{row.number:02d}: read error: {row.error}"
        elif not row.mapped and not row.frames:
            text = f"S{row.number:02d}: empty / no keymap and no SDS header"
        else:
            org = wvall.note_name(row.original_key)
            low = wvall.note_name(row.low_key)
            high = wvall.note_name(row.high_key)
            text = (
                f"S{row.number:02d}  {row.state}  Org {org}"
                f"  Low {low}"
                f"  High {high}"
                f"  Pitch {row.panel_pitch}  {row.loop_text}  Vol {row.panel_volume}"
            )
            if row.frames:
                note = (
                    f"  (answered as {row.sds_number:02d})"
                    if row.sds_number is not None and row.sds_number != row.number
                    else ""
                )
                text += (
                    f"  · SDS {row.frames} frames @ {row.rate:.0f} Hz"
                    f" ({row.seconds:.3f} s, {row.bits}-bit){note}"
                )
            if row.name:
                text += f"  · wire name {row.name!r} (ignored by the unit)"
        try:
            self.query_one("#wave-ram-detail", Static).update(text)
        except Exception:
            pass

    def _show_wave_detail(self, index: int) -> None:
        if not (0 <= index < len(self._wave_rows)):
            return
        row = self._wave_rows[index]
        if row.state == "unused":
            text = f"W{row.number:02d} {row.name!r}: unused in the source worksheet"
        else:
            text = (
                f"W{row.number:02d} {row.name!r} · samples {row.samples_text}"
                f" · worksheet target; the unit has no waveform read-back"
            )
        try:
            self.query_one("#wave-ram-detail", Static).update(text)
        except Exception:
            pass

    # --- source worksheet ----------------------------------------------

    def _load_source(self, path: str) -> None:
        try:
            image = wvall.parse(Path(path).read_bytes())
        except (OSError, wvall.WvallError) as exc:
            self._set_status(f"source: {exc}")
            return
        self._image = image
        self._manifest = sampleplan.manifest_from_image(image, source=path)
        self._source_path = path
        self._wave_rows = wave_rows(image)
        self._render_waves()
        self._render_summary()
        self._set_status(f"source loaded: {path}")

    # --- events / actions ----------------------------------------------

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.data_table.id == SAMPLE_TABLE_ID:
            self._show_sample_detail(event.cursor_row)
        elif event.data_table.id == WAVE_TABLE_ID:
            self._show_wave_detail(event.cursor_row)

    def action_close(self) -> None:
        self.dismiss(None)

    def action_reload(self) -> None:
        self._start_load()

    def action_focus_samples(self) -> None:
        try:
            self.query_one(f"#{SAMPLE_TABLE_ID}", DataTable).focus()
        except Exception:
            pass

    def action_focus_waves(self) -> None:
        if not self._wave_rows:
            self._set_status(
                "waveform worksheet is empty; press o to load a .G01 / SY85WVALL source"
            )
            return
        try:
            self.query_one(f"#{WAVE_TABLE_ID}", DataTable).focus()
        except Exception:
            pass

    def action_open_source(self) -> None:
        picker = FilePickerScreen(
            start=self._source_path or "",
            title="Open a .G01 / SY85WVALL source",
        )

        def chosen(path: str | None) -> None:
            if path:
                self._load_source(path)

        self.app.push_screen(picker, chosen)
