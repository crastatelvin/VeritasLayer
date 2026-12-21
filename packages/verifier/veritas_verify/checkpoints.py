"""Checkpoint hashing, signing, signature verification and checkpoint-chain checks.

Checkpoint hash formula::

    checkpoint_hash = SHA-256("vl:checkpoint:v1\\n" || JCS(checkpoint_without_signature))

``checkpoint_without_signature`` excludes ``signature`` and ``checkpoint_hash``.
Signatures are over the raw 32-byte ``checkpoint_hash`` digest. Signing keys are
Ed25519 (raw 32-byte public key) or ECDSA P-256 with SHA-256 (X9.62 uncompressed
point, DER-encoded signature). Public keys and signatures are lowercase hex in JSON.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from .canonical import canonicalize, format_hash, normalize_hash, parse_hash, sha256_bytes
from .events import GENESIS_HASH
from .merkle import MerkleTree

CHECKPOINT_HASH_DOMAIN = b"vl:checkpoint:v1\n"
CHECKPOINT_HASH_EXCLUDED = frozenset({"signature", "checkpoint_hash"})
ALGORITHMS = ("ed25519", "ecdsa-p256-sha256")
_REQUIRED_CHECKPOINT_FIELDS = (
    "org_id",
    "stream_id",
    "from_seq",
    "to_seq",
    "event_count",
    "merkle_root",
    "head_event_hash",
    "prev_checkpoint_hash",
    "created_at",
    "signing_key_id",
    "algorithm",
    "checkpoint_hash",
    "signature",
)


def checkpoint_signing_bytes(checkpoint: Mapping[str, Any]) -> bytes:
    """Return the domain-separated JCS bytes hashed into ``checkpoint_hash``."""
    body = {key: value for key, value in checkpoint.items() if key not in CHECKPOINT_HASH_EXCLUDED}
    return CHECKPOINT_HASH_DOMAIN + canonicalize(body)


def compute_checkpoint_hash(checkpoint: Mapping[str, Any]) -> bytes:
    return sha256_bytes(checkpoint_signing_bytes(checkpoint))


def parse_utc_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp that must end in ``Z``."""
    if not isinstance(value, str) or not value.endswith("Z"):
        raise ValueError("timestamp must be an ISO-8601 UTC string ending in 'Z'")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00")
    if parsed.tzinfo is None:  # pragma: no cover - fromisoformat with +00:00 always has tz
        raise ValueError("timestamp must be timezone-aware")
    return parsed.astimezone(UTC)


