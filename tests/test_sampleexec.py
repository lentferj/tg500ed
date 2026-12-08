# SPDX-License-Identifier: GPL-2.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 tg500ed contributors
#
# This file is part of tg500ed.
#
# tg500ed is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 2 of the License, or (at your option) any later
# version.

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fake_midi import FakeTransport

from tg500 import messages, sampleexec, sampleplan, sds, wvall


def _sample(number: int) -> sds.SdsSample:
    header = sds.SampleHeader(
        channel=0,
        number=number,
        bits=16,
        period_ns=45255,
        frames=2,
        loop_start=0,
        loop_end=1,
        loop_type=sds.LOOP_FORWARD,
    )
    return sds.SdsSample(header=header, words=(0, 1))


def _plan(
    *,
    policy: str = "append",
    samples: tuple[sampleplan.PlannedSampleSend, ...] = (),
    keymaps: tuple[sampleplan.PlannedSampleSend, ...] = (),
) -> sampleplan.SamplePlan:
    return sampleplan.SamplePlan(samples=samples, keymaps=keymaps, policy=policy)


class _FakeDevice:
    def __init__(
        self,
        *,
        fail_sample_at: int | None = None,
        fail_keymap_at: int | None = None,
        fail_backup: bool = False,
        verify_sample_failures: list[str] | None = None,
        verify_keymap_failures: list[str] | None = None,
    ) -> None:
        self.log: list[tuple[Any, ...]] = []
        self._fail_sample_at = fail_sample_at
        self._fail_keymap_at = fail_keymap_at
        self._fail_backup = fail_backup
        self._verify_sample_failures = verify_sample_failures or []
        self._verify_keymap_failures = verify_keymap_failures or []
        self._sends = 0
        self._keymaps = 0

    def backup_samples(self, destination: Path) -> None:
        self.log.append(("backup", str(destination)))
        if self._fail_backup:
            raise RuntimeError("backup failed")

    def send_sample(self, sample: sds.SdsSample) -> None:
        self.log.append(("send_sample", sample.header.number))
        self._sends += 1
        if self._fail_sample_at == self._sends:
            raise RuntimeError("sample send failed")

    def send_keymap(self, number: int, payload: bytes) -> None:
        self.log.append(("send_keymap", number, payload))
        self._keymaps += 1
        if self._fail_keymap_at == self._keymaps:
            raise RuntimeError("keymap send failed")

    def verify_samples(self, samples: Any) -> list[str]:
        self.log.append(("verify_samples", len(samples)))
        return list(self._verify_sample_failures)

    def verify_keymaps(self, items: Any) -> list[str]:
        self.log.append(("verify_keymaps", len(items)))
        return list(self._verify_keymap_failures)


def test_execute_sample_import_success_order(tmp_path: Path) -> None:
    plan = _plan(
        samples=(
            sampleplan.PlannedSampleSend(1, 10, 0),
            sampleplan.PlannedSampleSend(2, 11, 0),
        ),
        keymaps=(
            sampleplan.PlannedSampleSend(1, 10, 0),
            sampleplan.PlannedSampleSend(2, 11, 0),
        ),
    )
    device = _FakeDevice()
    backup = tmp_path / "backup"
    record_plan = object()
    record_calls: list[Any] = []

    def record_writer(value: Any) -> None:
        record_calls.append(value)
        device.log.append(("record", value))

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=backup,
        samples={1: _sample(1), 2: _sample(2)},
        keymaps={1: b"one", 2: b"two"},
        record_plan=record_plan,
        record_writer=record_writer,
    )

    assert device.log == [
        ("backup", str(backup)),
        ("send_sample", 1),
        ("send_sample", 2),
        ("send_keymap", 10, b"one"),
        ("send_keymap", 11, b"two"),
        ("verify_samples", 2),
        ("verify_keymaps", 2),
        ("record", record_plan),
    ]
    assert record_calls == [record_plan]
    assert [phase.phase for phase in result.phases] == [
        sampleexec.PHASE_BACKUP,
        sampleexec.PHASE_SAMPLES,
        sampleexec.PHASE_KEYMAPS,
        sampleexec.PHASE_VERIFY,
        sampleexec.PHASE_RECORDS,
    ]
    assert all(phase.ok for phase in result.phases)
    assert result.ok is True
    assert result.record_written is True
    assert result.samples_sent == 2
    assert result.samples_remain is False
    assert result.panel_assignment_required is True


