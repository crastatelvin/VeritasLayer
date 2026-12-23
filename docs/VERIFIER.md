# Offline verifier guide

`veritas-verify` checks a VeritasLayer bundle with **no network access** and no
server dependency. It is the reason the ledger is verifiable: an auditor can
take a ZIP, a pinned key fingerprint and a laptop and decide for themselves.

## Install

```bash
pip install veritas-verify          # or: uv add veritas-verify
veritas-verify --help
```

The library (`veritas_verify`) is the same code the API uses to self-verify an
export before marking it ready.

## Verify a bundle

```bash
veritas-verify bundle.zip --trust sha256:<fingerprint>
```

- `--trust` is repeatable and takes the signing-key fingerprints from
  **Integrity → Trust anchors** (also listed in `manifest.json` /
  `keys.json` inside the bundle).
- `--trust-file path` reads one fingerprint per line (`#` comments allowed).
- Without a pinned key the verifier only checks self-consistency, prints a
  warning and exits non-zero unless `--allow-unpinned` is given. Do not use
  that for audit conclusions.
- `--json` prints machine-readable output.
- `--require-anchors` demands RFC 3161/Rekor receipts (anchoring is optional).

Exit codes: `0` valid, `1` invalid, `2` usage or IO error.

## What the verifier checks

1. The manifest schema and the SHA-256 of every file listed in it.
2. Key fingerprints are in your trust set, and keys are valid for the
   checkpoint timestamps.
3. Every event's `event_hash` recomputes from its canonical JSON and the
   `prev_hash`/`seq` chain is contiguous.
4. Every checkpoint signature, the checkpoint chain, stream ranges and the
   Merkle root over the stream prefix (full bundles) or the inclusion proofs
   (proof bundles).
5. Payload files, when included: ciphertext matches `ciphertext_hash`, plaintext
   matches `plaintext_hash`.
6. Tombstones (`data.erased`, `retention.expired`) are reported as expected
   erasures, not errors; a missing payload is a failure unless a tombstone
   covers it.

## What it proves - and what it does not

It proves the recorded events existed in that exact form, were not altered,
reordered, removed or truncated since the signed checkpoint, and that included
payloads match their committed hashes.

It does not prove that the agent actually did what the payload says, that an LLM
explanation is true, or that a human attestation was wise. Those limits are
documented in [`SECURITY`](./SECURITY_WHITEPAPER.md) and DESIGN §5.9.

## Bundle layout

```
bundle/
  manifest.json     # version, org, mode (full|proof), streams, file hashes, key fingerprints
  events.jsonl      # canonical event envelopes in seq order
  checkpoints.jsonl # signed checkpoints, contiguous chain
  keys.json         # public signing keys with fingerprints
  proofs.jsonl      # inclusion proofs (proof bundles)
  anchors.json      # optional RFC 3161 / Rekor receipts
  payloads/         # optional ciphertext or decrypted plaintext payloads
  README.txt        # exact command and what it proves
```

Audit packets add `report.html` and `summary.json` next to the bundle files;
they are not covered by the manifest and do not affect verification.

## Common failures

| Message | Meaning |
|---|---|
| `required signing key is not trusted` | Pass the fingerprint from the trust anchor with `--trust`. |
| `event_hash mismatch` | The event was altered; treat as an integrity incident. |
| `prev_hash does not match` | Chain splice/reorder/truncation. |
| `checkpoint signature is invalid` | Wrong key or forged checkpoint. |
| `payload ... missing` | No tombstone covers the event and the payload file is absent. |
| `manifest digest mismatch` | A file was modified or truncated after export. |

## Library use

```python
from veritas_verify.verify import VerifyOptions, verify_bundle

report = verify_bundle("bundle.zip", VerifyOptions(trust_fingerprints=frozenset({"sha256:..."})))
print(report.ok, report.events, report.tombstones, report.errors)
```
