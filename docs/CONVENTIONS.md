# VeritasLayer v2 — Engineering Conventions

**Status:** Active · **Applies to:** every human and every coding provider/agent
**Read with:** [`DESIGN.md`](./DESIGN.md) · [`IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) · [`TRACKER.md`](./TRACKER.md) · [`HANDOFF.md`](./HANDOFF.md)

These rules exist so that any contributor — regardless of which AI provider or tool they use — produces code that looks, tests and commits the same way.

---

## 1. Golden rules

1. **The repo is the only memory.** Decisions, status, commands and next steps live in `docs/`. If it is not in the repo, it did not happen.
2. **Never fake green.** No hard-coded scores, no mocked production data, no silently skipped checks, no `# type: ignore` without a comment, no `pass` in tests that should assert. If something is not done, leave it `[ ]`/`[~]`.
3. **No secrets or PII in git.** No `.env`, keys, tokens, real customer data, or screenshots of real data. Use `.env.example` and synthetic seeds.
4. **Every privileged action is ledgered.** New routes that read sensitive data or change governance state must emit an `access.logged` or domain ledger event and declare a permission.
5. **Every bug fix gets a regression test.** Every invariant gets a property test.
6. **Small commits, pushed continuously.** If work is interrupted, commit to a `wip/<task>` branch and update `HANDOFF.md`.
7. **Zero-key, no-Docker local path stays green.** CI and local `make check` must never require an LLM key or Docker.

---

## 2. Python

- **Version:** 3.14; `uv` workspace; single `uv.lock`; add dependencies with `uv add` (never hand-edit lockfiles).
- **Style:** `ruff format` + `ruff check` (line length 100, target py314, rules `E,F,I,UP,B,SIM,ASYNC,RUF,S` with documented ignores). `mypy --strict` for `veritas_api` domain modules, `veritaslayer`, and `veritas_verify`.
- **Typing:** all public functions and Pydantic models typed; no untyped `dict` crossing module boundaries (use TypedDict/Pydantic/dataclass); `Any` requires a comment.
- **Async:** API and DB paths are async; never call blocking I/O (including `requests`, `time.sleep`, sync SDK HTTP) in async functions — use `httpx.AsyncClient`, `asyncio.sleep`, `asyncio.to_thread` for unavoidable blocking work. The SDK supports both sync and async explicitly.
- **Errors:** domain exceptions (`NotFound`, `Forbidden`, `Conflict`, `ValidationError`, `RateLimited`, `ProviderUnavailable`) mapped to RFC 9457 responses in one exception handler. Never leak stack traces or SQL to clients.
- **Settings:** one `Settings` class (`pydantic-settings`) reading `VERITAS_*`; no `os.environ` scattered in modules; production validation at boot.
- **Logging:** `structlog`-style JSON or stdlib JSON formatter with `request_id`, `org_id`, `user_id`/`key_id`, `route`, `status`, `latency_ms`; never log payloads, Authorization headers, cookies, tokens or raw keys. Use a `scrub()` helper for exceptions.
- **Database:** raw SQL with psycopg3 and named parameters (`%(name)s`), never string interpolation; every tenant query runs inside `with tenant_tx(org_id) as tx:` which sets `app.org_id`; repositories are the only place SQL lives. Migrations are numbered SQL files, forward-only, idempotent, tested from empty and previous release.
- **IDs:** prefixed ULIDs (`org_`, `usr_`, `prj_`, `env_`, `agt_`, `trc_`, `spn_`, `dec_`, `evt_`, `ckp_`, `exp_`, `pol_`, `apv_`, `inc_`, `dsar_`, `job_`, `key_`, `ev_` for evidence items). Timestamps are timezone-aware UTC.
- **Docstrings:** module + non-obvious functions; explain invariants and failure modes, not line-by-line narration.
- **Imports:** absolute within package; no circular imports between domain modules (enforced by review; `lint-imports` P1 if needed).

---

## 3. Frontend (TypeScript / React)

- **Strict TypeScript** (`strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`); no `any` without justification; Zod validation at API boundaries where responses are consumed.
- **Structure:** `src/routes`, `src/features/<area>`, `src/components/ui` (design-system primitives), `src/lib` (api client, formatting, auth), `src/styles` (tokens). Feature code never imports another feature's internals.
- **Data fetching:** TanStack Query for server state; typed `fetch` wrapper (`src/lib/api.ts`) attaches CSRF header for cookie mutations, parses RFC 9457 errors into `ApiError`, and never stores tokens in `localStorage`.
- **Design system:** use tokens (`bg-surface`, `text-ink`, `border-hairline`, …) — no hard-coded hex values in components; provenance chips (`Observed`, `Inferred`, `Attested`) are shared components; status always has icon/text, not color alone.
- **Accessibility:** semantic HTML, labelled inputs, focus management in dialogs, keyboard handlers for custom widgets, `aria-live` for live updates, respect `prefers-reduced-motion`. Every new screen has an axe check in Playwright.
- **No HTML injection:** never `dangerouslySetInnerHTML`; evidence content is rendered as text/JSON viewer.
- **Real-time:** SSE via fetch stream, cursor-based; UI dedupes by `event_id`; no optimistic state that cannot be reconciled by a server event.
- **Testing:** Vitest + Testing Library for components/hooks; Playwright for journeys; no snapshot tests of entire pages (visual regression P1).
- **Bundle discipline:** route-level code splitting; initial JS ≤ 250 KB gzip; no new heavy dependency without noting size impact in the PR.

---

## 4. API conventions

- Base `/v1`; JSON only; `Content-Type: application/json`; errors `application/problem+json` with stable `code`.
- Resource IDs are opaque strings; clients never parse ULIDs.
- List endpoints: `limit` (default 50, max 200), `cursor` (opaque), response `{items, next_cursor}`; filters are explicit query params; no offset pagination on large tables.
- Idempotency: `Idempotency-Key` header on `POST /v1/ingest` (required), optional on exports/approvals; server stores request hash + response.
- Auth: API keys `Authorization: Bearer vl_...`; browser sessions via cookie + `X-VL-CSRF`; SSE via cookie or bearer (never query-string secrets).
- Permissions: every route declares `Depends(require("permission"))`; the authz matrix generator fails CI if a route lacks a declaration.
- Validation: Pydantic v2 strict models; unknown fields rejected on ingest/security-sensitive endpoints; body limits enforced before parsing large payloads.
- OpenAPI 3.1 generated and committed at `docs/openapi.json` from M1 onward; PRs with API changes must update it (CI diff).
- Versioning: additive changes within `/v1`; breaking changes require `/v2`; deprecation headers + changelog.

---

## 5. Security rules

- Parameterized SQL only; no shell execution with user input; no `eval`/`exec` (policy engine uses CEL).
- Outbound HTTP only through `safe_http` helper (scheme allowlist, DNS resolve + private-IP block, no redirects, timeouts) — applies to webhooks and future OIDC discovery.
- File paths from user input are never used directly; object keys are generated from IDs/hashes.
- Crypto: only `cryptography` primitives and the shared `veritas_verify` canonical/hash/Merkle code; never invent algorithms; AES-GCM nonces are random 96-bit and never reused with the same key; AAD is bound as specified.
- Keys: never commit, never log, never return full API/provider keys; show prefix + last 4 only; hash API keys with server pepper; encrypt provider keys with tenant KEK.
- Redaction: runs client-side and server-side; new recognizers require corpus tests (positive + negative); JSON-context tests are mandatory.
- LLM: evidence is untrusted; no tools; output schema validated; no LLM output is executed or used for authorization/policy decisions.
- Dependencies: license allowlist (MIT, Apache-2.0, BSD, ISC, PSF; copyleft requires approval); pin GitHub Actions by commit SHA; `pip-audit`/`npm audit` high/critical fail CI; new dependencies noted in PR with reason.
- Report vulnerabilities to `security@veritaslayer.dev` (placeholder until domain is live; update in M5).

---

## 6. Testing rules

- Test names describe behavior: `test_ingest_retry_with_same_key_returns_original_receipts`.
- Every endpoint has success, validation, authz, and cross-tenant tests. Every ledger/verifier change runs the tamper suite.
- Property tests use Hypothesis with explicit examples for known edge cases; no unbounded `st.text()` in slow suites (use `max_size`).
- Integration tests use the real local Postgres test database (`veritas_test`) with a clean schema per session and transaction rollback or truncation per test; never SQLite for production paths.
- Time is injectable (`clock` dependency) for SLA, retention, clock-skew tests; tests never sleep for long durations.
- LLM tests: mock HTTP servers for adapter contract tests; live tests are `@pytest.mark.live` and skipped without keys; golden eval fixtures are deterministic.
- Coverage: ≥ 85% on `apps/api` domain, 100% branch on `packages/verifier` core.
- A flaky test is fixed or quarantined with an issue link in the same PR; never `@pytest.mark.skip` without a reason string.

---

## 7. Git, branches and commits

- **Default branch:** `master` (remote default). It must always be green and deployable.
- **Branch names:** `feat/<task-id>-<slug>`, `fix/<task-id>-<slug>`, `docs/<slug>`, `wip/<task-id>-<slug>`, `release/vX.Y.Z`.
- **Commit format (Conventional Commits):**

```
<type>(<scope>): <imperative summary ≤ 72 chars>

<body: what changed and why, acceptance/verification evidence>

Refs: M1.6
```

Types: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `chore`, `ci`, `build`, `security`. Scopes: `api`, `web`, `sdk`, `verifier`, `ledger`, `explain`, `policy`, `compliance`, `infra`, `docs`, `tracker`.

- **Atomic commits:** one logical change; do not mix refactor + feature + docs unless they are inseparable. Tracker + handoff update may be a second commit in the same push.
- **Push:** `git push -u origin <branch>` immediately after a green commit; solo flow pushes `master`, parallel flow opens a PR. Never force-push `master` or a shared branch. Rebase feature branches on `master` before merge.
- **Commit trailer:** include `Refs: <task-id>` and, for completed tasks, `Verify: <command or test>`.
- **Pre-commit (P1):** local hook running ruff + gitleaks; not a substitute for `make check`.
- **Never commit:** `.env`, `.pgdata/`, `.data/`, `.veritas/`, `.venv/`, `node_modules/`, spool DBs, coverage artifacts, real data, keys.

### 7.1 CI required checks

Workflow: `.github/workflows/ci.yml` (runs on every push to `master`, every pull request, and manual dispatch). GitHub Actions are pinned by commit SHA; dependencies are audited on every run.

| Check (job name) | What it runs |
|---|---|
| `Backend (Python 3.14)` | `uv sync --all-packages --frozen`, `ruff check`, `ruff format --check`, `mypy` (strict), `pytest --cov` against a `pgvector/pgvector:pg18` service on `127.0.0.1:55432`, `pip-audit --skip-editable` |
| `Web (Node 26)` | `npm ci`, `npm run typecheck`, `npm run build`, `npm audit --audit-level=high` in `apps/web` |
| `TypeScript SDK (Node 26)` | `npm ci`, `npm run typecheck`, Vitest and `npm run build` in `packages/sdk-typescript` |
| `Secret scan (gitleaks)` | Full-history gitleaks scan with `.gitleaks.toml` (documentation placeholders allowlisted only) |
| `Docs link check` | `python3 scripts/check_docs_links.py` — relative Markdown links and heading anchors |

Branch protection for `master` is **enabled** (2027-01-01): it requires these five checks with strict up-to-date branches and blocks force-pushes and branch deletion. Pull-request review is intentionally not required so the solo direct-push flow keeps working; direct pushes are still allowed only with a green local `make check` and the CI run verified after push.


---

## 8. Provider switching — implementation checklist

### 8.1 Adding or changing an LLM provider adapter

1. Implement `LLMProvider` in `veritas_api/explain/providers/<name>.py`; no provider-specific imports outside this file.
2. Map request to provider wire format; map response to `LLMResponse` (`text`, `parsed`, `provider`, `model`, `usage`, `finish_reason`, `provider_request_id`, `latency_ms`).
3. Add a mock HTTP server fixture reproducing success, 429, 5xx, timeout, malformed JSON, schema mismatch, and context-overflow responses.
4. Add the provider to config parsing, capability registry, and `auto` selection rules (requires passing eval status).
5. Run `pytest packages/.../test_providers.py` (no key) and, with a key, `scripts/eval_explanations.py --provider <name>`; record the eval report path in `HANDOFF.md`.
6. Never add provider fields to ledger envelopes, API responses, or UI components; only artifact metadata (`provider`, `model`) is allowed.
7. Update `DESIGN.md` §9.3 if behavior changes and add an ADR entry if the interface changes.

### 8.2 Switching coding providers/agents mid-project

1. Read `HANDOFF.md`, `TRACKER.md`, `CONVENTIONS.md`, task's DESIGN section, `AGENTS.md`.
2. Run `make bootstrap` (if fresh), `make db`, `make check`; if something fails before you changed anything, record it in `HANDOFF.md` and fix it as the first task.
3. Claim the next task (`[~]`), work on a branch if parallel, run its acceptance command, update tracker + handoff, commit, push.
4. Do not use provider-specific hidden state, chat history, or uncommitted scratch files as inputs; if you need context, add it to `HANDOFF.md` or the design docs.
5. If you must change a locked decision, edit `DESIGN.md` + `docs/adr/README.md` and note it in `HANDOFF.md`; do not silently diverge.

---

## 9. Definition of done (repeat of DESIGN §17.1)

Code implements the design; acceptance tests exist and pass; error/edge states handled; authz + ledger events included where relevant; docs/OpenAPI/tracker/handoff updated; no secrets/PII; `make check` green; conventional commit pushed to `origin`. Tracker ticked only with verification evidence.
