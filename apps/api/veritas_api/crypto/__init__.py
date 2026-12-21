"""Cryptographic primitives for the VeritasLayer API.

Only audited primitives are used: ``cryptography`` for AES-256-GCM, AES key wrap
and Ed25519, ``zstandard`` for compression, and the shared ``veritas_verify``
package for canonicalisation, hashing and signing formats.

Trust model: payload encryption protects data at rest and enables exact
crypto-shredding; it does not protect against an attacker who holds both the
database and the live KMS/tenant key (DESIGN §5.3, THREAT_MODEL §2).
"""

from .keys import (
    DATA_KEY_BYTES,
    LOCAL_KEK_ID,
    MASTER_KEY_BYTES,
    InsecureKeyConfigurationError,
    KeyUnwrapError,
    LocalKeyProvider,
    generate_data_key,
    load_or_create_secret_file,
    unwrap_event_key,
    wrap_event_key,
)
from .payload import (
    KEY_BYTES,
    NONCE_BYTES,
    PayloadSealError,
    compress,
    decompress,
    decrypt_payload,
    encrypt_payload,
    payload_aad,
)
from .signing import DEFAULT_SIGNING_KEY_ID, SIGNING_KEY_BYTES, load_or_create_signer

__all__ = [
    "DATA_KEY_BYTES",
    "DEFAULT_SIGNING_KEY_ID",
    "KEY_BYTES",
    "LOCAL_KEK_ID",
    "MASTER_KEY_BYTES",
    "NONCE_BYTES",
    "SIGNING_KEY_BYTES",
    "InsecureKeyConfigurationError",
    "KeyUnwrapError",
    "LocalKeyProvider",
    "PayloadSealError",
    "compress",
    "decompress",
    "decrypt_payload",
    "encrypt_payload",
    "generate_data_key",
    "load_or_create_secret_file",
    "load_or_create_signer",
    "payload_aad",
    "unwrap_event_key",
    "wrap_event_key",
]
