# 0017 — Checkpoint Merkle tree heads are cumulative stream prefixes

- **Status:** Accepted
- **Date:** 2026-12-21
- **Deciders:** Crasta Telvin (operator), SubQ Savant 1.4 coding agent

## Context

DESIGN §5.5 originally described each checkpoint's Merkle tree as covering only the range `(from_seq..to_seq]`, while also promising RFC 9162 consistency proofs between checkpoint roots. The two are incompatible: an RFC 9162 consistency proof requires the later tree to contain every leaf of the earlier tree as a prefix, which a range-only tree does not (the second checkpoint's leaves start after the first's). Implemented as specified, the proof endpoint could only ever verify when comparing a checkpoint with itself.

## Decision

A checkpoint's `merkle_root` is the RFC 6962 Merkle tree head over **all** event hashes `1..to_seq` of the stream. `from_seq` and `event_count` remain range metadata: how many events were added since the previous checkpoint. Inclusion proofs use `index = seq - 1` and `tree_size = to_seq`; consistency proofs are standard RFC 9162 proofs between two `to_seq` tree sizes. The signed checkpoint still commits to `from_seq`, `to_seq` and `event_count`, so the chain link remains verifiable.

## Alternatives considered

- **Range roots only, drop consistency proofs:** cheapest to compute, but silently drops a promised capability and leaves the proof endpoint meaningless between non-genesis checkpoints.
- **Persist the Merkle frontier for incremental roots:** the correct scale optimization, but it needs a tree-state table and the scale threshold has not been measured yet (M4.8/M6.3). Rebuilding the prefix per checkpoint is acceptable at v2.0 volumes and does not change the on-disk format.

## Consequences

- Standard, well-understood proof semantics; the verifier already implements RFC 9162 inclusion/consistency algorithms.
- Checkpoint computation cost grows with `to_seq` until the frontier optimization lands. The root format does not change when it does.
- Full-mode bundle verification reconstructs the prefix tree (bundles start at genesis or carry inclusion proofs).
- Tests: verifier Merkle vectors, checkpoint chain and proof integration tests (`apps/api/tests/test_checkpoints.py`, `apps/api/tests/test_query_api.py`).
