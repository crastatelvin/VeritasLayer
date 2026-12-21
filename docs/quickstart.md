# Quickstart

From a clean checkout to a verified decision in about ten minutes. No Docker, no broker and no LLM key are required; the default explainer is deterministic.

## Prerequisites

- Python 3.14 and [uv](https://docs.astral.sh/uv/) 0.14+
- Node.js 26 and npm
- PostgreSQL 18 server binaries (`initdb`, `pg_ctl`, `postgres`, `psql`) on `PATH`

## 1. Install

```bash
git clone https://github.com/crastatelvin/VeritasLayer.git
cd VeritasLayer
make bootstrap        # uv sync --all-packages + npm install (apps/web)
```

## 2. Database

```bash
make db               # initialize (first time) and start Postgres on 127.0.0.1:55432
make migrate          # apply db/migrations
make db-roles         # create the runtime/migration roles and grants
```

## 3. Run the stack

```bash
make dev              # API :8000, worker, web console :5173  (Ctrl-C stops all)
```

Open <http://127.0.0.1:5173>.

## 4. Create an account and an API key

There is no sign-up screen yet (onboarding lands in M5.4). Use the API:

```bash
curl -s -X POST http://127.0.0.1:8000/v1/auth/register \
  -H 'Content-Type: application/json' \
  -c /tmp/vl-cookies \
  -d '{"email":"you@example.com","password":"correct horse battery staple","name":"You","org_name":"Your Org"}'
```

Then create an ingest key (the CSRF token is the `vl_csrf` cookie):

```bash
CSRF=$(awk '$6 == "vl_csrf" {print $7}' /tmp/vl-cookies)
curl -s -X POST http://127.0.0.1:8000/v1/api-keys \
  -H 'Content-Type: application/json' -H "X-VL-CSRF: $CSRF" -b /tmp/vl-cookies \
  -d '{"name":"quickstart","scopes":["ingest","read"]}'
```

Copy the returned `key` (shown once) and sign in at <http://127.0.0.1:5173/login> with the same email and password.

## 5. Run the example agent

```bash
export VERITAS_API_KEY=vl_live_...
uv run python packages/sdk-python/examples/quickstart.py
```

The example records a trace, a tool span and a refund decision. It appears under **Decisions** in the console; open it and use the **Reasoning** tab to generate an explanation (template by default).

## 6. Verify a bundle offline

In the decision's **Integrity** tab (or via the Exports API) download a proof bundle, then:

```bash
veritas-verify bundle.zip --trust sha256:<fingerprint from Integrity → Trust anchors>
```

Exit code `0` means the bundle is valid; `1` means it was tampered with; `2` is a usage/IO error. The verifier makes no network calls.

## 7. Demo data (optional)

```bash
make seed             # Acme AI demo workspace with 200 decisions (prints credentials)
```

`make seed` is a no-op after the first run. Sign in with the printed email/password.

## 8. Check your environment

```bash
make check            # ruff, format, mypy, pytest + coverage, web typecheck/build
make smoke            # end-to-end smoke against a running API (register → ingest → explain → export → verify)
make tamper           # prove the verifier detects every tamper scenario
```

## Troubleshooting

- **`cannot connect to test database`** in tests: run `make db` first.
- **`spool is full`** from the SDK: raise `spool_max_mb` or call `vl.flush()`.
- **`permission denied for table ...`**: run `make db-roles` after migrations.
- **Port in use**: stop an old `make dev` (or set `VERITAS_API_PORT` / Vite `--port`).
