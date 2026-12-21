"""Checkpoint hashing, signing, key handling and chain verification tests."""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from veritas_verify.canonical import canonicalize, format_hash, parse_hash, sha256_bytes
from veritas_verify.checkpoints import (
    CHECKPOINT_HASH_DOMAIN,
    Ed25519Signer,
    EcdsaP256Signer,
    PublicKey,
    checkpoint_merkle_root,
    checkpoint_signing_bytes,
    compute_checkpoint_hash,
    normalize_fingerprint,
    parse_utc_timestamp,
    sign_checkpoint,
    utc_now_iso,
    verify_checkpoint_chain,
    verify_checkpoint_signature,
    verify_signature,
)
from veritas_verify.events import GENESIS_HASH
from veritas_verify.merkle import merkle_root


@pytest.fixture(scope="module")
def ed_signer() -> Ed25519Signer:
    return Ed25519Signer.generate("key_ed_1")


@pytest.fixture(scope="module")
def ec_signer() -> EcdsaP256Signer:
    return EcdsaP256Signer.generate("key_ec_1")


def _unsigned(
    *,
    from_seq: int = 0,
    to_seq: int = 2,
    prev_checkpoint_hash: str | None = None,
    created_at: str = "2026-12-21T10:00:00.000Z",
    **overrides: Any,
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "org_id": "org_test",
        "stream_id": "agent:claims:production",
        "from_seq": from_seq,
        "to_seq": to_seq,
        "event_count": to_seq - from_seq,
        "merkle_root": format_hash(sha256_bytes(f"root-{to_seq}".encode())),
        "head_event_hash": format_hash(sha256_bytes(f"head-{to_seq}".encode())),
        "prev_checkpoint_hash": prev_checkpoint_hash or format_hash(GENESIS_HASH),
        "created_at": created_at,
    }
    fields.update(overrides)
    return fields


def _checkpoint_chain(signer: Ed25519Signer, count: int = 3) -> list[dict[str, Any]]:
    checkpoints: list[dict[str, Any]] = []
    from_seq = 0
    prev_cp_hash = format_hash(GENESIS_HASH)
    for i in range(1, count + 1):
        to_seq = from_seq + i
        cp = sign_checkpoint(
            _unsigned(
                from_seq=from_seq,
                to_seq=to_seq,
                prev_checkpoint_hash=prev_cp_hash,
                created_at=f"2026-12-21T10:0{i}:00.000Z",
            ),
            signer,
        )
        checkpoints.append(cp)
        from_seq = to_seq
        prev_cp_hash = cp["checkpoint_hash"]
    return checkpoints


def test_checkpoint_hash_matches_documented_formula(ed_signer: Ed25519Signer) -> None:
    unsigned = _unsigned()
    unsigned["signing_key_id"] = ed_signer.key_id
    unsigned["algorithm"] = ed_signer.algorithm
    expected = hashlib.sha256(b"vl:checkpoint:v1\n" + canonicalize(unsigned)).digest()
    assert compute_checkpoint_hash(unsigned) == expected
    assert checkpoint_signing_bytes(unsigned) == b"vl:checkpoint:v1\n" + canonicalize(unsigned)
    assert CHECKPOINT_HASH_DOMAIN == b"vl:checkpoint:v1\n"


def test_ed25519_sign_and_verify(ed_signer: Ed25519Signer) -> None:
    cp = sign_checkpoint(_unsigned(), ed_signer)
    assert cp["signing_key_id"] == "key_ed_1"
    assert cp["algorithm"] == "ed25519"
    assert cp["checkpoint_hash"] == format_hash(compute_checkpoint_hash(cp))
    key = ed_signer.public_key()
    assert verify_checkpoint_signature(cp, key) is True
    assert key.fingerprint == format_hash(sha256_bytes(key.public_key))
    assert len(key.public_key) == 32


def test_ecdsa_p256_sign_and_verify(ec_signer: EcdsaP256Signer) -> None:
    cp = sign_checkpoint(_unsigned(), ec_signer)
    assert cp["algorithm"] == "ecdsa-p256-sha256"
    key = ec_signer.public_key()
    assert len(key.public_key) == 65
    assert verify_checkpoint_signature(cp, key) is True


