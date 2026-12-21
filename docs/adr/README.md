# Architecture Decision Records — Index & Policy

**Status:** Accepted decisions for v2.0 · **Date:** 2026-12-21

This directory records decisions that are expensive to reverse. For v2.0 the accepted record is the index below, which mirrors [`../DESIGN.md`](../DESIGN.md). A decision that changes after implementation starts must add a new numbered ADR file using the template at the bottom; superseded entries are marked and never deleted.

| ADR | Decision | Status | Rationale (short) | Consequences |
|---|---|---|---|---|
| 0001 | **Modular monolith** (one Python codebase; `vl-api` + `vl-worker` processes) over microservices | Accepted | Small team, strong transactional boundaries, easy self-hosting; no distributed transactions for ingest | Modules split only when a measured bottleneck demands it; no network calls inside request path beyond DB/object store |
| 0002 | **PostgreSQL 18 as system of record, queue, rate limiter and search** | Accepted | Verified available; RLS, advisory locks, `SKIP LOCKED`, partitions, FTS, pgvector cover v2.0 needs with no broker | Ledger and jobs share one durability domain; ClickHouse/archive added only at measured scale thresholds |
| 0003 | **Canonical event hashing:** RFC 8785 JCS + `SHA-256("vl:event:v1\n" \|\| prev_hash \|\| JCS(event))` per stream | Accepted | Deterministic, domain-separated, simple to reimplement in any language | Any change requires new `spec_version`; verifier and server share one library |
| 0004 | **Per-stream hash chain + RFC 6962/9162 Merkle checkpoints signed by Ed25519/ECDSA with pinned trust anchors** | Accepted | Tamper-evident without blockchain; offline verification; external anchoring optional | Checkpoint worker, key rotation and trust-anchor distribution are product features; verifier must reject unpinned keys by default |
| 0005 | **WORM payload storage + per-event key encryption + crypto-shredding tombstones** | Accepted | Resolves immutability vs GDPR erasure; payload confidentiality; exact retention | Per-event key row per event; S3 Object Lock in prod, LocalFS is tamper-evident only; restore procedures must replay key destruction |
| 0006 | **Acknowledge ingest only after payload write + chained ledger transaction commit** (no async sequencer window) | Accepted | Closes acknowledged-but-unchained loss window; retries idempotent | Per-stream advisory lock serializes writers to one stream; batches + many streams for throughput |
| 0007 | **Evidence-grounded explainability with observed/inferred/attested provenance, mandatory citations, verification, abstention, and deterministic template fallback** | Accepted | Honest about what can be known; avoids fabricated "internal monologue" and fake scores; works with zero keys | LLM output is always a derived, versioned, labelled artifact; no LLM decisions in policy/authz |
| 0008 | **Provider-neutral LLM interface; `none` default; switching is configuration only** | Accepted | Customer choice, data residency, cost control, vendor outage resilience; invariant I7 | Adapters isolated; golden eval gates per provider; stored artifacts never migrated on switch |
| 0009 | **Policy-as-code in CEL with versioning, simulation, two-person activation, fail-open/closed per policy** | Accepted | Deterministic, sandboxed, testable; avoids Python `eval` and OPA sidecar latency | Policy actions advisory to caller in v1; hot path must record evaluation with bounded latency |
| 0010 | **Multi-tenancy: `org_id` RLS + query-layer scoping + app role without BYPASSRLS, migration role separate** | Accepted | Defense in depth; generated route × role × tenant tests catch mistakes | Every new tenant table needs RLS policy + tests; silo option uses same code with separate DB |
| 0011 | **Frontend: React 19 + Vite 8 SPA + TS + Tailwind v4 + Radix + own design system** (rejected Next.js) | Accepted | Authenticated console needs no SSR; static build is simpler to self-host; matches verified Node 26 toolchain; avoids extra server runtime | Marketing/docs site static separately; no server-side rendering in v2.0 |
| 0012 | **Own identity module: Argon2id, opaque sessions, hashed scoped API keys, TOTP, OIDC SSO; SAML/SCIM P1** | Accepted | Self-hostable CE without per-MAU tax or mandatory external IdP; full audit events | More auth code to test; OIDC implemented M4, SAML/SCIM M6 |
| 0013 | **Local-first dev/CE with no Docker, no broker, no keys required; production adds S3 Object Lock + KMS** | Accepted | Ground truth environment has no Docker and no keys; every feature must be provable cleanly | LocalFS/local keys are documented as tamper-evident/dev-only; production refuses local keys unless explicitly allowed |
| 0014 | **Jobs via Postgres `jobs` table + leases + LISTEN/NOTIFY wake-up; SSE cursor reads from DB** | Accepted | Durable, no broker, notifications never carry state; reconnect replay is lossless | Notification loss is harmless; long-running workflows use job state, not in-memory timers |
| 0015 | **Open-core Apache-2.0 (SDKs, verifier, CE core) + commercial cloud/enterprise features** | Accepted | Trust requires open verifier and SDK; monetization via scale, governance packs, enterprise controls, support | README license corrected to Apache-2.0; enterprise feature gating must not cripple core ledger/verification |
| 0016 | **Repository-local continuity protocol (`AGENTS.md`, `HANDOFF.md`, `TRACKER.md`, `CONVENTIONS.md`) for provider-neutral execution** | Accepted | Work must survive switching coding providers/agents and sessions; no chat-history dependency | Every session updates handoff + tracker; continuity check script added in P1 |
| 0017 | [**Checkpoint Merkle tree heads are cumulative stream prefixes**](./0017-checkpoint-tree-heads.md) (RFC 6962 tree over `1..to_seq`) | Accepted | Range-only roots cannot support the RFC 9162 consistency proofs the design promises; cumulative heads are the transparency-log standard | Proofs use `index = seq - 1`, `tree_size = to_seq`; `from_seq`/`event_count` stay range metadata; frontier optimization deferred to measured scale |

---

## Adding or changing an ADR

1. Copy the template into `NNNN-short-title.md` with the next number.
2. Set status `Proposed`; link it from this index and from `DESIGN.md` where relevant.
3. On acceptance, change to `Accepted`, update `DESIGN.md`, `TRACKER.md` if scope changes, and record it in `HANDOFF.md`.
4. To supersede, add a new ADR and mark the old one `Superseded by NNNN`.

## Template

```markdown
# NNNN — Title

- **Status:** Proposed | Accepted | Superseded by NNNN
- **Date:** YYYY-MM-DD
- **Deciders:** names

## Context
What problem or force requires a decision?

## Decision
What we will do.

## Alternatives considered
Options rejected and why.

## Consequences
Positive, negative, follow-ups, tests/invariants affected.
```
