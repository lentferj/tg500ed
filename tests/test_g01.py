"""SY85 .G01 (SY85ALL / SY85WVAL) structural reader and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tg500 import dumps, g01, importer
from tg500ed import cli


def _image(path: Path, signature: bytes = g01.ALL_SIGNATURE) -> Path:
    data = bytearray(0x11000)
    data[: len(signature)] = signature
    for key, start in g01.BANK_STARTS.items():
        for index in range(g01.COUNT):
            base = start + index * g01.record_size(key)
            name = f"{key[:2].upper()}{index:02d}Test".encode()[:8]
            data[base + g01.NAME_OFFSET : base + g01.NAME_OFFSET + 8] = name.ljust(8)
    path.write_bytes(bytes(data))
    return path


def test_reads_banks_and_names(tmp_path: Path) -> None:
    image = g01.read(_image(tmp_path / "set.G01"))
    assert image.signature == "SY85ALL"
    assert not image.is_wave_container
    assert set(image.banks) == set(g01.BANK_STARTS)
    assert len(image.banks["voice1"]) == 64
    assert image.banks["voice1"][0].name == "VO00Test"
    assert image.banks["perf2"][63].name == "PE63Test"
    assert image.banks["voice1"][0].index == 0
    assert len(image.banks["voice1"][0].data) == g01.DATA_SIZE


def test_wave_container_is_recognised_but_not_decoded(tmp_path: Path) -> None:
    image = g01.read(_image(tmp_path / "wave.G01", g01.WAVE_SIGNATURE))
    assert image.signature == "SY85WVAL"
    assert image.is_wave_container
    assert image.banks == {}


def test_unknown_signature_refuses(tmp_path: Path) -> None:
    path = tmp_path / "not.G01"
    path.write_bytes(b"NOPE" + bytes(1000))
    with pytest.raises(g01.G01Error):
        g01.read(path)


def test_truncated_voice_banks_refuse(tmp_path: Path) -> None:
    path = tmp_path / "short.G01"
    path.write_bytes(g01.ALL_SIGNATURE + bytes(1000))
    with pytest.raises(g01.G01Error):
        g01.read(path)


def test_cli_g01_info_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _image(tmp_path / "set.G01")
    code = cli.main(["g01-info", str(path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["signature"] == "SY85ALL"
    assert payload["banks"]["voice1"]["count"] == 64
    assert payload["banks"]["voice1"]["names"][0] == "VO00Test"


def test_cli_g01_info_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _image(tmp_path / "set.G01")
    code = cli.main(["g01-info", str(path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "SY85ALL" in out
    assert "voice1" in out and "64" in out


def test_synth_all_uses_the_same_bank_offsets(tmp_path: Path) -> None:
    image = g01.read(_image(tmp_path / "syn.G02", b"SY85SYNALL"))
    assert image.signature == "SY85SYNALL"
    assert image.banks["voice1"][0].name == "VO00Test"
    assert len(image.banks["perf2"]) == 64


def test_wave_all_is_recognised(tmp_path: Path) -> None:
    image = g01.read(_image(tmp_path / "wave.G01", b"SY85WVALL"))
    assert image.signature == "SY85WVALL"
    assert image.is_wave_container
    assert image.banks == {}


def test_sequence_container_is_recognised_and_out_of_scope(tmp_path: Path) -> None:
    image = g01.read(_image(tmp_path / "song.G02", b"SY85SEQ"))
    assert image.signature == "SY85SEQ"
    assert image.is_sequence_container
    assert image.banks == {}


def test_unused_records_have_no_garbage_name(tmp_path: Path) -> None:
    path = tmp_path / "blank.G01"
    data = bytearray(0x11000)
    data[:7] = b"SY85ALL"
    for key, start in g01.BANK_STARTS.items():
        base = start
        data[base + g01.NAME_OFFSET : base + g01.NAME_OFFSET + 8] = b"Used    "
        stride = g01.record_size(key)
        data[base + stride + g01.NAME_OFFSET : base + stride + g01.NAME_OFFSET + 8] = (
            b"\x00\x01\x02\x03\x04\x05\x06\x07"
        )
    path.write_bytes(bytes(data))
    image = g01.read(path)
    assert image.banks["voice1"][0].name == "Used"
    assert image.banks["voice1"][1].name == ""


def test_cli_reports_named_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _image(tmp_path / "set.G01")
    code = cli.main(["g01-info", str(path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["banks"]["voice1"]["named"] == 64


def test_voice_payload_mapping_and_high_bit_fold() -> None:
    raw = bytearray(0xA2)
    for index in range(1, 10):
        raw[index] = index
    raw[10] = 0x21
    raw[11] = 0xE0  # high bit: payload should become 0x60 and flag the prev byte
    payload = g01.voice_payload(bytes(raw))
    assert len(payload) == g01.VOICE_DATA_SIZE
    assert payload[1:10] == bytes(range(1, 10))
    assert payload[11] == 0x21
    assert payload[13] == 0x60
    assert payload[12] == 1


def test_voice_payload_keeps_the_name() -> None:
    raw = bytearray(0xA2)
    raw[g01.NAME_OFFSET : g01.NAME_OFFSET + 8] = b"TestName"
    payload = g01.voice_payload(bytes(raw))
    assert payload[dumps.NAME_SLICE] == b"TestName"


def test_cli_g01_convert_writes_voice_frames(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _image(tmp_path / "set.G01")
    out = tmp_path / "out"
    code = cli.main(["g01-convert", str(source), "--out", str(out)])
    assert code == 0
    written = sorted(out.glob("set_VCE*.syx"))
    assert [path.name for path in written] == [
        "set_VCE1.syx",
        "set_VCE2.syx",
        "set_VCE3.syx",
        "set_VCE4.syx",
    ]
    frames = written[0].read_bytes()
    first = dumps.parse_dump(frames[:240])
    assert first.fmt == dumps.FMT_VOICE
    assert first.mt == 0
    assert first.mn == 0
    assert first.name == "VO00Test"
    assert len(first.data) == g01.VOICE_DATA_SIZE


def test_performance_payload_mapping_and_fold() -> None:
    raw = bytearray(0xA8)
    for index in range(1, 10):
        raw[index] = index
    raw[49:57] = b"PerfName"
    raw[10] = 0x21
    raw[11] = 0xE0  # high bit: payload should become 0x60 and flag the prev byte
    payload = g01.performance_payload(bytes(raw))
    assert len(payload) == g01.PERF_DATA_SIZE
    assert payload[1:10] == bytes(range(1, 10))
    assert payload[dumps.NAME_SLICE] == b"PerfName"
    assert payload[11] == 0x21
    assert payload[13] == 0x60
    assert payload[12] == 1


def test_performance_payload_clears_the_tg500_masked_flag() -> None:
    raw = bytearray(0xA8)
    for source in (60, 87, 114, 141):
        raw[source] = 0x13
    payload = g01.performance_payload(bytes(raw))
    assert [payload[offset] for offset in g01.PERF_MASKED_BITS] == [3, 3, 3, 3]


def test_cli_g01_convert_writes_performance_frames(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _image(tmp_path / "set.G01")
    out = tmp_path / "out"
    code = cli.main(["g01-convert", str(source), "--out", str(out)])
    assert code == 0
    written = sorted(out.glob("set_PFM*.syx"))
    assert [path.name for path in written] == ["set_PFM1.syx", "set_PFM2.syx"]
    frames = written[0].read_bytes()
    assert len(frames) == 64 * 290
    last = dumps.parse_dump(frames[-290:])
    assert last.fmt == dumps.FMT_PERF
    assert last.mt == 0
    assert last.mn == 63
    assert last.name == "PE63Test"
    assert len(last.data) == g01.PERF_DATA_SIZE


def test_importer_reads_a_g01_as_tg500_records(tmp_path: Path) -> None:
    path = _image(tmp_path / "set.G01")
    source = importer.read_import(str(path))
    assert source.container == "g01"
    counts: dict[tuple[str, str], int] = {}
    for record in source.records:
        key = (record.source_bank or "", record.kind)
        counts[key] = counts.get(key, 0) + 1
    assert counts == {
        ("perf1", "performance"): 64,
        ("perf2", "performance"): 64,
        ("voice1", "voice"): 63,
        ("voice2", "voice"): 63,
        ("voice3", "voice"): 63,
        ("voice4", "voice"): 63,
    }
    first = source.records[0]
    assert first.source_profile == "sy85"
    assert first.fmt == dumps.FMT_PERF
    assert first.name == "PE00Test"
    assert len(first.raw) == g01.PERF_DATA_SIZE


def test_importer_refuses_a_wave_g01(tmp_path: Path) -> None:
    path = _image(tmp_path / "wave.G01", g01.WAVE_SIGNATURE)
    with pytest.raises(importer.ImportFormatError) as excinfo:
        importer.read_import(str(path))
    message = str(excinfo.value)
    assert "no records to import" in message
    assert "record disk" in message


def test_db_import_accepts_a_g01(tmp_path: Path) -> None:
    source = _image(tmp_path / "set.G01")
    database = tmp_path / "library.db"
    assert cli.main(["db-import", str(source), "--db", str(database)]) == 0
    assert database.is_file()