def test_execute_sample_import_sample_failure_skips_rest(tmp_path: Path) -> None:
    plan = _plan(
        samples=(
            sampleplan.PlannedSampleSend(1, 10, 0),
            sampleplan.PlannedSampleSend(2, 11, 0),
        ),
        keymaps=(sampleplan.PlannedSampleSend(1, 10, 0),),
    )
    device = _FakeDevice(fail_sample_at=2)
    record_calls: list[Any] = []

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=tmp_path / "backup",
        samples={1: _sample(1), 2: _sample(2)},
        keymaps={1: b"one"},
        record_plan=object(),
        record_writer=record_calls.append,
    )

    assert device.log == [
        ("backup", str(tmp_path / "backup")),
        ("send_sample", 1),
        ("send_sample", 2),
    ]
    assert record_calls == []
    samples = result.phase(sampleexec.PHASE_SAMPLES)
    assert samples is not None
    assert samples.failed is True
    assert samples.count == 1
    for name in (
        sampleexec.PHASE_KEYMAPS,
        sampleexec.PHASE_VERIFY,
        sampleexec.PHASE_RECORDS,
    ):
        phase = result.phase(name)
        assert phase is not None
        assert phase.skipped is True
    assert result.record_written is False
    assert result.samples_remain is True


def test_execute_sample_import_refuses_strict_writes(tmp_path: Path) -> None:
    plan = _plan(
        policy="strict",
        samples=(sampleplan.PlannedSampleSend(1, 10, 0),),
    )
    device = _FakeDevice()

    with pytest.raises(sampleexec.SampleExecError):
        sampleexec.execute_sample_import(
            plan,
            device=device,
            backup_dir=tmp_path / "backup",
            samples={1: _sample(1)},
        )

    assert device.log == []


def test_execute_sample_import_refuses_missing_sds_sample(tmp_path: Path) -> None:
    plan = _plan(samples=(sampleplan.PlannedSampleSend(1, 10, 0),))
    device = _FakeDevice()

    with pytest.raises(sampleexec.SampleExecError):
        sampleexec.execute_sample_import(
            plan,
            device=device,
            backup_dir=tmp_path / "backup",
        )

    assert device.log == []


def _one_sample_keymap_plan() -> sampleplan.SamplePlan:
    return _plan(
        samples=(sampleplan.PlannedSampleSend(1, 10, 0),),
        keymaps=(sampleplan.PlannedSampleSend(1, 10, 0),),
    )


def test_execute_sample_import_record_failure_leaves_samples(tmp_path: Path) -> None:
    plan = _one_sample_keymap_plan()
    device = _FakeDevice()
    backup = tmp_path / "backup"

    def record_writer(value: Any) -> None:
        raise RuntimeError("record write refused")

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=backup,
        samples={1: _sample(1)},
        keymaps={1: b"one"},
        record_plan=object(),
        record_writer=record_writer,
    )

    assert device.log == [
        ("backup", str(backup)),
        ("send_sample", 1),
        ("send_keymap", 10, b"one"),
        ("verify_samples", 1),
        ("verify_keymaps", 1),
    ]
    records = result.phase(sampleexec.PHASE_RECORDS)
    assert records is not None
    assert records.failed is True
    assert "record write refused" in records.error
    assert result.record_written is False
    assert result.samples_remain is True
    assert result.restored is False
    assert result.ok is False


