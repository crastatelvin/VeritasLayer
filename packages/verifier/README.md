# VeritasLayer offline verifier

`veritas-verify` checks VeritasLayer evidence bundles without trusting the
server that produced them. It verifies file digests, event hash chains, Merkle
proofs, signed checkpoints and bundle manifests.

## Install

From this monorepo:

```bash
uv sync --all-packages
uv run veritas-verify path/to/bundle
```

From a release wheel:

```bash
pip install veritas_verify-1.0.0-py3-none-any.whl
veritas-verify path/to/bundle --trust <checkpoint-public-key-fingerprint>
```

Use `--trust-file` for a pinned key file, or `--allow-unpinned` only for local
inspection. Verification output is human-readable by default and JSON with
`--json`.

## Library use

```python
from veritas_verify import VerifyOptions, verify_bundle

report = verify_bundle("bundle.zip", VerifyOptions(trust_anchors=[...]))
assert report.ok
```

The event hash format is `vl:event:v1` and the bundle manifest format is
`bundle_version = "1"`. These spec versions are independent of the Python package
version. See the [verifier guide](../../docs/VERIFIER.md) and
[versioning policy](../../docs/VERSIONING.md) for details.