def utc_now_iso() -> str:
    """Current UTC time in the canonical millisecond ``...Z`` form used in checkpoints."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _validate_public_key_bytes(algorithm: str, public_key: bytes) -> None:
    if algorithm == "ed25519":
        if len(public_key) != 32:
            raise ValueError("ed25519 public key must be 32 bytes")
        Ed25519PublicKey.from_public_bytes(public_key)
    elif algorithm == "ecdsa-p256-sha256":
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
    else:
        raise ValueError(f"unsupported algorithm: {algorithm!r}")


@dataclass(frozen=True)
class PublicKey:
    """A published checkpoint signing key (``keys.json`` entry)."""

    id: str
    algorithm: str
    public_key: bytes
    fingerprint: str
    status: str = "active"
    valid_from: str | None = None
    valid_until: str | None = None

    @classmethod
    def from_bytes(
        cls,
        key_id: str,
        algorithm: str,
        public_key: bytes,
        *,
        status: str = "active",
        valid_from: str | None = None,
        valid_until: str | None = None,
    ) -> PublicKey:
        _validate_public_key_bytes(algorithm, public_key)
        return cls(
            id=key_id,
            algorithm=algorithm,
            public_key=public_key,
            fingerprint=format_hash(sha256_bytes(public_key)),
            status=status,
            valid_from=valid_from,
            valid_until=valid_until,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "algorithm": self.algorithm,
            "public_key": self.public_key.hex(),
            "fingerprint": self.fingerprint,
            "status": self.status,
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
        }


class Signer(Protocol):
    key_id: str
    algorithm: str

    def sign(self, message: bytes) -> bytes: ...  # pragma: no cover

    def public_key_bytes(self) -> bytes: ...  # pragma: no cover

    def public_key(  # pragma: no cover
        self,
        *,
        status: str = "active",
        valid_from: str | None = None,
        valid_until: str | None = None,
    ) -> PublicKey: ...


class Ed25519Signer:
    algorithm = "ed25519"

    def __init__(self, key_id: str, private_key: Ed25519PrivateKey) -> None:
        self.key_id = key_id
        self._key = private_key

    @classmethod
    def generate(cls, key_id: str) -> Ed25519Signer:
        return cls(key_id, Ed25519PrivateKey.generate())

    @classmethod
    def from_private_bytes(cls, key_id: str, private_bytes: bytes) -> Ed25519Signer:
        return cls(key_id, Ed25519PrivateKey.from_private_bytes(private_bytes))

    def private_bytes(self) -> bytes:
        return self._key.private_bytes_raw()

    def sign(self, message: bytes) -> bytes:
        return self._key.sign(message)

    def public_key_bytes(self) -> bytes:
        return self._key.public_key().public_bytes_raw()

    def public_key(
        self,
        *,
        status: str = "active",
        valid_from: str | None = None,
        valid_until: str | None = None,
    ) -> PublicKey:
        return PublicKey.from_bytes(
            self.key_id,
            self.algorithm,
            self.public_key_bytes(),
            status=status,
            valid_from=valid_from,
            valid_until=valid_until,
        )


class EcdsaP256Signer:
    algorithm = "ecdsa-p256-sha256"

    def __init__(self, key_id: str, private_key: ec.EllipticCurvePrivateKey) -> None:
        self.key_id = key_id
        self._key = private_key

    @classmethod
    def generate(cls, key_id: str) -> EcdsaP256Signer:
        return cls(key_id, ec.generate_private_key(ec.SECP256R1()))

    @classmethod
    def from_private_bytes(cls, key_id: str, private_bytes: bytes) -> EcdsaP256Signer:
        if len(private_bytes) != 32:
            raise ValueError("ecdsa-p256 private scalar must be 32 bytes")
        value = int.from_bytes(private_bytes, "big")
        if value <= 0:
            raise ValueError("invalid ecdsa-p256 private scalar")
        return cls(key_id, ec.derive_private_key(value, ec.SECP256R1()))

    def private_bytes(self) -> bytes:
        value = self._key.private_numbers().private_value
        return value.to_bytes(32, "big")

    def sign(self, message: bytes) -> bytes:
        return self._key.sign(message, ec.ECDSA(hashes.SHA256()))

    def public_key_bytes(self) -> bytes:
        return self._key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

    def public_key(
        self,
        *,
        status: str = "active",
        valid_from: str | None = None,
        valid_until: str | None = None,
    ) -> PublicKey:
        return PublicKey.from_bytes(
            self.key_id,
            self.algorithm,
            self.public_key_bytes(),
            status=status,
            valid_from=valid_from,
            valid_until=valid_until,
        )


def verify_signature(algorithm: str, public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify an Ed25519 or ECDSA P-256 signature; never raises on malformed input."""
    if algorithm == "ed25519":
        try:
            key = Ed25519PublicKey.from_public_bytes(public_key)
            key.verify(signature, message)
        except InvalidSignature, ValueError:
            return False
        return True
    if algorithm == "ecdsa-p256-sha256":
        try:
            ecdsa_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
            ecdsa_key.verify(signature, message, ec.ECDSA(hashes.SHA256()))
        except InvalidSignature, ValueError:
            return False
        return True
    return False


def sign_checkpoint(fields: Mapping[str, Any], signer: Signer) -> dict[str, Any]:
    """Return a complete signed checkpoint dict from unsigned checkpoint fields."""
    unsigned = {key: value for key, value in fields.items() if key not in CHECKPOINT_HASH_EXCLUDED}
    unsigned["signing_key_id"] = signer.key_id
    unsigned["algorithm"] = signer.algorithm
    digest = compute_checkpoint_hash(unsigned)
    signature = signer.sign(digest)
    return {
        **unsigned,
        "checkpoint_hash": format_hash(digest),
        "signature": signature.hex(),
    }


def verify_checkpoint_signature(checkpoint: Mapping[str, Any], public_key: PublicKey) -> bool:
    """Verify a checkpoint's self-hash, key id, algorithm and signature."""
    if checkpoint.get("signing_key_id") != public_key.id:
        return False
    if checkpoint.get("algorithm") != public_key.algorithm:
        return False
    try:
        declared_hash = parse_hash(checkpoint["checkpoint_hash"])
        signature = bytes.fromhex(checkpoint["signature"])
    except KeyError, TypeError, ValueError:
        return False
    digest = compute_checkpoint_hash(checkpoint)
    if digest != declared_hash:
        return False
    return verify_signature(public_key.algorithm, public_key.public_key, digest, signature)


def normalize_fingerprint(value: str) -> str:
    return normalize_hash(value)


def _key_valid_at(key: PublicKey, created_at: datetime) -> str | None:
    """Return an error message if the key is not usable for a checkpoint at ``created_at``."""
    if key.status not in ("active", "retired"):
        return f"key {key.id} has non-usable status {key.status!r}"
    if key.status == "retired" and key.valid_until is None:
        return f"retired key {key.id} has no valid_until window"
    try:
        if key.valid_from is not None and created_at < parse_utc_timestamp(key.valid_from):
            return f"checkpoint predates key {key.id} valid_from"
        if key.valid_until is not None and created_at > parse_utc_timestamp(key.valid_until):
            return f"checkpoint is after key {key.id} valid_until"
    except ValueError as exc:
        return f"key {key.id} has invalid validity window ({exc})"
    return None


