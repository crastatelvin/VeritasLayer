"""RFC 8785 canonicalization vectors and hash formatting tests."""

from __future__ import annotations

import json

import pytest

from veritas_verify.canonical import (
    CanonicalizationError,
    canonical_sha256,
    canonicalize,
    format_hash,
    normalize_hash,
    parse_hash,
    sha256_bytes,
    sha256_hex,
)


def test_rfc8785_section_3_2_2_vector() -> None:
    raw = r"""
    {
      "numbers": [333333333.33333329, 1E30, 4.50, 2e-3, 0.000000000000000000000000001],
      "string": "\u20ac$\u000F\u000aA'\u0042\u0022\u005c\\\"\/",
      "literals": [null, true, false]
    }
    """
    expected = (
        b'{"literals":[null,true,false],"numbers":[333333333.3333333,1e+30,4.5,0.002,1e-27],'
        b'"string":"\xe2\x82\xac$\\u000f\\nA\'B\\"\\\\\\\\\\"/"}'
    )
    assert canonicalize(json.loads(raw)) == expected


def test_rfc8785_utf16_property_sorting_vector() -> None:
    value = {
        "\u20ac": "Euro Sign",
        "\r": "Carriage Return",
        "1": "One",
        "\u0080": "Control",
        "\ufb33": "Hebrew Letter Dalet With Dagesh",
    }
    assert canonicalize(value) == (
        b'{"\\r":"Carriage Return","1":"One","\xc2\x80":"Control",'
        b'"\xe2\x82\xac":"Euro Sign","\xef\xac\xb3":"Hebrew Letter Dalet With Dagesh"}'
    )


def test_whitespace_is_removed_and_keys_are_sorted_recursively() -> None:
    assert canonicalize({"b": 1, "a": {"d": 4, "c": [True, None, "x"]}}) == (
        b'{"a":{"c":[true,null,"x"],"d":4},"b":1}'
    )


def test_number_serialization_examples() -> None:
    assert canonicalize({"n": -0.0}) == b'{"n":0}'
    assert canonicalize({"n": 1e30}) == b'{"n":1e+30}'
    assert canonicalize({"n": 4.50}) == b'{"n":4.5}'


def test_canonicalization_is_order_independent_and_idempotent() -> None:
    first = {"z": [1, 2, {"b": "é", "a": None}], "a": "x"}
    second = {"a": "x", "z": [1, 2, {"a": None, "b": "é"}]}
    assert canonicalize(first) == canonicalize(second)
    assert canonicalize(json.loads(canonicalize(first))) == canonicalize(first)


def test_non_utf8_unicode_is_rejected() -> None:
    with pytest.raises(CanonicalizationError):
        canonicalize({"bad": "\ud800"})


def test_unserializable_values_are_rejected() -> None:
    with pytest.raises(CanonicalizationError):
        canonicalize({"bad": float("nan")})
    with pytest.raises(CanonicalizationError):
        canonicalize({"bad": object()})


def test_hash_format_roundtrip() -> None:
    digest = sha256_bytes(b"hello")
    formatted = format_hash(digest)
    assert formatted.startswith("sha256:")
    assert len(formatted) == 7 + 64
    assert parse_hash(formatted) == digest
    assert parse_hash(digest) == digest
    assert parse_hash(digest.hex()) == digest
    assert normalize_hash(digest.hex()) == formatted
    assert sha256_hex(b"hello") == digest.hex()
    assert canonical_sha256({"a": 1}) == sha256_bytes(b'{"a":1}')


@pytest.mark.parametrize(
    "bad",
    [
        "sha256:short",
        "sha256:" + "A" * 64,
        "sha256:" + "g" * 64,
        "0" * 63,
        "0" * 65,
        "md5:" + "0" * 64,
    ],
)
def test_parse_hash_rejects_malformed_values(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_hash(bad)


def test_parse_hash_rejects_wrong_length_bytes_and_non_strings() -> None:
    with pytest.raises(ValueError):
        parse_hash(b"\x00" * 31)
    with pytest.raises(ValueError):
        parse_hash(123)  # type: ignore[arg-type]


def test_format_hash_requires_32_bytes() -> None:
    with pytest.raises(ValueError):
        format_hash(b"\x00" * 16)
