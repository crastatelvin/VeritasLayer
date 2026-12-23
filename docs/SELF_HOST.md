# Self-hosting guide

Deploy VeritasLayer on your own infrastructure. Artifacts live in
[`deploy/`](../deploy); day-two operations are in [`RUNBOOK.md`](./RUNBOOK.md).

## Prerequisites

- Linux host, 4+ vCPU and 8+ GiB RAM for evaluation (Postgres and object storage on disk)
- PostgreSQL 18 (managed recommended: RDS/Cloud SQL) or the compose Postgres
- Docker/Compose or Kubernetes + Helm for container deployment
- TLS termination (reverse proxy or ingress) - production cookies are `Secure`
- Optional: S3-compatible object storage and a KMS/Vault for the KEK

## Option A - single node (Compose)

```bash
cd deploy
cp .env.example .env          # set POSTGRES_PASSWORD, SESSION_SECRET, API_KEY_PEPPER
docker compose -f compose.yaml up --build
```

This starts Postgres, a one-shot migrate job (migrations + runtime roles), the
API (`:8000`), the worker and the console (`:8080`). Put TLS in front of the
console. For localhost evaluation over HTTP set `VERITAS_COOKIE_SECURE=false`.

Data lives in two volumes: `pgdata` (database) and `appdata` (payload objects and
local keys). Back both up.

## Option B - Kubernetes (Helm)

```bash
helm upgrade --install veritaslayer deploy/helm/veritaslayer \
  --set secrets.existingSecret=veritaslayer-secrets \
  --set ingress.enabled=true --set ingress.host=app.example.com
```

The chart runs the API, worker and console Deployments, a pre-install/pre-upgrade
migrate Job and optional ingress. It expects an external Postgres and a Secret
with `database-url`, `session-secret` and `api-key-pepper`.

## Configuration

All settings use the `VERITAS_` prefix (see
[`apps/api/veritas_api/settings.py`](../apps/api/veritas_api/settings.py) and
[`.env.example`](../.env.example)).

| Setting | Default | Notes |
|---|---|---|
| `ENV` | `development` | `production` enables strict validation |
| `DATABASE_URL` | local dev DB | Postgres 18 |
| `DB_ROLE` | empty | set `veritas_app` so RLS is enforced |
| `SESSION_SECRET` | empty | 32+ random chars; production requires it |
| `API_KEY_PEPPER` | empty | 32+ random chars; production requires it |
| `COOKIE_SECURE` | false | must be true in production |
| `CORS_ORIGINS` | web dev origin | allowlist, no `*` in production |
| `KEY_PROVIDER` | `local` | `local`, `aws_kms`, `vault` |
| `ALLOW_LOCAL_KEYS` | false | production requires explicit true for local keys |
| `OBJECT_STORE` | `local` | `local` or `s3` (S3 lifecycle hook is a stub) |
| `DATA_DIR` | `.data` | payload objects and local keys |
| `METRICS_TOKEN` | empty | `/metrics` is disabled in production without it |
| `RATE_LIMIT_API_PER_MIN` / `RATE_LIMIT_ORG_PER_MIN` | 6000 / 60000 | fixed-window limits |
| `RETENTION_JOB_INTERVAL_SECONDS` | 3600 | retention expiry cadence |
| `EXPORT_TTL_DAYS` | 7 | export download expiry |

LLM provider keys are optional; with none, the deterministic template explainer
runs.

## Database and roles

Migrations run as the schema owner:

```bash
make migrate        # or: python db/migrate.py
make db-roles       # create veritas_app / veritas_migrator and grants
```

The API must connect as `veritas_app` (or a login role that can `SET ROLE` to
it) so forced RLS applies. Never run the API as the migration/owner role in
production.

## TLS and reverse proxy

Terminate TLS before the console/API. For SSE (`/v1/stream`) disable proxy
buffering and raise the read timeout - the shipped `deploy/nginx.conf` and the
Helm ingress annotations do this.

## Backups and disaster recovery

See [`RUNBOOK.md`](./RUNBOOK.md) §3-§5. In short: Postgres WAL + daily base
backups (RPO target 5 min), S3 versioning/Object Lock for payloads, KMS-held KEK
excluded from backups, and `scripts/restore_drill.py` after every restore.

## Upgrades

1. Back up (or confirm automated backups).
2. `helm upgrade` / `docker compose up --build` - the migrate job runs first.
3. Migrations are additive and idempotent; one-version rollback is safe. Never
   restore an older database over a newer one to roll back.
4. Re-run the restore drill before major upgrades.

## Observability

`/metrics` (Prometheus) with the dashboard and alert rules in
[`ops/`](../ops). Set `METRICS_TOKEN` in production. Optional
`OTEL_EXPORTER_OTLP_ENDPOINT` and `SENTRY_DSN` enable tracing/error reporting when
the packages are installed.

## Hardening checklist

- [ ] TLS everywhere, `COOKIE_SECURE=true`, HSTS at the proxy
- [ ] Unique `SESSION_SECRET` and `API_KEY_PEPPER`, stored in a secret manager
- [ ] KMS/Vault for the KEK (not local keys)
- [ ] Database reachable only from the API/worker network
- [ ] `METRICS_TOKEN` set and metrics not publicly exposed
- [ ] Backups encrypted, restore drill passed
- [ ] S3 Object Lock enabled for payload storage
- [ ] Rate limits and body size limits tuned for your traffic