def test_signer_private_bytes_roundtrip() -> None:
    ed = Ed25519Signer.generate("key_ed_r")
    ed2 = Ed25519Signer.from_private_bytes("key_ed_r", ed.private_bytes())
    assert ed.public_key_bytes() == ed2.public_key_bytes()

    ec_signer = EcdsaP256Signer.generate("key_ec_r")
    ec2 = EcdsaP256Signer.from_private_bytes("key_ec_r", ec_signer.private_bytes())
    assert ec_signer.public_key_bytes() == ec2.public_key_bytes()

    with pytest.raises(ValueError):
        EcdsaP256Signer.from_private_bytes("k", b"\x00" * 31)
    with pytest.raises(ValueError):
        EcdsaP256Signer.from_private_bytes("k", b"\x00" * 32)


def test_public_key_validation() -> None:
    with pytest.raises(ValueError):
        PublicKey.from_bytes("k", "ed25519", b"short")
    with pytest.raises(ValueError):
        PublicKey.from_bytes("k", "unknown", b"\x00" * 32)
    with pytest.raises(ValueError):
        PublicKey.from_bytes("k", "ecdsa-p256-sha256", b"short")
    key = PublicKey.from_bytes("k", "ed25519", b"\x01" * 32)
    assert key.to_dict()["public_key"] == "01" * 32


def test_checkpoint_signature_rejects_tampering(ed_signer: Ed25519Signer) -> None:
    cp = sign_checkpoint(_unsigned(), ed_signer)
    key = ed_signer.public_key()
    assert verify_checkpoint_signature(cp, key)

    for field, value in [
        ("merkle_root", format_hash(sha256_bytes(b"other-root"))),
        ("head_event_hash", format_hash(sha256_bytes(b"other-head"))),
        ("prev_checkpoint_hash", format_hash(sha256_bytes(b"other-prev"))),
        ("from_seq", 1),
        ("to_seq", 3),
        ("event_count", 3),
        ("created_at", "2026-12-21T10:00:01.000Z"),
        ("org_id", "org_other"),
        ("stream_id", "governance"),
    ]:
        tampered = {**cp, field: value}
        assert not verify_checkpoint_signature(tampered, key), field

    bad_sig = bytearray(bytes.fromhex(cp["signature"]))
    bad_sig[0] ^= 1
    assert not verify_checkpoint_signature({**cp, "signature": bad_sig.hex()}, key)
    assert not verify_checkpoint_signature({**cp, "signature": "zz"}, key)
    assert not verify_checkpoint_signature({**cp, "checkpoint_hash": "bad"}, key)
    assert not verify_checkpoint_signature(
        {k: v for k, v in cp.items() if k != "checkpoint_hash"}, key
    )


def test_checkpoint_signature_rejects_wrong_key_identity_or_algorithm(
    ed_signer: Ed25519Signer, ec_signer: EcdsaP256Signer
) -> None:
    cp = sign_checkpoint(_unsigned(), ed_signer)
    other_ed = Ed25519Signer.generate("key_other")
    assert not verify_checkpoint_signature(cp, other_ed.public_key())
    assert not verify_checkpoint_signature(cp, ec_signer.public_key())
    same_id_other_alg = PublicKey.from_bytes(
        "key_ed_1", "ecdsa-p256-sha256", ec_signer.public_key_bytes()
    )
    assert not verify_checkpoint_signature(cp, same_id_other_alg)


def test_verify_signature_rejects_malformed_inputs(ed_signer: Ed25519Signer) -> None:
    message = b"hello"
    sig = ed_signer.sign(message)
    pub = ed_signer.public_key_bytes()
    assert verify_signature("ed25519", pub, message, sig)
    assert not verify_signature("ed25519", pub, b"other", sig)
    assert not verify_signature("ed25519", b"short", message, sig)
    assert not verify_signature("ed25519", pub, message, b"short")
    assert not verify_signature("ecdsa-p256-sha256", b"short", message, sig)
    assert not verify_signature("ecdsa-p256-sha256", pub, message, sig)
    assert not verify_signature("rsa", pub, message, sig)


def test_valid_checkpoint_chain(ed_signer: Ed25519Signer) -> None:
    cps = _checkpoint_chain(ed_signer)
    key = ed_signer.public_key()
    keys = {key.id: key}
    assert verify_checkpoint_chain(cps, keys, trust_fingerprints=[key.fingerprint]) == []
    assert verify_checkpoint_chain(cps, keys, allow_unpinned=True) == []
    bare_fp = key.fingerprint.removeprefix("sha256:")
    assert verify_checkpoint_chain(cps, keys, trust_fingerprints=[bare_fp]) == []
    assert normalize_fingerprint(bare_fp) == key.fingerprint


