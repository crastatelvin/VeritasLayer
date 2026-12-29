<div align="center">

<img src="docs/images/veritas-logo.png" alt="VeritasLayer logo" width="160"/>

# VeritasLayer

**Verifiable evidence for AI decisions.**

[![CI](https://github.com/crastatelvin/VeritasLayer/actions/workflows/ci.yml/badge.svg)](https://github.com/crastatelvin/VeritasLayer/actions/workflows/ci.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)

</div>

> **v2 rebuild status:** M0 foundations are complete and verified; the ledger, explainability and governance features are being built milestone by milestone. [`docs/TRACKER.md`](docs/TRACKER.md) is the single source of truth for what is done versus planned — nothing in this README claims unbuilt features.
>
> **Legacy v1 note:** the original v1 prototype (SQLite triggers + Gemini/ChromaDB demo) was removed from `master` in M0.9 and remains only in git history. Its claims are superseded by the v2 design. This repository is a ground-up rebuild under Apache-2.0.

---

## What VeritasLayer is

VeritasLayer is a verifiable evidence layer for AI decisions. It is designed around three pillars:

1. **Verifiable ledger.** Every decision, trace, span, policy evaluation, approval and data-lifecycle event is recorded in a hash-chained, signed ledger. Anyone can verify an export offline with `veritas-verify --trust <fingerprint>` — without trusting the VeritasLayer server.
2. **Evidence-grounded explainability.** Explanations cite evidence IDs, are checked for citation and schema validity, and abstain when the evidence is insufficient. The default provider is a deterministic template (`none`), so the product works with zero API keys; optional provider adapters (OpenAI, Anthropic, Google, OpenAI-compatible) sit behind a provider-neutral interface and never leak into the ledger, API contract or UI.
3. **Governance workflows.** CEL policy-as-code, approvals with separation of duties, incidents with regulatory clocks, a compliance center (EU AI Act, NIST AI RMF, ISO 42001, SOC 2 subset, Colorado AI Act), retention/legal hold/DSAR with crypto-shredding, RBAC and audit-of-auditors.

**What the ledger proves — and what it does not.** It proves that a recorded event existed in this exact form and has not been altered, reordered, removed or truncated since, that the checkpoint was signed by a pinned key, and that payloads match their committed hashes. It does **not** prove that an agent actually did what the payload says, that an LLM explanation is true, or that a human attestation was wise. The product never implies stronger guarantees than these. See [`docs/DESIGN.md`](docs/DESIGN.md) §5.9 and [`docs/security/THREAT_MODEL.md`](docs/security/THREAT_MODEL.md) §2.

---

## Status

| Milestone | State | Highlights |
|---|---|---|
| **M0 — Foundations** | ✅ done | uv workspace, local Postgres 18 + migration runner, API skeleton, test harness, web console skeleton, CI pipeline, verifier core, security docs, legacy v1 removed |
| **M1 — Verifiable ledger** | next | ledger schema/roles, crypto + object store, auth API, redaction, ingest, workers/checkpoints, query API, offline CLI, exports, tamper/fault suites, audit-of-auditors, web ledger flow |
| **M2 — Explainability + Python SDK** | planned | evidence packs, template explainer, LLM provider abstraction/adapters, verification/abstention pipeline, eval harness, Python SDK |
| **M3 — Governance workflows** | planned | policies (CEL), approvals, incidents, compliance center, data lifecycle (retention/legal hold/DSAR), exports/audit packets, search, real-time/webhooks, usage |
| **M4 — Enterprise hardening** | planned | RBAC matrix, MFA/SSO, OTLP ingest, TypeScript SDK, hardening, observability, load/fault harness, deployment/DR, security review |
| **M5 — Beta to GA** | planned | design partners, billing, email, onboarding, performance pass, launch gate, `v2.0.0` |

**What exists in the repository at M0**

- `apps/api` — FastAPI skeleton: typed `VERITAS_*` settings with production validation, JSON logging + request IDs, RFC 9457 `problem+json`, security headers, CORS allowlist, `/healthz`, `/readyz` (DB + migrations probe), `/metrics`, `/v1/version`.
- `packages/verifier` — offline verifier core: RFC 8785 JCS wrapper, `vl:event:v1` hash chain, RFC 6962/9162 Merkle tree with inclusion/consistency proofs, checkpoint hash/signature verification (Ed25519 / ECDSA P-256) with pinned trust anchors, bundle manifest/key schema and file digest verification. 79 tests including RFC vectors and Hypothesis mutation properties; 100% branch coverage on the verifier core.
- `packages/sdk-python` — package skeleton (the capture SDK arrives in M2.7).
- `packages/sdk-typescript` — `@veritaslayer/sdk` TypeScript SDK **alpha** (traces, spans, decisions, batching, retries, basic redaction; see its README).
- `apps/web` — React 19 + Vite 8 + strict TypeScript + Tailwind v4 console skeleton ("The Ledger" token layer, light/dark themes): overview with honest not-connected states, login placeholder, 404, `/design/tokens` token sheet. No fabricated metrics, no telemetry.
- `db/migrations/0001_identity.sql` — identity/tenancy schema (`orgs`, `users`, memberships, projects, environments, sessions, API keys) with RLS enabled and forced on all tenant tables.
- `.github/workflows/ci.yml` — backend (Postgres 18 service, ruff, mypy strict, pytest coverage, pip-audit), web (`npm ci`, typecheck, build, npm audit), full-history gitleaks and docs link check; actions pinned by commit SHA.

Only these M0 foundations are implemented. Everything else in the design is tracked in [`docs/TRACKER.md`](docs/TRACKER.md) and is not claimed as shipped until its box is ticked with verification evidence.

---

## Quickstart

**Prerequisites**

- Python 3.14 and [uv](https://docs.astral.sh/uv/) 0.14+ (the workspace pins `uv.lock`)
- Node.js 26 and npm
- PostgreSQL 18 server binaries (`initdb`, `pg_ctl`, `postgres`, `psql`) on `PATH`
- No Docker, no broker, no LLM API key required for local dev, tests or demo

```bash
git clone https://github.com/crastatelvin/VeritasLayer.git
cd VeritasLayer

make bootstrap   # uv sync --all-packages + npm install in apps/web
make db          # initialize (if needed) and start local PostgreSQL 18 on 127.0.0.1:55432
make migrate     # apply db/migrations
make db-roles    # create runtime/migration roles and grants
make check       # ruff + format + mypy + pytest with coverage + web typecheck/build
make dev         # API on :8000 and web console on :5173 (Ctrl-C stops both)
```

Open <http://127.0.0.1:5173> for the console (Vite proxies `/v1`, `/healthz` and `/readyz` to the API) and <http://127.0.0.1:8000/healthz> for the API health check. `make help` lists all targets.

Run the API and web in separate shells if you prefer:

```bash
make dev-api     # uvicorn with reload on 127.0.0.1:8000
make dev-web     # Vite dev server on 127.0.0.1:5173
```

Copy `.env.example` to `.env` only if you need to override defaults; `.env` is git-ignored and must never be committed. The local Postgres cluster lives in `.pgdata/` (git-ignored, loopback trust auth only); local key and object files live under `.data/` (git-ignored, keys `0600`). Production refuses debug mode, weak secrets, insecure cookies, `*` CORS and local key providers unless explicitly opted in.

---

## Repository layout

```
apps/
  api/                     # veritas_api: FastAPI app, settings, middleware, routes, tests
  web/                     # React 19 + Vite 8 + TypeScript strict console + design tokens
packages/
  verifier/                # veritas_verify: shared JCS/hash/Merkle/checkpoint/bundle library
  sdk-python/              # veritaslayer Python SDK
  sdk-typescript/          # @veritaslayer/sdk TypeScript SDK (alpha; M4.5)
db/
  migrations/              # PostgreSQL migrations (0001_identity.sql, ...)
  migrate.py               # idempotent migration runner
scripts/                   # pg.sh, dev.sh, check_docs_links.py
docs/
  DESIGN.md                # authoritative v2 design
  IMPLEMENTATION_PLAN.md   # milestones, tasks, dependencies, release flow
  TRACKER.md               # living checklist and evidence
  CONVENTIONS.md           # code, SQL, API, security, testing, git, provider-switch rules
  HANDOFF.md               # current state and resume protocol
  adr/README.md            # architecture decision index
  security/                # THREAT_MODEL.md, DATA_MAP.md
.github/workflows/ci.yml   # CI: backend, web, gitleaks, docs link check
```

---

## Documentation

- [`docs/DESIGN.md`](docs/DESIGN.md) — authoritative v2 design (architecture, ledger spec, features, UI/UX, security, scale, testing, business)
- [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) — milestones M0–M5 + M6, task breakdown, provider-switch protocol, release flow
- [`docs/TRACKER.md`](docs/TRACKER.md) — living checklist; a box is ticked only with passing acceptance evidence
- [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) — engineering, API, security, testing, git and provider-switch rules; CI required checks in §7.1
- [`docs/HANDOFF.md`](docs/HANDOFF.md) — current snapshot, session log and resume protocol for any human or coding agent
- [`docs/security/THREAT_MODEL.md`](docs/security/THREAT_MODEL.md) — trust boundaries, STRIDE + supply chain review, ledger abuse cases, OWASP LLM Top 10 mapping, residual risks
- [`docs/security/DATA_MAP.md`](docs/security/DATA_MAP.md) — data inventory, flows, storage, encryption, retention, legal hold, DSAR, sub-processors and residency
- [`docs/compliance/README.md`](docs/compliance/README.md) — SOC 2 Type I readiness pack (draft; not a certification), control narratives, evidence collection SOP, vendor register and pentest findings tracker
- [`docs/policies/README.md`](docs/policies/README.md) — security, access, change, incident, data protection, vendor, continuity and acceptable-use policies (drafts pending management approval)
- [`docs/legal/DPIA_TEMPLATE.md`](docs/legal/DPIA_TEMPLATE.md) — GDPR Art. 35 DPIA template (draft, pending counsel review) alongside the legal drafts
- [`docs/TRUST_CENTER.md`](docs/TRUST_CENTER.md) — published artefacts, explicit non-claims, data practices and contacts
- [`docs/adr/README.md`](docs/adr/README.md) — accepted architecture decisions and ADR policy
- [`AGENTS.md`](AGENTS.md) — universal instructions for any coding agent or provider
- [`apps/web/README.md`](apps/web/README.md) — web console commands, structure and design tokens

---

## Security and privacy (design summary)

- **Ledger integrity:** per-stream hash chains, signed Merkle checkpoints, pinned trust anchors, offline verification, append-only grants/triggers + RLS. See [`docs/DESIGN.md`](docs/DESIGN.md) §5 and [`docs/security/THREAT_MODEL.md`](docs/security/THREAT_MODEL.md).
- **Payload privacy:** redaction before storage (SDK + server), per-event AES-256-GCM keys wrapped by a tenant DEK wrapped by a KMS KEK, write-once object storage, crypto-shredding for retention/erasure with ledger tombstones; no plaintext payloads in Postgres or logs.
- **AI-specific safety:** evidence is untrusted data with no tools; strict JSON schema, citation checks, optional entailment verification and abstention; LLM output is derived, labelled and never authorizes or mutates state; provider-neutral adapters; zero-key template mode is the default and required for tests.
- **Privacy:** no selling of customer data, no training on customer data, no use of customer data to improve foundation models, no telemetry in the console. Full data map in [`docs/security/DATA_MAP.md`](docs/security/DATA_MAP.md).

Current status: only the M0 foundations above are implemented. Do not treat design controls as shipped until their tracker task is ticked with verification evidence.

---

## Working in this repository

1. Read [`AGENTS.md`](AGENTS.md), [`docs/HANDOFF.md`](docs/HANDOFF.md) and [`docs/TRACKER.md`](docs/TRACKER.md) before changing anything.
2. Claim the next task (`[ ]` → `[~]`), implement it with the tests in its acceptance line, run the acceptance check, tick `[x]` with verification evidence, update `docs/HANDOFF.md`, commit (`type(scope): summary`, `Refs: Mx.y`, `Verify: ...`) and push.
3. Never commit secrets, `.env`, keys, real PII or customer data; tests and seeds use synthetic fixtures only.
4. Required CI checks on `master`: `Backend (Python 3.14)`, `Web (Node 26)`, `Secret scan (gitleaks)`, `Docs link check` (see [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) §7.1).

---

## License

Licensed under the [Apache License, Version 2.0](LICENSE). The v1 README previously claimed MIT without a license file; the v2 rebuild corrects this to Apache-2.0.
