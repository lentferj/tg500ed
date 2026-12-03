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

"""The name catalog: the binding, both read sources, and the extractor.

Every name here is invented, every backup is a manifest written to a
temporary directory, and the unit reader is a fake. No MIDI port is opened,
no real backup is touched, and no Yamaha name is used.

The tests pin the facts this project owns: the catalog's default path, the
kindless key grammar, which manifest rows and which banks become names, the
wording of a printed/live disagreement, and the extractor's two read-only
sources and its refusal to write a catalog it could not fill.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from tg500 import backup, banks, catalog, dumps, messages

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "extract_catalog.py"


def _load_tool() -> Any:
    """Import ``tools/extract_catalog.py`` without running ``main``."""
    spec = importlib.util.spec_from_file_location("extract_catalog", _TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


extract = _load_tool()


# --- invented backup manifests ----------------------------------------------


def row(  # noqa: PLR0913 -- one keyword per manifest field is the point
    bank: str,
    index: int,
    *,
    kind: str,
    fmt: str,
    mt: int = 0,
    mn: int = 0,
    name: str = "Invented",
) -> dict[str, Any]:
    """One manifest record with an invented name and a placeholder digest."""
    width = dumps.FORMATS[fmt][1]
    return {
        "bank": bank,
        "index": index,
        "label": f"{bank} {index:03d}",
        "kind": kind,
        "fmt": fmt,
        "mt": mt,
        "mn": mn,
        "name": name,
        "length": 0 if width is None else width,
        "sha256": "00" * 32,
        "checksum_ok": True,
        "file": f"{bank}/{index:03d}.syx",
    }


def write_manifest(
    directory: Path,
    rows: list[dict[str, Any]],
    *,
    profile: str = "tg500",
    created: str = "2026-12-03T12:00:00+00:00",
) -> Path:
    """Write a manifest the backup layer accepts, without any record files."""
    directory.mkdir(parents=True, exist_ok=True)
    document = {
        "format": backup.MANIFEST_FORMAT,
        "version": backup.MANIFEST_VERSION,
        "created_utc": created,
        "profile": profile,
        "record_count": len(rows),
        "records": rows,
    }
    (directory / "manifest.json").write_text(json.dumps(document), encoding="utf-8")
    return directory


# --- a fake unit reader ------------------------------------------------------


class Reader:
    """A structural :class:`tg500.catalog.RecordReader` with invented names."""

    def __init__(self, names: dict[tuple[str, int, int], str | None]) -> None:
        self.calls: list[tuple[str, int, int]] = []
        self._names = names

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        self.calls.append((fmt, mt, mn))
        width = dumps.FORMATS[fmt][1]
        assert width is not None
        data = bytearray(width)
        name = self._names.get((fmt, mt, mn), f"Slot{mn:03d}")
        if name is None:
            data[dumps.NAME_SLICE] = b"\x00" * dumps.NAME_LENGTH
        else:
            data[dumps.NAME_SLICE] = dumps.encode_name(name)
        frame = messages.bulk_dump(0, fmt, mt, mn, bytes(data))
        return dumps.parse_dump(frame)


class WrongReader:
    """A reader that answers every request with the next memory number."""

    def read_record(self, fmt: str, mt: int, mn: int) -> dumps.Record:
        width = dumps.FORMATS[fmt][1]
        assert width is not None
        frame = messages.bulk_dump(0, fmt, mt, (mn + 1) & 0x7F, bytes(width))
        return dumps.parse_dump(frame)


# --- the binding -------------------------------------------------------------


def test_default_path_is_the_gitignored_data_directory() -> None:
    path = Path(catalog.DEFAULT_PATH)

    assert path.name == "catalog.json"
    assert path.parent.name == "data"
    assert path.parent.parent.name == "tg500"


def test_empty_is_the_bound_catalog() -> None:
    result = catalog.empty()

    assert isinstance(result, catalog.Catalog)
    assert not result
    assert len(result) == 0


def test_keys_are_kindless_and_zero_based() -> None:
    assert catalog.make_key("int1-voices", 7) == "int1-voices:007"
    assert catalog.split_key("int1-voices:007") == ("int1-voices", "", 7)


def test_dump_and_load_round_trip_into_the_binding(tmp_path: Path) -> None:
    result = catalog.Catalog(
        [
            catalog.Entry("int1-voices", 0, "Invented A"),
            catalog.Entry("multi", 15, "Invented M"),
        ],
        source="unit (invented)",
        generated="2026-12-03",
    )
    path = tmp_path / "catalog.json"

    catalog.dump(result, str(path), source=result.source, generated="2026-12-03")
    loaded = catalog.load(str(path))

    assert isinstance(loaded, catalog.Catalog)
    assert loaded.name("int1-voices", 0) == "Invented A"
    assert loaded.name("multi", 15) == "Invented M"
    assert loaded.display_name("multi", 15) == "Invented M"
    assert loaded.source == "unit (invented)"
    assert loaded.generated == "2026-12-03"


def test_missing_catalog_loads_empty(tmp_path: Path) -> None:
    loaded = catalog.load(str(tmp_path / "absent.json"))

    assert isinstance(loaded, catalog.Catalog)
    assert not loaded


def test_disagreement_word_depends_on_writability() -> None:
    result = catalog.Catalog([catalog.Entry("int1-voices", 0, "Printed")])
    assert result.disagreement("int1-voices", 0) is None

    result.set_live_name("int1-voices", 0, "Live")

    assert result.disagreement("int1-voices", 0, writable=True) == (
        "saved over the factory preset"
    )
    assert result.disagreement("int1-voices", 0, writable=False) == (
        "the printed list is wrong; the unit is right"
    )
    assert result.disagreement("int1-voices", 1) is None


# --- from a backup manifest --------------------------------------------------


def test_from_backup_reads_named_bank_slots(tmp_path: Path) -> None:
    write_manifest(
        tmp_path,
        [
            row(
                "int1-voices",
                0,
                kind=dumps.VOICE,
                fmt=dumps.FMT_VOICE,
                mt=1,
                name="Invented One",
            ),
            row(
                "int1-drum",
                0,
                kind=dumps.DRUM,
                fmt=dumps.FMT_DRUM,
                mt=1,
                mn=63,
                name="Invented Kit",
            ),
            row(
                "int1-performances",
                0,
                kind=dumps.PERFORMANCE,
                fmt=dumps.FMT_PERF,
                name="Invented Perf",
            ),
            row(
                "multi",
                0,
                kind=dumps.MULTI,
                fmt=dumps.FMT_MULTI,
                name="Invented Multi",
            ),
        ],
    )

    result = catalog.from_backup(tmp_path)

    assert isinstance(result, catalog.Catalog)
    assert len(result) == 4
    assert result.name("int1-voices", 0) == "Invented One"
    assert result.name("int1-drum", 0) == "Invented Kit"
    assert result.name("int1-performances", 0) == "Invented Perf"
    assert result.name("multi", 0) == "Invented Multi"
    assert str(tmp_path.resolve()) in result.source
    assert "2026-12-03T12:00:00+00:00" in result.source
    assert "tg500" in result.source


def test_from_backup_skips_non_banks_and_unreadable_names(
    tmp_path: Path,
) -> None:
    write_manifest(
        tmp_path,
        [
            row(
                "edit-buffers",
                0,
                kind=dumps.VOICE,
                fmt=dumps.FMT_VOICE,
                mt=127,
                name="Edit Buffer",
            ),
            row(
                "setup",
                0,
                kind=dumps.SETUP,
                fmt=dumps.FMT_SETUP,
                name="Setup Bytes",
            ),
            row(
                "int2-voices",
                1,
                kind=dumps.VOICE,
                fmt=dumps.FMT_VOICE,
                mt=3,
                mn=1,
                name=dumps.UNKNOWN_NAME,
            ),
            row(
                "int2-voices",
                2,
                kind=dumps.VOICE,
                fmt=dumps.FMT_VOICE,
                mt=3,
                mn=2,
                name="   ",
            ),
        ],
    )

    result = catalog.from_backup(tmp_path)

    assert len(result) == 0
    assert result.name("edit-buffers", 0) is None
    assert result.name("setup", 0) is None
    assert result.name("int2-voices", 1) is None


def test_from_backup_needs_a_manifest(tmp_path: Path) -> None:
    with pytest.raises(backup.ManifestError):
        catalog.from_backup(tmp_path)


# --- from the unit -----------------------------------------------------------


def _expected_direct_calls() -> list[tuple[str, int, int]]:
    """The addresses a read of the TG500's direct internal banks makes."""
    calls: list[tuple[str, int, int]] = []
    for bank in banks.TG500.banks:
        if not bank.present or bank.rom or not bank.direct_read:
            continue
        if bank.kind == dumps.SETUP:
            continue
        assert bank.memory_type is not None
        for index in range(bank.count):
            calls.append((bank.format, bank.memory_type, bank.first + index))
    return calls


