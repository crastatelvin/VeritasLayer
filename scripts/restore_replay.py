#!/usr/bin/env python3
"""Replay destroyed-key audit records after a database restore (DESIGN §5.8).

Usage:
    uv run python scripts/restore_replay.py --org-id <uuid>
    uv run python scripts/restore_replay.py            # restore/admin connection
"""

from __future__ import annotations

import argparse
import asyncio
import json
import uuid

from veritas_api.data_lifecycle.restore import replay_key_destructions
from veritas_api.db import connect, tenant_connection
from veritas_api.settings import Settings


async def _run(org_id: uuid.UUID | None) -> dict[str, object]:
    settings = Settings()
    if org_id is not None:
        async with tenant_connection(settings, org_id=org_id) as conn:
            return await replay_key_destructions(conn, org_id=org_id)
    conn = await connect(settings)
    try:
        summary = await replay_key_destructions(conn)
        await conn.commit()
        return summary
    finally:
        await conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org-id", type=uuid.UUID, default=None)
    args = parser.parse_args(argv)
    summary = asyncio.run(_run(args.org_id))
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
