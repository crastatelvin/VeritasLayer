#!/usr/bin/env python3
"""Write or check the committed OpenAPI 3.1 snapshot (docs/openapi.json).

Usage:
    uv run python scripts/openapi.py          # regenerate
    uv run python scripts/openapi.py --check  # fail if stale (CI)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from veritas_api.main import create_app
from veritas_api.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs" / "openapi.json"


def render() -> str:
    app = create_app(Settings(_env_file=None))
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the snapshot is current")
    args = parser.parse_args(argv)

    content = render()
    if args.check:
        if not SNAPSHOT.is_file() or SNAPSHOT.read_text(encoding="utf-8") != content:
            print("docs/openapi.json is stale; run: make openapi", file=sys.stderr)
            return 1
        print("OpenAPI snapshot is up to date")
        return 0
    SNAPSHOT.write_text(content, encoding="utf-8")
    print(f"wrote {SNAPSHOT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