def test_execute_sample_import_record_failure_restores(tmp_path: Path) -> None:
    plan = _one_sample_keymap_plan()
    device = _FakeDevice()
    backup = tmp_path / "backup"
    restored_paths: list[Path] = []

    def restore(path: Path) -> None:
        restored_paths.append(path)

    def record_writer(value: Any) -> None:
        raise RuntimeError("record write refused")

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=backup,
        samples={1: _sample(1)},
        keymaps={1: b"one"},
        record_plan=object(),
        record_writer=record_writer,
        restore=restore,
    )

    assert restored_paths == [backup]
    assert result.restored is True
    assert result.samples_remain is False
    records = result.phase(sampleexec.PHASE_RECORDS)
    assert records is not None
    assert records.failed is True


def test_execute_sample_import_restore_failure_keeps_samples(tmp_path: Path) -> None:
    plan = _one_sample_keymap_plan()
    device = _FakeDevice()

    def restore(path: Path) -> None:
        raise RuntimeError("restore failed")

    def record_writer(value: Any) -> None:
        raise RuntimeError("record write refused")

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=tmp_path / "backup",
        samples={1: _sample(1)},
        keymaps={1: b"one"},
        record_plan=object(),
        record_writer=record_writer,
        restore=restore,
    )

    assert result.restored is False
    assert result.samples_remain is True
    records = result.phase(sampleexec.PHASE_RECORDS)
    assert records is not None
    assert records.failed is True


def test_execute_sample_import_keymap_failure_skips_rest(tmp_path: Path) -> None:
    plan = _plan(
        samples=(
            sampleplan.PlannedSampleSend(1, 10, 0),
            sampleplan.PlannedSampleSend(2, 11, 0),
        ),
        keymaps=(
            sampleplan.PlannedSampleSend(1, 10, 0),
            sampleplan.PlannedSampleSend(2, 11, 0),
        ),
    )
    device = _FakeDevice(fail_keymap_at=2)
    backup = tmp_path / "backup"
    record_calls: list[Any] = []

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=backup,
        samples={1: _sample(1), 2: _sample(2)},
        keymaps={1: b"one", 2: b"two"},
        record_plan=object(),
        record_writer=record_calls.append,
    )

    assert device.log == [
        ("backup", str(backup)),
        ("send_sample", 1),
        ("send_sample", 2),
        ("send_keymap", 10, b"one"),
        ("send_keymap", 11, b"two"),
    ]
    keymaps = result.phase(sampleexec.PHASE_KEYMAPS)
    assert keymaps is not None
    assert keymaps.failed is True
    assert keymaps.count == 1
    for name in (sampleexec.PHASE_VERIFY, sampleexec.PHASE_RECORDS):
        phase = result.phase(name)
        assert phase is not None
        assert phase.skipped is True
    assert record_calls == []
    assert result.samples_remain is True


def test_execute_sample_import_verification_failure_skips_records(
    tmp_path: Path,
) -> None:
    plan = _one_sample_keymap_plan()
    device = _FakeDevice(verify_sample_failures=["sample 1 differs"])
    backup = tmp_path / "backup"
    record_calls: list[Any] = []

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=backup,
        samples={1: _sample(1)},
        keymaps={1: b"one"},
        record_plan=object(),
        record_writer=record_calls.append,
    )

    verify = result.phase(sampleexec.PHASE_VERIFY)
    assert verify is not None
    assert verify.failed is True
    assert "sample 1 differs" in verify.error
    records = result.phase(sampleexec.PHASE_RECORDS)
    assert records is not None
    assert records.skipped is True
    assert record_calls == []
    assert result.samples_remain is True
    assert result.record_written is False
    assert result.ok is False


def test_execute_sample_import_backup_failure_writes_nothing(tmp_path: Path) -> None:
    plan = _one_sample_keymap_plan()
    device = _FakeDevice(fail_backup=True)
    backup = tmp_path / "backup"
    record_calls: list[Any] = []

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=backup,
        samples={1: _sample(1)},
        keymaps={1: b"one"},
        record_plan=object(),
        record_writer=record_calls.append,
    )

    assert device.log == [("backup", str(backup))]
    backup_phase = result.phase(sampleexec.PHASE_BACKUP)
    assert backup_phase is not None
    assert backup_phase.failed is True
    for name in (
        sampleexec.PHASE_SAMPLES,
        sampleexec.PHASE_KEYMAPS,
        sampleexec.PHASE_VERIFY,
        sampleexec.PHASE_RECORDS,
    ):
        phase = result.phase(name)
        assert phase is not None
        assert phase.skipped is True
    assert record_calls == []
    assert result.samples_sent == 0
    assert result.samples_remain is False
    assert result.record_written is False


