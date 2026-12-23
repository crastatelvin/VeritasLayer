# Scaling and performance measurements

Measured results for the M4.8 load/soak/fault harness (`scripts/loadtest.py`) and
microbenchmarks (`scripts/bench.py`), compared with the targets in
[DESIGN §12](./DESIGN.md#12-performance-reliability-and-scale). Numbers are from a
single developer machine and are **not** the GA reference deployment; they are
recorded here so regressions are visible and misses are explicit.

## Reference environment

| Field | Value |
|---|---|
| Date | 2026-12-23 |
| Machine | Linux dev workstation, 6 logical cores (`nproc`) |
| Python | 3.14.10 (`.venv`) |
| API | uvicorn, single process (one run also used `--workers 4`) |
| Database | local PostgreSQL 18 on `127.0.0.1:55432`, `veritas_dev` |
| Object store / keys | local filesystem (`.data`), local file key provider |
| Web / rate limits | defaults (`rate_limit_api_per_min=6000`) |

Reproduce:

```bash
make db && make migrate && make db-roles
make dev-api                                  # or: uvicorn ... --workers 4
uv run python scripts/bench.py
uv run python scripts/loadtest.py --scenario ingest --rate 400 --duration 8 --workers 8 --decisions 4
uv run python scripts/loadtest.py --scenario soak --rate 100 --duration 15 --workers 4 --decisions 10
uv run python scripts/loadtest.py --scenario ingest --rate 100 --duration 8 --fault-rate 0.2
uv run python scripts/loadtest.py --scenario evaluate --rate 50 --duration 5 --workers 2
uv run python scripts/loadtest.py --scenario sse --clients 3 --duration 5
```

`--json` prints machine-readable results. Each ingest run creates a fresh org,
reconciles acknowledged events against the ledger, and verifies every agent
stream's hash chain.

## Microbenchmarks (200 iterations)

| Benchmark | ops/s | p50 ms | p99 ms |
|---|---:|---:|---:|
| JCS canonicalize | 30,712 | 0.032 | 0.038 |
| event hash (SHA-256) | 17,857 | 0.055 | 0.063 |
| AES-256-GCM encrypt | 303,891 | 0.003 | 0.006 |
| AES-256-GCM decrypt | 349,520 | 0.003 | 0.004 |
| Ed25519 sign | 21,265 | 0.044 | 0.055 |
| Ed25519 verify | 7,618 | 0.131 | 0.173 |
| Merkle root (10k hashes) | 32 | 30.834 | 33.280 |
| Merkle inclusion proof | 60 | 16.848 | 18.283 |
| Merkle verify inclusion | 39,860 | 0.025 | 0.032 |
| HMAC webhook sign | 272,591 | 0.004 | 0.006 |
| HMAC webhook verify | 187,090 | 0.004 | 0.023 |
| TOTP generate / verify | 112,037 / 96,845 | 0.008 / 0.010 | 0.034 / 0.024 |

The primitives are not the bottleneck: crypto work is microseconds per event.

## Ingest scenarios

Each batch is a trace event plus N decision events.

| Scenario | Batch | Workers | Concurrency | p50 | p95 | p99 | Events acked | Achieved ev/s | Reconciliation |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Burst, no faults | 5 | 8 | 8 | 731 ms | 1.52 s | 2.09 s | 425 | 48.7 | 425/425, 0 dup, chain OK |
| Burst, 41-event batches | 41 | 4 | 4 | 1.96 s | 3.42 s | 3.42 s | 779 | 82.2 | 779/779, 0 dup, chain OK |
| Burst, 41-event batches | 41 | 16 | 16 | 5.91 s | 11.9 s | 13.5 s | 1,271 | 82.0 | 1271/1271, 0 dup, chain OK |
| Same, API `--workers 4` | 41 | 4 | 4 | 1.94 s | 3.01 s | 3.01 s | 779 | 82.3 | 779/779, 0 dup, chain OK |
| Soak, 15 s | 11 | 4 | 4 | 671 ms | 858 ms | 1.35 s | 1,012 | 64.8 | 1012/1012, 0 dup, chain OK |
| Fault injection (20% lost responses) | 5 | 2 | 2 | 198 ms | 444 ms | 1.74 s | 315 | 38.4 | 315/315, 252/252 decisions, 0 dup, chain OK |

The fault run is the exactly-once check: 17 injected lost responses were retried
with the same `Idempotency-Key`, and the ledger contains exactly the acknowledged
events and decisions, with a valid chain.

## Evaluate and SSE

| Scenario | Requests | p50 | p95 | p99 | Errors |
|---|---:|---:|---:|---:|---:|
| `POST /v1/policies/evaluate` (50 req/s × 2 workers, 5 s) | 440 | 21.3 ms | 26.5 ms | 41.0 ms | 0 |
| SSE, 3 clients, 5 s | 9 frames received | — | — | — | 0 |

## Against the DESIGN targets

| Target (DESIGN §12) | Result | Status |
|---|---|---|
| Guardrail evaluation p99 < 50 ms | 41.0 ms | **Met** locally |
| Zero acknowledged-event loss, zero duplicates, valid chain | 6/6 ingest runs reconciled exactly, chains valid | **Met** |
| Local benchmark: 500 ev/s sustained on 6 cores | best 82 ev/s | **Missed** (see below) |
| Ingest ack p99 < 300 ms (batch of 100) | p50 ≥ 670 ms, p99 1.3–13.5 s under concurrency | **Missed** on this setup |
| 24 h soak at 250 ev/s + 1 h burst at 1,000 ev/s | only a 15 s soak / short bursts run | **Not run** |

## Analysis and remediation

**Throughput is flat as concurrency rises.** Going from 4 to 16 concurrent
41-event batches, and from one to four uvicorn workers, leaves throughput at
~82 ev/s while p50 latency grows from 2 s to 5.9 s. That is serialization, not CPU
saturation (crypto is microseconds per event). The only organization-wide lock in
the ingest transaction is the `usage_meters` row updated by
`record_ingest_usage` (M3.12): every ingest for an org contends on that one row.

Remediation, in priority order:

1. **Decouple metering from ingest.** Write a usage delta to a queue/outbox (or an
   append-only sharded counter) and roll it up in the worker, or shard the meter
   by hash of event id. Keep the hard cap check cheap (approximate counter with a
   periodic exact reconciliation) so it still returns 402 without dropping data.
2. **Batch the per-event writes.** Payload objects are fsynced one event at a
   time and projections are inserted row by row. Batch object writes and use
   `executemany`/`COPY` for projections.
3. **Measure the reference deployment.** These numbers are a 6-core laptop with a
   local Postgres and filesystem object store. The GA target is documented for
   the reference deployment; re-run the same harness there before publishing
   capacity numbers.
4. **Run a real 24 h soak.** The harness supports it
   (`--scenario soak --rate 250 --duration 86400`); it was not run here. A short
   soak already reconciles exactly, so the remaining risk is resource growth
   (connections, object count, table bloat), which a long run would expose.

The local `500 ev/s` target is therefore **not met** by this single-process
implementation in this environment. The zero-loss and guardrail-latency
invariants are met.
