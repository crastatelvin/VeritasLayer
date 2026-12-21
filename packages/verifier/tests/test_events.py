"""Event hash formula and chain verification tests."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from veritas_verify.canonical import format_hash, parse_hash
from veritas_verify.events import (
    EVENT_HASH_DOMAIN,
    GENESIS_HASH,
    chain_head_hash,
    compute_event_hash,
    event_body,
    genesis_hash_hex,
    verify_event_chain,
    verify_event_hash,
)


def _base_event(seq: int = 1, prev_hash: str | None = None) -> dict[str, Any]:
    return {
        "spec_version": "1.0",
        "event_id": f"evt_{seq:04d}",
        "org_id": "org_test",
        "project_id": "prj_test",
        "stream_id": "agent:claims:production",
        "seq": seq,
        "event_type": "decision.recorded",
        "occurred_at": "2026-12-21T10:15:33.123Z",
        "prev_hash": prev_hash or genesis_hash_hex(),
    }


def _build_chain(length: int) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    prev = GENESIS_HASH
    for seq in range(1, length + 1):
        event = _base_event(seq=seq, prev_hash=format_hash(prev))
        digest = compute_event_hash(event, prev)
        event["event_hash"] = format_hash(digest)
        events.append(event)
        prev = digest
    return events


def test_event_hash_matches_documented_formula() -> None:
    event = _base_event()
    canonical_body = (
        b'{"event_id":"evt_0001","event_type":"decision.recorded",'
        b'"occurred_at":"2026-12-21T10:15:33.123Z","org_id":"org_test",'
        b'"prev_hash":"sha256:' + b"0" * 64 + b'",'
        b'"project_id":"prj_test","seq":1,"spec_version":"1.0",'
        b'"stream_id":"agent:claims:production"}'
    )
    expected = hashlib.sha256(b"vl:event:v1\n" + b"\x00" * 32 + canonical_body).digest()
    assert compute_event_hash(event, GENESIS_HASH) == expected
    assert EVENT_HASH_DOMAIN == b"vl:event:v1\n"


def test_compute_event_hash_ignores_existing_event_hash() -> None:
    event = _base_event()
    with_hash = {**event, "event_hash": "sha256:" + "f" * 64}
    assert compute_event_hash(event, GENESIS_HASH) == compute_event_hash(with_hash, GENESIS_HASH)
    assert "event_hash" not in event_body(with_hash)


def test_compute_event_hash_rejects_bad_prev_hash() -> None:
    with pytest.raises(ValueError):
        compute_event_hash(_base_event(), b"\x00" * 31)


def test_verify_event_hash_accepts_valid_and_rejects_tampering() -> None:
    event = _build_chain(1)[0]
    assert verify_event_hash(event) is True

    tampered = {**event, "event_type": "decision.erased"}
    assert verify_event_hash(tampered) is False

    assert verify_event_hash({**event, "prev_hash": "sha256:" + "1" * 64}) is False
    assert verify_event_hash({k: v for k, v in event.items() if k != "event_hash"}) is False
    assert verify_event_hash({k: v for k, v in event.items() if k != "prev_hash"}) is False
    assert verify_event_hash({**event, "event_hash": "not-a-hash"}) is False


def test_valid_chain_passes() -> None:
    events = _build_chain(5)
    assert verify_event_chain(events) == []
    assert chain_head_hash(events) == parse_hash(events[-1]["event_hash"])


def test_chain_slice_verification_with_expected_prev_hash() -> None:
    events = _build_chain(5)
    slice_events = events[2:]
    prev = parse_hash(events[1]["event_hash"])
    assert verify_event_chain(slice_events, expected_prev_hash=prev, expected_start_seq=3) == []


def test_empty_chain_is_valid_and_head_is_genesis() -> None:
    assert verify_event_chain([]) == []
    assert chain_head_hash([]) == GENESIS_HASH


def test_chain_detects_field_tampering() -> None:
    events = _build_chain(3)
    events[1]["event_type"] = "tampered"
    errors = verify_event_chain(events)
    assert any("event_hash mismatch" in e for e in errors)
    assert any("prev_hash does not match" in e for e in errors)


def test_chain_detects_prev_hash_tampering() -> None:
    events = _build_chain(3)
    events[1]["prev_hash"] = format_hash(b"\x01" * 32)
    errors = verify_event_chain(events)
    assert any("seq 2: prev_hash does not match previous event hash" in e for e in errors)


def test_chain_detects_declared_event_hash_tampering() -> None:
    events = _build_chain(2)
    events[0]["event_hash"] = format_hash(b"\x02" * 32)
    errors = verify_event_chain(events)
    assert any("seq 1: event_hash mismatch" in e for e in errors)


def test_chain_detects_seq_gap_and_non_integer_seq() -> None:
    events = _build_chain(3)
    del events[1]
    errors = verify_event_chain(events)
    assert any("expected seq 2, got 3" in e for e in errors)

    events = _build_chain(1)
    events = _build_chain(1)
    events[0]["seq"] = True
    assert any("expected seq 1" in e for e in verify_event_chain(events))


def test_chain_reports_invalid_hashes_and_unhashable_events() -> None:
    events = _build_chain(2)
    events[0]["prev_hash"] = "garbage"
    events[1]["event_hash"] = "garbage"
    errors = verify_event_chain(events)
    assert any("invalid prev_hash" in e for e in errors)
    assert any("invalid event_hash" in e for e in errors)

    bad = _base_event(seq=1)
    bad["payload"] = float("nan")
    bad["event_hash"] = genesis_hash_hex()
    errors = verify_event_chain([bad])
    assert any("cannot hash event" in e for e in errors)


def test_verify_event_chain_rejects_bad_expected_prev_hash_length() -> None:
    with pytest.raises(ValueError):
        verify_event_chain([], expected_prev_hash=b"\x00" * 10)
