"""Opt-in check of the WVALL extractor against a known SDS corpus.

Set ``TG500_SAMPLE_CORPUS`` to an extracted Ambient/Techno archive.  The test
reads its ``.G01`` and ``Samples/*.syx`` files in place; no sample data is
copied into the repository.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tg500 import sampleconvert, sds

CORPUS = os.environ.get("TG500_SAMPLE_CORPUS")

pytestmark = pytest.mark.skipif(
    not CORPUS,
    reason="set TG500_SAMPLE_CORPUS to an extracted Ambient/Techno archive",
)


def _corpus_root() -> Path:
    if not CORPUS:
        pytest.skip("TG500_SAMPLE_CORPUS is not set")
    root = Path(CORPUS)
    if not root.is_dir():
        pytest.skip(f"corpus directory does not exist: {root}")
    return root


def _g01_path(root: Path) -> Path:
    matches = sorted(root.glob("*.G01"))
    if not matches:
        pytest.skip(f"no .G01 file in {root}")
    if len(matches) > 1:
        pytest.skip(f"more than one .G01 file in {root}")
    return matches[0]


def _samples_dir(root: Path) -> Path:
    samples = root / "Samples"
    if not samples.is_dir():
        pytest.skip(f"no Samples/ directory in {root}")
    return samples


@pytest.fixture(scope="module")
def image() -> bytes:
    return _g01_path(_corpus_root()).read_bytes()


def _known_sample(number: int) -> sds.SdsSample:
    path = _samples_dir(_corpus_root()) / f"sample{number:02d}.syx"
    if not path.is_file():
        pytest.skip(f"known sample is not present: {path}")
    return sds.parse_file(path.read_bytes())


def _known_period_or_default(number: int) -> int:
    path = _samples_dir(_corpus_root()) / f"sample{number:02d}.syx"
    if path.is_file():
        return sds.parse_file(path.read_bytes()).header.period_ns
    return 22675


@pytest.mark.parametrize("number", range(32))
def test_conversion_matches_known_sds(image: bytes, number: int) -> None:
    known = _known_sample(number)
    converted = sampleconvert.to_sds_sample(
        image, number, period_ns=known.header.period_ns
    )
    assert converted.header.number == number
    assert converted.header.bits == 16
    assert converted.header.period_ns == known.header.period_ns
    assert converted.header.frames == known.header.frames
    assert converted.header.loop_start == known.header.loop_start
    assert converted.header.loop_end == known.header.loop_end
    assert converted.header.loop_type == known.header.loop_type
    assert converted.words == known.words[: converted.header.frames]

    rebuilt = sds.parse_file(sds.build_file(converted))
    assert rebuilt.header == converted.header
    assert (
        rebuilt.words[: rebuilt.header.frames]
        == converted.words[: rebuilt.header.frames]
    )


@pytest.mark.parametrize("number", [32, 47])
def test_unverified_sample_is_refused(image: bytes, number: int) -> None:
    period = _known_period_or_default(number)
    with pytest.raises(sampleconvert.SampleConvertError):
        sampleconvert.to_sds_sample(image, number, period_ns=period)
