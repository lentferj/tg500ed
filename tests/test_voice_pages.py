"""Voice parameters are grouped by the printed manual's Voice Edit pages."""

from __future__ import annotations

from tg500 import model

EXPECTED_COUNTS = {
    "common": 2,
    "osc": 9,
    "aeg": 19,
    "filter": 30,
    "peg": 14,
    "lfo": 10,
    "ctrl": 24,
    "effect": 21,
}

SENTINELS = {
    "common": "voice total level",
    "osc": "wave number",
    "aeg": "level scaling level1",
    "filter": "cutoff frequency",
    "peg": "loop switch",
    "lfo": "phase",
    "ctrl": "MC1 pmod range",
    "effect": "effect mode",
}


def test_manual_page_order_and_counts() -> None:
    assert tuple(EXPECTED_COUNTS) == model.VOICE_PAGE_ORDER
    for page, count in EXPECTED_COUNTS.items():
        bindings = model.voice_page_bindings(page)
        assert len(bindings) == count, page


def test_pages_are_disjoint_and_cover_every_parameter() -> None:
    seen: set[int] = set()
    total = len(list(model.VOICE_BINDINGS))
    for page in model.VOICE_PAGE_ORDER:
        indexes = model.VOICE_PAGE_INDEXES[page]
        assert not (seen & set(indexes)), page
        seen |= set(indexes)
    assert seen == set(range(total))
    assert total == sum(EXPECTED_COUNTS.values()) == 129


def test_each_page_contains_its_manual_sentinel() -> None:
    for page, sentinel in SENTINELS.items():
        names = [binding.param.name for binding in model.voice_page_bindings(page)]
        assert sentinel in names, (page, sentinel)


def test_filter_eg_subset_is_part_of_the_filter_page() -> None:
    filter_indexes = set(model.VOICE_PAGE_INDEXES["filter"])
    assert set(model.VOICE_FEG_INDEXES) <= filter_indexes
    assert len(model.voice_feg_bindings()) == 13


def test_unknown_page_returns_the_full_table() -> None:
    assert len(model.voice_page_bindings("nonsense")) == 129
