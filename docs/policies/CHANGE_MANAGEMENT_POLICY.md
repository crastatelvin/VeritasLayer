# Change Management Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Engineering (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual and after a material release-process change |
| Scope | Application, database, infrastructure, policies and dependency changes |

## 1. Purpose

Ensure changes to VeritasLayer systems, data structures and governance logic are
authorized, tested, traceable and reversible, and that evidence of change
control can be produced for a SOC 2 Type I readiness review.

## 2. Development and review

- All code, migrations, configuration templates and documentation live in the
  Git repository. Changes identify their task or purpose in the commit message
  and follow Conventional Commits with a `Refs: <task>` trailer where applicable.
- Work is developed on branches for parallel work or fixes; solo changes follow
  the repository rule of running the full local gate before committing to
  `master`. Pull requests require review by a person other than the author when
  a second reviewer is available.
- Every change is reviewed for security impact: authorization declarations,
  parameterized SQL, forced RLS, secret handling, ledger integrity and
  dependency risk. Changes to the canonical envelope, hashing, Merkle,
  checkpoint or bundle format require design, verifier and ADR updates in the
  same change.
- Generated artifacts (OpenAPI snapshot, lockfiles, migrations) are committed
  and checked in CI so drift is visible.

## 3. Automated gates

The required CI workflow (`.github/workflows/ci.yml`) runs on pushes and pull
requests with actions pinned by commit SHA:

1. Backend: ruff lint and format check, strict mypy, OpenAPI snapshot check,
   pytest with coverage on PostgreSQL 18, and `pip-audit`.
2. Web: `npm ci`, TypeScript typecheck, Vitest component tests, production build
   and `npm audit --audit-level=high`.
3. TypeScript SDK: typecheck, tests and build.
4. Full-history secret scanning with gitleaks.
5. Documentation link and anchor check.

Additional repository tooling provides SBOM generation (`scripts/sbom.py`),
Semgrep and CodeQL configurations, an HTTP security baseline
(`scripts/security_scan.py`) and a local `make check` gate. A change may not
merge or be deployed with failing required checks. Branch-protection settings
and any temporary bypass are recorded as readiness evidence.

## 4. Database and data changes

- Migrations are numbered SQL files under `db/migrations`, forward-only,
  idempotent where practical and run by `db/migrate.py`.
- Schema changes are tested from an empty database and from the previous
  release snapshot where relevant. Tests apply all migrations to a fresh test
  database.
- Runtime grants are managed in `scripts/db_roles.sql`; tenant tables require
  forced RLS, and data-lifecycle mutation rules (append-only ledger, key
  destruction audit) are enforced by database triggers.
- Destructive migrations require a backup, an explicit approval record and a
  rollback/forward-fix plan. Production rollback never restores an older
  database over a newer one; a new database is restored, verified and switched
  as described in [`docs/RUNBOOK.md`](../RUNBOOK.md).

## 5. Governance logic and policy changes

- Tenant governance policies are versioned in `policies` and `policy_versions`.
  Versions are immutable; activation requires a second person distinct from the
  author, with lifecycle transitions recorded in the governance ledger stream.
  Retire and rollback follow the same controlled path.
- Policy evaluation runs in the sandboxed CEL engine; policy changes are
  simulated before activation where practical.
- Compliance framework packs are versioned YAML (`compliance/frameworks/*.yaml`)
  loaded idempotently; changes are reviewed like code.
- Changes to this policy set require management approval and a new version.

## 6. Release and rollback

- Releases follow the sequence in
  [`docs/IMPLEMENTATION_PLAN.md`](../IMPLEMENTATION_PLAN.md): build and test,
  deploy to staging, smoke/E2E, canary then full rollout with rollback criteria.
- Deployments use immutable image tags or chart revisions. Rollback steps,
  backup/restore and incident pointers are documented in
  [`docs/RUNBOOK.md`](../RUNBOOK.md).
- Emergency changes may be made quickly to contain an incident, but must still
  be tested where feasible, recorded in the incident timeline and reviewed
  after the incident.

## 7. Evidence

- Git history, CI check results, Pull Request approvals and test reports.
- Migration files, schema tests and role grants.
- Policy version history and `policy.changed` / governance ledger events.
- Release tags, changelog and deploy records.
- SBOM, dependency audit and security-scan results.

## 8. Exceptions and review

- Exceptions to required gates or peer review require written management
  approval, compensating review and a time limit. Unreviewed direct pushes to
  `master` are not permitted where branch protection is enabled.
- Review this policy annually and after any material change to the release
  process.

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
