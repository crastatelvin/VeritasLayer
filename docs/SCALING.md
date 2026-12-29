# Scaling and performance measurements

Measured results for the M5.5 performance pass (`scripts/perf_reference.py`,
job benchmarks, Lighthouse) and the M4.8 harnesses (`scripts/loadtest.py`,
`scripts/bench.py`), compared with the targets in
[DESIGN §12.3](./DESIGN.md#123-service-level-objectives) and §12.2. Numbers are
from a single developer machine and are **not** the GA reference deployment;
they are recorded here so regressions are visible and misses are explicit.

## Reference environment

| Field | Value |
|---|---|
| Date | 2026-12-28 |
| Machine | Linux dev workstation, 6 logical cores (`nproc`) |
| CPU governor | `performance` (2.5–3.6 GHz). The default `powersave` governor runs at 0.8–0.9 GHz and makes latency runs ~3× slower |
| Python | 3.14.10 (`.venv`) |
| API | uvicorn, single process on `127.0.0.1:8000` |
| Database | local PostgreSQL 18 on `127.0.0.1:55432`, `veritas_dev` |
| Object store / keys | local filesystem (`.data`), local file key provider |
| Web | Vite production build served by `npm run preview` on `127.0.0.1:4173` |

Reproduce:

```bash
make db && make migrate && make db-roles
make dev-api
(echo performance | sudo -n tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor)

# Reference-data query/search targets (seeds 100k rows/project, cleans up its org)
uv run python scripts/perf_reference.py --assert --json

# Latency scenarios
uv run python scripts/loadtest.py --scenario ingest --rate 100 --duration 12 --workers 1 --decisions 100
uv run python scripts/loadtest.py --scenario evaluate --rate 50 --duration 5 --workers 2

# Microbenchmarks
uv run python scripts/bench.py

# Web bundle and Lighthouse (Chrome from the Playwright cache)
cd apps/web && npm run build && npm run preview
```

Checkpoint and export timings below were measured against a synthetic
100,000-event stream with valid chained envelopes (seeded directly in SQL in
15–17 s, excluded from the timings): `checkpoint_stream` was called for the full
stream, and a 100k-event `evidence_bundle` export was requested through
`POST /v1/exports` and executed once by `Worker.run_once` with the
`export.build` handler. The export job verifies its own bundle before marking
the row `ready`.

## Microbenchmarks (500 iterations)

`uv run python scripts/bench.py`:

| Benchmark | ops/s | p50 ms | p99 ms |
|---|---:|---:|---:|
| JCS canonicalize | 45,680 | 0.021 | 0.046 |
| event hash (SHA-256) | 25,741 | 0.035 | 0.090 |
| AES-256-GCM encrypt | 509,320 | 0.002 | 0.002 |
| AES-256-GCM decrypt | 545,329 | 0.002 | 0.002 |
| Ed25519 sign | 30,276 | 0.032 | 0.062 |
| Ed25519 verify | 9,258 | 0.102 | 0.238 |
| Merkle root (10k hashes) | 37 | 26.789 | 38.329 |
| Merkle inclusion proof | 67 | 14.710 | 20.299 |
| Merkle verify inclusion | 47,262 | 0.021 | 0.024 |
| HMAC webhook sign | 324,042 | 0.003 | 0.005 |
| HMAC webhook verify | 225,747 | 0.004 | 0.020 |
| TOTP generate / verify | 148,871 / 117,503 | 0.007 / 0.008 | 0.009 / 0.011 |

The primitives are not the bottleneck: crypto work is microseconds per event.

## Reference-data queries (100k rows/project)

`uv run python scripts/perf_reference.py --assert --json` seeds 100,000 decision
rows in one project and issues 200 requests per endpoint at concurrency 8. Result:
`all_ok: true`, zero errors, seeded in 6.07 s.

| Query | p50 ms | p95 ms | p99 ms | Target p99 | Status |
|---|---:|---:|---:|---:|---|
| Decisions list (default) | 44.87 | 50.28 | 52.25 | < 500 ms | **Met** |
| Decisions list (project filter) | 48.71 | 54.85 | 57.53 | < 500 ms | **Met** |
| Decisions list (agent filter) | 45.80 | 55.42 | 58.05 | < 500 ms | **Met** |
| Decisions list (status filter) | 46.98 | 55.82 | 62.42 | < 500 ms | **Met** |
| Decision detail | 44.53 | 49.13 | 50.41 | < 500 ms | **Met** |
| Search (broad token) | 45.76 | 54.22 | 56.52 | < 500 ms | **Met** |
| Search (selective token) | 43.51 | 50.25 | 51.69 | < 500 ms | **Met** |

What changed in M5.5:

- `GET /v1/decisions` builds static filter clauses and is backed by composite
  indexes from `db/migrations/0022_perf_indexes.sql` (SQL time is sub-millisecond).
- `GET /v1/search` calls the org-scoped `SECURITY DEFINER` function `vl_search`
  (`0023_search_function.sql`): a bounded recent-window probe walks the ordered
  indexes first and falls back to the GIN index only when the probe does not fill
  the page; ranking and `ts_headline` run only for the final page.
- Read routes use pooled tenant connections (`pooled_tenant`). Session and API-key
  auth resolve user/org/membership (and key metadata) in one round trip after
  `set_org`, and `last_used_at` writes are throttled to at most once a minute per
  session/key.
- All measured p99s include authentication, JSON serialization and HTTP overhead,
  not just SQL time.

## Ingest latency

`scripts/loadtest.py --scenario ingest --rate 100 --duration 12 --workers 1 --decisions 100`:
12 batches of 1 trace event + 100 decision events, reconciled against the ledger
after each run.

| Run | p50 ms | p99 ms | Events acked | Decisions | Duplicates | Chain | Target p99 |
|---|---:|---:|---|---|---:|---|---:|
| 1 | 111.58 | 158.16 | 1212/1212 | 1200/1200 | 0 | OK | < 300 ms **Met** |
| 2 | 96.14 | 138.39 | 1212/1212 | 1200/1200 | 0 | OK | < 300 ms **Met** |
| 3 | 96.14 | 128.88 | 1212/1212 | 1200/1200 | 0 | OK | < 300 ms **Met** |

What changed in M5.5:

- Ingest runs on a pooled tenant connection.
- Payload objects are written in one batch (`LocalFSStore.put_many_or_verify`):
  files are written concurrently with per-file fsync, verified for write-once
  reuse, and each parent directory is fsynced once. The batch write runs in a
  worker thread concurrently with the ledger/projection inserts on the database
  connection; either failing rolls back and acknowledges nothing.
- Ledger events, decision projections and encryption keys are inserted with
  batched `unnest`/`jsonb_to_recordset` statements instead of row-by-row
  round trips; metrics increment only after commit.
- SDK redaction adds `lru_cache` for sensitive-key checks, combines API-key
  regexes and cheap substring/digit probes before expensive recognizers.

M4.8's sustained multi-worker burst and 24 h soak were not rerun in M5.5; the
local 500 ev/s target remains unproven and the 24 h soak remains a follow-up.

## Guardrail evaluation

`POST /v1/policies/evaluate` on a restarted clean server:

| Scenario | Requests | p50 ms | p95 ms | p99 ms | Errors | Status |
|---|---:|---:|---:|---:|---:|---|
| 50 req/s × 2 workers, 5 s (run 1) | 461 | 7.82 | 11.85 | 14.71 | 0 | **Met** (< 50 ms p99) |
| 50 req/s × 2 workers, 5 s (run 2) | 482 | 11.59 | 16.27 | 19.32 | 0 | **Met** |
| 50 req/s × 2 workers, 5 s (run 3) | 475 | 12.19 | 19.71 | 30.65 | 0 | **Met** |
| Stress 4 workers × 50 req/s (run 1) | 934 | 10.09 | 25.58 | 27.97 | 0 | **Met** |
| Stress 4 workers × 50 req/s (run 2) | 905 | 12.44 | 27.38 | 30.89 | 0 | **Met** |

What changed in M5.5:

- API-key auth resolves the key, org display fields, creator and throttled
  `last_used_at` touch in a single query after `set_org`, on one pooled
  connection shared by evaluation and its audit write.
- Rate-limit counters are upserted in one statement for all buckets in
  deterministic key order; hot-path counters use `durable=False`
  (`SET LOCAL synchronous_commit = off`) because they are best-effort. Login
  limits remain durable.

The stress runs reached ~185 req/s on one process; governance-audit recording
under the advisory lock emitted 15 audit-timeout warnings across all evaluate
runs at that saturation. The response action and latency budget are unchanged
when audit recording times out (failures increment the audit-failure counter and
return, consistent with the bounded hot-path design).

## Checkpoint and export jobs

| Operation (100,000 events) | Run 1 | Run 2 | Run 3 | Target | Status |
|---|---:|---:|---:|---:|---|
| `checkpoint_stream` (0 → 100,000) | 0.54 s | 0.53 s | 0.52 s | Checkpoint lag p95 < 5 min, p99 < 15 min | **Met** |
| `export.build` (`evidence_bundle`) | 17.37 s | 17.02 s | 16.48 s | Export p95 < 5 min | **Met** |
| Bundle ZIP size | 6.76 MB | 6.76 MB | 6.75 MB | — | — |

Checkpoint lag is bounded by the scheduler cadence (10 s), the checkpoint
eligibility interval (`checkpoint_interval_seconds = 60`) plus the stream work
above: a single 100k-event stream costs ~0.5 s to checkpoint, leaving wide
margin against the 5 min / 15 min lag objectives. Export p95 across the three
runs is ~17.0 s against the 5 min target; the worker job self-verifies the bundle
before marking it ready.

## Web bundle, cache headers and Lighthouse

- Initial JS: **216.25 kB gzip** (`dist/assets/index-*.js`, 772.62 kB raw),
  within the ≤ 250 kB gzip budget. The lazy `ReasoningTab` route chunk is
  88.84 kB gzip and is not part of the initial load; initial CSS is 7.49 kB gzip.
- `deploy/nginx.conf` now enables gzip for text/CSS/JS/JSON/XML/SVG, serves
  content-hashed `/assets/` with `Cache-Control: public, max-age=31536000, immutable`,
  makes `index.html` `no-cache, no-store, must-revalidate`, and caches
  `/favicon.svg` for 1 day.
- Lighthouse 13.9.1 (headless Playwright Chromium, mobile defaults, production
  build via `vite preview`, demo Acme AI org authenticated where required):

| Page | Performance | Accessibility | LCP | TBT | CLS |
|---|---:|---:|---:|---:|---:|
| `/login` | 100 | 100 | 0.8 s | 10 ms | 0 |
| `/` (overview) | 94 | 100 | 3.0 s | 100 ms | 0.032 |
| `/decisions` | 100 | 100 | 0.8 s | 90 ms | 0.007 |
| `/policies` | 100 | 100 | 0.8 s | 40 ms | 0 |
| `/integrity` | 100 | 100 | 0.8 s | 70 ms | 0.019 |

All core pages meet the M5.5 Lighthouse ≥ 90 performance/accessibility target.
The overview's simulated-mobile LCP (3.0 s) is dominated by initial-bundle
parse/eval under Lighthouse's 4× CPU + slow-4G simulation; the §12.3 < 2.0 s
LCP/INP reference-dataset target is still tracked for RUM verification and
further route-level code splitting. The setup-status card now reserves its
loading height (CLS reduced from 0.297 to 0.032) and the mobile brand link has an
accessible name (accessibility 95–97 → 100 across pages).

## Remaining SLO gaps

These are not regressions and are intentionally tracked rather than claimed:

- 24 h soak at 250 ev/s and 1,000 ev/s burst (harness supports them; not run here).
- Sustained local 500 ev/s throughput (M4.8 measured 82 ev/s flat under
  concurrency; M5.5 addressed per-request latency and batch writes but did not
  re-run the sustained high-concurrency capacity test).
- Web LCP/INP on reference RUM data (see Lighthouse note above).
- Ingest availability over a month, SSE freshness, nightly continuous
  verification, and restore-drill RPO/RTO (restore drill was exercised in M4.9
  with an 8 s RTO).