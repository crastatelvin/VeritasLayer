#!/usr/bin/env python
"""Microbenchmarks for the cryptographic and hashing primitives (M4.8).

Run from the repository root:

    uv run python scripts/bench.py [--iterations N] [--json]

Numbers are per-operation latency on this machine; they are not a substitute
for the end-to-end load scenarios in ``scripts/loadtest.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from veritas_api.crypto import decrypt_payload, encrypt_payload  # noqa: E402
from veritas_api.identity.mfa import generate_secret, totp_code, verify_totp  # noqa: E402
from veritas_api.webhooks.security import sign_payload, verify_signature  # noqa: E402
from veritas_verify.canonical import canonicalize  # noqa: E402
from veritas_verify.checkpoints import Ed25519Signer  # noqa: E402
from veritas_verify.checkpoints import verify_signature as verify_ed25519  # noqa: E402
from veritas_verify.events import compute_event_hash  # noqa: E402
from veritas_verify.merkle import MerkleTree, inclusion_proof, verify_inclusion_proof  # noqa: E402

_PAYLOAD = {
    "decision": {
        "decision_type": "claim_denial",
        "outcome": "deny",
        "summary": "Denied claim CLM-8841 after manual review.",
        "attributes": {"amount_usd": 4200, "region": "eu", "policy": "17.4.2"},
    },
    "agent": {"name": "support-agent", "version": "2.3.1"},
}
_KEY = os.urandom(32)
_AAD = b"bench-aad"


def _timings(fn: Callable[[], object], iterations: int) -> dict[str, float]:
    samples: list[float] = []
    for _ in range(iterations):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return {
        "ops_per_s": round(1000 / statistics.fmean(samples), 1) if samples else 0.0,
        "p50_ms": round(statistics.median(samples), 4),
        "p99_ms": round(samples[max(0, int(len(samples) * 0.99) - 1)], 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=500)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    n = args.iterations

    envelope = {
        "spec_version": "1.0",
        "event_id": "evt_bench",
        "org_id": "00000000-0000-0000-0000-000000000001",
        "stream_id": "agent:bench:production",
        "seq": 1,
        "event_type": "decision.recorded",
        "payload": _PAYLOAD,
    }
    prev_hash = b"\x01" * 32
    plaintext = canonicalize(_PAYLOAD)
    sealed = encrypt_payload(plaintext, _KEY, _AAD)
    signer = Ed25519Signer.generate("bench")
    public_key = signer.public_key_bytes()
    message = b"checkpoint-bench"
    signature = signer.sign(message)
    secret = b"whsec_bench_secret"
    timestamp = 1_700_000_000
    header = sign_payload(secret, timestamp=timestamp, body=plaintext)
    mfa_secret = generate_secret()
    mfa_code = totp_code(mfa_secret, 1_000)
    hashes = [os.urandom(32) for _ in range(10_000)]
    tree = MerkleTree(hashes)
    proof = inclusion_proof(hashes, 4242)
    root = tree.root

    results: dict[str, dict[str, float]] = {
        "jcs_canonicalize": _timings(lambda: canonicalize(_PAYLOAD), n),
        "event_hash_sha256": _timings(lambda: compute_event_hash(envelope, prev_hash), n),
        "aes_gcm_encrypt": _timings(lambda: encrypt_payload(plaintext, _KEY, _AAD), n),
        "aes_gcm_decrypt": _timings(lambda: decrypt_payload(sealed, _KEY, _AAD), n),
        "ed25519_sign": _timings(lambda: signer.sign(message), n),
        "ed25519_verify": _timings(
            lambda: verify_ed25519("ed25519", public_key, message, signature), n
        ),
        "merkle_root_10k": _timings(lambda: MerkleTree(hashes).root, max(1, n // 10)),
        "merkle_inclusion_proof": _timings(lambda: tree.inclusion_proof(4242), n),
        "merkle_verify_inclusion": _timings(
            lambda: verify_inclusion_proof(hashes[4242], 4242, len(hashes), proof, root),
            n,
        ),
        "hmac_sign_webhook": _timings(
            lambda: sign_payload(secret, timestamp=timestamp, body=plaintext), n
        ),
        "hmac_verify_webhook": _timings(
            lambda: verify_signature(header, secret, plaintext, now=timestamp), n
        ),
        "totp_generate": _timings(lambda: totp_code(mfa_secret, 1_000), n),
        "totp_verify": _timings(lambda: verify_totp(mfa_secret, mfa_code, window=0), n),
    }
    if args.json:
        print(
            json.dumps(
                {
                    "meta": {"iterations": n, "python": sys.version.split()[0]},
                    "benchmarks": results,
                },
                indent=2,
            )
        )
        return 0
    print(f"VeritasLayer microbenchmarks ({n} iterations, Python {sys.version.split()[0]})")
    print(f"{'benchmark':28} {'ops/s':>12} {'p50 ms':>10} {'p99 ms':>10}")
    for name, values in results.items():
        print(
            f"{name:28} {values['ops_per_s']:>12,.1f} "
            f"{values['p50_ms']:>10.4f} {values['p99_ms']:>10.4f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
