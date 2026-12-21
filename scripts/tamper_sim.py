#!/usr/bin/env python3
"""Tamper simulation for the offline verifier.

Builds a valid bundle, applies each known tamper scenario to a copy, and checks
that ``veritas-verify`` detects every one. Exits non-zero if any tamper is NOT
detected (that would mean the verifier has a hole).

Database-level scenarios (SQL update/delete as the app role, trigger drop + edit
as the owner) and fault injection are covered by the automated test suite:

    pytest apps/api/tests/test_ledger_db.py apps/api/tests/test_tamper_suite.py

Usage:
    uv run python scripts/tamper_sim.py [--json] [--keep DIR]
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from veritas_verify.canonical import canonicalize, format_hash, parse_hash, sha256_bytes
from veritas_verify.checkpoints import Ed25519Signer, sign_checkpoint
from veritas_verify.events import GENESIS_HASH, compute_event_hash
from veritas_verify.merkle import MerkleTree
from veritas_verify.verify import VerifyOptions, verify_bundle

ORG = "org_sim"
STREAM = "agent:simulation:production"


def _payload(event_id: str) -> bytes:
    return canonicalize({"event_id": event_id, "note": "synthetic"})


def _events(count: int = 4) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    prev = GENESIS_HASH
    for seq in range(1, count + 1):
        event_id = f"evt_{seq:026d}"
        payload = _payload(event_id)
        envelope: dict[str, Any] = {
            "spec_version": "1.0",
            "event_id": event_id,
            "org_id": ORG,
            "stream_id": STREAM,
            "seq": seq,
            "event_type": "decision.recorded",
            "occurred_at": "2026-12-21T10:00:00.000Z",
            "received_at": "2026-12-21T10:00:01.000Z",
            "prev_hash": format_hash(prev),
            "payload_meta": {
                "plaintext_hash": format_hash(sha256_bytes(payload)),
                "ciphertext_hash": format_hash(sha256_bytes(payload)),
            },
        }
        event_hash = compute_event_hash(envelope, prev)
        envelope["event_hash"] = format_hash(event_hash)
        events.append(envelope)
        prev = event_hash
    return events


def _checkpoint(events: list[dict[str, Any]], signer: Ed25519Signer) -> dict[str, Any]:
    hashes = [parse_hash(event["event_hash"]) for event in events]
    to_seq = len(events)
    return sign_checkpoint(
        {
            "org_id": ORG,
            "stream_id": STREAM,
            "from_seq": 0,
            "to_seq": to_seq,
            "event_count": to_seq,
            "merkle_root": format_hash(MerkleTree(hashes).root),
            "head_event_hash": events[-1]["event_hash"],
            "prev_checkpoint_hash": format_hash(bytes(32)),
            "created_at": "2026-12-21T10:01:00.000Z",
        },
        signer,
    )


def _events_jsonl(events: list[dict[str, Any]]) -> bytes:
    return b"\n".join(canonicalize(event) for event in events) + b"\n"


def build_valid_bundle(root: Path) -> tuple[Path, Ed25519Signer]:
    """Write a valid full bundle under ``root/bundle``."""
    signer = Ed25519Signer.generate("sim-key")
    events = _events()
    files: dict[str, bytes] = {
        "events.jsonl": _events_jsonl(events),
        "checkpoints.jsonl": canonicalize(_checkpoint(events, signer)) + b"\n",
        "keys.json": canonicalize([signer.public_key().to_dict()]),
    }
    for event in events:
        files[f"payloads/{event['event_id']}.ciphertext"] = _payload(event["event_id"])
    manifest = {
        "bundle_version": "1",
        "org_id": ORG,
        "generated_at": "2026-12-21T10:02:00.000Z",
        "tool_version": "2.0.0",
        "mode": "full",
        "streams": [
            {
                "stream_id": STREAM,
                "from_seq": 1,
                "to_seq": len(events),
                "event_count": len(events),
                "checkpoint_to_seq": len(events),
            }
        ],
        "files": {name: format_hash(sha256_bytes(data)) for name, data in files.items()},
        "key_fingerprints_required": [signer.public_key().fingerprint],
    }
    bundle = root / "bundle"
    for name, data in files.items():
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return bundle, signer


# --- Tamper scenarios --------------------------------------------------------


def _manifest(bundle: Path) -> dict[str, Any]:
    return json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))


def _write(bundle: Path, name: str, data: bytes, *, update_manifest: bool = True) -> None:
    target = bundle / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    if update_manifest:
        manifest = _manifest(bundle)
        manifest["files"][name] = format_hash(sha256_bytes(data))
        (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _read_events(bundle: Path) -> list[dict[str, Any]]:
    lines = (bundle / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _mutate_event_edit(bundle: Path) -> None:
    events = _read_events(bundle)
    events[1]["event_type"] = "decision.tampered"
    _write(bundle, "events.jsonl", _events_jsonl(events))


def _mutate_event_reorder(bundle: Path) -> None:
    events = _read_events(bundle)
    events[1], events[2] = events[2], events[1]
    _write(bundle, "events.jsonl", _events_jsonl(events))


def _mutate_event_truncate(bundle: Path) -> None:
    events = _read_events(bundle)[:-1]
    _write(bundle, "events.jsonl", _events_jsonl(events))


def _mutate_checkpoint_forgery(bundle: Path) -> None:
    checkpoint = json.loads((bundle / "checkpoints.jsonl").read_text().splitlines()[0])
    signature = checkpoint["signature"]
    checkpoint["signature"] = ("00" if signature[:2] != "00" else "11") + signature[2:]
    _write(bundle, "checkpoints.jsonl", canonicalize(checkpoint) + b"\n")


def _mutate_key_substitution(bundle: Path) -> None:
    attacker = Ed25519Signer.generate("sim-key")
    _write(bundle, "keys.json", canonicalize([attacker.public_key().to_dict()]))


def _mutate_payload_swap(bundle: Path) -> None:
    events = _read_events(bundle)
    _write(
        bundle,
        f"payloads/{events[0]['event_id']}.ciphertext",
        _payload("evt_some-other-event"),
    )


def _mutate_missing_payload(bundle: Path) -> None:
    events = _read_events(bundle)
    name = f"payloads/{events[0]['event_id']}.ciphertext"
    (bundle / name).unlink()
    manifest = _manifest(bundle)
    del manifest["files"][name]
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _mutate_manifest_digest(bundle: Path) -> None:
    # Deliberately do NOT update the manifest: the digest check must catch it.
    _write(
        bundle, "events.jsonl", _events_jsonl(_read_events(bundle)) + b"\n", update_manifest=False
    )


@dataclass(frozen=True)
class Scenario:
    name: str
    mutate: Callable[[Path], None]
    expectation: str


SCENARIOS = (
    Scenario("event_edit", _mutate_event_edit, "hash/chain mismatch"),
    Scenario("event_reorder", _mutate_event_reorder, "seq/prev_hash mismatch"),
    Scenario("event_truncate", _mutate_event_truncate, "range/root mismatch"),
    Scenario("checkpoint_forgery", _mutate_checkpoint_forgery, "signature failure"),
    Scenario("key_substitution", _mutate_key_substitution, "untrusted key"),
    Scenario("payload_swap", _mutate_payload_swap, "payload hash mismatch"),
    Scenario("missing_tombstone", _mutate_missing_payload, "missing payload without tombstone"),
    Scenario("manifest_digest", _mutate_manifest_digest, "file digest mismatch"),
)


def run_scenarios(root: Path) -> list[dict[str, Any]]:
    """Run every scenario and return the results (detected, first error)."""
    valid, signer = build_valid_bundle(root)
    options = VerifyOptions(trust_fingerprints=frozenset({signer.public_key().fingerprint}))
    baseline = verify_bundle(valid, options)
    if not baseline.ok:  # pragma: no cover - a broken generator is a bug
        raise RuntimeError(f"generated bundle is not valid: {baseline.errors}")

    results: list[dict[str, Any]] = []
    for scenario in SCENARIOS:
        target = root / scenario.name
        shutil.copytree(valid, target)
        scenario.mutate(target)
        report = verify_bundle(target, options)
        results.append(
            {
                "name": scenario.name,
                "detected": not report.ok,
                "expectation": scenario.expectation,
                "first_error": report.errors[0] if report.errors else None,
            }
        )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", dest="as_json", help="machine output")
    parser.add_argument("--keep", type=Path, help="keep generated bundles in this directory")
    args = parser.parse_args(argv)

    if args.keep is not None:
        args.keep.mkdir(parents=True, exist_ok=True)
        results = run_scenarios(args.keep)
    else:
        with tempfile.TemporaryDirectory(prefix="vl-tamper-") as tmp:
            results = run_scenarios(Path(tmp))

    detected = sum(1 for result in results if result["detected"])
    if args.as_json:
        print(
            json.dumps({"results": results, "detected": detected, "total": len(results)}, indent=2)
        )
    else:
        print(f"Tamper simulation: valid bundle tampered in {len(results)} ways\n")
        for result in results:
            status = "detected" if result["detected"] else "MISSED"
            detail = result["first_error"] or "verifier accepted the tampered bundle"
            print(f"  [{status:8}] {result['name']:20} {detail}")
        print(f"\nSummary: {detected}/{len(results)} tamper scenarios detected")

    return 0 if detected == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
