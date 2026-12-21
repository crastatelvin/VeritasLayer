"""Merkle tree, inclusion proof and consistency proof tests."""

from __future__ import annotations

import hashlib

import pytest

from veritas_verify.merkle import (
    EMPTY_ROOT,
    MerkleTree,
    consistency_proof,
    inclusion_proof,
    largest_power_of_two_less_than,
    leaf_hash,
    merkle_root,
    node_hash,
    verify_consistency_proof,
    verify_inclusion_proof,
)


def _h(i: int) -> bytes:
    return hashlib.sha256(f"event-{i}".encode()).digest()


def _hashes(n: int) -> list[bytes]:
    return [_h(i) for i in range(n)]


def test_empty_tree_root_is_sha256_of_empty_input() -> None:
    assert hashlib.sha256(b"").digest() == EMPTY_ROOT
    assert merkle_root([]) == EMPTY_ROOT
    assert MerkleTree([]).size == 0


def test_manual_roots_for_small_trees() -> None:
    h = _hashes(5)
    lh = [hashlib.sha256(b"\x00" + x).digest() for x in h]

    def node(a: bytes, b: bytes) -> bytes:
        return hashlib.sha256(b"\x01" + a + b).digest()

    assert merkle_root(h[:1]) == lh[0]
    assert merkle_root(h[:2]) == node(lh[0], lh[1])
    assert merkle_root(h[:3]) == node(node(lh[0], lh[1]), lh[2])
    assert merkle_root(h[:4]) == node(node(lh[0], lh[1]), node(lh[2], lh[3]))
    assert merkle_root(h[:5]) == node(node(node(lh[0], lh[1]), node(lh[2], lh[3])), lh[4])


def test_leaf_and_node_hash_domain_separation() -> None:
    a, b = _h(0), _h(1)
    assert leaf_hash(a) == hashlib.sha256(b"\x00" + a).digest()
    assert node_hash(a, b) == hashlib.sha256(b"\x01" + a + b).digest()
    assert leaf_hash(a) != node_hash(a, a)
    with pytest.raises(ValueError):
        leaf_hash(b"short")
    with pytest.raises(ValueError):
        node_hash(a, b"short")


def test_largest_power_of_two_less_than() -> None:
    assert largest_power_of_two_less_than(2) == 1
    assert largest_power_of_two_less_than(3) == 2
    assert largest_power_of_two_less_than(4) == 2
    assert largest_power_of_two_less_than(5) == 4
    assert largest_power_of_two_less_than(8) == 4
    assert largest_power_of_two_less_than(9) == 8
    with pytest.raises(ValueError):
        largest_power_of_two_less_than(1)


def test_tree_exposes_size_and_hashes_and_validates_inputs() -> None:
    hashes = _hashes(3)
    tree = MerkleTree(hashes)
    assert tree.size == 3
    assert tree.event_hashes == tuple(hashes)
    with pytest.raises(ValueError):
        MerkleTree([b"short"])


def test_specific_inclusion_proofs() -> None:
    hashes = _hashes(3)
    leaves = [leaf_hash(x) for x in hashes]
    assert inclusion_proof(hashes, 0) == [leaves[1], leaves[2]]
    assert inclusion_proof(hashes, 1) == [leaves[0], leaves[2]]
    assert inclusion_proof(hashes, 2) == [node_hash(leaves[0], leaves[1])]
    assert inclusion_proof(hashes[:1], 0) == []


def test_inclusion_proofs_verify_for_all_sizes_and_indices() -> None:
    for size in range(1, 25):
        hashes = _hashes(size)
        root = merkle_root(hashes)
        tree = MerkleTree(hashes)
        for index in range(size):
            proof = tree.inclusion_proof(index)
            assert verify_inclusion_proof(hashes[index], index, size, proof, root)


def test_inclusion_verification_rejects_tampering() -> None:
    hashes = _hashes(7)
    root = merkle_root(hashes)
    index = 3
    proof = inclusion_proof(hashes, index)

    assert verify_inclusion_proof(hashes[index], index, 7, proof, root)
    assert not verify_inclusion_proof(hashes[index], index, 7, proof[:-1], root)
    assert not verify_inclusion_proof(hashes[index], index, 7, [*proof, hashes[0]], root)
    assert not verify_inclusion_proof(hashes[index], index, 7, proof, format_hash(root))
    assert not verify_inclusion_proof(hashes[index], 2, 7, proof, root)
    assert not verify_inclusion_proof(hashes[index], index, 8, proof, merkle_root(_hashes(8)))
    assert not verify_inclusion_proof(hashes[index], index, 7, proof, b"\x00" * 32)
    assert not verify_inclusion_proof(hashes[index], index, 7, proof, b"short")
    assert not verify_inclusion_proof(hashes[index], 7, 7, proof, root)
    assert not verify_inclusion_proof(hashes[index], -1, 7, proof, root)
    assert not verify_inclusion_proof(hashes[index], index, 0, proof, root)
    assert not verify_inclusion_proof(b"short", index, 7, proof, root)
    assert not verify_inclusion_proof(hashes[index], index, 7, [b"short"], root)

    mutated = list(proof)
    mutated[0] = bytes([mutated[0][0] ^ 1]) + mutated[0][1:]
    assert not verify_inclusion_proof(hashes[index], index, 7, mutated, root)

    # A single-leaf tree has an empty proof; supplying any node must fail.
    single = _hashes(1)
    assert not verify_inclusion_proof(single[0], 0, 1, [hashes[0]], merkle_root(single))