def test_checkpoint_chain_requires_trust_anchors(ed_signer: Ed25519Signer) -> None:
    cps = _checkpoint_chain(ed_signer)
    keys = {ed_signer.key_id: ed_signer.public_key()}
    assert verify_checkpoint_chain(cps, keys) == [
        "no trust anchors supplied; pass trust_fingerprints or allow_unpinned=True"
    ]
    assert verify_checkpoint_chain(cps, keys, trust_fingerprints=[]) == [
        "no trust anchors supplied; pass trust_fingerprints or allow_unpinned=True"
    ]
    assert verify_checkpoint_chain(cps, keys, trust_fingerprints=["bad"]) == [
        "invalid trust fingerprint: hash must be 64 lowercase hex characters, "
        "optionally prefixed with sha256:"
    ]


def test_checkpoint_chain_rejects_untrusted_key(ed_signer: Ed25519Signer) -> None:
    cps = _checkpoint_chain(ed_signer, count=1)
    key = ed_signer.public_key()
    other = Ed25519Signer.generate("key_other").public_key()
    errors = verify_checkpoint_chain(cps, {key.id: key}, trust_fingerprints=[other.fingerprint])
    assert any("is not trusted" in e for e in errors)


def test_checkpoint_chain_reports_structural_errors(ed_signer: Ed25519Signer) -> None:
    key = ed_signer.public_key()
    keys = {key.id: key}
    trust = [key.fingerprint]

    cp = sign_checkpoint(_unsigned(), ed_signer)
    missing = {k: v for k, v in cp.items() if k != "merkle_root"}
    errors = verify_checkpoint_chain([missing], keys, trust_fingerprints=trust)
    assert any("missing fields merkle_root" in e for e in errors)

    errors = verify_checkpoint_chain(
        [{**cp, "merkle_root": "nope"}], keys, trust_fingerprints=trust
    )
    assert any("invalid hash field" in e for e in errors)

    errors = verify_checkpoint_chain([{**cp, "from_seq": "0"}], keys, trust_fingerprints=trust)
    assert any("must be integers" in e for e in errors)
    errors = verify_checkpoint_chain([{**cp, "to_seq": True}], keys, trust_fingerprints=trust)
    assert any("must be integers" in e for e in errors)

    bad_count = sign_checkpoint(_unsigned(event_count=5), ed_signer)
    errors = verify_checkpoint_chain([bad_count], keys, trust_fingerprints=trust)
    assert any("event_count must equal to_seq - from_seq" in e for e in errors)

    tampered = {**cp, "merkle_root": format_hash(sha256_bytes(b"changed"))}
    errors = verify_checkpoint_chain([tampered], keys, trust_fingerprints=trust)
    assert any("checkpoint_hash mismatch" in e for e in errors)
    assert any("signature verification failed" in e for e in errors)

    bad_time = sign_checkpoint(_unsigned(created_at="2026-12-21 10:00:00"), ed_signer)
    errors = verify_checkpoint_chain([bad_time], keys, trust_fingerprints=trust)
    assert any("invalid created_at" in e for e in errors)

    errors = verify_checkpoint_chain([cp], {}, trust_fingerprints=trust)
    assert any("unknown signing key" in e for e in errors)


def test_checkpoint_chain_rejects_key_algorithm_mismatch(
    ed_signer: Ed25519Signer, ec_signer: EcdsaP256Signer
) -> None:
    cp = sign_checkpoint(_unsigned(), ed_signer)
    wrong_alg_key = PublicKey.from_bytes(
        ed_signer.key_id, "ecdsa-p256-sha256", ec_signer.public_key_bytes()
    )
    errors = verify_checkpoint_chain(
        [cp], {wrong_alg_key.id: wrong_alg_key}, trust_fingerprints=[wrong_alg_key.fingerprint]
    )
    assert any("key algorithm does not match checkpoint algorithm" in e for e in errors)


def test_checkpoint_chain_genesis_rules(ed_signer: Ed25519Signer) -> None:
    key = ed_signer.public_key()
    keys = {key.id: key}
    trust = [key.fingerprint]

    not_from_zero = sign_checkpoint(_unsigned(from_seq=1, to_seq=3), ed_signer)
    errors = verify_checkpoint_chain([not_from_zero], keys, trust_fingerprints=trust)
    assert any("first checkpoint must start at from_seq 0" in e for e in errors)

    bad_prev = sign_checkpoint(
        _unsigned(prev_checkpoint_hash=format_hash(sha256_bytes(b"prev"))), ed_signer
    )
    errors = verify_checkpoint_chain([bad_prev], keys, trust_fingerprints=trust)
    assert any("first checkpoint prev_checkpoint_hash must be zero" in e for e in errors)