def test_execute_sample_import_never_assigns_panel(tmp_path: Path) -> None:
    def run(confirmed: bool) -> sampleexec.ExecutionResult:
        device = _FakeDevice()
        result = sampleexec.execute_sample_import(
            _one_sample_keymap_plan(),
            device=device,
            backup_dir=tmp_path / "backup",
            samples={1: _sample(1)},
            keymaps={1: b"one"},
            record_plan=object(),
            record_writer=lambda value: None,
            panel_assignment_confirmed=confirmed,
        )
        for call in device.log:
            lowered = str(call[0]).lower()
            for word in ("panel", "initialize", "wave"):
                assert word not in lowered
        return result

    assert run(False).panel_assignment_required is True
    assert run(True).panel_assignment_required is False


def test_execute_sample_import_without_record_plan_skips_records(
    tmp_path: Path,
) -> None:
    device = _FakeDevice()

    result = sampleexec.execute_sample_import(
        _one_sample_keymap_plan(),
        device=device,
        backup_dir=tmp_path / "backup",
        samples={1: _sample(1)},
        keymaps={1: b"one"},
    )

    records = result.phase(sampleexec.PHASE_RECORDS)
    assert records is not None
    assert records.skipped is True
    assert records.detail == "no record plan"
    assert result.record_written is False
    assert result.ok is True


def test_execute_sample_import_refuses_missing_keymap(tmp_path: Path) -> None:
    device = _FakeDevice()

    with pytest.raises(sampleexec.SampleExecError):
        sampleexec.execute_sample_import(
            _one_sample_keymap_plan(),
            device=device,
            backup_dir=tmp_path / "backup",
            samples={1: _sample(1)},
        )

    assert device.log == []


def test_execute_sample_import_strict_allows_record_only(tmp_path: Path) -> None:
    plan = _plan(policy="strict")
    device = _FakeDevice()
    record_plan = object()
    record_calls: list[Any] = []

    result = sampleexec.execute_sample_import(
        plan,
        device=device,
        backup_dir=tmp_path / "backup",
        record_plan=record_plan,
        record_writer=record_calls.append,
    )

    assert record_calls == [record_plan]
    assert result.record_written is True
    assert result.samples_sent == 0
    assert result.ok is True
    verify = result.phase(sampleexec.PHASE_VERIFY)
    assert verify is not None
    assert verify.skipped is True


def test_phase_and_status_constants_exist() -> None:
    assert sampleexec.PHASE_BACKUP == "backup"
    assert sampleexec.PHASE_SAMPLES == "samples"
    assert sampleexec.PHASE_KEYMAPS == "keymaps"
    assert sampleexec.PHASE_VERIFY == "verify"
    assert sampleexec.PHASE_RECORDS == "records"
    assert sampleexec.STATUS_OK == "ok"
    assert sampleexec.STATUS_FAILED == "failed"
    assert sampleexec.STATUS_SKIPPED == "skipped"


def test_default_execution_result_is_empty() -> None:
    result = sampleexec.ExecutionResult()

    assert result.phases == ()
    assert result.backup_dir == ""
    assert result.record_written is False
    assert result.samples_sent == 0
    assert result.samples_remain is False
    assert result.restored is False
    assert result.panel_assignment_required is True


def test_phase_result_status_properties() -> None:
    ok = sampleexec.PhaseResult(sampleexec.PHASE_SAMPLES, sampleexec.STATUS_OK)
    failed = sampleexec.PhaseResult(sampleexec.PHASE_VERIFY, sampleexec.STATUS_FAILED)
    skipped = sampleexec.PhaseResult(
        sampleexec.PHASE_RECORDS, sampleexec.STATUS_SKIPPED
    )

    assert ok.ok is True
    assert ok.failed is False
    assert ok.skipped is False

    assert failed.ok is False
    assert failed.failed is True
    assert failed.skipped is False

    assert skipped.ok is False
    assert skipped.failed is False
    assert skipped.skipped is True


