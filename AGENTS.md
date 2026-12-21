# AGENTS.md

Universal instructions for **any** AI coding agent or provider (Claude Code, Codex, OpenCode, Cursor, Gemini CLI, …) and human contributor working in this repository. The repository is the single source of truth; do not rely on chat history or provider-specific memory.

## Read first (in order)

1. [`docs/HANDOFF.md`](docs/HANDOFF.md) — current state, last commit, next task, known issues, session protocol.
2. [`docs/TRACKER.md`](docs/TRACKER.md) — the living checklist. Find the first `[~]` task, otherwise the first `[ ]` task in the current milestone.
3. [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) — code, SQL, API, security, testing, git rules.
4. The relevant section of [`docs/DESIGN.md`](docs/DESIGN.md) for that task (the authoritative design).
5. [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) for task dependencies and acceptance criteria.

## Work protocol

1. Check `git status`; the tree must be clean before starting. If it is not, record it in `HANDOFF.md` before touching anything.
2. Claim the task by changing `[ ]` to `[~]` in `docs/TRACKER.md`.
3. Implement exactly what the task and its DESIGN section specify — no silent scope creep, no weakening of invariants I1–I8.
4. Add/run the acceptance tests. Tick `[x]` only when the acceptance command passes; put `Verify: <command/test>` in the commit message.
5. Update `docs/HANDOFF.md` (session log, next task, blockers, decisions).
6. Commit with Conventional Commits (`type(scope): summary`, body, `Refs: Mx.y`, `Verify: ...`) and push to `origin` immediately. Parallel work: branch `feat/<task-id>-<slug>`, open a PR, never push broken code to `master`.
7. If you stop mid-task: commit to `wip/<task-id>-<slug>`, push the branch, and document exact state and next command in `HANDOFF.md`.

## Non-negotiables

- **No Docker, no broker, no LLM key required** for local dev/tests/CE. Local PostgreSQL 18 runs on `127.0.0.1:55432`; web is Vite; jobs are Postgres; LLM default is `none` (deterministic template explainer).
- **Zero fake green:** no hard-coded metrics, no fabricated explanations or scores, no skipped tests counted as passing, no ticking tracker boxes without evidence.
- **Security:** no secrets, `.env`, keys, real PII or customer data in git; every privileged action is ledgered; every route declares a server-side permission; parameterized SQL only; evidence sent to LLMs is untrusted data with no tools.
- **Provider neutrality:** LLM provider code lives only in adapters; switching providers changes config/metadata only (invariant I7). Do not introduce provider-specific fields into ledger envelopes, API responses or UI.
- **Ledger integrity:** do not change the canonical envelope, hash formula, Merkle/checkpoint spec, bundle format or verifier trust model without updating `DESIGN.md`, the ADR index, verifier tests and the tracker together.
- **Legacy v1** was removed in M0.9 and exists only in git history. Do not resurrect it; the v2 packages under `apps/` and `packages/` are the only code.
- **Git:** never force-push `master`; never commit `.pgdata/`, `.data/`, `.veritas/`, `.venv/`, `node_modules/` or secrets.

## Commands

`make bootstrap` · `make db` · `make migrate` · `make dev` · `make seed` · `make check` · `make test` · `make e2e` · `make bench` · `make load` · `make smoke` · `make reset`

Run `make help` for the current list. Targets for not-yet-built features print a message naming the milestone that adds them; until a target exists, the task's acceptance line in `TRACKER.md` is the command.

## When in doubt

- Design question → `docs/DESIGN.md`; if still ambiguous, choose the option that strengthens an invariant, record the choice in `HANDOFF.md`, and add an ADR entry if it is expensive to reverse.
- Blocked → write the blocker and what you tried in `HANDOFF.md`, commit the branch, and report it; do not silently work around a security or integrity control.
