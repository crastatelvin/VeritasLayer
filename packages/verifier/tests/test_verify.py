"""End-to-end bundle verification tests (valid, tampered and proof bundles)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from veritas_verify.canonical import canonicalize, format_hash, parse_hash, sha256_bytes
from veritas_verify.checkpoints import Ed25519Signer, sign_checkpoint
from veritas_verify.cli import main
from veritas_verify.events import GENESIS_HASH, compute_event_hash
from veritas_verify.merkle import MerkleTree, inclusion_proof
from veritas_verify.verify import VerifyOptions, verify_bundle

ORG = "org_01TEST"
STREAM = "agent:claims-triage:production"


def _payload(event_id: str) -> bytes:
    return canonicalize({"event_id": event_id, "note": "synthetic payload"})


def _events(count: int = 4, *, tombstone_seq: int | None = None) -> list[dict]:
    events: list[dict] = []
    prev = GENESIS_HASH
    for seq in range(1, count + 1):
        event_id = f"evt_{seq:026d}"
        payload = _payload(event_id)
        envelope = {
            "spec_version": "1.0",
            "event_id": event_id,
            "org_id": ORG,
            "stream_id": STREAM,
            "seq": seq,
            "event_type": "data.erased" if seq == tombstone_seq else "decision.recorded",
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


def _checkpoint(
    events: list[dict],
    signer: Ed25519Signer,
    *,
    from_seq: int = 0,
    prev_checkpoint_hash: bytes | None = None,
) -> dict:
    hashes = [parse_hash(event["event_hash"]) for event in events]
    to_seq = events[-1]["seq"]
    return sign_checkpoint(
        {
            "org_id": ORG,
            "stream_id": STREAM,
            "from_seq": from_seq,
            "to_seq": to_seq,
            "event_count": to_seq - from_seq,
            "merkle_root": format_hash(MerkleTree(hashes).root),
            "head_event_hash": events[-1]["event_hash"],
            "prev_checkpoint_hash": format_hash(prev_checkpoint_hash or bytes(32)),
            "created_at": "2026-12-21T10:01:00.000Z",
        },
        signer,
    )


def _proofs(events: list[dict], checkpoint: dict) -> list[dict]:
    hashes = [parse_hash(event["event_hash"]) for event in events]
    index = 2
    path = inclusion_proof(hashes, index)
    return [
        {
            "event_id": events[index]["event_id"],
            "event_hash": events[index]["event_hash"],
            "index": index,
            "tree_size": len(hashes),
            "audit_path": [format_hash(node) for node in path],
            "checkpoint_hash": checkpoint["checkpoint_hash"],
        }
    ]


def build_bundle(
    tmp_path: Path,
    *,
    mode: str = "full",
    events: list[dict] | None = None,
    checkpoints: list[dict] | None = None,
    proofs: list[dict] | None = None,
    anchors: list[dict] | None = None,
    payloads: bool = True,
    skip_payload_for: set[str] | None = None,
    signer: Ed25519Signer | None = None,
) -> tuple[Path, Ed25519Signer]:
    signer = signer or Ed25519Signer.generate("key_1")
    events = events if events is not None else _events()
    checkpoints = checkpoints if checkpoints is not None else [_checkpoint(events, signer)]
    files: dict[str, bytes] = {
        "events.jsonl": b"\n".join(canonicalize(event) for event in events) + b"\n",
        "checkpoints.jsonl": b"\n".join(canonicalize(cp) for cp in checkpoints) + b"\n",
        "keys.json": canonicalize([signer.public_key().to_dict()]),
    }
    if mode == "proof":
        proofs = proofs if proofs is not None else _proofs(events, checkpoints[-1])
        files["proofs.jsonl"] = b"\n".join(canonicalize(proof) for proof in proofs) + b"\n"
    if anchors is not None:
        files["anchors.json"] = canonicalize(anchors)
    if payloads:
        skipped = skip_payload_for or set()
        for event in events:
            if event["event_id"] in skipped:
                continue
            files[f"payloads/{event['event_id']}.ciphertext"] = _payload(event["event_id"])

    manifest = {
        "bundle_version": "1",
        "org_id": ORG,
        "generated_at": "2026-12-21T10:02:00.000Z",
        "tool_version": "2.0.0",
        "mode": mode,
        "streams": [
            {
                "stream_id": STREAM,
                "from_seq": 1,
                "to_seq": len(events),
                "event_count": len(events),
                "checkpoint_to_seq": checkpoints[-1]["to_seq"],
            }
        ],
        "files": {name: format_hash(sha256_bytes(data)) for name, data in files.items()},
        "key_fingerprints_required": [signer.public_key().fingerprint],
    }

    bundle = tmp_path / "bundle"
    for name, data in files.items():
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (bundle / "README.txt").write_text("synthetic test bundle\n", encoding="utf-8")
    return bundle, signer


def _trust(signer: Ed25519Signer) -> VerifyOptions:
    return VerifyOptions(trust_fingerprints=frozenset({signer.public_key().fingerprint}))


def _rewrite(bundle: Path, name: str, data: bytes, *, update_manifest: bool = True) -> None:
    (bundle / name).parent.mkdir(parents=True, exist_ok=True)
    (bundle / name).write_bytes(data)
    if not update_manifest:
        return
    manifest = json.loads((bundle / "manifest.json").read_text())
    manifest["files"][name] = format_hash(sha256_bytes(data))
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_valid_full_bundle(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    report = verify_bundle(bundle, _trust(signer))
    assert report.ok, report.errors
    assert (report.events, report.checkpoints, report.payloads) == (4, 1, 4)
    assert report.proofs == 0


def test_unpinned_bundle_needs_allow_unpinned(tmp_path: Path) -> None:
    bundle, _signer = build_bundle(tmp_path)
    report = verify_bundle(bundle)
    assert not report.ok
    assert any("no trust anchors" in error for error in report.errors)
    assert any("no trust anchors" in warning for warning in report.warnings)

    allowed = verify_bundle(bundle, VerifyOptions(allow_unpinned=True))
    assert allowed.ok, allowed.errors


def test_wrong_trust_fingerprint_fails(tmp_path: Path) -> None:
    bundle, _signer = build_bundle(tmp_path)
    stranger = Ed25519Signer.generate("key_1")
    report = verify_bundle(bundle, _trust(stranger))
    assert not report.ok
    assert any("not trusted" in error for error in report.errors)


def test_manifest_digest_mismatch(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = (bundle / "events.jsonl").read_bytes()
    (bundle / "events.jsonl").write_bytes(events + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("digest mismatch for events.jsonl" in error for error in report.errors)


def test_tampered_event_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[1]["event_type"] = "tampered"
    _rewrite(
        bundle,
        "events.jsonl",
        b"\n".join(canonicalize(event) for event in events) + b"\n",
    )
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("event_hash mismatch" in error or "prev_hash" in error for error in report.errors)


def test_reordered_events_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[1], events[2] = events[2], events[1]
    _rewrite(
        bundle,
        "events.jsonl",
        b"\n".join(canonicalize(event) for event in events) + b"\n",
    )
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("expected seq" in error or "prev_hash" in error for error in report.errors)


def test_truncated_bundle_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()[:-1]
    _rewrite(
        bundle,
        "events.jsonl",
        b"\n".join(canonicalize(event) for event in events) + b"\n",
    )
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("does not match events" in error for error in report.errors)
    assert any("cannot rebuild prefix" in error for error in report.errors)


def test_payload_swap_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    event = _events()[0]
    _rewrite(bundle, f"payloads/{event['event_id']}.ciphertext", _payload("evt_something-else"))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("ciphertext hash mismatch" in error for error in report.errors)


def test_forged_checkpoint_signature_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    checkpoint = _checkpoint(_events(), signer)
    signature = checkpoint["signature"]
    checkpoint["signature"] = ("00" if signature[:2] != "00" else "11") + signature[2:]
    # Recompute the declared checkpoint hash is unnecessary: the signature is checked
    # against the checkpoint hash, and a bad signature must fail.
    _rewrite(bundle, "checkpoints.jsonl", canonicalize(checkpoint) + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("signature verification failed" in error for error in report.errors)


def test_key_substitution_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    attacker = Ed25519Signer.generate("key_1")
    _rewrite(bundle, "keys.json", canonicalize([attacker.public_key().to_dict()]))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any(
        "not trusted" in error or "signature verification failed" in error
        for error in report.errors
    )


def test_broken_checkpoint_chain_detected(tmp_path: Path) -> None:
    events = _events()
    signer = Ed25519Signer.generate("key_1")
    first = _checkpoint(events[:2], signer)
    second = _checkpoint(events, signer, from_seq=2, prev_checkpoint_hash=b"\x11" * 32)
    bundle, _ = build_bundle(tmp_path, events=events, checkpoints=[first, second], signer=signer)
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("prev_checkpoint_hash does not match" in error for error in report.errors)


def test_missing_payload_requires_tombstone(tmp_path: Path) -> None:
    events = _events(count=5, tombstone_seq=5)
    bundle, signer = build_bundle(
        tmp_path, events=events, skip_payload_for={"evt_00000000000000000000000002"}
    )
    report = verify_bundle(bundle, _trust(signer))
    assert report.ok, report.errors
    assert report.tombstones == ["evt_00000000000000000000000002"]

    plain = _events()
    uncovered, signer2 = build_bundle(
        tmp_path / "uncovered", events=plain, skip_payload_for={"evt_00000000000000000000000002"}
    )
    report = verify_bundle(uncovered, _trust(signer2))
    assert not report.ok
    assert any("missing payload" in error for error in report.errors)


def test_proof_bundle_verifies(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    report = verify_bundle(bundle, _trust(signer))
    assert report.ok, report.errors
    assert report.mode == "proof"
    assert report.proofs == 1


def test_tampered_proof_path_detected(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    proofs = _proofs(_events(), _checkpoint(_events(), signer))
    proofs[0]["audit_path"][0] = format_hash(b"\x22" * 32)
    _rewrite(bundle, "proofs.jsonl", canonicalize(proofs[0]) + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("inclusion proof does not verify" in error for error in report.errors)


def test_zip_bundle_verifies(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in bundle.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(bundle))
    report = verify_bundle(archive, _trust(signer))
    assert report.ok, report.errors


def test_zip_with_traversal_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../escape.txt", "x")
    report = verify_bundle(archive, VerifyOptions(allow_unpinned=True))
    assert not report.ok
    assert any("unsafe path" in error for error in report.errors)


def test_anchor_receipts_are_bound_but_unverified(tmp_path: Path) -> None:
    signer = Ed25519Signer.generate("key_1")
    events = _events()
    checkpoint = _checkpoint(events, signer)
    bundle, _ = build_bundle(
        tmp_path,
        events=events,
        signer=signer,
        anchors=[
            {"kind": "rekor", "checkpoint_hash": checkpoint["checkpoint_hash"], "payload": {}}
        ],
    )
    report = verify_bundle(bundle, _trust(signer))
    assert report.ok, report.errors
    assert report.anchors
    assert any("not cryptographically" in warning for warning in report.warnings)

    required = verify_bundle(
        bundle,
        VerifyOptions(
            trust_fingerprints=frozenset({signer.public_key().fingerprint}),
            require_anchors=True,
        ),
    )
    assert not required.ok
    assert any("not implemented" in error for error in required.errors)


def test_anchor_for_unknown_checkpoint_fails(tmp_path: Path) -> None:
    bundle, signer = build_bundle(
        tmp_path,
        anchors=[{"kind": "rekor", "checkpoint_hash": format_hash(b"\x33" * 32), "payload": {}}],
    )
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("unknown checkpoint" in error for error in report.errors)


def test_cli_exit_codes(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    bundle, signer = build_bundle(tmp_path)
    assert main([str(bundle), "--trust", signer.public_key().fingerprint]) == 0
    assert "OK - bundle is valid" in capsys.readouterr().out

    assert main([str(bundle), "--trust", Ed25519Signer.generate("k").public_key().fingerprint]) == 1
    assert "INVALID" in capsys.readouterr().out

    assert main([str(tmp_path / "missing")]) == 2


def test_cli_json_output(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    bundle, signer = build_bundle(tmp_path)
    assert main([str(bundle), "--trust", signer.public_key().fingerprint, "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is True
    assert output["events"] == 4
    assert output["bundle"] == str(bundle)


# --- Malformed and hostile bundles -------------------------------------------------


def _manifest(bundle: Path) -> dict:
    return json.loads((bundle / "manifest.json").read_text())


def _write_manifest(bundle: Path, manifest: dict) -> None:
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _events_jsonl(events: list[dict]) -> bytes:
    return b"\n".join(canonicalize(event) for event in events) + b"\n"


def test_invalid_manifest_json(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    (bundle / "manifest.json").write_text("{not json", encoding="utf-8")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("manifest.json is invalid" in error for error in report.errors)


def test_manifest_missing_required_file(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    manifest = _manifest(bundle)
    del manifest["files"]["proofs.jsonl"]
    _write_manifest(bundle, manifest)
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("does not list required file proofs.jsonl" in error for error in report.errors)


def test_invalid_trust_fingerprint(tmp_path: Path) -> None:
    bundle, _signer = build_bundle(tmp_path)
    report = verify_bundle(bundle, VerifyOptions(trust_fingerprints=frozenset({"nope"})))
    assert not report.ok
    assert any("invalid trust fingerprint" in error for error in report.errors)


def test_invalid_keys_json(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    _rewrite(bundle, "keys.json", b"{}")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("keys.json is invalid" in error for error in report.errors)


def test_invalid_events_jsonl(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    _rewrite(bundle, "events.jsonl", b"{not json}\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("invalid JSON" in error for error in report.errors)


def test_events_must_be_objects(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    _rewrite(bundle, "events.jsonl", b"[1, 2]\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("expected a JSON object" in error for error in report.errors)


def test_event_without_ids(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[0] = {"seq": 1}
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("event without event_id/stream_id" in error for error in report.errors)


def test_duplicate_event_id(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[1]["event_id"] = events[0]["event_id"]
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("duplicate event_id" in error for error in report.errors)


def test_event_org_mismatch(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[0]["org_id"] = "org_other"
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("belongs to another org" in error for error in report.errors)


def test_stream_not_in_manifest(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    manifest = _manifest(bundle)
    manifest["streams"] = []
    _write_manifest(bundle, manifest)
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("is not listed in the manifest" in error for error in report.errors)


def test_duplicate_seq(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[1]["seq"] = events[0]["seq"]
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("duplicate seq" in error for error in report.errors)


def test_partial_range_warns_first_link_unanchored(tmp_path: Path) -> None:
    events = _events()[1:]
    bundle, signer = build_bundle(tmp_path, events=events)
    report = verify_bundle(bundle, _trust(signer))
    assert any("not anchored to genesis" in warning for warning in report.warnings)


def test_invalid_first_prev_hash(tmp_path: Path) -> None:
    events = _events()[1:]
    events[0]["prev_hash"] = "nonsense"
    bundle, signer = build_bundle(tmp_path, events=events)
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("invalid prev_hash" in error for error in report.errors)


def test_invalid_checkpoints_jsonl(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    _rewrite(bundle, "checkpoints.jsonl", b"[1]\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("checkpoints.jsonl is invalid" in error for error in report.errors)


def test_checkpoint_without_stream_id(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    _rewrite(bundle, "checkpoints.jsonl", b"{}\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("checkpoint without stream_id" in error for error in report.errors)


def test_malformed_proof(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    _rewrite(bundle, "proofs.jsonl", b"{}\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("proof[0]: malformed" in error for error in report.errors)


def test_proof_unknown_checkpoint(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    proof = _proofs(_events(), _checkpoint(_events(), signer))[0]
    proof["checkpoint_hash"] = format_hash(b"\x44" * 32)
    _rewrite(bundle, "proofs.jsonl", canonicalize(proof) + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("references an unknown checkpoint" in error for error in report.errors)


def test_proof_tree_size_mismatch(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    proof = _proofs(_events(), _checkpoint(_events(), signer))[0]
    proof["tree_size"] = 99
    _rewrite(bundle, "proofs.jsonl", canonicalize(proof) + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("tree_size does not match" in error for error in report.errors)


def test_proof_event_not_included(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    proof = _proofs(_events(), _checkpoint(_events(), signer))[0]
    proof["event_id"] = "evt_missing"
    _rewrite(bundle, "proofs.jsonl", canonicalize(proof) + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("event is not included" in error for error in report.errors)


def test_proof_event_hash_mismatch(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    proof = _proofs(_events(), _checkpoint(_events(), signer))[0]
    proof["event_hash"] = format_hash(b"\x55" * 32)
    _rewrite(bundle, "proofs.jsonl", canonicalize(proof) + b"\n")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("does not match the included event" in error for error in report.errors)


def test_anchors_must_be_a_list(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, anchors=[])
    _rewrite(bundle, "anchors.json", b"{}")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("must contain a JSON array" in error for error in report.errors)


def test_anchor_entry_must_be_an_object(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, anchors=[])
    _rewrite(bundle, "anchors.json", b"[1]")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("expected an object" in error for error in report.errors)


def test_anchor_unknown_kind(tmp_path: Path) -> None:
    signer = Ed25519Signer.generate("key_1")
    events = _events()
    checkpoint = _checkpoint(events, signer)
    bundle, _ = build_bundle(
        tmp_path,
        events=events,
        signer=signer,
        anchors=[{"kind": "tsa", "checkpoint_hash": checkpoint["checkpoint_hash"]}],
    )
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("unknown kind" in error for error in report.errors)


def test_require_anchors_without_anchors(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    report = verify_bundle(
        bundle,
        VerifyOptions(
            trust_fingerprints=frozenset({signer.public_key().fingerprint}),
            require_anchors=True,
        ),
    )
    assert not report.ok
    assert any("no valid external anchor receipts" in error for error in report.errors)


def test_payload_for_unknown_event(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    _rewrite(bundle, "payloads/evt_unknown.ciphertext", b"data")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("payload for unknown event" in error for error in report.errors)


def test_payload_unknown_suffix(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    event_id = _events()[0]["event_id"]
    _rewrite(bundle, f"payloads/{event_id}.bak", b"data")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("unknown payload file suffix" in error for error in report.errors)


def test_plaintext_payload_verifies_and_tamper_fails(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    event_id = _events()[0]["event_id"]
    plaintext = json.dumps({"event_id": event_id, "note": "synthetic payload"}).encode()
    _rewrite(bundle, f"payloads/{event_id}.plaintext.json", plaintext)
    report = verify_bundle(bundle, _trust(signer))
    assert report.ok, report.errors
    assert report.payloads == 5

    _rewrite(
        bundle,
        f"payloads/{event_id}.plaintext.json",
        json.dumps({"event_id": event_id, "note": "other"}).encode(),
    )
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("plaintext hash mismatch" in error for error in report.errors)


def test_invalid_plaintext_payload(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    event_id = _events()[0]["event_id"]
    _rewrite(bundle, f"payloads/{event_id}.plaintext.json", b"not json")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("plaintext payload is invalid" in error for error in report.errors)


def test_zip_size_limit(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import veritas_verify.verify as verify_module

    bundle, signer = build_bundle(tmp_path)
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in bundle.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(bundle))
    monkeypatch.setattr(verify_module, "_MAX_BUNDLE_UNCOMPRESSED_BYTES", 1)
    report = verify_bundle(archive, _trust(signer))
    assert not report.ok
    assert any("uncompressed size limit" in error for error in report.errors)


def test_cli_trust_file_and_io_errors(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    bundle, signer = build_bundle(tmp_path)
    trust_file = tmp_path / "trust.txt"
    trust_file.write_text(f"# pinned\n{signer.public_key().fingerprint}\n", encoding="utf-8")
    assert main([str(bundle), "--trust-file", str(trust_file)]) == 0
    capsys.readouterr()

    assert main([str(bundle), "--trust-file", str(tmp_path / "missing.txt")]) == 2

    not_a_bundle = tmp_path / "plain.txt"
    not_a_bundle.write_text("x", encoding="utf-8")
    assert main([str(not_a_bundle)]) == 2


def test_anchors_invalid_json(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, anchors=[])
    _rewrite(bundle, "anchors.json", b"{not json")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("anchors.json: invalid JSON" in error for error in report.errors)


def test_events_file_missing_in_full_mode(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    manifest = _manifest(bundle)
    del manifest["files"]["events.jsonl"]
    _write_manifest(bundle, manifest)
    (bundle / "events.jsonl").unlink()
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("events.jsonl is missing" in error for error in report.errors)


def test_first_event_without_integer_seq(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    events[0]["seq"] = "one"
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("non-integer seq" in error for error in report.errors)


def test_proofs_file_missing_in_proof_mode(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    manifest = _manifest(bundle)
    del manifest["files"]["proofs.jsonl"]
    _write_manifest(bundle, manifest)
    (bundle / "proofs.jsonl").unlink()
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("proofs.jsonl is missing" in error for error in report.errors)


def test_payload_without_payload_meta(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    del events[0]["payload_meta"]
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("without payload_meta" in error for error in report.errors)


def test_no_payloads_warns(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, payloads=False)
    report = verify_bundle(bundle, _trust(signer))
    assert any("no payloads" in warning for warning in report.warnings)


def test_cli_prints_optional_sections(capsys) -> None:  # type: ignore[no-untyped-def]
    from veritas_verify.cli import _print_human
    from veritas_verify.verify import VerificationReport

    report = VerificationReport(
        ok=True,
        mode="full",
        org_id="org_1",
        streams=1,
        events=2,
        checkpoints=1,
        proofs=1,
        payloads=1,
        tombstones=["evt_1"],
        anchors=["rekor:sha256:aa"],
        warnings=["example warning"],
    )
    _print_human(report, Path("bundle"))
    output = capsys.readouterr().out
    assert "tombstones" in output
    assert "anchors" in output
    assert "warning: example warning" in output
    assert "OK - bundle is valid" in output


def test_proof_bundle_without_events_file(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path, mode="proof")
    manifest = _manifest(bundle)
    del manifest["files"]["events.jsonl"]
    _write_manifest(bundle, manifest)
    (bundle / "events.jsonl").unlink()
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("event is not included" in error for error in report.errors)


def test_payload_digest_mismatch_is_double_checked(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    event_id = _events()[0]["event_id"]
    # Change the file without updating the manifest: both the manifest check and the
    # payload-specific check must report it.
    (bundle / f"payloads/{event_id}.ciphertext").write_bytes(b"different")
    report = verify_bundle(bundle, _trust(signer))
    assert not report.ok
    assert any("digest mismatch for payloads/" in error for error in report.errors)
    assert any("payload file digest mismatch" in error for error in report.errors)


def test_event_without_payload_meta_is_not_counted_as_missing_payload(tmp_path: Path) -> None:
    bundle, signer = build_bundle(tmp_path)
    events = _events()
    event_id = events[0]["event_id"]
    del events[0]["payload_meta"]
    _rewrite(bundle, "events.jsonl", _events_jsonl(events))
    manifest = _manifest(bundle)
    del manifest["files"][f"payloads/{event_id}.ciphertext"]
    _write_manifest(bundle, manifest)
    (bundle / f"payloads/{event_id}.ciphertext").unlink()
    report = verify_bundle(bundle, _trust(signer))
    assert not any(f"missing payload for event {event_id}" in error for error in report.errors)


def test_tombstone_event_payload_is_optional(tmp_path: Path) -> None:
    events = _events(count=5, tombstone_seq=5)
    tombstone_id = events[-1]["event_id"]
    bundle, signer = build_bundle(tmp_path, events=events, skip_payload_for={tombstone_id})
    report = verify_bundle(bundle, _trust(signer))
    assert report.ok, report.errors
    assert not any(f"missing payload for event {tombstone_id}" in error for error in report.errors)