def test_phase_result_defaults() -> None:
    phase = sampleexec.PhaseResult("samples", "ok")

    assert phase.detail == ""
    assert phase.error == ""
    assert phase.count == 0


def test_execution_result_ok_requires_at_least_one_phase() -> None:
    assert sampleexec.ExecutionResult().ok is False

    result = sampleexec.ExecutionResult(
        phases=(sampleexec.PhaseResult("backup", "ok"),)
    )

    assert result.ok is True
    assert result.failed is False


def test_execution_result_with_mixed_phases_is_failed() -> None:
    result = sampleexec.ExecutionResult(
        phases=(
            sampleexec.PhaseResult("backup", "ok"),
            sampleexec.PhaseResult("samples", "failed", error="no room"),
            sampleexec.PhaseResult("records", "skipped"),
        )
    )

    assert result.ok is False
    assert result.failed is True


def test_execution_result_phase_lookup() -> None:
    backup = sampleexec.PhaseResult("backup", "ok")
    result = sampleexec.ExecutionResult(phases=(backup,))

    assert result.phase("backup") is backup
    assert result.phase("records") is None


def test_execution_result_summary_ok() -> None:
    result = sampleexec.ExecutionResult(
        phases=(sampleexec.PhaseResult("backup", "ok"),)
    )

    assert result.summary == "ok"


def test_execution_result_summary_without_phases() -> None:
    assert sampleexec.ExecutionResult().summary == "no phases"


def test_execution_result_summary_reports_first_failure() -> None:
    result = sampleexec.ExecutionResult(
        phases=(
            sampleexec.PhaseResult("backup", "ok"),
            sampleexec.PhaseResult("samples", "failed", error="no room"),
            sampleexec.PhaseResult("verify", "failed", error="mismatch"),
        )
    )

    assert result.summary == "samples: no room"


def test_execution_result_summary_falls_back_to_detail_then_failed() -> None:
    detail = sampleexec.ExecutionResult(
        phases=(sampleexec.PhaseResult("samples", "failed", detail="short send"),)
    )
    bare = sampleexec.ExecutionResult(
        phases=(sampleexec.PhaseResult("samples", "failed"),)
    )

    assert detail.summary == "samples: short send"
    assert bare.summary == "samples: failed"


def test_keymaps_for_plan_uses_the_source_key_range() -> None:
    source = wvall.Sample(
        index=3,
        original_key=60,
        low_key=1,
        high_key=90,
        base=0,
        loop_start=0,
        loop_end=99,
        frames=100,
        raw=b"",
    )
    image = wvall.WaveImage(
        offset=0,
        names=(),
        sample_flags=b"",
        waveforms=(wvall.Waveform(index=1, name="Test", samples=(source,)),),
    )
    plan = sampleplan.SamplePlan(
        keymaps=(sampleplan.PlannedSampleSend(3, 0, 1),), policy="append"
    )

    payloads = sampleexec.keymaps_for_plan(image, plan)

    decoded = wvall.parse_keymap_payload(payloads[3])
    assert decoded.original_key == 60
    assert decoded.low_code == wvall.key_code(1)
    assert decoded.high_code == wvall.key_code(90)
    assert decoded.volume == 0


def test_retarget_samples_renumbers_the_dump_header() -> None:
    source = _sample(3)
    plan = sampleplan.SamplePlan(
        samples=(sampleplan.PlannedSampleSend(3, 5, 1),), policy="append"
    )

    retargeted = sampleexec.retarget_samples({3: source}, plan)

    assert retargeted[3].header.number == 5
    assert retargeted[3].header.frames == source.header.frames
    assert retargeted[3].words == source.words


def test_retarget_samples_refuses_a_missing_source() -> None:
    plan = sampleplan.SamplePlan(
        samples=(sampleplan.PlannedSampleSend(3, 5, 1),), policy="append"
    )

    with pytest.raises(sampleexec.SampleExecError, match="no SDS sample"):
        sampleexec.retarget_samples({}, plan)


