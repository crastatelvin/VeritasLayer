"""Tests for prefixed ULID identifiers."""

from __future__ import annotations

import pytest

from veritas_api import ids
from veritas_api.ids import new_id, new_ulid

ALPHABET = set(ids._ALPHABET)


def test_ulid_shape_and_uniqueness() -> None:
    values = {new_ulid() for _ in range(1000)}
    assert len(values) == 1000
    for value in values:
        assert len(value) == 26
        assert set(value) <= ALPHABET


def test_prefixed_ids() -> None:
    value = new_id("evt")
    prefix, _, ulid = value.partition("_")
    assert prefix == "evt"
    assert len(ulid) == 26


def test_ulids_sort_by_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ids.time, "time", lambda: 1_000_000.000)
    first = new_ulid()
    monkeypatch.setattr(ids.time, "time", lambda: 1_000_000.002)
    second = new_ulid()
    assert first < second


@pytest.mark.parametrize("prefix", ["", "Evt", "1evt", "evt bad", "evt-bad"])
def test_invalid_prefixes_are_rejected(prefix: str) -> None:
    with pytest.raises(ValueError):
        new_id(prefix)