def test_tree_inclusion_proof_index_bounds() -> None:
    tree = MerkleTree(_hashes(3))
    with pytest.raises(IndexError):
        tree.inclusion_proof(3)
    with pytest.raises(IndexError):
        tree.inclusion_proof(-1)


def format_hash(digest: bytes) -> str:
    return "sha256:" + digest.hex()


def test_specific_consistency_proofs() -> None:
    hashes = _hashes(4)
    leaves = [leaf_hash(x) for x in hashes]
    assert consistency_proof(hashes, 2) == [node_hash(leaves[2], leaves[3])]
    assert consistency_proof(hashes, 3) == [leaves[2], leaves[3], node_hash(leaves[0], leaves[1])]
    assert consistency_proof(hashes, 4) == []
    assert consistency_proof(hashes, 0) == []

    three = _hashes(3)
    assert consistency_proof(three, 2) == [leaf_hash(three[2])]


def test_consistency_proofs_verify_for_all_size_pairs() -> None:
    for second in range(1, 25):
        hashes = _hashes(second)
        second_root = merkle_root(hashes)
        tree = MerkleTree(hashes)
        for first in range(0, second + 1):
            first_root = EMPTY_ROOT if first == 0 else merkle_root(hashes[:first])
            proof = tree.consistency_proof(first)
            assert verify_consistency_proof(first, second, first_root, second_root, proof)


def test_consistency_verification_rejects_tampering() -> None:
    hashes = _hashes(9)
    first, second = 5, 9
    first_root = merkle_root(hashes[:first])
    second_root = merkle_root(hashes[:second])
    proof = consistency_proof(hashes, first)
    assert verify_consistency_proof(first, second, first_root, second_root, proof)

    assert not verify_consistency_proof(first, second, first_root, second_root, proof[:-1])
    assert not verify_consistency_proof(first, second, first_root, second_root, [*proof, hashes[0]])
    assert not verify_consistency_proof(first, second, second_root, first_root, proof)
    assert not verify_consistency_proof(first, second, b"\x00" * 32, second_root, proof)
    assert not verify_consistency_proof(first, second, first_root, b"\x00" * 32, proof)
    assert not verify_consistency_proof(second, first, second_root, first_root, proof)
    assert not verify_consistency_proof(first, second, first_root, second_root, [])
    assert not verify_consistency_proof(
        first, second, first_root, second_root, [b"short", *proof[1:]]
    )
    assert not verify_consistency_proof(first, second, b"short", second_root, proof)
    assert not verify_consistency_proof(first, second, first_root, b"short", proof)
    assert not verify_consistency_proof(-1, second, first_root, second_root, proof)

    mutated = list(proof)
    mutated[0] = bytes([mutated[0][0] ^ 1]) + mutated[0][1:]
    assert not verify_consistency_proof(first, second, first_root, second_root, mutated)

    # Equal sizes require an empty proof and equal roots.
    root3 = merkle_root(hashes[:3])
    assert verify_consistency_proof(3, 3, root3, root3, [])
    assert not verify_consistency_proof(3, 3, root3, second_root, [])
    assert not verify_consistency_proof(3, 3, root3, root3, [hashes[0]])

    # Empty first tree requires empty root and empty proof.
    assert verify_consistency_proof(0, 4, EMPTY_ROOT, second_root, [])
    assert not verify_consistency_proof(0, 4, b"\x00" * 32, second_root, [])
    assert not verify_consistency_proof(0, 4, EMPTY_ROOT, second_root, [hashes[0]])

    # Truncated proof for a power-of-two first size must fail cleanly.
    power_hashes = _hashes(5)
    power_proof = consistency_proof(power_hashes, 2)
    power_roots = (merkle_root(power_hashes[:2]), merkle_root(power_hashes))
    assert verify_consistency_proof(2, 5, power_roots[0], power_roots[1], power_proof)
    assert not verify_consistency_proof(2, 5, power_roots[0], power_roots[1], power_proof[:-1])


def test_consistency_proof_size_bounds() -> None:
    tree = MerkleTree(_hashes(3))
    with pytest.raises(ValueError):
        tree.consistency_proof(4)
    with pytest.raises(ValueError):
        tree.consistency_proof(-1)
