# Operations runbook

Day-two procedures for a VeritasLayer deployment. The verifiable ledger is the
system of record: when in doubt, preserve the database and object storage first,
investigate second.

## 1. Deployment

Artifacts live in [`deploy/`](../deploy):

| Artifact | Use |
|---|---|
| `deploy/Dockerfile.api` | API and worker image (non-root `10001`, `vl-worker` for the worker command) |
| `deploy/Dockerfile.web` | Console static build served by nginx (proxies `/v1`, SSE-safe) |
| `deploy/compose.yaml` | Single-node Community Edition |
| `deploy/helm/veritaslayer` | Kubernetes chart (API, worker, web, migrate hook, ingress) |
| `deploy/terraform` | AWS skeleton: VPC, RDS Postgres 18, S3 Object Lock, KMS |

The Compose path is proven end to end as of 2027-01-01: all four images build,
and `docker compose up` brings up Postgres, the migrate job, the API, the worker
and the console, after which `scripts/smoke.py` passes through the console origin
on `:8080` (register, ingest, decision, explain, export, offline bundle
verification) and the worker executes scheduled jobs. Helm and Terraform remain
unrendered/unapplied here because those binaries are absent; the backup/restore
drill below was also executed for real.

### Compose (single node)

```bash
cd deploy
cp .env.example .env          # set strong secrets
docker compose -f compose.yaml up --build
```

The stack runs Postgres, a one-shot migrate job (migrations + `db_roles.sql`), the
API, the worker and the console on `:8080`. Terminate TLS in front of the web
service; `VERITAS_COOKIE_SECURE=true` requires HTTPS. For localhost evaluation
only you may set it to `false`.

### Kubernetes

```bash
helm upgrade --install veritaslayer deploy/helm/veritaslayer \
  --set secrets.existingSecret=veritaslayer-secrets \
  --set ingress.enabled=true --set ingress.host=app.example.com
```

The chart expects a Secret with `database-url`, `session-secret` and
`api-key-pepper`. The migrate Job runs as a `pre-install,pre-upgrade` hook.
External Postgres is expected (RDS via the Terraform skeleton); the chart does
not run a database.

## 2. Configuration and secrets

- `VERITAS_SESSION_SECRET`, `VERITAS_API_KEY_PEPPER`: 32+ random characters.
  Rotating the session secret invalidates every session.
- `VERITAS_DB_ROLE=veritas_app`: the API connects as the runtime role (or sets
  role). Never run the API as the migration/owner role in production.
- KEK: `VERITAS_KEY_PROVIDER=aws_kms|vault` in production. `local` requires
  `VERITAS_ALLOW_LOCAL_KEYS=true` and is for evaluation only.
- `VERITAS_METRICS_TOKEN`: protects `/metrics`; without it production returns 403.
- LLM keys are optional; zero-key mode uses the deterministic template explainer.

## 3. Backup

```bash
VERITAS_DATABASE_URL=postgresql://… scripts/backup.sh /backups/$(date -u +%Y%m%dT%H%M%SZ)
```

The script dumps Postgres (custom format), mirrors local payload objects and
local key files, and writes a manifest with ledger/decision/destroyed-key counts
plus a SHA-256 of the dump.

Production guidance:

- Postgres: continuous WAL archiving + daily base backups (RDS automated backups,
  `backup_retention_period = 35` in the Terraform skeleton). Target **RPO ≤ 5 min**.
- Object storage: S3 versioning + Object Lock means payload ciphertext is not
  deleted; the backup only needs the database and a manifest.
- Keys: the KEK lives in KMS and is **not** part of the backup. Backing up the
  local master key together with ciphertext is for CE evaluation only.

## 4. Restore

Stop the API and worker first. Restores are a two-person operation.

```bash
scripts/restore.sh /backups/<timestamp> postgresql://…/veritas_restored
```

The script verifies the dump hash, restores it, copies objects/keys (if present
in the backup) and **replays key destructions** from `key_destroyed_audit`, which
is append-only and separate from the key rows. A restored backup that still
contains a wrapped key for an event destroyed later is shredded again.

Then point the API at the restored database and restart it. Sessions remain valid
unless the session secret changed.

## 5. Restore drill (do this monthly and before every release)

```bash
uv run python scripts/restore_drill.py            # uses the local dev database
uv run python scripts/restore_drill.py --keep     # inspect the scratch DB
```

The drill takes a real backup, restores it into a scratch database via
`restore.sh`, compares row counts for 20 core tables, verifies every ledger
stream's hash chain, and simulates an old backup that still had a destroyed key
to prove the audit replay destroys it again. It prints a JSON report with
timings.

Last run (2026-12-23, local 6-core workstation, 24 MB of payload objects, 7,977
ledger events over 607 streams):

| Metric | Measured |
|---|---|
| Backup | 0.99 s |
| Restore (`pg_restore` + objects + key replay) | 4.27 s |
| **RTO (backup → verified restored DB)** | **8.03 s** |
| Row-count mismatches | 0 of 20 tables |
| Chain verification | 607 streams / 7,977 events, 0 errors |
| Destroyed-key replay | resurrected key destroyed again; reason and timestamp match the audit |

RPO is not measured by the drill (it restores a seconds-old backup); it is set by
the WAL/backup cadence in the deployment. These numbers are a local baseline, not
the reference deployment.

## 6. Key management

- Checkpoint signing keys: rotate with overlap (`signing_keys.status`), old keys
  stay published for verification of old checkpoints.
- Event keys: destroyed only by retention expiry or DSAR erasure through the
  lifecycle services; the database trigger rejects any other mutation.
- After any restore, the key-destruction replay is mandatory before serving
  traffic (it runs automatically in `restore.sh`).
- If a KEK is suspected compromised: rotate the KMS key, re-wrap tenant DEKs,
  revoke all sessions and API keys, and treat it as a security incident.

## 7. Rollback

- Application: redeploy the previous image tag/chart revision
  (`helm rollback veritaslayer <revision>`); migrations are additive and
  idempotent, so a one-version rollback is safe.
- Database: never restore an older database over a newer one to roll back a
  deploy. Restore to a *new* database, verify the chain and replay key
  destructions, then switch the connection string.

## 8. Incident pointers

- Integrity alert (`vl_verification_failures_total`): stop writes, keep the
  database and objects, run the offline verifier on an export, follow the
  security incident process in [`docs/security/THREAT_MODEL.md`](./security/THREAT_MODEL.md).
- Checkpoint lag/stale alerts: check the worker and signing key availability.
- Queue depth: scale workers; jobs are leased with `FOR UPDATE SKIP LOCKED`.
- Dashboards and alert rules: [`ops/grafana`](../ops/grafana) and
  [`ops/prometheus`](../ops/prometheus).