def test_checkpoint_chain_detects_gaps_and_broken_links(ed_signer: Ed25519Signer) -> None:
    key = ed_signer.public_key()
    keys = {key.id: key}
    trust = [key.fingerprint]

    first = sign_checkpoint(_unsigned(from_seq=0, to_seq=2), ed_signer)
    gap = sign_checkpoint(
        _unsigned(
            from_seq=3,
            to_seq=5,
            prev_checkpoint_hash=first["checkpoint_hash"],
            created_at="2026-12-21T10:05:00.000Z",
        ),
        ed_signer,
    )
    errors = verify_checkpoint_chain([first, gap], keys, trust_fingerprints=trust)
    assert any("from_seq 3 does not continue previous to_seq 2" in e for e in errors)

    wrong_link = sign_checkpoint(
        _unsigned(
            from_seq=2,
            to_seq=4,
            prev_checkpoint_hash=format_hash(sha256_bytes(b"wrong")),
            created_at="2026-12-21T10:05:00.000Z",
        ),
        ed_signer,
    )
    errors = verify_checkpoint_chain([first, wrong_link], keys, trust_fingerprints=trust)
    assert any("prev_checkpoint_hash does not match previous checkpoint" in e for e in errors)

    # Previous checkpoint with a missing hash field still lets the chain check proceed safely.
    missing_hash = {k: v for k, v in first.items() if k != "checkpoint_hash"}
    second = sign_checkpoint(
        _unsigned(
            from_seq=2,
            to_seq=4,
            prev_checkpoint_hash=first["checkpoint_hash"],
            created_at="2026-12-21T10:05:00.000Z",
        ),
        ed_signer,
    )
    errors = verify_checkpoint_chain([missing_hash, second], keys, trust_fingerprints=trust)
    assert any("missing fields checkpoint_hash" in e for e in errors)


def test_checkpoint_chain_key_validity_windows(ed_signer: Ed25519Signer) -> None:
    cp = sign_checkpoint(_unsigned(created_at="2026-12-21T10:00:00.000Z"), ed_signer)
    keys = {ed_signer.key_id: ed_signer.public_key()}

    def check(status: str, valid_from: str | None, valid_until: str | None) -> list[str]:
        key = PublicKey.from_bytes(
            ed_signer.key_id,
            ed_signer.algorithm,
            ed_signer.public_key_bytes(),
            status=status,
            valid_from=valid_from,
            valid_until=valid_until,
        )
        return verify_checkpoint_chain([cp], {key.id: key}, trust_fingerprints=[key.fingerprint])

    assert check("active", "2026-12-21T09:00:00.000Z", "2026-12-21T11:00:00.000Z") == []
    assert any("predates" in e for e in check("active", "2026-12-21T10:00:00.001Z", None))
    assert any("after key" in e for e in check("active", None, "2026-12-21T09:59:59.999Z"))
    assert check("retired", None, "2026-12-21T11:00:00.000Z") == []
    assert any("no valid_until window" in e for e in check("retired", None, None))
    assert any("after key" in e for e in check("retired", None, "2026-12-21T09:00:00.000Z"))
    assert any("non-usable status" in e for e in check("revoked", None, None))
    assert any("invalid validity window" in e for e in check("active", "not-a-time", None))


def test_parse_timestamp_and_utc_now() -> None:
    parsed = parse_utc_timestamp("2026-12-21T10:00:00.000Z")
    assert parsed.tzinfo is not None
    with pytest.raises(ValueError):
        parse_utc_timestamp("2026-12-21T10:00:00+00:00")
    with pytest.raises(ValueError):
        parse_utc_timestamp("not-a-timestamp")
    with pytest.raises(ValueError):
        parse_utc_timestamp(123)  # type: ignore[arg-type]
    now = utc_now_iso()
    assert now.endswith("Z")
    assert parse_utc_timestamp(now).year >= 2024


def test_checkpoint_merkle_root_helper() -> None:
    hashes = [sha256_bytes(b"a"), sha256_bytes(b"b"), sha256_bytes(b"c")]
    cp = {"merkle_root": format_hash(merkle_root(hashes))}
    assert checkpoint_merkle_root(cp, hashes) == parse_hash(cp["merkle_root"])
