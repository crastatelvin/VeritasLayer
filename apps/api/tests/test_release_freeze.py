"""M5.7 API freeze, package version and release-document checks."""

from __future__ import annotations

import json
from pathlib import Path

import veritas_verify
import veritaslayer
from veritas_api.api_versioning import API_MAJOR, API_SPEC_VERSION

ROOT = Path(__file__).resolve().parents[3]


def test_first_party_package_versions_are_frozen_for_api_v1() -> None:
    assert API_MAJOR == "v1"
    assert API_SPEC_VERSION == "1.0.0"
    assert veritas_verify.__version__ == "1.0.0"
    assert veritaslayer.__version__ == "1.0.0"

    verifier_pyproject = (ROOT / "packages/verifier/pyproject.toml").read_text(encoding="utf-8")
    sdk_pyproject = (ROOT / "packages/sdk-python/pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "1.0.0"' in verifier_pyproject
    assert 'version = "1.0.0"' in sdk_pyproject

    ts_package = json.loads(
        (ROOT / "packages/sdk-typescript/package.json").read_text(encoding="utf-8")
    )
    assert ts_package["version"] == "1.0.0"
    assert "alpha" not in ts_package["description"].lower()


def test_openapi_snapshot_uses_api_spec_version_and_versioned_business_paths() -> None:
    spec = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))
    assert spec["info"]["version"] == API_SPEC_VERSION

    platform_paths = {"/healthz", "/readyz", "/metrics"}
    for path in spec["paths"]:
        assert path.startswith("/v1/") or path in platform_paths, path


def test_release_documents_cover_versioning_deprecation_and_clean_install() -> None:
    versioning = (ROOT / "docs/VERSIONING.md").read_text(encoding="utf-8")
    assert "Semantic Versioning" in versioning
    assert "/v1" in versioning
    assert "Deprecation:" in versioning
    assert "Sunset:" in versioning
    assert "90 days" in versioning

    releasing = (ROOT / "docs/RELEASING.md").read_text(encoding="utf-8")
    for expected in (
        "git archive",
        "uv build --package veritas-verify",
        "uv build --package veritaslayer-sdk",
        "npm pack",
        "SHA256SUMS",
        "veritas_release_check",
        "api_spec_version",
    ):
        assert expected in releasing, expected

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [Unreleased]" in changelog
    assert "docs/VERSIONING.md" in changelog
    assert "not yet created" in " ".join(changelog.split())