class _KeymapBridge:
    def __init__(self, payload: bytes) -> None:
        self.transport = FakeTransport()
        self.device_number = 15
        self.timeout = 2.0
        self.sent: list[bytes] = []
        self.reads: list[tuple[str, int, int]] = []
        self.reply = messages.bulk_dump(15, "0040SA", 0, 50, payload)

    def send(self, frame: bytes) -> None:
        self.sent.append(bytes(frame))

    def read_bulk_frame(self, fmt: str, mt: int, mn: int) -> bytes:
        self.reads.append((fmt, mt, mn))
        assert (fmt, mt, mn) == ("0040SA", 0, 50)
        return self.reply


def _keymap_payload() -> bytes:
    sample = wvall.Sample(
        index=50,
        original_key=60,
        low_key=1,
        high_key=127,
        base=0,
        loop_start=0,
        loop_end=99,
        frames=100,
        raw=b"",
    )
    return wvall.keymap_payload(sample, volume=63)


def test_bridge_executor_backup_marker_and_keymap_verify(tmp_path: Path) -> None:
    payload = _keymap_payload()
    bridge = _KeymapBridge(payload)
    adapter = sampleexec.BridgeSampleExecutor(bridge, keymap_settle=0)
    adapter.backup_samples(tmp_path / "backup")
    assert (tmp_path / "backup" / "NO-BACKUP.txt").is_file()
    adapter.send_keymap(50, payload)
    assert bridge.sent and bridge.sent[0][:4] == bytes((0xF0, 0x43, 0x0F, 0x7A))
    assert adapter.verify_keymaps([(50, payload)]) == []


def test_sample_ram_error_reports_an_overflow() -> None:
    plan = sampleplan.SamplePlan(
        samples=(sampleplan.PlannedSampleSend(3, 0, 1),), policy="append"
    )
    sample = _sample(3)
    occupied = [SimpleNamespace(occupied=True, frames=600_000)]

    error = sampleexec.sample_ram_error(occupied, plan, {3: sample})

    assert "would overflow" in error
    assert "600000" not in error  # the message reports KB, not frames


def test_bridge_executor_send_sample_uses_the_configured_channel() -> None:
    bridge = _KeymapBridge(_keymap_payload())
    adapter = sampleexec.BridgeSampleExecutor(bridge, channel=5, gap=0)
    sample = _sample(50)
    assert sample.header.channel == 0

    adapter.send_sample(sample)

    assert len(bridge.transport.sent) == 2  # header + one data packet
    assert all(frame[2] == 5 for frame in bridge.transport.sent)
    assert bridge.transport.sent[0][3] == sds.SDS_DUMP_HEADER
    assert bridge.transport.sent[1][3] == sds.SDS_DATA_PACKET


def test_bridge_executor_cancels_before_keymap_verification() -> None:
    bridge = _KeymapBridge(_keymap_payload())
    cancel = _CancelAfter(allowed=0)
    adapter = sampleexec.BridgeSampleExecutor(bridge, cancel=cancel)

    with pytest.raises(sampleexec.SampleExecError, match="cancelled"):
        adapter.verify_keymaps([(50, _keymap_payload())])

    assert cancel.checks == 1
    assert bridge.reads == []


def test_sample_ram_error_reports_unknown_usage_for_an_occupied_slot() -> None:
    plan = sampleplan.SamplePlan(policy="append")
    occupied = [SimpleNamespace(number=7, occupied=True, frames=0)]

    error = sampleexec.sample_ram_error(occupied, plan, {})

    assert "unknown" in error
    assert "sample 07" in error
    assert "cannot check capacity" in error


def test_sample_ram_error_accepts_a_fitting_plan() -> None:
    plan = sampleplan.SamplePlan(
        samples=(sampleplan.PlannedSampleSend(3, 0, 1),), policy="append"
    )
    occupied = [SimpleNamespace(occupied=True, frames=1000)]

    assert sampleexec.sample_ram_error(occupied, plan, {3: _sample(3)}) == ""