def verify_checkpoint_chain(
    checkpoints: Iterable[Mapping[str, Any]],
    keys: Mapping[str, PublicKey],
    *,
    trust_fingerprints: Iterable[str] | None = None,
    allow_unpinned: bool = False,
) -> list[str]:
    """Verify checkpoint hashes, signatures, key trust/validity and chain continuity.

    Returns a list of errors; an empty list means every checkpoint is valid.
    """
    errors: list[str] = []
    trust_set: set[str] | None = None
    if trust_fingerprints is not None:
        try:
            trust_set = {normalize_fingerprint(fp) for fp in trust_fingerprints}
        except ValueError as exc:
            return [f"invalid trust fingerprint: {exc}"]
    if not allow_unpinned and not trust_set:
        return ["no trust anchors supplied; pass trust_fingerprints or allow_unpinned=True"]

    previous: Mapping[str, Any] | None = None
    for index, checkpoint in enumerate(checkpoints):
        label = f"checkpoint[{index}]"
        missing = [field for field in _REQUIRED_CHECKPOINT_FIELDS if field not in checkpoint]
        if missing:
            errors.append(f"{label}: missing fields {', '.join(missing)}")
            previous = checkpoint
            continue
        stream_label = f"{label} ({checkpoint.get('stream_id')} to_seq={checkpoint.get('to_seq')})"

        try:
            declared_hash = parse_hash(checkpoint["checkpoint_hash"])
            parse_hash(checkpoint["merkle_root"])
            parse_hash(checkpoint["head_event_hash"])
            prev_checkpoint_hash = parse_hash(checkpoint["prev_checkpoint_hash"])
        except ValueError as exc:
            errors.append(f"{stream_label}: invalid hash field ({exc})")
            previous = checkpoint
            continue

        from_seq = checkpoint["from_seq"]
        to_seq = checkpoint["to_seq"]
        event_count = checkpoint["event_count"]
        if (
            not isinstance(from_seq, int)
            or not isinstance(to_seq, int)
            or not isinstance(event_count, int)
            or isinstance(from_seq, bool)
            or isinstance(to_seq, bool)
            or isinstance(event_count, bool)
        ):
            errors.append(f"{stream_label}: from_seq/to_seq/event_count must be integers")
            previous = checkpoint
            continue
        if event_count < 1 or to_seq - from_seq != event_count:
            errors.append(f"{stream_label}: event_count must equal to_seq - from_seq and be >= 1")

        if compute_checkpoint_hash(checkpoint) != declared_hash:
            errors.append(f"{stream_label}: checkpoint_hash mismatch")

        try:
            created_at = parse_utc_timestamp(checkpoint["created_at"])
        except (TypeError, ValueError) as exc:
            errors.append(f"{stream_label}: invalid created_at ({exc})")
            created_at = None

        key = keys.get(checkpoint["signing_key_id"])
        if key is None:
            errors.append(f"{stream_label}: unknown signing key {checkpoint['signing_key_id']!r}")
        else:
            if key.algorithm != checkpoint["algorithm"]:
                errors.append(f"{stream_label}: key algorithm does not match checkpoint algorithm")
            if trust_set is not None and key.fingerprint not in trust_set and not allow_unpinned:
                errors.append(
                    f"{stream_label}: key {key.id} fingerprint {key.fingerprint} is not trusted"
                )
            if created_at is not None:
                validity_error = _key_valid_at(key, created_at)
                if validity_error:
                    errors.append(f"{stream_label}: {validity_error}")
            if not verify_checkpoint_signature(checkpoint, key):
                errors.append(f"{stream_label}: signature verification failed")

        if previous is None:
            if from_seq != 0:
                errors.append(f"{stream_label}: first checkpoint must start at from_seq 0")
            if prev_checkpoint_hash != GENESIS_HASH:
                errors.append(f"{stream_label}: first checkpoint prev_checkpoint_hash must be zero")
        else:
            if from_seq != previous.get("to_seq"):
                errors.append(
                    f"{stream_label}: from_seq {from_seq} does not continue previous to_seq "
                    f"{previous.get('to_seq')!r}"
                )
            try:
                prev_declared = parse_hash(previous.get("checkpoint_hash", ""))
            except ValueError:
                prev_declared = None
            if prev_declared is not None and prev_checkpoint_hash != prev_declared:
                errors.append(
                    f"{stream_label}: prev_checkpoint_hash does not match previous checkpoint"
                )
        previous = checkpoint
    return errors


def checkpoint_merkle_root(checkpoint: Mapping[str, Any], event_hashes: Iterable[bytes]) -> bytes:
    """Recompute the Merkle root for the events covered by a checkpoint range."""
    return MerkleTree(list(event_hashes)).root