def test_from_device_reads_only_direct_internal_banks() -> None:
    reader = Reader(
        {
            (dumps.FMT_VOICE, 0, 0): "InvOne",
            (dumps.FMT_DRUM, 0, 63): "InvKit",
            (dumps.FMT_VOICE, 3, 0): None,
            (dumps.FMT_PERF, 0, 0): "   ",
        }
    )

    result = catalog.from_device(reader)

    expected = _expected_direct_calls()
    assert reader.calls == expected
    assert len(expected) == 208
    assert result.name("int1-voices", 0) == "InvOne"
    assert result.name("int1-drum", 0) == "InvKit"
    assert result.name("int2-voices", 0) is None
    assert result.name("int1-performances", 0) is None
    assert result.name("multi", 0) == "Slot000"
    assert len(result) == len(expected) - 2
    assert result.source == "unit (tg500)"


def test_from_device_accepts_an_explicit_source() -> None:
    result = catalog.from_device(Reader({}), source="unit Fake Port")

    assert result.source == "unit Fake Port"


def test_from_device_refuses_a_mismatched_record() -> None:
    with pytest.raises(catalog.CatalogError, match="asked for"):
        catalog.from_device(WrongReader())


def test_from_device_skips_the_sy85_setup() -> None:
    reader = Reader({})

    catalog.from_device(reader, profile=banks.SY85)

    assert (dumps.FMT_SY85_SETUP, 0, 0) not in reader.calls


