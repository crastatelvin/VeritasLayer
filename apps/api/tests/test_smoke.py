"""Smoke tests for the M0.1 workspace skeleton."""

import veritas_api
import veritas_verify
import veritaslayer


def test_workspace_packages_import() -> None:
    assert veritas_api.__version__ == "2.0.0"
    assert veritas_verify.__version__ == "2.0.0"
    assert veritaslayer.__version__ == "2.0.0"
