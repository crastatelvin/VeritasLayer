"""Unit tests for the crypto module: key wrapping, payload sealing and signing."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from veritas_api.crypto import (
    DATA_KEY_BYTES,
    InsecureKeyConfigurationError,
    KeyUnwrapError,
    LocalKeyProvider,
    PayloadSealError,
    compress,
    decompress,
    decrypt_payload,
    encrypt_payload,
    generate_data_key,
    load_or_create_secret_file,
    load_or_create_signer,
    payload_aad,
    unwrap_event_key,
    wrap_event_key,
)
from veritas_verify.checkpoints import verify_signature

AAD = payload_aad("evt_01JFG8Z9K4V7M2Q1T6R3X5B8NC", "org_01JFG8", "governance", 1)


def _provider(tmp_path: Path, **kwargs: object) -> LocalKeyProvider:
    return LocalKeyProvider(tmp_path / "keys", **kwargs)  # type: ignore[arg-type]


def test_master_key_file_is_created_owner_only_and_reused(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    key_file = tmp_path / "keys" / "master.key"
    assert key_file.is_file()
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    assert len(key_file.read_bytes()) == 32

    # A second provider reads the same key: wrapping from one unwraps in the other.
    dek = generate_data_key()
    wrapped = provider.wrap_tenant_dek("org_a", dek)
    assert LocalKeyProvider(tmp_path / "keys").unwrap_tenant_dek("org_a", wrapped) == dek


def test_secret_file_with_group_access_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "keys" / "master.key"
    load_or_create_secret_file(path, size=32)
    os.chmod(path, 0o640)
    with pytest.raises(InsecureKeyConfigurationError, match="group/other permissions"):
        load_or_create_secret_file(path, size=32)


def test_secret_file_with_wrong_size_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "keys" / "master.key"
    path.parent.mkdir()
    path.write_bytes(b"short")
    os.chmod(path, 0o600)
    with pytest.raises(InsecureKeyConfigurationError, match="exactly 32 bytes"):
        load_or_create_secret_file(path, size=32)


def test_local_key_provider_refuses_production_without_opt_in(tmp_path: Path) -> None:
    with pytest.raises(InsecureKeyConfigurationError, match="not allowed in production"):
        _provider(tmp_path, env="production")
    provider = _provider(tmp_path, env="production", allow_local_keys=True)
    dek = generate_data_key()
    assert provider.unwrap_tenant_dek("org_a", provider.wrap_tenant_dek("org_a", dek)) == dek


def test_tenant_dek_roundtrip_and_org_binding(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    dek = generate_data_key()
    wrapped = provider.wrap_tenant_dek("org_a", dek)

    assert provider.unwrap_tenant_dek("org_a", wrapped) == dek
    with pytest.raises(KeyUnwrapError, match="does not belong"):
        provider.unwrap_tenant_dek("org_b", wrapped)
    with pytest.raises(KeyUnwrapError):
        provider.unwrap_tenant_dek("org_a", wrapped[:-8] + b"\x00" * 8)


def test_tenant_dek_unwrap_fails_with_another_master_key(tmp_path: Path) -> None:
    wrapped = _provider(tmp_path / "one").wrap_tenant_dek("org_a", generate_data_key())
    with pytest.raises(KeyUnwrapError, match="unwrap failed"):
        _provider(tmp_path / "two").unwrap_tenant_dek("org_a", wrapped)


def test_key_lengths_are_validated(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    with pytest.raises(ValueError, match="tenant DEK must be exactly 32 bytes"):
        provider.wrap_tenant_dek("org_a", b"short")
    with pytest.raises(ValueError, match="event key must be exactly 32 bytes"):
        wrap_event_key(generate_data_key(), b"short")
    with pytest.raises(ValueError, match="org_id is required"):
        provider.wrap_tenant_dek("", generate_data_key())
    with pytest.raises(ValueError, match="org_id is required"):
        provider.unwrap_tenant_dek("", b"wrapped")


def test_payload_key_length_is_validated() -> None:
    with pytest.raises(ValueError, match="payload key must be exactly 32 bytes"):
        encrypt_payload(b"decision", b"short", AAD)


def test_event_key_wrap_unwrap_and_wrong_tenant_dek() -> None:
    tenant_dek = generate_data_key()
    event_key = generate_data_key()
    wrapped = wrap_event_key(tenant_dek, event_key)

    assert unwrap_event_key(tenant_dek, wrapped) == event_key
    with pytest.raises(KeyUnwrapError, match="unwrap failed"):
        unwrap_event_key(generate_data_key(), wrapped)


def test_destroyed_wrapped_key_makes_payload_unrecoverable() -> None:
    tenant_dek = generate_data_key()
    event_key = generate_data_key()
    wrapped: bytes | None = wrap_event_key(tenant_dek, event_key)
    sealed = encrypt_payload(b"claim decision", event_key, AAD)

    # Crypto-shredding: the wrapped key is destroyed and the event key is dropped.
    event_key = b""
    wrapped = None

    with pytest.raises(KeyUnwrapError):
        unwrap_event_key(tenant_dek, wrapped or b"")
    # The tenant DEK is not the payload key, so the ciphertext stays unreadable.
    with pytest.raises(PayloadSealError):
        decrypt_payload(sealed, tenant_dek, AAD)


def test_payload_roundtrip_uses_random_nonces() -> None:
    key = generate_data_key()
    first = encrypt_payload(b"same plaintext", key, AAD)
    second = encrypt_payload(b"same plaintext", key, AAD)

    assert first != second  # random 96-bit nonce per encryption
    assert decrypt_payload(first, key, AAD) == b"same plaintext"
    assert decrypt_payload(second, key, AAD) == b"same plaintext"


@pytest.mark.parametrize(
    "tampered_aad",
    [
        payload_aad("evt_OTHER", "org_01JFG8", "governance", 1),
        payload_aad("evt_01JFG8Z9K4V7M2Q1T6R3X5B8NC", "org_OTHER", "governance", 1),
        payload_aad("evt_01JFG8Z9K4V7M2Q1T6R3X5B8NC", "org_01JFG8", "access", 1),
        payload_aad("evt_01JFG8Z9K4V7M2Q1T6R3X5B8NC", "org_01JFG8", "governance", 2),
    ],
)
def test_aad_tamper_fails_authentication(tampered_aad: bytes) -> None:
    key = generate_data_key()
    sealed = encrypt_payload(b"decision", key, AAD)
    with pytest.raises(PayloadSealError, match="authentication failed"):
        decrypt_payload(sealed, key, tampered_aad)


def test_wrong_key_and_short_ciphertext_are_rejected() -> None:
    sealed = encrypt_payload(b"decision", generate_data_key(), AAD)
    with pytest.raises(PayloadSealError):
        decrypt_payload(sealed, generate_data_key(), AAD)
    with pytest.raises(PayloadSealError, match="too short"):
        decrypt_payload(b"short", generate_data_key(), AAD)


def test_aad_rejects_invalid_fields() -> None:
    with pytest.raises(ValueError, match="seq"):
        payload_aad("evt_1", "org_1", "governance", 0)
    with pytest.raises(ValueError, match="required"):
        payload_aad("", "org_1", "governance", 1)
    with pytest.raises(ValueError, match="NUL"):
        payload_aad("evt\x001", "org_1", "governance", 1)


def test_compression_roundtrip_and_limits() -> None:
    data = b"claim denial " * 1000
    compressed = compress(data)
    assert len(compressed) < len(data)
    assert decompress(compressed) == data

    with pytest.raises(PayloadSealError):
        decompress(b"not zstd")
    with pytest.raises(PayloadSealError):
        decompress(compressed, max_output_bytes=10)
    with pytest.raises(ValueError, match="max_output_bytes"):
        decompress(compressed, max_output_bytes=0)


def test_signer_persists_seed_and_matches_verifier_fingerprint(tmp_path: Path) -> None:
    key_path = tmp_path / "keys" / "checkpoint.key"
    signer = load_or_create_signer(key_path)

    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    message = b"checkpoint-hash-bytes"
    signature = signer.sign(message)
    public = signer.public_key()
    assert public.fingerprint.startswith("sha256:")
    assert len(public.fingerprint) == len("sha256:") + 64
    assert verify_signature("ed25519", public.public_key, message, signature)
    assert not verify_signature("ed25519", public.public_key, message + b"!", signature)

    reloaded = load_or_create_signer(key_path)
    assert reloaded.public_key().fingerprint == public.fingerprint
    assert verify_signature("ed25519", reloaded.public_key().public_key, message, signature)


def test_signer_refuses_production_without_opt_in(tmp_path: Path) -> None:
    with pytest.raises(InsecureKeyConfigurationError, match="not allowed in production"):
        load_or_create_signer(tmp_path / "checkpoint.key", env="production")
    signer = load_or_create_signer(
        tmp_path / "checkpoint.key", env="production", allow_local_keys=True
    )
    assert signer.public_key().fingerprint.startswith("sha256:")


def test_data_keys_are_random_and_correct_size() -> None:
    keys = {generate_data_key() for _ in range(10)}
    assert len(keys) == 10
    assert all(len(key) == DATA_KEY_BYTES for key in keys)