def test_bridge_executor_header_verification_does_not_download() -> None:
    adapter = sampleexec.BridgeSampleExecutor(_KeymapBridge(_keymap_payload()))
    expected = _sample(50)
    adapter._client = SimpleNamespace(  # type: ignore[assignment]
        probe=lambda number: expected.header,
        download=lambda *args, **kwargs: pytest.fail("downloaded sample data"),
    )

    adapter._sample_verify = "headers"

    assert adapter.verify_samples([expected]) == []


def test_bridge_executor_refuses_an_unknown_verification_mode() -> None:
    with pytest.raises(sampleexec.SampleExecError, match="verification mode"):
        sampleexec.BridgeSampleExecutor(
            _KeymapBridge(_keymap_payload()), sample_verify="sometimes"
        )


def test_bridge_executor_refuses_a_pretend_backup(tmp_path: Path) -> None:
    bridge = _KeymapBridge(_keymap_payload())
    adapter = sampleexec.BridgeSampleExecutor(bridge, take_backup=True)
    with pytest.raises(sampleexec.SampleExecError):
        adapter.backup_samples(tmp_path / "backup")


class _CancelAfter:
    """A cancel callback that turns true after a number of checks."""

    def __init__(self, allowed: int) -> None:
        self._allowed = allowed
        self.checks = 0

    def __call__(self) -> bool:
        self.checks += 1
        return self.checks > self._allowed


def test_bridge_executor_cancels_before_a_sample_send() -> None:
    bridge = _KeymapBridge(_keymap_payload())
    cancel = _CancelAfter(allowed=0)
    adapter = sampleexec.BridgeSampleExecutor(bridge, cancel=cancel)

    with pytest.raises(sampleexec.SampleExecError, match="cancelled"):
        adapter.send_sample(_sample(50))

    assert cancel.checks == 1
    assert bridge.transport.sent == []


def test_bridge_executor_cancels_between_keymap_sends() -> None:
    payload = _keymap_payload()
    bridge = _KeymapBridge(payload)
    cancel = _CancelAfter(allowed=1)
    adapter = sampleexec.BridgeSampleExecutor(bridge, keymap_settle=0, cancel=cancel)

    adapter.send_keymap(50, payload)
    with pytest.raises(sampleexec.SampleExecError, match="cancelled"):
        adapter.send_keymap(50, payload)

    assert cancel.checks == 2
    assert len(bridge.sent) == 1


def test_bridge_executor_cancels_during_verification() -> None:
    adapter = sampleexec.BridgeSampleExecutor(
        _KeymapBridge(_keymap_payload()), cancel=_CancelAfter(allowed=1)
    )
    expected = _sample(50)
    probed: list[int] = []

    def probe(number: int) -> Any:
        probed.append(number)
        return expected.header

    adapter._client = SimpleNamespace(  # type: ignore[assignment]
        probe=probe,
        download=lambda *args, **kwargs: pytest.fail("downloaded sample data"),
    )
    adapter._sample_verify = "headers"

    with pytest.raises(sampleexec.SampleExecError, match="cancelled"):
        adapter.verify_samples([expected, expected])

    assert probed == [50]


def test_bridge_executor_cancels_before_off_verification() -> None:
    adapter = sampleexec.BridgeSampleExecutor(
        _KeymapBridge(_keymap_payload()),
        sample_verify="off",
        cancel=_CancelAfter(allowed=0),
    )

    with pytest.raises(sampleexec.SampleExecError, match="cancelled"):
        adapter.verify_samples([_sample(50)])


def test_bridge_executor_false_cancel_keeps_working() -> None:
    payload = _keymap_payload()
    bridge = _KeymapBridge(payload)
    cancel = _CancelAfter(allowed=1)
    adapter = sampleexec.BridgeSampleExecutor(bridge, keymap_settle=0, cancel=cancel)

    adapter.send_keymap(50, payload)

    assert cancel.checks == 1
    assert len(bridge.sent) == 1
