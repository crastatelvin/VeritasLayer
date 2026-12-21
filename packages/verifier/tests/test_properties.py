"""Hypothesis property tests: valid objects pass and any mutation fails."""

from __future__ import annotations

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from veritas_verify.canonical import format_hash, sha256_bytes
from veritas_verify.checkpoints import (
    Ed25519Signer,
    compute_checkpoint_hash,
    sign_checkpoint,
    verify_checkpoint_signature,
)
from veritas_verify.events import (
    GENESIS_HASH,
    compute_event_hash,
    verify_event_chain,
    verify_event_hash,
)
from veritas_verify.merkle import (
    MerkleTree,
    verify_consistency_proof,
    verify_inclusion_proof,
)

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)),
    max_size=20,
)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**31), 2**31) | _TEXT,
    lambda children: st.lists(children, max_size=4) | st.dictionaries(_TEXT, children, max_size=4),
    max_leaves=12,
)
_HASH = st.binary(min_size=32, max_size=32)


@settings(max_examples=80)
@given(
    event_id=_TEXT,
    stream=_TEXT,
    seq=st.integers(min_value=1, max_value=10**6),
    payload=_JSON,
)
def test_arbitrary_event_hashes_verify_and_mutations_fail(
    event_id: str, stream: str, seq: int, payload: Any
) -> None:
    event: dict[str, Any] = {
        "event_id": event_id,
        "stream_id": stream,
        "seq": seq,
        "payload": payload,
        "prev_hash": format_hash(GENESIS_HASH),
    }
    digest = compute_event_hash(event, GENESIS_HASH)
    event["event_hash"] = format_hash(digest)
    assert verify_event_hash(event)

    mutated = {**event, "payload": [payload, "mutation"]}
    assert not verify_event_hash(mutated)
    assert compute_event_hash(mutated, GENESIS_HASH) != digest

    wrong_prev = {**event, "prev_hash": format_hash(sha256_bytes(b"other"))}
    assert not verify_event_hash(wrong_prev)

    assert verify_event_chain([event], expected_start_seq=seq) == []
    assert verify_event_chain([mutated], expected_start_seq=seq) != []


@settings(max_examples=60)
@given(
    hashes=st.lists(_HASH, min_size=1, max_size=40),
    index=st.integers(min_value=0, max_value=39),
    first_fraction=st.integers(min_value=0, max_value=100),
)
def test_merkle_proofs_verify_and_mutations_fail(
    hashes: list[bytes], index: int, first_fraction: int
) -> None:
    tree = MerkleTree(hashes)
    root = tree.root
    leaf_index = index % len(hashes)

    proof = tree.inclusion_proof(leaf_index)
    assert verify_inclusion_proof(hashes[leaf_index], leaf_index, len(hashes), proof, root)
    assert not verify_inclusion_proof(hashes[leaf_index], leaf_index, len(hashes), proof, hashes[0])
    if proof:
        bad = list(proof)
        bad[0] = bytes([bad[0][0] ^ 0x80]) + bad[0][1:]
        assert not verify_inclusion_proof(hashes[leaf_index], leaf_index, len(hashes), bad, root)

    first_size = (first_fraction * len(hashes)) // 100
    first_root = MerkleTree(hashes[:first_size]).root
    consistency = tree.consistency_proof(first_size)
    assert verify_consistency_proof(first_size, len(hashes), first_root, root, consistency)
    if consistency:
        bad_consistency = list(consistency)
        bad_consistency[0] = bytes([bad_consistency[0][0] ^ 0x01]) + bad_consistency[0][1:]
        assert not verify_consistency_proof(
            first_size, len(hashes), first_root, root, bad_consistency
        )


_SIGNER = Ed25519Signer.generate("key_prop")


@settings(max_examples=60)
@given(
    stream=_TEXT,
    from_seq=st.integers(min_value=0, max_value=10**5),
    count=st.integers(min_value=1, max_value=10**3),
    root_seed=st.binary(min_size=1, max_size=32),
    head_seed=st.binary(min_size=1, max_size=32),
)
def test_signed_checkpoint_verifies_and_mutations_fail(
    stream: str, from_seq: int, count: int, root_seed: bytes, head_seed: bytes
) -> None:
    fields = {
        "org_id": "org_prop",
        "stream_id": stream,
        "from_seq": from_seq,
        "to_seq": from_seq + count,
        "event_count": count,
        "merkle_root": format_hash(sha256_bytes(root_seed)),
        "head_event_hash": format_hash(sha256_bytes(head_seed)),
        "prev_checkpoint_hash": format_hash(sha256_bytes(b"prev" + root_seed)),
        "created_at": "2026-12-21T10:00:00.000Z",
    }
    checkpoint = sign_checkpoint(fields, _SIGNER)
    key = _SIGNER.public_key()
    assert verify_checkpoint_signature(checkpoint, key)
    assert checkpoint["checkpoint_hash"] == format_hash(compute_checkpoint_hash(checkpoint))

    mutated = {**checkpoint, "head_event_hash": format_hash(sha256_bytes(b"x" + head_seed))}
    assert not verify_checkpoint_signature(mutated, key)

    sig_bytes = bytearray(bytes.fromhex(checkpoint["signature"]))
    sig_bytes[-1] ^= 0x01
    assert not verify_checkpoint_signature({**checkpoint, "signature": sig_bytes.hex()}, key)
