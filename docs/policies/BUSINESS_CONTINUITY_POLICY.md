# Business Continuity and Disaster Recovery Policy

| Field | Value |
|---|---|
| Status | Draft — pending management approval |
| Version | 0.1 (2026-12-29) |
| Owner | Engineering/operations (interim: founding engineering team) |
| Approved by | Pending management approval |
| Effective date | Pending approval |
| Review cadence | Annual and after a restore drill or significant outage |
| Scope | API, worker, database, object storage, keys, backups and dependent services |

## 1. Purpose

Define how VeritasLayer maintains service availability, protects the integrity
of ledger evidence and restores service after disruption, with recoverability
objectives that can be tested.

## 2. Recovery objectives

| Objective | Target | Basis |
|---|---|---|
| Recovery time objective (RTO) | ≤ 1 hour for the production service | Restore and switch to a verified database/service |
| Recovery point objective (RPO) | ≤ 5 minutes | Managed PostgreSQL continuous archiving/WAL and frequent object-store durability |
| Ledger integrity | Zero undetected chain or checkpoint errors after recovery | Offline verifier and stored proof bundles |
| Erasure durability | Destroyed keys stay destroyed after restore | Replay of append-only `key_destroyed_audit` before serving traffic |

These are targets, not guarantees. Local drill timings (for example the
executed restore drill recorded in the tracker) demonstrate the procedure on
local data and are not a substitute for a production-reference drill.

## 3. Backup and retention controls

- **Database:** daily base backups plus continuous WAL/PITR for managed
  PostgreSQL; encrypted at rest and in transit; stored in a separate failure
  domain with access restricted to operations. For local/Community Edition,
  `scripts/backup.sh` performs a logical backup and `scripts/restore.sh`
  restores it.
- **Object storage:** payload ciphertext and exports in versioned S3-compatible
  storage with Object Lock where available; backups must not contain the KMS
  KEK.
- **Keys:** checkpoint signing keys and tenant KEKs are held in KMS/Vault or
  local key files (development/CE), backed up according to provider guidance
  and never stored beside database backups.
- **Retention:** backup retention windows are documented in the deployment
  configuration and [RUNBOOK](../RUNBOOK.md); target production window is 35
  days pending management approval. Backups expire on a rolling schedule and
  restored databases replay key-destruction audit records before traffic is
  served.
- **Configuration and infrastructure:** deployment artifacts (compose, Helm,
  Terraform skeleton) and migration history live in Git.

## 4. Restore and verification procedure

1. Declare the incident and freeze writes; notify stakeholders under the
   [Incident Response Policy](./INCIDENT_RESPONSE_POLICY.md).
2. Provision a recovery database from backup/PITR in a new instance; never
   restore an older database over a newer one to roll back an application
   change.
3. Run `scripts/restore.sh` (or the managed equivalent) which restores data,
   verifies table row counts and replays key destructions.
4. Verify every ledger stream's hash chain and checkpoint continuity with the
   verifier and run `scripts/restore_drill.py` checks against the restored
   database.
5. Validate application health, authentication, job processing and webhook
   delivery, then switch traffic; preserve the incident timeline.
6. Record measured restore time, data loss window and anomalies; schedule a
   follow-up review.

## 5. Prevention and resilience

- Health endpoints (`/healthz`, `/readyz`), metrics and alert rules
  (`ops/prometheus/veritaslayer-alerts.yml`) cover API error burn, latency,
  checkpoint lag/staleness, verification failures, queue depth and fallback
  spikes.
- Jobs are leased with `FOR UPDATE SKIP LOCKED`; checkpoints are idempotent;
  exports are verified before being marked ready.
- Rate limits, request size limits and bounded jobs reduce resource-exhaustion
  risk; production `/metrics` requires a bearer token.
- Worker and API are separate processes so checkpoint/export/retention work
  can continue or be scaled independently.

## 6. Testing and maintenance

- Run `scripts/restore_drill.py` monthly and before every release and major
  upgrade; record RTO, row-count parity, chain validity and key-destruction
  replay.
- Exercise incident/continuity procedures at least annually.
- Review this policy annually and after any drill or outage; update runbook and
  alerting when gaps are found.
- Current gaps: production reference-environment restore drills and a
  documented RPO measurement under live WAL archiving remain to be executed
  before GA, and production monitoring/on-call is tracked in
  [`docs/TRACKER.md`](../TRACKER.md).

## Approval record

| Name | Title | Decision | Signature | Date |
|---|---|---|---|---|
| | | PENDING management approval | | |