# --- the extractor -----------------------------------------------------------


def test_extractor_default_output_is_the_catalog_path() -> None:
    assert extract.DEFAULT_OUTPUT == catalog.DEFAULT_PATH


def test_extractor_writes_a_loadable_catalog(tmp_path: Path) -> None:
    directory = write_manifest(
        tmp_path / "backup",
        [
            row(
                "int1-voices",
                2,
                kind=dumps.VOICE,
                fmt=dumps.FMT_VOICE,
                mt=1,
                mn=2,
                name="Invented Two",
            ),
            row(
                "int1-voices",
                0,
                kind=dumps.VOICE,
                fmt=dumps.FMT_VOICE,
                mt=1,
                mn=0,
                name="Invented Zero",
            ),
        ],
    )
    output = tmp_path / "out" / "catalog.json"

    code = extract.main(["--backup", str(directory), "-o", str(output)])

    assert code == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["banks"]["int1-voices"] == [
        {"n": 0, "name": "Invented Zero"},
        {"n": 2, "name": "Invented Two"},
    ]
    assert "backup" in payload["source"]
    assert payload["generated"]
    assert "Not distributed" in payload["note"]
    loaded = catalog.load(str(output))
    assert loaded.name("int1-voices", 0) == "Invented Zero"


def test_extractor_reports_a_missing_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "catalog.json"

    code = extract.main(["--backup", str(tmp_path / "absent"), "-o", str(output)])

    assert code == 1
    assert "error:" in capsys.readouterr().err
    assert not output.exists()


def test_extractor_refuses_to_write_an_empty_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = write_manifest(
        tmp_path / "backup",
        [
            row(
                "setup",
                0,
                kind=dumps.SETUP,
                fmt=dumps.FMT_SETUP,
                name="Setup Bytes",
            )
        ],
    )
    output = tmp_path / "catalog.json"

    code = extract.main(["--backup", str(directory), "-o", str(output)])

    assert code == 1
    assert "no names found" in capsys.readouterr().err
    assert not output.exists()


def test_extractor_requires_exactly_one_source(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        extract.main(["-o", str(tmp_path / "catalog.json")])
    with pytest.raises(SystemExit):
        extract.main(
            [
                "--backup",
                str(tmp_path),
                "--port",
                "Fake Port",
                "-o",
                str(tmp_path / "catalog.json"),
            ]
        )


def test_extractor_unit_source_is_read_and_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed: list[str] = []
    calls: dict[str, Any] = {}

    class Transport:
        def __init__(self, port: str) -> None:
            self.port = port

        def close(self) -> None:
            closed.append(self.port)

    def fake_bridge(
        profile: banks.Profile,
        transport: Transport,
        *,
        device_number: int = 15,
    ) -> tuple[str, banks.Profile, str, int]:
        return ("bridge", profile, transport.port, device_number)

    def fake_from_device(
        device: Any,
        *,
        profile: banks.Profile,
        source: str = "",
    ) -> catalog.Catalog:
        calls["device"] = device
        calls["profile"] = profile
        calls["source"] = source
        return catalog.Catalog(
            [catalog.Entry("int1-voices", 0, "Invented A")], source=source
        )

    monkeypatch.setattr(extract, "RtMidiTransport", Transport)
    monkeypatch.setattr(extract, "Bridge", fake_bridge)
    monkeypatch.setattr(extract.catalog, "from_device", fake_from_device)
    output = tmp_path / "catalog.json"

    code = extract.main(
        [
            "--port",
            "Fake Port",
            "--device-number",
            "7",
            "-o",
            str(output),
        ]
    )

    assert code == 0
    assert closed == ["Fake Port"]
    assert calls["device"] == ("bridge", banks.TG500, "Fake Port", 7)
    assert calls["profile"] is banks.TG500
    assert calls["source"] == "unit Fake Port (tg500)"
    loaded = catalog.load(str(output))
    assert loaded.name("int1-voices", 0) == "Invented A"
