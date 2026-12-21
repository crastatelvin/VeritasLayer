"""RFC 6962 / RFC 9162 binary Merkle tree, inclusion proofs and consistency proofs.

Leaves are event hashes (32 bytes). The tree hashes them as::

    leaf_hash(event_hash) = SHA-256(0x00 || event_hash)
    node_hash(left, right) = SHA-256(0x01 || left || right)

with the subtree split at the largest power of two strictly less than the number
of leaves. An empty tree has root SHA-256(b"").
"""

from __future__ import annotations

from collections.abc import Sequence

from .canonical import sha256_bytes

EMPTY_ROOT = sha256_bytes(b"")
_HASH_SIZE = 32


def _check_hash(value: bytes, name: str = "hash") -> None:
    if not isinstance(value, (bytes, bytearray)) or len(value) != _HASH_SIZE:
        raise ValueError(f"{name} must be 32 bytes")


def leaf_hash(event_hash: bytes) -> bytes:
    _check_hash(event_hash, "event_hash")
    return sha256_bytes(b"\x00" + bytes(event_hash))


def node_hash(left: bytes, right: bytes) -> bytes:
    _check_hash(left, "left")
    _check_hash(right, "right")
    return sha256_bytes(b"\x01" + bytes(left) + bytes(right))


def largest_power_of_two_less_than(n: int) -> int:
    """Return the largest power of two strictly less than ``n`` (requires n >= 2)."""
    if n < 2:
        raise ValueError("n must be at least 2")
    return 1 << ((n - 1).bit_length() - 1)


class MerkleTree:
    """Immutable Merkle tree over a sequence of 32-byte event hashes."""

    def __init__(self, event_hashes: Sequence[bytes]) -> None:
        for i, event_hash in enumerate(event_hashes):
            _check_hash(event_hash, f"event_hashes[{i}]")
        self._event_hashes = tuple(bytes(h) for h in event_hashes)
        self._leaves = tuple(leaf_hash(h) for h in self._event_hashes)

    @property
    def size(self) -> int:
        return len(self._event_hashes)

    @property
    def event_hashes(self) -> tuple[bytes, ...]:
        return self._event_hashes

    @property
    def root(self) -> bytes:
        return self._mth(0, self.size)

    def _mth(self, start: int, end: int) -> bytes:
        n = end - start
        if n == 0:
            return EMPTY_ROOT
        if n == 1:
            return self._leaves[start]
        k = largest_power_of_two_less_than(n)
        return node_hash(self._mth(start, start + k), self._mth(start + k, end))

    def inclusion_proof(self, index: int) -> list[bytes]:
        """Return the RFC 9162 inclusion path (bottom-up sibling hashes) for leaf ``index``."""
        if index < 0 or index >= self.size:
            raise IndexError("leaf index out of range")
        return self._path(index, 0, self.size)

    def _path(self, index: int, start: int, end: int) -> list[bytes]:
        n = end - start
        if n == 1:
            return []
        k = largest_power_of_two_less_than(n)
        if index < k:
            return [*self._path(index, start, start + k), self._mth(start + k, end)]
        return [*self._path(index - k, start + k, end), self._mth(start, start + k)]

    def consistency_proof(self, first_size: int) -> list[bytes]:
        """Return the RFC 9162 consistency proof from tree size ``first_size`` to this tree."""
        if first_size < 0 or first_size > self.size:
            raise ValueError("first_size must be between 0 and the tree size")
        if first_size == 0 or first_size == self.size:
            return []
        return self._subproof(first_size, 0, self.size, complete=True)

    def _subproof(self, m: int, start: int, end: int, *, complete: bool) -> list[bytes]:
        n = end - start
        if m == n:
            return [] if complete else [self._mth(start, end)]
        k = largest_power_of_two_less_than(n)
        if m <= k:
            return [
                *self._subproof(m, start, start + k, complete=complete),
                self._mth(start + k, end),
            ]
        return [
            *self._subproof(m - k, start + k, end, complete=False),
            self._mth(start, start + k),
        ]


def merkle_root(event_hashes: Sequence[bytes]) -> bytes:
    return MerkleTree(event_hashes).root


def inclusion_proof(event_hashes: Sequence[bytes], index: int) -> list[bytes]:
    return MerkleTree(event_hashes).inclusion_proof(index)


def consistency_proof(event_hashes: Sequence[bytes], first_size: int) -> list[bytes]:
    return MerkleTree(event_hashes).consistency_proof(first_size)


def verify_inclusion_proof(
    event_hash: bytes,
    index: int,
    tree_size: int,
    proof: Sequence[bytes],
    root: bytes,
) -> bool:
    """Verify an RFC 9162 inclusion proof for ``event_hash`` at ``index`` in ``tree_size``."""
    try:
        _check_hash(event_hash, "event_hash")
        _check_hash(root, "root")
        for i, node in enumerate(proof):
            _check_hash(node, f"proof[{i}]")
    except ValueError:
        return False
    if tree_size <= 0 or index < 0 or index >= tree_size:
        return False

    fn = index
    sn = tree_size - 1
    result = leaf_hash(event_hash)
    for node in proof:
        if sn == 0:
            return False
        if (fn & 1) or fn == sn:
            result = node_hash(node, result)
            if not (fn & 1):
                while fn and not (fn & 1):
                    fn >>= 1
                    sn >>= 1
        else:
            result = node_hash(result, node)
        fn >>= 1
        sn >>= 1
    return sn == 0 and result == bytes(root)


def verify_consistency_proof(
    first_size: int,
    second_size: int,
    first_root: bytes,
    second_root: bytes,
    proof: Sequence[bytes],
) -> bool:
    """Verify an RFC 9162 consistency proof between two tree sizes and roots."""
    try:
        _check_hash(first_root, "first_root")
        _check_hash(second_root, "second_root")
        for i, node in enumerate(proof):
            _check_hash(node, f"proof[{i}]")
    except ValueError:
        return False
    if first_size < 0 or second_size < first_size:
        return False
    if first_size == 0:
        return len(proof) == 0 and bytes(first_root) == EMPTY_ROOT
    if first_size == second_size:
        return len(proof) == 0 and bytes(first_root) == bytes(second_root)
    if not proof:
        return False

    nodes = [bytes(node) for node in proof]
    if first_size & (first_size - 1) == 0:
        nodes.insert(0, bytes(first_root))
    fn = first_size - 1
    sn = second_size - 1
    while fn & 1:
        fn >>= 1
        sn >>= 1
    fr = nodes[0]
    sr = nodes[0]
    for node in nodes[1:]:
        if sn == 0:
            return False
        if (fn & 1) or fn == sn:
            fr = node_hash(node, fr)
            sr = node_hash(node, sr)
            if not (fn & 1):
                while fn and not (fn & 1):
                    fn >>= 1
                    sn >>= 1
        else:
            sr = node_hash(sr, node)
        fn >>= 1
        sn >>= 1
    return sn == 0 and fr == bytes(first_root) and sr == bytes(second_root)
