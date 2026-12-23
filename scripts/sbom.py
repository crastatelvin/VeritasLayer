#!/usr/bin/env python
"""Generate a CycloneDX SBOM from installed Python packages and npm lockfiles.

    uv run python scripts/sbom.py --output sbom.cdx.json

Python components come from the active environment's distribution metadata;
JavaScript components come from the committed package-lock.json files. The
output is deterministic (sorted by purl) so it can be diffed in CI.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NPM_LOCKS = (
    ROOT / "apps" / "web" / "package-lock.json",
    ROOT / "packages" / "sdk-typescript" / "package-lock.json",
)


def _pypi_component(name: str, version: str) -> dict:
    normalized = name.lower().replace("_", "-")
    purl = f"pkg:pypi/{normalized}@{version}"
    return {"type": "library", "name": name, "version": version, "purl": purl, "bom-ref": purl}


def _npm_component(name: str, version: str) -> dict:
    if name.startswith("@"):
        scope, package = name.split("/", 1)
        purl = f"pkg:npm/{scope.replace('@', '%40')}/{package}@{version}"
    else:
        purl = f"pkg:npm/{name}@{version}"
    return {"type": "library", "name": name, "version": version, "purl": purl, "bom-ref": purl}


def python_components() -> list[dict]:
    components: dict[str, dict] = {}
    for dist in importlib.metadata.distributions():
        name = dist.metadata["Name"]
        version = dist.version
        if not name or not version:
            continue
        component = _pypi_component(name, version)
        components[component["bom-ref"]] = component
    return [components[key] for key in sorted(components)]


def npm_components() -> list[dict]:
    components: dict[str, dict] = {}
    for lock_path in NPM_LOCKS:
        if not lock_path.is_file():
            continue
        lock = json.loads(lock_path.read_text())
        for path, meta in (lock.get("packages") or {}).items():
            if not path or not isinstance(meta, dict):
                continue
            name = meta.get("name") or path.rsplit("node_modules/", 1)[-1]
            version = meta.get("version")
            if not name or not version:
                continue
            component = _npm_component(str(name), str(version))
            components[component["bom-ref"]] = component
    return [components[key] for key in sorted(components)]


def build_sbom() -> dict:
    components = python_components() + npm_components()
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'https://veritaslayer.dev/sbom')}",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "name": "veritaslayer",
                "version": "2.0.0",
            },
            "tools": [{"name": "scripts/sbom.py", "vendor": "VeritasLayer"}],
        },
        "components": components,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None, help="Write here instead of stdout.")
    args = parser.parse_args()
    document = build_sbom()
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.write_text(text)
        print(f"wrote {len(document['components'])} components to {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
