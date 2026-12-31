# Status page copy and operating model

**Current reality (2026-12-31):** VeritasLayer does **not** operate a production
hosted service with an SLA. Community Edition runs in the customer's or
developer's own infrastructure. This document is therefore both the current
self-hosted component status and the copy/runbook for a future hosted status
page. Do not publish a hosted uptime status page until a hosted environment and
monitoring/on-call rotation exist.

## Current project status

| Component | Status | Evidence / notes |
|---|---|---|
| Open-source repository | Available | `master` branch with green CI on the latest release-prep commit |
| API (`veritas-api`) | Release candidate | Local and CI tested; production deployment not yet operated |
| Worker (`vl-worker`) | Release candidate | Checkpoints, exports, retention/DSAR and webhook jobs implemented; production queue/SLO history pending |
| Web console | Release candidate | TypeScript, Vitest, Playwright and axe checks; screenshots in [`../screenshots/`](../screenshots/README.md) |
| Offline verifier | Release candidate | `veritas-verify` CLI/library with tamper and property tests |
| Python SDK | Release candidate | Version `1.0.0`; sync/async, spool, redaction and instrumentation |
| TypeScript SDK | Release candidate | Version `1.0.0`; ingest path, retries, batching and redaction |
| Community Edition containers | Artifacts present, image build not run here | Dockerfiles/Compose exist; Docker unavailable in the authoring workspace |
| Helm/Terraform | Skeleton/static tested | `test_deploy_artifacts.py`; `helm template`/apply not run here |
| Hosted VeritasLayer cloud | Not launched | No production account, SLA, uptime history or on-call rotation |
| External penetration test | Not completed | See [pentest tracker](../compliance/PENTEST_FINDINGS.md) |
| SOC 2 / ISO certification | Not held | See [readiness checklist](../compliance/SOC2_READINESS_CHECKLIST.md) |

## Future hosted status page

### Page header

**VeritasLayer System Status**

Current overall status: **All systems operational** / **Degraded performance** /
**Partial outage** / **Major outage** — use the highest active component impact;
never show "operational" while an incident is open.

### Components

- API and dashboard
- Ingestion API
- Ledger and checkpoint workers
- Compliance and export jobs
- Authentication and SSO
- Object storage
- Database
- Email delivery
- Documentation and marketing site

### Status definitions

| Status | Meaning | Customer action |
|---|---|---|
| Operational | Component meets normal health and error-rate thresholds | None |
| Degraded | Latency, background jobs or non-critical features are impaired | Expect delays; no data-loss indication |
| Partial outage | Some customers or functions cannot use the service | Follow incident updates; use documented fallback where available |
| Major outage | Core ingest, verification, auth or availability is unavailable | Incident response active; avoid treating delayed data as lost |
| Maintenance | Planned change with expected window and rollback plan | Review maintenance notice |

### Incident entry template

```text
Title: [Degraded/Partial/Major] <component or symptom>
Started at: <UTC timestamp>
Status: Investigating / Identified / Monitoring / Resolved
Impact: <which features/customers/regions are affected>
Latest update: <factual customer-visible status; no exploit details>
Next update: <UTC time or interval>
```

### Post-incident summary template

```text
Incident ID: INC-YYYY-NNN
Duration: <start/end UTC>
Impact: <requests, tenants, data integrity, notifications>
Root cause: <technical summary>
Detection: <alert/customer report/manual check>
Resolution: <actions taken>
Data integrity: <whether ledger chains/checkpoints/backups were affected>
Corrective actions: <owner, due date, tracker link>
```

## Operational sources

For self-hosted operators, status comes from:

- `/healthz` — process liveness
- `/readyz` — database/migration readiness
- `/metrics` — Prometheus metrics (bearer-protected in production)
- Prometheus alerts in [`../../ops/prometheus/veritaslayer-alerts.yml`](../../ops/prometheus/veritaslayer-alerts.yml)
- Grafana dashboard in [`../../ops/grafana/veritaslayer.json`](../../ops/grafana/veritaslayer.json)
- [RUNBOOK.md](../RUNBOOK.md) and [Incident Response Policy](../policies/INCIDENT_RESPONSE_POLICY.md)

## Communication rules

- Post only verified facts; distinguish symptom from root cause.
- Do not disclose exploit details, credentials, customer data or infrastructure specifics on the public status page.
- Update at least every 30 minutes during active SEV1/SEV2 incidents unless a different cadence is stated.
- When data integrity is uncertain, say so and direct operators to the verifier and restore procedure.
- Publish a blameless post-incident review for SEV1/SEV2 events after resolution.
- Do not claim 99.9%/99.95% uptime until the hosted service has the monitoring and contractual basis for that SLA.